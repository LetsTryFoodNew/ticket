"""Approving and rejecting payments, and making tickets.

Everything that means "this order is paid" goes through `approve_order`.
If a real payment gateway is added later, its webhook calls this same
function, so the ticket rules stay in one place.
"""

from __future__ import annotations

import logging
import re

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ids import new_ticket_id
from app.models import (
    ORDER_APPROVED,
    ORDER_AWAITING_PAYMENT,
    ORDER_EXPIRED,
    ORDER_PENDING,
    ORDER_REJECTED,
    TICKET_CANCELLED,
    TICKET_UNUSED,
    TICKET_USED,
    Order,
    ScanLog,
    Ticket,
)
from app.schemas import ScanOut
from app.security import parse_ticket_qr
from app.services.conversions import enqueue_conversions
from app.services.orders import UTR_TAKEN_MESSAGE, expire_stale_orders, seats_left
from app.tiers import get_catalogue
from app.timeutils import iso_local, now_utc, pretty_time

logger = logging.getLogger(__name__)

ORDER_NOT_FOUND = "Order not found."

_WRONG_STATUS_FOR_DECISION = {
    ORDER_AWAITING_PAYMENT: "This order has no UTR yet. The buyer has not said they paid.",
    ORDER_APPROVED: "This order is already approved.",
    ORDER_REJECTED: "This order is already rejected.",
}


def _decision_conflict(db: Session, order_id: str) -> HTTPException:
    """Work out why the atomic update changed no rows."""
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if order is None:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ORDER_NOT_FOUND)
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=_WRONG_STATUS_FOR_DECISION.get(
            order.status, "This order cannot be decided now."
        ),
    )


def approve_order(
    db: Session, order_id: str, by: str, utr: str
) -> tuple[Order, Ticket]:
    """Operator saw the money in the bank app: make the ticket.

    The status change is ONE conditional UPDATE, and the ticket row is
    inserted in the same transaction. So two operators clicking Approve at the
    same moment can never make two tickets: the second UPDATE matches no row
    and gets a 409. A pending order, or an expired order that still has enough
    seats in its ticket type, can be approved. The 12-digit bank reference is
    required and stays UNIQUE across all orders.
    """
    expire_stale_orders(db)
    order_id = (order_id or "").strip().upper()
    utr = re.sub(r"\s", "", utr or "")
    if not re.fullmatch(r"\d{12}", utr):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The UPI reference number must be exactly 12 digits.",
        )

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ORDER_NOT_FOUND)
    if order.status not in (ORDER_PENDING, ORDER_EXPIRED):
        raise _decision_conflict(db, order_id)

    used = db.execute(
        select(Order.id).where(Order.utr == utr, Order.id != order_id)
    ).scalar_one_or_none()
    if used is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=UTR_TAKEN_MESSAGE)

    # Expired orders freed their seats. Approving one is allowed only when its
    # ticket type still has enough free seats, so a late payment cannot
    # oversell the show.
    if order.status == ORDER_EXPIRED:
        available = seats_left(db, order.tier_code)
        if available < order.quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Only {available} seat(s) left in this ticket type. "
                    "This expired order cannot be approved."
                ),
            )

    decided = now_utc()
    try:
        result = db.execute(
            update(Order)
            .where(
                Order.id == order_id,
                Order.status.in_((ORDER_PENDING, ORDER_EXPIRED)),
            )
            .values(
                status=ORDER_APPROVED,
                utr=utr,
                decided_by=by,
                decided_at=decided,
            )
        )
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=UTR_TAKEN_MESSAGE) from None
    if (result.rowcount or 0) == 0:
        db.rollback()
        raise _decision_conflict(db, order_id)

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one()

    ticket: Ticket | None = None
    for _ in range(5):
        candidate = Ticket(
            id=new_ticket_id(),
            order_id=order.id,
            seats=order.quantity,
            status=TICKET_UNUSED,
            created_at=decided,
        )
        db.add(candidate)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            # UNIQUE(order_id) hit -> a ticket already exists for this order.
            existing = db.execute(
                select(Ticket).where(Ticket.order_id == order_id)
            ).scalar_one_or_none()
            if existing is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This order is already approved.",
                ) from None
            continue  # two random ticket IDs clashed; try another one
        ticket = candidate
        break

    if ticket is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not make the ticket. Please try again.",
        )

    enqueue_conversions(db, order)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=UTR_TAKEN_MESSAGE) from None

    db.refresh(order)
    db.refresh(ticket)
    logger.info(
        "Order %s approved by %s -> ticket %s (%s seat(s))",
        order.id,
        by,
        ticket.id,
        ticket.seats,
    )
    return order, ticket


def reject_order(db: Session, order_id: str, reason: str, by: str) -> Order:
    """Operator could not find the payment: close the order and free the seats."""
    expire_stale_orders(db)
    order_id = (order_id or "").strip().upper()

    result = db.execute(
        update(Order)
        .where(Order.id == order_id, Order.status == ORDER_PENDING)
        .values(
            status=ORDER_REJECTED,
            reject_reason=reason,
            decided_by=by,
            decided_at=now_utc(),
        )
    )
    if (result.rowcount or 0) == 0:
        db.rollback()
        raise _decision_conflict(db, order_id)

    db.commit()
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one()
    logger.info("Order %s rejected by %s (%s)", order.id, by, reason)
    return order


# --------------------------------------------------------------------------
# the gate
# --------------------------------------------------------------------------

RESULT_VALID = "VALID"
RESULT_ALREADY_USED = "ALREADY_USED"
RESULT_FAKE = "FAKE"
RESULT_CANCELLED = "CANCELLED"

FAKE_MESSAGE = "Fake or unknown ticket. Do not allow."


def _log_scan(db: Session, raw_text: str, result: str, by: str, ticket_id: str | None) -> None:
    """Every scan is written down - good, bad and fake (section 7, rule 11)."""
    db.add(
        ScanLog(
            raw_text=(raw_text or "")[:200],
            ticket_id=ticket_id,
            result=result,
            scanned_by=by,
            created_at=now_utc(),
        )
    )
    db.commit()


def scan_ticket(db: Session, qr_text: str, by: str) -> ScanOut:
    """Check a scanned QR and, if it is good, use up the ticket.

    Order of checks: bad format -> FAKE, wrong signature -> FAKE,
    unknown ticket -> FAKE, then ONE conditional UPDATE.

    The update is what makes a ticket one-time:
        UPDATE tickets SET status='used' ... WHERE id=? AND status='unused'
    If two gates scan the same QR at the same moment, only one UPDATE can
    match the row, so only one person gets in.
    """
    raw = (qr_text or "").strip()

    ticket_id = parse_ticket_qr(raw)
    if ticket_id is None:
        _log_scan(db, raw, RESULT_FAKE, by, None)
        return ScanOut(result=RESULT_FAKE, message=FAKE_MESSAGE)

    ticket = db.execute(select(Ticket).where(Ticket.id == ticket_id)).scalar_one_or_none()
    if ticket is None:
        # Correctly signed but no such ticket: the secret is fine, the ID is not.
        _log_scan(db, raw, RESULT_FAKE, by, None)
        return ScanOut(result=RESULT_FAKE, message=FAKE_MESSAGE)

    used_at = now_utc()
    result = db.execute(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.status == TICKET_UNUSED)
        .values(status=TICKET_USED, used_at=used_at, scanned_by=by)
    )

    if (result.rowcount or 0) == 1:
        db.commit()
        db.refresh(ticket)
        order = db.execute(select(Order).where(Order.id == ticket.order_id)).scalar_one()
        _log_scan(db, raw, RESULT_VALID, by, ticket.id)
        logger.info("Ticket %s used at the gate by %s", ticket.id, by)
        tier = get_catalogue().tier(order.tier_code)
        return ScanOut(
            result=RESULT_VALID,
            message="Valid ticket. Let them in.",
            ticket_id=ticket.id,
            name=order.name,
            seats=ticket.seats,
            tier_name=tier.name,
            food_coupon=order.food_coupon or 0,
            coupon_value=get_catalogue().coupon_value(order.food_coupon or 0),
            used_at=iso_local(used_at),
            scanned_by=by,
        )

    # Nothing changed: the ticket was not `unused`. Find out why.
    db.rollback()
    db.refresh(ticket)

    if ticket.status == TICKET_CANCELLED:
        _log_scan(db, raw, RESULT_CANCELLED, by, ticket.id)
        return ScanOut(
            result=RESULT_CANCELLED,
            message="This ticket was cancelled.",
            ticket_id=ticket.id,
        )

    when = pretty_time(ticket.used_at) if ticket.used_at else "earlier"
    _log_scan(db, raw, RESULT_ALREADY_USED, by, ticket.id)
    return ScanOut(
        result=RESULT_ALREADY_USED,
        message=f"Already used at {when} (by {ticket.scanned_by or 'staff'}).",
        ticket_id=ticket.id,
        used_at=iso_local(ticket.used_at),
        scanned_by=ticket.scanned_by,
    )


def cancel_ticket(db: Session, ticket_id: str, reason: str, by: str) -> Ticket:
    """Stop a ticket from working (for example after a refund).

    A ticket that is already used cannot be cancelled - that person is inside.
    """
    ticket_id = (ticket_id or "").strip().upper()
    ticket = db.execute(select(Ticket).where(Ticket.id == ticket_id)).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    result = db.execute(
        update(Ticket)
        .where(Ticket.id == ticket_id, Ticket.status == TICKET_UNUSED)
        .values(status=TICKET_CANCELLED, cancel_reason=reason)
    )
    if (result.rowcount or 0) == 0:
        db.rollback()
        db.refresh(ticket)
        if ticket.status == TICKET_USED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This ticket is already used. The person is inside.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This ticket is already cancelled."
        )

    db.commit()
    db.refresh(ticket)
    logger.info("Ticket %s cancelled by %s (%s)", ticket.id, by, reason)
    return ticket
