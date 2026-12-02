"""Calibrators: fix a belief's known biases before anything is compared to it."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ._binary import BinaryPool
from ._pool import PoolModel
from .base import Block, Context, Param, normalize_events, register

BELIEF_COLS = ["t", "ticker", "event", "p", "why", "source"]
EXTRA = ["lo", "hi", "exclusive"]


def merge_markets(markets: pd.DataFrame, belief: pd.DataFrame, name: str) -> pd.DataFrame:
    """Market context (event shape, decision label, time left) joined to a belief as column `name`."""
    cols = ["t", "ticker", "event"] + [c for c in ("lo", "hi", "exclusive", "decision", "hours_to_close")
                                       if c in markets.columns]
    m = markets[cols].copy()
    if "exclusive" not in m.columns:
        m["exclusive"] = False
    if "hours_to_close" not in m.columns:
        m["hours_to_close"] = 24.0
    return m.merge(belief[["t", "ticker", "p"]].rename(columns={"p": name}), on=["t", "ticker"], how="inner")


merge_ladder = merge_markets   # v0.1 name


class ShapeSplit:
    """One model per market shape: the multinomial pool for exclusive events, the binary pool for the rest."""

    def __init__(self, use_f: bool, p: dict, use_tilt: bool = False):
        self.ex = PoolModel(use_f, use_tilt, p["window_days"], p["refit_days"], p["min_events"], p["lag_days"],
                            p["per_decision"], p["strength"], [1.0, 0.0] if use_f else [1.0])
        self.bi = BinaryPool(use_f, p["window_days"], p["refit_days"], p["min_events"], p["lag_days"],
                             p["per_decision"], p["strength"])

    def due(self, t) -> bool:
        return self.ex.due(t) or self.bi.due(t)

    def refit(self, t, hist: pd.DataFrame | None, outcomes: pd.DataFrame) -> None:
        if hist is None or not len(hist):
            self.ex.last_fit = self.bi.last_fit = t
            return
        ex = hist["exclusive"].fillna(False).astype(bool)
        self.ex.refit(t, hist[ex], outcomes)
        self.bi.refit(t, hist[~ex], outcomes)

    def predict(self, cur: pd.DataFrame) -> pd.Series:
        ex = cur["exclusive"].fillna(False).astype(bool)
        out = pd.Series(np.nan, index=cur.index)
        if ex.any():
            c = cur[ex].sort_values(["t", "event", "lo"])
            out.loc[c.index] = self.ex.predict(c)
        if (~ex).any():
            out.loc[cur.index[~ex]] = self.bi.predict(cur[~ex])
        return out

    def fitted(self, cur: pd.DataFrame) -> bool:
        return bool(self.ex.w) or self.bi.fitted()

    def history(self) -> list[dict]:
        return ([{"shape": "exclusive", **h} for h in self.ex.history[-6:]] +
                [{"shape": "binary", **h} for h in self.bi.history[-6:]])


@register
class CalibrateMarket(Block):
    kind = "calibrate.market"
    family = "calibrate"
    summary = "The market corrected for its own habits (long shots, certainty, time left). The default bar."
    notes = ("Exclusive events (brackets, candidates): p_b ∝ m_b^α · exp(θ·z_b + κ·z_b²), the pool with no "
             "forecast. Binary markets: logit p = a + b·logit(m) + c·logit(m)·time-left. Both fit walk-forward by "
             "maximum likelihood on settled markets (trailing window, weekly refit, per decision time), pulled "
             "toward trusting the market. The bar for any model is this, never a raw forecast or the raw market.")
    inputs = {"markets": "markets", "market": "belief"}
    outputs = {"out": "belief"}
    params = {
        "window_days": Param(120, "Training window."),
        "refit_days": Param(7, "Refit cadence."),
        "lag_days": Param(2.0, "Leave out decisions this recent (their markets may not have settled)."),
        "min_events": Param(30, "Settled events needed for a fit; until then the market passes through."),
        "per_decision": Param(True, "Fit separate weights for each decision time."),
        "strength": Param(1.0, "Pull toward the plain market."),
    }

    def __init__(self, node_id, params, run):
        super().__init__(node_id, params, run)
        self.model = ShapeSplit(False, self.p)

    def run(self, ctx: Context, markets: pd.DataFrame, market: pd.DataFrame) -> pd.DataFrame:
        cur = merge_markets(markets, market, "m")
        if not len(cur):
            return pd.DataFrame(columns=BELIEF_COLS)
        if self.model.due(ctx.t):
            past = ctx.past_inputs()
            hist = merge_markets(past["markets"], past["market"], "m") if "markets" in past and "market" in past \
                else None
            self.model.refit(ctx.t, hist, ctx.known_outcomes())
        cur["p"] = self.model.predict(cur).clip(1e-4, 1 - 1e-4)
        cur = normalize_events(cur)
        cur["why"] = "recalibrated market" if self.model.fitted(cur) else "market (not enough settled markets yet)"
        cur["source"] = self.id
        self.stats["weights"] = self.model.history()
        return cur[BELIEF_COLS + EXTRA]


@register
class CalibrateTable(Block):
    kind = "calibrate.table"
    family = "calibrate"
    summary = "Maps a probability to how often it actually came true, learned from settled markets."
    notes = ("From a prediction-market desk's method: bucket past prices, shrink each bucket toward the diagonal by "
             "n/(n+100), make it monotone (pool adjacent violators), then interpolate. Walk-forward on settled "
             "markets only. The classic use: long shots priced at 5 cents that win 2% of the time.")
    inputs = {"belief": "belief"}
    outputs = {"out": "belief"}
    params = {
        "buckets": Param(10, "Number of equal-width price buckets."),
        "min_n": Param(20, "Smallest bucket used."),
        "shrink": Param(100.0, "Shrink toward the diagonal by n/(n+shrink)."),
        "window_days": Param(365, "Training window."),
        "refit_days": Param(7, "Refit cadence."),
    }

    def __init__(self, node_id, params, run):
        super().__init__(node_id, params, run)
        self.table = None
        self.last_fit = None

    def _fit(self, ctx: Context) -> None:
        self.last_fit = ctx.t
        past = ctx.past_inputs().get("belief")
        if past is None:
            return
        past = past[past["t"] >= ctx.t - pd.Timedelta(days=self.p["window_days"])]
        d = past.merge(ctx.known_outcomes()[["ticker", "result"]], on="ticker")
        if len(d) < self.p["min_n"] * 3:
            return
        k = self.p["buckets"]
        d["b"] = np.minimum((d["p"] * k).astype(int), k - 1)
        g = d.groupby("b").agg(x=("p", "mean"), y=("result", "mean"), n=("p", "size")).reset_index()
        g = g[g["n"] >= self.p["min_n"]].sort_values("x")
        if len(g) < 3:
            return
        ys = (g["x"] + (g["y"] - g["x"]) * g["n"] / (g["n"] + self.p["shrink"])).tolist()
        i = 0
        while i < len(ys) - 1:
            if ys[i] > ys[i + 1]:
                ys[i] = ys[i + 1] = (ys[i] + ys[i + 1]) / 2
                i = max(i - 1, 0)
            else:
                i += 1
        self.table = (np.r_[0.0, g["x"].to_numpy(), 1.0], np.r_[0.0, ys, 1.0])

    def run(self, ctx: Context, belief: pd.DataFrame) -> pd.DataFrame:
        if self.last_fit is None or (ctx.t - self.last_fit) >= pd.Timedelta(days=self.p["refit_days"]):
            self._fit(ctx)
        b = belief.copy()
        if self.table is not None:
            b["p"] = np.interp(b["p"].to_numpy(float), *self.table).clip(1e-4, 1 - 1e-4)
            b["why"] = "calibrated by the history table"
        b["source"] = self.id
        return b
