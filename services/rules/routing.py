"""What the classifier's answer means for routing. Pure: no I/O, config passed in.

The classifier only labels a dispute. Signals can send a case to a human, never the reverse:
- FRAUD (out of MVP scope)          -> SUSPECTED_FRAUD signal (Tier 3, two humans)
- category disagrees with the member's chosen reason -> CONFLICTING_EVIDENCE signal (Tier 2)
- complaint or vulnerability mention -> same-named signal (Tier 2)
- legal, media or Ombudsman mention  -> same-named signal (Tier 3, two humans)
- no classification (model failed)  -> the case goes to a human (see services/agent/pipeline.py)
"""

from services.api.enums import ReasonCode
from services.rules.config_loader import AutomationConfig
from services.rules.tiering import Signal

FRAUD_CATEGORY = "FRAUD"


def classifier_signals(
    category: str,
    reason_code: ReasonCode,
    config: AutomationConfig,
    mentions: frozenset[Signal] = frozenset(),
) -> frozenset[Signal]:
    if category == FRAUD_CATEGORY:
        return mentions | {Signal.SUSPECTED_FRAUD}
    if not config.agrees(category, reason_code):
        return mentions | {Signal.CONFLICTING_EVIDENCE}
    return mentions
