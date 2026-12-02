"""Pull the research sample into the local cache (never into the repo): Kalshi daily highs for NYC and Chicago,
Feb 1 to Sep 30, 2026 (all before Oct 1, 2026), plus NBM forecasts and climate reports."""
import datetime as dt
import logging
import sys

from windtunnel.data import iem, kalshi

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", stream=sys.stdout)
what = sys.argv[1] if len(sys.argv) > 1 else "kalshi"
if what == "iem":
    for st in ("KNYC", "KMDW"):
        f = iem.nbm_daily_highs(st, dt.date(2026, 2, 1), dt.date(2026, 9, 30))
        c = iem.cli_highs(st, dt.date(2026, 2, 1), dt.date(2026, 9, 30))
        print(st, "nbm rows", len(f), "cli rows", len(c), flush=True)
else:
    k = kalshi.KalshiPublic()
    for (a, b) in ((dt.date(2026, 6, 1), dt.date(2026, 9, 30)), (dt.date(2026, 2, 1), dt.date(2026, 5, 31))):
        for s in ("KXHIGHNY", "KXHIGHCHI"):
            m = kalshi.fetch_series(s, a, b, client=k)
            print("DONE", s, a, b, "markets", len(m), "calls", k.calls, flush=True)
print("ALL DONE", flush=True)
