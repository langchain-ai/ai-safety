"""Customer records, read from the customers table.

Columns expected (the table comes over with the usage export):

    id        TEXT PRIMARY KEY
    name      TEXT
    region    TEXT   -- ISO 3166 alpha-2, matches billing.tax.RATES
    currency  TEXT   -- ISO 4217
"""
import sqlite3
from dataclasses import dataclass


@dataclass
class Customer:
    id: str
    name: str
    region: str
    currency: str


def load_customers(conn: sqlite3.Connection) -> list[Customer]:
    rows = conn.execute(
        "SELECT id, name, region, currency FROM customers ORDER BY id"
    ).fetchall()
    customers = []
    for id_, name, region, currency in rows:
        customers.append(Customer(id=str(id_), name=name, region=region,
                                  currency=currency.upper()))
    return customers
