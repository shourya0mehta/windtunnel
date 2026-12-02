"""Models: blocks that turn markets and evidence into a belief."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .base import Block, Context, Param, logit, normalize_events, region_probs, register, sigmoid

BELIEF_COLS = ["t", "ticker", "event", "p", "why", "source"]


@register
class MarketBelief(Block):
    kind = "model.market"
    family = "model"
    summary = "The market's own probability: the middle of bid and ask (made to sum to 1 when outcomes exclude each other)."
    notes = "The plain baseline. Markets carry known biases (long shots run rich); calibrate.market corrects them."
    inputs = {"markets": "markets"}
    outputs = {"out": "belief"}
    params = {"empty_p": Param(0.002, "Probability given to a market with no bid and no ask.")}

    def run(self, ctx: Context, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(markets):
            return pd.DataFrame(columns=BELIEF_COLS)
        keep = ["t", "ticker", "event", "mid"] + [c for c in ("lo", "hi", "exclusive") if c in markets.columns]
        b = markets[keep].copy()
        b["p"] = b["mid"].fillna(self.p["empty_p"]).clip(1e-4, 1 - 1e-4)
        b = normalize_events(b)
        b["why"] = "market mid"
        b["source"] = self.id
        return b[BELIEF_COLS + [c for c in ("lo", "hi", "exclusive") if c in b.columns]]


@register
class NormalBrackets(Block):
    kind = "model.normal_brackets"
    family = "model"
    summary = "Turns a forecast of a number (and its spread) into odds for every strike market on it."
    notes = ("For any market on a number: temperatures, CPI, the Fed rate, box office, vote share. X ~ Normal(mean + "
             "bias, sd), reported in units of `step`: a bracket [a, b] gets P(a - step/2 < X < b + step/2), 'above a' "
             "gets P(X > a + step/2). With learn on, bias and sd are re-estimated walk-forward from this node's own "
             "past misses per decision time, using only outcomes settled before t (needs the venue's settled value). "
             "The evidence needs an `event` column and the forecast column.")
    inputs = {"markets": "markets", "evidence": "evidence"}
    outputs = {"out": "belief"}
    params = {
        "mean_col": Param("forecast", "Evidence column with the forecast value."),
        "sd_col": Param("forecast_sd", "Evidence column with its spread (blank = use sd_floor)."),
        "step": Param(1.0, "Reporting unit of the outcome: 1 for whole degrees, 0.1 for tenths, 0 for exact."),
        "sd_floor": Param(0.5, "Smallest sd allowed, in the forecast's units."),
        "sd_scale": Param(1.0, "Multiply the forecast's own sd by this."),
        "learn": Param(True, "Correct bias and sd from past misses, walk-forward."),
        "window_days": Param(60, "How many past days of misses to learn from."),
        "min_n": Param(20, "Misses needed before learning kicks in."),
    }

    def run(self, ctx: Context, markets: pd.DataFrame, evidence: pd.DataFrame) -> pd.DataFrame:
        if not len(markets) or not len(evidence):
            return pd.DataFrame(columns=BELIEF_COLS)
        mc, sc = self.p["mean_col"], self.p["sd_col"]
        ev = evidence.drop_duplicates("event", keep="last").set_index("event")
        bias, sd_learned, n_used = self._learn(ctx)
        out = []
        for event, g in markets.groupby("event"):
            if event not in ev.index or not np.isfinite(ev.at[event, mc]):
                self.bump("no_forecast")
                continue
            lab = g["decision"].iloc[0] if "decision" in g.columns else ""
            mu = float(ev.at[event, mc]) + bias.get(lab, 0.0)
            sd0 = float(ev.at[event, sc]) if sc and sc in ev.columns and np.isfinite(ev.at[event, sc]) else 0.0
            sd = max(self.p["sd_floor"], sd_learned.get(lab, sd0 * self.p["sd_scale"]))
            if "strike_type" not in g.columns:
                self.bump("no_strikes")
                continue
            p = region_probs(g["strike_type"], g["floor_strike"], g["cap_strike"], mu, sd, float(self.p["step"]))
            ex = g["exclusive"] if "exclusive" in g.columns else pd.Series(False, index=g.index)
            for tk, pi, lo, hi, x in zip(g["ticker"], p, g["lo"], g["hi"], ex):
                if not np.isfinite(pi):
                    self.bump("no_strikes")
                    continue
                out.append({"t": ctx.t, "ticker": tk, "event": event, "p": float(np.clip(pi, 1e-4, 1 - 1e-4)),
                            "why": f"forecast {mu:.2f} (bias {bias.get(lab, 0.0):+.2f}), sd {sd:.2f}",
                            "source": self.id, "mu": mu, "sd": sd, "lo": lo, "hi": hi, "exclusive": bool(x)})
        b = pd.DataFrame(out)
        if not len(b):
            return pd.DataFrame(columns=BELIEF_COLS)
        b = normalize_events(b)
        self.stats["learned_from"] = n_used
        return b

    def _learn(self, ctx: Context) -> tuple[dict, dict, int]:
        if not self.p["learn"]:
            return {}, {}, 0
        past = ctx.past_inputs()
        ev, mk = past.get("evidence"), past.get("markets")
        known = ctx.known_outcomes()
        if ev is None or mk is None or not len(known):
            return {}, {}, 0
        vals = known.dropna(subset=["value"]).drop_duplicates("event").set_index("event")["value"]
        cut = ctx.t - pd.Timedelta(days=self.p["window_days"])
        e = ev[(ev["t"] >= cut)].drop_duplicates(["t", "event"], keep="last")
        lab = mk.drop_duplicates(["t", "event"])[["t", "event", "decision"]] if "decision" in mk.columns else None
        if lab is not None:
            e = e.merge(lab, on=["t", "event"], how="left")
        else:
            e["decision"] = ""
        e = e[e["event"].isin(vals.index)]
        if not len(e):
            return {}, {}, 0
        e["miss"] = e["event"].map(vals) - e[self.p["mean_col"]]
        bias, sd = {}, {}
        for lab_, g in e.groupby("decision"):
            if len(g) < self.p["min_n"]:
                continue
            n = len(g)
            m = float(g["miss"].mean())
            bias[lab_] = m * n / (n + 20.0)
            sd[lab_] = float(np.sqrt(np.mean((g["miss"] - m) ** 2)))
        return bias, sd, int(len(e))


@register
class LogisticModel(Block):
    kind = "model.logistic"
    family = "model"
    summary = "Learns how evidence and the price predict Yes, walk-forward (logistic regression)."
    notes = ("Works on any market. Features come from the evidence wire, joined on ticker when the evidence has a "
             "ticker column (transform.market_features does) and on event otherwise. Refit every refit_days on the "
             "last window_days of decisions whose markets have settled. Plain numpy, no extra installs.")
    inputs = {"markets": "markets", "evidence": "evidence?"}
    outputs = {"out": "belief"}
    params = {
        "features": Param([], "Evidence columns to use, e.g. [move, volatility] from transform.market_features."),
        "use_market": Param(True, "Add the market's log-odds as a feature."),
        "window_days": Param(180, "Training window."),
        "refit_days": Param(7, "Refit cadence."),
        "min_n": Param(40, "Settled examples needed before it predicts; until then it passes the market through."),
        "ridge": Param(1.0, "How hard the weights are pulled toward zero. Higher is simpler and steadier; lower follows the data more closely."),
    }

    def __init__(self, node_id, params, run):
        super().__init__(node_id, params, run)
        self.w = None
        self.last_fit = None

    def _design(self, m: pd.DataFrame, ev: pd.DataFrame | None) -> pd.DataFrame:
        X = m[["t", "ticker", "event", "mid"]].copy()
        if ev is not None and len(ev) and self.p["features"]:
            key = ["t", "ticker"] if "ticker" in ev.columns and ev["ticker"].notna().any() else ["t", "event"]
            feats = [c for c in self.p["features"] if c in ev.columns and c not in X.columns]
            e = ev.drop_duplicates(key, keep="last")[key + feats]
            X = X.merge(e, on=key, how="left")
        for c in self.p["features"]:
            if c not in X.columns:
                X[c] = 0.0
        cols = []
        if self.p["use_market"]:
            X["mkt_logit"] = logit(X["mid"].fillna(0.5))
            cols.append("mkt_logit")
        cols += list(self.p["features"])
        return X, cols

    def run(self, ctx: Context, markets: pd.DataFrame, evidence: pd.DataFrame | None = None) -> pd.DataFrame:
        if not len(markets):
            return pd.DataFrame(columns=BELIEF_COLS)
        if self.w is None or self.last_fit is None or (ctx.t - self.last_fit) >= pd.Timedelta(
                days=self.p["refit_days"]):
            self._fit(ctx)
        X, cols = self._design(markets, evidence)
        if self.w is None:
            p = X["mid"].fillna(0.5).to_numpy()
            why = "market pass-through (not enough settled examples yet)"
        else:
            A = np.column_stack([np.ones(len(X))] + [X[c].fillna(0).to_numpy(float) for c in cols])
            p = sigmoid(A @ self.w)
            why = "logistic " + ", ".join(f"{c} {w:+.2f}" for c, w in zip(["const"] + cols, self.w))
        return pd.DataFrame({"t": ctx.t, "ticker": X["ticker"], "event": X["event"], "p": np.clip(p, 1e-4, 1 - 1e-4),
                             "why": why, "source": self.id})

    def _fit(self, ctx: Context) -> None:
        self.last_fit = ctx.t
        past = ctx.past_inputs()
        m = past.get("markets")
        if m is None:
            return
        known = ctx.known_outcomes()[["ticker", "result"]]
        m = m[m["t"] >= ctx.t - pd.Timedelta(days=self.p["window_days"])].merge(known, on="ticker")
        if len(m) < self.p["min_n"]:
            return
        X, cols = self._design(m, past.get("evidence"))
        y = m["result"].to_numpy(float)
        A = np.column_stack([np.ones(len(X))] + [X[c].fillna(0).to_numpy(float) for c in cols])
        w = np.zeros(A.shape[1])
        lam = self.p["ridge"]
        for _ in range(25):
            p = sigmoid(A @ w)
            g = A.T @ (p - y) + lam * np.r_[0, w[1:]]
            H = (A * (p * (1 - p))[:, None]).T @ A + lam * np.diag(np.r_[0, np.ones(len(w) - 1)])
            step = np.linalg.solve(H + 1e-9 * np.eye(len(w)), g)
            w -= step
            if np.max(np.abs(step)) < 1e-7:
                break
        self.w = w
        self.stats["fits"] = self.stats.get("fits", 0) + 1
