"""Fee math. Kalshi (schedule effective Jul 7, 2026):

    taker fee = roundup(M * 0.07   * C * P * (1 - P))
    maker fee = roundup(M * 0.0175 * C * P * (1 - P))   only on series whose fee_type includes maker fees

C is contracts, P the price in dollars, M the series multiplier. Direct-member balances round up to $0.0001 (a
centicent); the published schedule rounds to the cent. Weather series are fee_type 'quadratic' with M = 1, so
makers pay nothing there. Per contract the taker fee peaks at 1.75 cents at 50 cents.
"""
from __future__ import annotations

import math

TAKER_RATE = 0.07
MAKER_RATE = 0.0175


def _roundup(x: float, unit: float) -> float:
    return math.ceil(round(x / unit, 6)) * unit


def taker_fee(price: float, contracts: float, multiplier: float = 1.0, unit: float = 0.0001) -> float:
    """Dollars for one taker order. price in dollars (0.42), not cents."""
    if contracts <= 0 or not 0 < price < 1:
        return 0.0
    return round(_roundup(multiplier * TAKER_RATE * contracts * price * (1 - price), unit), 4)


def maker_fee(price: float, contracts: float, fee_type: str = "quadratic", multiplier: float = 1.0,
              unit: float = 0.0001) -> float:
    if contracts <= 0 or not 0 < price < 1 or "maker" not in (fee_type or ""):
        return 0.0
    return round(_roundup(multiplier * MAKER_RATE * contracts * price * (1 - price), unit), 4)


def fee(price: float, contracts: float, style: str, fee_type: str = "quadratic", multiplier: float = 1.0,
        unit: float = 0.0001) -> float:
    if style == "make":
        return maker_fee(price, contracts, fee_type, multiplier, unit)
    return taker_fee(price, contracts, multiplier, unit)


def per_contract_taker(price: float, multiplier: float = 1.0, size: int = 100) -> float:
    """Fee per contract at a typical order size; for edge math before the size is known."""
    if not 0 < price < 1:
        return 0.0
    return taker_fee(price, size, multiplier, unit=0.01) / size


# ------------------------------------------------------------------------------------------------ any venue
def polymarket_fee(price: float, contracts: float, style: str, rate: float, exponent: float = 1.0) -> float:
    """Polymarket (Dec 2026 docs): takers pay contracts x rate x (P x (1 - P)) ^ exponent; makers pay nothing.
    Each market carries its own rate and exponent (feeSchedule); fee-free categories have rate 0."""
    if style == "make" or contracts <= 0 or not 0 < price < 1 or not rate:
        return 0.0
    return round(contracts * rate * (price * (1 - price)) ** (exponent or 1.0), 4)


def venue_fee(meta, price: float, contracts: float, style: str) -> float:
    """Fee in dollars for one order, from a universe or markets row (fee_model and its parameters)."""
    model = _get(meta, "fee_model", "kalshi")
    if model == "kalshi":
        return fee(price, contracts, style, _get(meta, "fee_type", "quadratic") or "quadratic",
                   float(_get(meta, "fee_multiplier", 1.0) or 1.0))
    if model == "polymarket":
        return polymarket_fee(price, contracts, style, float(_get(meta, "fee_rate", 0.0) or 0.0),
                              float(_get(meta, "fee_exponent", 1.0) or 1.0))
    if model == "flat":
        return 0.0 if style == "make" else round(contracts * float(_get(meta, "fee_rate", 0.0) or 0.0), 4)
    return 0.0


def per_contract(meta, price: float, style: str = "take", size: int = 100) -> float:
    """Fee per contract at a typical order size, for edge math before the size is known."""
    if not 0 < price < 1:
        return 0.0
    return venue_fee(meta, price, size, style) / size


def _get(meta, key, default):
    try:
        v = meta[key]
    except (KeyError, IndexError, TypeError):
        return default
    if v is None or (isinstance(v, float) and v != v):
        return default
    return v
