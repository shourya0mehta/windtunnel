"""Any other market, from two CSV files you provide (a venue Wind Tunnel has no adapter for, or your own data).

markets.csv, one row per market:
    ticker, event, title, open_time, close_time, result     (result: yes/no or 1/0)
    optional: outcome, category, settle_time, exclusive (true when the event's markets are mutually exclusive)
prices.csv, one row per market per time:
    ticker, time, and either price or bid and ask; optional volume

In the graph: markets: {venue: csv, markets: my_markets.csv, prices: my_prices.csv, half_spread: 0.01}
Paths are relative to the graph file.
"""
from __future__ import annotations

import datetime as dt
import math
from pathlib import Path

import pandas as pd

from .base import Progress, finish_universe


def _path(p: str, base: str | None) -> Path:
    q = Path(p)
    return q if q.is_absolute() or not base else Path(base).parent / q


def search(q: str, category: str | None = None, limit: int = 40) -> list[dict]:
    return []


def fetch(spec: dict, start: dt.date, end: dt.date, progress: Progress = None, **_) -> dict:
    return {"note": "CSV markets are read from your files; nothing to fetch"}


def load(spec: dict, start: dt.date, end: dt.date) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    base = spec.get("_graph_path")
    m = pd.read_csv(_path(spec["markets"], base))
    need = {"ticker", "event", "close_time", "result"} - set(m.columns)
    if need:
        raise ValueError(f"markets CSV needs columns {sorted(need)}")
    m["open_time"] = pd.to_datetime(m.get("open_time", m["close_time"]), utc=True)
    m["close_time"] = pd.to_datetime(m["close_time"], utc=True)
    m["settle_time"] = pd.to_datetime(m["settle_time"], utc=True) if "settle_time" in m else m["close_time"]
    r = m["result"].astype(str).str.lower().map({"yes": 1.0, "1": 1.0, "1.0": 1.0, "true": 1.0, "no": 0.0,
                                                  "0": 0.0, "0.0": 0.0, "false": 0.0})
    m["venue"] = spec.get("name", "csv")
    m["series"] = m.get("series", m["event"])
    if "exclusive" in m:
        m["exclusive"] = m["exclusive"].astype(str).str.lower().isin(["true", "1", "yes"])
    m["fee_model"] = "flat" if spec.get("taker_fee") else "none"
    m["fee_rate"] = float(spec.get("taker_fee", 0.0))
    m["event_date"] = m["settle_time"].dt.date
    uni = m[(m["event_date"] >= start) & (m["event_date"] <= end)].copy()
    outcomes = pd.DataFrame({"ticker": uni["ticker"], "event": uni["event"], "result": r.loc[uni.index],
                             "value": math.nan, "settle_time": uni["settle_time"]}).reset_index(drop=True)
    p = pd.read_csv(_path(spec["prices"], base))
    p["end"] = pd.to_datetime(p["time"], utc=True)
    hs = float(spec.get("half_spread", 0.01))
    if "bid" in p and "ask" in p:
        bid, ask = p["bid"].astype(float), p["ask"].astype(float)
        price = p["price"].astype(float) if "price" in p else (bid + ask) / 2
    else:
        price = p["price"].astype(float)
        bid, ask = (price - hs).clip(0.001, 0.999), (price + hs).clip(0.001, 0.999)
    q = pd.DataFrame({"ticker": p["ticker"], "end": p["end"], "yes_bid_close": bid, "yes_ask_close": ask,
                      "price_close": price, "price_low": price, "price_high": price, "yes_ask_low": ask,
                      "yes_bid_high": bid, "volume": p["volume"].astype(float) if "volume" in p else math.nan})
    return finish_universe(uni.drop(columns=["result"])), outcomes, q[q["ticker"].isin(set(uni["ticker"]))]


def status(spec: dict) -> dict:
    base = spec.get("_graph_path")
    return {"markets_file": _path(spec.get("markets", ""), base).exists(),
            "prices_file": _path(spec.get("prices", ""), base).exists()}
