# Method

Wind Tunnel encodes one way of testing trading ideas, taken from a live bot on Kalshi's daily temperature
markets and a prediction-market desk, and made to work on any market. The rules are short because they are
strict.

## The testing rules

1. Write the success bar down before the test (`bar:` in the graph, then `wt register`).
2. Test walk-forward. Models fit only on decisions whose markets settled before the time being priced.
3. The bar for a model is the market itself, corrected per decision time. Never a raw forecast, never the raw
   market.
4. Discount every replay. A live bot's real fills ran at about 0.69 of the fills its replay assumed.
5. Say how many variants were tried. Many variants on one window inflate the best result.
6. Blind windows are scored once. Until a window opens, runs that touch it are refused and fetches skip its dates.
   Reading a window spends it: an idea tuned on it needs a new blind window.
7. Practice and watch-only results are counts only until their scoring date.

## The bar: the market, corrected for its own habits

Prices lean in known ways: long shots trade above how often they happen, favourites below, and prices far from
the close are timid. `calibrate.market` learns that lean from settled markets only (trailing window, weekly
refit, per decision time) and corrects for it:

- Exclusive events (candidates, brackets): `p_b ∝ m_b^α · exp(θ·z_b + κ·z_b²)`, a multinomial fit over each
  event's outcomes (the pool with no forecast). `z` is an outcome's place on the number line; outcomes
  without a number (candidates) get no shape terms.
- Binary markets: `logit p = a + b·logit(m) + c·logit(m)·h`, with `h` the time left on a log scale.

Both are pulled toward "trust the market" (α = 1, b = 1), so with little data they pass the market through. A
forecast that cannot beat this has learned nothing the market did not already know. `combine.pool` adds a
forecast to the same fits (`f_b^β`, `d·logit(f)`), which is how a model earns weight.

## What the scorecard measures

- **Log score per outcome set**: minus the log of the probability given to what happened. An exclusive event is
  one set (the winner's probability, normalized); every other market is its own Yes/No set. Lower is better.
- **Brier score** per market; **ranked probability score** for ordered ladders (being close counts).
- **Difference against the bar** with a 95% interval from a bootstrap that resamples whole weeks of settlement
  days, since misses on nearby days and related markets are shared.
- **By decision time**: the same comparison at each decision label.
- **Calibration**: outcomes given about X% and how often they happened.
- **Money**: profit on dollars spent, fees, worst day, deepest drop, a weekly-block interval on daily profit, the
  replay error band (plus or minus 20% of profit), and sells when the strategy exits early.
- **Closing price**: the last mid before close minus the price paid. Positive means you bought cheaper than
  where the market finished; it shows skill long before profit can.

## How the replay fills orders

Venues publish the best bid and ask once an hour (or less), not the queue, so a replay sees a thin slice of the
market. The broker runs inside the replay, so strategies see their own positions, and it is pessimistic on
purpose:

- A buy that takes pays the quote as of decision time (the ask for Yes, 1 minus the bid for No), capped at what
  plausibly sat there: at least 5 contracts, at most 10% of what traded in the next six hours, or 25 where the
  venue publishes no volume.
- A resting bid that joins the best bid waits behind 300 contracts; a trade or offer below it fills it; trades at
  its price eat the queue first. It is pulled at the event's next decision time or 30 minutes before close.
- A sell takes the bid for Yes (1 minus the ask for No), limited to what is held at that time. What is sold is not
  also settled; the rest is held to settlement.
- Every buy fill is multiplied by 0.69. Fees are the venue's own: Kalshi takers pay 0.07 x C x P x (1 - P) rounded
  up and makers pay only on series with maker fees; Polymarket takers pay C x rate x (P x (1 - P))^exponent from
  each market's own fee schedule and makers pay nothing; CSV markets take a flat fee per contract if you set one.

## Data

- Kalshi's public API: every series and category, settled markets, results, hourly candles. Settled markets move
  to Kalshi's historical endpoints about two months after settling; the fetcher routes for you. Anonymous reads
  are paced at one request every 2.5 seconds.
- Polymarket's public Gamma API (events, outcomes, fee schedules) and CLOB price history (one price an hour, 14
  days per request). Quotes are that price plus and minus a half spread.
- Your own markets and prices as CSV files, and your own evidence through `data.csv`, as long as every evidence
  row says when it became public.
- The weather pack: NOAA's National Blend of Models text guidance and the daily climate report, free through the
  Iowa Environmental Mesonet. A forecast run counts 90 minutes after it starts.
- Everything is cached locally and never redistributed.

## Known limits

- No queue data anywhere, so replay dollars are estimates (see the band). Polymarket's history has no bid, ask or
  volume at all, so its fills lean on `half_spread` and `default_depth`.
- Hourly prices: decisions use the last full hour before t. Strategies that live on minutes need finer data.
- Game markets stop trading for strategies at the first pitch (in-play prices are not modelled).
- Trackers (beliefs that update on live readings during an event) are a family with no built-in block yet.
