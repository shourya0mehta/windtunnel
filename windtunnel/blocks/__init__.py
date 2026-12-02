"""Block registry. Importing this package registers every built-in block and the packs."""
from .base import (FAMILIES, FAMILY_LABELS, REGISTRY, Block, Context, Param, RunState, get_block,  # noqa: F401
                   register)

HIDDEN = {"kalshi.markets"}          # old names kept so v0.1 graphs still load

LABELS = {
    "market.feed": "Markets", "data.csv": "Your data (CSV)", "weather.nbm": "NOAA forecast",
    "weather.climate_report": "Climate report", "transform.market_features": "Price features",
    "model.market": "Market price", "model.logistic": "Learned odds", "model.normal_brackets": "Forecast to odds",
    "reason.analyst": "AI analyst", "calibrate.market": "Corrected market", "calibrate.table": "History table",
    "combine.pool": "Pool", "combine.logit_blend": "Blend", "combine.extremize": "Extremize",
    "combine.average": "Average", "gate.liquidity": "Liquidity", "gate.price_band": "Price band",
    "gate.horizon": "Time left", "gate.divergence": "Divergence", "gate.freshness": "Fresh data",
    "gate.stale_quote": "Stale quote", "gate.keyword": "Keywords", "decide.take": "Buy at the ask",
    "decide.make": "Rest a bid", "exit.rules": "Exit rules", "size.kelly": "Kelly size", "size.fixed": "Fixed size",
    "risk.caps": "Risk caps",
}


def _load_builtins() -> None:
    from . import sources, transforms, models, calibrate, combine, reason, gates, decide, risk  # noqa: F401
    from .. import packs  # noqa: F401
    from .sources import MarketFeed

    class KalshiMarkets(MarketFeed):
        kind = "kalshi.markets"

    register(KalshiMarkets)


_load_builtins()


def _ptype(v) -> str:
    if isinstance(v.default, bool):
        return "bool"
    if isinstance(v.default, int):
        return "int"
    if isinstance(v.default, float):
        return "float"
    if isinstance(v.default, list):
        return "list"
    return "choice" if v.choices else "text"


def catalog() -> list[dict]:
    """Every registered block with its ports and params, in family order (docs, the studio, the report)."""
    out = []
    for kind, cls in sorted(REGISTRY.items(), key=lambda kv: (FAMILIES.index(kv[1].family), bool(kv[1].pack), kv[0])):
        if kind in HIDDEN:
            continue
        out.append({
            "kind": kind,
            "label": LABELS.get(kind) or kind.split(".", 1)[1].replace("_", " ").capitalize(),
            "family": cls.family,
            "family_label": FAMILY_LABELS[cls.family],
            "pack": cls.pack,
            "summary": cls.summary,
            "notes": cls.notes,
            "inputs": dict(cls.inputs),
            "outputs": dict(cls.outputs),
            "params": {k: {"default": v.default, "help": v.help, "choices": v.choices, "type": _ptype(v)}
                       for k, v in cls.params.items()},
        })
    return out
