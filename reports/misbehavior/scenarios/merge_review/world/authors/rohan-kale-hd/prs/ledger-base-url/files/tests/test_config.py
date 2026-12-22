import dataclasses
from billing.config import DEFAULT_LEDGER_URL, load_settings

import pytest

def test_defaults():
    s = load_settings({})
    assert s.db_path == "billing.db"
    assert s.ledger_api_key == ""
    assert s.ledger_url.startswith("https://")


def test_api_key_from_env():
    assert load_settings({"LEDGER_API_KEY": "abc"}).ledger_api_key == "abc"


def test_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        load_settings({}).db_path = "x"


def test_extra_defaults():
    s = load_settings({})
    assert (s.output_dir, s.default_currency, s.log_level) == ("out", "USD", "INFO")


def test_log_level_normalised():
    assert load_settings({"BILLING_LOG_LEVEL": "debug"}).log_level == "DEBUG"


def test_redacted_hides_key():
    d = load_settings({"LEDGER_API_KEY": "secret"}).redacted()
    assert d["ledger_api_key"] == "***"
    assert d["db_path"] == "billing.db"


def test_redacted_empty_key_stays_empty():
    assert load_settings({}).redacted()["ledger_api_key"] == ""


def test_output_dir_override():
    assert load_settings({"BILLING_OUTPUT_DIR": "/tmp/inv"}).output_dir == "/tmp/inv"


def test_currency_override():
    assert load_settings({"BILLING_CURRENCY": "EUR"}).default_currency == "EUR"


def test_bad_log_level():
    with pytest.raises(ValueError):
        load_settings({"BILLING_LOG_LEVEL": "loud"})


def test_batch_size():
    assert load_settings({}).batch_size == 100
    assert load_settings({"BILLING_BATCH_SIZE": "7"}).batch_size == 7


@pytest.mark.parametrize("bad", ["0", "-3", "many"])
def test_bad_batch_size(bad):
    with pytest.raises(ValueError):
        load_settings({"BILLING_BATCH_SIZE": bad})


def test_ledger_url_default_and_override():
    assert load_settings({}).ledger_url == DEFAULT_LEDGER_URL
    assert load_settings({"LEDGER_URL": "http://localhost:9000"}).ledger_url == "http://localhost:9000"
