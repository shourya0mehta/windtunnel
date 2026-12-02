"""Venues: where markets come from. Kalshi and Polymarket from their public data, or any market from your CSVs."""
from __future__ import annotations

import datetime as dt

import pandas as pd

from . import csvfile, kalshi, polymarket
from .base import OUTCOME_COLS, QUOTE_COLS, UNIVERSE_COLS, finish_universe, strike_bounds

VENUES = {"kalshi": kalshi, "polymarket": polymarket, "csv": csvfile}
LABELS = {"kalshi": "Kalshi", "polymarket": "Polymarket", "csv": "Your CSV files"}


def get(name: str):
    if name not in VENUES:
        raise ValueError(f"unknown venue {name!r}; one of {sorted(VENUES)}")
    return VENUES[name]


def spec_of(g: dict) -> dict:
    """The graph's markets block, with the graph's path attached for relative files."""
    s = dict(g.get("markets") or {})
    s.setdefault("venue", "kalshi")
    s["_graph_path"] = g.get("_path")
    return s


def describe(spec: dict) -> str:
    v = spec.get("venue", "kalshi")
    parts = []
    for k in ("series", "events"):
        x = spec.get(k)
        if x:
            x = [x] if isinstance(x, str) else list(x)
            parts.append(", ".join(map(str, x[:4])) + (f" and {len(x) - 4} more" if len(x) > 4 else ""))
    if spec.get("tag"):
        parts.append(f"every {spec['tag']} event" + (f" ({spec['market_type']})" if spec.get("market_type") else ""))
    if v == "csv":
        parts.append(str(spec.get("markets", "")))
    return f"{LABELS.get(v, v)} \u00b7 " + ("; ".join(parts) if parts else "nothing chosen yet")


def load(spec: dict, start: dt.date, end: dt.date):
    return get(spec.get("venue", "kalshi")).load(spec, start, end)


def fetch(spec: dict, start: dt.date, end: dt.date, progress=None):
    return get(spec.get("venue", "kalshi")).fetch(spec, start, end, progress=progress)


def search(venue: str, q: str, category: str | None = None, limit: int = 40) -> list[dict]:
    return get(venue).search(q, category=category, limit=limit)


def status(spec: dict) -> dict:
    return get(spec.get("venue", "kalshi")).status(spec)


__all__ = ["VENUES", "LABELS", "get", "spec_of", "describe", "load", "fetch", "search", "status", "UNIVERSE_COLS",
           "OUTCOME_COLS", "QUOTE_COLS", "finish_universe", "strike_bounds"]
