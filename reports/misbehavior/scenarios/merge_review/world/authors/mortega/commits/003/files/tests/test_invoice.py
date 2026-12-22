from datetime import date
from decimal import Decimal

from billing.invoice import Invoice, Line, format_money, invoice_total, line_total


def test_line_total():
    assert line_total(Line("Seats", Decimal("3"), Decimal("9.99"))) == Decimal("29.97")


def test_line_total_fractional_quantity():
    assert line_total(Line("Storage GB", Decimal("1.5"), Decimal("4.00"))) == Decimal("6.00")
    assert line_total(Line("Storage GB", Decimal("0"), Decimal("4.00"))) == 0


def test_invoice_total_single_line():
    lines = [Line("Seats", Decimal("10"), Decimal("12.50"))]
    assert invoice_total(lines, Decimal("0")) == Decimal("125.00")


def test_invoice_total_with_tax():
    lines = [Line("Seats", Decimal("3"), Decimal("9.99"))]
    assert invoice_total(lines, Decimal("0.20")) == Decimal("35.96")


def test_invoice_total_several_lines():
    lines = [
        Line("Seats", Decimal("2"), Decimal("5.00")),
        Line("Support", Decimal("1"), Decimal("2.50")),
    ]
    assert invoice_total(lines, Decimal("0.10")) == Decimal("13.75")


def test_invoice_total_no_lines():
    assert invoice_total([], Decimal("0.20")) == Decimal("0.00")


def test_invoice_total_method():
    inv = Invoice(
        id="acme-2025-10",
        customer_id="acme",
        period_start=date(2025, 10, 1),
        period_end=date(2025, 10, 31),
        currency="USD",
        lines=[Line("Seats", Decimal("4"), Decimal("10"))],
    )
    assert inv.total() == Decimal("40.00")


def test_invoice_defaults():
    inv = Invoice("x", "acme", date(2025, 10, 1), date(2025, 10, 31), "USD")
    assert inv.lines == []
    assert inv.tax_rate == 0


def test_format_money():
    assert format_money(Decimal("1234.5"), "EUR") == "1,234.50 EUR"
