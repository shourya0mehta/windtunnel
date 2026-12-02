"""Risk: caps on how much can be at stake, applied before anything reaches the broker.

Caps: worst-case loss per bracket, per event and in total, plus a shared budget for cities whose
weather moves together (forecast misses are correlated within about 65 miles). In a replay every order counts
against the caps as if it filled, which is the cautious reading.
"""
from __future__ import annotations

import pandas as pd

from .base import Block, Context, Param, register


@register
class Caps(Block):
    kind = "risk.caps"
    family = "risk"
    summary = "Trims or drops orders that would push dollars at risk past the caps."
    inputs = {"orders": "orders", "markets": "markets"}
    outputs = {"out": "orders"}
    params = {
        "max_per_market": Param(30.0, "Most dollars at risk in one market."),
        "max_per_event": Param(40.0, "Most dollars at risk in one event."),
        "max_open": Param(350.0, "Most dollars at risk across all unsettled events."),
        "groups": Param([], "Lists of series that share one budget (same weather), e.g. [[KXHIGHNY, KXHIGHTEWR]]."),
        "max_per_group": Param(60.0, "Most dollars at risk per group per event day."),
    }

    def __init__(self, node_id, params, run):
        super().__init__(node_id, params, run)
        self.book: list[dict] = []    # committed orders: ticker, event, series, day, cost, settle_time

    def run(self, ctx: Context, orders: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(orders):
            return orders
        meta = markets.drop_duplicates("ticker").set_index("ticker")
        open_book = [x for x in self.book if x["settle_time"] > ctx.t]
        self.book = open_book
        group_of = {}
        for i, grp in enumerate(self.p["groups"] or []):
            for s in grp:
                group_of[s] = i
        kept = []
        for _, r in orders.sort_values("edge", ascending=False).iterrows():
            if str(r.get("action", "buy")) == "sell":
                kept.append(r)          # selling only ever lowers exposure
                continue
            info = meta.loc[r["ticker"]] if r["ticker"] in meta.index else None
            series = info["series"] if info is not None and "series" in info else ""
            day = info["event_date"] if info is not None and "event_date" in info else None
            settle = (info["close_time"] + pd.Timedelta(days=1)) if info is not None and "close_time" in info \
                else ctx.t + pd.Timedelta(days=2)
            per_c = float(r["price"])
            room = min(
                self.p["max_per_market"] - sum(x["cost"] for x in self.book if x["ticker"] == r["ticker"]),
                self.p["max_per_event"] - sum(x["cost"] for x in self.book if x["event"] == r["event"]),
                self.p["max_open"] - sum(x["cost"] for x in self.book),
            )
            g = group_of.get(series)
            if g is not None:
                room = min(room, self.p["max_per_group"] - sum(
                    x["cost"] for x in self.book if group_of.get(x["series"]) == g and x["day"] == day))
            n = int(min(r["contracts"], max(room, 0) // per_c)) if per_c > 0 else 0
            if n < 1:
                self.bump("dropped")
                continue
            if n < r["contracts"]:
                self.bump("trimmed")
            r = r.copy()
            r["contracts"] = n
            kept.append(r)
            self.book.append({"ticker": r["ticker"], "event": r["event"], "series": series, "day": day,
                              "cost": n * per_c, "settle_time": settle})
        self.bump("kept", len(kept))
        return pd.DataFrame(kept, columns=orders.columns).reset_index(drop=True)
