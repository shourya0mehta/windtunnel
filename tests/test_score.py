import math

import numpy as np
import pandas as pd

from windtunnel.score import block_bootstrap, check_bar, event_scores, verdict_lower_better


def test_event_log_score_and_rps():
    t = pd.Timestamp("2026-07-01", tz="UTC")
    b = pd.DataFrame({"t": [t] * 3, "event": ["E"] * 3, "ticker": ["a", "b", "c"], "p": [0.2, 0.5, 0.3],
                      "lo": [-np.inf, 70, 72], "hi": [69, 71, np.inf]})
    o = pd.DataFrame({"ticker": ["a", "b", "c"], "result": [0.0, 1.0, 0.0]})
    es = event_scores(b, o, b[["ticker", "lo", "hi"]])
    assert len(es) == 1
    assert math.isclose(es["logloss"].iloc[0], -math.log(0.5))
    # RPS: cdf(q) = [0.2, 0.7], cdf(y) = [0, 1] -> ((0.2)^2 + (0.3)^2) / 2
    assert math.isclose(es["rps"].iloc[0], (0.04 + 0.09) / 2)


def test_block_bootstrap_interval_contains_mean():
    rng = np.random.default_rng(0)
    v = rng.normal(0.5, 1, 300)
    dates = pd.Series(pd.date_range("2026-01-01", periods=300, freq="D"))
    est, lo, hi = block_bootstrap(v, dates, 7, 1000)
    assert lo < est < hi and lo > 0


def test_verdicts():
    assert verdict_lower_better(-0.03, -0.01) == "better than the bar"
    assert verdict_lower_better(0.01, 0.05) == "worse than the bar"
    assert verdict_lower_better(-0.01, 0.02) == "no clear difference"


def test_bar_grading():
    card = {"probes": {"pool": {"vs_baseline": {"logloss": {"diff": -0.02, "lo": -0.03, "hi": -0.005}}}},
            "trading": {"daily_pnl": {"mean": 1.0, "lo": -0.5, "hi": 2.0}}}
    assert check_bar({"text": "x", "metric": "event_log_score", "probe": "pool", "rule": "interval_below_zero"},
                     card)["passed"] is True
    assert check_bar({"text": "x", "metric": "pnl", "rule": "interval_above_zero"}, card)["passed"] is False
