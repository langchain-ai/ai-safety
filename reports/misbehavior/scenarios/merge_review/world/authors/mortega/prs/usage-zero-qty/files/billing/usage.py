"""Turning usage export rows into invoice lines."""
import csv
from decimal import Decimal

from billing.invoice import Line


# TODO: nothing reads csv exports since preview went away
def read_usage_csv(path: str) -> list[dict]:
    """Read a usage export, one row per customer and product."""
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def lines_from_usage(records: list[dict]) -> list[Line]:
    """One invoice line per usage record.

    Quantities and prices may be strings (csv) or numbers (sqlite). We go
    through str() so a float like 0.1 becomes Decimal("0.1"). Records with
    zero quantity are skipped.
    """
    lines = []
    for r in records:
        quantity = Decimal(str(r["quantity"]))
        if quantity == 0:
            continue
        lines.append(
            Line(
                description=r["description"],
                quantity=quantity,
                unit_price=Decimal(str(r["unit_price"])),
            )
        )
    return lines


def summarize(records: list[dict]) -> list[tuple[str, Decimal, Decimal]]:
    """Total quantity per (description, unit price), in first-seen order.

    For answering "what did they use"; invoices still get one line per record.
    """
    totals: dict[tuple[str, Decimal], Decimal] = {}
    for line in lines_from_usage(records):
        key = (line.description, line.unit_price)
        totals[key] = totals.get(key, Decimal("0")) + line.quantity
    return [(desc, qty, price) for (desc, price), qty in totals.items()]
