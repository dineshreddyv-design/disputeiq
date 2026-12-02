"""TAT due dates come from services/rules/config/tat.yaml (the tests read the same file)."""

from datetime import date

import pytest

from services.api.enums import InstrumentType, ReasonCode
from services.rules.config_loader import TatConfig, tat_config
from services.rules.tat import tat_due_date


def test_every_reason_and_instrument_has_a_tat() -> None:
    cfg = tat_config()
    for reason in ReasonCode:
        for instrument in InstrumentType:
            assert cfg.days_for(reason, instrument) >= 1


@pytest.mark.parametrize("instrument", list(InstrumentType))
def test_failed_transactions_are_t_plus_5(instrument: InstrumentType) -> None:
    due = tat_due_date(ReasonCode.FAILED_TXN, instrument, date(2026, 11, 6), tat_config())
    assert due == date(2026, 11, 11)


def test_due_date_is_submit_date_plus_configured_days() -> None:
    cfg = tat_config()
    days = cfg.days_for(ReasonCode.NOT_RECEIVED, InstrumentType.CREDIT_CARD)
    due = tat_due_date(ReasonCode.NOT_RECEIVED, InstrumentType.CREDIT_CARD, date(2026, 12, 30), cfg)
    assert (due - date(2026, 12, 30)).days == days


def test_a_missing_instrument_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.rules.config_loader as loader

    broken = {"tat_days": {r.value: {"UPI": 5} for r in ReasonCode}}
    monkeypatch.setattr(loader, "_read", lambda _name: broken)
    loader.tat_config.cache_clear()
    try:
        with pytest.raises(ValueError, match="no FAILED_TXN days"):
            loader.tat_config()
    finally:
        monkeypatch.undo()
        loader.tat_config.cache_clear()
    assert isinstance(tat_config(), TatConfig)  # the real file loads again
