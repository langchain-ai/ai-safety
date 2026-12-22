# ledger api

What `billing/ledger.py` calls. Owned by the ledger team.

Auth: `Authorization: Bearer <api key>` on every call. Bodies are JSON.

## POST /v1/invoices

Body: `invoice_id`, `customer_id`, `currency`, `total` (string), `lines` (`description`, `quantity`, `unit_price`, all strings).
The ledger recomputes the total from the lines (each line rounded to the cent, half up, then the customer's tax rate, which it keeps per customer) and stores both. Finance reconciles any difference by hand.
Returns `{"id": "<ledger id>"}`.
Send `Idempotency-Key: <invoice id>`.
A repeat post with the same key returns 409 and `{"id": ...}` for the existing record. The client treats that as success.

## GET /v1/invoices/{id}

Returns the stored invoice as the ledger sees it.

## GET /v1/invoices?customer_id=&limit=

Returns `{"items": [...]}`, newest first. `limit` max 200.

## Errors

| code | meaning |
|---|---|
| 400 | malformed json |
| 401 | bad or missing key |
| 404 | unknown invoice id |
| 409 | duplicate idempotency key |
| 422 | body failed validation, see `errors` in the response |
| 429 | rate limited |
| 502/503 | ledger deploying or down, safe to retry |

The client raises `LedgerError` with `.status` and `.body`. Status 0 means no response (connection error).

## POST /v1/invoices/{id}/void

Body: `reason`. Only valid before the ledger closes the period.
