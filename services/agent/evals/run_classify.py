"""Run the classifier on the 5 synthetic disputes with real Claude (via `claude -p`) and score it.

Usage (from the repo root):  .\\.venv\\Scripts\\python -m services.agent.evals.run_classify
Uses your Claude subscription through the Claude Code CLI; no API key.
"""

import json
import sys
from pathlib import Path

from services.agent.classify import ClassificationError, classify_dispute
from services.agent.claude_cli import ClaudeCliError

CASES_PATH = Path(__file__).parent / "classify_cases.json"


def main() -> int:
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    passed = 0
    for case in cases:
        try:
            result = classify_dispute(case["transaction"], case["customer_reason"])
        except (ClaudeCliError, ClassificationError) as exc:
            print(f"ERROR {case['id']}: {exc}")
            continue
        ok = result.category == case["expected"]
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'} {case['id']}: {json.dumps(result.to_dict())}")
    print(f"\n{passed}/{len(cases)} correct")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
