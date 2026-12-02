"""Typed wires. Every connection in a graph carries exactly one of these, as a pandas DataFrame.

    markets   what is open at decision time t, with the quote as of t
    evidence  any outside data, every row stamped with when it became public (available_at <= t)
    belief    a probability per market: p, and optionally a range, a reason and a contamination flag
    orders    what to do about it: side, take or make, price, contracts, edge

Prediction markets price probabilities, so the belief wire is the common currency: a weather formula, a trained
model and an AI analyst all output one, which is what lets them be swapped, stacked and scored the same way.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


class WireError(ValueError):
    pass


class LookaheadError(WireError):
    """A block produced evidence that was not public yet at decision time."""


@dataclass(frozen=True)
class Wire:
    name: str
    required: tuple[str, ...]
    optional: tuple[str, ...]
    meaning: str

    def check(self, df: pd.DataFrame, where: str) -> pd.DataFrame:
        if not isinstance(df, pd.DataFrame):
            raise WireError(f"{where}: expected a {self.name} table, got {type(df).__name__}")
        missing = [c for c in self.required if c not in df.columns]
        if missing:
            raise WireError(f"{where}: {self.name} wire is missing columns {missing}")
        return df


WIRES: dict[str, Wire] = {
    "markets": Wire(
        "markets",
        ("t", "ticker", "event", "yes_bid", "yes_ask", "mid"),
        ("venue", "series", "category", "title", "outcome", "event_title", "exclusive", "strike_type", "floor_strike",
         "cap_strike", "lo", "hi", "last", "spread", "volume_24h", "stale", "decision", "hours_to_close",
         "hours_open", "event_date", "open_time", "close_time", "fee_model", "fee_type", "fee_multiplier",
         "fee_rate", "fee_exponent"),
        "Markets open at decision time t, with the bid and ask as of t (never later).",
    ),
    "evidence": Wire(
        "evidence",
        ("t", "available_at"),
        ("ticker", "event", "event_date", "series"),
        "Outside data, or features computed from the past. Every row says when it became public, and the runner "
        "refuses any row from after t.",
    ),
    "belief": Wire(
        "belief",
        ("t", "ticker", "event", "p"),
        ("p_lo", "p_hi", "why", "contaminated", "source", "exclusive"),
        "A probability that each market resolves Yes, with optional range, reasoning and contamination flag.",
    ),
    "orders": Wire(
        "orders",
        ("t", "ticker", "event", "side", "style", "price", "contracts"),
        ("action", "fair", "edge", "reason", "expires"),
        "Orders to simulate: action buy|sell (default buy), side yes|no, style take|make, limit price in dollars, "
        "contracts.",
    ),
}


def wire(name: str) -> Wire:
    if name not in WIRES:
        raise WireError(f"unknown wire type {name!r}; known: {sorted(WIRES)}")
    return WIRES[name]


def check_evidence_fence(df: pd.DataFrame, t: pd.Timestamp, where: str) -> None:
    """The lookahead fence: evidence must have been public at decision time."""
    if not len(df):
        return
    late = df[pd.to_datetime(df["available_at"], utc=True) > t]
    if len(late):
        ex = late.iloc[0]
        raise LookaheadError(
            f"{where}: {len(late)} evidence rows were not public yet at {t:%Y-%m-%d %H:%M} UTC "
            f"(first: available_at {pd.Timestamp(ex['available_at']):%Y-%m-%d %H:%M}). "
            "Filter by available_at <= ctx.t in the block.")


def empty(name: str, extra: tuple[str, ...] = ()) -> pd.DataFrame:
    return pd.DataFrame(columns=list(wire(name).required) + list(extra))
