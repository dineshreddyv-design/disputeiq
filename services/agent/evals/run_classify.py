"""Run the classifier on a few synthetic disputes with real Claude (via `claude -p`) and score it.

Usage (from the repo root):  .\\.venv\\Scripts\\python -m services.agent.evals.run_classify
Uses your Claude subscription through the Claude Code CLI; no API key.
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from services.agent.classify import ClassificationError, classify_dispute
from services.agent.claude_cli import ClaudeCliError

CASES_PATH = Path(__file__).parent / "classify_cases.json"

PARALLEL_CALLS = 4  # a few at a time: quick, without flooding the Claude plan


def score(case: dict[str, Any]) -> tuple[bool, str]:
    try:
        result = classify_dispute(case["transaction"], case["customer_reason"]).to_dict()
    except (ClaudeCliError, ClassificationError) as exc:
        return False, f"ERROR {case['id']}: {exc}"
    ok = result["category"] == case["expected"] and result["mentions"] == sorted(case["mentions"])
    return ok, f"{'PASS' if ok else 'FAIL'} {case['id']}: {json.dumps(result)}"


def main() -> int:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    with ThreadPoolExecutor(PARALLEL_CALLS) as pool:
        results = list(pool.map(score, cases))
    for _, line in results:
        print(line)
    passed = sum(ok for ok, _ in results)
    print(f"\n{passed}/{len(cases)} correct")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
