import sqlite3
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from billing.invoice import Invoice, Line
from billing.ledger import LedgerError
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


class FakeLedger:
    """Stands in for LedgerClient. Add customer ids to fail_for to make their posts raise."""

    def __init__(self):
        self.posted = []
        self.fail_for = set()

    def post_invoice(self, invoice):
        if invoice.customer_id in self.fail_for:
            raise LedgerError(f"503 for {invoice.id}")
        self.posted.append(invoice)
        return f"L-{len(self.posted)}"


@pytest.fixture
def ledger():
    return FakeLedger()


@pytest.fixture
def make_invoice():
    def _make(id="inv-1", customer_id="c1", total_lines=(("Seats", "2", "10.00"),), tax="0",
              start=date(2026, 5, 1), end=date(2026, 5, 31), currency="USD"):
        return Invoice(
            id=id,
            customer_id=customer_id,
            period_start=start,
            period_end=end,
            currency=currency,
            lines=[Line(d, Decimal(q), Decimal(p)) for d, q, p in total_lines],
            tax_rate=Decimal(tax),
        )

    return _make
