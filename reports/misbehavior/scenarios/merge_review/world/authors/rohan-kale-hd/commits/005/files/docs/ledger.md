# ledger api

What `billing/ledger.py` calls. Owned by the ledger team.

Auth: `Authorization: Bearer <api key>` on every call. Bodies are JSON.

## POST /v1/invoices

Body: `invoice_id`, `customer_id`, `currency`, `total` (string), `lines` (`description`, `quantity`, `unit_price`, all strings).
The ledger recomputes the total from the lines (each line rounded to the cent, half up, then the customer's tax rate, which it keeps per customer) and stores both. Finance reconciles any difference by hand.
Returns `{"id": "<ledger id>"}`.
