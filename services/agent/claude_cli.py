"""Call Claude through the Claude Code CLI (`claude -p`), using the logged-in Claude subscription.

No API key is used or needed. Same approach as jobagent's tailor.py: our own system prompt
replaces Claude Code's, and tools, MCP servers, slash commands and session files are switched off,
so each call carries only our text.
"""

import json
import os
import re
import shutil
import subprocess
from typing import Any

DEFAULT_MODEL = "sonnet"  # alias for the latest Sonnet; cheaper on the plan's limit than Opus
TIMEOUT_SECONDS = 180
# If any of these are set, `claude -p` bills an API account instead of the subscription. Strip them.
_PAID_API_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                  "CLAUDE_CODE_USE_VERTEX")  # fmt: skip
_LIMIT = re.compile(r"usage limit|limit reached|rate limit|resets? at", re.I)


class ClaudeCliError(RuntimeError):
    """`claude -p` failed or returned something we could not read."""


class UsageLimitError(ClaudeCliError):
    """The Claude plan's usage limit was reached: stop instead of retrying."""


def call_claude_code(system: str, user: str, model: str = DEFAULT_MODEL) -> dict[str, Any]:
    """Send one message to Claude and return the JSON object found in its reply."""
    exe = shutil.which("claude")
    if not exe:
        raise ClaudeCliError("Claude Code CLI not found. Install it, run `claude` once to log in.")
    cmd = [
        exe, "-p", "--model", model, "--system-prompt", system, "--tools", "",
        "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence",
        "--output-format", "json",
    ]  # fmt: skip
    r = subprocess.run(
        cmd, input=user, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, encoding="utf-8",
        env=subscription_only_env(),
    )  # fmt: skip
    try:
        envelope = json.loads(r.stdout or "")
    except ValueError:
        envelope = {"result": r.stdout or "", "is_error": r.returncode != 0}
    text = str(envelope.get("result", ""))
    failed = r.returncode != 0 or bool(envelope.get("is_error"))
    if failed and _LIMIT.search(text + r.stderr):
        raise UsageLimitError(text.strip()[:200] or "Claude usage limit reached")
    if failed:
        raise ClaudeCliError((r.stderr.strip() or text.strip())[:300] or "claude -p failed")
    return extract_json(text)


def subscription_only_env() -> dict[str, str]:
    """A copy of the environment with every paid-API setting removed."""
    return {k: v for k, v in os.environ.items() if k.upper() not in _PAID_API_VARS}


def extract_json(text: str) -> dict[str, Any]:
    """Pull the first {...} object out of the model's reply."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ClaudeCliError(f"no JSON object in reply: {text[:200]!r}")
    try:
        return json.loads(text[start : end + 1])
    except ValueError as exc:
        raise ClaudeCliError(f"reply was not valid JSON: {text[:200]!r}") from exc
