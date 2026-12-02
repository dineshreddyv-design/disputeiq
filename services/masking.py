"""Mask card and account numbers in free text, keeping only the last 4 digits (CLAUDE.md rule 8)."""

import re

# 12 to 19 digits, optionally split by spaces or dashes: card numbers, account numbers.
_LONG_NUMBER = re.compile(r"\b(?:\d[ -]?){8,15}(\d{4})\b")


def mask_card_numbers(text: str) -> str:
    """Replace any long digit run with XXXX + its last 4 digits."""
    return _LONG_NUMBER.sub(lambda m: f"XXXX{m.group(1)}", text)
