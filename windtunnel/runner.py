"""Runs a graph over its decision clock and writes everything to a run folder.

Replay: for every scheduled decision time t, each node runs in order on what t allows. Evidence is checked
against the lookahead fence, outcomes reach blocks only after settlement, warm-up days train models but are never
scored or traded, and sealed blind windows refuse the run before any data is touched.

Run folder: run.json (what ran and with what), beliefs.parquet, orders.parquet, fills.parquet,
scorecard.json, reasoning_tasks.jsonl (when an AI node is waiting on answers), report.html.
"""
from __future__ import annotations

import datetime as dt
import json
import platform
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__, broker, clock as clockmod, graph as G, score, venues
from .blocks import Context, RunState, get_block
from .registry import HoldoutError, Registry
from .wires import WireError, check_evidence_fence, wire


class RunResult(dict):
    @property
    def dir(self) -> Path:
        return Path(self["run_dir"])


def _out_wires(cls) -> dict[str, str]:
    return {p: cls.port_wire(p, "out")[0] for p in cls.outputs}


def run(graph: str | dict, out: str | Path | None = None, counts_only: bool | None = None,
        render: bool = True, quiet: bool = False, registry: Registry | None = None, progress=None) -> RunResult:
    """progress(i, n, t) is called every few decision times (the studio shows it)."""
    t0 = time.time()
    g = G.load(graph)
    warnings = G.validate(g)
    ghash = G.graph_hash(g)
    reg = registry or Registry.near(g.get("_path"))
    w = g["window"]
    w0 = w["start"] - dt.timedelta(days=int(w.get("warmup_days", 0)))
    notes = reg.check_window(G.market_names(g), w0, w["end"])   # raises HoldoutError on a sealed window
    if counts_only is None:
        counts_only = bool((g.get("report") or {}).get("counts_only", False))

    run_id = f"{dt.datetime.now():%Y%m%d-%H%M%S}-{ghash[:6]}"
    base = Path(out) if out else (Path(g["_path"]).parent if g.get("_path") else Path.cwd()) / "runs"
    run_dir = base / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    state = RunState(graph=g, run_dir=run_dir)
    for wn in warnings + notes:
        state.warn(wn)

    order = G.topo_order(g)
    blocks = {}
    for nid in order:
        n = g["nodes"][nid]
        blocks[nid] = get_block(n["block"])(nid, n.get("params"), state)
    for nid in order:
        blocks[nid].prepare(state)
    if state.universe is None:
        raise RuntimeError("no source loaded a market universe")
    sched = state.schedule if state.schedule is not None else pd.DataFrame(columns=["t", "event", "scoring"])
    times = sorted(sched["t"].unique())
    scoring_events = set(sched.loc[sched["scoring"], "event"])
    for t, lab in zip(sched["t"], sched["decision"]):
        state.decision_labels.setdefault(t, lab)

    collected: dict[str, list[pd.DataFrame]] = {nid: [] for nid in order}
    consumers = {nid: 0 for nid in order}
    for nid, n in g["nodes"].items():
        for ref in n["in"].values():
            consumers[G._ref(ref)[0]] = consumers.get(G._ref(ref)[0], 0) + 1
    state.broker = broker.Broker(state.quotes, state.universe, state.outcomes, sched, g.get("broker"))
    terminal = [nid for nid in order if _out_wires(type(blocks[nid])).get("out") == "orders" and consumers.get(nid, 0) == 0]
    scoring_t = set(sched.loc[sched["scoring"], "t"]) if len(sched) else set()

    for i, t in enumerate(times):
        t = pd.Timestamp(t)
        outs: dict[str, dict[str, pd.DataFrame]] = {}
        scoring = bool(sched.loc[sched["t"] == t, "scoring"].any())
        for nid in order:
            n = g["nodes"][nid]
            cls = type(blocks[nid])
            ins = {}
            for port, ref in n["in"].items():
                src, sport = G._ref(ref)
                ins[port] = outs[src][sport]
            ctx = Context(state, t, nid, scoring)
            res = blocks[nid].run(ctx, **ins)
            res = res if isinstance(res, dict) else {"out": res}
            ow = _out_wires(cls)
            for port, df in res.items():
                wire(ow[port]).check(df, f"{nid}.{port} at {t:%Y-%m-%d %H:%M}")
                if ow[port] == "evidence":
                    check_evidence_fence(df, t, f"{nid}.{port}")
            outs[nid] = res
            state.memory.setdefault(nid, []).append((t, {k: v for k, v in ins.items()}))
            out_df = res.get("out")
            if out_df is not None and len(out_df) and ow.get("out") in ("belief", "orders"):
                collected[nid].append(out_df)
        for nid in terminal:
            o = outs[nid].get("out")
            if o is not None and len(o):
                o = o[o["event"].isin(scoring_events)]
                if len(o):
                    state.broker.step(t, o)
        if progress is not None and (i % 10 == 0 or i == len(times) - 1):
            progress(i + 1, len(times), t)
        if not quiet and (i % 50 == 0 or i == len(times) - 1):
            print(f"  {i + 1}/{len(times)} decision times ({t:%Y-%m-%d %H:%M})", flush=True)

    def stack(nid):
        frames = [f for f in collected[nid] if len(f)]
        return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    beliefs, orders = {}, []
    for nid in order:
        cls = type(blocks[nid])
        kind = _out_wires(cls).get("out")
        if kind == "belief":
            b = stack(nid)
            if len(b):
                beliefs[nid] = b[b["event"].isin(scoring_events)].reset_index(drop=True)
        elif kind == "orders" and consumers.get(nid, 0) == 0:
            o = stack(nid)
            if len(o):
                orders.append(o[o["event"].isin(scoring_events)])
    orders_df = pd.concat(orders, ignore_index=True) if orders else pd.DataFrame(
        columns=["t", "ticker", "event", "action", "side", "style", "price", "contracts"])

    fills = state.broker.finish()
    card = score.scorecard(beliefs, fills, state.outcomes, state.universe, sched, g, counts_only)
    fam = g.get("family") or g.get("name", "")
    card["variants_tried"] = reg.variants(fam, w["start"], w["end"]) + (0 if any(
        r.get("graph_hash") == ghash for r in reg.runs()) else 1)
    exp = reg.registered(ghash)
    if card.get("bar"):
        card["bar"]["registered"] = bool(exp)
        if exp:
            card["bar"]["experiment"] = exp.get("id")
            graded = reg.grade(ghash, card["bar"], str(run_dir))
            if graded:
                card["bar"]["verdict"] = graded.get("verdict")
        elif g.get("bar"):
            state.warn("this graph has a bar that was not registered before the run (use `wt register` first); "
                       "it is graded here for reference only")

    pending = state.pending_tasks
    if pending:
        with open(run_dir / "reasoning_tasks.jsonl", "w") as f:
            for tsk in pending:
                f.write(json.dumps(tsk, default=str) + "\n")
        state.warn(f"{len(pending)} reasoning tasks are waiting for answers ({run_dir / 'reasoning_tasks.jsonl'}); "
                   "answer them, run `wt answer`, then run again")

    for nid, b in beliefs.items():
        b.assign(node=nid).to_parquet(run_dir / f"belief_{nid}.parquet", index=False)
    orders_df.to_parquet(run_dir / "orders.parquet", index=False)
    fills.to_parquet(run_dir / "fills.parquet", index=False)
    meta = {
        "run_id": run_id, "graph_name": g.get("name", ""), "graph_path": g.get("_path"), "graph_hash": ghash,
        "family": fam, "markets": venues.describe(venues.spec_of(g)), "venue": (g.get("markets") or {}).get("venue"),
        "window": {"start": str(w["start"]), "end": str(w["end"]), "warmup_days": int(w.get("warmup_days", 0))},
        "clock": clockmod.describe(clockmod.normalize(g)), "counts_only": counts_only, "windtunnel": __version__,
        "python": platform.python_version(), "pandas": pd.__version__, "started": dt.datetime.now().isoformat(),
        "seconds": round(time.time() - t0, 1), "decision_times": len(times),
        "events_scored": len(scoring_events), "warnings": state.warnings, "pending_tasks": len(pending),
        "node_stats": {nid: _jsonable(blk.stats) for nid, blk in blocks.items()},
        "graph": json.loads(json.dumps({k: v for k, v in g.items() if not k.startswith("_")}, default=str)),
    }
    (run_dir / "run.json").write_text(json.dumps(meta, indent=1, default=str))
    (run_dir / "scorecard.json").write_text(json.dumps(card, indent=1, default=str))
    reg.log_run({"time": dt.datetime.now().isoformat(), "run_dir": str(run_dir), "graph_hash": ghash, "family": fam,
                 "name": g.get("name", ""), "start": str(w["start"]), "end": str(w["end"]),
                 "verdicts": {k: (v.get("vs_baseline") or {}).get("verdict") for k, v in card["probes"].items()},
                 "pnl": (card.get("trading") or {}).get("pnl"), "bar": (card.get("bar") or {}).get("passed")})
    result = RunResult(run_dir=str(run_dir), scorecard=card, meta=meta)
    if render:
        from .render import render_run
        render_run(run_dir)
    return result


def _jsonable(x):
    return json.loads(json.dumps(x, default=str))
