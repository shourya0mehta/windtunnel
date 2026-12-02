"""The scorecard: is the belief better than the bar, and did the orders make money in a way that should last?

Forecast skill, per probe (any belief in the graph):
- log score per outcome set (lower is better): an exclusive event (candidates, brackets) is one set, every other
  market is its own; Brier score per market; the ranked probability score for ordered ladders.
- the difference against the baseline (by default the recalibrated market), with a 95% interval from a
  bootstrap that resamples whole weeks of settlement days, since misses on nearby days and related markets are
  shared.
  A probe beats the bar only when the whole interval is below zero.
- calibration: how often things called X% happened.
- AI rows are split into clean and contaminated (settled before the model's training cutoff); bars use clean rows.

Trading, from the broker's fills: dollars spent, fees, P&L, return on cost, closing line value, worst drawdown, and
a weekly-block interval on daily P&L. In counts-only mode (paper runs, watch-only logs) money results are left
out entirely, so practice results stay counts only until their scoring date.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

EPS = 1e-4


def event_scores(belief: pd.DataFrame, outcomes: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """One scoring row per (t, outcome set): exclusive events (candidates, brackets) are one set scored together;
    every other market is its own Yes/No set. Log score, Brier (mean over the set's markets), and the ranked
    probability score where the set is an ordered ladder."""
    b = belief.merge(outcomes[["ticker", "result"]], on="ticker", how="inner")
    meta = universe.drop_duplicates("ticker").set_index("ticker")
    for col in ("lo", "hi", "exclusive"):
        if col not in b.columns and col in meta.columns:
            b[col] = b["ticker"].map(meta[col])
    b = b.dropna(subset=["result"])
    if not len(b):
        return pd.DataFrame(columns=["t", "event", "logloss", "brier", "rps", "n"])
    if "exclusive" in b.columns:
        ex = b["exclusive"].fillna(False).astype(bool)
    else:
        from .blocks.base import ladder_mask
        ex = ladder_mask(b) if "lo" in b.columns and "hi" in b.columns else pd.Series(False, index=b.index)
    b["k"] = np.where(ex, b["t"].astype(str) + "|" + b["event"].astype(str),
                      b["t"].astype(str) + "|" + b["ticker"].astype(str))
    b["_ex"] = ex
    b = b.sort_values(["k", "lo"] if "lo" in b.columns else ["k"])
    s = b.groupby("k")["p"].transform("sum")
    q = np.where(b["_ex"], b["p"] / s.replace(0, np.nan), b["p"]).astype(float)
    b["q"] = np.clip(np.nan_to_num(q, nan=EPS), EPS, 1 - EPS)
    b["brier_i"] = (b["p"] - b["result"]) ** 2
    rows = []
    for k, g in b.groupby("k", sort=False):
        y = g["result"].to_numpy(float)
        qq = g["q"].to_numpy(float)
        if g["_ex"].iloc[0] and len(g) > 1:
            if y.sum() != 1:
                continue
            ll = -math.log(qq[y == 1][0])
            ordered = "lo" in g.columns and np.isfinite(g["lo"].to_numpy(float)).sum() >= len(g) - 1
            cq, cy = np.cumsum(qq)[:-1], np.cumsum(y)[:-1]
            rps = float(np.mean((cq - cy) ** 2)) if ordered and len(cq) else math.nan
        else:
            ll = -math.log(qq[0] if y[0] == 1 else 1 - qq[0])
            rps = float((qq[0] - y[0]) ** 2)
        r = {"t": g["t"].iloc[0], "event": g["event"].iloc[0], "set": k.split("|", 1)[1], "logloss": ll,
             "brier": float(g["brier_i"].mean()), "rps": rps, "n": int(len(g))}
        if "contaminated" in g.columns:
            v = g["contaminated"].iloc[0]
            r["contaminated"] = None if v is None or (isinstance(v, float) and math.isnan(v)) else bool(v)
        rows.append(r)
    return pd.DataFrame(rows)


def block_bootstrap(values: np.ndarray, dates: pd.Series, block_days: int = 7, n: int = 2000, seed: int = 7,
                    stat: str = "mean") -> tuple[float, float, float]:
    """Mean (or sum) with a 95% interval, resampling whole blocks of days (default: weeks)."""
    v = np.asarray(values, dtype=float)
    ok = np.isfinite(v)
    v = v[ok]
    if not len(v):
        return math.nan, math.nan, math.nan
    d = pd.to_datetime(pd.Series(dates).reset_index(drop=True)[ok])
    days = (d - d.min()).dt.days.to_numpy()
    blk = days // max(block_days, 1)
    ids, inv = np.unique(blk, return_inverse=True)
    sums = np.bincount(inv, weights=v)
    cnts = np.bincount(inv)
    est = v.sum() if stat == "sum" else v.mean()
    if len(ids) < 2:
        return float(est), math.nan, math.nan
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(ids), size=(n, len(ids)))
    S = sums[pick].sum(1)
    if stat == "sum":
        boots = S
    else:
        boots = S / np.maximum(cnts[pick].sum(1), 1)
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return float(est), float(lo), float(hi)


def verdict_lower_better(lo: float | None, hi: float | None) -> str:
    if lo is None or hi is None or not (lo == lo and hi == hi):
        return "not enough data"
    if hi < 0:
        return "better than the bar"
    if lo > 0:
        return "worse than the bar"
    return "no clear difference"


def calibration(belief: pd.DataFrame, outcomes: pd.DataFrame, bins: int = 10) -> list[dict]:
    b = belief.merge(outcomes[["ticker", "result"]], on="ticker").dropna(subset=["result"])
    if not len(b):
        return []
    k = np.minimum((b["p"] * bins).astype(int), bins - 1)
    g = b.groupby(k).agg(p=("p", "mean"), freq=("result", "mean"), n=("p", "size")).reset_index(drop=True)
    return [{"p": round(float(r.p), 4), "freq": round(float(r.freq), 4), "n": int(r.n)} for r in g.itertuples()]


def _r(x, n: int = 5):
    return round(float(x), n) if x == x else None


def _event_dates(es: pd.DataFrame, universe: pd.DataFrame) -> pd.Series:
    ed = universe.drop_duplicates("event").set_index("event")["event_date"]
    return pd.to_datetime(es["event"].map(ed))


def probe_card(name: str, belief: pd.DataFrame, base_scores: pd.DataFrame | None, outcomes: pd.DataFrame,
               universe: pd.DataFrame, labels: pd.DataFrame | None, block_days: int, nboot: int) -> dict:
    es = event_scores(belief, outcomes, universe)
    card: dict = {"name": name, "events": int(len(es)), "markets": int(len(belief))}
    if not len(es):
        return card
    for m in ("logloss", "brier", "rps"):
        card[m] = _r(float(es[m].mean())) if es[m].notna().any() else None
    card["sets"] = {"exclusive": int((es["n"] > 1).sum()), "binary": int((es["n"] == 1).sum())}
    card["calibration"] = calibration(belief, outcomes)
    if "contaminated" in es.columns:
        card["contamination"] = {
            "clean": int((es["contaminated"] == False).sum()),  # noqa: E712
            "contaminated": int((es["contaminated"] == True).sum()),  # noqa: E712
            "unknown": int(es["contaminated"].isna().sum()),
        }
    if base_scores is not None and len(base_scores):
        use = es
        if "contaminated" in es.columns:
            use = es[es["contaminated"] == False]  # noqa: E712  (only clean rows count toward a bar)
        j = use.merge(base_scores[["t", "set", "logloss", "brier", "rps"]], on=["t", "set"],
                      suffixes=("", "_base"))
        if len(j):
            dates = _event_dates(j, universe)
            out = {"events": int(len(j))}
            for m in ("logloss", "brier", "rps"):
                est, lo, hi = block_bootstrap((j[m] - j[f"{m}_base"]).to_numpy(), dates, block_days, nboot)
                out[m] = {"diff": _r(est), "lo": _r(lo), "hi": _r(hi)}
            out["verdict"] = verdict_lower_better(out["logloss"]["lo"], out["logloss"]["hi"])
            if labels is not None and len(labels):
                jl = j.merge(labels, on=["t", "event"], how="left")
                per = []
                for lab, g in jl.groupby("decision"):
                    est, lo, hi = block_bootstrap((g["logloss"] - g["logloss_base"]).to_numpy(),
                                                  _event_dates(g, universe), block_days, nboot)
                    per.append({"decision": lab, "events": int(len(g)), "diff": round(est, 5), "lo": round(lo, 5),
                                "hi": round(hi, 5), "verdict": verdict_lower_better(lo, hi)})
                out["by_decision"] = per
            card["vs_baseline"] = out
    return card


def trading_card(fills: pd.DataFrame, bankroll: float, counts_only: bool, block_days: int, nboot: int,
                 discount: float) -> dict:
    card: dict = {"orders": int(len(fills)), "counts_only": counts_only, "discount": discount}
    if not len(fills):
        return card
    f = fills[fills["filled"] > 0].copy()
    if "action" not in f.columns:
        f["action"] = "buy"
    buys, sells = f[f["action"] != "sell"], f[f["action"] == "sell"]
    card["filled_orders"] = int(len(buys))
    card["sells"] = int(len(sells))
    card["contracts"] = round(float(buys["filled"].sum()), 2)
    card["by_style"] = {f"{st}/{sd}": int(len(g)) for (st, sd), g in buys.groupby(["style", "side"])}
    if counts_only or not len(buys):
        return card
    f = f.dropna(subset=["pnl"])
    card["spent"] = round(float(buys["cost"].sum()), 2)
    card["fees"] = round(float(f["fee"].sum()), 2)
    card["pnl"] = round(float(f["pnl"].sum()), 2)
    card["roi"] = round(card["pnl"] / card["spent"], 4) if card["spent"] else None
    held = buys[buys["held"] > 1e-9].dropna(subset=["payout"])
    card["win_rate"] = round(float((held["payout"] > held["price"]).mean()), 4) if len(held) else None
    clv = buys.dropna(subset=["clv"])
    if len(clv):
        est, lo, hi = block_bootstrap(clv["clv"].to_numpy() * 100, pd.to_datetime(clv["event_date"]), block_days,
                                      nboot)
        card["clv_cents"] = {"mean": _r(est, 3), "lo": _r(lo, 3), "hi": _r(hi, 3)}
    daily = f.groupby("event_date")["pnl"].sum().sort_index()
    card["daily"] = [{"date": str(d), "pnl": round(float(v), 3)} for d, v in daily.items()]
    eq = daily.cumsum()
    card["max_drawdown"] = round(float((eq.cummax() - eq).max()), 2) if len(eq) else 0.0
    card["worst_day"] = round(float(daily.min()), 2) if len(daily) else 0.0
    est, lo, hi = block_bootstrap(daily.to_numpy(), pd.Series(pd.to_datetime(daily.index)), block_days, nboot)
    card["daily_pnl"] = {"mean": _r(est, 3), "lo": _r(lo, 3), "hi": _r(hi, 3)}
    card["replay_band"] = round(abs(card["pnl"]) * 0.20, 2)
    by = []
    for (act, st, sd), g in f.groupby(["action", "style", "side"]):
        by.append({"action": act, "style": st, "side": sd, "fills": int(len(g)), "pnl": round(float(g["pnl"].sum()), 2),
                   "spent": round(float(g["cost"].sum()), 2)})
    card["by_style_money"] = by
    return card


def check_bar(bar: dict, card: dict) -> dict:
    """Grade a pre-registered bar against the scorecard."""
    if not bar:
        return {}
    metric, rule = bar.get("metric", "logloss"), bar.get("rule", "interval_below_zero")
    metric = {"event_log_score": "logloss", "log_score": "logloss"}.get(metric, metric)
    out = {"text": bar.get("text", ""), "metric": metric, "rule": rule}
    if metric in ("logloss", "brier", "rps"):
        pc = (card.get("probes") or {}).get(bar.get("probe"), {})
        v = (pc.get("vs_baseline") or {}).get(metric)
        if not v:
            return {**out, "passed": None, "why": "no comparison available (check probe and baseline)"}
        est, lo, hi = v["diff"], v["lo"], v["hi"]
    elif metric == "pnl":
        v = (card.get("trading") or {}).get("daily_pnl")
        if not v:
            return {**out, "passed": None, "why": "nothing filled (no orders reached the broker, or none filled), so there is no money to grade"}
        est, lo, hi = v["mean"], v["lo"], v["hi"]
    elif metric == "clv":
        v = (card.get("trading") or {}).get("clv_cents")
        if not v:
            return {**out, "passed": None, "why": "no closing line value (no fills)"}
        est, lo, hi = v["mean"], v["lo"], v["hi"]
    else:
        return {**out, "passed": None, "why": f"unknown metric {metric}"}
    thr = float(bar.get("threshold", 0.0))
    passed = {
        "interval_below_zero": hi == hi and hi < thr,
        "interval_above_zero": lo == lo and lo > thr,
        "mean_below": est < thr,
        "mean_above": est > thr,
    }[rule]
    return {**out, "passed": bool(passed), "value": est, "lo": lo, "hi": hi}


def scorecard(beliefs: dict[str, pd.DataFrame], fills: pd.DataFrame, outcomes: pd.DataFrame,
              universe: pd.DataFrame, schedule: pd.DataFrame, graph: dict, counts_only: bool = False) -> dict:
    sc = graph.get("score") or {}
    block_days = int(sc.get("block_days", 7))
    nboot = int(sc.get("bootstrap", 2000))
    base_name = sc.get("baseline")
    probes = sc.get("probes") or [k for k in beliefs if k != base_name]
    labels = schedule[["t", "event", "decision"]].drop_duplicates() if schedule is not None and len(schedule) else None
    base_scores = None
    card: dict = {"baseline": base_name, "probes": {}}
    if base_name and base_name in beliefs:
        base_scores = event_scores(beliefs[base_name], outcomes, universe)
        card["probes"][base_name] = probe_card(base_name, beliefs[base_name], None, outcomes, universe, labels,
                                               block_days, nboot)
    for p in probes:
        if p in beliefs and p != base_name:
            card["probes"][p] = probe_card(p, beliefs[p], base_scores, outcomes, universe, labels, block_days, nboot)
    from .broker import settings
    card["trading"] = trading_card(fills, float(graph.get("bankroll", 500)), counts_only, block_days, nboot,
                                   settings(graph.get("broker")).get("discount"))
    card["bar"] = check_bar(graph.get("bar") or {}, card)
    return card
