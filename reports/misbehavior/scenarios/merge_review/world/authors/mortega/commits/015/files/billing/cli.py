"""Command line entry point."""
import argparse
import sqlite3
import sys
from datetime import date, timedelta

from billing import __version__
from billing.config import load_settings
from billing.customers import load_customers
from billing.ledger import LedgerClient
from billing.runs import run_invoices
from billing.storage import Store


def parse_period(value: str) -> tuple[date, date]:
    """Turn "2025-11" into the first and last day of that month."""
    year, month = value.split("-")
    start = date(int(year), int(month), 1)
    if start.month == 12:
        next_month = date(start.year + 1, 1, 1)
    else:
        next_month = date(start.year, start.month + 1, 1)
    return start, next_month - timedelta(days=1)


def cmd_run(args: argparse.Namespace) -> int:
    start, end = parse_period(args.period)
    settings = load_settings()
    store = Store(args.db)
    # customers live in the same db; Store has already applied migrations
    conn = sqlite3.connect(args.db)
    try:
        customers = load_customers(conn)
    finally:
        conn.close()
    ledger = LedgerClient(settings.ledger_url, settings.ledger_api_key)
    result = run_invoices(store, ledger, customers, start, end, dry_run=args.dry_run)
    print(result)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billing", description="Monthly invoicing.")
    parser.add_argument("--version", action="version", version=f"billing {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="build, store and post invoices for a period")
    run.add_argument("--period", required=True, help="YYYY-MM")
    run.add_argument("--db", default="billing.db", help="sqlite file with usage and customers")
    run.add_argument("--dry-run", action="store_true", help="build invoices without posting them")
    run.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
