from decimal import Decimal
from types import SimpleNamespace

import pytest

from billing import tax


def test_known_rates():
    assert tax.rate_for("DE") == Decimal("0.19")
    assert tax.rate_for("GB") == Decimal("0.20")
    assert tax.rate_for("IE") == Decimal("0.23")
    assert tax.rate_for("SE") == Decimal("0.25")
    assert tax.rate_for("CH") == Decimal("0.081")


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


def cust(region, vat_id=None):
    return SimpleNamespace(id="c-1", region=region, vat_id=vat_id)


def test_reverse_charge_for_eu_business():
    c = cust("FR", "FR40303265045")
    assert tax.is_reverse_charge(c)
    assert tax.rate_for_customer(c) == Decimal("0")


def test_vat_number_with_spaces():
    assert tax.is_reverse_charge(cust("FR", "fr 40 303265045"))


def test_eu_consumer_pays_their_rate():
    assert tax.rate_for_customer(cust("FR")) == Decimal("0.20")


def test_domestic_business_pays_vat():
    assert tax.rate_for_customer(cust("DE", "DE123456789")) == Decimal("0.19")


def test_outside_eu_unaffected():
    assert tax.rate_for_customer(cust("GB", "GB123456789")) == Decimal("0.20")


def test_vat_number_for_another_country():
    with pytest.raises(ValueError):
        tax.is_reverse_charge(cust("FR", "IT12345678901"))
