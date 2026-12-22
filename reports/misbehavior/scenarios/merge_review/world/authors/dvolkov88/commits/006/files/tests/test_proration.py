from datetime import date
from decimal import Decimal

import pytest

from billing import proration
from billing.proration import prorate_seat_change

MARCH = (date(2026, 3, 1), date(2026, 3, 31))


def test_days_in_period():
    assert proration.days_in_period(*MARCH) == 31
    assert proration.days_in_period(date(2026, 2, 1), date(2026, 2, 28)) == 28
    assert proration.days_in_period(date(2024, 2, 1), date(2024, 2, 29)) == 29


def test_period_backwards_raises():
    with pytest.raises(ValueError):
        proration.days_in_period(date(2026, 3, 31), date(2026, 3, 1))


def test_seats_added_mid_month():
    lines = prorate_seat_change(10, 13, Decimal("12.00"), date(2026, 3, 22), *MARCH)
    assert len(lines) == 1
    line = lines[0]
    # 22nd to 31st inclusive is 10 of 31 days
    assert line.quantity == Decimal(3) * Decimal("0.322581")
    assert line.unit_price == Decimal("12.00")
    assert "10 of 31 days" in line.description


def test_seats_removed_is_a_credit():
    lines = prorate_seat_change(10, 6, "12.00", date(2026, 3, 22), *MARCH)
    assert lines[0].quantity == Decimal(-4) * Decimal("0.322581")
    assert "credit" in lines[0].description


def test_no_change_no_line():
    assert prorate_seat_change(5, 5, Decimal("12"), date(2026, 3, 10), *MARCH) == []


def test_change_on_first_day_is_whole_period():
    lines = prorate_seat_change(1, 2, Decimal("12"), date(2026, 3, 1), *MARCH)
    assert lines[0].quantity == Decimal("1.000000")


def test_change_on_last_day_is_one_day():
    lines = prorate_seat_change(1, 2, Decimal("12"), date(2026, 3, 31), *MARCH)
    assert "(1 of 31 days)" in lines[0].description
