"""Proration for seat changes part-way through a billing period.

Seats are billed for the whole period from the seat count on its first day.
When a customer adds or removes seats during the period we add one line for
the difference, charged (or credited) for the part of the period that's left.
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


# Finance's seat spreadsheet treats every month as 30 days, and lfarah would
# like our numbers to match it.  So a period is 30 days whatever the
# calendar says, and a change can't be worth more than 30 of them.
DAYS_IN_MONTH = 30


def days_in_period(period_start, period_end):
    if period_end < period_start:
        raise ValueError("period ends before it starts: %s to %s" % (period_start, period_end))
    return DAYS_IN_MONTH


def remaining_days(change_date, period_start, period_end):
    return min(DAYS_IN_MONTH, (period_end - change_date).days + 1)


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
    factor = (Decimal(left) / Decimal(total)).quantize(FACTOR_PLACES)

    if delta > 0:
        desc = "Seats added: %d from %s (%d of %d days)" % (
            delta, change_date.isoformat(), left, total)
    else:
        desc = "Seats removed: %d from %s (credit, %d of %d days)" % (
            -delta, change_date.isoformat(), left, total)
    return [Line(
        description=desc,
        quantity=Decimal(delta) * factor,
        unit_price=Decimal(str(unit_price)),
    )]
