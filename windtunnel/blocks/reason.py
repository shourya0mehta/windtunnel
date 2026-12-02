"""Reasoners: an AI model thinks a market through and returns a belief.

Three ways to run it:
- session (default): the Claude you are talking to answers. A run writes one task per event to
  reasoning_tasks.jsonl and stops short of that node; Claude answers the tasks (skill: reference/reasoning.md),
  `wt answer` files the answers in the cache, and the rerun completes. No API key needed.
- api: calls the Anthropic API directly (needs ANTHROPIC_API_KEY and network access to api.anthropic.com).
- cache: only answers already in the cache, never asks.

Two kinds of output:
- probability: the model gives p per market (and optionally a range).
- ledger: the desk's way of letting judgment in without hiding it. The model gives log-odds shifts on top of a
  base belief, each with its evidence and an expiry date, and the total is capped.

Every answer is cached by a hash of everything that went into it (model, prompt, the time it stood at, the
quotes and the evidence), so a rerun is free and identical.

The time fence. A backtest of an AI forecaster leaks two ways: search can surface reports written after the
outcome, and the model's own training data may already contain it (Paleka et al., "Pitfalls in Evaluating
Language Model Forecasters", ICLR 2026; HINDCAST, 2026). Tasks tell the model the date it stands at and to use
nothing after it, and every row whose market settled before `knowledge_cutoff` is labeled contaminated. The
scorecard keeps clean and contaminated results apart, and only clean rows count toward a bar.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from ..data import cache
from .base import Block, Context, Param, logit, normalize_events, register, sigmoid

BELIEF_COLS = ["t", "ticker", "event", "p", "why", "source", "contaminated"]

DEFAULT_PROMPT = """You are a careful forecaster pricing a prediction market. You stand at {as_of} UTC.
Use only the information given here and what was public before {as_of}. Do not look anything up that was
published after that time, and do not use any memory of how this resolved.

Question: {question}
Resolution rules (read them closely, they decide what counts): {rules}

Markets in this event (Yes price = chance the market implies):
{markets}

Evidence available at {as_of}:
{evidence}

{output_instructions}"""

PROB_INSTRUCTIONS = """Answer with JSON only: {"p": {"<ticker>": <probability 0-1>, ...}, "why": "<two sentences>"}.
Give every ticker. When the outcomes exclude each other the probabilities should add to about 1. Start from the
base rate and the market, and move away from the market only for a reason you can name."""

LEDGER_INSTRUCTIONS = """The base belief for each market is given as base_p. Do not restate it. Write a ledger of
judgment calls the numbers miss: each entry is a log-odds shift for one ticker, with the evidence and an expiry
date. Shifts above 0.5 need strong, specific evidence. Most events need no entry at all.
Answer with JSON only: {"shifts": [{"ticker": "<ticker>", "logodds": <number>, "evidence": "<one line>",
"expires": "YYYY-MM-DD"}], "why": "<one sentence>"}"""


def task_id(payload: dict) -> str:
    blob = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def answer_path(tid: str) -> Path:
    return cache.path("reasoning", f"{tid}.json")


def load_answer(tid: str) -> dict | None:
    return cache.read_json(answer_path(tid))


def save_answer(tid: str, ans: dict) -> None:
    cache.write_json(ans, answer_path(tid))


def _fmt_markets(g: pd.DataFrame, base: pd.Series | None) -> str:
    lines = []
    for _, r in g.iterrows():
        lab = r.get("outcome") or r.get("title") or r["ticker"]
        bid = "none" if r["yes_bid"] != r["yes_bid"] else f"{r['yes_bid']:.2f}"
        ask = "none" if r["yes_ask"] != r["yes_ask"] else f"{r['yes_ask']:.2f}"
        extra = f", base_p {base[r['ticker']]:.3f}" if base is not None and r["ticker"] in base.index else ""
        lines.append(f"- {r['ticker']}: {lab} | bid {bid} / ask {ask}{extra}")
    return "\n".join(lines)


def _fmt_evidence(ev: pd.DataFrame | None, event: str, limit: int = 40) -> str:
    if ev is None or not len(ev):
        return "(none)"
    e = ev[ev["event"] == event] if "event" in ev.columns else ev
    if not len(e):
        return "(none)"
    e = e.drop(columns=[c for c in ("t",) if c in e.columns]).tail(limit)
    return e.to_csv(index=False)


@register
class Analyst(Block):
    kind = "reason.analyst"
    family = "reasoner"
    summary = "An AI analyst reads the event, the rules and the evidence, and returns odds or a capped ledger."
    notes = __doc__
    inputs = {"markets": "markets", "evidence": "evidence?", "base": "belief?"}
    outputs = {"out": "belief"}
    params = {
        "mode": Param("session", "Who answers: session (Claude in the chat), api, or cache only.",
                      ["session", "api", "cache"]),
        "output": Param("probability", "Odds per market, or ledger shifts on the base belief.",
                        ["probability", "ledger"]),
        "model": Param("claude-sonnet-5-5", "Model name for api mode, and part of the cache key."),
        "knowledge_cutoff": Param("", "Training cutoff of the answering model (YYYY-MM-DD). Rows that settled "
                                      "before it are labeled contaminated. Blank = unknown, nothing counts."),
        "prompt": Param("", "Prompt template file (blank = built-in). Fields: as_of, question, rules, markets, "
                            "evidence, output_instructions."),
        "ledger_cap": Param(1.0, "Ledger: most the shifts can move the log-odds."),
        "max_events_per_time": Param(25, "Cap on tasks per decision time (cost control)."),
        "every": Param("", "Only reason at these decision labels, e.g. '24h before close' (blank = all)."),
        "during_warmup": Param(False, "Also reason on warm-up days (only needed if a later block trains on this one)."),
    }

    def prepare(self, run) -> None:
        self.template = DEFAULT_PROMPT
        if self.p["prompt"]:
            p = Path(self.p["prompt"])
            if not p.is_absolute() and run.graph.get("_path"):
                p = Path(run.graph["_path"]).parent / p
            self.template = p.read_text()
        self.cutoff = dt.date.fromisoformat(self.p["knowledge_cutoff"]) if self.p["knowledge_cutoff"] else None

    def _contaminated(self, settle) -> bool | None:
        if self.cutoff is None:
            return None
        try:
            return pd.Timestamp(settle).date() <= self.cutoff
        except (TypeError, ValueError):
            return None

    def run(self, ctx: Context, markets: pd.DataFrame, evidence: pd.DataFrame | None = None,
            base: pd.DataFrame | None = None) -> pd.DataFrame:
        if not len(markets) or (not ctx.scoring and not self.p["during_warmup"]):
            return pd.DataFrame(columns=BELIEF_COLS)
        if self.p["every"] and "decision" in markets.columns:
            labels = {x.strip() for x in str(self.p["every"]).split(",")}
            markets = markets[markets["decision"].isin(labels)]
        if self.p["output"] == "ledger" and (base is None or not len(base)):
            ctx.warn("ledger output needs a base belief wired in; nothing produced")
            return pd.DataFrame(columns=BELIEF_COLS)
        base_p = base.set_index("ticker")["p"] if base is not None and len(base) else None
        out = []
        events = list(markets.groupby("event"))[: self.p["max_events_per_time"]]
        uni = ctx.universe.set_index("ticker") if ctx.universe is not None else None
        for event, g in events:
            g = g.sort_values(["lo", "ticker"]) if "lo" in g.columns else g
            meta = uni.loc[uni.index.intersection(g["ticker"])] if uni is not None else None
            rules = next((r for r in (meta["rules"] if meta is not None and "rules" in meta else []) if r), "(not given)")
            title = (g["event_title"].iloc[0] if "event_title" in g.columns and g["event_title"].iloc[0] else
                     (g["title"].iloc[0] if "title" in g.columns else event))
            exclusive = bool(g["exclusive"].iloc[0]) if "exclusive" in g.columns else False
            if len(g) > 1 and exclusive:
                question = (f"{title} ({event}). These {len(g)} outcomes exclude each other: exactly one resolves "
                            "Yes. Give each its chance.")
            elif len(g) > 1:
                question = (f"{title} ({event}). Each of these {len(g)} markets is its own Yes/No question "
                            "(they can overlap, like thresholds). Give each its chance.")
            else:
                question = g["title"].iloc[0] if "title" in g.columns and g["title"].iloc[0] else title
            instr = PROB_INSTRUCTIONS if self.p["output"] == "probability" else LEDGER_INSTRUCTIONS
            prompt = self.template.format(as_of=f"{ctx.t:%Y-%m-%d %H:%M}", question=question, rules=rules,
                                          markets=_fmt_markets(g, base_p), evidence=_fmt_evidence(evidence, event),
                                          output_instructions=instr)
            payload = {"model": self.p["model"], "output": self.p["output"], "prompt": prompt}
            tid = task_id(payload)
            ans = load_answer(tid)
            if ans is None and self.p["mode"] == "api":
                ans = self._ask_api(prompt)
                if ans is not None:
                    save_answer(tid, ans)
            settle = meta["settle_time"].max() if meta is not None and "settle_time" in meta and len(meta) else None
            contaminated = self._contaminated(settle)
            if ans is None:
                if self.p["mode"] != "cache":
                    ctx.run.pending_tasks.append({
                        "id": tid, "node": self.id, "as_of": f"{ctx.t:%Y-%m-%dT%H:%MZ}", "event": event,
                        "tickers": list(g["ticker"]), "output": self.p["output"], "prompt": prompt,
                        "contaminated": contaminated,
                    })
                self.bump("pending")
                continue
            self.bump("answered")
            if ans.get("recognized"):
                contaminated = True     # the model said it recognized the outcome
                self.bump("recognized")
            rows = self._apply(ctx, g, ans, base_p, contaminated)
            out.extend(rows)
        b = pd.DataFrame(out)
        if not len(b):
            return pd.DataFrame(columns=BELIEF_COLS)
        b = b.merge(markets[[c for c in ("t", "ticker", "lo", "hi", "exclusive") if c in markets.columns]],
                    on=["t", "ticker"], how="left")
        if self.p["output"] == "probability":
            b = normalize_events(b)
        return b

    def _apply(self, ctx, g, ans, base_p, contaminated) -> list[dict]:
        rows = []
        why = str(ans.get("why", ""))[:400]
        if self.p["output"] == "probability":
            pm = ans.get("p") or {}
            for tk in g["ticker"]:
                if tk not in pm:
                    continue
                try:
                    p = float(pm[tk])
                except (TypeError, ValueError):
                    continue
                rows.append({"t": ctx.t, "ticker": tk, "event": g["event"].iloc[0], "p": float(np.clip(p, 1e-4, 1 - 1e-4)),
                             "why": why, "source": self.id, "contaminated": contaminated})
        else:
            shifts: dict[str, float] = {}
            for s in ans.get("shifts") or []:
                try:
                    exp = dt.date.fromisoformat(str(s.get("expires"))) if s.get("expires") else None
                except ValueError:
                    exp = None
                if exp is not None and exp < ctx.t.date():
                    continue
                shifts[s.get("ticker")] = shifts.get(s.get("ticker"), 0.0) + float(s.get("logodds", 0.0))
            cap = self.p["ledger_cap"]
            for tk in g["ticker"]:
                if base_p is None or tk not in base_p.index:
                    continue
                sh = float(np.clip(shifts.get(tk, 0.0), -cap, cap))
                p = float(sigmoid(logit(base_p[tk]) + sh))
                rows.append({"t": ctx.t, "ticker": tk, "event": g["event"].iloc[0], "p": p, "shift": sh,
                             "why": why or "no ledger entry", "source": self.id, "contaminated": contaminated})
        return rows

    def _ask_api(self, prompt: str) -> dict | None:
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            self.run_state.warn(f"{self.id}: api mode needs ANTHROPIC_API_KEY; falling back to session tasks")
            return None
        try:
            r = requests.post("https://api.anthropic.com/v1/messages", timeout=120, headers={
                "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": self.p["model"], "max_tokens": 1200,
                      "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            text = "".join(c.get("text", "") for c in r.json().get("content", []))
            return parse_answer(text)
        except (requests.RequestException, ValueError) as e:
            self.run_state.warn(f"{self.id}: api call failed ({e}); task left for the session")
            return None


def parse_answer(text: str) -> dict:
    """Pull the JSON object out of a model reply (tolerates code fences and prose around it)."""
    s = text.strip()
    if "```" in s:
        parts = s.split("```")
        s = max(parts, key=lambda x: x.count("{")).lstrip("json").strip()
    i, j = s.find("{"), s.rfind("}")
    if i < 0 or j < 0:
        raise ValueError("no JSON object in answer")
    return json.loads(s[i:j + 1])


def import_answers(path: str | Path, tasks_path: str | Path | None = None) -> tuple[int, list[str]]:
    """File answers (JSONL: {"id": ..., ...answer}) into the cache. Returns (count, problems)."""
    known = None
    if tasks_path and Path(tasks_path).exists():
        known = {json.loads(l)["id"]: json.loads(l) for l in Path(tasks_path).read_text().splitlines() if l.strip()}
    n, problems = 0, []
    for i, line in enumerate(Path(path).read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            a = json.loads(line)
        except json.JSONDecodeError as e:
            problems.append(f"line {i}: not JSON ({e})")
            continue
        tid = a.pop("id", None)
        if not tid:
            problems.append(f"line {i}: missing id")
            continue
        if known is not None and tid not in known:
            problems.append(f"line {i}: id {tid} is not one of this run's tasks")
            continue
        if known is not None:
            t = known[tid]
            if t["output"] == "probability":
                pm = a.get("p") or {}
                miss = [tk for tk in t["tickers"] if tk not in pm]
                if miss:
                    problems.append(f"line {i}: answer for {t['event']} leaves out {miss}")
                bad = [tk for tk, v in pm.items() if not isinstance(v, (int, float)) or not 0 <= v <= 1]
                if bad:
                    problems.append(f"line {i}: probabilities out of 0-1 for {bad}")
        save_answer(tid, a)
        n += 1
    return n, problems
