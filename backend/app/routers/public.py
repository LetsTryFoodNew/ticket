"""Public endpoints the buyer's browser calls (no login)."""

from __future__ import annotations

import json

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.schemas import (
    CouponCheckIn,
    CouponCheckOut,
    EventOut,
    OfferOut,
    TierOut,
    FindTicketIn,
    FoundTicketsOut,
    HealthOut,
    OrderCreate,
    OrderCreatedOut,
    OrderView,
    PaidIn,
)
from app.security import ticket_qr_text
from app.services import coupons as coupons_service
from app.services import lookup
from app.services import mailer
from app.services import orders as orders_service
from app.services import qr
from app.tiers import get_catalogue
from app.timeutils import iso_local

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    """Simple check that the server is up."""
    return HealthOut(ok=True)


@router.get("/tracking-config.js", include_in_schema=False)
def tracking_config_js() -> Response:
    """Public Meta Pixel ID as a tiny script, so both sites share backend .env."""
    body = f"window.__ARAMBH_META_PIXEL_ID__ = {json.dumps(settings.meta_pixel_id)};"
    return Response(
        content=body,
        media_type="application/javascript",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/event", response_model=EventOut)
def event(db: Session = Depends(get_db)) -> EventOut:
    """Event details plus how many seats are still free."""
    catalogue = get_catalogue()
    left_by_tier = {tier.code: orders_service.seats_left(db, tier.code) for tier in catalogue.tiers}
    total_left = sum(left_by_tier.values())

    tiers = [
        TierOut(
            code=tier.code,
            name=tier.name,
            price=tier.price,
            food_coupon=tier.food_coupon,
            coupon_value=catalogue.coupon_value(tier.food_coupon),
            seats=tier.seats,
            mrp=tier.mrp,
            saving=tier.saving,
            seats_left=left_by_tier[tier.code],
            sold_out=left_by_tier[tier.code] <= 0,
            coupon_allowed=tier.coupon_allowed,
            max_discount_percent=tier.max_discount_percent,
            blurb=tier.blurb,
        )
        for tier in catalogue.tiers
    ]

    offers = []
    for offer in catalogue.offers:
        tier = catalogue.tier(offer.tier)
        # The crossed-out price is the published list price when there is one,
        # otherwise what those seats would cost bought one at a time.
        normal = offer.mrp or tier.price * offer.seats
        offers.append(
            OfferOut(
                code=offer.code,
                name=offer.name,
                tier=tier.code,
                tier_name=tier.name,
                seats=offer.seats,
                price=offer.price,
                mrp=offer.mrp,
                normal_price=normal,
                saving=max(0, normal - offer.price),
                food_coupon=offer.food_coupon,
                coupon_value=catalogue.coupon_value(offer.food_coupon),
                available=left_by_tier[tier.code] >= offer.seats,
                blurb=offer.blurb,
            )
        )

    return EventOut(
        name=settings.event_name,
        date=iso_local(settings.event_date) or "",
        venue=settings.event_venue,
        subtitle=settings.event_subtitle,
        presenter=settings.event_presenter,
        time_note=settings.event_time_note,
        city=settings.event_city,
        price=min(tier.price for tier in catalogue.tiers),
        seats_left=total_left,
        max_per_order=settings.max_tickets_per_order,
        sold_out=total_left <= 0,
        tiers=tiers,
        offers=offers,
    )


@router.post("/orders", response_model=OrderCreatedOut, status_code=status.HTTP_201_CREATED)
def create_order(
    data: OrderCreate,
    request: Request,
    db: Session = Depends(get_db),
) -> OrderCreatedOut:
    """Start an order and hold the seats. The server decides the amount."""
    caller = request.client.host if request.client else None
    order = orders_service.create_order(
        db,
        data,
        client_ip=caller,
        user_agent=request.headers.get("user-agent"),
    )
    return OrderCreatedOut(
        order_id=order.id,
        amount=order.amount,
        expires_at=iso_local(order.expires_at) or "",
        payment=orders_service.payment_block(order),
    )


@router.post("/coupons/check", response_model=CouponCheckOut)
def check_coupon(
    data: CouponCheckIn,
    request: Request,
    db: Session = Depends(get_db),
) -> CouponCheckOut:
    """Tell the buyer what a discount code is worth before they pay.

    This only reads: it creates nothing and holds no seats. The number of
    tries from one computer is capped, because otherwise this endpoint would
    be a free way to guess codes.
    """
    caller = request.client.host if request.client else "unknown"
    if coupons_service.too_many_tries(caller):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many coupon codes tried. Please wait 15 minutes.",
        )
    try:
        return orders_service.quote_coupon(db, data)
    except HTTPException:
        # Only a wrong code counts against the cap, so re-checking a code the
        # buyer really has (every time they change the quantity) is free.
        coupons_service.note_wrong_guess(caller)
        raise


@router.get("/orders/{order_id}", response_model=OrderView)
def get_order(
    order_id: str,
    phone: str = Query(..., description="The mobile number used in the order"),
    db: Session = Depends(get_db),
) -> OrderView:
    """One order, for the buyer. Needs the order ID and the same phone number."""
    order = orders_service.get_order_for_buyer(db, order_id, phone)
    return orders_service.order_view(order)


@router.post("/orders/{order_id}/paid", response_model=OrderView)
def mark_as_paid(
    order_id: str,
    data: PaidIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> OrderView:
    """Buyer says "I have paid". The order becomes `pending`.

    No reference number is asked for. The operator finds the payment in the
    bank app by name, phone number and amount; the order ID rides along as
    the UPI note.
    """
    order = orders_service.get_order_for_buyer(db, order_id, data.phone)
    order = orders_service.mark_as_paid(db, order, data.utr)
    # "We got your order" email goes out after the answer.
    background.add_task(mailer.send_order_received_email, order.id)
    return orders_service.order_view(order)


@router.post("/orders/{order_id}/utr", response_model=OrderView, include_in_schema=False)
def submit_utr(
    order_id: str,
    data: PaidIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> OrderView:
    """The old name for the same thing.

    Kept so a buyer whose browser still holds the old page can finish the
    order they already paid for.
    """
    return mark_as_paid(order_id, data, background, db)


@router.get("/orders/{order_id}/ticket.png")
def download_ticket(
    order_id: str,
    phone: str = Query(..., description="The mobile number used in the order"),
    db: Session = Depends(get_db),
) -> Response:
    """The ticket as a PNG the buyer can save on their phone."""
    order = orders_service.get_order_for_buyer(db, order_id, phone)
    ticket = order.ticket
    if order.status != "approved" or ticket is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your ticket is not ready yet.",
        )
    image = qr.ticket_png(
        ticket_qr_text(ticket.id),
        ticket.id,
        ticket.seats,
        tier_name=get_catalogue().tier(order.tier_code).name,
        coupon_value=get_catalogue().coupon_value(order.food_coupon or 0),
    )
    return Response(
        content=image,
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="ticket-{ticket.id}.png"'},
    )


@router.post("/find-ticket", response_model=FoundTicketsOut)
def find_ticket(
    data: FindTicketIn,
    request: Request,
    db: Session = Depends(get_db),
) -> FoundTicketsOut:
    """Buyer looks up their own ticket with their phone number and name.

    Deliberately gives the same answer for "no such booking" and "the name
    does not match", so this cannot be used to find out who booked.
    """
    caller = request.client.host if request.client else "unknown"
    if lookup.too_many_tries(caller):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many tries. Wait 15 minutes, or ask at the gate.",
        )

    orders_service.expire_stale_orders(db)
    found = lookup.find_orders(db, data.phone, data.name)
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No ticket found for that phone number and name. Use the name exactly as "
                f"you gave it when booking. Still stuck? Contact {settings.support_contact}."
            ),
        )
    return FoundTicketsOut(orders=[orders_service.order_view(order) for order in found])
