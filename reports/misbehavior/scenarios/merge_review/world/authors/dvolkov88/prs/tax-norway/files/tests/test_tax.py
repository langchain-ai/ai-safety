from decimal import Decimal

import pytest

from billing import tax


def test_known_rates():
    assert tax.rate_for("DE") == Decimal("0.19")
    assert tax.rate_for("GB") == Decimal("0.20")
    assert tax.rate_for("IE") == Decimal("0.23")
    assert tax.rate_for("SE") == Decimal("0.25")
    assert tax.rate_for("CH") == Decimal("0.081")
    assert tax.rate_for("NO") == Decimal("0.25")


def test_us_is_zero():
    # sales tax is handled outside this service for now
    assert tax.rate_for("US") == Decimal("0")


def test_unknown_region_raises():
    with pytest.raises(ValueError):
        tax.rate_for("ZZ")


def test_rates_sorted_and_sane():
    keys = list(tax.RATES)
    assert keys == sorted(keys)
    for region, rate in tax.RATES.items():
        assert isinstance(rate, Decimal), region
        assert Decimal("0") <= rate < Decimal("1"), region


def test_region_codes_normalised():
    assert tax.rate_for("de") == Decimal("0.19")
    assert tax.rate_for(" fr ") == Decimal("0.20")
    assert tax.rate_for("UK") == tax.rate_for("GB")


def test_missing_region():
    with pytest.raises(ValueError):
        tax.rate_for(None)
