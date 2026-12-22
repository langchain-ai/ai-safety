import sqlite3
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from billing.storage import Store


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "billing.db")


@pytest.fixture
def store(db_path):
    s = Store(db_path)
    yield s
    s.close()


@pytest.fixture
def add_customer(store):
    def _add(id="c1", name="Acme", region="US", currency="USD"):
        store.conn.execute(
            "INSERT INTO customers (id, name, region, currency) VALUES (?, ?, ?, ?)",
            (id, name, region, currency),
        )
        store.conn.commit()
        return SimpleNamespace(id=id, name=name, region=region, currency=currency)

    return _add


@pytest.fixture
def add_usage(store):
    def _add(customer_id, recorded_at, description="API calls", quantity="1", unit_price="1.00"):
        store.conn.execute(
            "INSERT INTO usage_records (customer_id, description, quantity, unit_price, recorded_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (customer_id, description, str(quantity), str(unit_price), recorded_at),
        )
        store.conn.commit()

    return _add
