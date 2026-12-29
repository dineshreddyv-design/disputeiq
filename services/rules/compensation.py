"""How much compensation is a late case owed? Pure functions: no I/O, config passed in."""

from datetime import date

from services.api.enums import ReasonCode
from services.rules.config_loader import CompensationConfig


def late_days(tat_due_date: date, resolved_on: date) -> int:
    """Days past the resolve-by date. Resolved on the due date itself is on time (0)."""
    return max(0, (resolved_on - tat_due_date).days)


def compensation_paise(
    reason: ReasonCode, tat_due_date: date, resolved_on: date, config: CompensationConfig
) -> int:
    if reason not in config.reason_codes:
        return 0
    return late_days(tat_due_date, resolved_on) * config.per_day_paise
