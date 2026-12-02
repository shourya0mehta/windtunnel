"""The registry: blind windows, pre-registered experiments and a ledger of every run.

It lives in a `.windtunnel/` folder next to your graphs (found by walking up from the graph, else created in the
current folder):
    holdouts.yaml     your blind test windows and the testing rules
    experiments.yaml  each experiment's bar, written before its run, then its verdict
    ledger.jsonl      one line per run, so the scorecard can say how many variants were tried on a window
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import json
import shutil
from pathlib import Path

import yaml

DEFAULT_HOLDOUTS = Path(__file__).parent / "registry" / "holdouts.yaml"


class HoldoutError(RuntimeError):
    pass


def today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def find_root(start: Path | None = None) -> Path:
    here = (start or Path.cwd()).resolve()
    if here.is_file():
        here = here.parent
    for p in [here, *here.parents]:
        if (p / ".windtunnel").is_dir():
            return p / ".windtunnel"
    root = here / ".windtunnel"
    root.mkdir(parents=True, exist_ok=True)
    return root


class Registry:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        hp = self.root / "holdouts.yaml"
        if not hp.exists():
            shutil.copy(DEFAULT_HOLDOUTS, hp)

    @classmethod
    def near(cls, graph_path: str | None) -> "Registry":
        return cls(find_root(Path(graph_path) if graph_path else None))

    # ------------------------------------------------------------ holdouts
    def holdouts(self) -> dict:
        return yaml.safe_load((self.root / "holdouts.yaml").read_text()) or {}

    def add_window(self, name: str, patterns: list[str], start: dt.date, end: dt.date, opens: dt.date,
                   note: str = "") -> dict:
        h = self.holdouts()
        h.setdefault("windows", [])
        h["windows"] = [w for w in (h["windows"] or []) if w.get("name") != name]
        w = {"name": name, "series": patterns, "start": str(start), "end": str(end), "opens": str(opens)}
        if note:
            w["note"] = note
        h["windows"].append(w)
        (self.root / "holdouts.yaml").write_text(yaml.safe_dump(h, sort_keys=False))
        return w

    def check_window(self, series: list[str], start: dt.date, end: dt.date, on: dt.date | None = None) -> list[str]:
        """Raise HoldoutError if [start, end] touches a sealed window for these series; return notes otherwise."""
        on = on or today()
        notes = []
        for w in self.holdouts().get("windows") or []:
            pats = w.get("series") or ["*"]
            if not any(fnmatch.fnmatch(s, p) for s in series for p in pats):
                continue
            ws, we = _d(w["start"]), _d(w["end"])
            if end < ws or start > we:
                continue
            opens = _d(w.get("opens") or we + dt.timedelta(days=1))
            if on < opens:
                raise HoldoutError(
                    f"This run touches the sealed blind window '{w['name']}' ({ws} to {we}), which opens {opens}. "
                    f"Move the window (and its warm-up) before {ws}, or wait. {w.get('note', '')}".strip())
            notes.append(f"Touches '{w['name']}' ({ws} to {we}), opened {opens}. {w.get('note', '')}".strip())
        return notes

    def sealed(self, series: str, on: dt.date | None = None) -> list[dict]:
        """Blind windows for this series that have not opened yet: [{name, start, end, opens}]."""
        on = on or today()
        out = []
        for w in self.holdouts().get("windows") or []:
            if not any(fnmatch.fnmatch(series, p) for p in (w.get("series") or ["*"])):
                continue
            ws, we = _d(w["start"]), _d(w["end"])
            opens = _d(w.get("opens") or we + dt.timedelta(days=1))
            if on < opens:
                out.append({"name": w["name"], "start": ws, "end": we, "opens": opens})
        return out

    def open_pieces(self, series: str, start: dt.date, end: dt.date, on: dt.date | None = None) -> tuple[list, list]:
        """Split [start, end] into the parts outside sealed windows. Returns (pieces, sealed windows hit)."""
        pieces, hit = [(start, end)], []
        for w in self.sealed(series, on):
            nxt = []
            for a, b in pieces:
                if b < w["start"] or a > w["end"]:
                    nxt.append((a, b))
                    continue
                if w not in hit:
                    hit.append(w)
                if a < w["start"]:
                    nxt.append((a, w["start"] - dt.timedelta(days=1)))
                if b > w["end"]:
                    nxt.append((w["end"] + dt.timedelta(days=1), b))
            pieces = nxt
        return pieces, hit

    def rules(self) -> list[str]:
        return self.holdouts().get("rules") or []

    # ------------------------------------------------------------ experiments
    def experiments(self) -> list[dict]:
        p = self.root / "experiments.yaml"
        if not p.exists():
            return []
        return (yaml.safe_load(p.read_text()) or {}).get("experiments") or []

    def _save_experiments(self, items: list[dict]) -> None:
        head = ("# Experiments: the bar is written before the run; the verdict after. Edit notes freely, but a bar\n"
                "# that changes after its run is a new experiment.\n")
        (self.root / "experiments.yaml").write_text(head + yaml.safe_dump({"experiments": items}, sort_keys=False))

    def register(self, graph: dict, ghash: str) -> dict:
        bar = graph.get("bar")
        if not bar or not bar.get("text"):
            raise ValueError("the graph has no `bar:`; write the success bar first (text, metric, probe, rule)")
        items = self.experiments()
        for e in items:
            if e.get("graph_hash") == ghash:
                return e
        n = len(items) + 1
        w = graph["window"]
        e = {
            "id": f"X{n:03d}",
            "date": str(today()),
            "name": graph.get("name", ""),
            "graph": graph.get("_path"),
            "graph_hash": ghash,
            "markets": graph.get("markets"),
            "window": f"{w['start']} to {w['end']}",
            "bar": bar,
            "variants_before": self.variants(graph.get("family") or graph.get("name", ""), w["start"], w["end"]),
            "verdict": "pending",
        }
        items.append(e)
        self._save_experiments(items)
        return e

    def grade(self, ghash: str, graded: dict, run_dir: str) -> dict | None:
        items = self.experiments()
        hit = None
        for e in items:
            if e.get("graph_hash") == ghash and e.get("verdict") == "pending":
                e["verdict"] = "passed" if graded.get("passed") else ("failed" if graded.get("passed") is False
                                                                       else "no result")
                e["result"] = {k: graded.get(k) for k in ("value", "lo", "hi") if k in graded}
                e["run"] = run_dir
                e["graded"] = str(today())
                hit = e
        if hit:
            self._save_experiments(items)
        return hit

    def registered(self, ghash: str) -> dict | None:
        for e in self.experiments():
            if e.get("graph_hash") == ghash:
                return e
        return None

    # ------------------------------------------------------------ ledger
    def log_run(self, entry: dict) -> None:
        with open(self.root / "ledger.jsonl", "a") as f:
            f.write(json.dumps(entry, default=str) + "\n")

    def runs(self) -> list[dict]:
        p = self.root / "ledger.jsonl"
        if not p.exists():
            return []
        return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]

    def variants(self, family: str, start: dt.date, end: dt.date) -> int:
        seen = set()
        for r in self.runs():
            if r.get("family") != family:
                continue
            try:
                rs, re_ = _d(r["start"]), _d(r["end"])
            except (KeyError, ValueError):
                continue
            if rs <= end and re_ >= start:
                seen.add(r.get("graph_hash"))
        return len(seen)


def _d(x) -> dt.date:
    return x if isinstance(x, dt.date) else dt.date.fromisoformat(str(x))
