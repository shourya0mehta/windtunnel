"""Kalshi: any series in any category, from the public API (no keys, no orders).

Requests are paced (one every 2.5 seconds by default) and back off on 429: anonymous reads share a small per-IP
budget, and at 1.6 seconds the limiter escalated after a few thousand calls. Settled markets move to /historical
after a cutoff (about two months), so market and candle calls are routed by GET /historical/cutoff.

Kalshi strikes, venue-neutral (see venues.base.strike_bounds):
    between floor 78 / cap 79  -> Yes if the value is 78 to 79
    greater floor 79           -> Yes if above 79 (for whole-degree weather: 80 or above)
    less cap 72                -> Yes if below 72 (71 or below)
Threshold ladders ("above 2.75%", "above 3%") are binary questions; bracket ladders and candidate lists are
exclusive events (Kalshi's `mutually_exclusive`).
"""
from __future__ import annotations

import datetime as dt
import logging
import math
import os
import re
import time
from typing import Any, Iterator

import pandas as pd
import requests

from ..data import cache
from .base import Progress, empty_quotes, finish_universe, infer_exclusive, num, strike_bounds, ts

log = logging.getLogger(__name__)

BASE = os.environ.get("WINDTUNNEL_KALSHI_BASE", "https://api.elections.kalshi.com/trade-api/v2")
_MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV",
                                       "DEC"], start=1)}
CATEGORIES = ["Economics", "Financials", "Politics", "Elections", "Sports", "Climate and Weather", "Crypto",
              "Companies", "Entertainment", "Science and Technology", "World", "Commodities", "Health", "Mentions",
              "Social", "Transportation"]


def event_date(event_ticker: str) -> dt.date | None:
    """KXHIGHNY-26SEP30 -> 2026-09-30. None when the ticker carries no day."""
    m = re.search(r"-(\d{2})([A-Z]{3})(\d{2})(?:$|-)", str(event_ticker) + "-")
    if not m or m.group(2) not in _MONTHS:
        return None
    try:
        return dt.date(2000 + int(m.group(1)), _MONTHS[m.group(2)], int(m.group(3)))
    except ValueError:
        return None


class KalshiPublic:
    def __init__(self, base: str = BASE, min_interval: float = 2.5, timeout: float = 30.0, max_retries: int = 8):
        self.base = base.rstrip("/")
        self.min_interval = min_interval
        self.timeout = timeout
        self.max_retries = max_retries
        self._last = 0.0
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "windtunnel (public market data reader)"
        self.calls = 0
        self._cutoff: dict | None = None

    def get(self, path: str, params: dict | None = None) -> dict:
        backoff = 2.0
        for _ in range(self.max_retries):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.calls += 1
            try:
                r = self.s.get(f"{self.base}{path}", params=params, timeout=self.timeout)
            except requests.RequestException as e:
                log.warning("kalshi %s failed (%s), retrying in %.0fs", path, e, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                log.info("kalshi %s -> %s, backing off %.0fs", path, r.status_code, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue
            if r.status_code == 404:
                return {}
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"kalshi {path}: gave up after {self.max_retries} tries")

    def cutoff(self) -> pd.Timestamp:
        if self._cutoff is None:
            self._cutoff = self.get("/historical/cutoff") or {}
        c = self._cutoff.get("market_settled_ts")
        return ts(c) if c else pd.Timestamp("1970-01-01", tz="UTC")

    def series(self, ticker: str) -> dict:
        p = cache.path("kalshi", "series", f"{ticker}.json")
        hit = cache.read_json(p)
        if hit and "category" in hit:
            return hit
        d = (self.get(f"/series/{ticker}") or {}).get("series") or {}
        out = {"series": ticker, "title": d.get("title"), "category": d.get("category") or "",
               "frequency": d.get("frequency"), "fee_type": d.get("fee_type") or "quadratic",
               "fee_multiplier": num(d.get("fee_multiplier")) if d.get("fee_multiplier") is not None else 1.0,
               "settlement_sources": d.get("settlement_sources"), "tags": d.get("tags") or []}
        cache.write_json(out, p)
        return out

    def paged(self, path: str, key: str, params: dict) -> Iterator[dict]:
        params = dict(params)
        cursor = None
        while True:
            if cursor:
                params["cursor"] = cursor
            d = self.get(path, params)
            items = d.get(key) or []
            yield from items
            cursor = d.get("cursor")
            if not cursor or not items:
                return

    def candles(self, ticker: str, series: str, start: pd.Timestamp, end: pd.Timestamp, period: int,
                historical: bool) -> list[dict]:
        out, step = [], pd.Timedelta(days=55 if period <= 60 else 2000)
        a = start
        while a < end:
            b = min(a + step, end)
            params = {"start_ts": int(a.timestamp()), "end_ts": int(b.timestamp()), "period_interval": period}
            path = (f"/historical/markets/{ticker}/candlesticks" if historical
                    else f"/series/{series}/markets/{ticker}/candlesticks")
            out.extend((self.get(path, params) or {}).get("candlesticks") or [])
            a = b
        return out


def series_cached(ticker: str) -> dict:
    hit = cache.read_json(cache.path("kalshi", "series", f"{ticker}.json"))
    return hit or {"series": ticker, "fee_type": "quadratic", "fee_multiplier": 1.0, "category": ""}


# ------------------------------------------------------------------------------------------------ search
def series_index(client: KalshiPublic | None = None, max_age_days: float = 7) -> pd.DataFrame:
    """Every Kalshi series (about 17,000), slimmed to what search needs, cached for a week. One request."""
    p = cache.path("kalshi", "series_index.parquet")
    hit = cache.read_parquet(p)
    if hit is not None and len(hit) and p.exists() and time.time() - p.stat().st_mtime < max_age_days * 86400:
        return hit
    k = client or KalshiPublic(min_interval=0.5)
    d = k.get("/series") or {}
    rows = [{"ticker": s.get("ticker"), "title": s.get("title") or "", "category": s.get("category") or "",
             "frequency": s.get("frequency") or "", "tags": ", ".join(s.get("tags") or []),
             "fee_type": s.get("fee_type") or ""} for s in d.get("series") or []]
    df = pd.DataFrame(rows)
    if len(df):
        cache.write_parquet(df, p)
    return df if len(df) else (hit if hit is not None else df)


def search(q: str, category: str | None = None, limit: int = 40) -> list[dict]:
    idx = series_index()
    if not len(idx):
        return []
    df = idx
    if category:
        df = df[df["category"].str.lower() == category.lower()]
    words = [w for w in re.split(r"\s+", (q or "").strip().lower()) if w]
    if words:
        hay = (df["ticker"].str.lower() + " " + df["title"].str.lower() + " " + df["tags"].str.lower())
        score = sum(hay.str.contains(re.escape(w)).astype(int) for w in words)
        exact = (df["ticker"].str.lower() == (q or "").strip().lower()).astype(int) * 10
        df = df.assign(_s=score + exact)
        df = df[df["_s"] >= len(words)].sort_values(["_s", "ticker"], ascending=[False, True])
    else:
        df = df.sort_values("ticker")
    cached = {p.stem for p in cache.path("kalshi", "markets").glob("*.parquet")} if cache.path("kalshi", "markets").exists() else set()
    return [{"venue": "kalshi", "kind": "series", "id": r.ticker, "title": r.title, "category": r.category,
             "detail": " · ".join(x for x in (r.frequency, r.tags) if x), "cached": r.ticker in cached}
            for r in df.head(limit).itertuples()]


# ------------------------------------------------------------------------------------------------ fetch
def markets_path(series: str):
    return cache.path("kalshi", "markets", f"{series}.parquet")


def events_path(series: str):
    return cache.path("kalshi", "events", f"{series}.json")


def candles_path(series: str, event: str, period: int):
    return cache.path("kalshi", "candles", series, f"p{period}", f"{event}.parquet")


def market_row(m: dict, series: str) -> dict:
    ev = m.get("event_ticker") or ""
    res = (m.get("result") or "").lower()
    close = ts(m.get("close_time"))
    settle = ts(m.get("settlement_ts")) or ts(m.get("expected_expiration_time"))
    return {
        "ticker": m.get("ticker"), "event": ev, "series": series,
        "event_date": event_date(ev) or ((settle or close).date() if (settle or close) is not None else None),
        "title": m.get("title") or "", "outcome": m.get("yes_sub_title") or m.get("subtitle") or "",
        "strike_type": m.get("strike_type") or "", "floor_strike": num(m.get("floor_strike")),
        "cap_strike": num(m.get("cap_strike")), "open_time": ts(m.get("open_time")), "close_time": close,
        "settlement_ts": settle, "result": 1.0 if res == "yes" else 0.0 if res == "no" else math.nan,
        "expiration_value": num(m.get("expiration_value")), "volume": num(m.get("volume_fp", m.get("volume"))),
        "rules": (m.get("rules_primary") or "")[:2000],
    }


def _flat(c: dict, key: str) -> dict:
    v = c.get(key) or {}
    out = {}
    for f in ("open", "high", "low", "close"):
        for k in (f, f"{f}_dollars"):
            if k in v:
                out[f"{key}_{f}"] = num(v[k])
                break
    return out


def candle_row(ticker: str, c: dict) -> dict:
    row = {"ticker": ticker, "end": pd.Timestamp(int(c["end_period_ts"]), unit="s", tz="UTC")}
    for key in ("yes_bid", "yes_ask", "price"):
        row.update(_flat(c, key))
    row["volume"] = num(c.get("volume_fp", c.get("volume")))
    return row


def _events_meta(k: KalshiPublic, series: str, refresh: bool) -> dict:
    p = events_path(series)
    hit = cache.read_json(p)
    if hit is not None and not refresh:
        return hit
    meta = {}
    for e in k.paged("/events", "events", {"series_ticker": series, "limit": 200, "status": "settled"}):
        meta[e["event_ticker"]] = {"title": e.get("title") or "", "sub_title": e.get("sub_title") or "",
                                   "exclusive": bool(e.get("mutually_exclusive")), "category": e.get("category") or ""}
    cache.write_json(meta, p)
    return meta


def fetch(spec: dict, start: dt.date, end: dt.date, progress: Progress = None, period: int = 60,
          lookback_days: int = 120, client: KalshiPublic | None = None) -> dict:
    """Cache every settled market of the spec's series decided in [start, end], with hourly candles from
    max(open, start - lookback_days) to close. Resumable: events already cached are skipped."""
    say = progress or (lambda s: log.info(s))
    k = client or KalshiPublic()
    cut = k.cutoff()
    lo = pd.Timestamp(start, tz="UTC")
    hi = pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=2)
    summary = {}
    for series in _series_of(spec):
        info = k.series(series)
        say(f"{series}: listing settled markets ({info.get('title') or ''})")
        rows: dict[str, dict] = {}
        for historical in (True, False):
            if historical and lo > cut or (not historical and hi < cut):
                continue
            path = "/historical/markets" if historical else "/markets"
            params = {"series_ticker": series, "limit": 1000, "min_close_ts": int(lo.timestamp()),
                      "max_close_ts": int(hi.timestamp())}
            if not historical:
                params["status"] = "settled"
            for m in k.paged(path, "markets", params):
                r = market_row(m, series)
                if r["event_date"] and start <= r["event_date"] <= end and r["ticker"] not in rows:
                    r["tier"] = "historical" if historical else "live"
                    rows[r["ticker"]] = r
        new = pd.DataFrame(rows.values())
        meta = _events_meta(k, series, refresh=True) if len(new) else {}
        old = cache.read_parquet(markets_path(series))
        allm = pd.concat([old, new]) if old is not None and len(new) else (new if len(new) else old)
        if allm is None or not len(allm):
            say(f"{series}: no settled markets between {start} and {end}")
            summary[series] = 0
            continue
        allm = allm.drop_duplicates("ticker", keep="last").sort_values(["event_date", "ticker"]).reset_index(drop=True)
        cache.write_parquet(allm, markets_path(series))
        events = list(new.groupby("event")) if len(new) else []
        done = 0
        for ev, g in events:
            cp = candles_path(series, ev, period)
            if cp.exists():
                continue
            out = []
            for _, r in g.iterrows():
                c0 = max(r["open_time"], lo - pd.Timedelta(days=lookback_days)) - pd.Timedelta(hours=1)
                cs = k.candles(r["ticker"], series, c0, r["close_time"] + pd.Timedelta(hours=1), period,
                               r["tier"] == "historical")
                out.extend(candle_row(r["ticker"], c) for c in cs)
            if out:
                cache.write_parquet(pd.DataFrame(out), cp)
            done += 1
            if done % 5 == 0 or done == len(events):
                say(f"{series}: {done}/{len(events)} events ({k.calls} requests)")
        summary[series] = int(len(new))
        del meta
    return summary


def _series_of(spec: dict) -> list[str]:
    s = spec.get("series") or []
    s = [s] if isinstance(s, str) else list(s)
    for ev in spec.get("events") or []:
        head = str(ev).split("-")[0]
        if head not in s:
            s.append(head)
    return s


# ------------------------------------------------------------------------------------------------ load
def load(spec: dict, start: dt.date, end: dt.date, period: int = 60) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    frames = []
    for series in _series_of(spec):
        m = cache.read_parquet(markets_path(series))
        if m is None or not len(m):
            continue
        info = series_cached(series)
        meta = cache.read_json(events_path(series)) or {}
        m = m.copy()
        m["venue"] = "kalshi"
        m["category"] = info.get("category") or ""
        m["event_title"] = m["event"].map(lambda e: (meta.get(e) or {}).get("title", ""))
        if "outcome" not in m.columns:
            m["outcome"] = m.get("yes_sub_title", "")
        if "rules" not in m.columns:
            m["rules"] = m.get("rules_primary", "")
        m["fee_model"] = "kalshi"
        m["fee_type"] = info.get("fee_type", "quadratic")
        m["fee_multiplier"] = float(info.get("fee_multiplier") or 1.0)
        settle = pd.to_datetime(m["settlement_ts"], utc=True) if "settlement_ts" in m else pd.Series(pd.NaT, index=m.index)
        m["settle_time"] = settle.fillna(pd.to_datetime(m["close_time"], utc=True) + pd.Timedelta(hours=12))
        b = [strike_bounds(a, f, c) for a, f, c in zip(m["strike_type"], m["floor_strike"], m["cap_strike"])]
        m["lo"], m["hi"] = [x[0] for x in b], [x[1] for x in b]
        excl = {}
        for ev, g in m.groupby("event"):
            flag = (meta.get(ev) or {}).get("exclusive")
            excl[ev] = bool(flag) if flag is not None else infer_exclusive(g)
        m["exclusive"] = m["event"].map(excl)
        frames.append(m)
    if not frames:
        raise FileNotFoundError(f"no cached Kalshi markets for {_series_of(spec)}; fetch them first "
                                "(the studio's Fetch button, or `wt fetch`)")
    uni = pd.concat(frames, ignore_index=True)
    events = set(spec.get("events") or [])
    if events:
        uni = uni[uni["event"].isin(events)]
    uni = uni[(uni["event_date"] >= start) & (uni["event_date"] <= end)]
    outcomes = uni[["ticker", "event", "result", "expiration_value", "settle_time"]].rename(
        columns={"expiration_value": "value"}).reset_index(drop=True)
    qs = []
    for (series, ev), _ in uni.groupby(["series", "event"]):
        p = candles_path(series, ev, period)
        if p.exists():
            qs.append(pd.read_parquet(p))
    quotes = pd.concat(qs, ignore_index=True) if qs else empty_quotes()
    uni = finish_universe(uni.drop(columns=[c for c in ("result", "expiration_value", "settlement_ts", "volume",
                                                         "tier", "yes_sub_title", "rules_primary") if c in uni.columns]))
    return uni, outcomes, quotes


def status(spec: dict) -> dict:
    """What the cache holds for a spec, without network calls."""
    out = {}
    for series in _series_of(spec):
        m = cache.read_parquet(markets_path(series))
        if m is None or not len(m):
            out[series] = {"markets": 0}
            continue
        out[series] = {"markets": int(len(m)), "events": int(m["event"].nunique()),
                       "first": str(m["event_date"].min()), "last": str(m["event_date"].max())}
    return out
