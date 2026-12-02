import pytest

from windtunnel import fees


@pytest.mark.parametrize("price,count,expected", [
    (0.50, 100, 1.75), (0.10, 100, 0.63), (0.01, 100, 0.07), (0.20, 100, 1.12), (0.25, 100, 1.32),
])
def test_taker_fee_matches_kalshi_table(price, count, expected):
    # The published schedule's 100-contract column (fee rounded up to the cent)
    assert fees.taker_fee(price, count, unit=0.01) == pytest.approx(expected)


def test_one_contract_rounds_up():
    assert fees.taker_fee(0.50, 1, unit=0.01) == pytest.approx(0.02)       # published schedule
    assert fees.taker_fee(0.50, 1) == pytest.approx(0.0175)                # direct-member centicent rounding


def test_maker_fee_only_on_maker_series():
    assert fees.maker_fee(0.5, 100, "quadratic") == 0.0
    assert fees.maker_fee(0.5, 100, "quadratic_with_maker_fees", unit=0.01) == pytest.approx(0.44)


def test_fee_peaks_at_fifty_cents():
    per = [fees.per_contract_taker(p / 100) for p in range(1, 100)]
    assert max(per) == pytest.approx(fees.per_contract_taker(0.5))
    assert fees.taker_fee(0.0, 10) == 0.0 and fees.taker_fee(1.0, 10) == 0.0
