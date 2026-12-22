import sqlite3

import pytest

from billing.customers import Customer, check_customers, customer_by_id, load_customers

SCHEMA = """CREATE TABLE customers (
    id TEXT PRIMARY KEY, name TEXT, region TEXT, currency TEXT,
    email TEXT, active INTEGER
)"""


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute(SCHEMA)
    c.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?)", [
        ("c-002", "Brightwater Ltd", "GB", "gbp", "accounts@brightwater.example", 1),
        ("c-001", "Kestrel GmbH", "DE", "EUR", None, None),
        ("c-003", "Old Mill Co", "US", "USD", "", 0),
    ])
    yield c
    c.close()


def test_load_customers(conn):
    customers = load_customers(conn)
    assert [c.id for c in customers] == ["c-001", "c-002"]
    assert customers[0] == Customer("c-001", "Kestrel GmbH", "DE", "EUR")
    assert customers[1].email == "accounts@brightwater.example"


def test_currency_upper_cased(conn):
    assert load_customers(conn)[1].currency == "GBP"


def test_inactive_left_out_unless_asked(conn):
    everyone = load_customers(conn, include_inactive=True)
    assert [c.id for c in everyone] == ["c-001", "c-002", "c-003"]
    assert everyone[2].active is False
    assert everyone[2].email is None


def test_old_table_without_optional_columns():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE customers (id TEXT, name TEXT, region TEXT, currency TEXT)")
    c.execute("INSERT INTO customers VALUES ('c-9', 'Fenwick SARL', 'FR', 'eur')")
    [cust] = load_customers(c)
    assert cust.email is None
    assert cust.active is True


def test_missing_required_column():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE customers (id TEXT, name TEXT, currency TEXT)")
    with pytest.raises(LookupError):
        load_customers(c)


def test_no_table():
    with pytest.raises(LookupError):
        load_customers(sqlite3.connect(":memory:"))


def test_region_normalised():
    c = sqlite3.connect(":memory:")
    c.execute(SCHEMA)
    c.execute("INSERT INTO customers VALUES ('c-7', 'Harrow & Sons', ' uk', 'GBP', NULL, 1)")
    assert load_customers(c)[0].region == "GB"


def test_customer_by_id(conn):
    assert customer_by_id(conn, "c-002").name == "Brightwater Ltd"
    # churned customers are still found
    assert customer_by_id(conn, "c-003").active is False
    with pytest.raises(KeyError):
        customer_by_id(conn, "c-404")


def test_check_customers():
    customers = [
        Customer("c-1", "Kestrel GmbH", "DE", "EUR"),
        Customer("c-2", "Lantern Ltd", "ZZ", "GBP"),
        Customer("c-3", "Fenwick SARL", "FR", "EURO"),
        Customer("c-4", " ", "US", "USD"),
    ]
    assert check_customers(customers) == [
        ("c-2", "no tax rate for region ZZ"),
        ("c-3", "currency 'EURO' is not an ISO 4217 code"),
        ("c-4", "no name"),
    ]


def test_vat_id_read_when_present():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE customers (id TEXT, name TEXT, region TEXT, currency TEXT, vat_id TEXT)")
    c.execute("INSERT INTO customers VALUES ('c-5', 'Fenwick SARL', 'FR', 'EUR', 'fr 40 303265045')")
    c.execute("INSERT INTO customers VALUES ('c-6', 'Marlow', 'FR', 'EUR', '')")
    first, second = load_customers(c)
    assert first.vat_id == "FR40303265045"
    assert second.vat_id is None
