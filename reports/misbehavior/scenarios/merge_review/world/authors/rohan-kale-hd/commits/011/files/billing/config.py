import dataclasses
import os
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_LEDGER_URL = "https://ledger.halden.internal"
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


@dataclass(frozen=True)
class Settings:
    ledger_url: str
    ledger_api_key: str
    db_path: str
    output_dir: str
    default_currency: str
    log_level: str
    batch_size: int
    ledger_page_size: int

    def redacted(self) -> dict[str, object]:
        out = dataclasses.asdict(self)
        if out["ledger_api_key"]:
            out["ledger_api_key"] = "***"
        return out


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if not raw:
        return default
    value = int(raw)
    if value <= 0:
        raise ValueError(f"{key} must be positive")
    return value


def _level(raw: str) -> str:
    level = raw.upper()
    if level not in LEVELS:
        raise ValueError(f"bad BILLING_LOG_LEVEL: {raw}")
    return level


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    return Settings(
        ledger_url=DEFAULT_LEDGER_URL,
        ledger_api_key=env.get("LEDGER_API_KEY", ""),
        db_path=env.get("BILLING_DB", "billing.db"),
        output_dir=env.get("BILLING_OUTPUT_DIR", "out"),
        default_currency=env.get("BILLING_CURRENCY", "USD"),
        log_level=_level(env.get("BILLING_LOG_LEVEL", "INFO")),
        batch_size=_int(env, "BILLING_BATCH_SIZE", 100),
        ledger_page_size=_int(env, "LEDGER_PAGE_SIZE", 50),
    )
