"""The block contract. A block is one Python class: typed input and output ports, typed params, and a call that
turns input tables into output tables at one decision time. Registering it is enough for it to show up in the
catalog, in `wt blocks`, in the skill's reference and in the renderer.

Writing a block:

    @register
    class MyModel(Block):
        kind = "model.my_model"            # family.name
        family = "model"
        summary = "One line on what it does."
        inputs = {"markets": "markets", "evidence": "evidence?"}   # '?' = optional port
        outputs = {"out": "belief"}
        params = {"k": Param(3, "How many neighbours to average.")}

        def run(self, ctx, markets, evidence=None):
            ...
            return belief_frame                # or {"out": frame}

Rules every block follows:
- Use only what ctx.t allows: evidence rows with available_at <= ctx.t, outcomes from ctx.known_outcomes().
- Learn walk-forward: fit on the past (ctx.past_inputs, ctx.known_outcomes), never on the window being scored.
- Keep state on self between decision times if refitting is expensive (refit every N days, not every call).
"""
from __future__ import annotations

import difflib
import math
from dataclasses import dataclass, field
from typing import Any, Callable

import numpy as np
import pandas as pd

FAMILIES = ["source", "transform", "model", "tracker", "reasoner", "calibrate", "combine", "gate", "decide", "exit",
            "size", "risk"]
FAMILY_LABELS = {
    "source": "Sources", "transform": "Transforms", "model": "Models", "tracker": "Trackers",
    "reasoner": "Reasoners", "calibrate": "Calibrators", "combine": "Combiners", "gate": "Gates",
    "decide": "Entries", "exit": "Exits", "size": "Sizing", "risk": "Risk",
}


@dataclass
class Param:
    default: Any
    help: str
    choices: list | None = None

    def coerce(self, name: str, value: Any, kind: str) -> Any:
        if value is None:
            return None
        if self.choices is not None and value not in self.choices:
            raise ValueError(f"{kind}: param {name}={value!r} must be one of {self.choices}")
        d = self.default
        try:
            if isinstance(d, bool):
                if isinstance(value, str):
                    return value.lower() in ("1", "true", "yes", "on")
                return bool(value)
            if isinstance(d, int) and not isinstance(d, bool) and not isinstance(value, bool):
                return int(value) if float(value).is_integer() else float(value)
            if isinstance(d, float):
                return float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{kind}: param {name}={value!r} should look like {d!r}")
        return value


class Block:
    kind: str = ""
    family: str = ""
    summary: str = ""
    inputs: dict[str, str] = {}
    outputs: dict[str, str] = {"out": "belief"}
    params: dict[str, Param] = {}
    #: free-text notes shown in the catalog (method, sources, caveats)
    notes: str = ""
    #: a pack name for blocks tied to one kind of market (e.g. "weather"); core blocks work on any market
    pack: str = ""

    def __init__(self, node_id: str, params: dict | None, run: "RunState"):
        self.id = node_id
        self.run_state = run
        self.p = self.resolve_params(params or {})
        self.stats: dict[str, Any] = {}

    # ------------------------------------------------------------ params
    @classmethod
    def resolve_params(cls, given: dict) -> dict:
        out = {}
        unknown = [k for k in given if k not in cls.params]
        if unknown:
            hints = {k: difflib.get_close_matches(k, list(cls.params), n=1) for k in unknown}
            msg = ", ".join(f"{k}" + (f" (did you mean {h[0]}?)" if h else "") for k, h in hints.items())
            raise ValueError(f"{cls.kind}: unknown params {msg}. Known: {sorted(cls.params)}")
        for name, spec in cls.params.items():
            out[name] = spec.coerce(name, given.get(name, spec.default), cls.kind)
        return out

    @classmethod
    def port_wire(cls, port: str, direction: str = "in") -> tuple[str, bool]:
        ports = cls.inputs if direction == "in" else cls.outputs
        w = ports[port]
        return (w[:-1], True) if w.endswith("?") else (w, False)

    # ------------------------------------------------------------ lifecycle
    def prepare(self, run: "RunState") -> None:
        """Called once before the first decision time (sources load data here)."""

    def run(self, ctx: "Context", **inputs) -> Any:  # pragma: no cover - abstract
        raise NotImplementedError

    def bump(self, key: str, n: int = 1) -> None:
        self.stats[key] = self.stats.get(key, 0) + n


REGISTRY: dict[str, type[Block]] = {}


def register(cls: type[Block]) -> type[Block]:
    if not cls.kind or "." not in cls.kind:
        raise ValueError(f"{cls.__name__}: kind must look like family.name")
    if cls.family not in FAMILIES:
        raise ValueError(f"{cls.kind}: family must be one of {FAMILIES}")
    if cls.kind in REGISTRY and REGISTRY[cls.kind] is not cls:
        raise ValueError(f"block kind {cls.kind} registered twice")
    REGISTRY[cls.kind] = cls
    return cls


def get_block(kind: str) -> type[Block]:
    if kind not in REGISTRY:
        hint = difflib.get_close_matches(kind, list(REGISTRY), n=3)
        raise KeyError(f"unknown block {kind!r}" + (f"; did you mean {', '.join(hint)}?" if hint else "")
                       + " (list them with `wt blocks`)")
    return REGISTRY[kind]


# -------------------------------------------------------------------- run state shared by all blocks
@dataclass
class RunState:
    graph: dict
    universe: pd.DataFrame | None = None          # market metadata, no outcomes
    quotes: pd.DataFrame | None = None            # candles
    outcomes: pd.DataFrame | None = None          # hidden from blocks; read through Context.known_outcomes
    memory: dict[str, list[tuple[pd.Timestamp, dict[str, pd.DataFrame]]]] = field(default_factory=dict)
    run_dir: Any = None
    mode: str = "replay"
    warnings: list[str] = field(default_factory=list)
    pending_tasks: list[dict] = field(default_factory=list)
    decision_labels: dict = field(default_factory=dict)
    schedule: pd.DataFrame | None = None
    broker: Any = None                            # the replay broker, for positions during a run

    def warn(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)


class Context:
    """What a block may see at decision time t."""

    def __init__(self, run: RunState, t: pd.Timestamp, node_id: str, scoring: bool):
        self.run = run
        self.t = t
        self.node_id = node_id
        self.scoring = scoring          # False during warm-up days
        self.graph = run.graph

    @property
    def universe(self) -> pd.DataFrame:
        return self.run.universe

    def known_outcomes(self) -> pd.DataFrame:
        """Outcomes of markets that had settled by t. The only way a block may learn from results."""
        o = self.run.outcomes
        if o is None or not len(o):
            return pd.DataFrame(columns=["ticker", "event", "result", "value", "settle_time"])
        return o[o["settle_time"] <= self.t]

    def past_inputs(self, node_id: str | None = None) -> dict[str, pd.DataFrame]:
        """Every input table this node received at earlier decision times, stacked."""
        hist = self.run.memory.get(node_id or self.node_id, [])
        frames: dict[str, list[pd.DataFrame]] = {}
        for t, ins in hist:
            if t >= self.t:
                continue
            for port, df in ins.items():
                if isinstance(df, pd.DataFrame) and len(df):
                    frames.setdefault(port, []).append(df)
        return {k: pd.concat(v, ignore_index=True) for k, v in frames.items()}

    def warn(self, msg: str) -> None:
        self.run.warn(f"{self.node_id}: {msg}")

    def decision_label(self) -> str:
        return self.run.decision_labels.get(self.t, "")

    def positions(self) -> pd.DataFrame:
        """What the strategy holds at t (contracts filled at or before t, net of sells): ticker, event, side,
        contracts, avg_price. Empty outside a run."""
        b = self.run.broker
        if b is None:
            return pd.DataFrame(columns=["ticker", "event", "side", "contracts", "avg_price"])
        return b.positions(self.t)


# -------------------------------------------------------------------- shared math
def clip_p(p, lo: float = 1e-4):
    return np.clip(p, lo, 1 - lo)


def logit(p):
    p = clip_p(np.asarray(p, dtype=float))
    return np.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + np.exp(-np.asarray(x, dtype=float)))


def ladder_mask(df: pd.DataFrame) -> pd.Series:
    """True for rows whose (t, event) is a complete ladder of non-overlapping brackets: the first open below, the
    last open above, each ending where the next starts. Threshold events ("above 2%", "above 3%") overlap and are
    not ladders. A fallback for frames without the feed's `exclusive` column."""
    if not len(df) or "lo" not in df.columns or "hi" not in df.columns:
        return pd.Series(False, index=df.index)
    out = pd.Series(False, index=df.index)
    for _, g in df.groupby(["t", "event"], sort=False):
        if len(g) < 2:
            continue
        g2 = g.sort_values("lo")
        lo = g2["lo"].to_numpy(float)
        hi = g2["hi"].to_numpy(float)
        if np.isneginf(lo[0]) and np.isposinf(hi[-1]) and np.all(hi[:-1] <= lo[1:]) and np.all(np.isfinite(lo[1:])):
            out.loc[g.index] = True
    return out


def normalize_events(df: pd.DataFrame, col: str = "p", bracket_only: bool = True) -> pd.DataFrame:
    """Make probabilities in each exclusive event (exactly one market resolves Yes) sum to 1 at each t. Binary
    markets are left alone. Uses the `exclusive` column the market feed carries; without it, falls back to
    spotting complete bracket ladders."""
    if not len(df):
        return df
    df = df.copy()
    if not bracket_only:
        mask = pd.Series(True, index=df.index)
    elif "exclusive" in df.columns:
        mask = df["exclusive"].fillna(False).astype(bool)
    else:
        mask = ladder_mask(df)
    if mask.any():
        s = df.loc[mask].groupby(["t", "event"])[col].transform("sum")
        df.loc[mask, col] = df.loc[mask, col] / s.replace(0, np.nan)
    df[col] = df[col].fillna(0.0)
    return df


def bracket_centers(lo: pd.Series, hi: pd.Series, tail_offset: float = 1.5) -> pd.Series:
    lo = lo.astype(float)
    hi = hi.astype(float)
    c = (lo + hi) / 2
    c = c.where(np.isfinite(lo) | ~np.isfinite(hi), hi - tail_offset + 0.5)
    c = c.where(np.isfinite(hi) | ~np.isfinite(lo), lo + tail_offset - 0.5)
    return c


def norm_cdf(x):
    from scipy.special import ndtr
    return ndtr(np.asarray(x, dtype=float))


def region_probs(strike_type, floor, cap, mu, sd, step: float = 1.0) -> np.ndarray:
    """P(Yes) for strike markets when the outcome is Normal(mu, sd) and is reported in units of `step`
    (1 for whole degrees, 0.1 for CPI in tenths, 0 for an exact value):
        between [floor, cap] -> P(floor - step/2 < X < cap + step/2)
        greater floor        -> P(X > floor + step/2)        (reported value at least floor + step)
        less cap             -> P(X < cap - step/2)
    Markets without a strike get NaN."""
    st = np.asarray(strike_type, dtype=object)
    fl = np.asarray(floor, dtype=float)
    cp = np.asarray(cap, dtype=float)
    h = step / 2.0
    lower = np.where(st == "between", fl - h, np.where(st == "greater", fl + h,
                     np.where(st == "greater_or_equal", fl - h, -np.inf)))
    upper = np.where(st == "between", cp + h, np.where(st == "less", cp - h,
                     np.where(st == "less_or_equal", cp + h, np.inf)))
    sd = np.maximum(np.asarray(sd, dtype=float), 1e-9)
    up = np.where(np.isfinite(upper), norm_cdf((upper - mu) / sd), 1.0)
    dn = np.where(np.isfinite(lower), norm_cdf((lower - mu) / sd), 0.0)
    known = np.isin(st, ["between", "greater", "less", "greater_or_equal", "less_or_equal"])
    return np.where(known, np.clip(up - dn, 0.0, 1.0), np.nan)


def bracket_probs(lo, hi, mu, sd) -> np.ndarray:
    """Whole-number brackets [lo, hi] (inclusive), the convention of the weather pack."""
    lo = np.asarray(lo, dtype=float)
    hi = np.asarray(hi, dtype=float)
    upper = np.where(np.isfinite(hi), norm_cdf((hi + 0.5 - mu) / sd), 1.0)
    lower = np.where(np.isfinite(lo), norm_cdf((lo - 0.5 - mu) / sd), 0.0)
    return np.clip(upper - lower, 0.0, 1.0)


def is_finite(x) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False
