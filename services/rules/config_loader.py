"""Load rules config from services/rules/config/*.yaml. Rule functions take config as input."""

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from services.api.enums import InstrumentType

CONFIG_DIR = Path(__file__).resolve().parent / "config"


class EligibilityConfig(BaseModel):
    dispute_window_days: dict[InstrumentType, int] = Field(...)

    def window_for(self, instrument: InstrumentType) -> int:
        return self.dispute_window_days[instrument]


def _read(name: str) -> dict:
    with (CONFIG_DIR / name).open(encoding="utf-8") as f:
        return yaml.safe_load(f)


@lru_cache
def eligibility_config() -> EligibilityConfig:
    cfg = EligibilityConfig.model_validate(_read("eligibility.yaml"))
    missing = set(InstrumentType) - set(cfg.dispute_window_days)
    if missing:
        raise ValueError(f"eligibility.yaml has no dispute window for {sorted(missing)}")
    return cfg
