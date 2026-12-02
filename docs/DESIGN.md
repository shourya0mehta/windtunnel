# Design

Two halves: the engine's decisions, and the studio's visual system.

## Engine decisions

- **Skill, engine and studio.** Claude is one way in (it turns ideas into graphs, answers AI reasoning tasks and
  explains results), the studio is the other (build by hand on a canvas). Both edit the same YAML file, and the
  studio reloads when the file changes. No accounts, no hosting, no keys: everything runs on your machine.
- **Any market.** Venues are adapters with one schema (universe, outcomes, hourly quotes): Kalshi (any series),
  Polymarket (resolved events), CSV (anything else). Exclusive events (candidates, brackets) and binary markets
  (thresholds, yes/no questions) are scored and calibrated each their own way. Weather is a pack, not the core.
- **Belief is the common currency.** Every block with an opinion outputs a probability per market, which is what
  makes blocks swappable and scoreable on one scale.
- **Tables on the cables.** Wires are pandas DataFrames with required columns, checked at every decision time.
- **A decision clock, not ticks.** Hours before close, daily, every few hours, or fixed times on the event day.
  Hourly prices are the finest data both venues publish for free history.
- **The broker runs inside the replay**, so exits can see positions. Fills are expected values (discounted
  fractional contracts), so runs are deterministic.
- **The bar is the market corrected for its own habits**, per decision time, never a raw forecast.
- **No market data in the repo.** Everything is fetched into a local cache; tests use synthetic markets.

## The studio's visual system

**Mode:** an operate surface (a tool used for long sessions), light, because it is used at a desk in daylight.

**Thesis:** build a strategy the way you patch a modular synth: modules with jacks, cables coloured by what they
carry, settings on the side, then test it in the tunnel. It refuses the dark canvas with neon wires that most node
editors and AI tools default to, and the dashboard of big-number tiles.

**Own world:** a pale workbench with a fine dot grid; white modules with one icon chip per family; thick cables
with a light casing and a slight sag; round jacks that fill when plugged. While a run is going, a light pulse
travels along the cables.

### Tokens

| Token | Value | Use |
|---|---|---|
| bg | `#ECEDEF` | canvas, with dots `#C7CCD2` every 24 px |
| panel / panel-2 | `#FFFFFF` / `#F6F7F8` | panels, modules / subtle fills |
| line / line-2 | `#E0E3E7` / `#D0D5DB` | panel borders / module and field borders |
| ink / ink-2 / ink-3 | `#14181D` / `#48525D` / `#636D78` | text (ink-3 passes 4.5:1 on white) |
| markets cable | `#5C6672` | prices as of each decision |
| evidence cable | `#0E8C82` | outside data and features |
| belief cable | `#2F57D0` | probabilities |
| orders cable | `#E2560A` | orders |
| pass / fail / warn | `#1D7748` / `#C2302F` / `#8F5600` | verdicts and money only, always with words |

Family icon chips use a pale tint of their own hue with a dark glyph (sources grey, transforms teal, models blue,
reasoners violet, calibrators steel, combiners indigo, gates stone, entries orange, exits red, sizing amber, risk
mauve). One drawn icon set, 1.7 px strokes.

### Type

IBM Plex Sans for everything people read, IBM Plex Mono only for tickers, block kinds and numbers in tables.
Bundled as woff2 (OFL), so the studio works offline. 14 px body, 15 px panel titles, 26 px for the empty state's
heading. Tabular numerals everywhere.

### Rules

- A cable's colour is its type; jacks only accept a cable of their own colour, and while dragging, the jacks that
  fit grow and the rest fade.
- Selection is an ink outline, never a coloured glow.
- Every verdict colour comes with a word ("better than the bar", "Failed").
- Money is written dollars first.
- Charts draw at their real pixel width, redrawn on resize.
- Reports are the studio page in read-only mode; on phones the canvas becomes a list of blocks in run order.
