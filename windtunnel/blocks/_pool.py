"""The market pool for exclusive events (brackets, candidates), generalized from a live bot's pool.

For each outcome b of an event, with market probabilities m_b and a forecast's f_b:

    p_b  ∝  m_b^α · f_b^β · exp(θ·z_b + κ·z_b² + τ·z_b·d)

z_b is the bracket's center relative to the market's mean (in market standard deviations) and d, if given, is how
far a headline forecast sits from the market's mean (the "tilt": traders lean on the headline number, and the pool
learns to lean the other way when it is off). With β = τ = 0 this is just the market recalibrated, which is the bar
every model change has to beat.

The weights are fit by maximum likelihood (a multinomial logit over each event's brackets, so the problem is
concave with one optimum), L-BFGS with the exact gradient, a light pull toward "trust the market", walk-forward:
only decisions inside the trailing window whose events had settled by t.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from .base import bracket_centers


def features(df: pd.DataFrame, use_f: bool, use_tilt: bool) -> tuple[np.ndarray, list[str]]:
    """df has t, event, lo, hi, m (and f, d). Rows must be sorted by (t, event)."""
    m = df["m"].clip(1e-4, 1.0).to_numpy(float)
    c = bracket_centers(df["lo"], df["hi"]).to_numpy(float)
    gid = _groups(df)
    msum = np.bincount(gid, weights=m)
    mn = m / msum[gid]
    mu = np.bincount(gid, weights=mn * c)[gid]
    var = np.bincount(gid, weights=mn * (c - mu) ** 2)[gid]
    sd = np.maximum(np.sqrt(var), 1.0)
    z = (c - mu) / sd
    z = np.where(np.isfinite(z), z, 0.0)          # outcomes with no number on them (candidates) carry no shape terms
    cols = [np.log(mn)]
    names = ["alpha"]
    if use_f:
        cols.append(np.log(df["f"].clip(1e-4, 1.0).to_numpy(float)))
        names.append("beta")
    cols += [z, z ** 2]
    names += ["theta", "kappa"]
    if use_tilt:
        d = df["d"].fillna(0.0).to_numpy(float)
        cols.append(z * d)
        names.append("tau")
    return np.column_stack(cols), names


def _groups(df: pd.DataFrame) -> np.ndarray:
    """Integer id per (t, event), in order of first appearance."""
    return pd.factorize(df["t"].astype(str) + "|" + df["event"].astype(str))[0]


def softmax_groups(s: np.ndarray, gid: np.ndarray) -> np.ndarray:
    G = gid.max() + 1 if len(gid) else 0
    smax = np.full(G, -np.inf)
    np.maximum.at(smax, gid, s)
    e = np.exp(s - smax[gid])
    Z = np.bincount(gid, weights=e, minlength=G)
    return e / Z[gid]


def fit(X: np.ndarray, y: np.ndarray, gid: np.ndarray, w0: np.ndarray, strength: float = 1.0) -> tuple[np.ndarray, dict]:
    G = gid.max() + 1

    def f(w):
        s = X @ w
        smax = np.full(G, -np.inf)
        np.maximum.at(smax, gid, s)
        e = np.exp(s - smax[gid])
        Z = np.bincount(gid, weights=e, minlength=G)
        logZ = smax + np.log(Z)
        p = e / Z[gid]
        ll = s[y == 1].sum() - logZ.sum()
        grad = X[y == 1].sum(0) - (p[:, None] * X).sum(0)
        pen = strength * np.sum((w - w0) ** 2)
        return -(ll) + pen, -(grad) + 2 * strength * (w - w0)

    r = minimize(f, w0.copy(), jac=True, method="L-BFGS-B")
    return r.x, {"nll": float(r.fun), "groups": int(G), "converged": bool(r.success)}


class PoolModel:
    def __init__(self, use_f: bool, use_tilt: bool, window_days: int, refit_days: int, min_events: int,
                 lag_days: float, per_decision: bool, strength: float, fallback: list[float]):
        self.use_f, self.use_tilt = use_f, use_tilt
        self.window_days, self.refit_days = window_days, refit_days
        self.min_events, self.lag_days = min_events, lag_days
        self.per_decision, self.strength = per_decision, strength
        self.w: dict[str, np.ndarray] = {}
        self.names: list[str] = []
        self.last_fit = None
        self.history: list[dict] = []
        n = 2 + (1 if use_f else 0) + 2 + (1 if use_tilt else 0) - 1
        base = np.zeros(n)
        base[0] = 1.0
        self.w0 = base
        fb = np.zeros(n)
        fb[: len(fallback)] = fallback[: n]
        self.fallback = fb

    def due(self, t: pd.Timestamp) -> bool:
        return self.last_fit is None or (t - self.last_fit) >= pd.Timedelta(days=self.refit_days)

    def refit(self, t: pd.Timestamp, hist: pd.DataFrame, outcomes: pd.DataFrame) -> None:
        self.last_fit = t
        if hist is None or not len(hist) or not len(outcomes):
            return
        lo = t - pd.Timedelta(days=self.window_days)
        hi = t - pd.Timedelta(days=self.lag_days)
        h = hist[(hist["t"] >= lo) & (hist["t"] <= hi)].merge(outcomes[["ticker", "result"]], on="ticker")
        if not len(h):
            return
        ok = h.groupby(["t", "event"])["result"].transform("sum") == 1
        h = h[ok].sort_values(["t", "event", "lo"]).reset_index(drop=True)
        if not len(h):
            return
        X, self.names = features(h, self.use_f, self.use_tilt)
        y = h["result"].to_numpy(float)
        labels = sorted(h["decision"].fillna("").unique()) if self.per_decision else [""]
        pooled_w = None
        gid_all = _groups(h)
        if gid_all.max() + 1 >= self.min_events:
            pooled_w, info = fit(X, y, gid_all, self.w0, self.strength)
            self._log(t, "all", pooled_w, info)
        for lab in labels:
            if not self.per_decision:
                if pooled_w is not None:
                    self.w[""] = pooled_w
                continue
            idx = (h["decision"].fillna("") == lab).to_numpy()
            gid = _groups(h[idx])
            if len(gid) and gid.max() + 1 >= self.min_events:
                w, info = fit(X[idx], y[idx], gid, self.w0, self.strength)
                self.w[lab] = w
                self._log(t, lab, w, info)
            elif pooled_w is not None:
                self.w[lab] = pooled_w

    def _log(self, t, lab, w, info):
        row = {"t": str(t), "decision": lab, **{n: round(float(v), 4) for n, v in zip(self.names, w)}, **info}
        self.history.append(row)

    def predict(self, cur: pd.DataFrame) -> np.ndarray:
        cur = cur.sort_values(["t", "event", "lo"])
        X, names = features(cur, self.use_f, self.use_tilt)
        gid = _groups(cur)
        out = np.empty(len(cur))
        labs = cur["decision"].fillna("").to_numpy() if "decision" in cur.columns else np.array([""] * len(cur))
        for lab in np.unique(labs):
            idx = labs == lab
            w = self.w.get(lab if self.per_decision else "", self.w.get("", None))
            if w is None:
                w = self.fallback
            s = X[idx] @ w
            out[idx] = softmax_groups(s, pd.factorize(gid[idx])[0])
        res = pd.Series(out, index=cur.index)
        return res
