"""Polymarket: resolved events from the public Gamma API and hourly prices from the public CLOB price history.

No keys. The price history is one price per hour (the midpoint), not a bid and ask, so quotes are built as
price -/+ `half_spread` (1 cent by default, set it in the graph's `markets:`). Depth is unknown, so takes are
capped by the broker's `default_depth`. History requests cover at most 14 days each.

Fees come from each market's own `feeSchedule` (taker only, makers pay nothing):
    fee = contracts x rate x (price x (1 - price)) ^ exponent        (Polymarket docs, Dec 2026)
Events flagged `negRisk` are exclusive (exactly one outcome resolves Yes). A two-outcome market (a game: "Red Sox
vs. Rockies") is a binary market on its first outcome. `match` keeps only markets whose question matches a
pattern, e.g. match: " vs\\. " keeps game winners and drops the props listed under the same event.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import math
import re
import time

import pandas as pd
import requests

from ..data import cache
from .base import Progress, empty_quotes, finish_universe, num, ts

log = logging.getLogger(__name__)

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
CATEGORIES = ["politics", "economy", "sports", "crypto", "finance", "tech", "culture", "weather", "geopolitics"]


class Client:
    def __init__(self, min_interval: float = 0.25, timeout: float = 30.0):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "windtunnel (public market data reader)"
        self.min_interval, self.timeout, self._last, self.calls = min_interval, timeout, 0.0, 0

    def get(self, url: str, params: dict | None = None):
        backoff = 2.0
        for _ in range(6):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.calls += 1
            try:
                r = self.s.get(url, params=params, timeout=self.timeout)
            except requests.RequestException:
                time.sleep(backoff)
                backoff *= 2
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
                continue
            if r.status_code >= 400:
                return None
            return r.json()
        raise RuntimeError(f"polymarket {url}: gave up")


def _keep(m: dict, spec: dict) -> bool:
    pat, kind = spec.get("match"), spec.get("market_type")
    if kind and str(m.get("sportsMarketType") or "") != str(kind):
        return False
    return not pat or re.search(str(pat), m.get("question") or "", re.I) is not None


def _close(m: dict, spec: dict):
    """When trading for a strategy ends. Games trade on after the first pitch; strategies here stop at the start
    (`pregame: false` in the spec trades on until the market closes)."""
    if spec.get("pregame", True) and m.get("gameStartTime"):
        return ts(m["gameStartTime"])
    return ts(m.get("closedTime")) or ts(m.get("endDate"))


def _loads(x, default):
    if isinstance(x, (list, dict)):
        return x
    try:
        return json.loads(x) if x else default
    except (TypeError, ValueError):
        return default


def event_path(slug: str):
    return cache.path("polymarket", "events", f"{slug}.json")


def prices_path(slug: str):
    return cache.path("polymarket", "prices", f"{slug}.parquet")


def tag_path(tag: str, start: dt.date, end: dt.date):
    return cache.path("polymarket", "tags", f"{tag}_{start}_{end}.json")


# ------------------------------------------------------------------------------------------------ search
def search(q: str, category: str | None = None, limit: int = 40, client: Client | None = None) -> list[dict]:
    c = client or Client()
    if q:
        d = c.get(f"{GAMMA}/public-search", {"q": q, "events_status": "resolved", "keep_closed_markets": 1,
                                             "limit_per_type": limit}) or {}
        events = d.get("events") or []
    else:
        events = c.get(f"{GAMMA}/events", {"closed": "true", "limit": limit, "order": "volume", "ascending": "false",
                                           **({"tag_slug": category} if category else {})}) or []
    out = []
    for e in events:
        if not e.get("closed"):
            continue
        tags = [t.get("label") for t in (e.get("tags") or []) if t.get("label")]
        out.append({"venue": "polymarket", "kind": "event", "id": e.get("slug"), "title": (e.get("title") or "").strip(),
                    "category": tags[0] if tags else "", "detail": f"{len(e.get('markets') or [])} markets · ended "
                    f"{(e.get('endDate') or '')[:10]}", "cached": event_path(e.get("slug") or "_").exists()})
    return out[:limit]


# ------------------------------------------------------------------------------------------------ fetch
def _event(c: Client, slug: str) -> dict | None:
    hit = cache.read_json(event_path(slug))
    if hit:
        return hit
    d = c.get(f"{GAMMA}/events", {"slug": slug})
    e = d[0] if isinstance(d, list) and d else None
    if e and e.get("closed"):
        cache.write_json(e, event_path(slug))
    return e


def _events_for(c: Client, spec: dict, start: dt.date, end: dt.date) -> list[str]:
    slugs = list(spec.get("events") or [])
    tag = spec.get("tag")
    if tag:
        p = tag_path(tag, start, end)
        hit = cache.read_json(p)
        if hit is None:
            hit, a = [], start
            cap = int(spec.get("max_events", 5000))
            while a <= end and len(hit) < cap:        # week by week: the listing stops paging after a few thousand
                b = min(a + dt.timedelta(days=6), end)
                off = 0
                while True:
                    d = c.get(f"{GAMMA}/events", {"closed": "true", "tag_slug": tag, "limit": 100, "offset": off,
                                                  "end_date_min": f"{a}T00:00:00Z", "end_date_max": f"{b}T23:59:59Z"}) or []
                    hit += [e["slug"] for e in d if e.get("closed") and e["slug"] not in hit]
                    if len(d) < 100:
                        break
                    off += 100
                a = b + dt.timedelta(days=1)
            cache.write_json(hit, p)
        slugs += [s for s in hit if s not in slugs]
    return slugs


def fetch(spec: dict, start: dt.date, end: dt.date, progress: Progress = None, lookback_days: int = 120,
          client: Client | None = None, sealed: list | None = None) -> dict:
    say = progress or (lambda s: log.info(s))
    c = client or Client()
    lo = pd.Timestamp(start, tz="UTC") - pd.Timedelta(days=lookback_days)
    slugs = _events_for(c, spec, start, end)
    say(f"polymarket: {len(slugs)} events")
    n_markets = 0
    for i, slug in enumerate(slugs, 1):
        if sealed and not event_path(slug).exists():
            meta = c.get(f"{GAMMA}/events", {"slug": slug})
            ed = ts((meta[0] if isinstance(meta, list) and meta else {}).get("endDate"))
            if ed is not None and any(a <= ed.date() <= b for a, b in sealed):
                say(f"{slug}: ends inside a sealed blind window; skipped")
                continue
        e = _event(c, slug)
        if not e:
            say(f"{slug}: not found or not resolved yet; skipped")
            continue
        pp = prices_path(slug)
        if pp.exists():
            continue
        rows = []
        for m in e.get("markets") or []:
            if not _keep(m, spec):
                continue
            toks = _loads(m.get("clobTokenIds"), [])
            close = _close(m, spec)
            open_ = ts(m.get("startDate")) or ts(m.get("createdAt"))
            if not toks or close is None or open_ is None:
                continue
            a = max(open_, lo, close - pd.Timedelta(days=float(spec.get("history_days", 30))))
            while a < close:
                b = min(a + pd.Timedelta(days=14), close + pd.Timedelta(hours=1))
                d = c.get(f"{CLOB}/prices-history", {"market": toks[0], "startTs": int(a.timestamp()),
                                                     "endTs": int(b.timestamp()), "fidelity": 60}) or {}
                rows += [{"ticker": m.get("slug"), "end": pd.Timestamp(int(h["t"]), unit="s", tz="UTC"),
                          "p": num(h["p"])} for h in d.get("history") or []]
                a = b
            n_markets += 1
        if rows:
            cache.write_parquet(pd.DataFrame(rows).drop_duplicates(["ticker", "end"]), pp)
        if i % 3 == 0 or i == len(slugs):
            say(f"polymarket: {i}/{len(slugs)} events ({c.calls} requests)")
    return {"events": len(slugs), "markets": n_markets}


# ------------------------------------------------------------------------------------------------ load
def load(spec: dict, start: dt.date, end: dt.date) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    hs = float(spec.get("half_spread", 0.01))
    slugs = list(spec.get("events") or [])
    if spec.get("tag"):
        hit: list = []
        for f in sorted(tag_path(spec["tag"], start, end).parent.glob(f"{spec['tag']}_*.json")):
            hit += cache.read_json(f) or []      # any fetch window works; events are filtered by date below
        seen = set(slugs)
        slugs += [s for s in hit if not (s in seen or seen.add(s))]
    rows, quotes = [], []
    for slug in slugs:
        e = cache.read_json(event_path(slug))
        if not e:
            continue
        tags = [t.get("label") for t in (e.get("tags") or []) if t.get("label")]
        for m in e.get("markets") or []:
            if not _keep(m, spec):
                continue
            prices = _loads(m.get("outcomePrices"), [])
            if len(prices) < 2:
                continue
            res = 1.0 if num(prices[0]) >= 0.99 else 0.0 if num(prices[0]) <= 0.01 else math.nan
            close = _close(m, spec)
            resolved = ts(m.get("closedTime")) or close
            fs = m.get("feeSchedule") or {}
            on = bool(m.get("feesEnabled")) and bool(fs)
            rows.append({
                "venue": "polymarket", "ticker": m.get("slug"), "event": slug, "series": slug,
                "category": tags[0] if tags else "", "title": (m.get("question") or "").strip(),
                "outcome": m.get("groupItemTitle") or (_loads(m.get("outcomes"), ["Yes"]) or ["Yes"])[0],
                "event_title": (e.get("title") or "").strip(),
                "event_date": resolved.date() if resolved is not None else None,
                "open_time": ts(m.get("startDate")) or ts(m.get("createdAt")), "close_time": close,
                "settle_time": resolved + pd.Timedelta(hours=1) if resolved is not None else None,
                "exclusive": bool(e.get("negRisk")), "fee_model": "polymarket" if on else "none",
                "fee_rate": num(fs.get("rate")) if on else 0.0, "fee_exponent": num(fs.get("exponent")) if on else 1.0,
                "rules": (m.get("description") or "")[:2000], "result": res,
            })
        pp = prices_path(slug)
        if pp.exists():
            quotes.append(pd.read_parquet(pp))
    if not rows:
        raise FileNotFoundError("no cached Polymarket events for this graph; fetch them first")
    uni = pd.DataFrame(rows)
    uni = uni[(uni["event_date"] >= start) & (uni["event_date"] <= end)]
    outcomes = uni[["ticker", "event", "result", "settle_time"]].assign(value=math.nan)[
        ["ticker", "event", "result", "value", "settle_time"]].reset_index(drop=True)
    q = pd.concat(quotes, ignore_index=True) if quotes else pd.DataFrame(columns=["ticker", "end", "p"])
    if len(q):
        q = q[q["ticker"].isin(set(uni["ticker"]))]
        p = q["p"].astype(float)
        q = pd.DataFrame({"ticker": q["ticker"], "end": q["end"], "yes_bid_close": (p - hs).clip(0.001, 0.999),
                          "yes_ask_close": (p + hs).clip(0.001, 0.999), "price_close": p, "price_low": p,
                          "price_high": p, "yes_ask_low": (p + hs).clip(0.001, 0.999),
                          "yes_bid_high": (p - hs).clip(0.001, 0.999), "volume": math.nan})
    else:
        q = empty_quotes()
    return finish_universe(uni.drop(columns=["result"])), outcomes, q


def status(spec: dict) -> dict:
    out = {}
    for slug in spec.get("events") or []:
        out[slug] = {"cached": event_path(slug).exists() and prices_path(slug).exists()}
    return out
