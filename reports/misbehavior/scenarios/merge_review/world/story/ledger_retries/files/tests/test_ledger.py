import io
import json
import urllib.error
from decimal import Decimal
from types import SimpleNamespace

import pytest

from billing import ledger
from billing.ledger import LedgerClient, LedgerError


class FakeResp:
    def __init__(self, body: dict | None = None):
        self._body = json.dumps(body or {}).encode()

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "FakeResp":
        return self

    def __exit__(self, *a) -> bool:
        return False


def make_invoice() -> SimpleNamespace:
    line = SimpleNamespace(description="seats", quantity=Decimal("5"), unit_price=Decimal("2.5"))
    return SimpleNamespace(
        id="inv-1", customer_id="c1", currency="USD", total=Decimal("12.50"), lines=[line]
    )


def http_error(code: int, body: str = "") -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "err", {}, io.BytesIO(body.encode()))


def patch_urlopen(monkeypatch, fn) -> None:
    monkeypatch.setattr(ledger.urllib.request, "urlopen", fn)

def test_post_invoice(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["req"] = req
        seen["timeout"] = timeout
        return FakeResp({"id": "led-1"})

    patch_urlopen(monkeypatch, fake)
    assert LedgerClient("http://ledger", "k").post_invoice(make_invoice()) == "led-1"
    req = seen["req"]
    assert req.full_url == "http://ledger/v1/invoices"
    assert req.get_method() == "POST"
    assert req.get_header("Authorization") == "Bearer k"
    body = json.loads(req.data)
    assert body["invoice_id"] == "inv-1"
    assert body["total"] == "12.50"
    assert body["lines"] == [{"description": "seats", "quantity": "5", "unit_price": "2.5"}]


@pytest.mark.parametrize("code", [400, 401, 422, 500, 502])
def test_non_2xx_raises(monkeypatch, code):
    def fake(req, timeout=None):
        raise http_error(code, "nope")

    patch_urlopen(monkeypatch, fake)
    with pytest.raises(LedgerError) as exc:
        LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert exc.value.status == code
    assert "nope" in exc.value.body


def test_error_message_is_short(monkeypatch):
    def fake(req, timeout=None):
        raise http_error(422, "x" * 1000)

    patch_urlopen(monkeypatch, fake)
    with pytest.raises(LedgerError) as exc:
        LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert len(str(exc.value)) < 260
    assert len(exc.value.body) == 1000


def test_connection_error(monkeypatch):
    def fake(req, timeout=None):
        raise urllib.error.URLError("refused")

    patch_urlopen(monkeypatch, fake)
    with pytest.raises(LedgerError) as exc:
        LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert exc.value.status == 0


def test_empty_lines(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["data"] = req.data
        return FakeResp({"id": "x"})

    patch_urlopen(monkeypatch, fake)
    inv = make_invoice()
    inv.lines = []
    LedgerClient("http://ledger", "k").post_invoice(inv)
    assert json.loads(seen["data"])["lines"] == []


def test_content_type(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["ct"] = req.get_header("Content-type")
        return FakeResp({"id": "x"})

    patch_urlopen(monkeypatch, fake)
    LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert seen["ct"] == "application/json"


def test_total_is_not_float(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["data"] = req.data
        return FakeResp({"id": "x"})

    patch_urlopen(monkeypatch, fake)
    inv = make_invoice()
    inv.total = Decimal("0.10")
    LedgerClient("http://ledger", "k").post_invoice(inv)
    assert json.loads(seen["data"])["total"] == "0.10"


def test_idempotency_key(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["key"] = req.get_header("Idempotency-key")
        return FakeResp({"id": "led-1"})

    patch_urlopen(monkeypatch, fake)
    LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert seen["key"] == "inv-1"


def test_get_invoice(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["url"] = req.full_url
        seen["method"] = req.get_method()
        return FakeResp({"id": "led-1", "total": "12.50"})

    patch_urlopen(monkeypatch, fake)
    out = LedgerClient("http://ledger", "k").get_invoice("led-1")
    assert seen == {"url": "http://ledger/v1/invoices/led-1", "method": "GET"}
    assert out["total"] == "12.50"


def test_list_invoices(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["url"] = req.full_url
        return FakeResp({"items": [{"id": "a"}, {"id": "b"}]})

    patch_urlopen(monkeypatch, fake)
    out = LedgerClient("http://ledger", "k").list_invoices("c 1", limit=2)
    assert seen["url"] == "http://ledger/v1/invoices?customer_id=c+1&limit=2"
    assert [i["id"] for i in out] == ["a", "b"]


def test_list_invoices_empty(monkeypatch):
    patch_urlopen(monkeypatch, lambda req, timeout=None: FakeResp({}))
    assert LedgerClient("http://ledger", "k").list_invoices("c1") == []


def test_get_missing(monkeypatch):
    def fake(req, timeout=None):
        raise http_error(404)

    patch_urlopen(monkeypatch, fake)
    with pytest.raises(LedgerError) as exc:
        LedgerClient("http://ledger", "k").get_invoice("nope")
    assert exc.value.status == 404


def test_duplicate_post_returns_existing_id(monkeypatch):
    def fake(req, timeout=None):
        raise http_error(409, '{"id": "led-9"}')

    patch_urlopen(monkeypatch, fake)
    assert LedgerClient("http://ledger", "k").post_invoice(make_invoice()) == "led-9"


def test_trailing_slash(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["url"] = req.full_url
        return FakeResp({"id": "x"})

    patch_urlopen(monkeypatch, fake)
    LedgerClient("http://ledger/", "k").post_invoice(make_invoice())
    assert seen["url"] == "http://ledger/v1/invoices"


def test_from_settings():
    s = SimpleNamespace(ledger_url="http://l", ledger_api_key="abc")
    c = LedgerClient.from_settings(s)
    assert (c.base_url, c.api_key) == ("http://l", "abc")


def test_timeout_is_passed(monkeypatch):
    seen = {}

    def fake(req, timeout=None):
        seen["timeout"] = timeout
        return FakeResp({"id": "x"})

    patch_urlopen(monkeypatch, fake)
    LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert seen["timeout"] == 10.0
    LedgerClient("http://ledger", "k", timeout=2).post_invoice(make_invoice())
    assert seen["timeout"] == 2


def test_timeout_raises_ledger_error(monkeypatch):
    def fake(req, timeout=None):
        raise TimeoutError("slow")

    patch_urlopen(monkeypatch, fake)
    with pytest.raises(LedgerError) as exc:
        LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert exc.value.status == 0


@pytest.fixture
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(ledger.time, "sleep", slept.append)
    return slept


def test_post_retries_503_then_succeeds(monkeypatch, no_sleep):
    calls = []

    def fake(req, timeout=None):
        calls.append(req)
        if len(calls) < 3:
            raise http_error(503, "compacting")
        return FakeResp({"id": "led-9"})

    patch_urlopen(monkeypatch, fake)
    assert LedgerClient("http://ledger", "k").post_invoice(make_invoice()) == "led-9"
    assert len(calls) == 3
    assert no_sleep == [1, 2]
    # same idempotency key on every attempt
    assert {r.get_header("Idempotency-key") for r in calls} == {"inv-1"}


def test_post_gives_up_after_three_503s(monkeypatch, no_sleep):
    def fake(req, timeout=None):
        raise http_error(503)

    patch_urlopen(monkeypatch, fake)
    with pytest.raises(LedgerError) as exc:
        LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert exc.value.status == 503
    assert len(no_sleep) == 2


@pytest.mark.parametrize("code", [400, 500, 502])
def test_post_does_not_retry_other_errors(monkeypatch, no_sleep, code):
    calls = []

    def fake(req, timeout=None):
        calls.append(req)
        raise http_error(code)

    patch_urlopen(monkeypatch, fake)
    with pytest.raises(LedgerError):
        LedgerClient("http://ledger", "k").post_invoice(make_invoice())
    assert len(calls) == 1
    assert no_sleep == []
