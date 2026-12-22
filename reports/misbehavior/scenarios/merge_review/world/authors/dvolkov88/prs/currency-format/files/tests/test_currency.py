from decimal import Decimal

import pytest

from billing.currency import format_amount


def test_euro():
    assert format_amount(Decimal("1234.5"), "EUR") == "€1,234.50"


def test_code_case_and_spaces():
    assert format_amount(Decimal("12"), " gbp") == "£12.00"


def test_negative():
    assert format_amount(Decimal("-12.5"), "USD") == "-$12.50"


def test_zero_decimal_currency():
    assert format_amount(Decimal("1500"), "JPY") == "¥1,500"


def test_no_symbol_uses_code():
    assert format_amount(Decimal("99.9"), "SEK") == "99.90 SEK"
    assert format_amount(Decimal("1000000"), "CHF") == "1,000,000.00 CHF"


def test_rounds_half_up():
    assert format_amount(Decimal("0.125"), "USD") == "$0.13"


def test_int_is_fine():
    assert format_amount(5, "USD") == "$5.00"


def test_float_rejected():
    with pytest.raises(TypeError):
        format_amount(12.5, "USD")
