# Changelog

## 0.2.0 (Dec 2, 2026)

Rebuilt to work on any market, with a studio to build in.

- Studio (`wt studio`): a canvas to drag blocks in, plug cables between matching jacks, tune settings, choose
  markets (search across Kalshi and Polymarket), fetch data and run, with results under the canvas. Undo, autosave,
  live validation, and it reloads when the graph file changes (so Claude and the canvas can share a strategy).
  Saved reports are the same page, read-only; on phones the strategy shows as a list of blocks.
- Venues: Kalshi (any series in any category), Polymarket (resolved events, hourly prices, per-market fees) and your
  own CSV files. `wt search` finds markets.
- A general clock: hours before close, daily, every few hours, or fixed times on the event day.
- Exclusive events and binary markets are scored and calibrated each their own way; the bar works on both.
- The broker runs inside the replay: positions, sells, and an exit block (profit target, stop, edge gone, time
  before close).
- New blocks: price features, keyword gate, fixed sizing, exit rules. Weather blocks move to an optional pack.
- Templates for any market: is the price honest, fade the long shots, rest bids on near-certain outcomes, ride the
  move, ask an AI analyst, your forecast vs the market; two weather templates in the weather pack.
- Default blind windows are now empty (`wt holdouts add` seals your own).


## 0.1.0 (Dec 2, 2026)

First build.

- Engine: typed wires (markets, evidence, belief, orders), a block registry, graphs in YAML with validation and a
  stable graph hash, a decision-time runner with a lookahead fence and warm-up days.
- 24 blocks across sources, models, a reasoner, calibrators, combiners, gates, deciders, a sizer and risk caps,
  including a live bot's market pool and the recalibrated-market bar.
- AI reasoning step (`reason.analyst`): session mode (the Claude in the conversation answers), API mode, cached
  answers, contamination labels from the model's training cutoff.
- Pessimistic replay broker: takes at the ask with a depth limit, resting bids behind the queue, fills discounted
  to 69%, Kalshi's fee schedule from Jul 7, 2026.
- Scorecard: per-event log score against the bar with intervals from resampled weeks, by decision time,
  calibration, closing-price comparison, money with a ±20% replay band, counts-only mode.
- Registry: success bars registered before a run and graded after, blind windows enforced (runs refused,
  fetches skip them), variants counted.
- Data: Kalshi's public API (live and historical tiers, paced), NOAA's blend and daily climate reports from the
  Iowa Mesonet archive, a local cache, synthetic markets for tests.
- Report: a self-contained page that draws the graph block by block, desktop and phone.
- Claude skill with references for the graph format, reasoning tasks, method and contributing, also
  printed by `wt guide`.
- Recipes: the forecast pool, near-certain resting bids (with and without the forecast), an AI analyst, a policy
  desk template, a starter.
