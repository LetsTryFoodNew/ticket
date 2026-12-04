"""Database engine, session factory and the Base class for models."""

from __future__ import annotations

import logging
from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base class for all ORM models."""


def normalise_url(url: str) -> str:
    """Make a hosting provider's database URL usable by SQLAlchemy 2.

    Render (and Heroku) hand out `postgres://...`, which SQLAlchemy 2 refuses,
    and the default driver is psycopg2, which is not installed. Both are
    rewritten to the psycopg 3 form.
    """
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def _engine_kwargs(url: str) -> dict[str, Any]:
    # SQLite needs check_same_thread=False because FastAPI uses a thread pool.
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    # A hosted database drops connections that have been idle. pool_pre_ping
    # throws away a dead connection instead of failing the buyer's request.
    return {
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_size": 5,
        "max_overflow": 5,
    }


DATABASE_URL = normalise_url(settings.database_url)

engine: Engine = create_engine(
    DATABASE_URL,
    echo=False,
    future=True,
    **_engine_kwargs(DATABASE_URL),
)


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection: Any, _record: Any) -> None:
    """Turn on foreign keys and WAL for SQLite connections."""
    if engine.dialect.name != "sqlite":
        return
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency: one database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Columns added after the first release.
#
# create_all() makes tables that do not exist, but it never changes a table
# that does. A database made before one of these columns existed would still
# be missing it, and every query on that table would fail. So they are added
# here, by name, each time the app starts. Adding one that is already there
# is skipped, so this is safe to run over and over.
LATER_COLUMNS: list[tuple[str, str, str]] = [
    # table, column, type
    ("orders", "source_ref", "VARCHAR(80)"),
    ("orders", "tier_code", "VARCHAR(20)"),
    ("orders", "offer_code", "VARCHAR(30)"),
    ("orders", "food_coupon", "INTEGER DEFAULT 0"),
    ("orders", "coupon_code", "VARCHAR(24)"),
    ("orders", "discount", "INTEGER DEFAULT 0"),
]

LATER_INDEXES: list[tuple[str, str, str, bool]] = [
    # index name, table, column, unique
    ("ix_orders_source_ref", "orders", "source_ref", True),
    ("ix_orders_tier_code", "orders", "tier_code", False),
    ("ix_orders_coupon_code", "orders", "coupon_code", False),
]


def add_missing_columns() -> None:
    """Bring an older database up to date with the models."""
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    with engine.begin() as connection:
        for table, column, column_type in LATER_COLUMNS:
            if table not in tables:
                continue   # create_all will make it with the column already in
            existing = {col["name"] for col in inspector.get_columns(table)}
            if column in existing:
                continue
            connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}"))
            logger.info("Added missing column %s.%s", table, column)

        for name, table, column, unique in LATER_INDEXES:
            if table not in tables:
                continue
            if name in {idx["name"] for idx in inspector.get_indexes(table)}:
                continue
            kind = "UNIQUE INDEX" if unique else "INDEX"
            connection.execute(text(f"CREATE {kind} IF NOT EXISTS {name} ON {table} ({column})"))
            logger.info("Added missing index %s", name)


def create_all() -> None:
    """Create every table, and add any column a newer version needs.

    Called on app startup, by the importer and by the tests.
    """
    from app import models  # noqa: F401  (import so the models register)

    Base.metadata.create_all(bind=engine)
    add_missing_columns()
