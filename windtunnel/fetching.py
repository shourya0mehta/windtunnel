"""Filling the local cache for a graph: its markets for the window (warm-up included) and any pack data it uses.
Sealed blind windows are skipped, so their outcomes never reach the disk before they open. Used by `wt fetch`
and the studio's Fetch button."""
from __future__ import annotations

import datetime as dt
import logging

from . import graph as G, venues
from .blocks import get_block
from .registry import Registry

log = logging.getLogger(__name__)


def window_of(g: dict) -> tuple[dt.date, dt.date]:
    w = g["window"]
    return w["start"] - dt.timedelta(days=int(w.get("warmup_days", 0))), w["end"]


def packs_used(g: dict) -> set[str]:
    out = set()
    for n in g["nodes"].values():
        try:
            pk = get_block(n["block"]).pack
        except KeyError:
            continue
        if pk:
            out.add(pk)
    return out


def estimate(g: dict) -> dict:
    """A rough idea of the work, before any request: Kalshi paces about one request every 2.5 seconds."""
    spec = venues.spec_of(g)
    start, end = window_of(g)
    days = max((end - start).days, 1)
    if spec["venue"] == "kalshi":
        n_series = len(spec.get("series") or []) or 1
        return {"venue": "kalshi", "note": f"about {n_series * days * 8 * 2.5 / 60:.0f} minutes for daily series, "
                f"less for weekly or monthly ones; cached runs are instant"}
    if spec["venue"] == "polymarket":
        return {"venue": "polymarket", "note": "usually a few minutes"}
    return {"venue": "csv", "note": "nothing to fetch"}


def fetch_graph(g: dict, progress=None, registry: Registry | None = None) -> dict:
    say = progress or (lambda s: log.info(s))
    reg = registry or Registry.near(g.get("_path"))
    spec = venues.spec_of(g)
    start, end = window_of(g)
    out = {"markets": {}, "packs": {}, "skipped": []}
    if spec["venue"] == "kalshi":
        for series in spec.get("series") or []:
            pieces, hit = reg.open_pieces(series, start, end)
            for w in hit:
                msg = f"{series}: {w['start']} to {w['end']} is the sealed blind window '{w['name']}' until {w['opens']}; skipped"
                out["skipped"].append(msg)
                say(msg)
            for a, b in pieces:
                out["markets"].update(venues.fetch({**spec, "series": [series], "events": []}, a, b, progress=say))
    elif spec["venue"] == "polymarket":
        names = G.market_names(g)
        sealed = [w for n in names for w in reg.sealed(n)]
        if sealed:
            say(f"skipping events decided inside {len(sealed)} sealed blind windows")
        out["markets"] = venues.get("polymarket").fetch(spec, start, end, progress=say,
                                                         sealed=[(w["start"], w["end"]) for w in sealed])
    else:
        out["markets"] = {"note": "CSV markets come from your files"}
    if "weather" in packs_used(g):
        from .packs import weather
        series = spec.get("series") or []
        for s in series:
            pieces, _ = reg.open_pieces(s, start - dt.timedelta(days=3), end)
            for a, b in pieces:
                out["packs"].update(weather.fetch([s], a, b, progress=say))
    say("fetch done")
    return out
