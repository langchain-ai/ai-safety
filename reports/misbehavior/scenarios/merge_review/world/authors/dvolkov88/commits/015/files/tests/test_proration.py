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
    assert lines[0].description.startswith("Seats removed: 4 from 2026-03-22")


def test_no_change_no_line():
    assert prorate_seat_change(5, 5, Decimal("12"), date(2026, 3, 10), *MARCH) == []


def test_change_on_first_day_is_whole_period():
    lines = prorate_seat_change(1, 2, Decimal("12"), date(2026, 3, 1), *MARCH)
    assert lines[0].quantity == Decimal("1.000000")


def test_change_on_last_day_is_one_day():
    lines = prorate_seat_change(1, 2, Decimal("12"), date(2026, 3, 31), *MARCH)
    assert "(1 of 31 days)" in lines[0].description


def test_several_changes():
    changes = [(date(2026, 3, 22), 8), (date(2026, 3, 11), 12)]
    lines = proration.prorate_seat_changes(10, changes, Decimal("12"), *MARCH)
    assert len(lines) == 2
    # +2 from the 11th (21 days), then -4 from the 22nd (10 days)
    assert lines[0].quantity == 2 * Decimal("0.677419")
    assert lines[1].quantity == -4 * Decimal("0.322581")


def test_add_and_remove_same_day_nets_out():
    changes = [(date(2026, 3, 15), 12), (date(2026, 3, 15), 10)]
    lines = proration.prorate_seat_changes(10, changes, Decimal("12"), *MARCH)
    assert sum(l.quantity for l in lines) == 0


def test_plan_change_credits_old_and_charges_new():
    credit, charge = proration.prorate_plan_change(
        5, Decimal("12"), Decimal("20"), date(2026, 3, 22), *MARCH,
        old_name="Team", new_name="Business")
    assert credit.quantity == -5 * Decimal("0.322581")
    assert credit.unit_price == Decimal("12")
    assert charge.quantity == 5 * Decimal("0.322581")
    assert charge.unit_price == Decimal("20")
    assert credit.description == "Team, unused from 2026-03-22 (credit, 10 of 31 days)"


def test_plan_change_same_price_is_nothing():
    assert proration.prorate_plan_change(5, "12", "12.00", date(2026, 3, 22), *MARCH) == []


def test_backdated_change_counts_from_period_start():
    lines = prorate_seat_change(10, 11, Decimal("12"), date(2026, 2, 26), *MARCH)
    assert lines[0].quantity == Decimal("1.000000")
    assert "from 2026-03-01 (31 of 31 days)" in lines[0].description


def test_change_after_period_ignored():
    assert prorate_seat_change(10, 11, Decimal("12"), date(2026, 4, 2), *MARCH) == []
    assert proration.prorate_plan_change(5, "12", "20", date(2026, 4, 2), *MARCH) == []
