import sqlite3

import pytest

from billing.customers import Customer, load_customers


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE customers (id TEXT PRIMARY KEY, name TEXT, region TEXT, currency TEXT)")
    c.executemany("INSERT INTO customers VALUES (?, ?, ?, ?)", [
        ("c-002", "Brightwater Ltd", "GB", "gbp"),
        ("c-001", "Kestrel GmbH", "DE", "EUR"),
    ])
    yield c
    c.close()


def test_load_customers(conn):
    customers = load_customers(conn)
    assert [c.id for c in customers] == ["c-001", "c-002"]
    assert customers[0] == Customer("c-001", "Kestrel GmbH", "DE", "EUR")


def test_currency_upper_cased(conn):
    assert load_customers(conn)[1].currency == "GBP"
