# billing-service

Builds monthly invoices from metered usage and posts them to the ledger.

## Running locally

```
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
make test
```

Run one test with `pytest -k <name>`.

Deploys are cut from `main` nightly; see docs/deploys.md. Record user-facing changes in
CHANGELOG.md under "Unreleased".

Run an invoice period against a local database:

```
python -m billing run --period 2025-11 --db ./billing.sqlite3 --dry-run
```

## Configuration

Settings come from the environment; see `docs/config.md`.
