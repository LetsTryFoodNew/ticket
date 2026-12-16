"""Server-side Purchase uploads to Meta Conversions API.

Events are queued only when an approved order has buyer consent. Sending is
disabled unless CONVERSION_SENDING_ENABLED=true and the Meta credentials are
in the environment. Every attempt and answer is stored in conversion_events.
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
from app.tiers import get_catalogue
from app.timeutils import iso_local, now_utc

logger = logging.getLogger(__name__)


class ConversionSendError(RuntimeError):
    """A failed HTTP call with a safe, short message for the log."""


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

    tier = get_catalogue().tier(order.tier_code)
    content_id = order.offer_code or tier.code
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
            "content_ids": [content_id],
            "content_type": "product",
            "content_name": tier.name,
        },
    }
    body: dict = {"data": [event]}
    if settings.meta_test_event_code:
        body["test_event_code"] = settings.meta_test_event_code
    return body


def enqueue_conversions(db: Session, order: Order) -> None:
    """Add one queued Meta Purchase for an approved, consented order."""
    if not order.consent:
        return
    exists = db.execute(
        select(ConversionEvent.id).where(
            ConversionEvent.order_id == order.id,
            ConversionEvent.platform == "meta",
        )
    ).scalar_one_or_none()
    if exists is None:
        db.add(
            ConversionEvent(
                order_id=order.id,
                platform="meta",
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


def _truncate(text: str | None, limit: int = 2000) -> str | None:
    return None if text is None else text[:limit]


def _record_failure(event: ConversionEvent, exc: Exception) -> None:
    now = now_utc()
    event.attempts += 1
    event.status = "failed"
    event.error = _truncate(str(exc), 2000)
    event.last_attempt_at = now
    event.updated_at = now


def dispatch_event(db: Session, event: ConversionEvent) -> bool:
    """Try to send one queued/failed Meta event. Returns True when sent."""
    if event.status == "sent":
        return True
    if event.attempts >= settings.conversion_max_attempts:
        return False
    if event.platform != "meta":
        event.status = "skipped"
        event.error = "Only Meta conversions are enabled."
        event.updated_at = now_utc()
        db.commit()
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
    if not settings.meta_capi_enabled:
        event.response = "Sending disabled or Meta credentials missing."
        event.updated_at = now
        db.commit()
        return False

    try:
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
    except Exception as exc:  # noqa: BLE001 - failures are logged, not swallowed
        if not isinstance(exc, ConversionSendError):
            logger.exception("Unexpected conversion error for %s", event.id)
        _record_failure(event, exc)
        db.commit()
        logger.warning(
            "Meta conversion %s for order %s failed (attempt %s): %s",
            event.id, event.order_id, event.attempts, event.error,
        )
        return False

    event.attempts += 1
    event.status = "sent"
    event.last_attempt_at = now
    event.sent_at = now
    event.updated_at = now
    db.commit()
    logger.info("Meta conversion sent for order %s", event.order_id)
    return True


def dispatch_order(order_id: str) -> None:
    """Background task entry point: send queued Meta event(s) of one order."""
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
    """Retry queued/failed Meta events that still have attempts left."""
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
    """Failed Meta conversions and pending orders older than the alert window."""
    failed = list(
        db.execute(
            select(ConversionEvent)
            .where(ConversionEvent.status == "failed")
            .order_by(ConversionEvent.updated_at.desc())
        ).scalars().all()
    )
    retryable = len(
        db.execute(
            select(ConversionEvent).where(
                ConversionEvent.status.in_(("failed", "queued")),
                ConversionEvent.attempts < settings.conversion_max_attempts,
            )
        ).scalars().all()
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
