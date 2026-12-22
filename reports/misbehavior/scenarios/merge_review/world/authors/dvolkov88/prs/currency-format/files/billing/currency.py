"""Formatting money for people to read: invoice text, emails to finance.

Not for anything going to the ledger, which wants plain decimal strings.
"""
from decimal import ROUND_HALF_UP, Decimal

# ISO 4217 minor units, for the currencies that don't have two.
MINOR_UNITS = {
    "JPY": 0,
    "KRW": 0,
}

SYMBOLS = {
    "AUD": "A$",
    "CAD": "C$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "USD": "$",
}


def format_amount(amount: Decimal, currency: str) -> str:
    """format_amount(Decimal("1234.5"), "EUR") -> "€1,234.50"

    Always the English layout, comma for thousands and a point for decimals,
    whatever the currency: the invoices are in English.  Currencies without a
    symbol here get the code after the number, "1,234.50 SEK".
    """
    if isinstance(amount, float):
        # a float in here means something upstream has gone wrong
        raise TypeError("format_amount wants a Decimal, got a float")
    amount = Decimal(amount)
    code = currency.strip().upper()
    places = MINOR_UNITS.get(code, 2)
    amount = amount.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)

    sign = "-" if amount < 0 else ""
    number = "{:,.{p}f}".format(abs(amount), p=places)
    symbol = SYMBOLS.get(code)
    if symbol:
        return sign + symbol + number
    return "%s%s %s" % (sign, number, code)
