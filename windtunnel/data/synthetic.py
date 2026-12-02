"""Synthetic markets for tests and demos: a fake daily-high series whose truth is known.

Nothing here is market data. It writes into the cache folder you point WINDTUNNEL_CACHE at, in the same layout
`wt fetch` uses, plus a CSV of fake forecasts, so the whole pipeline runs offline.

The setup: true high ~ Normal(seasonal mean, 3). A forecast sees the truth with noise sd 2 and a +1 bias. The
market sees its own, independent signal (noise sd 2.5, same bias), is too unsure of it (sd 3.2) and quotes a cent
or two either side of its mid. So the forecast carries information the market lacks, and a pool should find it.
"""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import cache
from ..blocks.base import bracket_probs, sigmoid

SERIES = "KXSYNTH"


def build(start: dt.date, days: int, seed: int = 3, series: str = SERIES, csv_path: str | Path | None = None) -> dict:
    rng = np.random.default_rng(seed)
    markets, candles, fc = [], [], []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        mean = 72 + 8 * math.sin(2 * math.pi * (d.timetuple().tm_yday - 100) / 365)
        truth = int(round(rng.normal(mean, 3)))
        f = truth + 1.0 + rng.normal(0, 2)
        center = int(round(f))
        edges = [center - 4, center - 2, center, center + 2, center + 4]
        brackets = [(-math.inf, edges[0] - 1), (edges[0], edges[0] + 1), (edges[1], edges[1] + 1), (edges[2], edges[2] + 1),
                    (edges[3], edges[3] + 1), (edges[4], math.inf)]
        ev = f"{series}-{d:%y}{d.strftime('%b').upper()}{d:%d}"
        open_t = pd.Timestamp(d, tz="UTC") - pd.Timedelta(hours=9)
        close_t = pd.Timestamp(d, tz="UTC") + pd.Timedelta(hours=29)
        settle_t = close_t + pd.Timedelta(hours=7)
        fc.append({"event": ev, "event_date": d.isoformat(), "nbm_high": round(f, 1), "nbm_sd": 2.0,
                   "forecast": round(f, 1), "forecast_sd": 2.0,
                   "available_at": (open_t + pd.Timedelta(hours=1)).isoformat()})
        lo = np.array([b[0] for b in brackets], float)
        hi = np.array([b[1] for b in brackets], float)
        market_signal = truth + 1.0 + rng.normal(0, 2.5)
        m = bracket_probs(lo, hi, market_signal, 3.2)
        for k, (a, b) in enumerate(brackets):
            tk = f"{ev}-B{k}"
            res = 1.0 if a <= truth <= b else 0.0
            st = "between" if math.isfinite(a) and math.isfinite(b) else ("less" if not math.isfinite(a) else "greater")
            markets.append({"ticker": tk, "event": ev, "series": series, "event_date": d, "title": f"High on {d}",
                            "outcome": f"{a} to {b}", "strike_type": st,
                            # Kalshi's convention: 'less cap c' means below c, 'greater floor f' means above f
                            "floor_strike": (a - 1 if st == "greater" else a) if math.isfinite(a) else math.nan,
                            "cap_strike": (b + 1 if st == "less" else b) if math.isfinite(b) else math.nan,
                            "open_time": open_t, "close_time": close_t, "settlement_ts": settle_t, "result": res,
                            "expiration_value": float(truth), "volume": 500.0, "rules": "Synthetic.",
                            "tier": "historical"})
            for hh in range(1, 39):
                end = open_t + pd.Timedelta(hours=hh)
                mid = float(np.clip(m[k] + rng.normal(0, 0.01), 0.01, 0.99))
                half = 0.01 + 0.01 * rng.random()
                bid, ask = max(0.0, round(mid - half, 2)), min(1.0, round(mid + half, 2))
                lowp = max(0.01, round(mid - 0.03 * rng.random(), 2))
                candles.append({"ticker": tk, "end": end, "yes_bid_open": bid, "yes_bid_high": bid, "yes_bid_low": bid,
                                "yes_bid_close": bid, "yes_ask_open": ask, "yes_ask_high": ask, "yes_ask_low": ask,
                                "yes_ask_close": ask, "price_open": mid, "price_high": min(0.99, mid + 0.02),
                                "price_low": lowp, "price_close": mid, "price_mean": mid, "price_previous": mid,
                                "volume": float(rng.integers(0, 400)), "open_interest": 1000.0})
    mk = pd.DataFrame(markets)
    cd = pd.DataFrame(candles)
    _write(series, mk, cd, "Synthetic weather", exclusive=True)
    fdf = pd.DataFrame(fc)
    if csv_path:
        fdf.to_csv(csv_path, index=False)
    return {"markets": mk, "candles": cd, "forecasts": fdf}


def _write(series: str, mk: pd.DataFrame, cd: pd.DataFrame, category: str, exclusive: bool) -> None:
    from ..venues.kalshi import candles_path, events_path, markets_path
    cache.write_parquet(mk, markets_path(series))
    for ev, g in cd.assign(event=cd["ticker"].str.rsplit("-", n=1).str[0]).groupby("event"):
        cache.write_parquet(g.drop(columns=["event"]), candles_path(series, ev, 60))
    cache.write_json({"series": series, "fee_type": "quadratic", "fee_multiplier": 1.0, "category": category},
                     cache.path("kalshi", "series", f"{series}.json"))
    cache.write_json({ev: {"title": f"Synthetic {ev}", "exclusive": exclusive, "category": category}
                      for ev in mk["event"].unique()}, events_path(series))


def build_binary(start: dt.date, days: int, seed: int = 5, series: str = "KXSYNB") -> dict:
    """Synthetic threshold markets ('above X'), each its own Yes/No question, priced with a long-shot bias: the
    market says sigmoid(0.7 * true log-odds + 0.15), so cheap outcomes look likelier than they are. A recalibrated
    market should beat the raw one, and buying No on long shots should pay a little."""
    rng = np.random.default_rng(seed)
    markets, candles = [], []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        ev = f"{series}-{d:%y}{d.strftime('%b').upper()}{d:%d}"
        open_t = pd.Timestamp(d, tz="UTC") - pd.Timedelta(days=3)
        close_t = pd.Timestamp(d, tz="UTC") + pd.Timedelta(hours=20)
        level = rng.normal(0, 1)
        for k, thr in enumerate([-1.5, -0.5, 0.5, 1.5]):
            tk = f"{ev}-T{k}"
            true_p = float(1 - 0.5 * (1 + math.erf((thr - 0.6 * level) / (0.8 * math.sqrt(2)))))
            res = 1.0 if rng.random() < true_p else 0.0
            lo = math.log(max(true_p, 1e-4) / max(1 - true_p, 1e-4))
            mkt = float(np.clip(sigmoid(0.7 * lo + 0.15), 0.02, 0.98))
            markets.append({"ticker": tk, "event": ev, "series": series, "event_date": d, "title": f"Index above {thr}?",
                            "outcome": f"Above {thr}", "strike_type": "greater", "floor_strike": thr,
                            "cap_strike": math.nan, "open_time": open_t, "close_time": close_t,
                            "settlement_ts": close_t + pd.Timedelta(hours=2), "result": res,
                            "expiration_value": math.nan, "volume": 300.0, "rules": "Synthetic.", "tier": "historical"})
            for hh in range(1, 3 * 24 + 20, 3):
                end = open_t + pd.Timedelta(hours=hh)
                mid = float(np.clip(mkt + rng.normal(0, 0.015), 0.01, 0.99))
                bid, ask = round(max(0.01, mid - 0.01), 2), round(min(0.99, mid + 0.01), 2)
                candles.append({"ticker": tk, "end": end, "yes_bid_close": bid, "yes_ask_close": ask,
                                "yes_bid_high": bid, "yes_ask_low": ask, "price_close": mid, "price_low": mid - 0.01,
                                "price_high": mid + 0.01, "volume": float(rng.integers(0, 200))})
    mk, cd = pd.DataFrame(markets), pd.DataFrame(candles)
    _write(series, mk, cd, "Synthetic index", exclusive=False)
    return {"markets": mk, "candles": cd}
