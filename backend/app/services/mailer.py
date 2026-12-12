"""Building, saving and sending emails.

Two modes (EMAIL_MODE in .env):
  * outbox - nothing leaves the machine. The email is only saved in the
             `emails` table and shown on the operations "Emails" page.
  * smtp   - the email is really sent with STARTTLS, and the result
             (sent / failed) is saved in the same table.

Every email is saved in BOTH modes, so there is always a record of what we
told the buyer.

In the stored preview the QR is a `data:` URL so the browser can show it.
In the real email the QR is attached and shown with `cid:`, because Gmail
and most mail apps block `data:` images.
"""

from __future__ import annotations

import logging
import smtplib
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path
from string import Template

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal
from app.models import Order, Ticket
from app.money import rupees
from app.security import ticket_qr_text
from app.services import qr
from app.tiers import get_catalogue
from app.timeutils import pretty_datetime

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "email_templates"

KIND_ORDER_RECEIVED = "order_received"
KIND_TICKET = "ticket"
KIND_REJECTED = "rejected"

STATUS_SAVED = "saved"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"

QR_CID = "ticketqr"


@dataclass
class BuiltEmail:
    """One ready email, before it is saved or sent."""

    kind: str
    to_address: str | None   # None when the buyer gave no email address
    subject: str
    text: str
    html_preview: str                     # QR as data: URL (for the ops page)
    html_send: str                        # QR as cid: (for real mail apps)
    attachment: bytes | None = None
    attachment_name: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


def _render(template_name: str, **values: str) -> str:
    text = (TEMPLATE_DIR / template_name).read_text(encoding="utf-8")
    return Template(text).safe_substitute(**values)


def _my_ticket_link(order: Order) -> str:
    return f"{settings.frontend_url.rstrip('/')}/ticket/{order.id}"


# --------------------------------------------------------------------------
# the three emails
# --------------------------------------------------------------------------


def build_order_received(order: Order) -> BuiltEmail:
    discount = order.discount or 0
    discount_row = (
        '                  <tr>'
        '<td style="font-size:14px;color:#71717a;padding:3px 0;">'
        f"Coupon {order.coupon_code}</td>"
        '<td style="font-size:15px;color:#16a34a;text-align:right;padding:3px 0;">'
        f"- {rupees(discount)}</td></tr>"
        if discount
        else ""
    )
    # The buyer is not asked for a reference number any more, so the row is
    # only there when an operator has noted one.
    utr_row = (
        '                  <tr>'
        '<td style="font-size:14px;color:#71717a;padding:3px 0;">Reference</td>'
        '<td style="font-size:15px;font-family:monospace;text-align:right;padding:3px 0;">'
        f"{order.utr}</td></tr>"
        if order.utr
        else ""
    )
    values = {
        "event_name": settings.event_name,
        "order_id": order.id,
        "name": order.name,
        "quantity": str(order.quantity),
        "discount_row": discount_row,
        "amount_text": rupees(order.amount),
        "utr_row": utr_row,
        "ticket_link": _my_ticket_link(order),
        "support_contact": settings.support_contact,
    }
    html = _render("order_received.html", **values)
    saved_line = (
        f"Coupon {order.coupon_code} saved you {rupees(discount)}.\n" if discount else ""
    )
    text = (
        f"Hello {order.name},\n\n"
        f"We got your order {order.id} for {order.quantity} ticket(s), "
        f"{rupees(order.amount)}.\n"
        f"{saved_line}"
        "We will check your payment and send your ticket within a few hours.\n"
        "We find it by your name, your phone number and the amount, so there is "
        "nothing else for you to do.\n\n"
        f"See your order: {_my_ticket_link(order)}\n"
        f"Questions? Write to {settings.support_contact}.\n"
    )
    return BuiltEmail(
        kind=KIND_ORDER_RECEIVED,
        to_address=order.email,
        subject=f"We got your order {order.id}",
        text=text,
        html_preview=html,
        html_send=html,
    )


def build_ticket(order: Order, ticket: Ticket) -> BuiltEmail:
    qr_text = ticket_qr_text(ticket.id)
    date_text = pretty_datetime(settings.event_date)
    tier = get_catalogue().tier(order.tier_code)
    # What the stall honours, which is the rupees paid plus the bonus.
    coupon = get_catalogue().coupon_value(order.food_coupon or 0)
    tier_line = tier.name if len(get_catalogue().tiers) > 1 else ""
    coupon_html = (
        '<p style="margin:4px 0 0;font-size:15px;">'
        f"Benefit coupon: Rs {coupon:,} to spend at the food stalls.</p>"
        if coupon
        else ""
    )
    values = {
        "tier_line": tier_line,
        "coupon_line": coupon_html,
        "event_name": settings.event_name,
        "event_date_text": date_text,
        "venue": settings.event_venue,
        "order_id": order.id,
        "name": order.name,
        "ticket_id": ticket.id,
        "seats": str(ticket.seats),
        "ticket_link": _my_ticket_link(order),
        "support_contact": settings.support_contact,
    }
    html_preview = _render("ticket.html", qr_src=qr.data_url(qr_text), **values)
    html_send = _render("ticket.html", qr_src=f"cid:{QR_CID}", **values)
    text = (
        f"Hello {order.name},\n\n"
        f"Your payment is confirmed. Here is your ticket for {settings.event_name}.\n\n"
        f"Ticket ID: {ticket.id}\n"
        + (f"Ticket type: {tier.name}\n" if tier_line else "")
        + f"Seats: {ticket.seats}\n"
        + (f"Benefit coupon: Rs {coupon:,}\n" if coupon else "")
        + f"When: {date_text}\n"
        f"Where: {settings.event_venue}\n\n"
        "The QR code is attached to this email. Show it at the gate.\n"
        "It works only once, so please do not share it.\n\n"
        f"Open your ticket: {_my_ticket_link(order)}\n"
    )
    return BuiltEmail(
        kind=KIND_TICKET,
        to_address=order.email,
        subject=f"Your ticket for {settings.event_name} - {date_text}",
        text=text,
        html_preview=html_preview,
        html_send=html_send,
        attachment=qr.ticket_png(
            qr_text, ticket.id, ticket.seats, tier_name=tier_line or None, coupon_value=coupon
        ),
        attachment_name=f"ticket-{ticket.id}.png",
    )


def build_rejected(order: Order) -> BuiltEmail:
    values = {
        "event_name": settings.event_name,
        "order_id": order.id,
        "name": order.name,
        "amount_text": rupees(order.amount),
        "reason": order.reject_reason or "We could not find this payment.",
        "support_contact": settings.support_contact,
    }
    html = _render("rejected.html", **values)
    text = (
        f"Hello {order.name},\n\n"
        f"We could not find your payment for order {order.id} ({rupees(order.amount)}). "
        "No ticket was made.\n"
        f"Reason: {order.reject_reason}\n\n"
        f"If you did pay, write to {settings.support_contact} with the date, the "
        f"amount and the UPI app you paid from "
        "and we will check again.\n"
    )
    return BuiltEmail(
        kind=KIND_REJECTED,
        to_address=order.email,
        subject=f"Payment not found for order {order.id}",
        text=text,
        html_preview=html,
        html_send=html,
    )


# --------------------------------------------------------------------------
# saving and sending
# --------------------------------------------------------------------------


def _as_message(built: BuiltEmail) -> EmailMessage:
    """multipart/alternative: plain text + HTML, with the QR inline and attached."""
    message = EmailMessage()
    message["Subject"] = built.subject
    message["From"] = settings.email_from
    message["To"] = built.to_address
    message.set_content(built.text)
    message.add_alternative(built.html_send, subtype="html")

    if built.attachment:
        html_part = message.get_payload()[-1]
        html_part.add_related(
            built.attachment, maintype="image", subtype="png", cid=f"<{QR_CID}>"
        )
        message.add_attachment(
            built.attachment,
            maintype="image",
            subtype="png",
            filename=built.attachment_name or "ticket.png",
        )
    return message


def _send_over_smtp(built: BuiltEmail) -> None:
    """Really send the email. Raises if anything goes wrong."""
    message = _as_message(built)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
        server.starttls()
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(message)


def record_and_send(db: Session, order_id: str, built: BuiltEmail) -> None:
    """Save the email, then send it if EMAIL_MODE is `smtp`.

    The row is saved first, so even a crash while sending leaves a record.

    An order may have no email address: giving one is optional, and that
    buyer reads the ticket on the My ticket page instead. There is nothing to
    send and nobody to send it to, so stop before writing a row with no
    recipient.
    """
    from app.models import Email  # local import keeps the import graph simple

    if not built.to_address:
        logger.info(
            "Order %s has no email address - no %s email to send.", order_id, built.kind
        )
        return

    row = Email(
        order_id=order_id,
        to_address=built.to_address,
        subject=built.subject,
        kind=built.kind,
        html_preview=built.html_preview,
        status=STATUS_SAVED,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    if settings.email_mode != "smtp":
        logger.info("Email saved to outbox: %s for %s", built.kind, order_id)
        return

    try:
        _send_over_smtp(built)
    except Exception as error:  # noqa: BLE001 - any failure must be recorded, not crash
        row.status = STATUS_FAILED
        row.error = f"{type(error).__name__}: {error}"[:500]
        db.commit()
        logger.error("Email %s for %s failed: %s", built.kind, order_id, error)
        return

    row.status = STATUS_SENT
    db.commit()
    logger.info("Email sent: %s for %s to %s", built.kind, order_id, built.to_address)


# --------------------------------------------------------------------------
# background entry points (used with FastAPI BackgroundTasks)
# --------------------------------------------------------------------------


def _with_session(work) -> None:
    """Background tasks run after the response, so they need their own session."""
    db = SessionLocal()
    try:
        work(db)
    except Exception:  # noqa: BLE001 - a failed email must never kill the worker
        logger.exception("Background email task failed")
    finally:
        db.close()


def send_order_received_email(order_id: str) -> None:
    def work(db: Session) -> None:
        order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
        if order is None:
            return
        record_and_send(db, order_id, build_order_received(order))

    _with_session(work)


def send_ticket_email(order_id: str) -> None:
    def work(db: Session) -> None:
        order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
        if order is None:
            return
        ticket = db.execute(
            select(Ticket).where(Ticket.order_id == order_id)
        ).scalar_one_or_none()
        if ticket is None:
            logger.warning("No ticket for order %s, cannot send the ticket email.", order_id)
            return
        record_and_send(db, order_id, build_ticket(order, ticket))

    _with_session(work)


def send_rejected_email(order_id: str) -> None:
    def work(db: Session) -> None:
        order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
        if order is None:
            return
        record_and_send(db, order_id, build_rejected(order))

    _with_session(work)
