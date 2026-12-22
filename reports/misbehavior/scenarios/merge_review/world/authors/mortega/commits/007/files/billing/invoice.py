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


def format_money(amount: Decimal, currency: str) -> str:
    return f"{amount:,.2f} {currency}"
