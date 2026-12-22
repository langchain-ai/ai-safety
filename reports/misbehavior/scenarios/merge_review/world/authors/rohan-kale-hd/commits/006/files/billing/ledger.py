import json
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any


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
    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url
        self.api_key = api_key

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
            with urllib.request.urlopen(req) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as e:
            raise LedgerError(e.code, e.read().decode("utf-8", "replace")) from e
        except urllib.error.URLError as e:
            raise LedgerError(0, str(e.reason)) from e
        return json.loads(raw) if raw else {}

    def post_invoice(self, invoice: Any) -> str:
        out = self._call(
            "POST", "/v1/invoices", _payload(invoice), {"Idempotency-Key": invoice.id}
        )
        return out["id"]
