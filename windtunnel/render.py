"""Reports: the studio page in read-only mode, saved as one self-contained HTML file with the graph, the block
catalog and the run's results inside. The same page the studio edits, so a report looks like the strategy you
built. Fonts and code are inlined; nothing loads from the network."""
from __future__ import annotations

import base64
import json
import math
from pathlib import Path

import pandas as pd

from . import __version__, clock as clockmod, graph as G, venues
from .blocks import catalog

STATIC = Path(__file__).parent / "studio" / "static"


def _clean(x):
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def _num(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return v.item()
    except AttributeError:
        return v


def fills_sample(run_dir: Path, counts_only: bool, limit: int = 30) -> list[dict]:
    p = run_dir / "fills.parquet"
    if not p.exists():
        return []
    f = pd.read_parquet(p)
    f = f[f["filled"] > 0].copy()
    if not len(f):
        return []
    f = f.sort_values("t", ascending=False).head(limit)
    cols = ["t", "ticker", "action", "side", "style", "price", "filled", "fair", "edge", "clv", "reason", "event_date"]
    if not counts_only:
        cols += ["pnl", "fee", "payout"]
    out = []
    for _, r in f.iterrows():
        d = {c: _num(r[c]) for c in cols if c in f.columns}
        d["t"] = str(d["t"])[:16]
        d["event_date"] = str(d.get("event_date"))
        out.append(_clean(d))
    return out


def run_payload(run_dir: str | Path) -> dict:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "run.json").read_text())
    card = json.loads((run_dir / "scorecard.json").read_text())
    keep = ("run_id", "graph_hash", "seconds", "decision_times", "events_scored", "warnings", "counts_only",
            "pending_tasks", "started", "windtunnel", "window", "markets", "clock", "venue", "node_stats")
    return _clean({"dir": str(run_dir), "meta": {k: meta.get(k) for k in keep}, "card": card,
                   "fills": fills_sample(run_dir, bool(meta.get("counts_only"))), "graph": meta.get("graph")})


def _graph_doc(g: dict) -> dict:
    from .studio.server import graph_json
    return {"path": Path(g["_path"]).name if g.get("_path") else "", "graph": graph_json(g), "errors": [],
            "warnings": [], "hash": G.graph_hash(g), "clock": clockmod.describe(clockmod.normalize(g)),
            "markets_text": venues.describe(venues.spec_of(g)), "runs": []}


def _page(boot: dict, title: str) -> str:
    html = (STATIC / "index.html").read_text()
    css = (STATIC / "studio.css").read_text()
    fonts = (STATIC / "fonts")
    for f in sorted(fonts.glob("*.woff2")):
        b64 = base64.b64encode(f.read_bytes()).decode()
        css = css.replace(f"url(fonts/{f.name})", f"url(data:font/woff2;base64,{b64})")
    js = (STATIC / "studio.js").read_text()
    data = json.dumps(_clean(boot), default=str).replace("</", "<\\/")
    html = html.replace('<link rel="stylesheet" href="static/studio.css">', f"<style>\n{css}\n</style>")
    html = html.replace('<script src="static/studio.js"></script>', f"<script>\n{js}\n</script>")
    html = html.replace("/*__WT_BOOT__*/null", data)
    html = html.replace("<title>Wind Tunnel</title>", f"<title>{_esc(title)} · Wind Tunnel</title>")
    return html


def render_run(run_dir: str | Path, out: str | Path | None = None) -> Path:
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "run.json").read_text())
    g = G.load({**meta["graph"], "_path": meta.get("graph_path")})      # the graph as it ran, not as edited since
    boot = {"mode": "static", "version": __version__, "catalog": catalog(), "doc": _graph_doc(g),
            "run": run_payload(run_dir)}
    target = Path(out) if out else run_dir / "report.html"
    target.write_text(_page(boot, g.get("name", "Wind Tunnel")))
    return target


def render_graph(graph_path: str | Path, out: str | Path | None = None) -> Path:
    g = G.load(graph_path)
    G.validate(g)
    boot = {"mode": "static", "version": __version__, "catalog": catalog(), "doc": _graph_doc(g), "run": None}
    target = Path(out) if out else Path(graph_path).with_suffix(".html")
    target.write_text(_page(boot, g.get("name", "Wind Tunnel")))
    return target


def _esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
