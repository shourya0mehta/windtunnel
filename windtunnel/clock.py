"""When a strategy decides. One clock per graph, in its `clock:` block:

    clock: {event_day: ["D-1 21:00", "D 15:00"]}   # fixed UTC times relative to the event's day (daily markets)
    clock: {daily: ["15:00"]}                       # every day at these UTC times while a market is open
    clock: {every_hours: 6}                         # every 6 hours (00, 06, 12, 18 UTC) while open
    clock: {before_close: [168, 24, 2]}             # these many hours before each event closes

Each decision row says which event is priced when, under which label (models fit per label), and whether it is
scored: events decided before the window start are warm-up (models learn from them, nothing is scored or traded).
"""
from __future__ import annotations

import datetime as dt
import re

import pandas as pd

KINDS = {
    "event_day": "Fixed times relative to the event's day, like D-1 21:00 (daily markets: weather, games)",
    "daily": "Every day at these UTC times while a market is open",
    "every_hours": "Every N hours while a market is open",
    "before_close": "These many hours before each event closes",
}
SCHEDULE_COLS = ["event", "t", "decision", "event_date", "scoring"]


def parse_decision(label: str) -> tuple[int, int, int]:
    """'D-1 21:00' -> (-1, 21, 0); 'D 15:00' -> (0, 15, 0)."""
    m = re.match(r"^\s*D\s*(?:([+-])\s*(\d+))?\s+(\d{1,2}):(\d{2})\s*$", str(label), re.I)
    if not m:
        raise ValueError(f"decision time {label!r} should look like 'D-1 21:00' or 'D 15:00' (UTC)")
    day = int(m.group(2) or 0) * (-1 if m.group(1) == "-" else 1)
    return day, int(m.group(3)), int(m.group(4))


def parse_hhmm(v: str) -> tuple[int, int]:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(v))
    if not m:
        raise ValueError(f"time {v!r} should look like 15:00 (UTC)")
    return int(m.group(1)), int(m.group(2))


def normalize(g: dict) -> dict:
    """The graph's clock as {kind, values}. Accepts the old `decisions: {hours_utc: [...]}` form."""
    c = g.get("clock")
    if not c and g.get("decisions"):
        c = {"event_day": list((g["decisions"] or {}).get("hours_utc") or ["D 15:00"])}
    if not c:
        c = {"daily": ["15:00"]}
    if "kind" in c:
        kind, vals = c["kind"], c.get("values")
    else:
        kinds = [k for k in c if k in KINDS]
        if len(kinds) != 1:
            raise ValueError(f"clock needs exactly one of {sorted(KINDS)}; got {sorted(c)}")
        kind, vals = kinds[0], c[kinds[0]]
    if kind not in KINDS:
        raise ValueError(f"clock kind {kind!r} should be one of {sorted(KINDS)}")
    vals = vals if isinstance(vals, list) else [vals]
    if kind == "event_day":
        for v in vals:
            parse_decision(v)
    elif kind == "daily":
        for v in vals:
            parse_hhmm(v)
    else:
        vals = [float(v) for v in vals]
        if kind == "every_hours" and (len(vals) != 1 or vals[0] <= 0):
            raise ValueError("every_hours takes one positive number")
    return {"kind": kind, "values": vals}


def label_hours(h: float) -> str:
    if h >= 48 and h % 24 == 0:
        return f"{int(h // 24)}d before close"
    return f"{h:g}h before close"


def describe(c: dict) -> str:
    k, v = c["kind"], c["values"]
    if k == "event_day":
        return ", ".join(v) + " UTC"
    if k == "daily":
        return "daily at " + ", ".join(v) + " UTC"
    if k == "every_hours":
        return f"every {v[0]:g} hours"
    if all(h < 48 or h % 24 for h in v):
        return ", ".join(f"{h:g}h" for h in v) + " before close"
    return ", ".join(label_hours(h).replace(" before close", "") for h in v) + " before close"


def build_schedule(universe: pd.DataFrame, clock: dict, start: dt.date, end: dt.date, warmup_days: int,
                   max_per_event: int = 2000) -> pd.DataFrame:
    if universe is None or not len(universe):
        return pd.DataFrame(columns=SCHEDULE_COLS)
    ev = universe.groupby("event").agg(event_date=("event_date", "max"), open_time=("open_time", "min"),
                                       close_time=("close_time", "max")).reset_index()
    w0 = start - dt.timedelta(days=int(warmup_days))
    ev = ev[(ev["event_date"] >= w0) & (ev["event_date"] <= end)]
    t0 = pd.Timestamp(w0, tz="UTC")
    kind, vals = clock["kind"], clock["values"]
    rows = []
    for e in ev.itertuples(index=False):
        cand: list[tuple[pd.Timestamp, str]] = []
        if kind == "event_day":
            d = pd.Timestamp(e.event_date, tz="UTC")
            for lab in vals:
                off, hh, mm = parse_decision(lab)
                cand.append((d + pd.Timedelta(days=off, hours=hh, minutes=mm), lab))
        elif kind == "daily":
            first = max(e.open_time, t0).normalize()
            for day in pd.date_range(first, e.close_time.normalize(), freq="D"):
                for v in vals:
                    hh, mm = parse_hhmm(v)
                    cand.append((day + pd.Timedelta(hours=hh, minutes=mm), f"daily {v}"))
        elif kind == "every_hours":
            n = vals[0]
            a = max(e.open_time, t0).ceil(f"{int(n * 60)}min")
            for t in pd.date_range(a, e.close_time, freq=f"{int(n * 60)}min"):
                cand.append((t, f"every {n:g}h"))
        else:
            for h in vals:
                cand.append((e.close_time - pd.Timedelta(hours=h), label_hours(h)))
        keep = [(t, lab) for t, lab in cand if e.open_time <= t < e.close_time and (kind == "event_day" or t >= t0)]
        for t, lab in keep[-max_per_event:]:
            rows.append({"event": e.event, "t": t, "decision": lab, "event_date": e.event_date,
                         "scoring": bool(e.event_date >= start)})
    out = pd.DataFrame(rows, columns=SCHEDULE_COLS)
    return out.sort_values(["t", "event"]).reset_index(drop=True)
