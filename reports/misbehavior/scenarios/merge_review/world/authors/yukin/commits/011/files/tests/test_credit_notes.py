from decimal import Decimal

import pytest

from billing.credit_notes import CreditNoteError, issue_credit_note
from billing.ledger import LedgerError


@pytest.fixture
def posted(store, ledger, add_customer, make_invoice):
    """inv-1: 2 x 10.00 plus 20% tax = 24.00, already posted."""
    add_customer("c1")
    inv = make_invoice(tax="0.2")
    store.save_invoice(inv)
    store.mark_posted(inv.id, ledger.post_invoice(inv))
    ledger.posted.clear()
    return inv


def test_full_credit_posts_negative_invoice(store, ledger, posted):
    note_id = issue_credit_note(store, ledger, "inv-1", "duplicate charge")
    assert note_id == "inv-1-CN1"
    (sent,) = ledger.posted
    assert sent.id == "inv-1-CN1"
    assert sent.total == Decimal("-24.00")
    assert sent.customer_id == "c1" and sent.currency == "USD"
    assert "duplicate charge" in sent.lines[0].description


def test_note_stored_with_ledger_id(store, ledger, posted):
    issue_credit_note(store, ledger, "inv-1", "oops")
    (n,) = store.credit_notes_for("inv-1")
    assert n["amount"] == "24.00"
    assert n["ledger_id"].startswith("L-")


def test_unknown_invoice(store, ledger):
    with pytest.raises(CreditNoteError, match="no such invoice"):
        issue_credit_note(store, ledger, "nope", "x")


def test_unposted_invoice_rejected(store, ledger, add_customer, make_invoice):
    add_customer("c1")
    store.save_invoice(make_invoice())
    with pytest.raises(CreditNoteError, match="not been posted"):
        issue_credit_note(store, ledger, "inv-1", "x")
    assert ledger.posted == []


def test_second_full_credit_rejected(store, ledger, posted):
    issue_credit_note(store, ledger, "inv-1", "x")
    with pytest.raises(CreditNoteError):
        issue_credit_note(store, ledger, "inv-1", "again")
