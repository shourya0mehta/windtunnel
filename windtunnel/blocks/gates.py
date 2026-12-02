"""Gates: checks a market must pass before an edge counts as real. A gate passes a belief through and drops the
rows that fail, and counts why, so the report can show what each gate kept out.

The gates come from a prediction-market desk's checklist (liquidity, rule clarity, fresh data, model vs market
explained, time to resolution) and from a live bot's liquid-book rule (mean spread at most 10 cents and mids summing
0.90 to 1.25).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .base import Block, Context, Param, register


class _Gate(Block):
    family = "gate"
    outputs = {"out": "belief"}

    def keep(self, belief: pd.DataFrame, ok: pd.Series, reason: str) -> pd.DataFrame:
        ok = ok.reindex(belief.index).fillna(False).astype(bool)
        self.bump("passed", int(ok.sum()))
        self.bump(f"failed: {reason}", int((~ok).sum()))
        return belief[ok].reset_index(drop=True)


def _join(belief: pd.DataFrame, markets: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    keep = ["t", "ticker"] + [c for c in cols if c in markets.columns and c not in belief.columns]
    return belief.merge(markets[keep], on=["t", "ticker"], how="left")


@register
class LiquidityGate(_Gate):
    kind = "gate.liquidity"
    summary = "Keeps markets with a tight book (and, for exclusive events, prices that add up sensibly)."
    inputs = {"belief": "belief", "markets": "markets"}
    params = {
        "max_spread": Param(0.10, "Widest bid-ask spread allowed (dollars)."),
        "event_mean_spread": Param(False, "Judge the spread as the event's mean rather than per market."),
        "msum_lo": Param(0.90, "Lowest allowed sum of an event's mids."),
        "msum_hi": Param(1.25, "Highest allowed sum of an event's mids."),
        "min_volume_24h": Param(0.0, "Contracts traded in the last 24 hours."),
    }

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief):
            return belief
        m = markets.copy()
        m["spread_v"] = m["spread"].fillna(1.0)
        ev = m.groupby(["t", "event"]).agg(mean_spread=("spread_v", "mean"), msum=("mid", "sum"),
                                           n=("ticker", "count")).reset_index()
        m = m.merge(ev, on=["t", "event"], how="left")
        spread = m["mean_spread"] if self.p["event_mean_spread"] else m["spread_v"]
        ladder = (m["n"] > 1) & (m["exclusive"].fillna(False).astype(bool) if "exclusive" in m.columns else True)
        ok = (spread <= self.p["max_spread"]) & (
            ~ladder | m["msum"].between(self.p["msum_lo"], self.p["msum_hi"])) & (
            m.get("volume_24h", pd.Series(0, index=m.index)).fillna(0) >= self.p["min_volume_24h"])
        okmap = dict(zip(zip(m["t"], m["ticker"]), ok))
        mask = pd.Series([okmap.get((t, tk), False) for t, tk in zip(belief["t"], belief["ticker"])],
                         index=belief.index)
        return self.keep(belief, mask, "thin or odd book")


@register
class DivergenceGate(_Gate):
    kind = "gate.divergence"
    summary = "Drops beliefs too far from the market unless something explains the gap."
    notes = ("The desk's rule: a model more than 12 points from the market is more likely wrong than the market, "
             "unless a written reason (a ledger entry) explains it. Unexplained divergence caps a verdict.")
    inputs = {"belief": "belief", "markets": "markets"}
    params = {"max_gap": Param(0.12, "Largest |belief - market mid| allowed without an explanation."),
              "explained_col": Param("shift", "A belief column that, when non-zero, counts as an explanation.")}

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief):
            return belief
        b = _join(belief, markets, ["mid"])
        gap = (b["p"] - b["mid"]).abs()
        explained = b[self.p["explained_col"]].fillna(0).ne(0) if self.p["explained_col"] in b.columns else False
        ok = (gap <= self.p["max_gap"]) | explained
        ok.index = belief.index
        return self.keep(belief, ok, "unexplained gap to market")


@register
class HorizonGate(_Gate):
    kind = "gate.horizon"
    summary = "Keeps markets that resolve within a time window."
    inputs = {"belief": "belief", "markets": "markets"}
    params = {"max_hours": Param(45 * 24.0, "Most hours to close (desk default 45 days)."),
              "min_hours": Param(0.0, "Fewest hours to close (skip the last minutes).")}

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief):
            return belief
        b = _join(belief, markets, ["hours_to_close"])
        ok = b["hours_to_close"].between(self.p["min_hours"], self.p["max_hours"])
        ok.index = belief.index
        return self.keep(belief, ok, "outside the time window")


@register
class PriceBandGate(_Gate):
    kind = "gate.price_band"
    summary = "Keeps markets whose price sits inside a band (to skip long shots, or to target them)."
    inputs = {"belief": "belief", "markets": "markets"}
    params = {"min_price": Param(0.10, "Lowest mid allowed."), "max_price": Param(0.90, "Highest mid allowed.")}

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief):
            return belief
        b = _join(belief, markets, ["mid"])
        ok = b["mid"].between(self.p["min_price"], self.p["max_price"])
        ok.index = belief.index
        return self.keep(belief, ok, "outside the price band")


@register
class FreshnessGate(_Gate):
    kind = "gate.freshness"
    summary = "Keeps events whose newest evidence is recent enough."
    inputs = {"belief": "belief", "evidence": "evidence"}
    params = {"max_age_hours": Param(6.0, "Oldest the newest evidence may be (desk default 6 hours).")}

    def run(self, ctx: Context, belief: pd.DataFrame, evidence: pd.DataFrame) -> pd.DataFrame:
        if not len(belief):
            return belief
        if not len(evidence) or "event" not in evidence.columns:
            return self.keep(belief, pd.Series(False, index=belief.index), "no evidence")
        newest = pd.to_datetime(evidence["available_at"], utc=True).groupby(evidence["event"]).max()
        age = (ctx.t - belief["event"].map(newest)).dt.total_seconds() / 3600
        ok = age <= self.p["max_age_hours"]
        return self.keep(belief, ok, "stale evidence")


@register
class StaleQuoteGate(_Gate):
    kind = "gate.stale_quote"
    summary = "Drops markets whose quote is stale (no candle for a while)."
    notes = "Desk lesson: a market's summary bid and ask can be weeks old while the book is live; trust fresh quotes."
    inputs = {"belief": "belief", "markets": "markets"}
    params = {}

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief):
            return belief
        b = _join(belief, markets, ["stale"])
        ok = ~b["stale"].fillna(True).astype(bool)
        ok.index = belief.index
        return self.keep(belief, ok, "stale quote")


@register
class KeywordGate(_Gate):
    kind = "gate.keyword"
    summary = "Keeps (or drops) markets whose title or outcome mentions any of your words."
    inputs = {"belief": "belief", "markets": "markets"}
    params = {
        "words": Param([], "Words or phrases, any of which must appear (case does not matter)."),
        "mode": Param("keep", "Keep the matches or drop them.", ["keep", "drop"]),
    }

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief) or not self.p["words"]:
            return belief
        b = _join(belief, markets, ["title", "outcome", "event_title"])
        hay = (b.get("title", "").fillna("").astype(str) + " " + b.get("outcome", "").fillna("").astype(str) + " "
               + b.get("event_title", "").fillna("").astype(str)).str.lower()
        hit = pd.Series(False, index=b.index)
        for w in self.p["words"]:
            hit |= hay.str.contains(str(w).lower(), regex=False)
        ok = hit if self.p["mode"] == "keep" else ~hit
        return self.keep(belief, ok, "words" if self.p["mode"] == "keep" else "excluded words")
