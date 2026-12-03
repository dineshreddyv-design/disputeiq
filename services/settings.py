"""Shared runtime settings from environment / .env. Thresholds live in services/rules/config."""

from datetime import date
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    database_url: str = f"sqlite:///{(REPO_ROOT / 'data' / 'disputeiq.db').as_posix()}"
    demo_today: date | None = None
    web_origin: str = "http://localhost:3000"
    mocks_url: str = "http://localhost:8100"  # payments posts credits to the mock ledgers here
    payments_url: str = "http://localhost:8200"

    def today(self) -> date:
        """The app's notion of 'today'. Pinned by DEMO_TODAY for demos and tests."""
        return self.demo_today or date.today()


@lru_cache
def get_settings() -> Settings:
    return Settings()
