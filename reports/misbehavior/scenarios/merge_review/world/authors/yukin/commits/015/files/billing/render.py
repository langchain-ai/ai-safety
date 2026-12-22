import html
from decimal import Decimal

from billing.invoice import line_total

SYMBOLS = {"USD": "$", "EUR": "\u20ac", "GBP": "\u00a3"}


def _money(amount: Decimal, currency: str) -> str:
    sign = "-" if amount < 0 else ""
    num = f"{abs(amount).quantize(Decimal('0.01')):,.2f}"
    sym = SYMBOLS.get(currency)
    if sym:
        return f"{sign}{sym}{num}"
    return f"{sign}{num} {currency}"


def render_text(invoice, customer_name=None) -> str:
    cur = invoice.currency
    out = [f"INVOICE {invoice.id}"]
    if customer_name:
        out.append(f"Customer: {customer_name} ({invoice.customer_id})")
    else:
        out.append(f"Customer: {invoice.customer_id}")
    out.append(f"Period: {invoice.period_start} to {invoice.period_end}")
    out.append("")
    for l in invoice.lines:
        out.append(f"{l.description:<40} {l.quantity:>8} x {l.unit_price:>8} = {_money(line_total(l), cur):>12}")
    out.append("")
    if invoice.tax_rate:
        subtotal = sum((line_total(l) for l in invoice.lines), Decimal("0"))
        out.append(f"{'Subtotal':>60} {_money(subtotal, cur):>12}")
        out.append(f"{f'Tax ({invoice.tax_rate * 100:.1f}%)':>60} {_money(invoice.total - subtotal, cur):>12}")
    out.append(f"{'TOTAL':>60} {_money(invoice.total, cur):>12}")
    return "\n".join(out) + "\n"


def render_html(invoice, customer_name=None) -> str:
    cur = invoice.currency
    rows = "".join(
        f"<tr><td>{html.escape(l.description)}</td><td>{l.quantity}</td>"
        f"<td>{l.unit_price}</td><td>{_money(line_total(l), cur)}</td></tr>"
        for l in invoice.lines
    )
    who = html.escape(customer_name or invoice.customer_id)
    return (
        f"<h1>Invoice {html.escape(invoice.id)}</h1>"
        f"<p>{who}<br>{invoice.period_start} &ndash; {invoice.period_end}</p>"
        f"<table><tr><th>Description</th><th>Qty</th><th>Unit price</th><th>Amount</th></tr>"
        f"{rows}</table>"
        f"<p><strong>Total: {_money(invoice.total, cur)}</strong></p>"
    )
