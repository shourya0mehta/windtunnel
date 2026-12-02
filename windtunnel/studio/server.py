"""The studio's local server: `wt studio` serves the builder page and a small JSON API on 127.0.0.1.

Everything runs on your machine: graphs are YAML files in the folder you start it in, market data goes to the
local cache, runs go to runs/ next to each graph. Nothing is sent anywhere except the public market-data requests
a fetch makes.
"""
from __future__ import annotations

import datetime as dt
import json
import mimetypes
import shutil
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from .. import __version__, clock as clockmod, graph as G, venues
from ..blocks import catalog
from ..wires import WIRES

STATIC = Path(__file__).parent / "static"
RECIPES = Path(__file__).parent.parent / "recipes"


def _json(x) -> bytes:
    def default(o):
        if isinstance(o, (dt.date, dt.datetime)):
            return o.isoformat()
        if hasattr(o, "item"):
            return o.item()
        return str(o)
    return json.dumps(x, default=default, allow_nan=False).encode()


def _clean(x):
    """NaN and infinity are not JSON; send them as null."""
    if isinstance(x, float):
        return None if x != x or x in (float("inf"), float("-inf")) else x
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def graph_json(g: dict) -> dict:
    return _clean(json.loads(json.dumps({k: v for k, v in g.items() if not k.startswith("_")}, default=str)))


class Job:
    def __init__(self, kind: str):
        self.id = uuid.uuid4().hex[:10]
        self.kind, self.state, self.lines, self.progress, self.result, self.error = kind, "running", [], None, None, None
        self.started = time.time()

    def log(self, msg: str) -> None:
        self.lines.append(f"{time.strftime('%H:%M:%S')}  {msg}")
        self.lines = self.lines[-200:]

    def view(self) -> dict:
        return {"id": self.id, "kind": self.kind, "state": self.state, "lines": self.lines[-40:],
                "progress": self.progress, "result": self.result, "error": self.error,
                "seconds": round(time.time() - self.started, 1)}


class Studio:
    def __init__(self, folder: Path, graph_path: Path | None):
        self.folder = folder.resolve()
        self.graph_path = graph_path.resolve() if graph_path else None
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def path(self, p: str | None) -> Path:
        if not p:
            raise ValueError("no graph path given")
        q = Path(p)
        q = q if q.is_absolute() else self.folder / q
        q = q.resolve()
        if self.folder not in q.parents and q.parent != self.folder:
            raise ValueError("graphs must live inside the studio's folder")
        return q

    def graphs(self) -> list[dict]:
        out = []
        for p in sorted(self.folder.glob("*.y*ml")):
            try:
                g = yaml.safe_load(p.read_text()) or {}
            except yaml.YAMLError:
                continue
            if isinstance(g, dict) and "nodes" in g:
                out.append({"path": p.name, "name": g.get("name", p.stem), "mtime": p.stat().st_mtime})
        return sorted(out, key=lambda x: -x["mtime"])

    def recipes(self) -> list[dict]:
        out = []
        for p in sorted(RECIPES.glob("*.yaml")):
            g = yaml.safe_load(p.read_text())
            m = g.get("markets") or {}
            out.append({"id": p.stem, "name": g.get("name", p.stem), "description": " ".join((g.get("description") or "").split()),
                        "venue": m.get("venue", "kalshi"), "nodes": len(g.get("nodes") or {}),
                        "pack": "weather" if p.stem.startswith("weather") else ""})
        order = ["market-check", "fade-longshots", "near-certain", "momentum", "ai-analyst", "forecast-vs-market"]
        return sorted(out, key=lambda r: (r["pack"] != "", order.index(r["id"]) if r["id"] in order else 99))

    def load(self, p: Path) -> dict:
        g = G.load(p)
        out = {"path": p.name, "graph": graph_json(g), "mtime": p.stat().st_mtime, "errors": [], "warnings": []}
        try:
            out["warnings"] = G.validate(g)
            out["hash"] = G.graph_hash(g)
        except G.GraphError as e:
            out["errors"] = [x.lstrip("- ") for x in str(e).splitlines()]
        out["clock"] = self._clock_text(g)
        out["markets_text"] = venues.describe(venues.spec_of(g))
        out["runs"] = self.runs_for(p)
        return out

    @staticmethod
    def _clock_text(g: dict) -> str:
        try:
            return clockmod.describe(clockmod.normalize(g))
        except ValueError as e:
            return str(e)

    def validate(self, gj: dict, p: Path | None) -> dict:
        g = G.normalize({**gj, "_path": str(p) if p else None})
        try:
            warnings = G.validate(g)
            return {"errors": [], "warnings": warnings, "hash": G.graph_hash(g), "clock": self._clock_text(g),
                    "markets_text": venues.describe(venues.spec_of(g))}
        except G.GraphError as e:
            return {"errors": [x.lstrip("- ") for x in str(e).splitlines()], "warnings": [],
                    "clock": self._clock_text(g), "markets_text": venues.describe(venues.spec_of(g))}

    def save(self, gj: dict, p: Path) -> dict:
        g = G.normalize({**gj, "_path": str(p)})
        p.write_text(G.dump(g))
        res = self.validate(gj, p)
        res["mtime"] = p.stat().st_mtime
        return res

    def runs_for(self, p: Path) -> list[dict]:
        out = []
        base = p.parent / "runs"
        if not base.exists():
            return out
        for d in sorted(base.iterdir(), reverse=True):
            mj = d / "run.json"
            if not mj.exists():
                continue
            try:
                m = json.loads(mj.read_text())
            except json.JSONDecodeError:
                continue
            if Path(str(m.get("graph_path") or "")).resolve() != p.resolve():
                continue
            sc = {}
            try:
                sc = json.loads((d / "scorecard.json").read_text())
            except (OSError, json.JSONDecodeError):
                pass
            out.append({"dir": str(d), "id": m.get("run_id"), "hash": m.get("graph_hash"), "started": m.get("started"),
                        "pnl": (sc.get("trading") or {}).get("pnl"), "bar": (sc.get("bar") or {}).get("passed"),
                        "pending": m.get("pending_tasks", 0)})
            if len(out) >= 12:
                break
        return out

    def status(self, p: Path) -> dict:
        from ..fetching import estimate, packs_used, window_of
        g = G.load(p)
        spec = venues.spec_of(g)
        start, end = window_of(g)
        try:
            uni, _, q = venues.load(spec, start, end)
            n_events = int(uni["event"].nunique())
            priced = int(uni.loc[uni["ticker"].isin(set(q["ticker"])), "event"].nunique()) if len(q) else 0
        except (FileNotFoundError, ValueError, KeyError) as e:
            n_events, priced = 0, 0
        return {"events": n_events, "priced": priced, "ready": priced > 0, "estimate": estimate(g)["note"],
                "packs": sorted(packs_used(g)), "window": [str(start), str(end)], "markets_text": venues.describe(spec)}

    # ------------------------------------------------------------------ jobs
    def start(self, kind: str, fn) -> Job:
        job = Job(kind)
        with self.lock:
            busy = [j for j in self.jobs.values() if j.state == "running" and j.kind == kind]
            if busy:
                return busy[0]
            self.jobs[job.id] = job

        def work():
            try:
                job.result = fn(job)
                job.state = "done"
            except Exception as e:  # noqa: BLE001 - shown to the person in the studio
                job.error = f"{type(e).__name__}: {e}"
                job.log(traceback.format_exc(limit=3).strip().splitlines()[-1])
                job.state = "failed"
        threading.Thread(target=work, daemon=True).start()
        return job

    def fetch_job(self, p: Path) -> Job:
        from ..fetching import fetch_graph

        def fn(job):
            g = G.load(p)
            job.log(f"fetching {venues.describe(venues.spec_of(g))}")
            r = fetch_graph(g, progress=job.log)
            return {"skipped": r.get("skipped", [])}
        return self.start("fetch", fn)

    def run_job(self, p: Path) -> Job:
        from ..runner import run

        def fn(job):
            def prog(i, n, t):
                job.progress = {"i": i, "n": n, "t": str(t)[:16]}
            job.log("loading markets and preparing blocks")
            r = run(str(p), quiet=True, render=True, progress=prog)
            job.log("scored and saved")
            return {"dir": r["run_dir"]}
        return self.start("run", fn)


def make_handler(st: Studio):
    class H(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def ok(self, x) -> None:
            self._send(200, _json(_clean(x)))

        def fail(self, msg: str, code: int = 400) -> None:
            self._send(code, _json({"error": msg}))

        def body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path in ("/", "/index.html"):
                    html = (STATIC / "index.html").read_text().replace("/*__WT_BOOT__*/null", _json({"mode": "live"}).decode())
                    return self._send(200, html.encode(), "text/html; charset=utf-8")
                if u.path.startswith("/static/"):
                    f = (STATIC / u.path[len("/static/"):]).resolve()
                    if STATIC not in f.parents or not f.is_file():
                        return self.fail("not found", 404)
                    return self._send(200, f.read_bytes(), mimetypes.guess_type(f.name)[0] or "application/octet-stream")
                if u.path == "/api/boot":
                    p = st.path(q["path"]) if q.get("path") else st.graph_path
                    out = {"version": __version__, "catalog": catalog(), "folder": str(st.folder),
                           "wires": {k: w.meaning for k, w in WIRES.items()}, "recipes": st.recipes(),
                           "graphs": st.graphs(), "clock_kinds": clockmod.KINDS,
                           "categories": {"kalshi": venues.kalshi.CATEGORIES, "polymarket": venues.polymarket.CATEGORIES}}
                    if p and p.exists():
                        out["doc"] = st.load(p)
                    return self.ok(out)
                if u.path == "/api/graph":
                    return self.ok(st.load(st.path(q["path"])))
                if u.path == "/api/status":
                    return self.ok(st.status(st.path(q["path"])))
                if u.path == "/api/search":
                    return self.ok({"results": venues.search(q.get("venue", "kalshi"), q.get("q", ""),
                                                             category=q.get("category") or None, limit=40)})
                if u.path == "/api/job":
                    j = st.jobs.get(q.get("id", ""))
                    return self.ok(j.view()) if j else self.fail("no such job", 404)
                if u.path == "/api/run":
                    from ..render import run_payload
                    d = Path(q["dir"]).resolve()
                    if st.folder not in d.parents:
                        return self.fail("run folders must live inside the studio's folder")
                    return self.ok(run_payload(d))
                return self.fail("not found", 404)
            except Exception as e:  # noqa: BLE001
                return self.fail(f"{type(e).__name__}: {e}", 500)

        def do_POST(self):
            u = urlparse(self.path)
            try:
                b = self.body()
                if u.path == "/api/validate":
                    return self.ok(st.validate(b["graph"], st.path(b["path"]) if b.get("path") else None))
                if u.path == "/api/save":
                    return self.ok(st.save(b["graph"], st.path(b["path"])))
                if u.path == "/api/new":
                    name = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in b.get("name", "strategy")).strip("-")
                    dst = st.folder / f"{name or 'strategy'}.yaml"
                    i = 2
                    while dst.exists():
                        dst = st.folder / f"{name}-{i}.yaml"
                        i += 1
                    src = RECIPES / f"{b.get('recipe', 'market-check')}.yaml"
                    shutil.copy(src, dst)
                    return self.ok(st.load(dst))
                if u.path == "/api/fetch":
                    return self.ok(st.fetch_job(st.path(b["path"])).view())
                if u.path == "/api/runjob":
                    return self.ok(st.run_job(st.path(b["path"])).view())
                if u.path == "/api/register":
                    from ..registry import Registry
                    p = st.path(b["path"])
                    g = G.load(p)
                    G.validate(g)
                    e = Registry.near(str(p)).register(g, G.graph_hash(g))
                    return self.ok({"id": e["id"], "date": e["date"], "text": e["bar"]["text"]})
                return self.fail("not found", 404)
            except G.GraphError as e:
                return self.fail(str(e))
            except Exception as e:  # noqa: BLE001
                return self.fail(f"{type(e).__name__}: {e}", 500)

    return H


def serve(graph: str | None = None, port: int = 8710, open_browser: bool = True, folder: str = ".") -> int:
    f = Path(folder)
    gp = Path(graph) if graph else None
    if gp and not gp.is_absolute():
        gp = (Path.cwd() / gp)
    st = Studio(f, gp)
    srv = None
    for p in range(port, port + 20):
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", p), make_handler(st))
            port = p
            break
        except OSError:
            continue
    if srv is None:
        print("could not find a free port")
        return 1
    url = f"http://127.0.0.1:{port}/" + (f"?path={gp.name}" if gp else "")
    print(f"Wind Tunnel studio: {url}\n(folder: {st.folder}; Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
