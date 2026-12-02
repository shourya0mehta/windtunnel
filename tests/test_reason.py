import json

import pandas as pd

from windtunnel import runner
from windtunnel.blocks.reason import import_answers, parse_answer
from windtunnel.registry import Registry

from conftest import graph


def g(work, output="probability", cutoff="2026-03-20"):
    nodes = {
        "markets": {"block": "kalshi.markets"},
        "market": {"block": "model.market", "in": {"markets": "markets"}},
        "ai": {"block": "reason.analyst", "in": {"markets": "markets"} if output == "probability" else
               {"markets": "markets", "base": "market"},
               "params": {"mode": "session", "output": output, "knowledge_cutoff": cutoff}},
    }
    return graph(work, nodes, window={"start": "2026-03-18", "end": "2026-03-23", "warmup_days": 0},
                 decisions={"hours_utc": ["D 03:00"]}, score={"baseline": "market", "probes": ["ai"]},
                 name=f"reason {output}")


def run(work, gg):
    return runner.run(gg, out=work / "runs", render=False, quiet=True, registry=Registry(work / ".windtunnel"))


def test_session_round_trip(synth):
    work = synth["work"]
    r1 = run(work, g(work))
    tasks_file = r1.dir / "reasoning_tasks.jsonl"
    tasks = [json.loads(l) for l in tasks_file.read_text().splitlines()]
    assert len(tasks) == 6 and r1["meta"]["pending_tasks"] == 6
    assert "Do not look anything up" in tasks[0]["prompt"]
    # contaminated: settled on or before the cutoff (Mar 20)
    assert sum(1 for t in tasks if t["contaminated"]) == 2
    ans = work / "answers.jsonl"
    with open(ans, "w") as f:
        for t in tasks:
            n = len(t["tickers"])
            f.write(json.dumps({"id": t["id"], "p": {tk: 1 / n for tk in t["tickers"]}, "why": "flat"}) + "\n")
    n, problems = import_answers(ans, tasks_file)
    assert n == 6 and problems == []
    r2 = run(work, g(work))
    assert r2["meta"]["pending_tasks"] == 0
    c = r2["scorecard"]["probes"]["ai"]["contamination"]
    assert c == {"clean": 4, "contaminated": 2, "unknown": 0}


def test_answer_checks_catch_mistakes(tmp_path, synth):
    tasks = tmp_path / "tasks.jsonl"
    tasks.write_text(json.dumps({"id": "t1", "event": "E", "tickers": ["A", "B"], "output": "probability"}) + "\n")
    bad = tmp_path / "bad.jsonl"
    bad.write_text(json.dumps({"id": "t1", "p": {"A": 1.4}}) + "\n" + json.dumps({"id": "nope", "p": {}}) + "\n")
    n, problems = import_answers(bad, tasks)
    text = " ".join(problems)
    assert "leaves out ['B']" in text and "out of 0-1" in text and "not one of this run's tasks" in text


def test_ledger_shifts_are_capped(synth):
    work = synth["work"]
    r = run(work, g(work, output="ledger"))
    tasks = [json.loads(l) for l in (r.dir / "reasoning_tasks.jsonl").read_text().splitlines()]
    ans = work / "ledger.jsonl"
    with open(ans, "w") as f:
        for t in tasks:
            f.write(json.dumps({"id": t["id"], "shifts": [{"ticker": t["tickers"][0], "logodds": 5.0,
                                                          "evidence": "test", "expires": "2027-01-01"}]}) + "\n")
    import_answers(ans, r.dir / "reasoning_tasks.jsonl")
    r2 = run(work, g(work, output="ledger"))
    b = pd.read_parquet(r2.dir / "belief_ai.parquet")
    assert b["shift"].abs().max() <= 1.0 + 1e-9


def test_parse_answer_tolerates_fences():
    assert parse_answer('Here:\n```json\n{"p": {"A": 0.3}}\n```') == {"p": {"A": 0.3}}
