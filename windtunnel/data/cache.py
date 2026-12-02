"""Local cache for fetched data.

Market data from Kalshi stays on the machine that fetched it. It is never committed or shipped with the repo
(Kalshi's data terms: do not pass its market data on). The cache lives outside the
repo by default: ~/.cache/windtunnel, or WINDTUNNEL_CACHE.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pandas as pd


def root() -> Path:
    p = Path(os.environ.get("WINDTUNNEL_CACHE") or Path.home() / ".cache" / "windtunnel").expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def path(*parts: str) -> Path:
    p = root().joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def write_parquet(df: pd.DataFrame, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    df.to_parquet(tmp, index=False)
    os.replace(tmp, p)


def read_parquet(p: Path) -> pd.DataFrame | None:
    return pd.read_parquet(p) if p.exists() else None


def write_json(obj: Any, p: Path) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    os.replace(tmp, p)


def read_json(p: Path) -> Any:
    return json.loads(p.read_text()) if p.exists() else None
