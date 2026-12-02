# Wind Tunnel

**Test a prediction-market strategy before it flies.** Build it from blocks on a canvas (or just describe it to
Claude), replay it over real Kalshi or Polymarket history without ever letting it peek at the future, and see
whether it beats a bar that is hard to beat on purpose: the market itself, corrected for its own habits.

![The Wind Tunnel studio: blocks on the left, a strategy wired from them in the middle, the selected block's settings and score on the right, and how the strategy did underneath](docs/studio.png)

*A strategy that rides price moves on Polymarket's baseball games, Aug to Sep 2026. The tunnel's answer: its learned
odds are no better than the market, and after fees and the fill discount it lost $110.46 on $752.68 spent.*

## What you can do

- **Build any strategy from blocks.** Drag blocks onto the canvas and plug cables between matching jacks: market
  prices, outside data, features, models, an AI analyst, calibrators, gates, entries, exits, sizing and risk caps.
  Cables are typed and coloured, so a jack only takes a cable that fits.
- **Point it at any market.** Search every Kalshi series in every category, or Polymarket's resolved events (a
  tag, like every MLB game, or a list), or bring your own markets as CSV files.
- **Test it honestly.** Every block sees only what was public at each decision time. Outcomes reach models only
  after settlement. Fills are pessimistic (a queue ahead of resting bids, a depth cap on takes, every fill cut to
  69%) and fees are each venue's own.
- **Get a straight answer.** Each forecast is scored against the corrected market with an interval from
  resampled weeks, so "no clear difference" says so. Money comes with its worst day and deepest drop. Success
  bars are written down before a run and graded after; the scorecard counts how many variants you tried.
- **Ask an AI to reason.** The AI analyst block can be the Claude you are talking to (no key needed), under a time
  fence, with every answer cached and rows the model might remember kept out of the score.

## Quick start

```bash
pip install git+https://github.com/shourya0mehta/windtunnel
wt studio
```

The studio opens in your browser. Pick a template (Is the price honest?, Fade the long shots, Rest bids on
near-certain outcomes, Ride the move, Ask an AI analyst, Your forecast vs the market), choose markets, press
**Fetch data**, then **Run test**. Everything runs on your machine; market data is cached in
`~/.cache/windtunnel` and never leaves it.

The same from the command line:

```bash
wt search polymarket mlb                    # or: wt search kalshi fed rate
wt new my-idea --from fade-longshots        # a graph file to edit
wt register my-idea.yaml                    # write the success bar down first
wt fetch my-idea.yaml                       # its markets for the window, cached
wt run my-idea.yaml                         # replay, score, and save runs/<id>/report.html
```

The first fetch takes a while and later runs read the cache: a season of baseball games from Polymarket took
about 25 minutes, and Kalshi allows about one anonymous request every 2.5 seconds, so a season of a daily series
takes longer.

## Use it with Claude

`skill/windtunnel` is a Claude skill: describe an idea ("do Polymarket's baseball underdogs win less often than
their price says?") and Claude picks the markets, builds the graph, writes the bar, fetches, runs, answers the AI
reasoning tasks under the time fence, and reads you the scorecard in plain words. It edits the same file the
studio shows, and the studio reloads when the file changes, so you can build together.

- Claude Code: copy `skill/windtunnel` to `~/.claude/skills/windtunnel`.
- The Claude app: add the skill from `skill/windtunnel`.

## A graph

```yaml
name: Fade the long shots
markets: {venue: polymarket, tag: mlb, market_type: moneyline, history_days: 4}
window: {start: 2026-08-01, end: 2026-09-30, warmup_days: 45}
clock: {before_close: [2]}                 # decide two hours before each game
nodes:
  markets:  {block: market.feed}
  market:   {block: model.market, in: {markets: markets}}
  bar:      {block: calibrate.market, in: {markets: markets, market: market}}
  history:  {block: calibrate.table, in: {belief: market}}
  longshot: {block: gate.price_band, in: {belief: history, markets: markets}, params: {min_price: 0.15, max_price: 0.40}}
  fade:     {block: decide.take, in: {belief: longshot, markets: markets}, params: {margin: 0.02, sides: "no"}}
  size:     {block: size.fixed, in: {orders: fade}, params: {dollars: 10}}
score: {baseline: bar, probes: [market, history]}
bar:
  text: Daily profit after the fill discount has a 95% interval wholly above zero.
  metric: pnl
  rule: interval_above_zero
```

## Blocks

| Family | Blocks |
|---|---|
| Sources | Markets (Kalshi, Polymarket or CSV), your own data (CSV with a "public at" time) |
| Transforms | Price features (recent move, choppiness, volume, spread, time left, rank in the event) |
| Models | Market price, learned odds (walk-forward logistic regression), forecast to odds (any number: CPI, a rate, a temperature) |
| Reasoners | AI analyst (odds or a capped ledger of judgment calls) |
| Calibrators | Corrected market (the bar), history table (how often each price came true) |
| Combiners | Pool (market and model, weights learned from settled markets), blend, extremize, average |
| Gates | Liquidity, price band, time left, divergence, fresh data, stale quote, keywords |
| Entries and exits | Buy at the ask, rest a bid, exit rules (profit target, stop, edge gone, time before close) |
| Sizing and risk | Kelly size, fixed size, risk caps |
| Weather pack | NOAA forecast, climate report (for Kalshi's temperature markets) |

Every block's ports and settings: [`skill/windtunnel/reference/blocks.md`](skill/windtunnel/reference/blocks.md).
A new block is one Python class ([contributing](skill/windtunnel/reference/contributing.md)); it shows up in the
studio's palette by itself.

## How it decides what "good" means

The bar is the market corrected for its own habits, learned walk-forward from settled markets: long shots priced
above how often they happen, favourites below, prices too timid far from the close. For events with exclusive
outcomes it is a multinomial fit (the market pool from a live Kalshi bot); for yes/no markets, a logistic fit on
the price and the time left. A model that cannot beat it learned nothing the market did not already know. The
scorecard's measures and the fill rules are in [`method`](skill/windtunnel/reference/method.md).

## Not built yet

- Paper and live trading. Wind Tunnel replays history; it has no order path and holds no keys.
- Trackers: beliefs that update on live readings during an event.
- Minute-level prices and queue-level fills (neither venue publishes them in free history).

## Develop

```bash
pip install -e ".[dev]"
python -m pytest -q      # offline, on synthetic markets
```

MIT licensed. Not affiliated with Kalshi or Polymarket. Not financial advice: Wind Tunnel scores ideas; it does
not tell anyone what to trade.
