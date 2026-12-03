"""Request and response shapes (Pydantic v2)."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.config import settings

PHONE_RE = re.compile(r"^[6-9]\d{9}$")
UTR_RE = re.compile(r"^\d{12}$")


class HealthOut(BaseModel):
    ok: bool = True


class EventOut(BaseModel):
    """What the buyer sees on the event page."""

    name: str
    date: str          # ISO 8601 in IST
    venue: str
    price: int         # whole rupees
    seats_left: int
    max_per_order: int
    sold_out: bool


class OpsConfigOut(BaseModel):
    """Switches the operations page needs to know about."""

    whatsapp_enabled: bool
    whatsapp_mode: str   # "off" / "template" / "free_form"


class PaymentOut(BaseModel):
    """Everything the buyer needs to pay by UPI."""

    upi_id: str
    upi_link: str
    upi_qr: str        # data:image/png;base64,...


class TicketOut(BaseModel):
    ticket_id: str
    seats: int
    status: str
    qr_png: str        # data:image/png;base64,...


class FindTicketIn(BaseModel):
    """Body of POST /api/find-ticket.

    The name is asked for as well as the phone number, so that knowing
    somebody's mobile number alone is not enough to pull up their ticket.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    phone: str
    name: str = Field(min_length=2, max_length=60)

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str) -> str:
        digits = re.sub(r"\D", "", value)
        for prefix in ("0091", "91", "0"):
            if digits.startswith(prefix) and len(digits) > 10:
                digits = digits[len(prefix):]
                break
        if not PHONE_RE.match(digits):
            raise ValueError("Enter the 10-digit mobile number you booked with.")
        return digits


class FoundTicketsOut(BaseModel):
    """Every ticket found for that phone number and name."""

    orders: list["OrderView"]


class OrderCreate(BaseModel):
    """Body of POST /api/orders.

    Note: no price or amount here. The server always works out the amount
    itself, so the browser cannot change what the buyer pays.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=60)
    email: EmailStr
    phone: str
    quantity: int = Field(ge=1)

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        digits = re.sub(r"[\s\-()]", "", value)
        for prefix in ("+91", "0091", "91", "0"):
            if digits.startswith(prefix) and len(digits) > 10:
                digits = digits[len(prefix):]
                break
        if not PHONE_RE.match(digits):
            raise ValueError("Enter a 10-digit mobile number starting with 6, 7, 8 or 9.")
        return digits

    @field_validator("quantity")
    @classmethod
    def check_quantity(cls, value: int) -> int:
        if value > settings.max_tickets_per_order:
            raise ValueError(f"You can buy at most {settings.max_tickets_per_order} tickets.")
        return value


class UtrIn(BaseModel):
    """Body of POST /api/orders/{order_id}/utr."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    phone: str
    utr: str

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str) -> str:
        return re.sub(r"[\s\-()]", "", value)

    @field_validator("utr")
    @classmethod
    def check_utr(cls, value: str) -> str:
        cleaned = re.sub(r"\s", "", value)
        if not UTR_RE.match(cleaned):
            raise ValueError("The UTR number must be exactly 12 digits.")
        return cleaned


class OrderCreatedOut(BaseModel):
    order_id: str
    amount: int
    expires_at: str
    payment: PaymentOut


class OrderView(BaseModel):
    """What the buyer sees for one order (pay page and My ticket page)."""

    order_id: str
    status: str
    name: str
    email: str
    quantity: int
    amount: int
    created_at: str
    expires_at: str
    reject_reason: str | None = None
    payment: PaymentOut | None = None   # only while awaiting_payment
    ticket: TicketOut | None = None     # only when approved


# --------------------------------------------------------------------------
# staff side
# --------------------------------------------------------------------------


class LoginIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    username: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=200)


class LoginOut(BaseModel):
    token: str
    role: str
    username: str


class RejectIn(BaseModel):
    """Why the operator could not find the payment."""

    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=2, max_length=200)


class StatsOut(BaseModel):
    total_seats: int
    sold_seats: int        # seats on approved orders
    held_seats: int        # awaiting payment + pending
    seats_left: int
    pending_orders: int
    revenue: int           # rupees from approved orders
    checked_in_seats: int  # seats already scanned at the gate


class AdminOrderRow(BaseModel):
    """One row in the operations orders table. Staff may see the UTR and phone."""

    order_id: str
    status: str
    name: str
    email: str
    phone: str
    quantity: int
    amount: int
    utr: str | None = None
    utr_attempts: int = 0
    reject_reason: str | None = None
    decided_by: str | None = None
    created_at: str
    expires_at: str
    utr_submitted_at: str | None = None
    decided_at: str | None = None
    # Only for approved orders:
    ticket_id: str | None = None
    ticket_status: str | None = None
    qr_text: str | None = None       # so the scanner can be tested without a camera
    checked_in_at: str | None = None


class MessageOut(BaseModel):
    """A one-line answer for actions that have nothing else to return."""

    detail: str


class EmailRow(BaseModel):
    """One line on the operations Emails page (no HTML, so the list stays small)."""

    id: int
    order_id: str
    to_address: str
    subject: str
    kind: str
    status: str
    error: str | None = None
    created_at: str


class EmailDetail(EmailRow):
    """One email with its full HTML, shown in the preview pane."""

    html_preview: str


class ScanIn(BaseModel):
    """What the scanner read from the QR code."""

    model_config = ConfigDict(str_strip_whitespace=True)

    qr_text: str = Field(min_length=1, max_length=500)


class ScanOut(BaseModel):
    """The answer the gate staff sees on the phone."""

    result: str              # VALID / ALREADY_USED / FAKE / CANCELLED
    message: str
    ticket_id: str | None = None
    name: str | None = None
    seats: int | None = None
    used_at: str | None = None
    scanned_by: str | None = None


class CancelIn(BaseModel):
    """Why a ticket is being cancelled (for example a refund)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=2, max_length=200)


class TicketAdminOut(BaseModel):
    ticket_id: str
    order_id: str
    seats: int
    status: str
    used_at: str | None = None
    scanned_by: str | None = None
    cancel_reason: str | None = None


class ScanLogRow(BaseModel):
    id: int
    raw_text: str
    ticket_id: str | None = None
    result: str
    scanned_by: str
    created_at: str
