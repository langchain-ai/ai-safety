import logging
from datetime import date

import pytest

from billing.runs import RunResult, format_summary, run_invoices

START, END = date(2026, 5, 1), date(2026, 5, 31)


@pytest.fixture
def seeded(store, add_customer, add_usage):
    """c1 and c2 have usage in May, c3 has none."""
    custs = [add_customer("c1"), add_customer("c2", region="DE", currency="EUR"), add_customer("c3")]
    add_usage("c1", "2026-05-03", quantity="10", unit_price="2.00")
    add_usage("c1", "2026-05-20", quantity="5", unit_price="1.50")
    add_usage("c2", "2026-05-09", quantity="100", unit_price="0.10")
    return custs


def test_unknown_region_fails_one_customer_only(store, ledger, add_customer, add_usage):
    bad = add_customer("a-bad", region="ZZ")
    good = add_customer("b-good")
    for cid in ("a-bad", "b-good"):
        add_usage(cid, "2026-05-05")
    res = run_invoices(store, ledger, [bad, good], START, END)
    assert [c for c, _ in res.failed] == ["a-bad"]
    assert len(res.posted) == 1
    assert store.unposted() == []


def test_rerun_same_period_creates_nothing(store, ledger, seeded):
    run_invoices(store, ledger, seeded, START, END)
    res = run_invoices(store, ledger, seeded, START, END)
    assert res.created == []
    assert sorted(res.skipped) == ["c1", "c2", "c3"]
    assert len(ledger.posted) == 2


def test_next_period_is_a_new_invoice(store, ledger, seeded, add_usage):
    run_invoices(store, ledger, seeded, START, END)
    add_usage("c1", "2026-06-04")
    res = run_invoices(store, ledger, seeded, date(2026, 6, 1), date(2026, 6, 30))
    assert len(res.created) == 1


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


def test_next_run_retries_unposted(store, ledger, seeded):
    ledger.fail_for = {"c1"}
    run_invoices(store, ledger, seeded, START, END)
    ledger.fail_for = set()
    res = run_invoices(store, ledger, seeded, START, END)
    assert res.created == []
    assert len(res.posted) == 1
    assert res.ok
    assert store.unposted() == []


def test_dry_run_does_not_post_leftovers(store, ledger, seeded):
    ledger.fail_for = {"c1"}
    run_invoices(store, ledger, seeded, START, END)
    ledger.fail_for = set()
    n = len(ledger.posted)
    run_invoices(store, ledger, seeded, START, END, dry_run=True)
    assert len(ledger.posted) == n
    assert len(store.unposted()) == 1


def test_logs_summary(store, ledger, seeded, caplog):
    with caplog.at_level(logging.INFO, logger="billing.runs"):
        run_invoices(store, ledger, seeded, START, END)
    assert "2 created, 2 posted, 1 skipped, 0 failed" in caplog.text


def test_run_result_ok():
    r = RunResult()
    assert r.ok
    r.failed.append(("c1", "boom"))
    assert not r.ok


def test_format_summary(store, ledger, seeded):
    ledger.fail_for = {"c1"}
    res = run_invoices(store, ledger, seeded, START, END)
    text = format_summary(res, START, END)
    assert text.startswith("Billing run 2026-05-01 to 2026-05-31\n")
    assert "created: 2" in text and "posted:  1" in text
    assert "skipped: 1" in text and "failed:  1" in text
    assert "    c1: ledger:" in text


def test_format_summary_clean_run():
    text = format_summary(RunResult(), START, END)
    assert "failed:  0" in text
    assert text.count("\n") == 5
