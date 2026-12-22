import subprocess
import sys
import argparse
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


def test_parse_period_leap_year():
    assert cli.parse_period("2024-02") == (date(2024, 2, 1), date(2024, 2, 29))


@pytest.mark.parametrize("bad", ["2025", "2025-13", "nov", "2025-11-x", ""])
def test_parse_period_rejects_garbage(bad):
    with pytest.raises(argparse.ArgumentTypeError):
        cli.parse_period(bad)


def test_parse_period_rejects_future():
    with pytest.raises(argparse.ArgumentTypeError, match="hasn't started"):
        cli.parse_period("2999-01")


@pytest.mark.parametrize(
    "today, expected",
    [
        (date(2026, 3, 15), "2026-02"),
        (date(2026, 1, 1), "2025-12"),
        (date(2024, 3, 31), "2024-02"),
        (date(2025, 11, 30), "2025-10"),
    ],
)
def test_last_month(today, expected):
    assert cli.last_month(today) == expected


def test_run_bad_period_exits(capsys):
    with pytest.raises(SystemExit):
        cli.main(["run", "--period", "2025-13"])
    assert "expected YYYY-MM" in capsys.readouterr().err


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


def test_run_defaults_to_last_month(wired):
    assert cli.main(["run", "--db", wired["db"]]) == 0
    assert wired["run"]["start"] == cli.parse_period(cli.last_month())[0]


def test_run_single_customer(wired):
    assert cli.main(["run", "--period", "2025-11", "--db", wired["db"], "--customer", "globex"]) == 0
    assert [c.id for c in wired["run"]["customers"]] == ["globex"]


def test_run_returns_2_when_ledger_fails(wired, monkeypatch):
    def boom(*args, **kwargs):
        raise LedgerError("ledger returned 502")

    monkeypatch.setattr(cli, "run_invoices", boom)
    assert cli.main(["run", "--period", "2025-11", "--db", wired["db"]]) == 2


def test_run_dry_run(wired):
    cli.main(["run", "--period", "2025-11", "--db", wired["db"], "--dry-run"])
    assert wired["run"]["dry_run"] is True


def test_month_range():
    assert cli.month_range("2024-11", "2025-02") == [
        (date(2024, 11, 1), date(2024, 11, 30)),
        (date(2024, 12, 1), date(2024, 12, 31)),
        (date(2025, 1, 1), date(2025, 1, 31)),
        (date(2025, 2, 1), date(2025, 2, 28)),
    ]
    assert cli.month_range("2025-03", "2025-03") == [(date(2025, 3, 1), date(2025, 3, 31))]
    assert cli.month_range("2025-03", "2025-01") == []


def test_backfill_runs_each_month(wired, monkeypatch):
    seen = []

    def fake_run_invoices(store, ledger, customers, start, end, *, dry_run=False):
        seen.append((start, dry_run))

    monkeypatch.setattr(cli, "run_invoices", fake_run_invoices)
    assert cli.main(["backfill", "2025-08", "2025-10", "--db", wired["db"], "--dry-run"]) == 0
    assert seen == [(date(2025, 8, 1), True), (date(2025, 9, 1), True), (date(2025, 10, 1), True)]


def test_backfill_stops_on_ledger_error(wired, monkeypatch):
    calls = []

    def flaky(store, ledger, customers, start, end, *, dry_run=False):
        calls.append(start)
        if start.month == 9:
            raise LedgerError("ledger returned 500")

    monkeypatch.setattr(cli, "run_invoices", flaky)
    assert cli.main(["backfill", "2025-08", "2025-11", "--db", wired["db"]]) == 2
    assert calls == [date(2025, 8, 1), date(2025, 9, 1)]


class FakeStore:
    unposted_ids: list[str] = []

    def __init__(self, path):
        self.path = path

    def unposted(self):
        return list(self.unposted_ids)


def test_pending_lists_unposted(monkeypatch, capsys):
    monkeypatch.setattr(FakeStore, "unposted_ids", ["INV-acme-202511", "INV-globex-202511"])
    monkeypatch.setattr(cli, "Store", FakeStore)
    assert cli.main(["pending", "--db", "x.db"]) == 1
    assert capsys.readouterr().out.split() == ["INV-acme-202511", "INV-globex-202511"]


def test_pending_nothing_left(monkeypatch, capsys):
    monkeypatch.setattr(cli, "Store", FakeStore)
    assert cli.main(["pending", "--db", "x.db"]) == 0
    assert capsys.readouterr().out == ""


class UsageStore:
    def __init__(self, path):
        self.path = path

    def usage_for(self, customer_id, start, end):
        assert (start, end) == (date(2025, 11, 1), date(2025, 11, 30))
        if customer_id != "acme":
            return []
        return [
            {"description": "API calls", "quantity": 700, "unit_price": "0.002"},
            {"description": "Seats", "quantity": 5, "unit_price": "20"},
            {"description": "API calls", "quantity": 500, "unit_price": "0.002"},
        ]


def test_usage_command(monkeypatch, capsys):
    monkeypatch.setattr(cli, "Store", UsageStore)
    assert cli.main(["usage", "acme", "--period", "2025-11"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].split() == ["API", "calls", "1200", "@", "0.002"]
    assert out[1].split() == ["Seats", "5", "@", "20"]


def test_usage_command_csv(monkeypatch, capsys):
    monkeypatch.setattr(cli, "Store", UsageStore)
    cli.main(["usage", "acme", "--period", "2025-11", "--csv"])
    rows = capsys.readouterr().out.splitlines()
    assert rows == ["description,quantity,unit_price", "API calls,1200,0.002", "Seats,5,20"]


def test_usage_command_no_usage(monkeypatch, capsys):
    monkeypatch.setattr(cli, "Store", UsageStore)
    cli.main(["usage", "nobody", "--period", "2025-11"])
    assert "no usage for nobody in 2025-11" in capsys.readouterr().out


def test_customers_command(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(
        cli,
        "load_customers",
        lambda conn: [
            SimpleNamespace(id="globex", region="DE", currency="EUR"),
            SimpleNamespace(id="acme", region="US", currency="USD"),
        ],
    )
    assert cli.main(["customers", "--db", str(tmp_path / "billing.db")]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [l.split() for l in lines] == [["acme", "US", "USD"], ["globex", "DE", "EUR"]]


def test_python_dash_m():
    out = subprocess.run(
        [sys.executable, "-m", "billing", "--version"], capture_output=True, text=True, check=True
    )
    assert out.stdout.startswith("billing ")
