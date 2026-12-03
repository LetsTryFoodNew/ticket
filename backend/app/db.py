"""Database engine, session factory and the Base class for models."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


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


def create_all() -> None:
    """Create every table. Called on app startup and by the tests."""
    from app import models  # noqa: F401  (import so the models register)

    Base.metadata.create_all(bind=engine)
