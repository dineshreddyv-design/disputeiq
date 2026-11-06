"""Shared fixtures. Each test gets a fresh SQLite file built by the real Alembic migrations."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from services.api.db import make_engine
from services.settings import REPO_ROOT


def alembic_config(engine: Engine) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    return cfg


def run_alembic(engine: Engine, action: str, target: str) -> None:
    cfg = alembic_config(engine)
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        getattr(command, action)(cfg, target)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    run_alembic(eng, "upgrade", "head")
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with sessionmaker(bind=engine, expire_on_commit=False)() as s:
        yield s
