from decimal import Decimal

import pytest

from billing.render import _money, render_html, render_text


@pytest.mark.parametrize(
    "amount,currency,expected",
    [
        ("0", "USD", "$0.00"),
        ("1234.5", "USD", "$1,234.50"),
        ("12.341", "EUR", "\u20ac12.34"),
        ("1000000", "GBP", "\u00a31,000,000.00"),
        ("-5", "USD", "-$5.00"),
        ("10", "NOK", "10.00 NOK"),
    ],
)
def test_money(amount, currency, expected):
    assert _money(Decimal(amount), currency) == expected


def test_render_text_basics(make_invoice):
    inv = make_invoice(total_lines=[("Seats", "2", "10.00"), ("API calls", "1500", "0.002")])
    text = render_text(inv)
    assert text.startswith("INVOICE inv-1\n")
    assert "Customer: c1\n" in text
    assert "Period: 2026-05-01 to 2026-05-31" in text
    assert "Seats" in text and "$20.00" in text
    assert "$3.00" in text
    assert text.rstrip().endswith("$23.00")


def test_render_text_with_customer_name(make_invoice):
    text = render_text(make_invoice(), customer_name="Acme GmbH")
    assert "Customer: Acme GmbH (c1)" in text


def test_render_text_negative_invoice(make_invoice):
    inv = make_invoice(total_lines=[("Credit", "-1", "12.00")])
    assert render_text(inv).rstrip().endswith("-$12.00")


def test_render_html_escapes(make_invoice):
    inv = make_invoice(total_lines=[("<b>Seats</b> & more", "1", "5")])
    out = render_html(inv, customer_name="A&B")
    assert "&lt;b&gt;Seats&lt;/b&gt; &amp; more" in out
    assert "A&amp;B" in out
    assert "<b>Seats" not in out


def test_render_html_total(make_invoice):
    assert "Total: $20.00" in render_html(make_invoice())


def test_render_text_no_tax_lines_when_rate_zero(make_invoice):
    text = render_text(make_invoice(tax="0"))
    assert "Tax" not in text and "Subtotal" not in text


def test_render_text_shows_tax(make_invoice):
    text = render_text(make_invoice(tax="0.2"))
    assert "Subtotal" in text and "$20.00" in text
    assert "Tax (20.0%)" in text and "$4.00" in text
    assert text.rstrip().endswith("$24.00")


@pytest.mark.parametrize("currency,sym", [("USD", "$"), ("EUR", "\u20ac"), ("GBP", "\u00a3")])
def test_render_html_symbols(make_invoice, currency, sym):
    assert f"{sym}20.00" in render_html(make_invoice(currency=currency))
