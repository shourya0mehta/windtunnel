import numpy as np
import pandas as pd

from windtunnel.blocks._pool import fit, features, softmax_groups, _groups
from windtunnel.blocks.base import bracket_probs


def make_events(n=400, alpha=0.6, beta=0.7, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    t0 = pd.Timestamp("2026-01-01", tz="UTC")
    lo = np.array([-np.inf, 68, 70, 72, 74, 76], float)
    hi = np.array([67, 69, 71, 73, 75, np.inf], float)
    for i in range(n):
        mu_m, mu_f = rng.normal(71, 1.5), rng.normal(71, 1.5)
        m = bracket_probs(lo, hi, mu_m, 2.5)
        f = bracket_probs(lo, hi, mu_f, 2.0)
        s = alpha * np.log(np.clip(m, 1e-4, 1)) + beta * np.log(np.clip(f, 1e-4, 1))
        p = np.exp(s - s.max())
        p /= p.sum()
        k = rng.choice(len(p), p=p)
        for b in range(len(p)):
            rows.append({"t": t0 + pd.Timedelta(hours=i), "event": f"E{i}", "lo": lo[b], "hi": hi[b], "m": m[b],
                         "f": f[b], "result": 1.0 if b == k else 0.0})
    return pd.DataFrame(rows)


def test_pool_recovers_weights():
    df = make_events()
    X, names = features(df, use_f=True, use_tilt=False)
    w, info = fit(X, df["result"].to_numpy(), _groups(df), np.array([1.0, 0, 0, 0]), strength=0.1)
    got = dict(zip(names, w))
    assert info["converged"]
    assert abs(got["alpha"] - 0.6) < 0.25 and abs(got["beta"] - 0.7) < 0.25


def test_softmax_groups_sum_to_one():
    s = np.array([0.1, 0.5, -1.0, 2.0, 0.0])
    gid = np.array([0, 0, 0, 1, 1])
    p = softmax_groups(s, gid)
    assert abs(p[:3].sum() - 1) < 1e-12 and abs(p[3:].sum() - 1) < 1e-12
