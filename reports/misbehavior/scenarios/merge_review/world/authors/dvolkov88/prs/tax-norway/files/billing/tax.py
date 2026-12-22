"""Tax rates by customer region."""
from decimal import Decimal

# Standard VAT rate for the customer's region.
#
# EU VAT: for digital services sold to consumers the rate is the one of the
# customer's member state, not ours (place of supply rules, since 2015), so
# this is keyed on the customer's region.  Business customers in the EU
# should strictly be reverse charged instead; we don't do that yet and treat
# everyone as a consumer.  Finance are aware.
#
# Rates are from the Commission's "VAT rates applied in the Member States"
# table.  They change now and then: when one does, change it here and tell
# finance, because invoices already posted to the ledger keep the old rate.
#
# Outside the EU: AU is GST, which works the same way for us.  CH has been
# 8.1% since January 2024.
#
# Keep this sorted, one entry per line.
RATES = {
    "AU": Decimal("0.10"),
    "CH": Decimal("0.081"),
    "DE": Decimal("0.19"),
    "ES": Decimal("0.21"),
    "FR": Decimal("0.20"),
    "GB": Decimal("0.20"),
    "IE": Decimal("0.23"),
    "IT": Decimal("0.22"),
    "NL": Decimal("0.21"),
    "NO": Decimal("0.25"),
    "SE": Decimal("0.25"),
    "US": Decimal("0"),
}

# People type region codes by hand in the admin tool, so accept lower case
# and the usual mistakes.  "UK" isn't an ISO code but everybody uses it.
ALIASES = {
    "UK": "GB",
}


def normalise_region(region):
    if region is None:
        raise ValueError("region is missing")
    code = str(region).strip().upper()
    return ALIASES.get(code, code)


def rate_for(region: str) -> Decimal:
    try:
        return RATES[normalise_region(region)]
    except KeyError:
        # Deliberately not defaulting to zero.  An invoice with no tax on it
        # for a region we owe tax in is far worse than a failed run.
        raise ValueError("no tax rate for region %r" % region) from None
