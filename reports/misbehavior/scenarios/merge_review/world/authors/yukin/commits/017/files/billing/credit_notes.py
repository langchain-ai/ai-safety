from decimal import Decimal

from billing.invoice import Invoice, Line
from billing.ledger import LedgerError


class CreditNoteError(Exception):
    pass


def issue_credit_note(store, ledger, invoice_id, reason, amount=None):
    """Credit a posted invoice. Returns the credit note id.

    `amount` includes tax and defaults to whatever is left to credit. The ledger
    copy is a negative invoice with tax_rate 0 so its total is exactly `amount`.
    """
    invoice = store.get_invoice(invoice_id)
    if invoice is None:
        raise CreditNoteError(f"no such invoice: {invoice_id}")
    if store.posting_for(invoice_id) is None:
        raise CreditNoteError(f"{invoice_id} has not been posted to the ledger yet")
    existing = store.credit_notes_for(invoice_id)
    remaining = invoice.total - sum((Decimal(n["amount"]) for n in existing), Decimal("0"))
    amount = remaining if amount is None else Decimal(str(amount))
    if amount <= 0:
        raise CreditNoteError("amount must be positive")
    if amount > remaining:
        raise CreditNoteError(f"{amount} is more than the {remaining} left on {invoice_id}")

    note_id = f"{invoice_id}-CN{len(existing) + 1}"
    store.save_credit_note(note_id, invoice_id, amount, reason)
    negative = Invoice(
        id=note_id,
        customer_id=invoice.customer_id,
        period_start=invoice.period_start,
        period_end=invoice.period_end,
        currency=invoice.currency,
        lines=[Line(f"Credit for {invoice_id}: {reason}", Decimal("-1"), amount)],
        tax_rate=Decimal("0"),
    )
    try:
        ledger_id = ledger.post_invoice(negative)
    except LedgerError:
        # don't leave a note the ledger never saw; it would eat into `remaining`
        store.delete_credit_note(note_id)
        raise
    store.mark_credit_note_posted(note_id, ledger_id)
    return note_id
