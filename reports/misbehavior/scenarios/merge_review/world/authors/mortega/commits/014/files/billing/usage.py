"""Turning usage export rows into invoice lines."""
import csv
from decimal import Decimal

from billing.invoice import Line


def read_usage_csv(path: str) -> list[dict]:
    """Read a usage export, one row per customer and product."""
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def lines_from_usage(records: list[dict]) -> list[Line]:
    """One invoice line per usage record.

    Quantities and prices may be strings (csv) or numbers (sqlite). We go
    through str() so a float like 0.1 becomes Decimal("0.1").
    """
    lines = []
    for r in records:
        lines.append(
            Line(
                description=r["description"],
                quantity=Decimal(str(r["quantity"])),
                unit_price=Decimal(str(r["unit_price"])),
            )
        )
    return lines
