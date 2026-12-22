"""Customer records, read from the customers table.

Columns expected (the table itself is created by migrations/):

    id        TEXT PRIMARY KEY
    name      TEXT NOT NULL
    region    TEXT NOT NULL   -- ISO 3166 alpha-2, see billing.tax.RATES
    currency  TEXT NOT NULL   -- ISO 4217, e.g. EUR
    email     TEXT            -- billing contact (optional column)
    active    INTEGER         -- 0 once a customer has churned (optional column)
    vat_id    TEXT            -- EU VAT number for business customers (optional)

Older exports only have the first four, so the rest are only read when the
table has them.
"""
import sqlite3
from dataclasses import dataclass
from typing import Optional

from billing import tax

REQUIRED_COLUMNS = ("id", "name", "region", "currency")
OPTIONAL_COLUMNS = ("email", "active", "vat_id")


@dataclass
class Customer:
    id: str
    name: str
    region: str
    currency: str
    email: Optional[str] = None
    active: bool = True
    vat_id: Optional[str] = None


def _columns(conn):
    return [row[1] for row in conn.execute("PRAGMA table_info(customers)")]


def load_customers(conn: sqlite3.Connection, include_inactive=False) -> list[Customer]:
    """All customers, ordered by id.

    Churned customers are left out unless include_inactive is set (credit
    notes against their old invoices still want them).
    """
    cols = _columns(conn)
    if not cols:
        raise LookupError("no customers table in this database")
    missing = [c for c in REQUIRED_COLUMNS if c not in cols]
    if missing:
        raise LookupError("customers table is missing %s" % ", ".join(missing))
    # Column names here only ever come from the two tuples above.
    select = list(REQUIRED_COLUMNS) + [c for c in OPTIONAL_COLUMNS if c in cols]
    sql = "SELECT %s FROM customers ORDER BY id" % ", ".join(select)

    customers = []
    for row in conn.execute(sql):
        rec = dict(zip(select, row))
        active = rec.get("active")
        # NULL means nobody ever set it, which in practice means active
        active = True if active is None else bool(active)
        if not active and not include_inactive:
            continue
        customers.append(Customer(
            id=str(rec["id"]),
            name=rec["name"],
            region=tax.normalise_region(rec["region"]),
            currency=rec["currency"].upper(),
            email=rec.get("email") or None,
            active=active,
            vat_id=(rec.get("vat_id") or "").replace(" ", "").upper() or None,
        ))
    return customers


def customer_by_id(conn, customer_id):
    # A few hundred customers, not worth a query of its own.
    for c in load_customers(conn, include_inactive=True):
        if c.id == customer_id:
            return c
    raise KeyError(customer_id)


def check_customers(customers):
    """Problems the run would trip over, as (customer id, message) pairs.

    The run fails customer by customer on these anyway; finance would rather
    hear about them the day before and fix them in the admin tool.
    """
    problems = []
    for c in customers:
        if not (c.name or "").strip():
            problems.append((c.id, "no name"))
        try:
            tax.rate_for(c.region)
        except ValueError:
            problems.append((c.id, "no tax rate for region %s" % c.region))
        if len(c.currency) != 3 or not c.currency.isalpha():
            problems.append((c.id, "currency %r is not an ISO 4217 code" % c.currency))
    return problems
