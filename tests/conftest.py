import datetime as dt
import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def synth(tmp_path_factory):
    """A synthetic market universe in a throwaway cache, plus a forecast CSV. No network, no Kalshi data."""
    root = tmp_path_factory.mktemp("cache")
    os.environ["WINDTUNNEL_CACHE"] = str(root)
    from windtunnel.data import synthetic
    work = tmp_path_factory.mktemp("work")
    csv = work / "forecasts.csv"
    data = synthetic.build(dt.date(2026, 1, 1), 150, csv_path=csv)
    return {"cache": root, "work": work, "csv": csv, **data}


def graph(work: Path, nodes: dict, **kw) -> dict:
    g = {
        "name": kw.pop("name", "test graph"),
        "series": ["KXSYNTH"],
        "window": kw.pop("window", {"start": "2026-03-15", "end": "2026-05-25", "warmup_days": 60}),
        "decisions": kw.pop("decisions", {"hours_utc": ["D-1 03:00", "D 12:00"]}),
        "bankroll": 500,
        "nodes": nodes,
        "_path": str(work / "graph.yaml"),
    }
    g.update(kw)
    return g
