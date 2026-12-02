import numpy as np
import pandas as pd

from windtunnel.blocks.base import bracket_probs, ladder_mask, logit, normalize_events, sigmoid


def test_bracket_probs_partition_sums_to_one():
    lo = [-np.inf, 70, 72, 74]
    hi = [69, 71, 73, np.inf]
    p = bracket_probs(lo, hi, 71.3, 2.1)
    assert abs(p.sum() - 1) < 1e-12 and (p > 0).all()


def test_rounding_to_whole_degrees():
    # a bracket "70 to 71" covers 69.5 <= X < 71.5
    p = bracket_probs([70], [71], 70.5, 0.01)
    assert p[0] > 0.999


def test_ladder_vs_thresholds():
    t = pd.Timestamp("2026-07-01", tz="UTC")
    df = pd.DataFrame({"t": [t] * 5, "event": ["E"] * 3 + ["F"] * 2, "ticker": list("abcde"),
                       "lo": [-np.inf, 70, 72, 3, 4], "hi": [69, 71, np.inf, np.inf, np.inf], "p": [.2, .3, .1, .6, .3]})
    assert ladder_mask(df).tolist() == [True, True, True, False, False]
    out = normalize_events(df)
    assert abs(out.loc[:2, "p"].sum() - 1) < 1e-12 and out.loc[3, "p"] == 0.6
    # the feed's exclusive flag wins over guessing from strikes
    out2 = normalize_events(df.assign(exclusive=[False, False, False, True, True]))
    assert out2.loc[0, "p"] == 0.2 and abs(out2.loc[3:, "p"].sum() - 1) < 1e-12


def test_logit_sigmoid_roundtrip():
    p = np.array([0.01, 0.3, 0.5, 0.97])
    assert np.allclose(sigmoid(logit(p)), p)
