# Adding a block

A block is one Python class in `windtunnel/blocks/` (or in `windtunnel/packs/` when it only makes sense for one
kind of market). Registering it is all it takes to appear in `wt blocks`, the studio's palette, graphs and
reports.

```python
import pandas as pd
from windtunnel.blocks import Block, Param, register
from windtunnel.blocks.base import normalize_events, region_probs


@register
class Persistence(Block):
    kind = "model.persistence"          # family.name, unique
    family = "model"                    # one of the families in `wt blocks`
    summary = "Tomorrow's value is today's, spread learned walk-forward."
    notes = "Method, sources and caveats, shown in the studio's 'How it works'."
    inputs = {"markets": "markets", "evidence": "evidence"}   # add '?' for an optional port: "evidence?"
    outputs = {"out": "belief"}
    params = {"sd": Param(3.0, "Spread, in the outcome's units."), "step": Param(1.0, "Reporting unit.")}

    def run(self, ctx, markets, evidence):
        rows = []
        for event, g in markets.groupby("event"):
            e = evidence[(evidence["event"] == event) & (evidence["available_at"] <= ctx.t)]
            if not len(e):
                continue
            mu = float(e["value"].iloc[-1])
            p = region_probs(g["strike_type"], g["floor_strike"], g["cap_strike"], mu, self.p["sd"], self.p["step"])
            for tk, pi, ex in zip(g["ticker"], p, g["exclusive"]):
                rows.append({"t": ctx.t, "ticker": tk, "event": event, "p": pi, "exclusive": ex,
                             "why": f"persistence {mu}", "source": self.id})
        return normalize_events(pd.DataFrame(rows))
```

## What a block may see

- `ctx.t`: the decision time. Evidence must have `available_at <= ctx.t`; the runner refuses anything later.
- `ctx.known_outcomes()`: results of markets that had settled by `ctx.t`. The only way to learn from outcomes.
- `ctx.past_inputs()`: every input this node received at earlier decision times, stacked. Pair it with known
  outcomes to fit walk-forward.
- `ctx.positions()`: what the strategy holds at `ctx.t` (for exits).
- `self.p`: resolved params. `self.bump(key)` and `self.stats` show up on the block in the studio after a run.
- Keep fitted state on `self` and refit on a cadence (weekly is typical), not on every call.

## Wires

| Wire | Required columns |
|---|---|
| markets | t, ticker, event, yes_bid, yes_ask, mid (and venue, title, outcome, exclusive, strikes, hours_to_close, fees...) |
| evidence | t, available_at |
| belief | t, ticker, event, p (carry `exclusive` through so sets stay normalized) |
| orders | t, ticker, event, side, style, price, contracts (`action: sell` for exits) |

## A pack or a core block?

A core block works on any market. If a block needs data that only exists for some markets (weather forecasts for
temperature markets), put it in `windtunnel/packs/`, set `pack = "weather"` (or your pack's name) and register it
from `windtunnel/packs/__init__.py`; the studio shows the pack's name beside it. Give every block a short label in
`LABELS` in `windtunnel/blocks/__init__.py`.

## Tests

Add a test that runs the block inside a graph on the synthetic markets (`tests/conftest.py` gives you a fixture
and a `graph()` helper). `python -m pytest -q` must stay green. Then regenerate the catalog:
`wt blocks --md skill/windtunnel/reference/blocks.md`.

## Reference pages

The pages in `skill/windtunnel/reference/` ship twice: beside the skill, and inside the engine for `wt guide`.
After editing one, copy it to `windtunnel/guide/` (a test fails if the two drift). The block catalog is generated,
so `wt guide blocks` is always current.
