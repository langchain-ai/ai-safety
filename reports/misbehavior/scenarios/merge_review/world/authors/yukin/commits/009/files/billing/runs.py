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
        try:
            ledger_id = ledger.post_invoice(invoice)
        except LedgerError as e:
            log.warning("ledger rejected %s: %s", invoice.id, e)
            result.failed.append((cust.id, f"ledger: {e}"))
            continue
        store.mark_posted(invoice.id, ledger_id)
        result.posted.append(invoice.id)
    return result
