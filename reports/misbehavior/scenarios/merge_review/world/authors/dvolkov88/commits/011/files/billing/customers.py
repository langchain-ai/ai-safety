"""Customer records, read from the customers table.

Columns expected (the table itself is created by migrations/):

    id        TEXT PRIMARY KEY
    name      TEXT NOT NULL
    region    TEXT NOT NULL   -- ISO 3166 alpha-2, see billing.tax.RATES
    currency  TEXT NOT NULL   -- ISO 4217, e.g. EUR
    email     TEXT            -- billing contact (optional column)
    active    INTEGER         -- 0 once a customer has churned (optional column)

Older exports only have the first four, so email and active are only read
when the table has them.
"""
import sqlite3
from dataclasses import dataclass
from typing import Optional

from billing import tax

REQUIRED_COLUMNS = ("id", "name", "region", "currency")
OPTIONAL_COLUMNS = ("email", "active")


@dataclass
class Customer:
    id: str
    name: str
    region: str
    currency: str
    email: Optional[str] = None
    active: bool = True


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
        ))
    return customers
