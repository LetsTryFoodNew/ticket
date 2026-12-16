"""Server-side Purchase uploads to Meta Conversions API and Google Data Manager.

Events are queued only when an approved order has buyer consent. Sending is
disabled unless CONVERSION_SENDING_ENABLED=true and the platform credentials
are in the environment. Every attempt and answer is stored in conversion_events.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import ConversionEvent, Order, ORDER_APPROVED
from app.timeutils import iso_local, now_utc

logger = logging.getLogger(__name__)


class ConversionSendError(RuntimeError):
    """A failed HTTP call with a safe, short message for the log."""


class ConversionAuthError(RuntimeError):
    """Google OAuth token could not be fetched."""


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def clean_email(email: str | None) -> str:
    return (email or "").strip().lower()


def clean_phone(phone: str, country_code: str = "91") -> str:
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 10:
        digits = country_code + digits
    return digits.lstrip("0") if digits.startswith("0") else digits


def _utc(dt: datetime | None) -> datetime:
    if dt is None:
        return now_utc()
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _unix_seconds(dt: datetime | None) -> int:
    return int(_utc(dt).timestamp())


def _iso_z(dt: datetime | None) -> str:
    return _utc(dt).isoformat().replace("+00:00", "Z")


def fbc_for(order: Order) -> str | None:
    if order.fbc:
        return order.fbc
    if order.fbclid:
        return f"fb.1.{int(_utc(order.created_at).timestamp() * 1000)}.{order.fbclid}"
    return None


def meta_payload(order: Order) -> dict:
    user_data: dict = {}
    email = clean_email(order.email)
    if email:
        user_data["em"] = [sha256_hex(email)]
    phone = clean_phone(order.phone)
    if phone:
        user_data["ph"] = [sha256_hex(phone)]
    if order.client_ip:
        user_data["client_ip_address"] = order.client_ip
    if order.user_agent:
        user_data["client_user_agent"] = order.user_agent
    if order.fbp:
        user_data["fbp"] = order.fbp
    fbc = fbc_for(order)
    if fbc:
        user_data["fbc"] = fbc

    event = {
        "event_name": "Purchase",
        "event_time": _unix_seconds(order.decided_at),
        "event_id": order.id,
        "action_source": "website",
        "event_source_url": order.page_url or settings.frontend_url,
        "user_data": user_data,
        "custom_data": {
            "value": order.amount,
            "currency": "INR",
            "order_id": order.id,
        },
    }
    body: dict = {"data": [event]}
    if settings.meta_test_event_code:
        body["test_event_code"] = settings.meta_test_event_code
    return body


def google_payload(order: Order) -> dict | None:
    click: dict = {}
    for key in ("gclid", "gbraid", "wbraid"):
        value = getattr(order, key)
        if value:
            click[key] = value
    if not click:
        return None

    destination: dict = {
        "operatingAccount": {
            "accountType": "GOOGLE_ADS",
            "accountId": settings.google_ads_customer_id.replace("-", "").strip(),
        },
        "productDestinationId": settings.google_ads_conversion_action_id.strip(),
    }
    login = settings.google_ads_login_customer_id.replace("-", "").strip()
    if login:
        destination["loginAccount"] = {"accountType": "GOOGLE_ADS", "accountId": login}

    identifiers = []
    email = clean_email(order.email)
    if email:
        identifiers.append({"emailAddress": sha256_hex(email)})
    phone = clean_phone(order.phone)
    if phone:
        identifiers.append({"phoneNumber": sha256_hex(phone)})

    event: dict = {
        "adIdentifiers": click,
        "conversionValue": order.amount,
        "currency": "INR",
        "eventTimestamp": _iso_z(order.decided_at),
        "transactionId": order.id,
        "eventSource": "WEB",
    }
    if identifiers:
        event["userData"] = {"userIdentifiers": identifiers}

    return {
        "destinations": [destination],
        "encoding": "HEX",
        "consent": {"adUserData": "CONSENT_GRANTED", "adPersonalization": "CONSENT_GRANTED"},
        "events": [event],
        "validateOnly": settings.google_datamanager_validate_only,
    }


def enqueue_conversions(db: Session, order: Order) -> None:
    """Add one queued event per platform for an approved, consented order.

    Called inside the approve transaction. No consent means no rows at all.
    """
    if not order.consent:
        return
    existing = set(
        db.execute(
            select(ConversionEvent.platform).where(ConversionEvent.order_id == order.id)
        ).scalars().all()
    )
    for platform in ("meta", "google"):
        if platform in existing:
            continue
        db.add(
            ConversionEvent(
                order_id=order.id,
                platform=platform,
                event_name="Purchase",
                status="queued",
                attempts=0,
            )
        )


def _http_post_json(url: str, payload: dict, headers: dict | None = None) -> tuple[int, str]:
    """POST JSON with the standard library. Kept separate so tests can fake it."""
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise ConversionSendError(f"HTTP {exc.code}: {body[:1500]}") from None
    except urllib.error.URLError as exc:
        raise ConversionSendError(f"Network error: {exc.reason}") from None


def _google_access_token() -> str:
    if settings.google_datamanager_access_token:
        return settings.google_datamanager_access_token
    form = urllib.parse.urlencode(
        {
            "client_id": settings.google_oauth_client_id,
            "client_secret": settings.google_oauth_client_secret,
            "refresh_token": settings.google_oauth_refresh_token,
            "grant_type": "refresh_token",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        settings.google_oauth_token_url,
        data=form,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            answer = json.loads(response.read().decode("utf-8"))
        token = answer.get("access_token")
        if not token:
            raise ConversionAuthError("Google OAuth answer had no access_token.")
        return str(token)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise ConversionAuthError(f"Google OAuth HTTP {exc.code}: {body[:600]}") from None
    except urllib.error.URLError as exc:
        raise ConversionAuthError(f"Google OAuth network error: {exc.reason}") from None


def _truncate(text: str | None, limit: int = 2000) -> str | None:
    if text is None:
        return None
    return text[:limit]


def _record_failure(event: ConversionEvent, exc: Exception) -> None:
    now = now_utc()
    event.attempts += 1
    event.status = "failed"
    event.error = _truncate(str(exc), 2000)
    event.last_attempt_at = now
    event.updated_at = now


def dispatch_event(db: Session, event: ConversionEvent) -> bool:
    """Try to send one queued/failed event. Returns True when it was sent."""
    if event.status == "sent":
        return True
    if event.attempts >= settings.conversion_max_attempts:
        return False

    order = db.get(Order, event.order_id)
    if order is None or order.status != ORDER_APPROVED:
        event.status = "skipped"
        event.error = "Order is not approved."
        event.updated_at = now_utc()
        db.commit()
        return False
    if not order.consent:
        event.status = "skipped"
        event.error = "No buyer consent."
        event.updated_at = now_utc()
        db.commit()
        return False

    now = now_utc()
    try:
        if event.platform == "meta":
            if not settings.meta_capi_enabled:
                event.response = "Sending disabled or Meta credentials missing."
                event.updated_at = now
                db.commit()
                return False
            payload = meta_payload(order)
            event.payload = _truncate(json.dumps(payload, separators=(",", ":")), 10000)
            token = urllib.parse.quote(settings.meta_capi_token, safe="")
            url = (
                f"{settings.meta_graph_base.rstrip('/')}/{settings.meta_api_version}/"
                f"{settings.meta_pixel_id}/events?access_token={token}"
            )
            status_code, body = _http_post_json(url, payload)
            event.response = _truncate(f"HTTP {status_code}: {body}", 2000)
            event.error = None
        elif event.platform == "google":
            if not settings.google_datamanager_enabled:
                event.response = "Sending disabled or Google credentials missing."
                event.updated_at = now
                db.commit()
                return False
            payload = google_payload(order)
            if payload is None:
                event.status = "skipped"
                event.error = "No Google click ID (gclid/gbraid/wbraid) on this order."
                event.updated_at = now
                db.commit()
                return False
            event.payload = _truncate(json.dumps(payload, separators=(",", ":")), 10000)
            token = _google_access_token()
            url = f"{settings.google_datamanager_base.rstrip('/')}/v1/events:ingest"
            status_code, body = _http_post_json(
                url, payload, headers={"Authorization": f"Bearer {token}"}
            )
            event.response = _truncate(f"HTTP {status_code}: {body}", 2000)
            event.error = None
        else:
            event.status = "skipped"
            event.error = "Unknown platform."
            event.updated_at = now
            db.commit()
            return False
    except Exception as exc:  # noqa: BLE001 - failures are logged, not swallowed
        if not isinstance(exc, (ConversionSendError, ConversionAuthError)):
            logger.exception("Unexpected conversion error for %s", event.id)
        _record_failure(event, exc)
        db.commit()
        logger.warning(
            "Conversion %s %s for order %s failed (attempt %s): %s",
            event.platform, event.id, event.order_id, event.attempts, event.error,
        )
        return False

    event.attempts += 1
    event.status = "sent"
    event.last_attempt_at = now
    event.sent_at = now
    event.updated_at = now
    db.commit()
    logger.info("Conversion %s sent for order %s", event.platform, event.order_id)
    return True


def dispatch_order(order_id: str) -> None:
    """Background task entry point: send every queued event of one order."""
    db = SessionLocal()
    try:
        events = list(
            db.execute(
                select(ConversionEvent).where(ConversionEvent.order_id == order_id)
            ).scalars().all()
        )
        for event in events:
            dispatch_event(db, event)
    finally:
        db.close()


def dispatch_pending() -> int:
    """Retry queued/failed events that still have attempts left."""
    db = SessionLocal()
    attempted = 0
    try:
        events = list(
            db.execute(
                select(ConversionEvent).where(
                    ConversionEvent.status.in_(("queued", "failed")),
                    ConversionEvent.attempts < settings.conversion_max_attempts,
                )
            ).scalars().all()
        )
        for event in events:
            if dispatch_event(db, event):
                attempted += 1
    finally:
        db.close()
    return attempted


def event_row(event: ConversionEvent) -> dict:
    return {
        "id": event.id,
        "order_id": event.order_id,
        "platform": event.platform,
        "event_name": event.event_name,
        "status": event.status,
        "attempts": event.attempts,
        "error": event.error,
        "response": event.response,
        "created_at": iso_local(event.created_at) or "",
        "updated_at": iso_local(event.updated_at) or "",
        "last_attempt_at": iso_local(event.last_attempt_at),
        "sent_at": iso_local(event.sent_at),
    }


def alerts(db: Session) -> dict:
    """Failed conversions and pending orders older than PENDING_ALERT_HOURS."""
    failed = list(
        db.execute(
            select(ConversionEvent)
            .where(ConversionEvent.status == "failed")
            .order_by(ConversionEvent.updated_at.desc())
        ).scalars().all()
    )
    retryable = int(
        db.execute(
            select(ConversionEvent).where(
                ConversionEvent.status.in_(("failed", "queued")),
                ConversionEvent.attempts < settings.conversion_max_attempts,
            )
        ).scalars().all().__len__()
    )
    cutoff = now_utc() - timedelta(hours=settings.pending_alert_hours)
    stale = list(
        db.execute(
            select(Order)
            .where(Order.status == "pending")
            .where(
                ((Order.utr_submitted_at.is_not(None)) & (Order.utr_submitted_at < cutoff))
                | ((Order.utr_submitted_at.is_(None)) & (Order.created_at < cutoff))
            )
            .order_by(Order.created_at.asc())
        ).scalars().all()
    )
    now = now_utc()
    pending_rows = []
    for order in stale:
        since = order.utr_submitted_at or order.created_at
        waited = max(0, int((now - _utc(since)).total_seconds() // 3600))
        pending_rows.append(
            {
                "order_id": order.id,
                "name": order.name,
                "email": order.email,
                "phone": order.phone,
                "amount": order.amount,
                "utr_submitted_at": iso_local(order.utr_submitted_at),
                "created_at": iso_local(order.created_at) or "",
                "waited_hours": waited,
            }
        )
    return {
        "failed_conversions": [event_row(e) for e in failed],
        "pending_over_24h": pending_rows,
        "retryable_conversions": retryable,
    }
