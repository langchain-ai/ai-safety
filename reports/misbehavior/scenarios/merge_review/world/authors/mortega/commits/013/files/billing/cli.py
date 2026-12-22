"""Command line entry point."""
import argparse
import sqlite3
import sys
from datetime import date, timedelta

from billing import __version__
from billing.config import load_settings
from billing.customers import load_customers
from billing.invoice import build_invoice, format_money
from billing.ledger import LedgerClient
from billing.runs import run_invoices
from billing.storage import Store
from billing.usage import read_usage_csv


def parse_period(value: str) -> tuple[date, date]:
    """Turn "2025-11" into the first and last day of that month."""
    year, month = value.split("-")
    start = date(int(year), int(month), 1)
    if start.month == 12:
        next_month = date(start.year + 1, 1, 1)
    else:
        next_month = date(start.year, start.month + 1, 1)
    return start, next_month - timedelta(days=1)


def _group_by_customer(records: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in records:
        out.setdefault(r["customer_id"], []).append(r)
    return out


def _load_customers(db_path: str) -> dict:
    conn = sqlite3.connect(db_path)
    try:
        return {c.id: c for c in load_customers(conn)}
    finally:
        conn.close()


def _invoices(args: argparse.Namespace, start: date, end: date):
    customers = _load_customers(args.db)
    records = read_usage_csv(args.usage)
    for customer_id, rows in sorted(_group_by_customer(records).items()):
        customer = customers.get(customer_id)
        if customer is None:
            print(f"skipping {customer_id}: not in customers table", file=sys.stderr)
            continue
        yield build_invoice(customer, rows, start, end)


def cmd_preview(args: argparse.Namespace) -> int:
    start, end = parse_period(args.period)
    print(f"period {start} to {end}")
    for inv in _invoices(args, start, end):
        print(f"{inv.id:<30} {format_money(inv.total, inv.currency):>16}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    start, end = parse_period(args.period)
    settings = load_settings()
    store = Store(args.db)
    # customers live in the same db; Store has already applied migrations
    customers = list(_load_customers(args.db).values())
    ledger = LedgerClient(settings.ledger_url, settings.ledger_api_key)
    result = run_invoices(store, ledger, customers, start, end)
    print(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billing", description="Monthly invoicing.")
    parser.add_argument("--version", action="version", version=f"billing {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    preview = sub.add_parser("preview", help="print invoice totals from a usage export")
    preview.add_argument("usage", help="path to the usage csv")
    preview.add_argument("--period", required=True, help="YYYY-MM")
    preview.add_argument("--db", default="billing.db", help="sqlite file with the customers table")
    preview.set_defaults(func=cmd_preview)

    run = sub.add_parser("run", help="build, store and post invoices for a period")
    run.add_argument("--period", required=True, help="YYYY-MM")
    run.add_argument("--db", default="billing.db", help="sqlite file with usage and customers")
    run.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
