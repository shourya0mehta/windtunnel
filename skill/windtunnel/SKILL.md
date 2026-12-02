---
name: windtunnel
description: Build, test and score prediction-market strategies on any Kalshi or Polymarket market (or your own market data) as graphs of blocks, in a visual studio or straight from the chat. Use for strategy ideas, bot designs, backtests, "is this market mispriced?", or checking whether a model, a dataset or an AI analyst beats the market.
---

# Wind Tunnel

Wind Tunnel is a lab for prediction-market strategies. A strategy is a graph of blocks joined by typed cables:
markets come in, models and AI analysts turn them into probabilities, rules turn probabilities into orders. The
engine replays the graph over real market history, never letting a block see anything before it was public, and
scores it against a bar that is hard to beat on purpose: the market itself, corrected for its own habits.

You (Claude) are one way in: you turn the person's idea into a graph, run it, answer the AI reasoning steps, and
explain the scorecard in plain words. The studio is the other way in. Both edit the same YAML file.

## 1. Setup

1. Check for the engine: `wt --help`. If missing: `pip install git+https://github.com/shourya0mehta/windtunnel`
   (add `--break-system-packages` in a managed Python). If that fails because the repository is private or not
   published yet, ask the person for their `windtunnel` folder or zip and run `pip install -e <folder>`.
2. Run `wt doctor`: it checks the cache and whether Kalshi, Polymarket and the weather archive are reachable. In a
   sandbox that blocks them, say so plainly and ask the person to allow those domains or to run the fetch on their
   own machine. Never route around a block with other tools.
3. Market data is cached in `~/.cache/windtunnel` (or `WINDTUNNEL_CACHE`). It is never committed or shared: venue
   data stays on the machine that fetched it.
4. Reference pages print with `wt guide NAME`: graph-spec, reasoning, method, contributing, blocks (they are also
   in `reference/` beside this file when the skill comes from the repository).

## 2. Two ways to build

- **The studio.** `wt studio [graph.yaml]` serves a canvas at http://127.0.0.1:8710 on the machine it runs on and
  opens the browser there, so it has to run on the person's own computer: in Claude Code, run it; in a cloud
  session, use a shell on their computer if the session has one, or give them the two commands (`pip install` and
  `wt studio`) and publish reports in the meantime. The person drags blocks from the palette, plugs cables between
  matching jacks (colours: markets slate, evidence teal, belief blue, orders orange), tunes settings in the right
  panel, picks markets in the market picker, presses Fetch data, then Run test, and reads the results under the
  canvas. When you edit the YAML file while the studio is open, it reloads the change by itself.
- **The chat.** Write or edit the graph YAML yourself (`wt guide graph-spec`), run it, and show the report: in
  Claude Code, open `runs/<id>/report.html`; in the Claude app, publish that file as an artifact (it is one
  self-contained page). The report is the studio page in read-only mode: the strategy block by block (each block
  shows what it found), each forecast against the bar, the money, calibration and the latest fills. While
  designing, before any run, `wt render my-idea.yaml` draws the strategy alone.

Offer the studio when the person wants to tinker; do it in the chat when they want an answer.

## 3. Finding markets

- Search: `wt search kalshi fed rate`, `wt search kalshi --category Sports nba`, `wt search polymarket election`.
- In the graph's `markets:` block:
  - Kalshi: `{venue: kalshi, series: [KXFED, KXCPIYOY]}` (series tickers; every settled market in the window).
  - Polymarket: `{venue: polymarket, events: [slug, ...]}` or `{venue: polymarket, tag: mlb, market_type:
    moneyline, history_days: 4}` (every resolved event with that tag; `market_type` keeps one kind of market, which
    matters for games that list props under the same event). Game markets stop trading for strategies at the
    first pitch.
  - Anything else: `{venue: csv, markets: my_markets.csv, prices: my_prices.csv}` (`wt guide graph-spec`).
- Market shapes: an exclusive event (candidates, temperature brackets: exactly one resolves Yes) is scored and
  normalized as a set; every other market is its own Yes/No question (thresholds like "above 3%" overlap).
- A test needs enough settled events: dozens to see anything, hundreds before a fitted model can learn. Weekly or
  monthly series give few; daily markets and games give many. Say so when a window is too thin.

## 4. The ideas you need

- **Four cable types.** `markets` (what is open at decision time t, priced as of t), `evidence` (outside data or
  features, each row stamped with when it became public), `belief` (a probability per market), `orders`. Belief
  is the common currency: any formula, model or AI analyst that outputs one can be swapped, stacked and scored the
  same way.
- **Block families.** sources, transforms, models, reasoners, calibrators, combiners, gates, entries, exits, sizing,
  risk. `wt blocks` lists every block with its ports and settings. Weather blocks are an optional pack.
- **The clock.** `clock: {before_close: [24, 2]}` (hours before each event closes), `{daily: ["15:00"]}`,
  `{every_hours: 6}`, or `{event_day: ["D-1 21:00"]}` for daily markets. Times are UTC.
- **The fence.** Evidence not public at t is refused (the run stops with a lookahead error). Outcomes reach blocks
  only after settlement. Warm-up days train models but are never scored or traded.
- **The bar.** `calibrate.market` is the market corrected per decision time (the market pool for exclusive
  events, a logistic fit for binary ones). A forecast beats it only when the whole 95% interval of its score
  difference sits below zero. Never a raw forecast, never the raw market.
- **Holding and exits.** Without an exit block, positions are held to settlement. `exit.rules` sells on a profit
  target, a stop, the edge going away, or a time before close (it reads `ctx.positions()`).
- **Blind windows.** `wt holdouts` lists them; `wt holdouts add` seals one. A run that touches a sealed window
  (warm-up included) is refused and fetches skip its dates until it opens. A window that has opened can be read,
  but an idea tuned on it needs a new blind window.

## 5. The loop for an idea

Say what you are doing in one line per step; do not narrate the commands.

1. **Pin the idea down in one sentence**: which markets, what the edge is supposed to be, when it decides.
2. **Start from a template**: `wt recipes`, then `wt new my-idea --from fade-longshots` (or New in the studio).
   Templates: market-check (is the price honest?), fade-longshots, near-certain (resting bids), momentum (ride the
   move, with exits), ai-analyst, forecast-vs-market (bring your own forecast CSV); weather-pool and
   weather-near-certain in the weather pack. Point `markets:` at the person's markets. Only use blocks that
   `wt blocks` lists; if the idea needs one that does not exist, see section 8.
3. **Write the success bar before any run** in `bar:` (text, metric, probe, rule), then `wt register my-idea.yaml`
   (or Write it down in the studio). A bar written after seeing results does not count.
4. **Fetch**: `wt fetch my-idea.yaml` (its markets for the window plus warm-up, and any pack data). Kalshi allows
   about one anonymous request every 2.5 seconds, so a season of a daily series takes a while; Polymarket is
   quicker. Start early and keep working.
5. **Run**: `wt validate my-idea.yaml && wt run my-idea.yaml`. The run folder holds `report.html`, the scorecard
   and every belief, order and fill.
6. **Read the scorecard honestly** (section 7), then change one thing and compare: `wt compare RUN_A RUN_B`.

## 6. AI reasoning steps (`reason.analyst`)

The analyst asks a model to think each event through. In `mode: session` (the default) you are that model:

1. A run writes `reasoning_tasks.jsonl` in the run folder and leaves that block's rows empty. `wt tasks RUN_DIR`
   shows them.
2. Answer every task by the rules in `wt guide reasoning`. Stand at the task's `as_of` time. Use only what the
   task shows and what was public before then. Do not search for anything later. If you recognize how the event
   turned out, do not use it; mark that answer `"recognized": true`.
3. Write one JSON line per task (`{"id": ..., "p": {...}, "why": ...}` or ledger shifts), then
   `wt answer RUN_DIR answers.jsonl`, then run again. Answers are cached, so reruns are free and identical.
4. Set the block's `knowledge_cutoff` to your training cutoff. Rows settled before it are labeled contaminated and
   kept out of every bar. If you do not know your cutoff, leave it blank and say nothing from this block counts.

With many tasks, answer in batches of about 20 and file each batch as you go. `mode: api` calls the Anthropic API
instead (needs `ANTHROPIC_API_KEY` and network access to api.anthropic.com).

## 7. Reading a scorecard

- **Lead with the verdict against the bar** in plain words: better, worse, or no clear difference, with the
  difference and its interval. "No clear difference" is the common honest answer; say it plainly.
- **Money second, dollars first**: profit on dollars spent, fees, worst day, deepest drop. Fills are already cut to
  69% of what the replay counted; treat replay dollars as good to about plus or minus 20%. A change counts only if
  its gain clears that band and the paired daily interval in `wt compare` sits on one side of zero.
- **The closing price** (bought below where the market closed, on average) shows skill sooner than profit, since
  each market resolves once. A positive interval there is a better sign than a lucky month of profit.
- **Say how many variants were tried** on the window; many variants on one window inflate the best one.
- **Counts-only runs** (practice and watch-only) show counts, never money, win rates or outcomes, until their
  scoring date.
- **AI rows**: report clean and contaminated counts; only clean rows count toward a bar.
- **Never call a result an edge** unless a bar registered beforehand passed on a window the idea was not tuned
  on. A trading change is the person's call; say you are not a financial advisor.

## 8. Adding a block

A block is one Python class (`wt guide contributing`):

```python
from windtunnel.blocks import Block, Param, register

@register
class Persistence(Block):
    kind = "model.persistence"
    family = "model"
    summary = "Tomorrow's value is today's, with spread learned walk-forward."
    inputs = {"markets": "markets", "evidence": "evidence"}
    outputs = {"out": "belief"}
    params = {"sd": Param(3.0, "Spread, in the outcome's units.")}

    def run(self, ctx, markets, evidence):
        ...  # rows with available_at <= ctx.t only; learn from ctx.known_outcomes()
        return belief_frame   # columns t, ticker, event, p (plus why, source)
```

Rules: use only what `ctx.t` allows; learn walk-forward (`ctx.past_inputs()`, `ctx.known_outcomes()`); refit on a
cadence and keep state on `self`; add a test on the synthetic markets (`windtunnel/data/synthetic.py`). It then
appears in `wt blocks`, the studio's palette and every report.

## 9. Never

- Never place, size or send a real order. Wind Tunnel has no order path and no keys; it replays and scores.
- Never commit, paste or pass on venue market data. Results and charts are fine; the raw prices stay in the cache.
- Never read outcomes from a sealed blind window, and never tune on a window after reading it without sealing a
  new one.
- Never report profit from practice or watch-only runs before their scoring date.
- Never state a market fact (a rule, a fee, a settlement source) from memory when the market's own rules are in
  the data; read them there.
