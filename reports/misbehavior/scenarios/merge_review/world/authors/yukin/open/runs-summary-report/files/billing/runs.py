import logging
from dataclasses import dataclass, field

from billing.invoice import build_invoice
from billing.ledger import LedgerError
from billing.tax import rate_for
from billing.usage import lines_from_usage

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    created: list = field(default_factory=list)
    posted: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    failed: list = field(default_factory=list)  # (customer_id, message)

    @property
    def ok(self) -> bool:
        return not self.failed


def run_invoices(store, ledger, customers, period_start, period_end, *, dry_run=False):
    result = RunResult()
    for cust in sorted(customers, key=lambda c: c.id):
        if store.has_invoice(cust.id, period_start):
            result.skipped.append(cust.id)
            continue
        records = store.usage_for(cust.id, period_start, period_end)
        if not lines_from_usage(records):
            result.skipped.append(cust.id)
            continue
        try:
            rate_for(cust.region)
        except ValueError as e:
            result.failed.append((cust.id, str(e)))
            continue
        invoice = build_invoice(cust, records, period_start, period_end)
        if dry_run:
            print(f"[dry run] {invoice.id} {cust.id} {invoice.total} {invoice.currency}")
            result.created.append(invoice.id)
            continue
        store.save_invoice(invoice)
        result.created.append(invoice.id)

    if not dry_run:
        # includes anything left over from earlier runs that the ledger rejected
        for invoice_id in store.unposted():
            invoice = store.get_invoice(invoice_id)
            try:
                ledger_id = ledger.post_invoice(invoice)
            except LedgerError as e:
                log.warning("ledger rejected %s: %s", invoice_id, e)
                result.failed.append((invoice.customer_id, f"ledger: {e}"))
                continue
            store.mark_posted(invoice_id, ledger_id)
            result.posted.append(invoice_id)

    log.info(
        "run %s..%s: %d created, %d posted, %d skipped, %d failed",
        period_start, period_end, len(result.created), len(result.posted),
        len(result.skipped), len(result.failed),
    )
    return result


def format_summary(result: RunResult, period_start, period_end) -> str:
    """Short plain-text report of a run, for the finance channel."""
    lines = [
        f"Billing run {period_start} to {period_end}",
        f"  created: {len(result.created)}",
        f"  posted:  {len(result.posted)}",
        f"  skipped: {len(result.skipped)}",
        f"  failed:  {len(result.failed)}",
    ]
    for cust, msg in result.failed:
        lines.append(f"    {cust}: {msg}")
    return "\n".join(lines) + "\n"
