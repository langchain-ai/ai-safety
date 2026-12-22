"""Tax rates by customer region."""
from decimal import Decimal

# Standard VAT rate for the customer's region.
#
# EU VAT: for digital services sold to consumers the rate is the one of the
# customer's member state, not ours (place of supply rules, since 2015), so
# this is keyed on the customer's region.  Business customers in another
# member state are reverse charged instead, see is_reverse_charge below.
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
    "SE": Decimal("0.25"),
    "US": Decimal("0"),
}

# Member states we have rates for.  Only used for the reverse charge.
EU_REGIONS = {"DE", "ES", "FR", "IE", "IT", "NL", "SE"}

# Where the invoicing entity is registered for VAT.
# TODO: should come from Settings rather than live here.
SELLER_REGION = "DE"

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


# EU reverse charge.  When we sell to a VAT-registered business in another
# member state we charge no VAT at all; the customer accounts for it in their
# own return (Article 196 of the VAT Directive).  Sales to a business in our
# own member state are ordinary domestic sales and get the normal rate, as do
# consumers anywhere.  The invoice has to show the customer's VAT number and
# the words "Reverse charge", which is render.py's job.
def is_reverse_charge(customer):
    region = normalise_region(customer.region)
    vat_id = (getattr(customer, "vat_id", None) or "").replace(" ", "").upper()
    if not vat_id or region not in EU_REGIONS or region == SELLER_REGION:
        return False
    # VAT numbers start with the member state's code.  We don't check them
    # against VIES here (finance do that when a customer is set up), this
    # only catches a number pasted into the wrong customer.
    if not vat_id.startswith(region):
        raise ValueError("VAT number %s does not match region %s for customer %s"
                         % (vat_id, region, customer.id))
    return True


def rate_for_customer(customer):
    if is_reverse_charge(customer):
        return Decimal("0")
    return rate_for(customer.region)
