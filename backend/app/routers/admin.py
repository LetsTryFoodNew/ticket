"""Operations endpoints. Every one of these needs the `admin` role."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Email, Order, ScanLog, Ticket
from app.schemas import (
    AdminOrderRow,
    AlertsOut,
    ApproveIn,
    CancelIn,
    CouponActiveIn,
    CouponCreate,
    CouponRow,
    EmailDetail,
    EmailRow,
    MessageOut,
    OpsConfigOut,
    RejectIn,
    ScanLogRow,
    StatsOut,
    TicketAdminOut,
)
from app.config import settings
from app.security import StaffUser, require_admin
from app.services import conversions as conversions_service
from app.services import coupons as coupons_service
from app.services import mailer
from app.services import orders as orders_service
from app.services import tickets as tickets_service
from app.services import whatsapp as whatsapp_service
from app.timeutils import iso_local

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/config", response_model=OpsConfigOut)
def ops_config() -> OpsConfigOut:
    """Tells the operations page whether automatic WhatsApp sending is on."""
    if not settings.whatsapp_enabled:
        mode = "off"
    elif settings.whatsapp_template_name:
        mode = "template"
    else:
        mode = "free_form"
    return OpsConfigOut(whatsapp_enabled=settings.whatsapp_enabled, whatsapp_mode=mode)


@router.get("/stats", response_model=StatsOut)
def stats(db: Session = Depends(get_db)) -> StatsOut:
    """Seats sold, seats left, pending orders, revenue, checked in."""
    return orders_service.stats(db)


@router.get("/orders", response_model=list[AdminOrderRow])
def list_orders(
    status: str | None = Query(
        default=None,
        description="awaiting_payment / pending / approved / rejected / expired / all",
    ),
    q: str | None = Query(default=None, description="search order ID, name, phone, email or UTR"),
    db: Session = Depends(get_db),
) -> list[AdminOrderRow]:
    """The orders table. Pending first come first served, others newest first."""
    rows = orders_service.list_orders(db, status_filter=status, q=q)
    return [orders_service.admin_row(order) for order in rows]


@router.post("/orders/{order_id}/approve", response_model=AdminOrderRow)
def approve(
    order_id: str,
    data: ApproveIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_admin),
) -> AdminOrderRow:
    """Money seen in the bank app -> make the ticket and email it.

    The operator must enter the 12-digit reference number from the bank app.
    The buyer is never asked for it.
    """
    order, _ticket = tickets_service.approve_order(
        db, order_id, by=staff.username, utr=data.utr
    )
    # The email goes out after the answer, so the operator is not kept waiting.
    background.add_task(mailer.send_ticket_email, order.id)
    if settings.whatsapp_enabled:
        background.add_task(whatsapp_service.send_ticket_whatsapp, order.id)
    # Purchase uploads happen only from this server, and only with consent.
    background.add_task(conversions_service.dispatch_order, order.id)
    return orders_service.admin_row(order)


@router.get("/alerts", response_model=AlertsOut)
def alerts(db: Session = Depends(get_db)) -> AlertsOut:
    """Failed ad conversions and orders left pending for over 24 hours."""
    return AlertsOut(**conversions_service.alerts(db))


@router.post("/conversions/retry", response_model=MessageOut)
def retry_conversions(background: BackgroundTasks) -> MessageOut:
    """Retry queued/failed conversion uploads that still have attempts left."""
    background.add_task(conversions_service.dispatch_pending)
    return MessageOut(detail="Conversion retry started.")


@router.post("/orders/{order_id}/reject", response_model=AdminOrderRow)
def reject(
    order_id: str,
    data: RejectIn,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_admin),
) -> AdminOrderRow:
    """Payment not found -> close the order, free the seats, tell the buyer."""
    order = tickets_service.reject_order(db, order_id, reason=data.reason, by=staff.username)
    background.add_task(mailer.send_rejected_email, order.id)
    return orders_service.admin_row(order)


@router.post("/orders/{order_id}/resend-ticket", response_model=MessageOut)
def resend_ticket(
    order_id: str,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> MessageOut:
    """Send the ticket email again (the buyer lost it, or sending failed)."""
    order_id = (order_id or "").strip().upper()
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    ticket = db.execute(select(Ticket).where(Ticket.order_id == order_id)).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order has no ticket yet.",
        )

    background.add_task(mailer.send_ticket_email, order_id)
    return MessageOut(detail=f"Ticket email is on its way to {order.email}.")


@router.post("/orders/{order_id}/send-whatsapp", response_model=MessageOut)
def send_whatsapp(
    order_id: str,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> MessageOut:
    """Send the ticket on WhatsApp (first time, or again after a failure)."""
    if not settings.whatsapp_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="WhatsApp sending is switched off. Set WHATSAPP_PHONE_NUMBER_ID and "
            "WHATSAPP_ACCESS_TOKEN in backend/.env, then restart the server.",
        )

    order_id = (order_id or "").strip().upper()
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one_or_none()
    if order is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found.")
    ticket = db.execute(select(Ticket).where(Ticket.order_id == order_id)).scalar_one_or_none()
    if ticket is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order has no ticket yet.",
        )

    background.add_task(whatsapp_service.send_ticket_whatsapp, order_id)
    number = whatsapp_service.to_wa_number(order.phone)
    return MessageOut(detail=f"WhatsApp ticket is on its way to +{number}.")


# --------------------------------------------------------------------------
# coupon codes
# --------------------------------------------------------------------------


def _coupon_row(db: Session, coupon) -> CouponRow:
    times_used, discount_given = coupons_service.usage(db, coupon.code)
    return CouponRow(
        code=coupon.code,
        name=coupon.name,
        percent_off=coupon.percent_off,
        active=bool(coupon.active),
        created_by=coupon.created_by,
        created_at=iso_local(coupon.created_at) or "",
        times_used=times_used,
        discount_given=discount_given,
    )


@router.get("/coupons", response_model=list[CouponRow])
def list_coupons(db: Session = Depends(get_db)) -> list[CouponRow]:
    """Every discount code, newest first, with what each has cost so far."""
    return [_coupon_row(db, coupon) for coupon in coupons_service.all_coupons(db)]


@router.post("/coupons", response_model=CouponRow, status_code=status.HTTP_201_CREATED)
def create_coupon(
    data: CouponCreate,
    db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_admin),
) -> CouponRow:
    """Make a new discount code."""
    coupon = coupons_service.create(
        db,
        name=data.name,
        code=data.code,
        percent_off=data.percent_off,
        by=staff.username,
    )
    return _coupon_row(db, coupon)


@router.post("/coupons/{code}/active", response_model=CouponRow)
def set_coupon_active(
    code: str,
    data: CouponActiveIn,
    db: Session = Depends(get_db),
) -> CouponRow:
    """Switch a code on or off. Orders that already used it do not change."""
    coupon = coupons_service.set_active(db, code, data.active)
    return _coupon_row(db, coupon)


@router.delete("/coupons/{code}", response_model=MessageOut)
def delete_coupon(code: str, db: Session = Depends(get_db)) -> MessageOut:
    """Delete a code that was never used. A used code must be switched off."""
    removed = coupons_service.remove(db, code)
    return MessageOut(detail=f"Coupon {removed} deleted.")


# --------------------------------------------------------------------------
# emails (the demo mailbox)
# --------------------------------------------------------------------------


def _email_row(row: Email) -> EmailRow:
    return EmailRow(
        id=row.id,
        order_id=row.order_id,
        to_address=row.to_address,
        subject=row.subject,
        kind=row.kind,
        status=row.status,
        error=row.error,
        created_at=iso_local(row.created_at) or "",
    )


@router.get("/emails", response_model=list[EmailRow])
def list_emails(db: Session = Depends(get_db)) -> list[EmailRow]:
    """Every email we built, newest first. The HTML is left out here."""
    rows = db.execute(select(Email).order_by(Email.id.desc())).scalars().all()
    return [_email_row(row) for row in rows]


@router.get("/emails/{email_id}", response_model=EmailDetail)
def get_email(email_id: int, db: Session = Depends(get_db)) -> EmailDetail:
    """One email with its HTML, for the preview pane."""
    row = db.get(Email, email_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Email not found.")
    return EmailDetail(**_email_row(row).model_dump(), html_preview=row.html_preview)


# --------------------------------------------------------------------------
# tickets and the scan log
# --------------------------------------------------------------------------


@router.post("/tickets/{ticket_id}/cancel", response_model=TicketAdminOut)
def cancel_ticket(
    ticket_id: str,
    data: CancelIn,
    db: Session = Depends(get_db),
    staff: StaffUser = Depends(require_admin),
) -> TicketAdminOut:
    """Stop a ticket from working at the gate (for example after a refund)."""
    ticket = tickets_service.cancel_ticket(db, ticket_id, reason=data.reason, by=staff.username)
    return TicketAdminOut(
        ticket_id=ticket.id,
        order_id=ticket.order_id,
        seats=ticket.seats,
        status=ticket.status,
        used_at=iso_local(ticket.used_at),
        scanned_by=ticket.scanned_by,
        cancel_reason=ticket.cancel_reason,
    )


@router.get("/scans", response_model=list[ScanLogRow])
def list_scans(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[ScanLogRow]:
    """The last scans at the gate, newest first."""
    rows = (
        db.execute(select(ScanLog).order_by(ScanLog.id.desc()).limit(limit)).scalars().all()
    )
    return [
        ScanLogRow(
            id=row.id,
            raw_text=row.raw_text,
            ticket_id=row.ticket_id,
            result=row.result,
            scanned_by=row.scanned_by,
            created_at=iso_local(row.created_at) or "",
        )
        for row in rows
    ]
