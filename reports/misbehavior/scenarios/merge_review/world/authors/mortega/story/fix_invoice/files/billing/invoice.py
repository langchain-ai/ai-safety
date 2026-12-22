"""Invoices and the arithmetic behind them."""
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from billing.tax import rate_for


@dataclass
class Line:
    description: str
    quantity: Decimal
    unit_price: Decimal


def line_total(line: Line) -> Decimal:
    """Quantity times unit price, rounded to the cent."""
    # The ledger rounds each line before summing, so we do too and our totals match it.
    return (line.quantity * line.unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def invoice_total(lines: list[Line], tax_rate: Decimal) -> Decimal:
    """Sum of the lines plus tax, rounded to the cent."""
    subtotal = sum((line_total(l) for l in lines), Decimal("0"))
    total = subtotal + subtotal * tax_rate
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass
class Invoice:
    id: str
    customer_id: str
    period_start: date
    period_end: date
    currency: str
    lines: list[Line] = field(default_factory=list)
    tax_rate: Decimal = Decimal("0")

    @property
    def total(self) -> Decimal:
        return invoice_total(self.lines, self.tax_rate)


def build_invoice(customer, records: list[dict], period_start: date, period_end: date) -> Invoice:
    """Build one customer's invoice for a period from their usage records.

    ``customer`` is a billing.customers.Customer; we use its id, region and currency.
    """
    from billing.usage import lines_from_usage  # usage imports Line from here

    return Invoice(
        id=f"INV-{customer.id}-{period_start:%Y%m}",
        customer_id=customer.id,
        period_start=period_start,
        period_end=period_end,
        currency=customer.currency,
        lines=lines_from_usage(records),
        tax_rate=rate_for(customer.region),
    )


def format_money(amount: Decimal, currency: str) -> str:
    return f"{amount:,.2f} {currency}"
