"""Transforms: pure calculations on what is already known at t. Deterministic and cheap."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .base import Block, Context, Param, RunState, register
from .sources import _QuoteBook


@register
class MarketFeatures(Block):
    kind = "transform.market_features"
    family = "transform"
    summary = "Features from each market's own price history: recent move, choppiness, volume, spread, time left."
    notes = ("All computed from prices that ended at or before t, so they are evidence public at t. Columns: "
             "move (change in mid over `lookback_hours`), move_short (over a quarter of that), volatility (spread of "
             "hourly changes), volume_24h, spread, hours_to_close, mid, rank (1 = favourite within its event), "
             "logit_mid. Feed them to model.logistic or a gate.")
    inputs = {"markets": "markets"}
    outputs = {"out": "evidence"}
    params = {"lookback_hours": Param(24.0, "How far back the move is measured.")}

    def prepare(self, run: RunState) -> None:
        self.book = _QuoteBook(run.quotes)

    def run(self, ctx: Context, markets: pd.DataFrame) -> pd.DataFrame:
        cols = ["t", "ticker", "event", "available_at", "mid", "move", "move_short", "volatility", "volume_24h",
                "spread", "hours_to_close", "rank", "logit_mid"]
        if not len(markets):
            return pd.DataFrame(columns=cols)
        L = float(self.p["lookback_hours"])
        out = markets[["t", "ticker", "event", "mid", "volume_24h", "spread", "hours_to_close"]].copy()
        then = [self.book.mid_at(tk, ctx.t - pd.Timedelta(hours=L)) for tk in out["ticker"]]
        short = [self.book.mid_at(tk, ctx.t - pd.Timedelta(hours=max(L / 4, 1))) for tk in out["ticker"]]
        out["move"] = out["mid"].to_numpy(float) - np.asarray(then, dtype=float)
        out["move_short"] = out["mid"].to_numpy(float) - np.asarray(short, dtype=float)
        vol = []
        for tk in out["ticker"]:
            pts = [self.book.mid_at(tk, ctx.t - pd.Timedelta(hours=h)) for h in np.linspace(0, L, 7)]
            d = np.diff(np.asarray(pts, dtype=float))
            vol.append(float(np.nanstd(d)) if np.isfinite(d).sum() >= 2 else np.nan)
        out["volatility"] = vol
        out["rank"] = out.groupby("event")["mid"].rank(ascending=False, method="first")
        p = out["mid"].clip(0.005, 0.995)
        out["logit_mid"] = np.log(p / (1 - p))
        out["available_at"] = ctx.t
        self.bump("rows", len(out))
        return out[cols]
