# Answering reasoning tasks

`reason.analyst` in session mode writes one task per event and decision time to `RUN_DIR/reasoning_tasks.jsonl`:

```json
{"id": "3f2a91c0d4e5b6a7", "node": "analyst", "as_of": "2026-09-14T21:00Z", "event": "KXFED-26SEP",
 "tickers": ["KXFED-26SEP-T3.75", "..."], "output": "probability", "prompt": "...", "contaminated": false}
```

`wt tasks RUN_DIR --full` prints the prompts. Each prompt carries the question, the market's own rules text, the
markets with their bids and asks, the evidence public at `as_of`, and the answer format.

## The time fence

- Stand at `as_of`. Use only the prompt and what was public before that moment.
- Do not search the web or open pages for anything published later. Do not use the result if you remember it.
- If you recognize how the event turned out, still answer from the prompt, and add `"recognized": true`. That row
  is then treated as contaminated.
- Start from the market and a base rate. Move away from the market only for a reason you can name, and say it in
  `why`. A forecaster that just copies the market adds nothing; one that moves without reason adds noise.

## Answer format

Probability tasks: one line per task, every ticker, probabilities between 0 and 1 (outcomes that exclude each other should add to
about 1; the engine normalizes it).

```json
{"id": "3f2a91c0d4e5b6a7", "p": {"KXFED-26SEP-T3.75": 0.04, "...": 0.31}, "why": "Two sentences."}
```

Ledger tasks: shifts on the log-odds scale on top of `base_p`, each with its evidence and an expiry. The total per
market is capped (default 1.0). Most events need no entry; return `"shifts": []` then.

```json
{"id": "...", "shifts": [{"ticker": "...", "logodds": 0.4, "evidence": "One line.", "expires": "2026-10-01"}],
 "why": "One sentence."}
```

Write all lines to a file, then `wt answer RUN_DIR answers.jsonl`. It checks every line (known id, every ticker,
values in range) and files the answers in the cache. Run the graph again and the node fills in.

## Contamination

Set the block's `knowledge_cutoff` to the answering model's training cutoff (YYYY-MM-DD). A row whose markets
settled on or before that date is contaminated: the model may have seen the outcome in training. The scorecard
counts clean, contaminated and unknown rows, and bars use clean rows only. Blank cutoff means unknown: nothing from
the block counts toward a bar.
