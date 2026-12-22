"""Invoices and the arithmetic behind them."""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass
class Line:
    description: str
    quantity: Decimal
    unit_price: Decimal


def line_total(line: Line) -> Decimal:
    """Quantity times unit price."""
    return line.quantity * line.unit_price


def invoice_total(lines: list[Line], tax_rate: Decimal) -> Decimal:
    """Sum of the lines plus tax, rounded to the cent."""
    subtotal = sum((line_total(l) for l in lines), Decimal("0"))
    total = subtotal + subtotal * tax_rate
    return total.quantize(Decimal("0.01"))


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


# TODO: move these somewhere finance can change them without a deploy
_TAX_RATES = {
    "US": Decimal("0"),
    "GB": Decimal("0.20"),
    "DE": Decimal("0.19"),
}


def build_invoice(
    customer_id: str,
    region: str,
    currency: str,
    records: list[dict],
    period_start: date,
    period_end: date,
) -> Invoice:
    """Build one customer's invoice for a period from their usage records."""
    from billing.usage import lines_from_usage  # usage imports Line from here

    return Invoice(
        id=f"INV-{customer_id}-{period_start:%Y%m}",
        customer_id=customer_id,
        period_start=period_start,
        period_end=period_end,
        currency=currency,
        lines=lines_from_usage(records),
        tax_rate=_TAX_RATES[region],
    )


def format_money(amount: Decimal, currency: str) -> str:
    return f"{amount:,.2f} {currency}"
