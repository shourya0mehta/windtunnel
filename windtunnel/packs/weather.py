"""Weather pack: free NOAA data for Kalshi's temperature markets (daily highs and lows by city).

Sources, both through the Iowa Environmental Mesonet archive: NOAA's National Blend of Models text guidance
(forecast high and its spread, by run) and the official daily climate report. Station per series from the map in
stations.json (KXHIGHNY -> KNYC, the Central Park climate report). Fetch with `wt fetch weather SERIES ...` or the
studio's Fetch button when a graph uses these blocks.
"""
from __future__ import annotations

import datetime as dt

import pandas as pd

from ..blocks.base import Block, Context, Param, RunState, register
from . import iem, stations


def _series(g: dict) -> list[str]:
    s = (g.get("markets") or {}).get("series") or g.get("series") or []
    return [s] if isinstance(s, str) else list(s)


@register
class WeatherNBM(Block):
    kind = "weather.nbm"
    family = "source"
    pack = "weather"
    summary = "NOAA's blend forecast of the daily high and its spread, from the newest run public at t."
    notes = ("Free data through the Iowa Environmental Mesonet. A run counts only `lag_minutes` after it was issued. "
             "Only for Kalshi temperature series with a known station.")
    inputs = {"markets": "markets"}
    outputs = {"out": "evidence"}
    params = {
        "lag_minutes": Param(90, "Minutes after a run's start before it counts as public."),
        "min_lead_h": Param(0.0, "Ignore runs closer than this to the end of the forecast day."),
    }

    def prepare(self, run: RunState) -> None:
        w = run.graph["window"]
        lo = w["start"] - dt.timedelta(days=int(w.get("warmup_days", 0)) + 2)
        frames = []
        for s in _series(run.graph):
            st = stations.station_for(s)
            if not st:
                run.warn(f"weather.nbm: no station known for {s}")
                continue
            f = iem.nbm_daily_highs(st["icao"], lo, w["end"], lag_minutes=self.p["lag_minutes"])
            f["series"] = s
            frames.append(f)
        self.table = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def run(self, ctx: Context, markets: pd.DataFrame) -> pd.DataFrame:
        cols = ["t", "event", "event_date", "series", "station", "available_at", "runtime", "lead_h", "nbm_high",
                "nbm_sd"]
        if not len(markets) or not len(self.table):
            return pd.DataFrame(columns=cols)
        ev = markets.groupby("event").agg(event_date=("event_date", "first"), series=("series", "first")).reset_index()
        tab = self.table[(self.table["available_at"] <= ctx.t) & (self.table["lead_h"] >= self.p["min_lead_h"])]
        out = []
        for _, e in ev.iterrows():
            f = tab[(tab["series"] == e["series"]) & (tab["date"] == e["event_date"])]
            if not len(f):
                self.bump("missing")
                continue
            r = f.iloc[-1]
            out.append({"t": ctx.t, "event": e["event"], "event_date": e["event_date"], "series": e["series"],
                        "station": r["station"], "available_at": r["available_at"], "runtime": r["runtime"],
                        "lead_h": float((pd.Timestamp(e["event_date"], tz="UTC") + pd.Timedelta(days=1)
                                         - r["runtime"]).total_seconds() / 3600),
                        "nbm_high": float(r["nbm_high"]), "nbm_sd": float(r["nbm_sd"])})
        self.bump("rows", len(out))
        return pd.DataFrame(out, columns=cols)


@register
class ClimateReport(Block):
    kind = "weather.climate_report"
    family = "source"
    pack = "weather"
    summary = "The official daily high and low for recent days (only reports already issued at t)."
    notes = "Useful for features like yesterday's high or a running error. Truth for scoring comes from the venue."
    inputs = {"markets": "markets"}
    outputs = {"out": "evidence"}
    params = {"days_back": Param(7, "How many past days to include for each event.")}

    def prepare(self, run: RunState) -> None:
        w = run.graph["window"]
        lo = w["start"] - dt.timedelta(days=int(w.get("warmup_days", 0)) + 30)
        frames = []
        for s in _series(run.graph):
            st = stations.station_for(s)
            if st:
                c = iem.cli_highs(st["icao"], lo, w["end"])
                c["series"] = s
                frames.append(c)
        self.table = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()

    def run(self, ctx: Context, markets: pd.DataFrame) -> pd.DataFrame:
        cols = ["t", "event", "series", "date", "high", "low", "available_at"]
        if not len(self.table) or not len(markets):
            return pd.DataFrame(columns=cols)
        tab = self.table[self.table["available_at"] <= ctx.t]
        out = []
        for ev, g in markets.groupby("event"):
            d, s = g["event_date"].iloc[0], g["series"].iloc[0]
            recent = tab[(tab["series"] == s) & (tab["date"] < d) & (tab["date"] >= d - dt.timedelta(days=self.p["days_back"]))]
            for _, r in recent.iterrows():
                out.append({"t": ctx.t, "event": ev, "series": s, "date": r["date"], "high": r["high"], "low": r["low"],
                            "available_at": r["available_at"]})
        return pd.DataFrame(out, columns=cols)


def fetch(series: list[str], start: dt.date, end: dt.date, progress=None) -> dict:
    say = progress or print
    out = {}
    for s in series:
        st = stations.station_for(s)
        if not st:
            say(f"{s}: no weather station known; skipped")
            continue
        f = iem.nbm_daily_highs(st["icao"], start, end)
        c = iem.cli_highs(st["icao"], start, end)
        out[s] = {"forecast_runs": int(len(f)), "climate_reports": int(len(c))}
        say(f"{s} ({st['icao']}): {len(f)} forecast runs, {len(c)} climate reports")
    return out
