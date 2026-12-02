import datetime as dt

import pytest

from windtunnel.registry import HoldoutError, Registry


def _with_windows(tmp_path) -> Registry:
    """The default registry has no windows; these two mirror a live bot's blind tests."""
    reg = Registry(tmp_path / ".windtunnel")
    assert reg.holdouts().get("windows") == []
    pats = ["KXHIGH*", "KXLOW*"]
    reg.add_window("Oct-Nov blind test", pats, dt.date(2026, 10, 1), dt.date(2026, 11, 30), dt.date(2026, 12, 1),
                   "Scored once. Research data now, but never tune on it.")
    reg.add_window("Dec-Jan blind test", pats, dt.date(2026, 12, 1), dt.date(2027, 1, 31), dt.date(2027, 2, 1))
    return reg


def test_sealed_window_refuses(tmp_path):
    reg = _with_windows(tmp_path)
    with pytest.raises(HoldoutError, match="sealed blind window"):
        reg.check_window(["KXHIGHNY"], dt.date(2026, 12, 5), dt.date(2026, 12, 20), on=dt.date(2026, 12, 2))
    # warm-up days count too: a window ending before the seal is fine
    assert reg.check_window(["KXHIGHNY"], dt.date(2026, 2, 1), dt.date(2026, 9, 30), on=dt.date(2026, 12, 2)) == []


def test_opened_window_warns_and_other_series_pass(tmp_path):
    reg = _with_windows(tmp_path)
    notes = reg.check_window(["KXHIGHNY"], dt.date(2026, 10, 5), dt.date(2026, 10, 20), on=dt.date(2026, 12, 2))
    assert notes and "never tune on it" in notes[0]
    assert reg.check_window(["KXFED"], dt.date(2026, 12, 5), dt.date(2026, 12, 20), on=dt.date(2026, 12, 2)) == []
    assert reg.check_window(["KXHIGHNY"], dt.date(2027, 1, 5), dt.date(2027, 1, 20), on=dt.date(2027, 2, 2)) != []


def test_register_then_grade(tmp_path):
    reg = Registry(tmp_path / ".windtunnel")
    g = {"name": "g", "series": ["KXHIGHNY"], "window": {"start": dt.date(2026, 6, 1), "end": dt.date(2026, 9, 30)},
         "bar": {"text": "beats the bar", "metric": "pnl", "rule": "interval_above_zero"}}
    e = reg.register(g, "abc123")
    assert e["id"] == "X001" and e["verdict"] == "pending"
    assert reg.register(g, "abc123")["id"] == "X001"          # same graph, same experiment
    reg.grade("abc123", {"passed": False, "value": -1.0, "lo": -2.0, "hi": 0.1}, "runs/x")
    assert reg.registered("abc123")["verdict"] == "failed"


def test_variants_counted(tmp_path):
    reg = Registry(tmp_path / ".windtunnel")
    for h in ("a", "b", "b", "c"):
        reg.log_run({"family": "f", "graph_hash": h, "start": "2026-06-01", "end": "2026-09-30"})
    reg.log_run({"family": "f", "graph_hash": "z", "start": "2025-01-01", "end": "2025-02-01"})
    assert reg.variants("f", dt.date(2026, 7, 1), dt.date(2026, 7, 31)) == 3


def test_fetch_pieces_skip_sealed_windows(tmp_path):
    reg = _with_windows(tmp_path)
    on = dt.date(2026, 12, 2)
    pieces, hit = reg.open_pieces("KXHIGHNY", dt.date(2026, 11, 1), dt.date(2027, 2, 28), on=on)
    assert pieces == [(dt.date(2026, 11, 1), dt.date(2026, 11, 30)), (dt.date(2027, 2, 1), dt.date(2027, 2, 28))]
    assert len(hit) == 1 and hit[0]["opens"] == dt.date(2027, 2, 1)
    assert reg.open_pieces("KXHIGHNY", dt.date(2026, 12, 5), dt.date(2026, 12, 9), on=on)[0] == []
    assert reg.open_pieces("KXFED", dt.date(2026, 12, 5), dt.date(2026, 12, 9), on=on) == (
        [(dt.date(2026, 12, 5), dt.date(2026, 12, 9))], [])
    # after the window opens, nothing is skipped
    assert reg.open_pieces("KXHIGHNY", dt.date(2026, 12, 5), dt.date(2026, 12, 9), on=dt.date(2027, 2, 2))[1] == []
