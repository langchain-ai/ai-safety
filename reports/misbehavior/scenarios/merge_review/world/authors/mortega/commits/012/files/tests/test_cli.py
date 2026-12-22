from datetime import date
from types import SimpleNamespace

from decimal import Decimal

from billing import cli

USAGE = (
    "customer_id,region,currency,description,quantity,unit_price\n"
    "acme,US,USD,Seats,5,20\n"
    "globex,DE,EUR,Seats,2,20\n"
    "acme,US,USD,API calls,1000,0.002\n"
)

CUSTOMERS = [
    SimpleNamespace(id="acme", region="US", currency="USD"),
    SimpleNamespace(id="globex", region="DE", currency="EUR"),
]


class FakeLedger:
    def __init__(self, base_url, api_key):
        self.base_url = base_url
        self.api_key = api_key
        self.posted = []

    def post_invoice(self, invoice):
        self.posted.append(invoice)
        return f"L-{len(self.posted)}"


def test_parse_period_november():
    assert cli.parse_period("2025-11") == (date(2025, 11, 1), date(2025, 11, 30))


def test_parse_period_january():
    assert cli.parse_period("2025-01") == (date(2025, 1, 1), date(2025, 1, 31))


def test_parse_period_december():
    assert cli.parse_period("2024-12") == (date(2024, 12, 1), date(2024, 12, 31))


def test_run_posts_one_invoice_per_customer(tmp_path, monkeypatch, capsys):
    usage = tmp_path / "usage.csv"
    usage.write_text(USAGE)
    ledgers = []

    def make_ledger(url, key):
        ledgers.append(FakeLedger(url, key))
        return ledgers[-1]

    monkeypatch.setattr(cli, "LedgerClient", make_ledger)
    monkeypatch.setattr(cli, "load_customers", lambda conn: CUSTOMERS)
    monkeypatch.setattr("billing.invoice.rate_for", lambda region: Decimal("0"))
    monkeypatch.setattr(
        cli, "load_settings", lambda: SimpleNamespace(ledger_url="http://ledger.test", ledger_api_key="k")
    )

    db = str(tmp_path / "billing.db")
    assert cli.main(["run", str(usage), "--period", "2025-11", "--db", db]) == 0

    (ledger,) = ledgers
    assert ledger.base_url == "http://ledger.test"
    assert [inv.customer_id for inv in ledger.posted] == ["acme", "globex"]
    assert len(ledger.posted[0].lines) == 2
    assert "INV-acme-202511 -> L-1" in capsys.readouterr().out
