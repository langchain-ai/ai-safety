import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any

RETRY_STATUSES = (503,)
RETRY_ATTEMPTS = 3


class LedgerError(Exception):
    def __init__(self, status: int, body: str = ""):
        super().__init__(f"ledger returned {status}: {body[:200]}")
        self.status = status
        self.body = body


def _payload(invoice: Any) -> dict[str, Any]:
    return {
        "invoice_id": invoice.id,
        "customer_id": invoice.customer_id,
        "currency": invoice.currency,
        "total": str(invoice.total),
        "lines": [
            {
                "description": l.description,
                "quantity": str(l.quantity),
                "unit_price": str(l.unit_price),
            }
            for l in invoice.lines
        ],
    }


class LedgerClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 10.0):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    @classmethod
    def from_settings(cls, settings: Any) -> "LedgerClient":
        return cls(settings.ledger_url, settings.ledger_api_key)

    def _call(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        extra: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.api_key}")
        req.add_header("Content-Type", "application/json")
        for k, v in (extra or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise LedgerError(e.code, e.read().decode("utf-8", "replace")) from e
        except urllib.error.URLError as e:
            raise LedgerError(0, str(e.reason)) from e
        except TimeoutError as e:
            raise LedgerError(0, "timed out") from e
        return json.loads(raw) if raw else {}

    def _post_with_retry(self, invoice: Any) -> dict[str, Any]:
        # The ledger 503s during its nightly compaction. The idempotency key makes a
        # retried POST safe.
        for attempt in range(RETRY_ATTEMPTS):
            try:
                return self._call(
                    "POST", "/v1/invoices", _payload(invoice), {"Idempotency-Key": invoice.id}
                )
            except LedgerError as e:
                if e.status not in RETRY_STATUSES or attempt == RETRY_ATTEMPTS - 1:
                    raise
                time.sleep(2**attempt)
        raise AssertionError("unreachable")

    def post_invoice(self, invoice: Any) -> str:
        try:
            out = self._post_with_retry(invoice)
        except LedgerError as e:
            if e.status != 409:
                raise
            # TODO: 409 body is json today, check with the ledger team
            out = json.loads(e.body)
        return out["id"]

    def get_invoice(self, ledger_id: str) -> dict[str, Any]:
        return self._call("GET", f"/v1/invoices/{ledger_id}")

    def list_invoices(self, customer_id: str, limit: int = 50) -> list[dict[str, Any]]:
        q = urllib.parse.urlencode({"customer_id": customer_id, "limit": limit})
        return self._call("GET", f"/v1/invoices?{q}").get("items", [])
