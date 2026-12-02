"""Strategy graphs: a YAML file of nodes wired by typed ports. The studio edits the same file.

    name: Fade the long shots on Fed decisions
    markets: {venue: kalshi, series: [KXFED]}          # or {venue: polymarket, events: [...]}, or your CSVs
    window: {start: 2025-06-01, end: 2026-09-30, warmup_days: 120}
    clock: {before_close: [168, 24]}                   # or daily, every_hours, event_day
    bankroll: 500
    nodes:
      markets: {block: market.feed}
      market:  {block: model.market, in: {markets: markets}}
      bar:     {block: calibrate.market, in: {markets: markets, market: market}}
      ...
    score: {baseline: bar, probes: [market, mine]}
    bar: {text: ..., metric: log_score, probe: mine, rule: interval_below_zero}
    layout: {markets: [40, 60], ...}                   # where the studio drew each block (does not change results)

A node's `in` maps each input port to another node (its `out` port) or to `node.port`.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import yaml

from .blocks import get_block
from .wires import WIRES

TOP_KEYS = {"name", "description", "markets", "venue", "series", "window", "clock", "decisions", "bankroll", "nodes",
            "broker", "score", "bar", "family", "notes", "report", "author", "tags", "layout"}
ALIASES = {"kalshi.markets": "market.feed"}


class GraphError(ValueError):
    pass


def load(path_or_dict: str | Path | dict) -> dict:
    if isinstance(path_or_dict, dict):
        g = copy.deepcopy(path_or_dict)
        g.setdefault("_path", None)
    else:
        p = Path(path_or_dict)
        g = yaml.safe_load(p.read_text())
        if not isinstance(g, dict):
            raise GraphError(f"{p}: not a graph (expected a mapping)")
        g["_path"] = str(p)
    return normalize(g)


def normalize(g: dict) -> dict:
    m = dict(g.get("markets") or {})
    if g.get("series") and not m.get("series") and not m.get("events"):
        s = g["series"]
        m["series"] = [s] if isinstance(s, str) else list(s)
    m.setdefault("venue", g.get("venue") or "kalshi")
    for k in ("series", "events"):
        if isinstance(m.get(k), str):
            m[k] = [m[k]]
    g["markets"] = m
    g.pop("series", None)
    g.pop("venue", None)
    if g.get("decisions") and not g.get("clock"):
        g["clock"] = {"event_day": list((g["decisions"] or {}).get("hours_utc") or ["D 15:00"])}
    g.pop("decisions", None)
    g.setdefault("clock", {"daily": ["15:00"]})
    g.setdefault("layout", {})
    w = g.setdefault("window", {})
    for k in ("start", "end"):
        if k in w and isinstance(w[k], str):
            w[k] = dt.date.fromisoformat(w[k])
    w.setdefault("warmup_days", 0)
    g.setdefault("bankroll", 500)
    g.setdefault("broker", {})
    g.setdefault("score", {})
    nodes = g.get("nodes") or {}
    for nid, n in nodes.items():
        if not isinstance(n, dict) or "block" not in n:
            raise GraphError(f"node {nid!r} needs a `block:` field")
        n.setdefault("in", {})
        n.setdefault("params", {})
        n["block"] = ALIASES.get(n["block"], n["block"])
    g["nodes"] = nodes
    return g


def market_names(g: dict) -> list[str]:
    """Names blind windows are matched against: series tickers, event slugs, and the venue."""
    m = g.get("markets") or {}
    names = list(m.get("series") or []) + list(m.get("events") or [])
    if m.get("tag"):
        names.append(str(m["tag"]))
    return names + [str(m.get("venue", "kalshi"))]


def _ref(ref: str) -> tuple[str, str]:
    node, _, port = str(ref).partition(".")
    return node, port or "out"


def validate(g: dict) -> list[str]:
    """Raise GraphError on anything that would break a run. Returns soft warnings."""
    errors: list[str] = []
    warnings: list[str] = []
    unknown_top = sorted(k for k in g if k not in TOP_KEYS and not k.startswith("_"))
    if unknown_top:
        warnings.append(f"unknown top-level keys ignored: {unknown_top}")
    nodes = g["nodes"]
    if not nodes:
        errors.append("graph has no nodes")
    m = g.get("markets") or {}
    if m.get("venue") not in ("kalshi", "polymarket", "csv"):
        errors.append(f"markets.venue must be kalshi, polymarket or csv; got {m.get('venue')!r}")
    elif m["venue"] == "csv" and not (m.get("markets") and m.get("prices")):
        errors.append("CSV markets need `markets:` and `prices:` file paths")
    elif m["venue"] != "csv" and not (m.get("series") or m.get("events") or m.get("tag")):
        errors.append("choose markets: `markets: {venue: kalshi, series: [...]}` or Polymarket `events:` / `tag:`")
    try:
        from .clock import normalize as clock_normalize
        clock_normalize(g)
    except ValueError as e:
        errors.append(f"clock: {e}")
    w = g["window"]
    if not w.get("start") or not w.get("end"):
        errors.append("graph needs `window: {start: YYYY-MM-DD, end: YYYY-MM-DD}`")
    elif w["start"] > w["end"]:
        errors.append("window start is after its end")
    classes = {}
    for nid, n in nodes.items():
        try:
            classes[nid] = get_block(n["block"])
        except KeyError as e:
            errors.append(f"node {nid}: {e.args[0]}")
            continue
        try:
            classes[nid].resolve_params(n.get("params") or {})
        except ValueError as e:
            errors.append(f"node {nid}: {e}")
    for nid, n in nodes.items():
        cls = classes.get(nid)
        if not cls:
            continue
        for port, ref in n["in"].items():
            if port not in cls.inputs:
                errors.append(f"node {nid} ({cls.kind}) has no input port {port!r}; ports: {sorted(cls.inputs)}")
                continue
            src, sport = _ref(ref)
            if src not in nodes:
                errors.append(f"node {nid}.{port} points at unknown node {src!r}")
                continue
            scls = classes.get(src)
            if not scls:
                continue
            if sport not in scls.outputs:
                errors.append(f"node {nid}.{port}: {src} has no output {sport!r}; outputs: {sorted(scls.outputs)}")
                continue
            want, _ = cls.port_wire(port, "in")
            got, _ = scls.port_wire(sport, "out")
            if want != got:
                errors.append(f"node {nid}.{port} wants a {want} wire but {src}.{sport} makes {got}")
        for port in cls.inputs:
            _, optional = cls.port_wire(port, "in")
            if not optional and port not in n["in"]:
                errors.append(f"node {nid} ({cls.kind}) needs input {port!r}")
    try:
        topo_order(g)
    except GraphError as e:
        errors.append(str(e))
    makes_markets = [nid for nid, c in classes.items() if "markets" in [c.port_wire(p, "out")[0] for p in c.outputs]]
    if not makes_markets:
        errors.append("no node makes a markets wire (add a market.feed block)")
    sc = g.get("score") or {}
    belief_nodes = {nid for nid, c in classes.items() if c.outputs.get("out") == "belief"}
    for key in ("baseline",):
        if sc.get(key) and sc[key] not in belief_nodes:
            errors.append(f"score.{key} must name a node that makes a belief; got {sc[key]!r}")
    for pr in sc.get("probes") or []:
        if pr not in belief_nodes:
            errors.append(f"score.probes: {pr!r} does not make a belief")
    bar = g.get("bar")
    if bar:
        if not isinstance(bar, dict) or not bar.get("text"):
            errors.append("bar needs at least `text:` (the success bar, written before the run)")
        elif bar.get("rule") and bar["rule"] not in BAR_RULES:
            errors.append(f"bar.rule must be one of {sorted(BAR_RULES)}")
    if errors:
        raise GraphError("\n".join(f"- {e}" for e in errors))
    return warnings


BAR_RULES = {"interval_below_zero", "interval_above_zero", "mean_below", "mean_above"}


def topo_order(g: dict) -> list[str]:
    nodes = g["nodes"]
    deps = {nid: {_ref(r)[0] for r in n["in"].values()} for nid, n in nodes.items()}
    order, seen, temp = [], set(), set()

    def visit(n: str, path: list[str]):
        if n in seen:
            return
        if n in temp:
            raise GraphError(f"cycle in graph: {' -> '.join(path + [n])}")
        temp.add(n)
        for d in sorted(deps.get(n, ())):
            if d in nodes:
                visit(d, path + [n])
        temp.discard(n)
        seen.add(n)
        order.append(n)

    for n in nodes:
        visit(n, [])
    return order


def _canonical(g: dict) -> dict:
    keep = {k: v for k, v in g.items() if k in TOP_KEYS and k not in ("name", "description", "notes", "author",
                                                                       "tags", "report", "layout")}
    return json.loads(json.dumps(keep, sort_keys=True, default=str))


def graph_hash(g: dict) -> str:
    """Content hash of everything that changes results (not the name or notes)."""
    blob = json.dumps(_canonical(g), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def diff(a: dict, b: dict) -> list[str]:
    """Plain-words differences between two graphs, node by node."""
    out = []
    ca, cb = _canonical(a), _canonical(b)
    for k in sorted(set(ca) | set(cb)):
        if k == "nodes":
            continue
        if ca.get(k) != cb.get(k):
            out.append(f"{k}: {ca.get(k)!r} -> {cb.get(k)!r}")
    na, nb = ca.get("nodes", {}), cb.get("nodes", {})
    for nid in sorted(set(na) - set(nb)):
        out.append(f"removed node {nid} ({na[nid]['block']})")
    for nid in sorted(set(nb) - set(na)):
        out.append(f"added node {nid} ({nb[nid]['block']})")
    for nid in sorted(set(na) & set(nb)):
        x, y = na[nid], nb[nid]
        if x["block"] != y["block"]:
            out.append(f"node {nid}: block {x['block']} -> {y['block']}")
        for key in sorted(set(x.get("params", {})) | set(y.get("params", {}))):
            vx, vy = x.get("params", {}).get(key), y.get("params", {}).get(key)
            if vx != vy:
                out.append(f"node {nid}: {key} {vx!r} -> {vy!r}")
        if x.get("in") != y.get("in"):
            out.append(f"node {nid}: inputs {x.get('in')} -> {y.get('in')}")
    return out


def dump(g: dict) -> str:
    clean = {k: v for k, v in g.items() if not k.startswith("_")}
    return yaml.safe_dump(json.loads(json.dumps(clean, default=str)), sort_keys=False)


def edges(g: dict) -> list[dict[str, Any]]:
    out = []
    for nid, n in g["nodes"].items():
        cls = get_block(n["block"])
        for port, ref in n["in"].items():
            src, sport = _ref(ref)
            wire, _ = cls.port_wire(port, "in")
            out.append({"from": src, "from_port": sport, "to": nid, "to_port": port, "wire": wire})
    return out


__all__ = ["load", "validate", "topo_order", "graph_hash", "diff", "dump", "edges", "market_names", "GraphError",
           "WIRES"]
