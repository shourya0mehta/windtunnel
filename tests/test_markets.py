import datetime as dt
import math

import numpy as np
import pandas as pd

from windtunnel.blocks.base import region_probs
from windtunnel.blocks.sources import clean_quote
from windtunnel.clock import build_schedule, normalize, parse_decision
from windtunnel.venues import kalshi
from windtunnel.venues.base import infer_exclusive, strike_bounds


def test_strike_bounds_are_venue_neutral():
    assert strike_bounds("greater", 79, None) == (79, math.inf)       # above 79 (for whole degrees: 80 or above)
    assert strike_bounds("less", None, 72) == (-math.inf, 72)         # below 72 (71 or below)
    assert strike_bounds("between", 78, 79) == (78, 79)


def test_region_probs_with_a_reporting_step():
    # whole degrees: 'greater 79' means reported 80+, i.e. true value above 79.5
    p = region_probs(["greater", "less", "between"], [79, np.nan, 78], [np.nan, 72, 79], 79.6, 0.01, step=1)
    assert p[0] > 0.99 and p[1] < 0.01 and p[2] < 0.01
    # tenths of a percent: 'above 3.0' means reported 3.1+, i.e. above 3.05
    q = region_probs(["greater"], [3.0], [np.nan], 3.04, 0.001, step=0.1)
    assert q[0] < 0.01
    assert np.isnan(region_probs([""], [np.nan], [np.nan], 1, 1)[0])


def test_exclusive_inferred_only_for_tiling_brackets():
    lad = pd.DataFrame({"strike_type": ["less", "between", "greater"], "lo": [-np.inf, 72, 73], "hi": [72, 73, np.inf]})
    thr = pd.DataFrame({"strike_type": ["greater", "greater"], "lo": [2.5, 3.0], "hi": [np.inf, np.inf]})
    assert infer_exclusive(lad) and not infer_exclusive(thr)


def test_event_date_from_ticker():
    assert kalshi.event_date("KXHIGHNY-26SEP30") == dt.date(2026, 9, 30)
    assert kalshi.event_date("KXHIGHCHI-26FEB01") == dt.date(2026, 2, 1)
    assert kalshi.event_date("KXSENATE-26") is None


def test_market_row_falls_back_to_close_date():
    r = kalshi.market_row({"ticker": "X-1", "event_ticker": "KXPOLICY-ABC", "close_time": "2026-05-04T20:00:00Z",
                           "result": "yes", "yes_sub_title": "Yes"}, "KXPOLICY")
    assert r["event_date"] == dt.date(2026, 5, 4) and r["result"] == 1.0 and r["outcome"] == "Yes"


def test_empty_book_sides_are_missing():
    b, a, m = clean_quote(0.0, 1.0)
    assert math.isnan(b) and math.isnan(a) and math.isnan(m)
    b, a, m = clean_quote(0.0, 0.01)
    assert math.isnan(b) and a == 0.01 and abs(m - 0.005) < 1e-12


def test_clock_kinds():
    assert parse_decision("D-1 21:00") == (-1, 21, 0)
    assert normalize({"decisions": {"hours_utc": ["D 15:00"]}}) == {"kind": "event_day", "values": ["D 15:00"]}
    uni = pd.DataFrame({"event": ["E"], "event_date": [dt.date(2026, 3, 10)],
                        "open_time": [pd.Timestamp("2026-03-01", tz="UTC")], "close_time": [pd.Timestamp("2026-03-10 18:00", tz="UTC")]})
    s = build_schedule(uni, {"kind": "before_close", "values": [24.0, 2.0]}, dt.date(2026, 3, 1), dt.date(2026, 3, 31), 0)
    assert list(s["t"]) == [pd.Timestamp("2026-03-09 18:00", tz="UTC"), pd.Timestamp("2026-03-10 16:00", tz="UTC")]
    assert list(s["decision"]) == ["24h before close", "2h before close"] and s["scoring"].all()
    d = build_schedule(uni, {"kind": "daily", "values": ["15:00"]}, dt.date(2026, 3, 5), dt.date(2026, 3, 31), 2)
    assert d["t"].min() == pd.Timestamp("2026-03-03 15:00", tz="UTC") and len(d) == 8
    e = build_schedule(uni, {"kind": "every_hours", "values": [12.0]}, dt.date(2026, 3, 9), dt.date(2026, 3, 31), 0)
    assert e["t"].min() == pd.Timestamp("2026-03-09", tz="UTC") and len(e) == 4    # 00 and 12 UTC, before 18:00 close
