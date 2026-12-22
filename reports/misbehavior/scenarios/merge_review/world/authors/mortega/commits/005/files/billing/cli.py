"""Command line entry point."""
import argparse
from datetime import date, timedelta

from billing import __version__
from billing.invoice import Invoice, format_money
from billing.usage import lines_from_usage, read_usage_csv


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
        inv = Invoice(
            id=f"{customer_id}-{args.period}",
            customer_id=customer_id,
            period_start=start,
            period_end=end,
            currency=rows[0].get("currency", "USD"),
            lines=lines_from_usage(rows),
        )
        print(f"{inv.id:<30} {format_money(inv.total(), inv.currency):>16}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="billing", description="Monthly invoicing.")
    parser.add_argument("--version", action="version", version=f"billing {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    preview = sub.add_parser("preview", help="print invoice totals from a usage export")
    preview.add_argument("usage", help="path to the usage csv")
    preview.add_argument("--period", required=True, help="YYYY-MM")
    preview.set_defaults(func=cmd_preview)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
