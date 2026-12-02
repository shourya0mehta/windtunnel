"""The whole pipeline on synthetic markets: sources, models, the pool, gates, deciders, broker and scorecard."""
import json

import pandas as pd
import pytest

from windtunnel import runner
from windtunnel.blocks import Block, Param, register
from windtunnel.registry import Registry
from windtunnel.wires import LookaheadError

from conftest import graph


def nodes(csv):
    return {
        "markets": {"block": "kalshi.markets"},
        "fc": {"block": "data.csv", "in": {"markets": "markets"}, "params": {"path": str(csv), "key": "event"}},
        "market": {"block": "model.market", "in": {"markets": "markets"}},
        "bar": {"block": "calibrate.market", "in": {"markets": "markets", "market": "market"}},
        "forecast": {"block": "model.normal_brackets", "in": {"markets": "markets", "evidence": "fc"}},
        "pool": {"block": "combine.pool", "in": {"markets": "markets", "market": "market", "forecast": "forecast"}},
        "liquid": {"block": "gate.liquidity", "in": {"belief": "pool", "markets": "markets"}},
        "buy": {"block": "decide.take", "in": {"belief": "liquid", "markets": "markets"}, "params": {"margin": 0.03}},
        "size": {"block": "size.kelly", "in": {"orders": "buy"}},
        "caps": {"block": "risk.caps", "in": {"orders": "size", "markets": "markets"}},
        "rest": {"block": "decide.make", "in": {"belief": "pool", "markets": "markets"}},
    }


@pytest.fixture(scope="module")
def result(synth):
    g = graph(synth["work"], nodes(synth["csv"]), score={"baseline": "bar", "probes": ["market", "forecast", "pool"]},
              bar={"text": "pool beats the bar", "metric": "event_log_score", "probe": "pool",
                   "rule": "interval_below_zero"})
    return runner.run(g, out=synth["work"] / "runs", render=True, quiet=True,
                      registry=Registry(synth["work"] / ".windtunnel"))


def test_run_writes_everything(result):
    d = result.dir
    for f in ("run.json", "scorecard.json", "fills.parquet", "orders.parquet", "report.html"):
        assert (d / f).exists(), f
    html = (d / "report.html").read_text()
    assert "Wind Tunnel" in html and "__WT_DATA__" not in html


def test_learns_what_the_synthetic_world_hides(result):
    p = result["scorecard"]["probes"]
    # The synthetic forecast is sharper than the too-unsure market once its +1 bias is learned, so the pool
    # should beat the recalibrated market here.
    assert p["pool"]["vs_baseline"]["logloss"]["diff"] < 0
    assert p["forecast"]["learned_from"] if "learned_from" in p["forecast"] else True


def test_only_scoring_window_is_scored(result):
    b = pd.read_parquet(result.dir / "belief_pool.parquet")
    assert pd.Timestamp(b["t"].min()).date() >= pd.Timestamp("2026-03-14").date()
    f = pd.read_parquet(result.dir / "fills.parquet")
    assert (pd.to_datetime(f["event_date"]) >= "2026-03-15").all()


def test_money_and_bar(result):
    t = result["scorecard"]["trading"]
    assert t["orders"] > 0 and "pnl" in t
    assert result["scorecard"]["bar"]["registered"] is False


class Cheater(Block):
    kind = "transform.cheater"
    family = "transform"
    summary = "test only: emits evidence from the future"
    inputs = {"markets": "markets"}
    outputs = {"out": "evidence"}
    params = {}

    def run(self, ctx, markets):
        return pd.DataFrame({"t": [ctx.t], "event": ["x"], "available_at": [ctx.t + pd.Timedelta(hours=1)]})


def test_lookahead_is_refused(synth):
    register(Cheater)
    g = graph(synth["work"], {"markets": {"block": "kalshi.markets"},
                              "cheat": {"block": "transform.cheater", "in": {"markets": "markets"}}},
              window={"start": "2026-03-01", "end": "2026-03-05", "warmup_days": 0})
    with pytest.raises(LookaheadError):
        runner.run(g, out=synth["work"] / "runs", render=False, quiet=True,
                   registry=Registry(synth["work"] / ".windtunnel"))
