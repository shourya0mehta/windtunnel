"""The pool's twin for binary markets (every market that is its own Yes/No question).

    logit p = a + b·logit(m) + c·logit(m)·h  [+ d·logit(f)]

m is the market's probability, f a forecast's, h the time left (log scale, about 1 at 30 days). With a = c = d = 0
and b = 1 this is the market as is. Fit walk-forward by maximum likelihood with a pull toward "trust the market",
on decisions inside the trailing window whose markets had settled by t, per decision time when there is enough.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize

H_NORM = np.log1p(24 * 30)


def features(df: pd.DataFrame, use_f: bool, use_h: bool) -> tuple[np.ndarray, list[str]]:
    m = df["m"].clip(1e-3, 1 - 1e-3).to_numpy(float)
    lm = np.log(m / (1 - m))
    cols, names = [np.ones(len(df)), lm], ["a", "b"]
    if use_h:
        h = np.log1p(df["hours_to_close"].clip(lower=0).fillna(24).to_numpy(float)) / H_NORM
        cols.append(lm * h)
        names.append("c")
    if use_f:
        f = df["f"].clip(1e-3, 1 - 1e-3).to_numpy(float)
        cols.append(np.log(f / (1 - f)))
        names.append("d")
    return np.column_stack(cols), names


def fit(X: np.ndarray, y: np.ndarray, w0: np.ndarray, strength: float) -> tuple[np.ndarray, dict]:
    lam = 5.0 * strength

    def f(w):
        z = X @ w
        p = 1 / (1 + np.exp(-z))
        ll = np.sum(y * np.logaddexp(0, -z) + (1 - y) * np.logaddexp(0, z))
        g = X.T @ (p - y)
        return ll + lam * np.sum((w - w0) ** 2), g + 2 * lam * (w - w0)

    r = minimize(f, w0.copy(), jac=True, method="L-BFGS-B")
    return r.x, {"nll": float(r.fun), "n": int(len(y)), "converged": bool(r.success)}


class BinaryPool:
    def __init__(self, use_f: bool, window_days: int, refit_days: int, min_events: int, lag_days: float,
                 per_decision: bool, strength: float, use_h: bool = True):
        self.use_f, self.use_h = use_f, use_h
        self.window_days, self.refit_days, self.min_events = window_days, refit_days, min_events
        self.lag_days, self.per_decision, self.strength = lag_days, per_decision, strength
        self.w: dict[str, np.ndarray] = {}
        self.names: list[str] = []
        self.last_fit = None
        self.history: list[dict] = []
        n = 2 + int(use_h) + int(use_f)
        self.w0 = np.zeros(n)
        self.w0[1] = 1.0

    def due(self, t: pd.Timestamp) -> bool:
        return self.last_fit is None or (t - self.last_fit) >= pd.Timedelta(days=self.refit_days)

    def refit(self, t: pd.Timestamp, hist: pd.DataFrame | None, outcomes: pd.DataFrame) -> None:
        self.last_fit = t
        if hist is None or not len(hist) or not len(outcomes):
            return
        lo, hi = t - pd.Timedelta(days=self.window_days), t - pd.Timedelta(days=self.lag_days)
        h = hist[(hist["t"] >= lo) & (hist["t"] <= hi)].merge(outcomes[["ticker", "result"]], on="ticker")
        h = h.dropna(subset=["result"]).reset_index(drop=True)
        if not len(h):
            return
        X, self.names = features(h, self.use_f, self.use_h)
        y = h["result"].to_numpy(float)
        pooled = None
        if h["event"].nunique() >= self.min_events:
            pooled, info = fit(X, y, self.w0, self.strength)
            self._log(t, "all", pooled, info)
        labels = sorted(h["decision"].fillna("").unique()) if self.per_decision and "decision" in h else [""]
        for lab in labels:
            if not self.per_decision or "decision" not in h:
                if pooled is not None:
                    self.w[""] = pooled
                continue
            idx = (h["decision"].fillna("") == lab).to_numpy()
            if h.loc[idx, "event"].nunique() >= self.min_events:
                w, info = fit(X[idx], y[idx], self.w0, self.strength)
                self.w[lab] = w
                self._log(t, lab, w, info)
            elif pooled is not None:
                self.w[lab] = pooled

    def _log(self, t, lab, w, info):
        self.history.append({"t": str(t), "decision": lab, **{n: round(float(v), 4) for n, v in zip(self.names, w)},
                             **info})

    def predict(self, cur: pd.DataFrame) -> pd.Series:
        X, _ = features(cur, self.use_f, self.use_h)
        labs = cur["decision"].fillna("").to_numpy() if "decision" in cur.columns else np.array([""] * len(cur))
        out = np.empty(len(cur))
        for lab in np.unique(labs):
            idx = labs == lab
            w = self.w.get(lab if self.per_decision else "", self.w.get("", None))
            if w is None:
                w = self.w0
            out[idx] = 1 / (1 + np.exp(-(X[idx] @ w)))
        return pd.Series(out, index=cur.index)

    def fitted(self) -> bool:
        return bool(self.w)
