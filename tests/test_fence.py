import pandas as pd
import pytest

from windtunnel.wires import LookaheadError, WireError, check_evidence_fence, wire


def test_fence_refuses_future_evidence():
    t = pd.Timestamp("2026-07-01 15:00", tz="UTC")
    ok = pd.DataFrame({"t": [t], "available_at": [t - pd.Timedelta(minutes=1)]})
    check_evidence_fence(ok, t, "x")
    late = pd.DataFrame({"t": [t], "available_at": [t + pd.Timedelta(minutes=1)]})
    with pytest.raises(LookaheadError, match="not public yet"):
        check_evidence_fence(late, t, "x")


def test_wire_columns_checked():
    with pytest.raises(WireError, match="missing columns"):
        wire("belief").check(pd.DataFrame({"t": [], "ticker": []}), "x")
