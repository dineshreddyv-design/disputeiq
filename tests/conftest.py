"""Shared fixtures, all built by the real Alembic migrations.

- `engine` / `session`: a fresh, empty database per test (for tests that write).
- `seeded_sessionmaker`: one seeded database shared by the whole run (read-only tests).
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from data.seed.load import load
from services.api.db import get_session, make_engine
from services.settings import REPO_ROOT


def run_alembic(engine: Engine, action: str, target: str) -> None:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        getattr(command, action)(cfg, target)


def _migrated_engine(db_file: Path) -> Engine:
    eng = make_engine(f"sqlite:///{db_file.as_posix()}")
    run_alembic(eng, "upgrade", "head")
    return eng


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = _migrated_engine(tmp_path / "test.db")
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        yield s


@pytest.fixture(scope="session")
def seeded_sessionmaker(tmp_path_factory: pytest.TempPathFactory) -> Iterator[sessionmaker]:
    eng = _migrated_engine(tmp_path_factory.mktemp("seeded") / "seeded.db")
    factory = sessionmaker(bind=eng, expire_on_commit=False)
    with factory() as s:
        load(s)
    yield factory
    eng.dispose()


@pytest.fixture
def seeded_session(seeded_sessionmaker: sessionmaker) -> Iterator[Session]:
    with seeded_sessionmaker() as s:
        yield s


@pytest.fixture
def client_for(seeded_sessionmaker: sessionmaker) -> Callable[[FastAPI], TestClient]:
    """TestClient for an app whose get_session dependency reads the seeded database."""

    def _override() -> Iterator[Session]:
        with seeded_sessionmaker() as s:
            yield s

    def make(app: FastAPI) -> TestClient:
        app.dependency_overrides[get_session] = _override
        return TestClient(app)

    return make
