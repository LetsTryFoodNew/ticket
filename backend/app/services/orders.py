"""Order rules: seat counting, lazy expiry, creating orders and taking the UTR.

Seats are "held" by orders that are awaiting_payment (not expired), pending or
approved. There is no background job: every time we are about to count seats or
read an order, we first expire the old unpaid orders. This is the "lazy expiry".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.ids import new_order_id
from app.models import (
    Coupon,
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
from app.schemas import (
    AdminOrderRow,
    CouponCheckIn,
    CouponCheckOut,
    OrderCreate,
    OrderView,
    PaymentOut,
    StatsOut,
    TicketOut,
    TierStatsOut,
)
from app.tiers import SINGLE_TIER_CODE, Offer, Tier, get_catalogue
from app.security import ticket_qr_text
from app.services import coupons as coupons_service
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


def seats_held(db: Session, tier_code: str | None = None) -> int:
    """Seats blocked right now (awaiting payment + pending + approved).

    With a tier code, only that kind of ticket is counted. Each kind has its
    own block of seats, so selling out Fan Zone must not stop General Entry.
    """
    query = select(func.coalesce(func.sum(Order.quantity), 0)).where(
        Order.status.in_(SEAT_HOLDING_STATUSES)
    )
    if tier_code is not None:
        if tier_code == get_catalogue().tiers[0].code:
            # Orders made before there were ticket types have no code, and
            # they belong to the first (cheapest) type.
            query = query.where(or_(Order.tier_code == tier_code, Order.tier_code.is_(None)))
        else:
            query = query.where(Order.tier_code == tier_code)
    return int(db.execute(query).scalar_one())


def seats_left(db: Session, tier_code: str | None = None) -> int:
    """Seats a new buyer can still book. Expires old orders first."""
    expire_stale_orders(db)
    catalogue = get_catalogue()
    if tier_code is None:
        return sum(
            max(0, tier.seats - seats_held(db, tier.code)) for tier in catalogue.tiers
        )
    tier = catalogue.tier(tier_code)
    return max(0, tier.seats - seats_held(db, tier.code))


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


def tier_of(order: Order) -> Tier:
    """The ticket type of an order (the first type for older orders)."""
    return get_catalogue().tier(order.tier_code)


def offer_of(order: Order) -> Offer | None:
    return get_catalogue().offer(order.offer_code)


def order_view(order: Order) -> OrderView:
    """Build the buyer's view of an order. Never includes the UTR or phone."""
    offer = offer_of(order)
    return OrderView(
        order_id=order.id,
        status=order.status,
        name=order.name,
        email=order.email,
        quantity=order.quantity,
        amount=order.amount,
        tier_code=tier_of(order).code,
        tier_name=tier_of(order).name,
        offer_name=offer.name if offer else None,
        food_coupon=order.food_coupon or 0,
        coupon_value=get_catalogue().coupon_value(order.food_coupon or 0),
        coupon_code=order.coupon_code,
        coupon_name=order.coupon.name if order.coupon else None,
        discount=order.discount or 0,
        full_amount=order.amount + (order.discount or 0),
        created_at=iso_local(order.created_at) or "",
        expires_at=iso_local(order.expires_at) or "",
        reject_reason=order.reject_reason,
        payment=payment_block(order) if order.status == ORDER_AWAITING_PAYMENT else None,
        ticket=ticket_block(order.ticket) if order.status == ORDER_APPROVED else None,
    )


# --------------------------------------------------------------------------
# create
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Priced:
    """Everything about the money for one order, worked out on the server."""

    tier: Tier
    offer: Offer | None
    seats: int
    full_amount: int        # before any discount code
    amount: int             # what the buyer actually pays
    food_coupon: int        # add-on actually charged (0 when not opted in)
    coupon: Coupon | None
    discount: int


def pick_tier_and_offer(
    tier_code: str | None, offer_code: str | None
) -> tuple[Tier, Offer | None]:
    """Turn the codes the browser sent into real catalogue entries."""
    catalogue = get_catalogue()

    if offer_code:
        offer = catalogue.offer(offer_code)
        if offer is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="That offer is not available.",
            )
        return catalogue.tier(offer.tier), offer

    if tier_code and not catalogue.has_tier(tier_code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That ticket type is not available.",
        )
    return catalogue.tier(tier_code), None


def base_price(tier: Tier, offer: Offer | None, quantity: int) -> tuple[int, int, int]:
    """Seats, ticket rupees and the food coupon add-on, before any discount.

    The third number is what the buyer WOULD pay for food coupons if they opt
    in. It is not part of the ticket price: `price_order` only charges it when
    the order asks for it.

    An offer is one fixed bundle, so its price is for the whole thing.
    """
    if offer is not None:
        return offer.seats, offer.price, offer.food_coupon
    return quantity, quantity * tier.price, quantity * tier.food_coupon


def price_order(db: Session, data: OrderCreate) -> Priced:
    """Work out type, offer, seats, amount, food coupon and discount.

    Nothing the browser sends about money is used. The browser picks a ticket
    type or an offer by its code, says whether it wants the food coupon
    add-on, and may name a coupon code; every rupee comes from tiers.json and
    the coupons table.
    """
    tier, offer = pick_tier_and_offer(data.tier, data.offer)
    seats, ticket_amount, addon = base_price(tier, offer, data.quantity)
    # Off unless the buyer asked for it. The amount is the catalogue's.
    addon = addon if data.food_coupon else 0
    full_amount = ticket_amount + addon

    coupon: Coupon | None = None
    discount = 0
    if data.coupon:
        # A code takes money off the tickets, never off the food coupons.
        applied = coupons_service.apply(db, data.coupon, tier, ticket_amount)
        coupon, discount = applied.coupon, applied.discount

    return Priced(
        tier=tier,
        offer=offer,
        seats=seats,
        full_amount=full_amount,
        amount=full_amount - discount,
        food_coupon=addon,
        coupon=coupon,
        discount=discount,
    )


def quote_coupon(db: Session, data: CouponCheckIn) -> CouponCheckOut:
    """What a coupon code is worth on the ticket the buyer is looking at.

    Used by the event page so the buyer sees the saving before paying. It
    does not create or reserve anything, and the percentage still comes from
    the database - this only tells the browser what the server already knows.
    """
    tier, offer = pick_tier_and_offer(data.tier, data.offer)
    _seats, ticket_amount, addon = base_price(tier, offer, data.quantity)
    addon = addon if data.food_coupon else 0
    full_amount = ticket_amount + addon
    applied = coupons_service.apply(db, data.code, tier, ticket_amount)
    return CouponCheckOut(
        code=applied.coupon.code,
        name=applied.coupon.name,
        percent_off=applied.percent_applied,
        capped_from=applied.capped_from,
        amount=full_amount,
        discount=applied.discount,
        final_amount=full_amount - applied.discount,
    )


def create_order(
    db: Session,
    data: OrderCreate,
    *,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> Order:
    """Make a new order in `awaiting_payment` and hold the seats.

    The amount is worked out here from tiers.json. Anything the browser sent
    about money is ignored. Ad identifiers are stored only when the buyer
    explicitly consented; otherwise they are dropped.
    """
    priced = price_order(db, data)
    tier, offer = priced.tier, priced.offer
    quantity, amount, food_coupon = priced.seats, priced.amount, priced.food_coupon

    if quantity > settings.max_tickets_per_order and offer is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"You can buy at most {settings.max_tickets_per_order} tickets at a time.",
        )

    # With one ticket type, naming it in the message is noise ("Entry is sold
    # out"). With several, the buyer must know WHICH one ran out.
    many = len(get_catalogue().tiers) > 1
    left = seats_left(db, tier.code)
    if left <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(f"Sorry, {tier.name} is sold out." if many
                    else "Sorry, all tickets are sold out."),
        )
    if quantity > left:
        seat_word = "seat" if left == 1 else "seats"
        where = f"{tier.name} " if many else ""
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Only {left} {where}{seat_word} left.",
        )

    created = now_utc()
    consented = bool(data.consent)
    fbc = data.fbc if consented else None
    if consented and data.fbclid and not fbc:
        # Meta click ID cookie format: fb.<subdomain>.<capture ms>.<fbclid>.
        fbc = f"fb.1.{int(created.timestamp() * 1000)}.{data.fbclid}"

    # Retry in the very unlikely case two random IDs clash.
    for _ in range(5):
        order = Order(
            id=new_order_id(),
            name=data.name,
            email=str(data.email),
            phone=data.phone,
            quantity=quantity,
            amount=amount,
            tier_code=tier.code,
            offer_code=offer.code if offer else None,
            food_coupon=food_coupon,
            coupon_code=priced.coupon.code if priced.coupon else None,
            discount=priced.discount,
            status=ORDER_AWAITING_PAYMENT,
            utr_attempts=0,
            created_at=created,
            expires_at=created + timedelta(minutes=settings.payment_window_minutes),
            consent=consented,
            gclid=data.gclid if consented else None,
            gbraid=data.gbraid if consented else None,
            wbraid=data.wbraid if consented else None,
            fbclid=data.fbclid if consented else None,
            utm_source=data.utm_source if consented else None,
            utm_medium=data.utm_medium if consented else None,
            utm_campaign=data.utm_campaign if consented else None,
            utm_term=data.utm_term if consented else None,
            utm_content=data.utm_content if consented else None,
            fbp=data.fbp if consented else None,
            fbc=fbc,
            client_ip=(client_ip or None) if consented else None,
            user_agent=((user_agent or "")[:500] or None) if consented else None,
            page_url=data.page_url if consented else None,
        )
        db.add(order)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            continue
        db.refresh(order)
        logger.info(
            "Order %s created: %s x %s%s, Rs.%s%s",
            order.id, order.quantity, tier.code,
            f" ({offer.code})" if offer else "", order.amount,
            f" (coupon {priced.coupon.code}, Rs.{priced.discount} off)" if priced.coupon else "",
        )
        return order

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Could not create your order. Please try again.",
    )


# --------------------------------------------------------------------------
# read one order (buyer side)
# --------------------------------------------------------------------------


def get_order(db: Session, order_id: str) -> Order:
    """Find an order by ID alone. Operations side only - no phone check."""
    order = db.execute(
        select(Order).where(Order.id == (order_id or "").strip().upper())
    ).scalar_one_or_none()
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=ORDER_NOT_FOUND)
    return order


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
# "I have paid"
# --------------------------------------------------------------------------

_BUSY_STATUS_MESSAGES = {
    ORDER_PENDING: "You already told us you paid. We are checking your payment.",
    ORDER_APPROVED: "This order is already approved. Please check your email for the ticket.",
    ORDER_REJECTED: "This order was rejected. Please place a new order.",
}


def mark_as_paid(db: Session, order: Order, utr: str | None = None) -> Order:
    """Buyer says "I have paid" -> the order becomes `pending`.

    The buyer is **not** asked for a reference number. The operator finds the
    payment in the bank app by the buyer's name, phone number and the amount,
    and the order ID travels with the payment as the UPI note.

    `utr` is optional and only ever comes from an operator who can see the
    reference in their own bank app. When one is given it still has to be
    unique, because the same reference on two orders means one payment is
    being claimed twice.
    """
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

    if utr is not None:
        _check_utr_is_free(db, utr, order.id)

    order.utr = utr
    order.status = ORDER_PENDING
    order.utr_submitted_at = now_utc()
    try:
        db.commit()
    except IntegrityError:
        # Two orders sent the same reference at the same moment; UNIQUE won.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=UTR_TAKEN_MESSAGE,
        ) from None

    db.refresh(order)
    logger.info(
        "Order %s moved to pending (buyer says they paid%s).",
        order.id,
        " - reference given" if utr else "",
    )
    return order


# Kept under the old name so older callers keep working.
submit_utr = mark_as_paid


UTR_TAKEN_MESSAGE = "This UPI reference number is already used for another order."


def _check_utr_is_free(db: Session, utr: str, order_id: str) -> None:
    """Refuse a reference number that is already on a different order."""
    already_used = db.execute(
        select(Order.id).where(Order.utr == utr, Order.id != order_id)
    ).scalar_one_or_none()
    if already_used is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=UTR_TAKEN_MESSAGE,
        )


def record_reference(db: Session, order: Order, utr: str) -> Order:
    """Note the bank reference an operator can see, on an order being approved.

    The buyer never types this. It is the operator copying what their own bank
    app shows, so the payment can be traced later.
    """
    if order.utr == utr:
        return order
    _check_utr_is_free(db, utr, order.id)
    order.utr = utr
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=UTR_TAKEN_MESSAGE
        ) from None
    db.refresh(order)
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
        tier_code=tier_of(order).code,
        tier_name=tier_of(order).name,
        offer_name=(offer_of(order).name if offer_of(order) else None),
        food_coupon=order.food_coupon or 0,
        coupon_value=get_catalogue().coupon_value(order.food_coupon or 0),
        coupon_code=order.coupon_code,
        discount=order.discount or 0,
        full_amount=order.amount + (order.discount or 0),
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

    coupons = int(
        db.execute(
            select(func.coalesce(func.sum(Order.food_coupon), 0)).where(
                Order.status == ORDER_APPROVED
            )
        ).scalar_one()
    )

    discount_given = int(
        db.execute(
            select(func.coalesce(func.sum(Order.discount), 0)).where(
                Order.status == ORDER_APPROVED
            )
        ).scalar_one()
    )

    catalogue = get_catalogue()
    first_code = catalogue.tiers[0].code

    def for_tier(code: str, *statuses: str, column=Order.quantity) -> int:
        query = select(func.coalesce(func.sum(column), 0)).where(Order.status.in_(statuses))
        if code == first_code:
            query = query.where(or_(Order.tier_code == code, Order.tier_code.is_(None)))
        else:
            query = query.where(Order.tier_code == code)
        return int(db.execute(query).scalar_one())

    per_tier = []
    for tier in catalogue.tiers:
        tier_sold = for_tier(tier.code, ORDER_APPROVED)
        tier_held = for_tier(tier.code, ORDER_AWAITING_PAYMENT, ORDER_PENDING)
        tier_left = max(0, tier.seats - tier_sold - tier_held)
        per_tier.append(
            TierStatsOut(
                code=tier.code,
                name=tier.name,
                price=tier.price,
                seats=tier.seats,
                sold_seats=tier_sold,
                held_seats=tier_held,
                seats_left=tier_left,
                revenue=for_tier(tier.code, ORDER_APPROVED, column=Order.amount),
                sold_out=tier_left <= 0,
            )
        )

    total_seats = catalogue.total_seats
    return StatsOut(
        total_seats=total_seats,
        sold_seats=sold,
        held_seats=held,
        seats_left=sum(row.seats_left for row in per_tier),
        pending_orders=pending_orders,
        revenue=revenue,
        checked_in_seats=checked_in,
        food_coupons=coupons,
        # What was collected buys more than it cost, so the stalls are owed
        # the bigger number. Staff reconciling with the stalls need that one.
        coupon_value_owed=catalogue.coupon_value(coupons),
        discount_given=discount_given,
        tiers=per_tier,
    )
