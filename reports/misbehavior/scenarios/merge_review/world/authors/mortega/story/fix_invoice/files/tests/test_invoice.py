from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from billing import invoice
from billing.invoice import Invoice, Line, build_invoice, format_money, invoice_total, line_total

NOV_START, NOV_END = date(2025, 11, 1), date(2025, 11, 30)
ACME = SimpleNamespace(id="acme", region="DE", currency="EUR")


@pytest.fixture(autouse=True)
def fixed_rates(monkeypatch):
    rates = {"US": Decimal("0"), "DE": Decimal("0.19")}

    def rate_for(region):
        if region not in rates:
            raise ValueError(region)
        return rates[region]

    monkeypatch.setattr(invoice, "rate_for", rate_for)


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



def test_invoice_total_rounds_each_line_like_the_ledger():
    # 3 x 0.335 = 1.005 per line; the ledger rounds each to 1.01
    lines = [
        Line("Storage GB", Decimal("3"), Decimal("0.335")),
        Line("Backup GB", Decimal("3"), Decimal("0.335")),
    ]
    assert invoice_total(lines, Decimal("0")) == Decimal("2.02")

def test_invoice_total_no_lines():
    assert invoice_total([], Decimal("0.20")) == Decimal("0.00")


def test_invoice_total_property():
    inv = Invoice(
        id="acme-2025-10",
        customer_id="acme",
        period_start=date(2025, 10, 1),
        period_end=date(2025, 10, 31),
        currency="USD",
        lines=[Line("Seats", Decimal("4"), Decimal("10"))],
    )
    assert inv.total == Decimal("40.00")


def test_invoice_defaults():
    inv = Invoice("x", "acme", date(2025, 10, 1), date(2025, 10, 31), "USD")
    assert inv.lines == []
    assert inv.tax_rate == 0


def test_build_invoice():
    records = [
        {"description": "Seats", "quantity": "5", "unit_price": "20"},
        {"description": "API calls", "quantity": "1000", "unit_price": "0.002"},
    ]
    inv = build_invoice(ACME, records, NOV_START, NOV_END)
    assert inv.customer_id == "acme"
    assert inv.currency == "EUR"
    assert inv.tax_rate == Decimal("0.19")
    assert [l.description for l in inv.lines] == ["Seats", "API calls"]
    assert inv.total == Decimal("121.38")


def test_build_invoice_id_is_stable():
    a = build_invoice(ACME, [], NOV_START, NOV_END)
    b = build_invoice(ACME, [], NOV_START, NOV_END)
    assert a.id == b.id == "INV-acme-202511"


def test_build_invoice_january():
    inv = build_invoice(ACME, [], date(2026, 1, 1), date(2026, 1, 31))
    assert inv.id == "INV-acme-202601"
    assert (inv.period_start, inv.period_end) == (date(2026, 1, 1), date(2026, 1, 31))


def test_build_invoice_unknown_region():
    nowhere = SimpleNamespace(id="acme", region="XX", currency="USD")
    with pytest.raises(ValueError):
        build_invoice(nowhere, [], NOV_START, NOV_END)


def test_format_money():
    assert format_money(Decimal("1234.5"), "EUR") == "1,234.50 EUR"
