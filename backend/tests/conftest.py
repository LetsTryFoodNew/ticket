"""Test setup: a fresh temporary SQLite database and fixed test settings.

The environment variables are set BEFORE the app is imported, because the
settings object and the SQLAlchemy engine are built at import time.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

TEST_DIR = Path(tempfile.mkdtemp(prefix="concert-tickets-test-"))
TEST_DB_PATH = TEST_DIR / "test.db"

TEST_ENV = {
    "EVENT_NAME": "Test Concert",
    "EVENT_DATE": "2026-12-20T19:00:00+05:30",
    "EVENT_VENUE": "Test Grounds",
    "TICKET_PRICE": "500",
    "TOTAL_SEATS": "200",
    "MAX_TICKETS_PER_ORDER": "6",
    "PAYMENT_WINDOW_MINUTES": "30",
    "SUPPORT_CONTACT": "support@example.com",
    "UPI_ID": "test@okaxis",
    "UPI_PAYEE_NAME": "Test Live",
    "TICKET_SECRET": "test-ticket-secret-not-for-real-use",
    "JWT_SECRET": "test-jwt-secret-not-for-real-use",
    "JWT_HOURS": "12",
    "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD": "admin-test-pass",
    "GATE_USERNAME": "gate",
    "GATE_PASSWORD": "gate-test-pass",
    "EMAIL_MODE": "outbox",
    "FRONTEND_URL": "http://localhost:5173",
    "DATABASE_URL": f"sqlite:///{TEST_DB_PATH.as_posix()}",
    "TIMEZONE": "Asia/Kolkata",
    "TESTING": "true",
    # WhatsApp must be OFF in tests whatever is in the developer's .env,
    # or the test suite would send real messages with real credentials.
    "WHATSAPP_PHONE_NUMBER_ID": "",
    "WHATSAPP_ACCESS_TOKEN": "",
    "WHATSAPP_TEMPLATE_NAME": "",
    "WHATSAPP_TEMPLATE_LANG": "en",
    "WHATSAPP_COUNTRY_CODE": "91",
    "WHATSAPP_API_VERSION": "v23.0",
    "WHATSAPP_API_BASE": "https://graph.facebook.com",
    # The tests bring their own ticket types. Without this they would read
    # the real tiers.json and break whenever the show's prices change.
    "TIERS_FILE": str(Path(__file__).resolve().parent / "tiers_single.json"),
    # Conversion sending must stay OFF during ordinary tests whatever the
    # developer has in backend/.env.
    "CONVERSION_SENDING_ENABLED": "false",
    "META_PIXEL_ID": "",
    "META_CAPI_TOKEN": "",
    "META_API_VERSION": "v26.0",
    "META_GRAPH_BASE": "https://graph.facebook.com",
    "META_TEST_EVENT_CODE": "",
    "GOOGLE_ADS_CUSTOMER_ID": "",
    "GOOGLE_ADS_CONVERSION_ACTION_ID": "",
    "GOOGLE_ADS_LOGIN_CUSTOMER_ID": "",
    "GOOGLE_OAUTH_CLIENT_ID": "",
    "GOOGLE_OAUTH_CLIENT_SECRET": "",
    "GOOGLE_OAUTH_REFRESH_TOKEN": "",
    "GOOGLE_DATAMANAGER_ACCESS_TOKEN": "",
    "GOOGLE_DATAMANAGER_VALIDATE_ONLY": "true",
}
os.environ.update(TEST_ENV)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_catalogue() -> Generator[None, None, None]:
    """The ticket types are cached, so forget them between tests."""
    from app.tiers import get_catalogue

    get_catalogue.cache_clear()
    yield
    get_catalogue.cache_clear()


@pytest.fixture(autouse=True)
def fresh_db() -> Generator[None, None, None]:
    """Empty database before every test."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db() -> Generator[Session, None, None]:
    """Direct database access, for checking rows and faking old timestamps."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def test_settings():
    return settings
