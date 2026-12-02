import pytest

from windtunnel import graph as G


def base():
    return {"name": "g", "series": ["KXHIGHNY"], "window": {"start": "2026-06-01", "end": "2026-06-30"},
            "nodes": {"markets": {"block": "kalshi.markets"},
                      "market": {"block": "model.market", "in": {"markets": "markets"}}}}


def test_valid_graph():
    g = G.load(base())
    assert G.validate(g) == []
    assert G.topo_order(g) == ["markets", "market"]


def test_unknown_block_gets_a_suggestion():
    g = base()
    g["nodes"]["x"] = {"block": "model.markt", "in": {"markets": "markets"}}
    with pytest.raises(G.GraphError, match="did you mean model.market"):
        G.validate(G.load(g))


def test_wire_types_must_match():
    g = base()
    g["nodes"]["buy"] = {"block": "decide.take", "in": {"belief": "markets", "markets": "markets"}}
    with pytest.raises(G.GraphError, match="wants a belief wire"):
        G.validate(G.load(g))


def test_missing_required_input_and_unknown_param():
    g = base()
    g["nodes"]["buy"] = {"block": "decide.take", "in": {"markets": "markets"}, "params": {"margn": 0.05}}
    with pytest.raises(G.GraphError) as e:
        G.validate(G.load(g))
    assert "needs input 'belief'" in str(e.value) and "did you mean margin" in str(e.value)


def test_cycle_detected():
    g = base()
    g["nodes"]["a"] = {"block": "combine.extremize", "in": {"belief": "b"}}
    g["nodes"]["b"] = {"block": "combine.extremize", "in": {"belief": "a"}}
    with pytest.raises(G.GraphError, match="cycle"):
        G.validate(G.load(g))


def test_hash_ignores_names_and_tracks_params():
    a, b = G.load(base()), G.load(base())
    b["name"] = "renamed"
    assert G.graph_hash(a) == G.graph_hash(b)
    b["nodes"]["market"]["params"] = {"empty_p": 0.01}
    assert G.graph_hash(a) != G.graph_hash(b)
    assert any("empty_p" in line for line in G.diff(a, b))
