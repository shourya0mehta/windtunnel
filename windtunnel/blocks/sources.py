"""Sources: where data enters a graph. Each one answers "what was knowable at decision time t?"."""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .. import clock as clockmod, venues
from .base import Block, Context, Param, RunState, register

def clean_quote(bid: float, ask: float) -> tuple[float, float, float]:
    """Kalshi shows an empty bid as 0 and an empty ask as 1. Treat those as missing; mid fills the gap with 0/1."""
    b = bid if (bid == bid and bid > 0) else math.nan
    a = ask if (ask == ask and ask < 1) else math.nan
    if math.isnan(b) and math.isnan(a):
        return b, a, math.nan
    mid = ((0.0 if math.isnan(b) else b) + (1.0 if math.isnan(a) else a)) / 2
    return b, a, mid



class _QuoteBook:
    """Per-ticker candle arrays for fast as-of lookups (never returns a candle that ended after t)."""

    def __init__(self, candles: pd.DataFrame):
        self.by: dict[str, dict[str, np.ndarray]] = {}
        if candles is None or not len(candles):
            return
        c = candles.sort_values(["ticker", "end"])
        for tk, g in c.groupby("ticker", sort=False):
            vol = g["volume"].fillna(0).to_numpy(float)
            self.by[tk] = {
                "end": g["end"].dt.as_unit("ns").astype("int64").to_numpy(),
                "bid": g["yes_bid_close"].to_numpy(float),
                "ask": g["yes_ask_close"].to_numpy(float),
                "last": (g["price_close"] if "price_close" in g else g["yes_bid_close"] * np.nan).to_numpy(float),
                "cumvol": np.cumsum(vol),
            }

    def at(self, ticker: str, t: pd.Timestamp, day_ns: int = 86_400 * 10**9):
        """(bid, ask, last, age in hours, volume over the past day) as of t."""
        b = self.by.get(ticker)
        if b is None:
            return math.nan, math.nan, math.nan, math.nan, 0.0
        tn = pd.Timestamp(t).as_unit("ns").value
        i = int(np.searchsorted(b["end"], tn, side="right")) - 1
        if i < 0:
            return math.nan, math.nan, math.nan, math.nan, 0.0
        j = int(np.searchsorted(b["end"], tn - day_ns, side="right")) - 1
        vol24 = b["cumvol"][i] - (b["cumvol"][j] if j >= 0 else 0.0)
        age_h = (tn - b["end"][i]) / 3.6e12
        return b["bid"][i], b["ask"][i], b["last"][i], age_h, vol24

    def mid_at(self, ticker: str, t: pd.Timestamp) -> float:
        bid, ask, last, _, _ = self.at(ticker, t)
        return clean_quote(bid, ask)[2] if (bid == bid or ask == ask) else last


MARKET_COLS = ["t", "ticker", "event", "venue", "series", "category", "title", "outcome", "event_title", "exclusive",
               "strike_type", "floor_strike", "cap_strike", "lo", "hi", "yes_bid", "yes_ask", "mid", "last", "spread",
               "volume_24h", "stale", "decision", "hours_to_close", "hours_open", "event_date", "open_time",
               "close_time", "fee_model", "fee_type", "fee_multiplier", "fee_rate", "fee_exponent"]


@register
class MarketFeed(Block):
    kind = "market.feed"
    family = "source"
    summary = "The markets you picked (Kalshi, Polymarket or your CSV), open at each decision time, priced as of then."
    notes = ("Reads the local cache filled by Fetch (or `wt fetch`). Quotes come from the last hourly price that "
             "ended at or before t. Outcomes are held back from every block and reach models only through "
             "ctx.known_outcomes(), after settlement. Which markets and when to decide are set on the strategy "
             "itself (`markets:` and `clock:`).")
    inputs = {}
    outputs = {"out": "markets"}
    params = {
        "stale_hours": Param(6.0, "Flag a quote as stale when its last price is older than this."),
        "max_events": Param(0, "Use only the most recent N events (0 = all). Handy for a quick first run."),
    }

    def prepare(self, run: RunState) -> None:
        g = run.graph
        spec = venues.spec_of(g)
        w = g["window"]
        w0 = w["start"] - dt.timedelta(days=int(w.get("warmup_days", 0)))
        uni, outcomes, quotes = venues.load(spec, w0, w["end"])
        if not len(uni):
            raise RuntimeError(f"no cached markets for {venues.describe(spec)} decided between {w0} and {w['end']}; "
                               "fetch them first")
        if self.p["max_events"]:
            keep = uni.drop_duplicates("event").sort_values("event_date").tail(int(self.p["max_events"]))["event"]
            uni = uni[uni["event"].isin(set(keep))]
        priced = set(quotes["ticker"]) if len(quotes) else set()
        missing = set(uni["event"]) - set(uni.loc[uni["ticker"].isin(priced), "event"])
        if missing:
            run.warn(f"{len(missing)} events have no cached prices and are skipped (fetch again)")
            uni = uni[~uni["event"].isin(missing)]
        run.universe = uni.reset_index(drop=True)
        run.outcomes = outcomes[outcomes["ticker"].isin(set(uni["ticker"]))].reset_index(drop=True)
        run.quotes = quotes
        clk = clockmod.normalize(g)
        sched = clockmod.build_schedule(run.universe, clk, w["start"], w["end"], int(w.get("warmup_days", 0)))
        run.schedule = sched
        self.book = _QuoteBook(quotes)
        self.by_t = {t: grp for t, grp in sched.groupby("t")}
        self.stats.update({"markets": int(len(run.universe)), "events": int(run.universe["event"].nunique()),
                           "decision_times": int(sched["t"].nunique()), "venue": spec.get("venue", "kalshi")})

    def run(self, ctx: Context) -> pd.DataFrame:
        sch = self.by_t.get(ctx.t)
        if sch is None:
            return pd.DataFrame(columns=MARKET_COLS)
        uni = ctx.universe
        rows = uni[uni["event"].isin(set(sch["event"])) & (uni["open_time"] <= ctx.t) & (uni["close_time"] > ctx.t)].copy()
        lab = dict(zip(sch["event"], sch["decision"]))
        bids, asks, mids, lasts, ages, vols = [], [], [], [], [], []
        for tk in rows["ticker"]:
            b, a, last, age, v = self.book.at(tk, ctx.t)
            b2, a2, m2 = clean_quote(b, a)
            if m2 != m2 and last == last:
                m2 = last
            bids.append(b2), asks.append(a2), mids.append(m2), lasts.append(last), ages.append(age), vols.append(v)
        rows["t"] = ctx.t
        rows["yes_bid"], rows["yes_ask"], rows["mid"], rows["last"] = bids, asks, mids, lasts
        rows["spread"] = rows["yes_ask"] - rows["yes_bid"]
        rows["volume_24h"] = vols
        rows["stale"] = [bool(a != a or a > self.p["stale_hours"]) for a in ages]
        rows["decision"] = rows["event"].map(lab)
        rows["hours_to_close"] = (rows["close_time"] - ctx.t).dt.total_seconds() / 3600
        rows["hours_open"] = (ctx.t - rows["open_time"]).dt.total_seconds() / 3600
        rows = rows[rows["mid"].notna()]
        self.bump("rows", len(rows))
        return rows[MARKET_COLS].reset_index(drop=True)


@register
class CsvEvidence(Block):
    kind = "data.csv"
    family = "source"
    summary = "Your own data from a CSV file: any columns, plus when each row became public."
    notes = ("The file needs an `available_at` column (UTC time each row became public) and a key column that "
             "matches the markets: `event`, `ticker` or `event_date`. Rows not yet public at t are dropped.")
    inputs = {"markets": "markets"}
    outputs = {"out": "evidence"}
    params = {
        "path": Param("", "Path to the CSV (relative to the graph file)."),
        "key": Param("event", "Column that matches the markets.", ["event", "ticker", "event_date"]),
    }

    def prepare(self, run: RunState) -> None:
        p = Path(self.p["path"])
        if not p.is_absolute() and run.graph.get("_path"):
            p = Path(run.graph["_path"]).parent / p
        df = pd.read_csv(p)
        if "available_at" not in df.columns:
            raise ValueError(f"data.csv {p}: needs an available_at column")
        df["available_at"] = pd.to_datetime(df["available_at"], utc=True)
        if self.p["key"] == "event_date":
            df["event_date"] = pd.to_datetime(df["event_date"]).dt.date
        self.table = df

    def run(self, ctx: Context, markets: pd.DataFrame) -> pd.DataFrame:
        k = self.p["key"]
        keys = set(markets[k]) if k in markets.columns else set()
        tab = self.table[(self.table["available_at"] <= ctx.t) & (self.table[k].isin(keys))].copy()
        tab["t"] = ctx.t
        self.bump("rows", len(tab))
        return tab.reset_index(drop=True)
