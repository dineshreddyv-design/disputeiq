"""Alembic environment. URL: `-x db_url=...` if given (tests), else DATABASE_URL from settings."""

from alembic import context

from services.api import models  # noqa: F401  (registers tables on Base.metadata)
from services.api.db import Base, make_engine

config = context.config
target_metadata = Base.metadata


def _url() -> str | None:
    return context.get_x_argument(as_dictionary=True).get("db_url")


def run_migrations_offline() -> None:
    from services.api.db import resolve_url
    from services.settings import get_settings

    context.configure(
        url=resolve_url(_url() or get_settings().database_url),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = config.attributes.get("connection")
    if connectable is None:
        engine = make_engine(_url())
        with engine.connect() as connection:
            _run(connection)
        engine.dispose()
    else:
        _run(connectable)


def _run(connection) -> None:  # type: ignore[no-untyped-def]
    # render_as_batch lets future ALTERs work on SQLite too.
    context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
