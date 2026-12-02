"""Entries, exits and sizing: turn a belief and the book into orders.

- decide.take: buy where the belief beats the price you can get by the fee plus a margin.
- decide.make: resting bids on outcomes the belief rates near-certain, under fair, never inside the spread
  (near-certain bets).
- exit.rules: sell what you hold when a rule fires (profit target, stop, edge gone, time before close).
- size.kelly / size.fixed: how many contracts.
Fees are the venue's own (Kalshi, Polymarket, or a flat fee for CSV markets).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .. import fees
from .base import Block, Context, Param, register

ORDER_COLS = ["t", "ticker", "event", "action", "side", "style", "price", "contracts", "fair", "edge", "reason"]


@register
class Take(Block):
    kind = "decide.take"
    family = "decide"
    summary = "Buys Yes or No where the belief beats the price you can actually get by the fee plus a margin."
    notes = ("YES edge = p - ask - fee(ask); NO edge = (1 - p) - (1 - bid) - fee(1 - bid). The price paid is the "
             "ask for Yes and 1 - bid for No. Fixed size here; wire a size.* block after it to size by edge.")
    inputs = {"belief": "belief", "markets": "markets"}
    outputs = {"out": "orders"}
    params = {
        "margin": Param(0.05, "Edge needed after the fee, in dollars per contract."),
        "contracts": Param(5, "Contracts per order before sizing."),
        "min_price": Param(0.03, "Never pay less than this (dust)."),
        "max_price": Param(0.97, "Never pay more than this."),
        "sides": Param("both", "Which sides may be bought.", ["both", "yes", "no"]),
        "max_per_event": Param(1, "Orders per event per decision time (best edges first; 0 = no limit)."),
        "skip_stale": Param(True, "Skip markets with a stale quote."),
        "every": Param("", "Only act at these decision labels, comma separated (blank = all)."),
    }

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief) or not len(markets):
            return pd.DataFrame(columns=ORDER_COLS)
        m = markets
        if self.p["every"] and "decision" in m.columns:
            m = m[m["decision"].isin({x.strip() for x in str(self.p["every"]).split(",")})]
        b = belief[["t", "ticker", "p"]].merge(m, on=["t", "ticker"], how="inner")
        if self.p["skip_stale"] and "stale" in b.columns:
            b = b[~b["stale"].fillna(True).astype(bool)]
        rows = []
        for _, r in b.iterrows():
            cands = []
            if self.p["sides"] in ("both", "yes") and r["yes_ask"] == r["yes_ask"]:
                px = float(r["yes_ask"])
                if self.p["min_price"] <= px <= self.p["max_price"]:
                    cands.append(("yes", px, r["p"], r["p"] - px - fees.per_contract(r, px)))
            if self.p["sides"] in ("both", "no") and r["yes_bid"] == r["yes_bid"]:
                px = round(1 - float(r["yes_bid"]), 4)
                if self.p["min_price"] <= px <= self.p["max_price"]:
                    cands.append(("no", px, 1 - r["p"], (1 - r["p"]) - px - fees.per_contract(r, px)))
            for side, px, fair, edge in cands:
                if edge >= self.p["margin"]:
                    rows.append({"t": ctx.t, "ticker": r["ticker"], "event": r["event"], "action": "buy",
                                 "side": side, "style": "take", "price": px, "contracts": int(self.p["contracts"]),
                                 "fair": float(fair), "edge": float(edge),
                                 "reason": f"{side} at {px:.2f}, fair {fair:.3f}, edge {edge*100:.1f}c after fee"})
        o = pd.DataFrame(rows, columns=ORDER_COLS)
        if len(o) and self.p["max_per_event"]:
            o = o.sort_values("edge", ascending=False).groupby(["t", "event"]).head(int(self.p["max_per_event"]))
        self.bump("orders", len(o))
        return o.reset_index(drop=True)


@register
class Make(Block):
    kind = "decide.make"
    family = "decide"
    summary = "Rests bids on outcomes the belief rates near-certain, under fair, never inside the spread."
    notes = ("Fair win chance >= min_prob, bid at least min_edge under fair, within [min_price, max_price], "
             "joining the best bid rather than improving it. Fills are judged by the broker's queue rule: behind 300 contracts at the "
             "best bid, filled when the price trades through.")
    inputs = {"belief": "belief", "markets": "markets"}
    outputs = {"out": "orders"}
    params = {
        "min_prob": Param(0.97, "Fair win chance needed."),
        "min_edge": Param(0.02, "Bid at least this far under fair (dollars)."),
        "min_price": Param(0.60, "Lowest bid."),
        "max_price": Param(0.98, "Highest bid."),
        "contracts": Param(25, "Contracts per resting order."),
        "max_cost": Param(40.0, "Most dollars per order."),
        "improve": Param(False, "Allow stepping one cent inside the spread."),
        "sides": Param("both", "Which sides may be bid.", ["both", "yes", "no"]),
        "every": Param("", "Only act at these decision labels (blank = all)."),
    }

    def run(self, ctx: Context, belief: pd.DataFrame, markets: pd.DataFrame) -> pd.DataFrame:
        if not len(belief) or not len(markets):
            return pd.DataFrame(columns=ORDER_COLS)
        m = markets
        if self.p["every"] and "decision" in m.columns:
            m = m[m["decision"].isin({x.strip() for x in str(self.p["every"]).split(",")})]
        b = belief[["t", "ticker", "p"]].merge(m, on=["t", "ticker"], how="inner")
        rows = []
        for _, r in b.iterrows():
            for side, fair, best_bid, best_ask in (
                    ("yes", r["p"], r["yes_bid"], r["yes_ask"]),
                    ("no", 1 - r["p"], (1 - r["yes_ask"]) if r["yes_ask"] == r["yes_ask"] else math.nan,
                     (1 - r["yes_bid"]) if r["yes_bid"] == r["yes_bid"] else math.nan)):
                if self.p["sides"] not in ("both", side) or fair < self.p["min_prob"]:
                    continue
                px = math.floor((fair - self.p["min_edge"]) * 100 + 1e-9) / 100
                if best_bid == best_bid:
                    px = min(px, round(best_bid + (0.01 if self.p["improve"] else 0.0), 2))
                if best_ask == best_ask:
                    px = min(px, round(best_ask - 0.01, 2))
                if not self.p["min_price"] <= px <= self.p["max_price"]:
                    continue
                n = int(min(self.p["contracts"], self.p["max_cost"] // max(px, 0.01)))
                if n <= 0:
                    continue
                rows.append({"t": ctx.t, "ticker": r["ticker"], "event": r["event"], "action": "buy", "side": side,
                             "style": "make",
                             "price": px, "contracts": n, "fair": float(fair), "edge": float(fair - px),
                             "reason": f"rest {side} bid {px:.2f} under fair {fair:.3f}"})
        self.bump("orders", len(rows))
        return pd.DataFrame(rows, columns=ORDER_COLS)


@register
class Kelly(Block):
    kind = "size.kelly"
    family = "size"
    summary = "Sizes each order by a fraction of the Kelly bet for its edge, against the bankroll."
    notes = ("For a contract costing c (price plus fee) that wins with chance q, the Kelly fraction of bankroll "
             "is (q - c)/(1 - c). The desk sized at a quarter of that. Orders that size to zero are dropped.")
    inputs = {"orders": "orders"}
    outputs = {"out": "orders"}
    params = {
        "fraction": Param(0.25, "Share of the Kelly bet (0.25 = quarter Kelly)."),
        "bankroll": Param(0.0, "Dollars (0 = the graph's bankroll)."),
        "max_cost": Param(50.0, "Most dollars per order."),
        "max_contracts": Param(200, "Most contracts per order."),
    }

    def run(self, ctx: Context, orders: pd.DataFrame) -> pd.DataFrame:
        if not len(orders):
            return orders
        bank = self.p["bankroll"] or float(ctx.graph.get("bankroll", 500))
        o = orders.copy()
        out = []
        for _, r in o.iterrows():
            if str(r.get("action", "buy")) == "sell":
                out.append(r)
                continue
            fee_pc = max(0.0, float(r["fair"]) - float(r["price"]) - float(r["edge"])) \
                if r["style"] == "take" and r.get("edge") == r.get("edge") else 0.0
            c = r["price"] + fee_pc
            q = r["fair"]
            if not 0 < c < 1:
                continue
            f = (q - c) / (1 - c)
            if f <= 0:
                continue
            dollars = min(self.p["fraction"] * f * bank, self.p["max_cost"])
            n = int(min(dollars // r["price"], self.p["max_contracts"]))
            if n >= 1:
                r = r.copy()
                r["contracts"] = n
                out.append(r)
        res = pd.DataFrame(out, columns=o.columns)
        self.bump("sized", len(res))
        self.bump("dropped", len(o) - len(res))
        return res.reset_index(drop=True)


@register
class FixedSize(Block):
    kind = "size.fixed"
    family = "size"
    summary = "Sets every order to the same dollars or the same number of contracts."
    inputs = {"orders": "orders"}
    outputs = {"out": "orders"}
    params = {
        "dollars": Param(10.0, "Dollars per order (0 = use contracts instead)."),
        "contracts": Param(10, "Contracts per order when dollars is 0."),
    }

    def run(self, ctx: Context, orders: pd.DataFrame) -> pd.DataFrame:
        if not len(orders):
            return orders
        o = orders.copy()
        buy = o.get("action", pd.Series("buy", index=o.index)).fillna("buy") != "sell"
        if self.p["dollars"]:
            o.loc[buy, "contracts"] = (float(self.p["dollars"]) // o.loc[buy, "price"].clip(lower=0.01)).astype(int)
        else:
            o.loc[buy, "contracts"] = int(self.p["contracts"])
        o = o[o["contracts"] >= 1]
        self.bump("sized", len(o))
        return o.reset_index(drop=True)


@register
class ExitRules(Block):
    kind = "exit.rules"
    family = "exit"
    summary = "Sells what you hold when a rule fires: profit target, stop loss, edge gone, or time before close."
    notes = ("Reads the positions filled before t (ctx.positions()). Sells at the price you can get: the bid for "
             "Yes, 1 - ask for No. Wire its orders and the entry's orders into one risk or combine path, or leave "
             "both as end points: every orders output that feeds nothing goes to the broker. Without an exit, "
             "positions are held to settlement.")
    inputs = {"markets": "markets", "belief": "belief?"}
    outputs = {"out": "orders"}
    params = {
        "take_profit": Param(0.0, "Sell when the price you can get is this far above what you paid (dollars; 0 = off)."),
        "stop_loss": Param(0.0, "Sell when it is this far below (dollars; 0 = off)."),
        "edge_gone": Param(False, "Sell when the belief no longer beats the selling price (needs a belief)."),
        "before_close_hours": Param(0.0, "Sell everything this many hours before close (0 = hold to settlement)."),
        "min_hold_hours": Param(0.0, "Never sell within this many hours of buying."),
    }

    def run(self, ctx: Context, markets: pd.DataFrame, belief: pd.DataFrame | None = None) -> pd.DataFrame:
        pos = ctx.positions()
        if not len(pos) or not len(markets):
            return pd.DataFrame(columns=ORDER_COLS)
        m = markets.set_index("ticker")
        fair = belief.set_index("ticker")["p"] if belief is not None and len(belief) else None
        rows = []
        for _, h in pos.iterrows():
            tk = h["ticker"]
            if tk not in m.index or h["contracts"] <= 0:
                continue
            r = m.loc[tk]
            if isinstance(r, pd.DataFrame):
                r = r.iloc[0]
            if self.p["min_hold_hours"] and (ctx.t - h["first_fill"]).total_seconds() / 3600 < self.p["min_hold_hours"]:
                continue
            px = r["yes_bid"] if h["side"] == "yes" else ((1 - r["yes_ask"]) if r["yes_ask"] == r["yes_ask"] else math.nan)
            if px != px or px <= 0:
                continue
            gain = px - h["avg_price"]
            why = None
            if self.p["take_profit"] and gain >= self.p["take_profit"]:
                why = f"profit target: {gain*100:+.1f}c"
            elif self.p["stop_loss"] and gain <= -self.p["stop_loss"]:
                why = f"stop: {gain*100:+.1f}c"
            elif self.p["before_close_hours"] and r.get("hours_to_close", 1e9) <= self.p["before_close_hours"]:
                why = f"{r.get('hours_to_close', 0):.0f}h before close"
            elif self.p["edge_gone"] and fair is not None and tk in fair.index:
                f = fair[tk] if h["side"] == "yes" else 1 - fair[tk]
                if f <= px:
                    why = f"edge gone: fair {f:.2f} vs {px:.2f}"
            if why:
                rows.append({"t": ctx.t, "ticker": tk, "event": h["event"], "action": "sell", "side": h["side"],
                             "style": "take", "price": round(float(px), 4), "contracts": float(h["contracts"]),
                             "fair": math.nan, "edge": float(gain), "reason": why})
        self.bump("sells", len(rows))
        return pd.DataFrame(rows, columns=ORDER_COLS)
