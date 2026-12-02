"""What every venue hands the engine: a universe of markets, their outcomes, and their price history.

A venue module (kalshi, polymarket, csvfile) implements:

    search(q, category=None, limit=40) -> list[dict]     # for the studio's market picker
    fetch(spec, start, end, progress=None) -> dict       # fill the local cache (public data only)
    load(spec, start, end) -> (universe, outcomes, quotes)

`spec` is the graph's `markets:` block, e.g. {venue: kalshi, series: [KXFED]} or {venue: polymarket, events: [..]}.

Universe (one row per market, no outcomes in it):
    venue, ticker, event, series, category, title, outcome, event_title, event_date, open_time, close_time,
    settle_time, strike_type, floor_strike, cap_strike, lo, hi, exclusive, fee_model, fee_type, fee_multiplier,
    fee_rate, fee_exponent, rules
Outcomes: ticker, event, result (1 yes, 0 no), value, settle_time
Quotes (one row per market per period, newest last): ticker, end, yes_bid_close, yes_ask_close, price_close,
    price_low, price_high, yes_ask_low, yes_bid_high, volume

`exclusive` marks an event whose markets are mutually exclusive (exactly one resolves Yes: candidates, brackets).
Those are scored and normalized together; every other market is a binary question scored on its own.
"""
from __future__ import annotations

import math
from typing import Any, Callable

import numpy as np
import pandas as pd

UNIVERSE_COLS = ["venue", "ticker", "event", "series", "category", "title", "outcome", "event_title", "event_date",
                 "open_time", "close_time", "settle_time", "strike_type", "floor_strike", "cap_strike", "lo", "hi",
                 "exclusive", "fee_model", "fee_type", "fee_multiplier", "fee_rate", "fee_exponent", "rules"]
OUTCOME_COLS = ["ticker", "event", "result", "value", "settle_time"]
QUOTE_COLS = ["ticker", "end", "yes_bid_close", "yes_ask_close", "price_close", "price_low", "price_high",
              "yes_ask_low", "yes_bid_high", "volume"]

Progress = Callable[[str], None] | None


def num(x: Any) -> float:
    if x is None or x == "":
        return math.nan
    try:
        return float(x)
    except (TypeError, ValueError):
        return math.nan


def ts(x: Any) -> pd.Timestamp | None:
    if x is None or x == "" or (isinstance(x, float) and math.isnan(x)):
        return None
    t = pd.Timestamp(x)
    return t.tz_convert("UTC") if t.tzinfo else t.tz_localize("UTC")


def strike_bounds(strike_type: Any, floor: Any, cap: Any) -> tuple[float, float]:
    """Where Yes lives on the number line, venue-neutral: between -> [floor, cap]; greater -> (floor, inf);
    less -> (-inf, cap). Models that know the reporting step (whole degrees, tenths of a percent) widen these;
    see blocks.base.region_probs."""
    st = str(strike_type or "")
    fl, cp = num(floor), num(cap)
    if st == "between":
        return fl, cp
    if st in ("greater", "greater_or_equal"):
        return fl, math.inf
    if st in ("less", "less_or_equal"):
        return -math.inf, cp
    return math.nan, math.nan


def infer_exclusive(markets: pd.DataFrame) -> bool:
    """For a venue that does not say: an event is exclusive when its strikes tile the number line (one 'less',
    one 'greater', 'between' brackets in the middle, no overlaps). Threshold ladders ('above 2%', 'above 3%')
    overlap, so they are not."""
    if len(markets) < 2 or "strike_type" not in markets.columns:
        return False
    st = markets["strike_type"].astype(str)
    if not ((st == "less").sum() == 1 and (st == "greater").sum() == 1 and st.isin(["less", "greater", "between"]).all()):
        return False
    m = markets.assign(_lo=markets["lo"].astype(float), _hi=markets["hi"].astype(float)).sort_values("_lo")
    lo, hi = m["_lo"].to_numpy(), m["_hi"].to_numpy()
    return bool(np.isneginf(lo[0]) and np.isposinf(hi[-1]) and np.all(hi[:-1] <= lo[1:]))


def finish_universe(uni: pd.DataFrame) -> pd.DataFrame:
    """Fill missing columns with neutral defaults and fix types, so blocks can rely on the schema."""
    uni = uni.copy()
    defaults = {"venue": "", "series": "", "category": "", "title": "", "outcome": "", "event_title": "",
                "strike_type": "", "floor_strike": math.nan, "cap_strike": math.nan, "exclusive": False,
                "fee_model": "none", "fee_type": "", "fee_multiplier": 1.0, "fee_rate": 0.0, "fee_exponent": 1.0,
                "rules": ""}
    for k, v in defaults.items():
        if k not in uni.columns:
            uni[k] = v
    for k in ("open_time", "close_time", "settle_time"):
        uni[k] = pd.to_datetime(uni[k], utc=True)
    if "event_date" not in uni.columns or uni["event_date"].isna().any():
        ed = uni["settle_time"].fillna(uni["close_time"]).dt.date
        uni["event_date"] = uni["event_date"].where(uni["event_date"].notna(), ed) if "event_date" in uni else ed
    b = [strike_bounds(a, f, c) for a, f, c in zip(uni["strike_type"], uni["floor_strike"], uni["cap_strike"])]
    uni["lo"] = [x[0] for x in b]
    uni["hi"] = [x[1] for x in b]
    uni["exclusive"] = uni["exclusive"].fillna(False).astype(bool)
    for k in ("title", "outcome", "event_title", "category", "series", "rules", "strike_type"):
        uni[k] = uni[k].fillna("").astype(str)
    return uni[UNIVERSE_COLS + [c for c in uni.columns if c not in UNIVERSE_COLS]].reset_index(drop=True)


def empty_quotes() -> pd.DataFrame:
    return pd.DataFrame(columns=QUOTE_COLS)


def window_filter(uni: pd.DataFrame, start, end) -> pd.DataFrame:
    """Markets whose outcome is decided in [start, end] (by event date)."""
    return uni[(uni["event_date"] >= start) & (uni["event_date"] <= end)]
