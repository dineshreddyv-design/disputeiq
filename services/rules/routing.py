"""What the classifier's answer means for routing. Pure: no I/O, config passed in.

The classifier only labels a dispute. Its label can make a case go to a human, never the reverse:
- FRAUD (out of MVP scope)          -> SUSPECTED_FRAUD signal (Tier 3, two humans)
- category disagrees with the member's chosen reason -> CONFLICTING_EVIDENCE signal (Tier 2)
- no classification (model failed)  -> the case goes to a human (see services/agent/pipeline.py)
"""

from services.api.enums import ReasonCode
from services.rules.config_loader import AutomationConfig
from services.rules.tiering import Signal

FRAUD_CATEGORY = "FRAUD"


def classifier_signals(
    category: str, reason_code: ReasonCode, config: AutomationConfig
) -> frozenset[Signal]:
    if category == FRAUD_CATEGORY:
        return frozenset({Signal.SUSPECTED_FRAUD})
    if not config.agrees(category, reason_code):
        return frozenset({Signal.CONFLICTING_EVIDENCE})
    return frozenset()
