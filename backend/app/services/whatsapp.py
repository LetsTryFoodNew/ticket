"""Sending the ticket on WhatsApp (Meta Cloud API).

Switched off unless WHATSAPP_PHONE_NUMBER_ID and WHATSAPP_ACCESS_TOKEN are
set in .env, so nothing changes until you are ready.

Two ways to send, chosen by WHATSAPP_TEMPLATE_NAME:

  * empty  -> a normal image message. WhatsApp only allows this within 24
              hours of the buyer messaging you. Good for testing.
  * set    -> an approved template with the QR as the image header. This is
              what you need for real buyers, who never message you first.

Every send is written to the same table as the emails, with kind
`whatsapp_ticket`, so the operations page shows what happened.
"""

from __future__ import annotations

import logging

import httpx
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Email, Order, Ticket
from app.money import rupees
from app.security import ticket_qr_text
from app.services import qr
from app.tiers import get_catalogue
from app.timeutils import pretty_datetime

logger = logging.getLogger(__name__)

KIND_WHATSAPP_TICKET = "whatsapp_ticket"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"
TIMEOUT_SECONDS = 30


class WhatsAppError(RuntimeError):
    """Meta refused the upload or the message."""


def _base_url() -> str:
    return (
        f"{settings.whatsapp_api_base.rstrip('/')}/{settings.whatsapp_api_version}"
        f"/{settings.whatsapp_phone_number_id}"
    )


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.whatsapp_access_token}"}


def to_wa_number(phone: str) -> str:
    """10-digit Indian number -> 919876543210 (no +, no spaces)."""
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if len(digits) > 10:
        digits = digits[-10:]
    return f"{settings.whatsapp_country_code}{digits}"


def _explain(response: httpx.Response) -> str:
    """Meta's error in one line."""
    try:
        error = response.json().get("error", {})
    except ValueError:
        return f"HTTP {response.status_code}: {response.text[:200]}"
    parts = [str(error.get("message", "")).strip()]
    details = (error.get("error_data") or {}).get("details")
    if details:
        parts.append(str(details))
    code = error.get("code")
    return f"[{code}] {' - '.join(p for p in parts if p)}" if code else " - ".join(parts)


def upload_ticket_image(client: httpx.Client, png: bytes, filename: str) -> str:
    """Send the PNG to Meta and get a media id back.

    The image is uploaded, not linked, so the ticket never needs a public URL.
    """
    response = client.post(
        f"{_base_url()}/media",
        headers=_headers(),
        data={"messaging_product": "whatsapp", "type": "image/png"},
        files={"file": (filename, png, "image/png")},
    )
    if response.status_code >= 400:
        raise WhatsAppError(f"Image upload failed: {_explain(response)}")
    media_id = response.json().get("id")
    if not media_id:
        raise WhatsAppError("Image upload gave no media id.")
    return media_id


def build_payload(order: Order, ticket: Ticket, media_id: str) -> dict:
    """The JSON for /messages, template or plain image."""
    to_number = to_wa_number(order.phone)
    when = pretty_datetime(settings.event_date)

    if not settings.whatsapp_template_name:
        # Free-form: only allowed inside the 24-hour window. Used for testing.
        return {
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "image",
            "image": {"id": media_id, "caption": caption(order, ticket)},
        }

    return {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "template",
        "template": {
            "name": settings.whatsapp_template_name,
            "language": {"code": settings.whatsapp_template_lang},
            "components": [
                {
                    "type": "header",
                    "parameters": [{"type": "image", "image": {"id": media_id}}],
                },
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": order.name},
                        {"type": "text", "text": rupees(order.amount)},
                        {"type": "text", "text": ticket.id},
                        {"type": "text", "text": str(ticket.seats)},
                        {"type": "text", "text": when},
                        {"type": "text", "text": settings.event_venue},
                    ],
                },
            ],
        },
    }


def caption(order: Order, ticket: Ticket) -> str:
    """The words that go with the QR picture."""
    return (
        f"Hello {order.name}, your payment of {rupees(order.amount)} is confirmed.\n\n"
        f"Ticket ID: {ticket.id}\n"
        f"Seats: {ticket.seats}\n"
        f"{pretty_datetime(settings.event_date)}\n"
        f"{settings.event_venue}\n\n"
        "Show this QR code at the gate. It works only once, so please do not share it."
    )


def send_message(client: httpx.Client, payload: dict) -> tuple[str, str]:
    """Send one message. Returns (message id, message status).

    A 200 from Meta only means the message was taken, not that it will
    arrive. `message_status` says which: "accepted" is the good one.
    """
    response = client.post(f"{_base_url()}/messages", headers=_headers(), json=payload)
    if response.status_code >= 400:
        raise WhatsAppError(f"Message failed: {_explain(response)}")
    messages = response.json().get("messages") or [{}]
    return str(messages[0].get("id", "")), str(messages[0].get("message_status", "accepted"))


def account_health(client: httpx.Client) -> tuple[bool, list[str]]:
    """Ask Meta whether this account is allowed to start conversations.

    Meta answers 200 to a send even when the account is blocked, and quietly
    drops the message, so this has to be asked separately.
    """
    response = client.get(
        f"{_base_url()}",
        headers=_headers(),
        params={"fields": "health_status"},
    )
    if response.status_code >= 400:
        return True, []   # cannot tell; do not stand in the way of sending

    health = response.json().get("health_status") or {}
    problems: list[str] = []
    for entity in health.get("entities", []):
        if entity.get("can_send_message") == "BLOCKED":
            for error in entity.get("errors", []):
                problems.append(
                    f"[{error.get('error_code')}] {entity.get('entity_type')}: "
                    f"{error.get('error_description')} -> {error.get('possible_solution')}"
                )
    return not problems, problems


def _record(db: Session, order: Order, to_number: str, status: str, note: str | None) -> None:
    db.add(
        Email(
            order_id=order.id,
            to_address=to_number,
            subject=f"WhatsApp ticket for {order.id}",
            kind=KIND_WHATSAPP_TICKET,
            html_preview=f"<pre>{note or ''}</pre>",
            status=status,
            error=None if status == STATUS_SENT else (note or "")[:500],
        )
    )
    db.commit()


def send_ticket(db: Session, order: Order, ticket: Ticket) -> bool:
    """Put the ticket QR on the buyer's WhatsApp. Never raises."""
    if not settings.whatsapp_enabled:
        return False

    to_number = to_wa_number(order.phone)
    png = qr.ticket_png(
        ticket_qr_text(ticket.id),
        ticket.id,
        ticket.seats,
        tier_name=get_catalogue().tier(order.tier_code).name,
        coupon_value=get_catalogue().coupon_value(order.food_coupon or 0),
    )

    try:
        with httpx.Client(timeout=TIMEOUT_SECONDS) as client:
            media_id = upload_ticket_image(client, png, f"ticket-{ticket.id}.png")
            message_id, message_status = send_message(
                client, build_payload(order, ticket, media_id)
            )
    except Exception as error:  # noqa: BLE001 - a failed message must not break anything
        reason = str(error)
        logger.error("WhatsApp ticket for %s failed: %s", order.id, reason)
        _record(db, order, to_number, STATUS_FAILED, reason)
        return False

    if message_status != "accepted":
        # Meta took the message but will not deliver it yet. The operator has
        # to know, or they will think the buyer has their ticket.
        reason = (
            f"WhatsApp did not accept the message for delivery (status: {message_status}). "
            f"Run 'python -m app.check_whatsapp {to_number}' to see why. "
            f"Message id: {message_id}"
        )
        logger.error("WhatsApp ticket for %s held: %s", order.id, message_status)
        _record(db, order, to_number, STATUS_FAILED, reason)
        return False

    logger.info("WhatsApp ticket for %s sent to %s (%s)", order.id, to_number, message_id)
    _record(db, order, to_number, STATUS_SENT, f"message id: {message_id}\n\n{caption(order, ticket)}")
    return True


def send_ticket_whatsapp(order_id: str) -> None:
    """Background entry point, with its own database session."""
    from sqlalchemy import select

    from app.db import SessionLocal

    if not settings.whatsapp_enabled:
        return

    db = SessionLocal()
    try:
        order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
        ticket = db.execute(select(Ticket).where(Ticket.order_id == order_id)).scalar_one_or_none()
        if order is None or ticket is None:
            return
        send_ticket(db, order, ticket)
    except Exception:  # noqa: BLE001
        logger.exception("WhatsApp background task failed for %s", order_id)
    finally:
        db.close()
