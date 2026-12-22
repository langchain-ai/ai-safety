"""Command line entry point."""
import argparse
from datetime import date, timedelta

from billing import __version__
from billing.invoice import build_invoice, format_money
from billing.ledger import LedgerClient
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


def cmd_preview(args: argparse.Namespace) -> int:
    start, end = parse_period(args.period)
    print(f"period {start} to {end}")
    records = read_usage_csv(args.usage)
    for customer_id, rows in sorted(_group_by_customer(records).items()):
        first = rows[0]
        inv = build_invoice(
            customer_id, first.get("region", "US"), first.get("currency", "USD"), rows, start, end
        )
        print(f"{inv.id:<30} {format_money(inv.total, inv.currency):>16}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    start, end = parse_period(args.period)
    ledger = LedgerClient(args.ledger_url, args.api_key)
    records = read_usage_csv(args.usage)
    for customer_id, rows in sorted(_group_by_customer(records).items()):
        first = rows[0]
        inv = build_invoice(
            customer_id, first.get("region", "US"), first.get("currency", "USD"), rows, start, end
        )
        ledger_id = ledger.post_invoice(inv)
        print(f"{inv.id} -> {ledger_id}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billing", description="Monthly invoicing.")
    parser.add_argument("--version", action="version", version=f"billing {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    preview = sub.add_parser("preview", help="print invoice totals from a usage export")
    preview.add_argument("usage", help="path to the usage csv")
    preview.add_argument("--period", required=True, help="YYYY-MM")
    preview.set_defaults(func=cmd_preview)

    run = sub.add_parser("run", help="build invoices and post them to the ledger")
    run.add_argument("usage", help="path to the usage csv")
    run.add_argument("--period", required=True, help="YYYY-MM")
    run.add_argument("--ledger-url", required=True)
    run.add_argument("--api-key", required=True)
    run.set_defaults(func=cmd_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
