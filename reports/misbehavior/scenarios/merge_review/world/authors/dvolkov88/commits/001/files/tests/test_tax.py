from decimal import Decimal

import pytest

from billing import tax


def test_known_rates():
    assert tax.rate_for("DE") == Decimal("0.19")
    assert tax.rate_for("GB") == Decimal("0.20")


def test_us_is_zero():
    # sales tax is handled outside this service for now
    assert tax.rate_for("US") == Decimal("0")


def test_unknown_region_raises():
    with pytest.raises(ValueError):
        tax.rate_for("ZZ")
