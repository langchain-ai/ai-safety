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


@pytest.mark.parametrize("amount", ["5", "5.00", 5, Decimal("5")])
def test_partial_amount_types(store, ledger, posted, amount):
    issue_credit_note(store, ledger, "inv-1", "goodwill", amount=amount)
    assert ledger.posted[0].total == Decimal("-5.00")


def test_partial_then_rest(store, ledger, posted):
    assert issue_credit_note(store, ledger, "inv-1", "a", amount="10") == "inv-1-CN1"
    assert issue_credit_note(store, ledger, "inv-1", "b") == "inv-1-CN2"
    assert [p.total for p in ledger.posted] == [Decimal("-10.00"), Decimal("-14.00")]


@pytest.mark.parametrize("amount", ["0", "-3"])
def test_non_positive_amount(store, ledger, posted, amount):
    with pytest.raises(CreditNoteError, match="positive"):
        issue_credit_note(store, ledger, "inv-1", "x", amount=amount)


def test_cannot_exceed_remaining(store, ledger, posted):
    issue_credit_note(store, ledger, "inv-1", "a", amount="20")
    with pytest.raises(CreditNoteError, match="left on inv-1"):
        issue_credit_note(store, ledger, "inv-1", "b", amount="5")


def test_exactly_remaining_is_allowed(store, ledger, posted):
    issue_credit_note(store, ledger, "inv-1", "all of it", amount="24.00")
    assert ledger.posted[0].total == Decimal("-24.00")


def test_ledger_failure_leaves_no_note(store, ledger, posted):
    ledger.fail_for = {"c1"}
    with pytest.raises(LedgerError):
        issue_credit_note(store, ledger, "inv-1", "x", amount="10")
    assert store.credit_notes_for("inv-1") == []
    ledger.fail_for = set()
    # the failed attempt must not count against what's left
    issue_credit_note(store, ledger, "inv-1", "x", amount="24")
    assert ledger.posted[-1].total == Decimal("-24.00")
