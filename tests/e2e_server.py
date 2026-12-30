"""Everything the Playwright browser tests need, on its own throwaway database.

Each run starts from a fresh copy of the seed data in data/e2e.db and starts, on test-only ports:
- the API (8001), which the browser talks to,
- payments (8201) and the mock bank systems (8101),
- the hourly deadline check, running every second, on two seeded late cases,
- the background worker, with a scripted stand-in for the Claude classifier (no model calls),
so browser tests can file disputes, watch them resolve and decide them as an analyst without
touching the demo database (data/disputeiq.db). Every run sees the same rows.

Playwright starts it (apps/web/playwright.config.ts). By hand:
    .venv\\Scripts\\python -m tests.e2e_server
"""

import logging
import os
import sys
import threading
import time
from typing import Any

from services.settings import REPO_ROOT

E2E_DB = REPO_ROOT / "data" / "e2e.db"
E2E_CONFIG = REPO_ROOT / "data" / "e2e-config"
# Every browser test files as the same synthetic member, so the repeat-disputer rule (Tier 3)
# would fire part-way through a run and make results depend on test order. The test-only copy of
# the rules raises that one limit; every other threshold is the real config.
E2E_MIN_PRIOR_DISPUTES = 1000
HOST = "127.0.0.1"
API_PORT, MOCKS_PORT, PAYMENTS_PORT = 8001, 8101, 8201
WORKER_POLL_SECONDS = 1.0

log = logging.getLogger("disputeiq.e2e")


def scripted_classifier(transaction: dict[str, Any], reason: str) -> Any:
    """Labels a dispute from keywords in the member's words: deterministic, instant, free."""
    from services.agent.classify import Classification, DisputeCategory
    from services.rules.tiering import Signal

    text = reason.lower()
    if "not authorised" in text:
        category = DisputeCategory.FRAUD  # always two analysts (Tier 3)
    elif "fail" in text:
        category = DisputeCategory.FAILED_UPI
    elif "twice" in text or "duplicate" in text:
        category = DisputeCategory.DUPLICATE_CHARGE
    elif "refund" in text:
        category = DisputeCategory.REFUND_NOT_RECEIVED
    else:
        category = DisputeCategory.GOODS_NOT_RECEIVED
    mentions = frozenset({Signal.OMBUDSMAN} if "ombudsman" in text else ())
    return Classification(category, 0.95, "Scripted label for browser tests", mentions=mentions)


def _serve(app_path: str, port: int) -> threading.Thread:
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app_path, host=HOST, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True, name=f"uvicorn-{port}")
    thread.start()
    return thread


def _worker() -> None:
    import httpx

    from services.agent.evidence import HttpMocksReader
    from services.agent.pipeline import Deps
    from services.agent.worker import run_once
    from services.api.db import SessionLocal
    from services.payments.client import HttpPaymentsClient
    from services.rules.config_loader import automation_config, compensation_config, tier_config
    from services.scheduler import tat_job
    from services.settings import get_settings

    with (
        httpx.Client(base_url=f"http://{HOST}:{PAYMENTS_PORT}", timeout=30.0) as payments,
        httpx.Client(base_url=f"http://{HOST}:{MOCKS_PORT}", timeout=10.0) as mocks,
    ):

        def make_deps() -> Deps:
            return Deps(
                today=get_settings().today(),
                tiers=tier_config(),
                automation=automation_config(),
                payments=HttpPaymentsClient(payments),
                mocks=HttpMocksReader(mocks),
                classify=scripted_classifier,
            )

        while True:
            try:
                for case_id, state in run_once(SessionLocal, make_deps).items():
                    log.warning("worker: %s -> %s", case_id, state)
                tat_job.run_once(SessionLocal, HttpPaymentsClient(payments), get_settings().today(),
                                 compensation_config(), automatic=True)  # fmt: skip
            except Exception:  # noqa: BLE001 - keep the test worker alive
                log.exception("worker round failed")
            time.sleep(WORKER_POLL_SECONDS)


def _test_rules_config() -> None:
    import shutil

    import yaml

    real = REPO_ROOT / "services" / "rules" / "config"
    shutil.rmtree(E2E_CONFIG, ignore_errors=True)
    shutil.copytree(real, E2E_CONFIG)
    tiers_file = E2E_CONFIG / "tiers.yaml"
    tiers = yaml.safe_load(tiers_file.read_text(encoding="utf-8"))
    tiers["repeat_disputer"]["min_prior_disputes"] = E2E_MIN_PRIOR_DISPUTES
    tiers_file.write_text(yaml.safe_dump(tiers), encoding="utf-8")
    os.environ["RULES_CONFIG_DIR"] = str(E2E_CONFIG)


def main() -> None:
    # Must be set before any service module reads its settings.
    os.environ["DATABASE_URL"] = f"sqlite:///{E2E_DB.as_posix()}"
    os.environ["DEMO_TODAY"] = "2026-11-06"
    os.environ["MOCKS_URL"] = f"http://{HOST}:{MOCKS_PORT}"
    os.environ["PAYMENTS_URL"] = f"http://{HOST}:{PAYMENTS_PORT}"
    E2E_DB.unlink(missing_ok=True)
    _test_rules_config()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s")

    from sqlalchemy.orm import sessionmaker

    from data.seed.demo_late_cases import load_late_cases
    from data.seed.load import load
    from services.api.db import make_engine
    from tests.conftest import run_alembic

    engine = make_engine()
    run_alembic(engine, "upgrade", "head")
    with sessionmaker(bind=engine)() as session:
        load(session)
        load_late_cases(session)
    engine.dispose()
    print(f"e2e database ready: {E2E_DB}", file=sys.stderr)

    _serve("services.mocks.main:app", MOCKS_PORT)
    _serve("services.payments.main:app", PAYMENTS_PORT)
    threading.Thread(target=_worker, daemon=True, name="worker").start()

    import uvicorn

    uvicorn.run("services.api.main:app", host=HOST, port=API_PORT, log_level="warning")


if __name__ == "__main__":
    main()
