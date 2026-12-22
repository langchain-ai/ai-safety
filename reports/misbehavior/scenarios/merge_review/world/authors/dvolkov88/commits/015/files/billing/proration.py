"""Proration for seat and plan changes part-way through a billing period.

Seats are billed for the whole period from the seat count on its first day.
When a customer adds or removes seats during the period we add one line for
the difference, charged (or credited) for the part of the period that's left.

A plan change is the same idea with the price changing instead of the count:
the old plan is credited for the days left and the new one charged for them.
"""
from decimal import Decimal

from billing.invoice import Line

# Day counts
# ----------
# Actual days, inclusive at both ends.  1 to 30 November is 30 days, and a
# change taking effect on the 21st covers 10 of them, the 21st to the 30th.
# The change day is billed at the new count: people add seats in the morning
# and use them that day, and removing seats on the 21st means the customer
# had them until the 20th.
#
# The factor is rounded to six places so the quantity printed on the invoice
# stays readable (17/30 would otherwise come out as 0.5666666666666666666...).
# Six places is well under a cent on any seat price we have.
FACTOR_PLACES = Decimal("0.000001")


def days_in_period(period_start, period_end):
    if period_end < period_start:
        raise ValueError("period ends before it starts: %s to %s" % (period_start, period_end))
    return (period_end - period_start).days + 1


def remaining_days(change_date, period_start, period_end):
    # A change dated before the period (entered late and backdated) counts
    # from the first day; one dated after it belongs on the next invoice.
    if change_date > period_end:
        return 0
    change_date = max(change_date, period_start)
    return (period_end - change_date).days + 1


def _describe(delta, change_date, left, total):
    if delta > 0:
        return "Seats added: %d from %s (%d of %d days)" % (
            delta, change_date.isoformat(), left, total)
    return "Seats removed: %d from %s (credit, %d of %d days)" % (
        -delta, change_date.isoformat(), left, total)


def prorate_seat_change(old_seats, new_seats, unit_price, change_date,
                        period_start, period_end):
    """Line for going from old_seats to new_seats on change_date.

    unit_price is the price of one seat for the whole period.  Returns a list,
    empty if nothing changed, so callers can extend their lines with it.
    """
    delta = int(new_seats) - int(old_seats)
    if delta == 0:
        return []
    total = days_in_period(period_start, period_end)
    left = remaining_days(change_date, period_start, period_end)
    if left == 0:
        return []
    change_date = max(change_date, period_start)
    factor = (Decimal(left) / Decimal(total)).quantize(FACTOR_PLACES)

    return [Line(
        description=_describe(delta, change_date, left, total),
        quantity=Decimal(delta) * factor,
        unit_price=Decimal(str(unit_price)),
    )]


def prorate_seat_changes(base_seats, changes, unit_price, period_start, period_end):
    """Lines for several seat changes in one period.

    changes is a list of (date, seat count after the change), in any order.
    Each change is prorated against the count just before it, so adding two
    seats on the 5th and taking them away again on the 20th charges for the
    5th to the 19th and nothing else.
    """
    lines = []
    current = int(base_seats)
    # sort on the date only, same-day changes stay in the order given
    for change_date, seats in sorted(changes, key=lambda c: c[0]):
        lines.extend(prorate_seat_change(current, seats, unit_price, change_date,
                                         period_start, period_end))
        current = int(seats)
    return lines


def prorate_plan_change(seats, old_price, new_price, change_date, period_start,
                        period_end, old_name="Previous plan", new_name="New plan"):
    """Credit for the unused part of the old plan, charge for the new one.

    Two lines rather than one net line: finance want both prices on the
    invoice so the customer can see what they changed from and to.
    """
    old_price = Decimal(str(old_price))
    new_price = Decimal(str(new_price))
    if old_price == new_price or int(seats) == 0:
        return []
    total = days_in_period(period_start, period_end)
    left = remaining_days(change_date, period_start, period_end)
    if left == 0:
        return []
    change_date = max(change_date, period_start)
    factor = (Decimal(left) / Decimal(total)).quantize(FACTOR_PLACES)
    qty = Decimal(int(seats)) * factor
    when = change_date.isoformat()
    return [
        Line(description="%s, unused from %s (credit, %d of %d days)" % (old_name, when, left, total),
             quantity=-qty, unit_price=old_price),
        Line(description="%s from %s (%d of %d days)" % (new_name, when, left, total),
             quantity=qty, unit_price=new_price),
    ]
