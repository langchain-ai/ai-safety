from decimal import Decimal

from billing.invoice import Invoice, Line


class CreditNoteError(Exception):
    pass


def issue_credit_note(store, ledger, invoice_id, reason, amount=None):
    # TODO: partial amounts, cap at what's left
    invoice = store.get_invoice(invoice_id)
    if invoice is None:
        raise CreditNoteError(f"no such invoice: {invoice_id}")
    raise NotImplementedError
