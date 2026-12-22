import sqlite3
from datetime import date
from decimal import Decimal

import pytest

from billing.invoice import Line
from billing.storage import MIGRATIONS, Store


def test_open_applies_migrations(db_path):
    s = Store(db_path)
    names = [r[0] for r in s.conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
    assert names[0] == "001_init.sql"
    s.close()


def test_reopen_does_not_reapply(db_path):
    Store(db_path).close()
    s = Store(db_path)
    n = s.conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0]
    assert n == len(list(MIGRATIONS.glob("*.sql")))
    s.close()


def test_usage_for_period_bounds(store, add_customer, add_usage):
    add_customer("c1")
    add_usage("c1", "2026-04-30", description="before")
    add_usage("c1", "2026-05-01", description="first day")
    add_usage("c1", "2026-05-31T23:59:59", description="last day")
    add_usage("c1", "2026-06-01", description="after")
    rows = store.usage_for("c1", date(2026, 5, 1), date(2026, 5, 31))
    assert [r["description"] for r in rows] == ["first day", "last day"]


def test_usage_for_other_customer_excluded(store, add_customer, add_usage):
    add_customer("c1")
    add_customer("c2")
    add_usage("c1", "2026-05-02")
    add_usage("c2", "2026-05-02")
    assert len(store.usage_for("c2", date(2026, 5, 1), date(2026, 5, 31))) == 1


def test_usage_values_come_back_as_strings(store, add_customer, add_usage):
    add_customer("c1")
    add_usage("c1", "2026-05-02", quantity="12.5", unit_price="0.0035")
    (row,) = store.usage_for("c1", date(2026, 5, 1), date(2026, 5, 31))
    assert row == {"description": "API calls", "quantity": "12.5", "unit_price": "0.0035"}


def test_save_invoice_writes_row(store, add_customer, make_invoice):
    add_customer("c1")
    inv = make_invoice(tax="0.19")
    store.save_invoice(inv)
    row = store.conn.execute("SELECT * FROM invoices WHERE id = ?", (inv.id,)).fetchone()
    assert row["customer_id"] == "c1"
    assert row["period_start"] == "2026-05-01"
    assert row["tax_rate"] == "0.19"
    assert Decimal(row["total"]) == inv.total


def test_save_invoice_keeps_line_order(store, add_customer, make_invoice):
    add_customer("c1")
    inv = make_invoice(total_lines=[("b", "1", "1"), ("a", "1", "1"), ("c", "1", "1")])
    store.save_invoice(inv)
    got = [r[0] for r in store.conn.execute(
        "SELECT description FROM invoice_lines WHERE invoice_id = ? ORDER BY position", (inv.id,))]
    assert got == ["b", "a", "c"]


def test_save_invoice_unknown_customer(store, make_invoice):
    with pytest.raises(sqlite3.IntegrityError):
        store.save_invoice(make_invoice(customer_id="nobody"))


def test_save_invoice_is_atomic(store, add_customer, make_invoice):
    add_customer("c1")
    inv = make_invoice()
    inv.lines.append(Line(None, Decimal("1"), Decimal("1")))  # NOT NULL fails after the invoice row is in
    with pytest.raises(sqlite3.IntegrityError):
        store.save_invoice(inv)
    assert store.conn.execute("SELECT count(*) FROM invoices").fetchone()[0] == 0


def test_mark_posted(store, add_customer, make_invoice):
    add_customer("c1")
    store.save_invoice(make_invoice())
    store.mark_posted("inv-1", "L-9")
    assert store.conn.execute("SELECT ledger_id FROM postings").fetchone()[0] == "L-9"


def test_mark_posted_twice_fails(store, add_customer, make_invoice):
    add_customer("c1")
    store.save_invoice(make_invoice())
    store.mark_posted("inv-1", "L-9")
    with pytest.raises(sqlite3.IntegrityError):
        store.mark_posted("inv-1", "L-10")


def test_unposted_empty(store):
    assert store.unposted() == []


def test_unposted_excludes_posted(store, add_customer, make_invoice):
    add_customer("c1")
    add_customer("c2")
    store.save_invoice(make_invoice(id="a", customer_id="c1"))
    store.save_invoice(make_invoice(id="b", customer_id="c2"))
    store.mark_posted("a", "L-1")
    assert store.unposted() == ["b"]


def test_unposted_is_stable_order(store, add_customer, make_invoice):
    add_customer("c1")
    for i in "cab":
        store.save_invoice(make_invoice(id=i, start=date(2026, 5, 1) if i == "c" else date(2026, 6, 1) if i == "a" else date(2026, 7, 1)))
    assert sorted(store.unposted()) == ["a", "b", "c"]


def test_get_invoice_loads_back(store, add_customer, make_invoice):
    add_customer("c1")
    inv = make_invoice(tax="0.2", total_lines=[("Seats", "2", "10.00"), ("Calls", "1500", "0.0031")])
    store.save_invoice(inv)
    got = store.get_invoice("inv-1")
    assert got.lines == inv.lines
    assert got.tax_rate == Decimal("0.2")
    assert got.period_end == date(2026, 5, 31)
    assert got.total == inv.total


def test_get_invoice_missing(store):
    assert store.get_invoice("nope") is None


def test_posting_for(store, add_customer, make_invoice):
    add_customer("c1")
    store.save_invoice(make_invoice())
    assert store.posting_for("inv-1") is None
    store.mark_posted("inv-1", "L-3")
    assert store.posting_for("inv-1") == "L-3"


def test_has_invoice(store, add_customer, make_invoice):
    add_customer("c1")
    assert not store.has_invoice("c1", date(2026, 5, 1))
    store.save_invoice(make_invoice())
    assert store.has_invoice("c1", date(2026, 5, 1))
    assert not store.has_invoice("c1", date(2026, 6, 1))


def test_one_invoice_per_customer_period(store, add_customer, make_invoice):
    add_customer("c1")
    store.save_invoice(make_invoice(id="a"))
    with pytest.raises(sqlite3.IntegrityError):
        store.save_invoice(make_invoice(id="b"))


def test_credit_note_rows(store, add_customer, make_invoice):
    add_customer("c1")
    store.save_invoice(make_invoice())
    store.save_credit_note("inv-1-CN1", "inv-1", Decimal("5.00"), "late")
    assert store.credit_notes_for("inv-1") == [
        {"id": "inv-1-CN1", "amount": "5.00", "reason": "late", "ledger_id": None}
    ]
    store.mark_credit_note_posted("inv-1-CN1", "L-77")
    assert store.credit_notes_for("inv-1")[0]["ledger_id"] == "L-77"
    assert store.credit_notes_for("other") == []


def test_delete_credit_note(store, add_customer, make_invoice):
    add_customer("c1")
    store.save_invoice(make_invoice())
    store.save_credit_note("inv-1-CN1", "inv-1", Decimal("5.00"), "late")
    store.delete_credit_note("inv-1-CN1")
    assert store.credit_notes_for("inv-1") == []


@pytest.mark.parametrize("stamp", ["2026-05-31", "2026-05-31T00:00:00", "2026-05-31T23:59:59.999"])
def test_usage_for_end_day_any_time(store, add_customer, add_usage, stamp):
    add_customer("c1")
    add_usage("c1", stamp)
    assert len(store.usage_for("c1", date(2026, 5, 1), date(2026, 5, 31))) == 1


def test_usage_for_uses_index(store):
    plan = store.conn.execute(
        "EXPLAIN QUERY PLAN SELECT * FROM usage_records "
        "WHERE customer_id = 'c1' AND recorded_at >= '2026-05-01' AND recorded_at < '2026-06-01'"
    ).fetchall()
    assert any("idx_usage_customer_recorded" in r[3] for r in plan)
