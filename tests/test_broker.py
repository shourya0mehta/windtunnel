import math

import pandas as pd
import pytest

from windtunnel import broker

T = pd.Timestamp("2026-07-01 15:00", tz="UTC")


def candles(rows):
    base = {"yes_bid_open": 0, "yes_bid_high": 0, "yes_bid_low": 0, "yes_ask_open": 1, "yes_ask_high": 1,
            "yes_ask_low": 1, "price_high": math.nan, "price_low": math.nan, "volume": 0.0}
    return pd.DataFrame([{**base, "ticker": "M", **r} for r in rows])


UNI = pd.DataFrame([{"ticker": "M", "event": "E", "series": "S", "event_date": T.date(),
                     "close_time": T + pd.Timedelta(hours=10), "fee_type": "quadratic", "fee_multiplier": 1.0}])


def outcome(res):
    return pd.DataFrame([{"ticker": "M", "event": "E", "result": res, "settle_time": T + pd.Timedelta(hours=20)}])


def order(**kw):
    o = {"t": T, "ticker": "M", "event": "E", "side": "yes", "style": "take", "price": 0.40, "contracts": 10,
         "edge": 0.1, "fair": 0.5, "reason": ""}
    o.update(kw)
    return pd.DataFrame([o])


def test_take_fills_at_ask_with_volume_cap_and_discount():
    c = candles([{"end": T, "yes_bid_close": 0.38, "yes_ask_close": 0.40},
                 {"end": T + pd.Timedelta(hours=1), "yes_bid_close": 0.38, "yes_ask_close": 0.40, "volume": 30.0}])
    f = broker.simulate(order(contracts=10), c, UNI, outcome(1.0), None, {"discount": 0.5, "min_depth": 5,
                                                                          "volume_share": 0.1})
    r = f.iloc[0]
    assert r["filled_raw"] == 5 and r["filled"] == pytest.approx(2.5)        # max(5, 0.1*30) = 5, then halved
    assert r["price"] == 0.40
    assert r["pnl"] == pytest.approx(2.5 * 0.60 - r["fee"])


def test_take_no_fill_when_ask_moved_up_or_missing():
    c = candles([{"end": T, "yes_bid_close": 0.38, "yes_ask_close": 0.45}])
    assert broker.simulate(order(), c, UNI, outcome(1.0), None)["filled"].iloc[0] == 0
    c = candles([{"end": T, "yes_bid_close": 0.38, "yes_ask_close": 1.0}])
    assert broker.simulate(order(), c, UNI, outcome(1.0), None)["filled"].iloc[0] == 0


def test_no_side_pays_one_minus_bid():
    c = candles([{"end": T, "yes_bid_close": 0.70, "yes_ask_close": 0.72}])
    f = broker.simulate(order(side="no", price=0.30), c, UNI, outcome(0.0), None, {"discount": 1.0})
    assert f["price"].iloc[0] == pytest.approx(0.30) and f["payout"].iloc[0] == 1.0


def test_make_trade_through_fills_everything():
    c = candles([{"end": T, "yes_bid_close": 0.95, "yes_ask_close": 0.97},
                 {"end": T + pd.Timedelta(hours=1), "yes_bid_close": 0.95, "yes_ask_close": 0.97,
                  "price_low": 0.93, "volume": 50.0}])
    f = broker.simulate(order(style="make", price=0.95, contracts=20), c, UNI, outcome(1.0), None, {"discount": 1.0})
    assert f["filled_raw"].iloc[0] == 20


def test_make_waits_behind_the_queue():
    c = candles([{"end": T, "yes_bid_close": 0.95, "yes_ask_close": 0.97},
                 {"end": T + pd.Timedelta(hours=1), "yes_bid_close": 0.95, "yes_ask_close": 0.97,
                  "price_low": 0.95, "volume": 310.0}])
    f = broker.simulate(order(style="make", price=0.95, contracts=20), c, UNI, outcome(1.0), None,
                        {"discount": 1.0, "queue": 300})
    assert f["filled_raw"].iloc[0] == 10        # 310 traded at the price, 300 were ahead of us


def test_make_cancelled_before_close():
    late = T + pd.Timedelta(hours=9, minutes=50)
    c = candles([{"end": T, "yes_bid_close": 0.95, "yes_ask_close": 0.97},
                 {"end": late, "yes_bid_close": 0.95, "yes_ask_close": 0.97, "price_low": 0.90, "volume": 50.0}])
    f = broker.simulate(order(style="make", price=0.95, contracts=20), c, UNI, outcome(1.0), None,
                        {"discount": 1.0, "stop_minutes": 30})
    assert f["filled_raw"].iloc[0] == 0
