"""API server for the Playwright browser tests, on its own throwaway database.

Each run starts from a fresh copy of the seed data in data/e2e.db, so browser tests can file
disputes without touching the demo database (data/disputeiq.db) and every run sees the same rows.

Playwright starts it (apps/web/playwright.config.ts). By hand:
    .venv\\Scripts\\python -m tests.e2e_server
"""

import os
import sys

from services.settings import REPO_ROOT

E2E_DB = REPO_ROOT / "data" / "e2e.db"
PORT = int(os.environ.get("E2E_API_PORT", "8001"))


def main() -> None:
    # Must be set before any service module reads its settings.
    os.environ["DATABASE_URL"] = f"sqlite:///{E2E_DB.as_posix()}"
    os.environ.setdefault("DEMO_TODAY", "2026-11-06")
    E2E_DB.unlink(missing_ok=True)

    import uvicorn
    from sqlalchemy.orm import sessionmaker

    from data.seed.load import load
    from services.api.db import make_engine
    from tests.conftest import run_alembic

    engine = make_engine()
    run_alembic(engine, "upgrade", "head")
    with sessionmaker(bind=engine)() as session:
        load(session)
    engine.dispose()
    print(f"e2e database ready: {E2E_DB}", file=sys.stderr)

    uvicorn.run("services.api.main:app", host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
