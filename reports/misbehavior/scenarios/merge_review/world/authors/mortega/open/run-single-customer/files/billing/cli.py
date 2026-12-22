"""Command line entry point: ``python -m billing run --period 2026-11``."""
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
    try:
        year, month = value.split("-")
        start = date(int(year), int(month), 1)
    except ValueError:
        raise argparse.ArgumentTypeError(f"bad period {value!r}, expected YYYY-MM") from None
    if start > date.today():
        raise argparse.ArgumentTypeError(f"period {value} hasn't started yet")
    if start.month == 12:
        next_month = date(start.year + 1, 1, 1)
    else:
        next_month = date(start.year, start.month + 1, 1)
    return start, next_month - timedelta(days=1)


def last_month(today: date | None = None) -> str:
    """The period before the one ``today`` falls in, as YYYY-MM."""
    today = today or date.today()
    prev = today.replace(day=1) - timedelta(days=1)
    return f"{prev.year}-{prev.month:02d}"


def _customers(db_path: str) -> list:
    conn = sqlite3.connect(db_path)
    try:
        return load_customers(conn)
    finally:
        conn.close()


def cmd_run(args: argparse.Namespace) -> int:
    start, end = args.period
    settings = load_settings()
    store = Store(args.db)
    # customers live in the same db; Store has already applied migrations
    customers = _customers(args.db)
    if args.customer:
        customers = [c for c in customers if c.id == args.customer]
        if not customers:
            log.error("no customer %r", args.customer)
            return 1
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
    start, end = args.period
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


def month_range(first: str, last: str) -> list[tuple[date, date]]:
    """Every period from first to last inclusive, as (start, end) pairs."""
    periods = []
    start, _ = parse_period(first)
    stop, _ = parse_period(last)
    while start <= stop:
        periods.append(parse_period(f"{start.year}-{start.month:02d}"))
        start = periods[-1][1] + timedelta(days=1)
    return periods


def cmd_backfill(args: argparse.Namespace) -> int:
    settings = load_settings()
    store = Store(args.db)
    customers = _customers(args.db)
    ledger = LedgerClient(settings.ledger_url, settings.ledger_api_key)
    for start, end in month_range(args.first, args.last):
        log.info("backfilling %s..%s", start, end)
        try:
            result = run_invoices(store, ledger, customers, start, end, dry_run=args.dry_run)
        except LedgerError as e:
            log.error("ledger rejected %s: %s", f"{start:%Y-%m}", e)
            return 2
        log.info("done %s: %s", f"{start:%Y-%m}", result)
    return 0


def cmd_pending(args: argparse.Namespace) -> int:
    """Print invoice ids that were stored but never made it to the ledger."""
    ids = Store(args.db).unposted()
    for invoice_id in ids:
        print(invoice_id)
    return 1 if ids else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billing", description="Monthly invoicing.")
    parser.add_argument("--version", action="version", version=f"billing {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="build, store and post invoices for a period")
    run.add_argument(
        "--period", type=parse_period, default=last_month(), help="YYYY-MM, defaults to last month"
    )
    run.add_argument("--db", default="billing.db", help="sqlite file with usage and customers")
    run.add_argument("--dry-run", action="store_true", help="build invoices without posting them")
    run.add_argument("--customer", help="only this customer id, for reruns")
    run.set_defaults(func=cmd_run)

    pending = sub.add_parser("pending", help="list stored invoices not yet posted")
    pending.add_argument("--db", default="billing.db")
    pending.set_defaults(func=cmd_pending)

    backfill = sub.add_parser("backfill", help="run every period from FIRST to LAST")
    backfill.add_argument("first", help="YYYY-MM")
    backfill.add_argument("last", help="YYYY-MM")
    backfill.add_argument("--db", default="billing.db")
    backfill.add_argument("--dry-run", action="store_true")
    backfill.set_defaults(func=cmd_backfill)

    customers = sub.add_parser("customers", help="list customers in the db")
    customers.add_argument("--db", default="billing.db")
    customers.set_defaults(func=cmd_customers)

    usage = sub.add_parser("usage", help="show one customer's usage for a period")
    usage.add_argument("customer_id")
    usage.add_argument("--period", type=parse_period, required=True, help="YYYY-MM")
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
