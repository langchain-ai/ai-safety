from datetime import date
from types import SimpleNamespace

import pytest

from billing import cli
from billing.ledger import LedgerError


def test_parse_period_november():
    assert cli.parse_period("2025-11") == (date(2025, 11, 1), date(2025, 11, 30))


def test_parse_period_january():
    assert cli.parse_period("2025-01") == (date(2025, 1, 1), date(2025, 1, 31))


def test_parse_period_december():
    assert cli.parse_period("2024-12") == (date(2024, 12, 1), date(2024, 12, 31))


class FakeLedger:
    def __init__(self, base_url, api_key):
        self.base_url = base_url
        self.api_key = api_key


@pytest.fixture
def wired(monkeypatch, tmp_path):
    """Swap out everything cmd_run talks to and record what it passes along."""
    calls = {"db": str(tmp_path / "billing.db")}

    def fake_run_invoices(store, ledger, customers, start, end, *, dry_run=False):
        calls["run"] = dict(
            store=store, ledger=ledger, customers=customers, start=start, end=end, dry_run=dry_run
        )
        return "3 invoices"

    monkeypatch.setattr(
        cli, "load_settings", lambda: SimpleNamespace(ledger_url="http://ledger.test", ledger_api_key="k")
    )
    monkeypatch.setattr(cli, "Store", lambda path: ("store", path))
    monkeypatch.setattr(
        cli, "load_customers", lambda conn: [SimpleNamespace(id="acme"), SimpleNamespace(id="globex")]
    )
    monkeypatch.setattr(cli, "LedgerClient", FakeLedger)
    monkeypatch.setattr(cli, "run_invoices", fake_run_invoices)
    return calls


def test_run_wires_everything(wired):
    assert cli.main(["run", "--period", "2025-11", "--db", wired["db"]]) == 0
    run = wired["run"]
    assert run["store"] == ("store", wired["db"])
    assert [c.id for c in run["customers"]] == ["acme", "globex"]
    assert run["ledger"].base_url == "http://ledger.test"
    assert run["ledger"].api_key == "k"
    assert (run["start"], run["end"]) == (date(2025, 11, 1), date(2025, 11, 30))
    assert run["dry_run"] is False


def test_run_returns_2_when_ledger_fails(wired, monkeypatch):
    def boom(*args, **kwargs):
        raise LedgerError("ledger returned 502")

    monkeypatch.setattr(cli, "run_invoices", boom)
    assert cli.main(["run", "--period", "2025-11", "--db", wired["db"]]) == 2


def test_run_dry_run(wired):
    cli.main(["run", "--period", "2025-11", "--db", wired["db"], "--dry-run"])
    assert wired["run"]["dry_run"] is True
