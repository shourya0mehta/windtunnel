# Graph files

A graph is a YAML file; the studio edits the same file. Everything that changes results is hashed (`wt validate`
prints the hash); the name, description, notes and layout are not.

```yaml
name: Fade the long shots on MLB games     # shown in the studio and reports
family: fade-longshots       # groups variants so the scorecard can count how many were tried
description: one paragraph on the idea
markets: {venue: kalshi, series: [KXFED]}  # which markets, below
window:
  start: 2026-06-01          # first settlement day scored
  end: 2026-09-30            # last settlement day scored
  warmup_days: 90            # days before start that train models but are never scored or traded
clock: {before_close: [24, 2]}             # when to decide, below
bankroll: 500                # dollars, used by sizers
nodes:
  <id>:
    block: <family.name>     # from `wt blocks`
    in: {<port>: <node id>}  # or <node id>.<port> when a block has several outputs
    params: {<name>: <value>}  # anything not set uses the block's default
broker: {...}                # fill rules, below
score: {...}                 # what gets compared, below
bar: {...}                   # the success bar, written before the run
layout: {<id>: [x, y]}       # where the studio drew each block
report: {counts_only: false} # true hides money (practice runs)
```

## Markets

| Venue | Form | Notes |
|---|---|---|
| Kalshi | `{venue: kalshi, series: [KXFED, KXCPIYOY]}` | Series tickers (`wt search kalshi ...`). Optional `events: [...]` to keep only some events. |
| Polymarket | `{venue: polymarket, events: [slug, ...]}` | Resolved event slugs (`wt search polymarket ...`). |
| Polymarket | `{venue: polymarket, tag: mlb, market_type: moneyline, history_days: 4}` | Every resolved event with the tag in the window. `market_type` keeps one kind of market (games list props under the same event), `match` keeps markets whose question matches a pattern, `history_days` limits how much price history per market is fetched, `half_spread` (default 0.01) sets the quote around Polymarket's hourly price, `pregame: false` lets game markets trade past the first pitch. |
| Your CSV | `{venue: csv, markets: m.csv, prices: p.csv, half_spread: 0.01, taker_fee: 0}` | `m.csv`: ticker, event, title, open_time, close_time, result (yes/no or 1/0), optional outcome, category, settle_time, exclusive. `p.csv`: ticker, time, and price or bid and ask, optional volume. Paths are relative to the graph. |

An exclusive event (exactly one market resolves Yes: candidates, brackets) is scored and normalized as one set.
Kalshi says so on the event; Polymarket marks it `negRisk`; for CSVs set `exclusive: true`. Every other market
is a binary question scored on its own.

## Clock

| Form | Decides |
|---|---|
| `{before_close: [168, 24, 2]}` | These many hours before each event closes. Labels like `24h before close`. |
| `{daily: ["15:00"]}` | Every day at these UTC times while a market is open. |
| `{every_hours: 6}` | Every 6 hours (00, 06, 12, 18 UTC) while a market is open. |
| `{event_day: ["D-1 21:00", "D 15:00"]}` | Fixed UTC times relative to the event's day (daily markets: weather, games). |

An event is only priced while its markets are open. Models fit per decision label, so one label per horizon is
the cleaner design (`before_close` does that).

## Broker (replay fill rules)

| Key | Default | Meaning |
|---|---|---|
| `discount` | 0.69 | Every fill is multiplied by this (a live bot's real fills ran at 0.69 of its replay's). Fills become expected contracts. |
| `min_depth` | 5 | Contracts always assumed takeable at the quote. |
| `default_depth` | 25 | Takeable contracts where the venue publishes no volume (Polymarket's history). |
| `volume_share` | 0.10 | A take can be at most this share of the contracts traded in the next `window_hours`. |
| `window_hours` | 6 | See above. |
| `queue` | 300 | Contracts ahead of a resting bid that joins the best bid (0 if it improved the spread). |
| `stop_minutes` | 30 | Resting bids are pulled this long before close (or at the event's next decision time). |
| `slippage` | 0.0 | Extra dollars per contract on takes, for stress tests. |

Fees are each venue's own: Kalshi's schedule (taker quadratic, makers only on series that list maker fees),
Polymarket's per-market fee schedule (takers only), or a flat `taker_fee` per contract for CSV markets.

## Score

| Key | Default | Meaning |
|---|---|---|
| `baseline` | none | The belief every probe is compared against. Use a `calibrate.market` block. |
| `probes` | all beliefs | Belief blocks to score. |
| `block_days` | 7 | Bootstrap block length in days (whole weeks resampled, since misses are shared). |
| `bootstrap` | 2000 | Bootstrap draws. |

## Bar

Write it before the first run, then `wt register` (or Write it down in the studio). The run grades it.

```yaml
bar:
  text: The pool beats the corrected market on log score, 95% interval wholly below zero.
  metric: log_score          # log_score | brier | rps | pnl | clv
  probe: pool                # for score metrics: the probe compared with score.baseline
  rule: interval_below_zero  # interval_below_zero | interval_above_zero | mean_below | mean_above
  threshold: 0               # optional, default 0
```

For `pnl` the interval is on daily profit; for `clv` on cents per contract. Score metrics use only clean rows (AI
rows that settled before the model's training cutoff are left out).
