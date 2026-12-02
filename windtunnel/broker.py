"""Replay broker: which orders would have filled, at what price, what was held, and what it paid.

It runs inside the replay, decision time by decision time, so strategies can see their own positions
(ctx.positions()) and sell. Pessimistic by design, following a live bot's replay rules:
- Buys that take fill at the quote as of t (the ask for Yes, 1 - bid for No), never better. Size is capped at
  what could plausibly be there: max(min_depth, volume_share x contracts traded in the next window_hours), or
  default_depth where the venue publishes no volume (Polymarket's price history).
- Resting bids (makes) join the best bid behind `queue` contracts, or sit first in line if they improved the
  spread. A trade or offer through the price fills them; trades at the price eat the queue first. They are
  cancelled at the event's next decision time or `stop_minutes` before close.
- Sells take at the bid for Yes (1 - ask for No), limited to what is held at t.
- Every fill is multiplied by `discount` (0.69 by default: a live bot's real fills ran at 0.69 of what replays
  counted), so fills are expected contracts, and fees scale with them. Fees are the venue's own.
- Closing line value: the last mid before close minus the price paid. Positive means you bought cheaper than
  where the market finished.

Venues publish the best bid and ask once an hour (or less), not the queue, so a replay sees a thin slice of the
market. Treat replay dollars as good to about 20% at best.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from . import fees

DEFAULTS = {"discount": 0.69, "min_depth": 5, "default_depth": 25, "volume_share": 0.10, "window_hours": 6,
            "queue": 300, "stop_minutes": 30, "slippage": 0.0}

FILL_COLS = ["t", "ticker", "event", "action", "side", "style", "price", "contracts", "filled_raw", "filled", "held",
             "fee", "cost", "proceeds", "payout", "pnl", "close_mid", "clv", "fill_time", "settle_time", "event_date",
             "series", "reason", "edge", "fair"]


def settings(cfg: dict | None) -> dict:
    s = dict(DEFAULTS)
    s.update({k: v for k, v in (cfg or {}).items() if k in DEFAULTS})
    return s


def _clean(bid, ask):
    b = bid if (bid == bid and bid > 0) else math.nan
    a = ask if (ask == ask and ask < 1) else math.nan
    return b, a


class Broker:
    def __init__(self, quotes: pd.DataFrame, universe: pd.DataFrame, outcomes: pd.DataFrame,
                 schedule: pd.DataFrame | None, cfg: dict | None = None):
        self.s = settings(cfg)
        self.c: dict[str, pd.DataFrame] = {}
        if quotes is not None and len(quotes):
            for tk, g in quotes.sort_values(["ticker", "end"]).groupby("ticker", sort=False):
                self.c[tk] = g.reset_index(drop=True)
        self.meta = universe.drop_duplicates("ticker").set_index("ticker") if universe is not None else pd.DataFrame()
        self.res = outcomes.drop_duplicates("ticker").set_index("ticker") if outcomes is not None else pd.DataFrame()
        self.next_dec: dict[str, list] = {}
        if schedule is not None and len(schedule):
            for ev, g in schedule.groupby("event"):
                self.next_dec[ev] = sorted(g["t"])
        self.rows: list[dict] = []
        self.lots: list[dict] = []          # open buys: ticker, side, contracts left, price, fill_time, row index

    # ------------------------------------------------------------------ during the run
    def positions(self, t: pd.Timestamp) -> pd.DataFrame:
        live = [x for x in self.lots if x["left"] > 1e-9 and x["fill_time"] is not pd.NaT and x["fill_time"] <= t]
        if not live:
            return pd.DataFrame(columns=["ticker", "event", "side", "contracts", "avg_price", "first_fill"])
        df = pd.DataFrame(live)
        g = df.assign(cost=df["left"] * df["price"]).groupby(["ticker", "event", "side"]).agg(
            contracts=("left", "sum"), cost=("cost", "sum"), first_fill=("fill_time", "min")).reset_index()
        g["avg_price"] = g["cost"] / g["contracts"]
        return g[["ticker", "event", "side", "contracts", "avg_price", "first_fill"]]

    def step(self, t: pd.Timestamp, orders: pd.DataFrame) -> None:
        if orders is None or not len(orders):
            return
        o = orders.copy()
        if "action" not in o.columns:
            o["action"] = "buy"
        o["action"] = o["action"].fillna("buy")
        for _, r in o.sort_values("action").iterrows():      # buys before sells within one decision time
            (self._sell if r["action"] == "sell" else self._buy)(r)

    def _m(self, tk):
        return self.meta.loc[tk] if tk in self.meta.index else None

    def _buy(self, o) -> None:
        tk, s = o["ticker"], self.s
        c = self.c.get(tk, pd.DataFrame(columns=["end"]))
        mt = self._m(tk)
        close = mt["close_time"] if mt is not None else o["t"] + pd.Timedelta(days=1)
        if o["style"] == "take":
            raw, fill_t, px = self._take(o, c)
        else:
            later = [x for x in self.next_dec.get(o["event"], []) if x > o["t"]]
            until = min([close - pd.Timedelta(minutes=s["stop_minutes"])] + later[:1])
            raw, fill_t, px = self._make(o, c, until)
        filled = raw * s["discount"]
        fee = fees.venue_fee(mt, px, raw, o["style"]) * s["discount"] if raw > 0 and mt is not None else 0.0
        row = self._row(o, px, raw, filled, fee, fill_t, mt, c, close)
        row["cost"] = filled * px
        self.rows.append(row)
        if filled > 0:
            self.lots.append({"ticker": tk, "event": o["event"], "side": o["side"], "left": filled, "price": px,
                              "fill_time": fill_t, "row": len(self.rows) - 1})

    def _sell(self, o) -> None:
        tk = o["ticker"]
        held = [x for x in self.lots if x["ticker"] == tk and x["side"] == o["side"] and x["left"] > 1e-9
                and x["fill_time"] is not pd.NaT and x["fill_time"] <= o["t"]]
        have = sum(x["left"] for x in held)
        c = self.c.get(tk, pd.DataFrame(columns=["end"]))
        mt = self._m(tk)
        close = mt["close_time"] if mt is not None else o["t"]
        px = math.nan
        asof = c[c["end"] <= o["t"]] if len(c) else c
        if len(asof):
            b, a = _clean(asof.iloc[-1]["yes_bid_close"], asof.iloc[-1]["yes_ask_close"])
            px = b if o["side"] == "yes" else ((1 - a) if a == a else math.nan)
        want = min(float(o["contracts"]), have)
        if px != px or want <= 0:
            self.rows.append(self._row(o, float(o["price"]), 0.0, 0.0, 0.0, pd.NaT, mt, c, close))
            return
        after = c[(c["end"] > o["t"]) & (c["end"] <= o["t"] + pd.Timedelta(hours=self.s["window_hours"]))]
        vol = float(after["volume"].fillna(0).sum()) if "volume" in after and after["volume"].notna().any() else None
        depth = max(self.s["min_depth"], self.s["volume_share"] * vol) if vol is not None else self.s["default_depth"]
        sold = min(want, depth)        # held contracts are already discounted; no second discount on the way out
        fee = fees.venue_fee(mt, px, sold, "take") if mt is not None else 0.0
        basis, left = 0.0, sold
        for x in sorted(held, key=lambda x: x["fill_time"]):
            take = min(x["left"], left)
            basis += take * x["price"]
            x["left"] -= take
            left -= take
            if left <= 1e-12:
                break
        row = self._row(o, px, sold, sold, fee, o["t"], mt, c, close)
        row["proceeds"] = sold * px
        row["cost"] = 0.0
        row["pnl"] = sold * px - basis - fee
        row["held"] = 0.0
        self.rows.append(row)

    def _row(self, o, px, raw, filled, fee, fill_t, mt, c, close) -> dict:
        cm = self._close_mid(c, close)
        clv = ((cm - px) if o["side"] == "yes" else ((1 - cm) - px)) if cm == cm and raw > 0 else math.nan
        if o.get("action", "buy") == "sell" and clv == clv:
            clv = -clv                 # selling above the close is the good direction
        r = self.res.loc[o["ticker"]] if o["ticker"] in self.res.index else None
        return {"t": o["t"], "ticker": o["ticker"], "event": o["event"], "action": o.get("action", "buy") or "buy",
                "side": o["side"], "style": o["style"], "price": px, "contracts": o["contracts"], "filled_raw": raw,
                "filled": filled, "held": filled, "fee": fee, "cost": 0.0, "proceeds": 0.0, "payout": math.nan,
                "pnl": math.nan, "close_mid": cm, "clv": clv, "fill_time": fill_t,
                "settle_time": r["settle_time"] if r is not None else pd.NaT,
                "event_date": mt["event_date"] if mt is not None else None,
                "series": mt["series"] if mt is not None else "", "reason": o.get("reason", ""),
                "edge": o.get("edge", math.nan), "fair": o.get("fair", math.nan)}

    # ------------------------------------------------------------------ at the end
    def finish(self) -> pd.DataFrame:
        """Settle what is still held and return one row per order."""
        for x in self.lots:
            row = self.rows[x["row"]]
            row["held"] = x["left"]
        for row in self.rows:
            if row["action"] == "sell":
                continue
            r = self.res.loc[row["ticker"]] if row["ticker"] in self.res.index else None
            result = float(r["result"]) if r is not None and r["result"] == r["result"] else math.nan
            if result != result:
                continue
            win = (result == 1.0) if row["side"] == "yes" else (result == 0.0)
            row["payout"] = 1.0 if win else 0.0
            row["pnl"] = row["held"] * (row["payout"] - row["price"]) - row["fee"] if row["filled"] > 0 else 0.0
        return pd.DataFrame(self.rows, columns=FILL_COLS)

    # ------------------------------------------------------------------ fill rules
    @staticmethod
    def _close_mid(c: pd.DataFrame, close_time) -> float:
        if not len(c):
            return math.nan
        before = c[c["end"] <= close_time]
        for _, r in before.iloc[::-1].head(48).iterrows():
            b, a = _clean(r["yes_bid_close"], r["yes_ask_close"])
            if not (math.isnan(b) and math.isnan(a)):
                return ((0.0 if math.isnan(b) else b) + (1.0 if math.isnan(a) else a)) / 2
        return math.nan

    def _take(self, o, c: pd.DataFrame):
        t, s = o["t"], self.s
        if not len(c):
            return 0.0, pd.NaT, float(o["price"])
        asof = c[c["end"] <= t]
        if not len(asof):
            return 0.0, pd.NaT, float(o["price"])
        q = asof.iloc[-1]
        b, a = _clean(q["yes_bid_close"], q["yes_ask_close"])
        if o["side"] == "yes":
            if math.isnan(a) or a > o["price"] + 1e-9:
                return 0.0, pd.NaT, float(o["price"])
            px = a
        else:
            if math.isnan(b) or (1 - b) > o["price"] + 1e-9:
                return 0.0, pd.NaT, float(o["price"])
            px = 1 - b
        px = min(round(px + s["slippage"], 4), 0.99)
        after = c[(c["end"] > t) & (c["end"] <= t + pd.Timedelta(hours=s["window_hours"]))]
        known = "volume" in after and after["volume"].notna().any()
        avail = max(s["min_depth"], s["volume_share"] * float(after["volume"].fillna(0).sum())) if known \
            else s["default_depth"]
        return float(min(o["contracts"], math.floor(avail))), t, px

    def _make(self, o, c: pd.DataFrame, until):
        t, px, want, s = o["t"], float(o["price"]), float(o["contracts"]), self.s
        if not len(c):
            return 0.0, pd.NaT, px
        asof = c[c["end"] <= t]
        best = math.nan
        if len(asof):
            b, a = _clean(asof.iloc[-1]["yes_bid_close"], asof.iloc[-1]["yes_ask_close"])
            best = b if o["side"] == "yes" else ((1 - a) if a == a else math.nan)
        queue = s["queue"] if (best == best and px <= best + 1e-9) else 0.0
        got, first = 0.0, pd.NaT
        window = c[(c["end"] > t) & (c["end"] <= until)]
        has_vol = "volume" in window and window["volume"].notna().any()
        for _, r in window.iterrows():
            if got >= want:
                break
            vol = float(r["volume"]) if r["volume"] == r["volume"] else 0.0
            if o["side"] == "yes":
                lo_trade, lo_ask = r.get("price_low", math.nan), r.get("yes_ask_low", math.nan)
                through = (lo_trade == lo_trade and lo_trade < px - 1e-9) or (lo_ask == lo_ask and 0 < lo_ask < px - 1e-9)
                at = lo_trade == lo_trade and abs(lo_trade - px) < 1e-9
            else:
                hi_trade, hi_bid = r.get("price_high", math.nan), r.get("yes_bid_high", math.nan)
                mirror = 1 - px
                through = (hi_trade == hi_trade and hi_trade > mirror + 1e-9) or (hi_bid == hi_bid and hi_bid > mirror + 1e-9)
                at = hi_trade == hi_trade and abs(hi_trade - mirror) < 1e-9
            if through:
                got = want if has_vol else min(want, s["default_depth"])
            elif at and vol > 0:
                eat = min(queue, vol)
                queue -= eat
                got = min(want, got + (vol - eat))
            if got > 0 and first is pd.NaT:
                first = r["end"]
        return float(got), first, px


def simulate(orders: pd.DataFrame, quotes: pd.DataFrame, universe: pd.DataFrame, outcomes: pd.DataFrame,
             schedule: pd.DataFrame, cfg: dict | None = None) -> pd.DataFrame:
    """All orders at once (no positions during the run). Kept for tests and simple uses."""
    b = Broker(quotes, universe, outcomes, schedule, cfg)
    if orders is not None and len(orders):
        for t, g in orders.groupby("t", sort=True):
            b.step(t, g)
    return b.finish()
