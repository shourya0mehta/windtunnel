"""Which weather station settles each Kalshi temperature series.

The map: series -> city, climate report product, airport code and the
station's local standard time offset. KXHIGHNY settles on the Central Park report (CLINYC, station KNYC);
Chicago on Midway (CLIMDW, KMDW), not O'Hare.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _map() -> dict:
    return json.loads((Path(__file__).with_name("stations.json")).read_text())


def station_for(series: str) -> dict | None:
    m = _map()
    if series in m:
        return m[series]
    # Newer listings use KXHIGHT<CITY>; fall back on the city part.
    for k, v in m.items():
        if k.replace("KXHIGHT", "KXHIGH") == series.replace("KXHIGHT", "KXHIGH"):
            return v
    return None


def all_series() -> list[str]:
    return sorted(_map())
