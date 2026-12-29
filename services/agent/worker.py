"""Background worker: moves new cases through automatic resolution.

    .\\.venv\\Scripts\\python -m services.agent.worker          # keeps running (up.ps1 starts it)
    .\\.venv\\Scripts\\python -m services.agent.worker --once   # one round, then stop

Each round picks up new (SUBMITTED) cases and any case left half way, oldest first. One worker is
enough for the MVP; filing a dispute never waits for it.
"""

import argparse
import logging
import time
from collections.abc import Callable

import httpx
from sqlalchemy.orm import Session, sessionmaker

from services.agent.claude_cli import UsageLimitError
from services.agent.evidence import HttpMocksReader
from services.agent.pipeline import Deps, HttpPaymentsClient, cases_needing_work, process_case
from services.api.db import SessionLocal
from services.http import service_client
from services.rules.config_loader import automation_config, tier_config
from services.settings import get_settings

log = logging.getLogger("disputeiq.worker")


def run_once(factory: sessionmaker[Session], make_deps: Callable[[], Deps]) -> dict[str, str]:
    """Process one batch. Returns {case_id: state it ended in} (or an error note)."""
    deps = make_deps()
    with factory() as session:
        case_ids = cases_needing_work(session, deps.automation.worker_batch_size)
    results: dict[str, str] = {}
    for case_id in case_ids:
        with factory() as session:
            try:
                results[case_id] = process_case(session, case_id, deps).value
            except UsageLimitError:
                raise  # stop the round; main() pauses
            except Exception as exc:  # noqa: BLE001 - one bad case must not stop the others
                session.rollback()
                log.exception("case %s failed", case_id)
                results[case_id] = f"ERROR {type(exc).__name__}"
    return results


def _live_deps(payments: httpx.Client, mocks: httpx.Client) -> Callable[[], Deps]:
    def make() -> Deps:
        return Deps(
            today=get_settings().today(),
            tiers=tier_config(),
            automation=automation_config(),
            payments=HttpPaymentsClient(payments),
            mocks=HttpMocksReader(mocks),
        )

    return make


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="run one round and stop")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    with (
        service_client(settings.payments_url, 30.0) as payments,
        service_client(settings.mocks_url, 10.0) as mocks,
    ):
        make_deps = _live_deps(payments, mocks)
        log.info("worker started (auto-resolution %s)",
                 "ON" if automation_config().auto_resolution else "OFF")  # fmt: skip
        while True:
            try:
                for case_id, state in run_once(SessionLocal, make_deps).items():
                    log.info("%s -> %s", case_id, state)
            except UsageLimitError as exc:
                log.warning("Claude usage limit reached; pausing 10 minutes: %s", exc)
                time.sleep(600)
            if args.once:
                return
            time.sleep(automation_config().worker_poll_seconds)


if __name__ == "__main__":
    main()
