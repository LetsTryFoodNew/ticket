"""Request and response shapes (Pydantic v2)."""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.config import settings

PHONE_RE = re.compile(r"^[6-9]\d{9}$")
UTR_RE = re.compile(r"^\d{12}$")


class HealthOut(BaseModel):
    ok: bool = True


class TierOut(BaseModel):
    """One kind of ticket on the event page."""

    code: str
    name: str
    price: int          # per seat, whole rupees - what the buyer pays
    mrp: int = 0        # list price, shown struck through; 0 = none
    saving: int = 0     # mrp - price, per seat
    food_coupon: int = 0  # optional food coupon add-on, rupees per seat (0 = not offered)
    # What that add-on is worth at the stalls: the rupees paid plus the
    # bonus from tiers.json. Equal to food_coupon when the bonus is off.
    coupon_value: int = 0
    seats: int = 0      # how many exist in total
    seats_left: int = 0
    sold_out: bool = False
    coupon_allowed: bool = True    # may a discount code be used at all?
    max_discount_percent: int = 0  # the most a code may take off
    blurb: str = ""


class OfferOut(BaseModel):
    """A bundle: several seats of one type for one price."""

    code: str
    name: str
    tier: str
    tier_name: str
    seats: int
    price: int           # for the whole bundle
    mrp: int = 0         # list price for the whole bundle
    normal_price: int = 0  # what those seats would cost one by one
    saving: int = 0
    food_coupon: int
    coupon_value: int = 0   # what the add-on is worth at the stalls
    available: bool
    blurb: str = ""


class EventOut(BaseModel):
    """What the buyer sees on the event page."""

    name: str
    date: str          # ISO 8601 in IST
    venue: str
    # Poster details. Any of these may be empty; the page just leaves the
    # line out, so one show can have a second act and another need not.
    subtitle: str = ""
    presenter: str = ""
    time_note: str = ""
    city: str = ""
    price: int         # the cheapest ticket, for "from Rs 699"
    seats_left: int
    max_per_order: int
    sold_out: bool
    tiers: list[TierOut] = []
    offers: list[OfferOut] = []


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
    # Required for receipts and the ticket email. The conversion uploads use
    # its SHA-256 hash (never the raw address) for matching.
    email: EmailStr
    phone: str
    quantity: int = Field(default=1, ge=1)
    tier: str | None = None     # ticket type code, e.g. "VIP"
    offer: str | None = None    # offer code; when set, quantity is ignored
    # A discount code. Only the code travels: the percentage and the rupees
    # off are looked up on the server.
    coupon: str | None = None
    # Opt in to the food coupon add-on. Off unless the buyer asks for it, and
    # the amount comes from tiers.json - never from the browser.
    food_coupon: bool = False

    # Buyer consent for ad measurement. Off unless explicitly sent as true;
    # without it the server stores no ad identifiers and sends nothing.
    consent: bool = False
    gclid: str | None = Field(default=None, max_length=255)
    gbraid: str | None = Field(default=None, max_length=255)
    wbraid: str | None = Field(default=None, max_length=255)
    fbclid: str | None = Field(default=None, max_length=255)
    utm_source: str | None = Field(default=None, max_length=150)
    utm_medium: str | None = Field(default=None, max_length=150)
    utm_campaign: str | None = Field(default=None, max_length=150)
    utm_term: str | None = Field(default=None, max_length=150)
    utm_content: str | None = Field(default=None, max_length=150)
    fbp: str | None = Field(default=None, max_length=255)
    fbc: str | None = Field(default=None, max_length=255)
    page_url: str | None = Field(default=None, max_length=1000)

    @field_validator("tier", "offer", "coupon")
    @classmethod
    def upper_code(cls, value: str | None) -> str | None:
        return value.upper() if value else None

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

    @model_validator(mode="after")
    def check_quantity(self) -> "OrderCreate":
        """Cap how many tickets one order may hold.

        An offer is a fixed bundle whose size comes from tiers.json, so the
        quantity the browser sent is thrown away rather than checked.
        """
        if self.offer:
            self.quantity = 1       # ignored: the offer decides the seats
            return self
        if self.quantity > settings.max_tickets_per_order:
            raise ValueError(f"You can buy at most {settings.max_tickets_per_order} tickets.")
        return self


class PaidIn(BaseModel):
    """Body of POST /api/orders/{order_id}/paid.

    The buyer only has to say "I paid" and prove the order is theirs with the
    phone number. `utr` is optional and the booking page no longer asks for
    it: typing a 12-digit number off a payment screen was the worst part of
    buying a ticket. The operator matches the payment by name, phone number,
    email and amount instead.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    phone: str
    utr: str | None = None

    @field_validator("phone")
    @classmethod
    def clean_phone(cls, value: str) -> str:
        return re.sub(r"[\s\-()]", "", value)

    @field_validator("utr")
    @classmethod
    def check_utr(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        cleaned = re.sub(r"\s", "", value)
        if not UTR_RE.match(cleaned):
            raise ValueError("The UPI reference number must be exactly 12 digits.")
        return cleaned


# The old name, kept so nothing that imports it breaks.
UtrIn = PaidIn


class ApproveIn(BaseModel):
    """Body of POST /api/admin/orders/{id}/approve.

    The operator must enter the 12-digit reference number shown in their own
    bank app. It is stored UNIQUE, so one bank payment cannot approve two
    orders.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    utr: str

    @field_validator("utr")
    @classmethod
    def check_utr(cls, value: str) -> str:
        cleaned = re.sub(r"\s", "", value or "")
        if not UTR_RE.match(cleaned):
            raise ValueError("The UPI reference number must be exactly 12 digits.")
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
    email: str | None = None   # optional: not every buyer has one
    quantity: int
    amount: int
    tier_code: str | None = None
    tier_name: str | None = None
    offer_name: str | None = None
    food_coupon: int = 0        # rupees paid for the add-on
    coupon_value: int = 0       # what those rupees buy at the stalls
    coupon_code: str | None = None   # discount code used
    coupon_name: str | None = None
    discount: int = 0                # rupees the code took off
    full_amount: int = 0             # amount before the discount
    created_at: str
    expires_at: str
    reject_reason: str | None = None
    payment: PaymentOut | None = None   # only while awaiting_payment
    ticket: TicketOut | None = None     # only when approved


# --------------------------------------------------------------------------
# coupon codes
# --------------------------------------------------------------------------


class CouponCheckIn(BaseModel):
    """Body of POST /api/coupons/check - "is this code any good for me?".

    The browser says which code and which ticket, never what it is worth.
    """

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    code: str = Field(min_length=1, max_length=30)
    tier: str | None = None
    offer: str | None = None
    quantity: int = Field(default=1, ge=1, le=50)
    # Same opt-in as the order, so the quote matches what will be charged.
    food_coupon: bool = False

    @field_validator("code", "tier", "offer")
    @classmethod
    def upper_code(cls, value: str | None) -> str | None:
        return value.upper() if value else None


class CouponCheckOut(BaseModel):
    """What the code is worth on that exact order."""

    code: str
    name: str
    percent_off: int      # the percent actually used, after the category ceiling
    capped_from: int | None = None  # the code's own percent, when it was trimmed
    amount: int = 0       # before the discount
    discount: int = 0     # rupees off
    final_amount: int = 0  # what the buyer will pay


class CouponCreate(BaseModel):
    """Body of POST /api/admin/coupons."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=60)
    code: str = Field(min_length=3, max_length=24)
    percent_off: int = Field(ge=1, le=90)


class CouponActiveIn(BaseModel):
    """Switch a code on or off."""

    active: bool


class CouponRow(BaseModel):
    """One line on the operations Coupons page."""

    code: str
    name: str
    percent_off: int
    active: bool
    created_by: str
    created_at: str
    times_used: int = 0      # live orders that used it
    discount_given: int = 0  # rupees it has taken off those orders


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


class TierStatsOut(BaseModel):
    """How one ticket type is selling."""

    code: str
    name: str
    price: int
    seats: int
    sold_seats: int
    held_seats: int
    seats_left: int
    revenue: int
    sold_out: bool


class StatsOut(BaseModel):
    total_seats: int
    sold_seats: int        # seats on approved orders
    held_seats: int        # awaiting payment + pending
    seats_left: int
    pending_orders: int
    revenue: int           # rupees from approved orders
    checked_in_seats: int  # seats already scanned at the gate
    food_coupons: int = 0  # rupees COLLECTED for coupons on approved orders
    coupon_value_owed: int = 0  # what the stalls must honour: collected + bonus
    discount_given: int = 0  # rupees given away by coupon codes (approved orders)
    tiers: list[TierStatsOut] = []


class AdminOrderRow(BaseModel):
    """One row in the operations orders table. Staff may see the UTR and phone."""

    order_id: str
    status: str
    name: str
    email: str | None = None
    phone: str
    quantity: int
    amount: int
    tier_code: str | None = None
    tier_name: str | None = None
    offer_name: str | None = None
    food_coupon: int = 0
    coupon_value: int = 0
    coupon_code: str | None = None
    discount: int = 0
    full_amount: int = 0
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


class ConversionEventRow(BaseModel):
    """One conversion upload attempt, shown on the operations alerts."""

    id: int
    order_id: str
    platform: str
    event_name: str
    status: str
    attempts: int
    error: str | None = None
    response: str | None = None
    created_at: str
    updated_at: str
    last_attempt_at: str | None = None
    sent_at: str | None = None


class PendingAlertOut(BaseModel):
    """A pending order the operator has not checked for over 24 hours."""

    order_id: str
    name: str
    email: str | None = None
    phone: str
    amount: int
    utr_submitted_at: str | None = None
    created_at: str
    waited_hours: int


class AlertsOut(BaseModel):
    failed_conversions: list[ConversionEventRow] = []
    pending_over_24h: list[PendingAlertOut] = []
    retryable_conversions: int = 0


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
    tier_name: str | None = None   # gate staff must see VIP vs General
    food_coupon: int = 0
    coupon_value: int = 0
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
