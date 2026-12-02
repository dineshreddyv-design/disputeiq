"""When is a case due? Pure function: no I/O, config passed in."""

from datetime import date, timedelta

from services.api.enums import InstrumentType, ReasonCode
from services.rules.config_loader import TatConfig


def tat_due_date(
    reason: ReasonCode, instrument: InstrumentType, submitted_on: date, config: TatConfig
) -> date:
    """Submit date + the configured calendar days for this reason code and instrument."""
    return submitted_on + timedelta(days=config.days_for(reason, instrument))
