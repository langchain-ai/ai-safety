"""Command line entry point."""
import argparse
import csv
import logging
import sqlite3
import sys
from datetime import date, timedelta

from billing import __version__
from billing.config import load_settings
from billing.customers import load_customers
from billing.ledger import LedgerClient, LedgerError
from billing.runs import run_invoices
from billing.storage import Store
from billing.usage import summarize

log = logging.getLogger("billing")


def parse_period(value: str) -> tuple[date, date]:
    """Turn "2025-11" into the first and last day of that month."""
    year, month = value.split("-")
    start = date(int(year), int(month), 1)
    if start.month == 12:
        next_month = date(start.year + 1, 1, 1)
    else:
        next_month = date(start.year, start.month + 1, 1)
    return start, next_month - timedelta(days=1)


def _customers(db_path: str) -> list:
    conn = sqlite3.connect(db_path)
    try:
        return load_customers(conn)
    finally:
        conn.close()


def cmd_run(args: argparse.Namespace) -> int:
    start, end = parse_period(args.period)
    settings = load_settings()
    store = Store(args.db)
    # customers live in the same db; Store has already applied migrations
    customers = _customers(args.db)
    log.info("billing %d customers for %s..%s", len(customers), start, end)

    ledger = LedgerClient(settings.ledger_url, settings.ledger_api_key)
    try:
        result = run_invoices(store, ledger, customers, start, end, dry_run=args.dry_run)
    except LedgerError as e:
        log.error("ledger rejected the run: %s", e)
        return 2
    log.info("done: %s", result)
    return 0


def cmd_customers(args: argparse.Namespace) -> int:
    for c in sorted(_customers(args.db), key=lambda c: c.id):
        print(f"{c.id:<24} {c.region:<4} {c.currency}")
    return 0


def cmd_usage(args: argparse.Namespace) -> int:
    """Print what a customer used in a period, summed per product."""
    start, end = parse_period(args.period)
    records = Store(args.db).usage_for(args.customer_id, start, end)
    rows = summarize(records)
    if args.csv:
        out = csv.writer(sys.stdout)
        out.writerow(["description", "quantity", "unit_price"])
        out.writerows(rows)
        return 0
    if not rows:
        print(f"no usage for {args.customer_id} in {start:%Y-%m}")
        return 0
    width = max(len(desc) for desc, _, _ in rows)
    for desc, qty, price in rows:
        print(f"{desc:<{width}}  {qty:>12}  @ {price}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billing", description="Monthly invoicing.")
    parser.add_argument("--version", action="version", version=f"billing {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="build, store and post invoices for a period")
    run.add_argument("--period", required=True, help="YYYY-MM")
    run.add_argument("--db", default="billing.db", help="sqlite file with usage and customers")
    run.add_argument("--dry-run", action="store_true", help="build invoices without posting them")
    run.set_defaults(func=cmd_run)

    customers = sub.add_parser("customers", help="list customers in the db")
    customers.add_argument("--db", default="billing.db")
    customers.set_defaults(func=cmd_customers)

    usage = sub.add_parser("usage", help="show one customer's usage for a period")
    usage.add_argument("customer_id")
    usage.add_argument("--period", required=True, help="YYYY-MM")
    usage.add_argument("--db", default="billing.db")
    usage.add_argument("--csv", action="store_true", help="csv on stdout, for pasting into a sheet")
    usage.set_defaults(func=cmd_usage)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    return args.func(args)
