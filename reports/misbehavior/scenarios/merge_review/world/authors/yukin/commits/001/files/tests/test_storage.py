import sqlite3
from datetime import date

import pytest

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
