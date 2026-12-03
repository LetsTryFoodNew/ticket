"""Order rules: seat counting, lazy expiry, creating orders and taking the UTR.

Seats are "held" by orders that are awaiting_payment (not expired), pending or
approved. There is no background job: every time we are about to count seats or
read an order, we first expire the old unpaid orders. This is the "lazy expiry".
"""

from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.ids import new_order_id
from app.models import (
    ORDER_APPROVED,
    ORDER_AWAITING_PAYMENT,
    ORDER_EXPIRED,
    ORDER_PENDING,
    ORDER_REJECTED,
    SEAT_HOLDING_STATUSES,
    TICKET_USED,
    Order,
    Ticket,
)
from app.schemas import AdminOrderRow, OrderCreate, OrderView, PaymentOut, StatsOut, TicketOut
from app.security import ticket_qr_text
from app.services import qr
from app.timeutils import iso_local, now_utc

logger = logging.getLogger(__name__)

MAX_UTR_ATTEMPTS = 5
ORDER_NOT_FOUND = "Order not found."


# --------------------------------------------------------------------------
# seats and expiry
# --------------------------------------------------------------------------


def expire_stale_orders(db: Session) -> int:
    """Mark unpaid orders whose payment window has passed as `expired`.

    Returns how many orders were expired. Safe to call as often as we like.
    """
    result = db.execute(
        update(Order)
        .where(Order.status == ORDER_AWAITING_PAYMENT, Order.expires_at < now_utc())
        .values(status=ORDER_EXPIRED)
    )
    count = result.rowcount or 0
    if count:
        db.commit()
        logger.info("Expired %s unpaid order(s).", count)
    return count


def seats_held(db: Session) -> int:
    """Seats blocked right now (awaiting payment + pending + approved)."""
    total = db.execute(
        select(func.coalesce(func.sum(Order.quantity), 0)).where(
            Order.status.in_(SEAT_HOLDING_STATUSES)
        )
    ).scalar_one()
    return int(total)


def seats_left(db: Session) -> int:
    """Seats a new buyer can still book. Expires old orders first."""
    expire_stale_orders(db)
    return max(0, settings.total_seats - seats_held(db))


# --------------------------------------------------------------------------
# views
# --------------------------------------------------------------------------


def payment_block(order: Order) -> PaymentOut:
    """UPI details for one order (shown only while waiting for payment)."""
    link = qr.upi_link(order.amount, order.id)
    return PaymentOut(upi_id=settings.upi_id, upi_link=link, upi_qr=qr.data_url(link))


def ticket_block(ticket: Ticket | None) -> TicketOut | None:
    """The ticket QR for the buyer (only after the payment is approved)."""
    if ticket is None:
        return None
    return TicketOut(
        ticket_id=ticket.id,
        seats=ticket.seats,
        status=ticket.status,
        qr_png=qr.data_url(ticket_qr_text(ticket.id)),
    )


def order_view(order: Order) -> OrderView:
    """Build the buyer's view of an order. Never includes the UTR or phone."""
    return OrderView(
        order_id=order.id,
        status=order.status,
        name=order.name,
        email=order.email,
        quantity=order.quantity,
        amount=order.amount,
        created_at=iso_local(order.created_at) or "",
        expires_at=iso_local(order.expires_at) or "",
        reject_reason=order.reject_reason,
        payment=payment_block(order) if order.status == ORDER_AWAITING_PAYMENT else None,
        ticket=ticket_block(order.ticket) if order.status == ORDER_APPROVED else None,
    )


# --------------------------------------------------------------------------
# create
# --------------------------------------------------------------------------


def create_order(db: Session, data: OrderCreate) -> Order:
    """Make a new order in `awaiting_payment` and hold the seats.

    The amount is worked out here (quantity x price). Anything the browser
    sent about money is ignored.
    """
    left = seats_left(db)
    if left <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Sorry, all tickets are sold out.",
        )
    if data.quantity > left:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only {left} seats left.",
        )

    created = now_utc()
    amount = data.quantity * settings.ticket_price

    # Retry in the very unlikely case two random IDs clash.
    for _ in range(5):
        order = Order(
            id=new_order_id(),
            name=data.name,
            email=str(data.email),
            phone=data.phone,
            quantity=data.quantity,
            amount=amount,
            status=ORDER_AWAITING_PAYMENT,
            utr_attempts=0,
            created_at=created,
            expires_at=created + timedelta(minutes=settings.payment_window_minutes),
        )
        db.add(order)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        db.refresh(order)
        logger.info("Order %s created: %s seat(s), Rs.%s", order.id, order.quantity, order.amount)
        return order

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Could not create your order. Please try again.",
    )


# --------------------------------------------------------------------------
# read one order (buyer side)
# --------------------------------------------------------------------------


def get_order_for_buyer(db: Session, order_id: str, phone: str) -> Order:
    """Find an order by ID *and* the phone number used to book it.

    A wrong phone gives the same 404 as a wrong order ID, so nobody can use
    this endpoint to find out which order IDs exist.
    """
    expire_stale_orders(db)
    cleaned_phone = "".join(ch for ch in (phone or "") if ch.isdigit())[-10:]
    order = db.execute(
        select(Order).where(Order.id == (order_id or "").strip().upper())
    ).scalar_one_or_none()
    if order is None or not cleaned_phone or order.phone != cleaned_phone:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ORDER_NOT_FOUND)
    return order


# --------------------------------------------------------------------------
# UTR
# --------------------------------------------------------------------------

_BUSY_STATUS_MESSAGES = {
    ORDER_PENDING: "We already have your UTR. We are checking your payment.",
    ORDER_APPROVED: "This order is already approved. Please check your email for the ticket.",
    ORDER_REJECTED: "This order was rejected. Please place a new order.",
}


def submit_utr(db: Session, order: Order, utr: str) -> Order:
    """Buyer says "I paid, here is my 12-digit UTR" -> order becomes `pending`."""
    if order.status == ORDER_EXPIRED:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This order has expired. Please place a new order.",
        )
    if order.status != ORDER_AWAITING_PAYMENT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_BUSY_STATUS_MESSAGES.get(order.status, "This order cannot be paid now."),
        )
    if order.utr_attempts >= MAX_UTR_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                "Too many tries. Please contact "
                f"{settings.support_contact} with your payment details."
            ),
        )

    # Count the try first, and commit it on its own, so a failed try still
    # counts even though the next step rolls back.
    order.utr_attempts += 1
    db.commit()

    already_used = db.execute(
        select(Order.id).where(Order.utr == utr, Order.id != order.id)
    ).scalar_one_or_none()
    if already_used is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This UTR is already used for another order.",
        )

    order.utr = utr
    order.status = ORDER_PENDING
    order.utr_submitted_at = now_utc()
    try:
        db.commit()
    except IntegrityError:
        # Two buyers sent the same UTR at the same moment; the UNIQUE index won.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This UTR is already used for another order.",
        ) from None

    db.refresh(order)
    logger.info("Order %s moved to pending (UTR received).", order.id)
    return order


# --------------------------------------------------------------------------
# operations side: list and stats
# --------------------------------------------------------------------------


def admin_row(order: Order) -> AdminOrderRow:
    """One row for the operations table (staff may see phone and UTR)."""
    ticket = order.ticket
    return AdminOrderRow(
        order_id=order.id,
        status=order.status,
        name=order.name,
        email=order.email,
        phone=order.phone,
        quantity=order.quantity,
        amount=order.amount,
        utr=order.utr,
        utr_attempts=order.utr_attempts,
        reject_reason=order.reject_reason,
        decided_by=order.decided_by,
        created_at=iso_local(order.created_at) or "",
        expires_at=iso_local(order.expires_at) or "",
        utr_submitted_at=iso_local(order.utr_submitted_at),
        decided_at=iso_local(order.decided_at),
        ticket_id=ticket.id if ticket else None,
        ticket_status=ticket.status if ticket else None,
        qr_text=ticket_qr_text(ticket.id) if ticket else None,
        checked_in_at=iso_local(ticket.used_at) if ticket and ticket.used_at else None,
    )


def list_orders(db: Session, status_filter: str | None = None, q: str | None = None) -> list[Order]:
    """Orders for the operations dashboard.

    Pending orders come oldest first (first come, first served).
    Every other list comes newest first.
    """
    expire_stale_orders(db)

    query = select(Order).options(joinedload(Order.ticket))
    wanted = (status_filter or "").strip().lower()
    if wanted and wanted != "all":
        query = query.where(Order.status == wanted)

    search = (q or "").strip()
    if search:
        like = f"%{search}%"
        query = query.where(
            or_(
                Order.id.ilike(like),
                Order.name.ilike(like),
                Order.phone.ilike(like),
                Order.email.ilike(like),
                Order.utr.ilike(like),
            )
        )

    if wanted == ORDER_PENDING:
        query = query.order_by(Order.utr_submitted_at.asc(), Order.created_at.asc())
    else:
        query = query.order_by(Order.created_at.desc())

    return list(db.execute(query).unique().scalars().all())


def stats(db: Session) -> StatsOut:
    """Numbers for the cards at the top of the operations page."""
    expire_stale_orders(db)

    def seats_with_status(*statuses: str) -> int:
        total = db.execute(
            select(func.coalesce(func.sum(Order.quantity), 0)).where(Order.status.in_(statuses))
        ).scalar_one()
        return int(total)

    sold = seats_with_status(ORDER_APPROVED)
    held = seats_with_status(ORDER_AWAITING_PAYMENT, ORDER_PENDING)
    pending_orders = int(
        db.execute(
            select(func.count()).select_from(Order).where(Order.status == ORDER_PENDING)
        ).scalar_one()
    )
    revenue = int(
        db.execute(
            select(func.coalesce(func.sum(Order.amount), 0)).where(Order.status == ORDER_APPROVED)
        ).scalar_one()
    )
    checked_in = int(
        db.execute(
            select(func.coalesce(func.sum(Ticket.seats), 0)).where(Ticket.status == TICKET_USED)
        ).scalar_one()
    )

    return StatsOut(
        total_seats=settings.total_seats,
        sold_seats=sold,
        held_seats=held,
        seats_left=max(0, settings.total_seats - sold - held),
        pending_orders=pending_orders,
        revenue=revenue,
        checked_in_seats=checked_in,
    )
