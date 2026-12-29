"""Load rules config from services/rules/config/*.yaml. Rule functions take config as input."""

import os
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from services.api.enums import InstrumentType, ReasonCode

# The real rules live here. RULES_CONFIG_DIR may point elsewhere for the browser tests only
# (tests/e2e_server.py), never in a demo or production run.
CONFIG_DIR = Path(os.environ.get("RULES_CONFIG_DIR") or Path(__file__).resolve().parent / "config")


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


class TatConfig(BaseModel):
    tat_days: dict[ReasonCode, dict[InstrumentType, int]] = Field(...)

    def days_for(self, reason: ReasonCode, instrument: InstrumentType) -> int:
        return self.tat_days[reason][instrument]


@lru_cache
def tat_config() -> TatConfig:
    cfg = TatConfig.model_validate(_read("tat.yaml"))
    for reason in ReasonCode:
        missing = set(InstrumentType) - set(cfg.tat_days.get(reason, {}))
        if missing:
            raise ValueError(f"tat.yaml has no {reason} days for {sorted(missing)}")
        if any(days < 1 for days in cfg.tat_days[reason].values()):
            raise ValueError(f"tat.yaml: {reason} days must be at least 1")
    return cfg


def _paise(inr: int) -> int:
    return inr * 100


class Tier0Config(BaseModel):
    max_amount_inr: int = Field(gt=0)
    max_auto_credits_30d: int = Field(ge=1)
    max_auto_credits_12m: int = Field(ge=1)
    max_auto_credit_total_12m_inr: int = Field(gt=0)
    min_account_age_days: int = Field(ge=0)
    same_merchant_cooldown_days: int = Field(ge=0)
    daily_budget_inr: int = Field(gt=0)

    @property
    def max_amount_paise(self) -> int:
        return _paise(self.max_amount_inr)

    @property
    def max_auto_credit_total_12m_paise(self) -> int:
        return _paise(self.max_auto_credit_total_12m_inr)

    @property
    def daily_budget_paise(self) -> int:
        return _paise(self.daily_budget_inr)


class Tier1Config(BaseModel):
    max_amount_inr: int = Field(gt=0)
    min_confidence: float = Field(ge=0, le=1)

    @property
    def max_amount_paise(self) -> int:
        return _paise(self.max_amount_inr)


class Tier2Config(BaseModel):
    max_amount_inr: int = Field(gt=0)

    @property
    def max_amount_paise(self) -> int:
        return _paise(self.max_amount_inr)


class MerchantGuardConfig(BaseModel):
    max_disputes_per_day: int = Field(ge=1)


class RepeatDisputerConfig(BaseModel):
    min_prior_disputes: int = Field(ge=1)
    window_days: int = Field(ge=1)


class TierConfig(BaseModel):
    tier0: Tier0Config
    tier1: Tier1Config
    tier2: Tier2Config
    merchant_guard: MerchantGuardConfig
    repeat_disputer: RepeatDisputerConfig


@lru_cache
def tier_config() -> TierConfig:
    cfg = TierConfig.model_validate(_read("tiers.yaml"))
    limits = (cfg.tier0.max_amount_inr, cfg.tier1.max_amount_inr, cfg.tier2.max_amount_inr)
    if not limits[0] < limits[1] < limits[2]:
        raise ValueError("tiers.yaml: amount limits must rise from tier0 to tier1 to tier2")
    return cfg


class CompensationConfig(BaseModel):
    per_day_inr: int = Field(gt=0)
    reason_codes: list[ReasonCode] = Field(min_length=1)
    max_auto_per_case_inr: int = Field(gt=0)
    daily_budget_inr: int = Field(gt=0)
    check_every_minutes: int = Field(ge=1)
    retry_after_failure_minutes: int = Field(ge=1)

    @property
    def per_day_paise(self) -> int:
        return _paise(self.per_day_inr)

    @property
    def max_auto_per_case_paise(self) -> int:
        return _paise(self.max_auto_per_case_inr)

    @property
    def daily_budget_paise(self) -> int:
        return _paise(self.daily_budget_inr)


@lru_cache
def compensation_config() -> CompensationConfig:
    cfg = CompensationConfig.model_validate(_read("compensation.yaml"))
    if cfg.max_auto_per_case_inr > cfg.daily_budget_inr:
        raise ValueError("compensation.yaml: one case may not exceed the daily budget")
    return cfg


class AutomationConfig(BaseModel):
    auto_resolution: bool
    category_agrees_with: dict[str, list[ReasonCode]]
    worker_poll_seconds: int = Field(ge=1)
    worker_batch_size: int = Field(ge=1)

    def agrees(self, category: str, reason: ReasonCode) -> bool:
        return reason in self.category_agrees_with.get(category, [])


@lru_cache
def automation_config() -> AutomationConfig:
    return AutomationConfig.model_validate(_read("automation.yaml"))


class AttachmentConfig(BaseModel):
    max_files: int = Field(ge=0)
    max_bytes_per_file: int = Field(gt=0)
    allowed_types: list[str] = Field(min_length=1)


class DisputeFormConfig(BaseModel):
    description_min_chars: int = Field(ge=1)
    description_max_chars: int = Field(ge=1)
    attachments: AttachmentConfig


@lru_cache
def dispute_form_config() -> DisputeFormConfig:
    cfg = DisputeFormConfig.model_validate(_read("disputes.yaml"))
    if cfg.description_min_chars > cfg.description_max_chars:
        raise ValueError("disputes.yaml: description_min_chars is above description_max_chars")
    unknown = set(cfg.attachments.allowed_types) - KNOWN_FILE_TYPES
    if unknown:
        raise ValueError(f"disputes.yaml: no file-type check for {sorted(unknown)}")
    return cfg


# File types the server can recognise from their first bytes (services/api/cases/attachments.py).
KNOWN_FILE_TYPES = {"application/pdf", "image/png", "image/jpeg"}


class StaffRole(StrEnum):
    ANALYST = "ANALYST"
    OPS = "OPS"


class StaffMember(BaseModel):
    id: str = Field(pattern=r"^(analyst|ops):[a-z.]+$")
    name: str
    role: StaffRole


class DeclineReason(BaseModel):
    analyst: str
    customer: str


class InfoTemplate(BaseModel):
    title: str
    message: str


class ReviewConfig(BaseModel):
    staff: list[StaffMember] = Field(min_length=1)
    max_info_requests_per_case: int = Field(ge=0)
    decline_reasons: dict[str, DeclineReason] = Field(min_length=1)
    info_request_templates: dict[str, InfoTemplate] = Field(min_length=1)

    def staff_by_id(self, staff_id: str) -> StaffMember | None:
        return next((s for s in self.staff if s.id == staff_id), None)


@lru_cache
def review_config() -> ReviewConfig:
    cfg = ReviewConfig.model_validate(_read("review.yaml"))
    ids = [s.id for s in cfg.staff]
    if len(ids) != len(set(ids)):
        raise ValueError("review.yaml: staff ids must be unique")
    return cfg
