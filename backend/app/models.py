"""Database tables: Order, Ticket, Coupon, Email, ScanLog.

All datetimes are stored as timezone-aware UTC.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.timeutils import now_utc

# ---- status values (kept as plain strings so the DB stays easy to read) ----

ORDER_AWAITING_PAYMENT = "awaiting_payment"
ORDER_PENDING = "pending"
ORDER_APPROVED = "approved"
ORDER_REJECTED = "rejected"
ORDER_EXPIRED = "expired"

TICKET_UNUSED = "unused"
TICKET_USED = "used"
TICKET_CANCELLED = "cancelled"

# Seats are blocked by these order statuses.
SEAT_HOLDING_STATUSES = (ORDER_AWAITING_PAYMENT, ORDER_PENDING, ORDER_APPROVED)


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    # Optional: a buyer with no email address gets the ticket from the
    # My ticket page instead, with the order ID and this phone number.
    email: Mapped[str | None] = mapped_column(String(255), index=True, nullable=True)
    phone: Mapped[str] = mapped_column(String(10), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    amount: Mapped[int] = mapped_column(Integer)  # whole rupees, never float
    status: Mapped[str] = mapped_column(String(20), default=ORDER_AWAITING_PAYMENT, index=True)

    # Which kind of ticket, and which offer (if any) was used. Both are
    # decided by the server from tiers.json: the browser never sets a price.
    # NULL on orders made before there were ticket types.
    tier_code: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    offer_code: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Rupees of this order's amount that can be spent at the food stalls.
    food_coupon: Mapped[int] = mapped_column(Integer, default=0)

    # Discount code used, and the rupees it took off. `amount` is already the
    # reduced amount - it is what the buyer pays and what the UPI QR asks for.
    # Keeping the discount separately is what lets us show "Rs 3,198 - Rs 320"
    # and add up what the codes have cost.
    coupon_code: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    discount: Mapped[int] = mapped_column(Integer, default=0)

    utr: Mapped[str | None] = mapped_column(String(12), unique=True, nullable=True)
    utr_attempts: Mapped[int] = mapped_column(Integer, default=0)

    # Set only for rows brought in from a spreadsheet. UNIQUE, so running the
    # same import twice cannot make the same person two tickets.
    source_ref: Mapped[str | None] = mapped_column(
        String(80), unique=True, nullable=True, index=True
    )

    reject_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(40), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    utr_submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Attribution captured in the browser with buyer consent. Nothing here is
    # filled unless the buyer ticked the consent box at checkout.
    consent: Mapped[bool] = mapped_column(Boolean, default=False)
    gclid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    gbraid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    wbraid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fbclid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    utm_source: Mapped[str | None] = mapped_column(String(150), nullable=True)
    utm_medium: Mapped[str | None] = mapped_column(String(150), nullable=True)
    utm_campaign: Mapped[str | None] = mapped_column(String(150), nullable=True)
    utm_term: Mapped[str | None] = mapped_column(String(150), nullable=True)
    utm_content: Mapped[str | None] = mapped_column(String(150), nullable=True)
    fbp: Mapped[str | None] = mapped_column(String(255), nullable=True)
    fbc: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    page_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)

    ticket: Mapped[Ticket | None] = relationship(back_populates="order", uselist=False)

    # Read-only link to the coupon row, so a view can show the coupon's name
    # without a second query of its own. Joined on the code rather than on an
    # id, because the code is the natural key and it is what the buyer typed.
    # viewonly: the order owns `coupon_code`; this never writes.
    coupon: Mapped[Coupon | None] = relationship(
        primaryjoin="foreign(Order.coupon_code) == Coupon.code",
        viewonly=True,
        lazy="selectin",
    )


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[str] = mapped_column(String(20), primary_key=True)
    # UNIQUE: one ticket per order, even if Approve is clicked twice.
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), unique=True, index=True)
    seats: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default=TICKET_UNUSED, index=True)

    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scanned_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)

    order: Mapped[Order] = relationship(back_populates="ticket")


class Coupon(Base):
    """A discount code the admin makes: a percentage off the ticket price.

    Lives in the database, not in tiers.json, because codes are made and
    switched off while tickets are selling - unlike the prices, which are
    settled before the sale opens.
    """

    __tablename__ = "coupons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # UNIQUE and always upper case, so "save10" and "SAVE10" are one code and
    # the database - not the application - is what stops a duplicate.
    code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(60))
    percent_off: Mapped[int] = mapped_column(Integer)   # 1 to 100
    # Switched off rather than deleted: orders already point at the code.
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class Email(Base):
    """Log of every email. In outbox mode this is also the demo mailbox."""

    __tablename__ = "emails"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(16), index=True)
    to_address: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(20))  # order_received / ticket / rejected
    html_preview: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="saved")  # saved / sent / failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class ScanLog(Base):
    __tablename__ = "scan_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    raw_text: Mapped[str] = mapped_column(String(200))
    ticket_id: Mapped[str | None] = mapped_column(String(20), nullable=True)
    result: Mapped[str] = mapped_column(String(20))  # VALID / ALREADY_USED / FAKE / CANCELLED
    scanned_by: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class ConversionEvent(Base):
    """One ad-conversion upload per order per platform.

    Created only when an order with buyer consent is approved. A background
    task sends it; failures are retried and every answer is kept here so the
    operations page can show what happened.
    """

    __tablename__ = "conversion_events"
    __table_args__ = (UniqueConstraint("order_id", "platform", name="uq_conversion_order_platform"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    platform: Mapped[str] = mapped_column(String(20))   # meta / google
    event_name: Mapped[str] = mapped_column(String(40), default="Purchase")
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    response: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
