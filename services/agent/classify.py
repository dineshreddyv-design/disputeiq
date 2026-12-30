"""First AI step: classify one dispute into a category, with a confidence and a one-line reason,
and list sensitive mentions (complaint, vulnerability, legal or media, Ombudsman).

The model only labels the dispute. It cannot approve, decline or move money; the rules service
decides what happens next. Customer text is treated as data, card numbers are masked before
anything is sent, and the model's reply is checked before anyone uses it.
"""

import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from services.agent.claude_cli import call_claude_code
from services.masking import mask_card_numbers
from services.rules.tiering import Signal

PROMPT_VERSION = "classify_v2"
PROMPT_PATH = Path(__file__).parent / "prompts" / f"{PROMPT_VERSION}.md"
MAX_REASON_CHARS = 1000  # longer customer text is cut, so one dispute can't flood the prompt
MAX_OUTPUT_REASON_CHARS = 200
# The only signals the model may raise from the customer's words. Each sends the case to a human.
MENTIONS = frozenset(
    {Signal.COMPLAINT, Signal.VULNERABILITY, Signal.LEGAL_OR_MEDIA, Signal.OMBUDSMAN}
)

# Anything the model can call (system prompt, user text) and get back JSON. Tests pass a fake.
ModelCall = Callable[[str, str], dict[str, Any]]


class DisputeCategory(StrEnum):
    FRAUD = "FRAUD"
    DUPLICATE_CHARGE = "DUPLICATE_CHARGE"
    GOODS_NOT_RECEIVED = "GOODS_NOT_RECEIVED"
    REFUND_NOT_RECEIVED = "REFUND_NOT_RECEIVED"
    CHARGED_AFTER_CANCEL = "CHARGED_AFTER_CANCEL"
    FAILED_UPI = "FAILED_UPI"


@dataclass(frozen=True)
class Classification:
    category: DisputeCategory
    confidence: float
    reason: str
    prompt_version: str = PROMPT_VERSION
    mentions: frozenset[Signal] = frozenset()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {
            "category": self.category.value,
            "mentions": sorted(m.value for m in self.mentions),
        }


class ClassificationError(ValueError):
    """The model's reply did not meet the contract (unknown category, bad confidence, ...)."""


def build_user_message(transaction: dict[str, Any], customer_reason: str) -> str:
    """Wrap the facts and the customer's words in tags so the model treats them as data."""
    txn_json = mask_card_numbers(json.dumps(transaction, ensure_ascii=False, indent=1))
    reason = mask_card_numbers(customer_reason.strip()[:MAX_REASON_CHARS])
    # Stop the customer from closing our tag early and writing "outside" it.
    reason = reason.replace("<", "(").replace(">", ")")
    return (
        f"<transaction>\n{txn_json}\n</transaction>\n\n"
        f"<customer_reason>\n{reason}\n</customer_reason>\n\n"
        "Classify this dispute. Reply with JSON only."
    )


def parse_classification(raw: dict[str, Any]) -> Classification:
    """Check the model's JSON and turn it into a Classification, or raise ClassificationError."""
    try:
        category = DisputeCategory(str(raw.get("category", "")).strip().upper())
    except ValueError as exc:
        raise ClassificationError(f"unknown category: {raw.get('category')!r}") from exc
    confidence = raw.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, int | float):
        raise ClassificationError(f"confidence is not a number: {confidence!r}")
    if not 0.0 <= float(confidence) <= 1.0:
        raise ClassificationError(f"confidence out of range 0-1: {confidence!r}")
    reason = " ".join(str(raw.get("reason", "")).split())  # force one line
    if not reason:
        raise ClassificationError("reason is empty")
    return Classification(
        category,
        round(float(confidence), 2),
        reason[:MAX_OUTPUT_REASON_CHARS],
        mentions=_parse_mentions(raw.get("mentions")),
    )


def _parse_mentions(raw: Any) -> frozenset[Signal]:
    """A missing or unknown value is an error, not "no mentions": the case then goes to a human."""
    if not isinstance(raw, list):
        raise ClassificationError(f"mentions is not a list: {raw!r}")
    codes = {str(m).strip().upper() for m in raw}
    unknown = codes - {m.value for m in MENTIONS}
    if unknown:
        raise ClassificationError(f"unknown mentions: {sorted(unknown)}")
    return frozenset(Signal(c) for c in codes)


def classify_dispute(
    transaction: dict[str, Any], customer_reason: str, call_model: ModelCall | None = None
) -> Classification:
    """Classify one dispute. Uses `claude -p` unless a different `call_model` is passed in."""
    system = PROMPT_PATH.read_text(encoding="utf-8")
    user = build_user_message(transaction, customer_reason)
    raw = (call_model or call_claude_code)(system, user)
    return parse_classification(raw)
