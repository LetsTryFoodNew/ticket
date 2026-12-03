"""Public endpoints the buyer's browser calls (no login)."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.schemas import EventOut, HealthOut, OrderCreate, OrderCreatedOut, OrderView, UtrIn
from app.security import ticket_qr_text
from app.services import mailer
from app.services import orders as orders_service
from app.services import qr
from app.timeutils import iso_local

router = APIRouter(prefix="/api", tags=["public"])


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    """Simple check that the server is up."""
    return HealthOut(ok=True)


@router.get("/event", response_model=EventOut)
def event(db: Session = Depends(get_db)) -> EventOut:
    """Event details plus how many seats are still free."""
    left = orders_service.seats_left(db)
    return EventOut(
        name=settings.event_name,
        date=iso_local(settings.event_date) or "",
        venue=settings.event_venue,
        price=settings.ticket_price,
        seats_left=left,
        max_per_order=settings.max_tickets_per_order,
        sold_out=left <= 0,
    )


@router.post("/orders", response_model=OrderCreatedOut, status_code=status.HTTP_201_CREATED)
def create_order(data: OrderCreate, db: Session = Depends(get_db)) -> OrderCreatedOut:
    """Start an order and hold the seats. The server decides the amount."""
    order = orders_service.create_order(db, data)
    return OrderCreatedOut(
        order_id=order.id,
        amount=order.amount,
        expires_at=iso_local(order.expires_at) or "",
        payment=orders_service.payment_block(order),
    )


@router.get("/orders/{order_id}", response_model=OrderView)
def get_order(
    order_id: str,
    phone: str = Query(..., description="The mobile number used in the order"),
    db: Session = Depends(get_db),
) -> OrderView:
    """One order, for the buyer. Needs the order ID and the same phone number."""
    order = orders_service.get_order_for_buyer(db, order_id, phone)
    return orders_service.order_view(order)


@router.post("/orders/{order_id}/utr", response_model=OrderView)
def submit_utr(
    order_id: str,
    data: UtrIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> OrderView:
    """Buyer sends the 12-digit UTR after paying. The order becomes `pending`."""
    order = orders_service.get_order_for_buyer(db, order_id, data.phone)
    order = orders_service.submit_utr(db, order, data.utr)
    # "We got your order" email goes out after the answer.
    background.add_task(mailer.send_order_received_email, order.id)
    return orders_service.order_view(order)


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
    image = qr.ticket_png(ticket_qr_text(ticket.id), ticket.id, ticket.seats)
    return Response(
        content=image,
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="ticket-{ticket.id}.png"'},
    )
