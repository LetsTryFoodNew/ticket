"""Application settings, read from the .env file."""

from __future__ import annotations

import logging
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parent.parent
PLACEHOLDER_SECRET = "change-me"


class Settings(BaseSettings):
    """All configuration for the app. Values come from .env (see .env.example)."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Event
    event_name: str = "Ajay Hooda Live Concert"
    event_date: datetime = datetime.fromisoformat("2026-12-25T19:00:00+05:30")
    event_venue: str = (
        "Shree Ram Garden, Near Ganna Shodh Parishad, Reti Road, Shahjahanpur"
    )
    # Shown on the poster at the top of the booking page. All optional: leave
    # one empty and that line simply disappears.
    event_subtitle: str = "With Raga Ki Sufi Shaam"   # the second act / theme
    event_presenter: str = "Arambh Group"             # "Presented by ..."
    event_time_note: str = "Onwards"                  # after the time: "7:00 PM Onwards"
    event_city: str = "Shahjahanpur"                  # short place name for the poster
    ticket_price: int = 500
    total_seats: int = 200          # only used when there is no tiers.json
    tiers_file: str = "tiers.json"  # ticket types and offers
    max_tickets_per_order: int = 6
    payment_window_minutes: int = 30
    support_contact: str = "support@example.com"

    # UPI
    upi_id: str = "yourname@okaxis"
    upi_payee_name: str = "Sunset Live"

    # Secrets
    ticket_secret: str = PLACEHOLDER_SECRET
    jwt_secret: str = PLACEHOLDER_SECRET
    jwt_hours: int = 12

    # Staff logins
    admin_username: str = "admin"
    admin_password: str = PLACEHOLDER_SECRET
    gate_username: str = "gate"
    gate_password: str = PLACEHOLDER_SECRET

    # Email
    email_mode: Literal["outbox", "smtp"] = "outbox"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "Sunset Live <you@gmail.com>"

    # WhatsApp (optional). Leave the first two empty to keep it switched off.
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: str = ""
    whatsapp_api_version: str = "v23.0"
    whatsapp_api_base: str = "https://graph.facebook.com"   # only changed for testing
    whatsapp_template_name: str = ""      # empty = free-form message (24-hour window only)
    whatsapp_template_lang: str = "en"
    whatsapp_country_code: str = "91"

    # Conversion tracking (Meta Conversions API + Google Data Manager API).
    # Sending is OFF until CONVERSION_SENDING_ENABLED=true and the platform
    # credentials below are filled in. Nothing is sent without buyer consent.
    conversion_sending_enabled: bool = False
    meta_pixel_id: str = ""
    meta_capi_token: str = ""
    meta_api_version: str = "v26.0"
    meta_graph_base: str = "https://graph.facebook.com"
    meta_test_event_code: str = ""
    google_ads_customer_id: str = ""
    google_ads_conversion_action_id: str = ""
    google_ads_login_customer_id: str = ""
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_oauth_refresh_token: str = ""
    google_datamanager_access_token: str = ""
    google_oauth_token_url: str = "https://oauth2.googleapis.com/token"
    google_datamanager_base: str = "https://datamanager.googleapis.com"
    google_datamanager_validate_only: bool = True
    conversion_max_attempts: int = 5
    conversion_retry_seconds: int = 300
    pending_alert_hours: int = 24

    # App
    frontend_url: str = "http://localhost:5173"
    extra_origins: str = ""   # comma-separated, for a preview or second domain
    database_url: str = "sqlite:///./tickets.db"
    timezone: str = "Asia/Kolkata"

    # Set to True by the test suite so startup checks stay quiet.
    testing: bool = Field(default=False)

    @property
    def allowed_origins(self) -> list[str]:
        """Every site allowed to call this API from a browser."""
        found = [self.frontend_url] + [o.strip() for o in self.extra_origins.split(",")]
        return [origin.rstrip("/") for origin in found if origin.strip()]

    @property
    def whatsapp_enabled(self) -> bool:
        """WhatsApp is used only when both values are filled in."""
        return bool(self.whatsapp_phone_number_id and self.whatsapp_access_token)

    @property
    def meta_capi_enabled(self) -> bool:
        return bool(
            self.conversion_sending_enabled
            and self.meta_pixel_id
            and self.meta_capi_token
        )

    @property
    def google_datamanager_enabled(self) -> bool:
        has_auth = bool(
            self.google_datamanager_access_token
            or (
                self.google_oauth_client_id
                and self.google_oauth_client_secret
                and self.google_oauth_refresh_token
            )
        )
        return bool(
            self.conversion_sending_enabled
            and self.google_ads_customer_id
            and self.google_ads_conversion_action_id
            and has_auth
        )

    def warn_about_placeholder_secrets(self) -> None:
        """Print a loud warning if the secrets are still the example values."""
        weak = [
            name
            for name, value in (
                ("TICKET_SECRET", self.ticket_secret),
                ("JWT_SECRET", self.jwt_secret),
                ("ADMIN_PASSWORD", self.admin_password),
                ("GATE_PASSWORD", self.gate_password),
            )
            if value == PLACEHOLDER_SECRET
        ]
        if not weak:
            return
        line = "!" * 72
        logger.warning(
            "\n%s\n"
            "  INSECURE SETTINGS: %s still set to '%s'.\n"
            "  Anyone could make fake tickets or log in as staff.\n"
            "  Make new values with:\n"
            "    python -c \"import secrets; print(secrets.token_urlsafe(48))\"\n"
            "%s",
            line,
            ", ".join(weak),
            PLACEHOLDER_SECRET,
            line,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """One Settings object for the whole app (cached)."""
    return Settings()


settings = get_settings()
