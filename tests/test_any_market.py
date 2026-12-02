"""Markets that are not weather ladders: binary threshold markets, Polymarket events, your own CSV files."""
import datetime as dt
import json
import math

import pandas as pd
import pytest

from windtunnel import runner, venues
from windtunnel.data import cache


@pytest.fixture(scope="module")
def binary(synth):
    from windtunnel.data import synthetic
    synthetic.build_binary(dt.date(2026, 1, 1), 150)
    return synth


def _g(work, markets, nodes, **kw):
    g = {"name": "t", "markets": markets, "window": {"start": "2026-03-15", "end": "2026-05-25", "warmup_days": 60},
         "clock": {"before_close": [24, 6]}, "nodes": nodes, "_path": str(work / "g.yaml")}
    g.update(kw)
    return g


def test_binary_markets_are_scored_one_by_one_and_the_bar_corrects_the_long_shot_bias(binary, tmp_path):
    g = _g(tmp_path, {"venue": "kalshi", "series": ["KXSYNB"]}, {
        "markets": {"block": "market.feed"},
        "market": {"block": "model.market", "in": {"markets": "markets"}},
        "bar": {"block": "calibrate.market", "in": {"markets": "markets", "market": "market"}},
    }, score={"baseline": "bar", "probes": ["market"]})
    r = runner.run(g, out=tmp_path / "runs", quiet=True, render=False)
    p = r["scorecard"]["probes"]
    assert p["market"]["sets"]["exclusive"] == 0 and p["market"]["sets"]["binary"] > 400
    # the synthetic market leans toward long shots; the recalibrated bar should be at least as good
    assert p["market"]["vs_baseline"]["logloss"]["diff"] > 0


def test_exits_sell_what_is_held(binary, tmp_path):
    g = _g(tmp_path, {"venue": "kalshi", "series": ["KXSYNB"]}, {
        "markets": {"block": "market.feed"},
        "market": {"block": "model.market", "in": {"markets": "markets"}},
        "buy": {"block": "decide.take", "in": {"belief": "market", "markets": "markets"},
                "params": {"margin": -0.05, "sides": "yes", "max_per_event": 1, "min_price": 0.3, "max_price": 0.7}},
        "size": {"block": "size.fixed", "in": {"orders": "buy"}, "params": {"dollars": 5}},
        "exit": {"block": "exit.rules", "in": {"markets": "markets"}, "params": {"before_close_hours": 12}},
    }, clock={"before_close": [30, 8]})
    r = runner.run(g, out=tmp_path / "runs", quiet=True, render=False)
    f = pd.read_parquet(r.dir / "fills.parquet")
    sells, buys = f[f["action"] == "sell"], f[f["action"] == "buy"]
    assert len(sells) and len(buys)
    # every sold contract came out of a position; what was sold is not also settled
    for tk, g_ in f.groupby("ticker"):
        bought = g_.loc[g_["action"] == "buy", "filled"].sum()
        sold = g_.loc[g_["action"] == "sell", "filled"].sum()
        held = g_.loc[g_["action"] == "buy", "held"].sum()
        assert sold <= bought + 1e-9 and abs(held - (bought - sold)) < 1e-6
    t = r["scorecard"]["trading"]
    assert t["sells"] == int((sells["filled"] > 0).sum())
    assert abs(t["pnl"] - round(f["pnl"].dropna().sum(), 2)) < 0.02


def test_polymarket_events_load_from_the_cache(synth):
    ev = {"slug": "mlb-aaa-bbb-2026-04-01", "title": "Team A vs. Team B", "closed": True, "negRisk": False,
          "tags": [{"label": "Sports"}, {"label": "MLB"}],
          "markets": [{"slug": "mlb-aaa-bbb-2026-04-01", "question": "Team A vs. Team B", "outcomes": '["Team A", "Team B"]',
                       "outcomePrices": '["1", "0"]', "clobTokenIds": '["111", "222"]', "startDate": "2026-03-28T12:00:00Z",
                       "gameStartTime": "2026-04-01 23:05:00+00", "closedTime": "2026-04-02 02:30:00+00",
                       "feesEnabled": True, "feeSchedule": {"rate": 0.05, "exponent": 1, "takerOnly": True},
                       "sportsMarketType": "moneyline"},
                      {"slug": "mlb-aaa-bbb-2026-04-01-first-inning", "question": "Run in the first inning?",
                       "outcomes": '["Yes", "No"]', "outcomePrices": '["0", "1"]', "clobTokenIds": '["333", "444"]',
                       "startDate": "2026-03-28T12:00:00Z", "closedTime": "2026-04-02 00:00:00+00", "sportsMarketType": "props"}]}
    from windtunnel.venues import polymarket as pm
    cache.write_json(ev, pm.event_path(ev["slug"]))
    t0 = pd.Timestamp("2026-03-30", tz="UTC")
    cache.write_parquet(pd.DataFrame({"ticker": ev["slug"], "end": [t0 + pd.Timedelta(hours=h) for h in range(60)],
                                      "p": [0.55] * 60}), pm.prices_path(ev["slug"]))
    uni, out, q = venues.load({"venue": "polymarket", "events": [ev["slug"]], "market_type": "moneyline"},
                              dt.date(2026, 3, 1), dt.date(2026, 4, 30))
    assert list(uni["ticker"]) == [ev["slug"]]                       # the prop was filtered out
    r = uni.iloc[0]
    assert r["outcome"] == "Team A" and not r["exclusive"] and r["fee_model"] == "polymarket" and r["fee_rate"] == 0.05
    assert r["close_time"] == pd.Timestamp("2026-04-01 23:05", tz="UTC")       # trading for strategies stops at first pitch
    assert out.iloc[0]["result"] == 1.0
    assert abs(q["yes_ask_close"].iloc[0] - 0.56) < 1e-9 and abs(q["yes_bid_close"].iloc[0] - 0.54) < 1e-9
    from windtunnel import fees
    assert fees.venue_fee(r, 0.5, 100, "take") == pytest.approx(100 * 0.05 * 0.25)
    assert fees.venue_fee(r, 0.5, 100, "make") == 0.0


def test_your_own_csv_markets_run_end_to_end(synth, tmp_path):
    rows, prices = [], []
    for i in range(80):
        d = pd.Timestamp("2026-02-01", tz="UTC") + pd.Timedelta(days=i)
        for k, p in enumerate([0.2, 0.8]):
            tk = f"E{i}-{k}"
            rows.append({"ticker": tk, "event": f"E{i}", "title": f"Thing {i}", "open_time": d - pd.Timedelta(days=2),
                         "close_time": d, "result": "yes" if (k == 1) == (i % 5 != 0) else "no", "exclusive": True})
            for hh in range(0, 48, 6):
                prices.append({"ticker": tk, "time": d - pd.Timedelta(hours=48 - hh), "price": p})
    pd.DataFrame(rows).to_csv(tmp_path / "m.csv", index=False)
    pd.DataFrame(prices).to_csv(tmp_path / "p.csv", index=False)
    g = {"name": "csv", "markets": {"venue": "csv", "markets": "m.csv", "prices": "p.csv"},
         "window": {"start": "2026-03-15", "end": "2026-04-20", "warmup_days": 30}, "clock": {"before_close": [12]},
         "nodes": {"markets": {"block": "market.feed"}, "market": {"block": "model.market", "in": {"markets": "markets"}}},
         "score": {"probes": ["market"]}, "_path": str(tmp_path / "g.yaml")}
    r = runner.run(g, out=tmp_path / "runs", quiet=True, render=False)
    card = r["scorecard"]["probes"]["market"]
    assert card["events"] > 20 and card["sets"]["exclusive"] == card["events"]
