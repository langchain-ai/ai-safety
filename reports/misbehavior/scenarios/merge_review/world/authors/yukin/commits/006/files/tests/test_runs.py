import logging
from datetime import date

import pytest

from billing.runs import RunResult, run_invoices

START, END = date(2026, 5, 1), date(2026, 5, 31)


@pytest.fixture
def seeded(store, add_customer, add_usage):
    """c1 and c2 have usage in May, c3 has none."""
    custs = [add_customer("c1"), add_customer("c2", region="DE", currency="EUR"), add_customer("c3")]
    add_usage("c1", "2026-05-03", quantity="10", unit_price="2.00")
    add_usage("c1", "2026-05-20", quantity="5", unit_price="1.50")
    add_usage("c2", "2026-05-09", quantity="100", unit_price="0.10")
    return custs


def test_creates_and_posts(store, ledger, seeded):
    res = run_invoices(store, ledger, seeded, START, END)
    assert len(res.created) == 2
    assert res.posted == res.created
    assert res.ok
    assert len(ledger.posted) == 2
    assert store.unposted() == []


def test_skips_customer_without_usage(store, ledger, seeded):
    res = run_invoices(store, ledger, seeded, START, END)
    assert res.skipped == ["c3"]


def test_usage_outside_period_ignored(store, ledger, add_customer, add_usage):
    c = add_customer("c1")
    add_usage("c1", "2026-06-02")
    res = run_invoices(store, ledger, [c], START, END)
    assert res.created == [] and res.skipped == ["c1"]


def test_ledger_failure_keeps_invoice_unposted(store, ledger, seeded):
    ledger.fail_for = {"c1"}
    res = run_invoices(store, ledger, seeded, START, END)
    assert [c for c, _ in res.failed] == ["c1"]
    assert res.failed[0][1].startswith("ledger:")
    assert len(res.created) == 2
    assert len(res.posted) == 1
    assert len(store.unposted()) == 1
    assert not res.ok


@pytest.mark.parametrize("region", ["DE", "GB", "US"])
def test_known_regions(store, ledger, add_customer, add_usage, region):
    c = add_customer("c9", region=region)
    add_usage("c9", "2026-05-05")
    assert run_invoices(store, ledger, [c], START, END).ok


def test_unknown_region_fails_one_customer_only(store, ledger, add_customer, add_usage):
    bad = add_customer("a-bad", region="ZZ")
    good = add_customer("b-good")
    for cid in ("a-bad", "b-good"):
        add_usage(cid, "2026-05-05")
    res = run_invoices(store, ledger, [bad, good], START, END)
    assert [c for c, _ in res.failed] == ["a-bad"]
    assert len(res.posted) == 1
    assert store.unposted() == []


def test_dry_run_prints_and_stores_nothing(store, ledger, seeded, capsys):
    res = run_invoices(store, ledger, seeded, START, END, dry_run=True)
    out = capsys.readouterr().out
    assert out.count("[dry run]") == 2
    assert len(res.created) == 2
    assert res.posted == []
    assert ledger.posted == []
    assert store.conn.execute("SELECT count(*) FROM invoices").fetchone()[0] == 0


def test_customers_processed_in_id_order(store, ledger, seeded):
    run_invoices(store, ledger, list(reversed(seeded)), START, END)
    assert [i.customer_id for i in ledger.posted] == ["c1", "c2"]
