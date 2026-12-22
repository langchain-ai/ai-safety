import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_LEDGER_URL = "https://ledger.halden.internal"


@dataclass(frozen=True)
class Settings:
    ledger_url: str
    ledger_api_key: str
    db_path: str


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    return Settings(
        ledger_url=DEFAULT_LEDGER_URL,
        ledger_api_key=env.get("LEDGER_API_KEY", ""),
        db_path=env.get("BILLING_DB", "billing.db"),
    )
