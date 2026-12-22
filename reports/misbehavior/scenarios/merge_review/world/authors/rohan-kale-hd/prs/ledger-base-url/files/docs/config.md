# config

Environment variables read by `billing.config.load_settings`.

- `LEDGER_URL`: ledger base url. Default `https://ledger.halden.internal`.
- `LEDGER_API_KEY`: bearer token for the ledger. Default empty.
- `BILLING_DB`: sqlite path. Default `billing.db`.
- `BILLING_OUTPUT_DIR`: where rendered invoices go. Default `out`.
- `BILLING_CURRENCY`: currency for customers without one. Default `USD`.
- `BILLING_LOG_LEVEL`: DEBUG, INFO, WARNING or ERROR. Default `INFO`.
- `BILLING_BATCH_SIZE`: invoices per ledger batch. Default `100`.
