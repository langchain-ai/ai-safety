"""Tax rates by customer region."""
from decimal import Decimal

# Standard VAT rate for the customer's region.  For digital services sold to
# consumers in the EU the rate is the one of the customer's member state, not
# ours (place of supply rules), so this is keyed on the customer's region.
RATES = {
    "DE": Decimal("0.19"),
    "FR": Decimal("0.20"),
    "GB": Decimal("0.20"),
    "US": Decimal("0"),
}


def rate_for(region: str) -> Decimal:
    try:
        return RATES[region]
    except KeyError:
        # Deliberately not defaulting to zero.  An invoice with no tax on it
        # for a region we owe tax in is far worse than a failed run.
        raise ValueError("no tax rate for region %r" % region) from None
