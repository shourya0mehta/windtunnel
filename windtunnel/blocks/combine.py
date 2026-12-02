"""Combiners: several beliefs in, one belief out."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .base import Block, Context, Param, bracket_centers, logit, normalize_events, register, sigmoid
from .calibrate import EXTRA, ShapeSplit, merge_markets

BELIEF_COLS = ["t", "ticker", "event", "p", "why", "source"]


@register
class MarketPool(Block):
    kind = "combine.pool"
    family = "combine"
    summary = "Blends the market with a forecast, by weights learned from settled markets."
    notes = ("Exclusive events: p_b ∝ m_b^α · f_b^β · exp(θ·z_b + κ·z_b² + τ·z_b·d). Binary markets: logit p = "
             "a + b·logit(m) + c·logit(m)·time-left + d·logit(f). Fit walk-forward by maximum likelihood, trailing "
             "window, weekly refit, per decision time. The optional tilt τ uses a headline forecast in the evidence "
             "(d = its distance from the market's mean). Until enough markets have settled it trusts the market.")
    inputs = {"markets": "markets", "market": "belief", "forecast": "belief", "evidence": "evidence?"}
    outputs = {"out": "belief"}
    params = {
        "window_days": Param(90, "Training window."),
        "refit_days": Param(7, "Refit cadence."),
        "lag_days": Param(2.0, "Leave out decisions this recent."),
        "min_events": Param(30, "Settled events needed for a fit."),
        "per_decision": Param(True, "Separate weights per decision time."),
        "strength": Param(1.0, "Pull toward trusting the market (α=1, β=0)."),
        "tilt_col": Param("", "Evidence column with a headline forecast for the tilt term (blank = off)."),
    }

    def __init__(self, node_id, params, run):
        super().__init__(node_id, params, run)
        p = self.p
        self.model = ShapeSplit(True, p, use_tilt=bool(p["tilt_col"]))

    def _frame(self, markets, market, forecast, evidence):
        df = merge_markets(markets, market, "m").merge(forecast[["t", "ticker", "p"]].rename(columns={"p": "f"}),
                                                      on=["t", "ticker"], how="inner")
        if self.p["tilt_col"] and evidence is not None and len(evidence) and len(df):
            col = self.p["tilt_col"]
            e = evidence.drop_duplicates(["t", "event"], keep="last")[["t", "event", col]]
            df = df.merge(e, on=["t", "event"], how="left")
            c = bracket_centers(df["lo"], df["hi"])
            key = df["t"].astype(str) + "|" + df["event"].astype(str)
            msum = df.groupby(key)["m"].transform("sum")
            mn = df["m"] / msum
            mu = (mn * c).groupby(key).transform("sum")
            sd = np.sqrt((mn * (c - mu) ** 2).groupby(key).transform("sum")).clip(lower=1.0)
            df["d"] = ((df[col] - mu) / sd).fillna(0.0)
        elif len(df):
            df["d"] = 0.0
        return df

    def run(self, ctx: Context, markets: pd.DataFrame, market: pd.DataFrame, forecast: pd.DataFrame,
            evidence: pd.DataFrame | None = None) -> pd.DataFrame:
        cur = self._frame(markets, market, forecast, evidence)
        if not len(cur):
            return pd.DataFrame(columns=BELIEF_COLS)
        if self.model.due(ctx.t):
            past = ctx.past_inputs()
            if all(k in past for k in ("markets", "market", "forecast")):
                hist = self._frame(past["markets"], past["market"], past["forecast"], past.get("evidence"))
                self.model.refit(ctx.t, hist, ctx.known_outcomes())
        cur["p"] = self.model.predict(cur).clip(1e-4, 1 - 1e-4)
        cur = normalize_events(cur)
        cur["why"] = "pool of market and forecast" if self.model.fitted(cur) else "market (pool not fit yet)"
        cur["source"] = self.id
        self.stats["weights"] = self.model.history()
        return cur[BELIEF_COLS + EXTRA]


@register
class LogitBlend(Block):
    kind = "combine.logit_blend"
    family = "combine"
    summary = "Weighted average on the log-odds scale, plus an optional capped ledger of judgment calls."
    notes = ("The desk's fair value: logit(fair) = w_market·logit(market) + w_model·logit(model) + ledger shifts, "
             "capped at ±ledger_cap. Default 60% market, 40% model. The model earns more weight only through a "
             "scored track record.")
    inputs = {"market": "belief", "model": "belief?", "ledger": "belief?"}
    outputs = {"out": "belief"}
    params = {
        "w_market": Param(0.6, "Weight on the market."),
        "w_model": Param(0.4, "Weight on the model."),
        "ledger_cap": Param(1.0, "Most the ledger can move the log-odds, either way."),
        "normalize": Param(True, "Renormalize bracket ladders after blending."),
    }

    def run(self, ctx: Context, market: pd.DataFrame, model: pd.DataFrame | None = None,
            ledger: pd.DataFrame | None = None) -> pd.DataFrame:
        b = market[["t", "ticker", "event", "p"] + [c for c in ("lo", "hi", "exclusive") if c in market.columns]].rename(
            columns={"p": "pm"})
        parts = [(self.p["w_market"], "pm")]
        if model is not None and len(model):
            b = b.merge(model[["t", "ticker", "p"]].rename(columns={"p": "pf"}), on=["t", "ticker"], how="left")
            parts.append((self.p["w_model"], "pf"))
        num = np.zeros(len(b))
        den = np.zeros(len(b))
        for w, col in parts:
            ok = b[col].notna().to_numpy()
            num[ok] += w * logit(b.loc[ok, col])
            den[ok] += w
        base = num / np.where(den > 0, den, 1)
        shift = np.zeros(len(b))
        if ledger is not None and len(ledger) and "shift" in ledger.columns:
            s = b[["t", "ticker"]].merge(ledger[["t", "ticker", "shift"]], on=["t", "ticker"], how="left")["shift"]
            shift = np.clip(s.fillna(0.0).to_numpy(float), -self.p["ledger_cap"], self.p["ledger_cap"])
        b["p"] = sigmoid(base + shift).clip(1e-4, 1 - 1e-4)
        if self.p["normalize"]:
            b = normalize_events(b)
        b["why"] = f"blend {self.p['w_market']:.0%} market / {self.p['w_model']:.0%} model" + (
            " + ledger" if np.any(shift) else "")
        b["source"] = self.id
        return b


@register
class Extremize(Block):
    kind = "combine.extremize"
    family = "combine"
    summary = "Pushes a belief away from 50% (or toward it, with a < 1): p' = sigmoid(a · logit(p))."
    notes = ("Averaged forecasts run underconfident, and extremizing the average was part of how the Good "
             "Judgment Project won IARPA's forecasting tournament. Fit a with care: it is one more variant.")
    inputs = {"belief": "belief"}
    outputs = {"out": "belief"}
    params = {"a": Param(1.3, "Extremizing factor (1 = unchanged)."),
              "normalize": Param(True, "Renormalize bracket ladders.")}

    def run(self, ctx: Context, belief: pd.DataFrame) -> pd.DataFrame:
        b = belief.copy()
        b["p"] = sigmoid(self.p["a"] * logit(b["p"])).clip(1e-4, 1 - 1e-4)
        if self.p["normalize"]:
            b = normalize_events(b)
        b["why"] = f"extremized a={self.p['a']}"
        b["source"] = self.id
        return b


@register
class Average(Block):
    kind = "combine.average"
    family = "combine"
    summary = "Plain average of up to four beliefs (probability or log-odds scale)."
    inputs = {"a": "belief", "b": "belief", "c": "belief?", "d": "belief?"}
    outputs = {"out": "belief"}
    params = {"scale": Param("logodds", "Average probabilities or log-odds.", ["prob", "logodds"])}

    def run(self, ctx: Context, a, b, c=None, d=None) -> pd.DataFrame:
        frames = [x for x in (a, b, c, d) if x is not None and len(x)]
        base = frames[0][["t", "ticker", "event"] + [k for k in ("lo", "hi", "exclusive") if k in frames[0].columns]].copy()
        vals = []
        for i, f in enumerate(frames):
            col = f"p{i}"
            base = base.merge(f[["t", "ticker", "p"]].rename(columns={"p": col}), on=["t", "ticker"], how="left")
            vals.append(col)
        M = base[vals].to_numpy(float)
        if self.p["scale"] == "logodds":
            base["p"] = sigmoid(np.nanmean(logit(np.nan_to_num(M, nan=0.5)), axis=1))
        else:
            base["p"] = np.nanmean(M, axis=1)
        base = normalize_events(base.drop(columns=vals))
        base["why"] = f"average of {len(frames)}"
        base["source"] = self.id
        return base
