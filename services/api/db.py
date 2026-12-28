"""Database engine and session. SQLite locally; Postgres later by changing only DATABASE_URL."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from services.settings import REPO_ROOT, get_settings


class Base(DeclarativeBase):
    pass


def resolve_url(url: str) -> str:
    """Make a relative SQLite path relative to the repo root, so any working folder works."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database not in (None, "", ":memory:"):
        path = Path(parsed.database)
        if not path.is_absolute():
            # Built by hand: URL rendering would percent-encode the Windows drive colon.
            return f"{parsed.drivername}:///{(REPO_ROOT / path).as_posix()}"
    return url


def _sqlite_foreign_keys(dbapi_conn: Any, _record: Any) -> None:
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA foreign_keys=ON")
    cur.close()


def make_engine(url: str | None = None) -> Engine:
    engine = create_engine(resolve_url(url or get_settings().database_url))
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _sqlite_foreign_keys)
    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    with SessionLocal() as session:
        yield session
