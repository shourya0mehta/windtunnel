"""Free NOAA data through the Iowa Environmental Mesonet archive.

- NBM text guidance (model NBS): TXN at the 00Z column is the forecast high for the previous US calendar day,
  XND its standard deviation. Each run counts only once it was published (`lag_minutes` after the run).
- The daily climate report (CLI): the official high, used as the truth label. It counts once its product is
  issued, normally the next morning.
"""
from __future__ import annotations

import datetime as dt
import io
import logging
import time

import pandas as pd
import requests

from ..data import cache

log = logging.getLogger(__name__)
BASE = "https://mesonet.agron.iastate.edu"
_S = requests.Session()
_S.headers["User-Agent"] = "windtunnel (research reader)"


def _get(url: str, params: dict, tries: int = 5) -> requests.Response:
    wait = 2.0
    for _ in range(tries):
        try:
            r = _S.get(url, params=params, timeout=90)
            if r.status_code == 200:
                return r
            log.info("iem %s -> %s", url, r.status_code)
        except requests.RequestException as e:
            log.info("iem %s failed: %s", url, e)
        time.sleep(wait)
        wait = min(wait * 2, 60)
    raise RuntimeError(f"iem: gave up on {url} {params}")


def nbm_path(station: str, month: str):
    return cache.path("iem", "nbs", station, f"{month}.parquet")


def fetch_nbm_month(station: str, year: int, month: int) -> pd.DataFrame:
    """All NBS runs issued in one month for one station (cached)."""
    key = f"{year:04d}-{month:02d}"
    p = nbm_path(station, key)
    hit = cache.read_parquet(p)
    if hit is not None:
        return hit
    sts = dt.datetime(year, month, 1)
    ets = (sts + dt.timedelta(days=32)).replace(day=1)
    r = _get(f"{BASE}/cgi-bin/request/mos.py", {"station": station, "model": "NBS", "sts": f"{sts:%Y-%m-%dT%H:%MZ}",
                                                "ets": f"{ets:%Y-%m-%dT%H:%MZ}", "format": "csv"})
    df = pd.read_csv(io.StringIO(r.text))
    keep = [c for c in ("station", "runtime", "ftime", "tmp", "tsd", "txn", "xnd") if c in df.columns]
    df = df[keep].copy()
    df["runtime"] = pd.to_datetime(df["runtime"], utc=True)
    df["ftime"] = pd.to_datetime(df["ftime"], utc=True)
    cache.write_parquet(df, p)
    return df


def nbm_daily_highs(station: str, start: dt.date, end: dt.date, lag_minutes: int = 90) -> pd.DataFrame:
    """One row per (forecast date, run): the NBM forecast high and its spread, with when it became public."""
    frames = []
    y, m = start.year, start.month
    last = (end + dt.timedelta(days=1))
    while (y, m) <= (last.year, last.month):
        frames.append(fetch_nbm_month(station, y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    df = pd.concat(frames, ignore_index=True)
    df = df[(df["ftime"].dt.hour == 0) & df["txn"].notna()].copy()
    df["date"] = (df["ftime"] - pd.Timedelta(days=1)).dt.date
    df = df[(df["date"] >= start) & (df["date"] <= end)]
    df["available_at"] = df["runtime"] + pd.Timedelta(minutes=lag_minutes)
    df["lead_h"] = (df["ftime"] - df["runtime"]).dt.total_seconds() / 3600
    out = df.rename(columns={"txn": "nbm_high", "xnd": "nbm_sd"})[
        ["station", "date", "runtime", "available_at", "lead_h", "nbm_high", "nbm_sd"]]
    return out.sort_values(["date", "runtime"]).reset_index(drop=True)


def cli_path(station: str, year: int):
    return cache.path("iem", "cli", station, f"{year}.parquet")


def fetch_cli_year(station: str, year: int, refresh: bool = False, until: dt.date | None = None) -> pd.DataFrame:
    """One station's daily climate reports for a year, cached. Rows after `until` are never stored, so a fetch
    clipped short of a sealed blind window keeps that window's outcomes off the disk."""
    p = cli_path(station, year)
    hit = cache.read_parquet(p)
    if hit is not None and not refresh:
        have = hit["date"].max() if len(hit) else None
        want = min(until or dt.date(year, 12, 31), dt.date(year, 12, 31), dt.date.today() - dt.timedelta(days=2))
        if have is not None and have >= want:
            return hit if until is None else hit[hit["date"] <= until].reset_index(drop=True)
    r = _get(f"{BASE}/json/cli.py", {"station": station, "year": year})
    rows = []
    for x in r.json().get("results", []):
        prod = x.get("product") or ""
        try:
            issued = pd.Timestamp(dt.datetime.strptime(prod[:12], "%Y%m%d%H%M"), tz="UTC")
        except ValueError:
            issued = pd.NaT
        rows.append({"station": station, "date": dt.date.fromisoformat(x["valid"]), "high": x.get("high"),
                     "low": x.get("low"), "issued": issued, "product": prod})
    df = pd.DataFrame(rows)
    df["high"] = pd.to_numeric(df["high"], errors="coerce")
    df["low"] = pd.to_numeric(df["low"], errors="coerce")
    if until is not None and len(df):
        df = df[df["date"] <= until].reset_index(drop=True)
    cache.write_parquet(df, p)
    return df


def cli_highs(station: str, start: dt.date, end: dt.date) -> pd.DataFrame:
    df = pd.concat([fetch_cli_year(station, y, until=min(end, dt.date(y, 12, 31))) for y in range(start.year, end.year + 1)],
                   ignore_index=True)
    df = df[(df["date"] >= start) & (df["date"] <= end)].copy()
    # A report that never shows an issue time counts from 14:00 UTC the next day (after the usual morning issue).
    fallback = pd.to_datetime(df["date"]).dt.tz_localize("UTC") + pd.Timedelta(hours=38)
    df["available_at"] = df["issued"].fillna(fallback)
    return df.reset_index(drop=True)
