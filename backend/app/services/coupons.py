"""Discount codes: making them, checking them and working out the money off.

A coupon is a percentage off one order. The admin makes them while tickets
are selling, so they live in the database - unlike the prices and seat
counts, which are settled in tiers.json before the sale opens.

Two rules matter:

* How much a code may take off is decided by `max_discount_percent` on the
  ticket type in tiers.json, not by a name written into this file. A 10% code
  used on a 5% category gives 5%: the ceiling belongs to the category, because
  that is where the margin is. 0 means codes do not work on that category.
* The discount is worked out HERE, on the server, from the stored
  percentage. The browser can ask "is SAVE10 any good?" but it can never
  say how much a code is worth.
"""

from __future__ import annotations

import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import SEAT_HOLDING_STATUSES, Coupon, Order
from app.tiers import Tier

logger = logging.getLogger(__name__)

# Letters and digits only: a code gets read aloud, typed on a phone and
# printed on a poster, so no spaces, dashes or punctuation.
CODE_RE = re.compile(r"^[A-Z0-9]{3,24}$")

MIN_PERCENT = 1
MAX_PERCENT = 90   # 100% would ask the buyer to pay Rs 0, which UPI cannot do

# The same message for "no such code" and "that code is switched off", so
# nobody can use the check endpoint to find out which codes exist.
BAD_CODE = "This coupon code is not valid."

# Guessing codes is cheap, so cap the WRONG guesses from one computer.
#
# Only failures count. A buyer who holds a real code may check it as often as
# they like - the event page re-checks every time they change how many
# tickets they want - while somebody working through a word list runs out
# after MAX_TRIES. Counting every call would punish the honest buyer and
# barely slow the attacker down.
MAX_TRIES = 20
WINDOW_SECONDS = 15 * 60
_misses: dict[str, list[float]] = defaultdict(list)


def _recent(caller: str) -> list[float]:
    now = time.monotonic()
    kept = [moment for moment in _misses[caller] if now - moment < WINDOW_SECONDS]
    _misses[caller] = kept
    return kept


def too_many_tries(caller: str) -> bool:
    """True when this caller has guessed wrong too often lately."""
    return len(_recent(caller)) >= MAX_TRIES


def note_wrong_guess(caller: str) -> None:
    """Record one wrong code from this caller."""
    _recent(caller).append(time.monotonic())


def forget_tries() -> None:
    """Used by the tests."""
    _misses.clear()


def normalise(code: str | None) -> str:
    """Upper case, no spaces. "save 10" and "Save10" are the same code."""
    return re.sub(r"\s+", "", (code or "")).upper()


# --------------------------------------------------------------------------
# the money
# --------------------------------------------------------------------------


def discount_on(amount: int, percent_off: int) -> int:
    """Rupees off `amount`, rounded DOWN so we never undercharge.

    Integer rupees only: 10% of Rs 1,099 is Rs 109, not Rs 109.90. Rounding
    the discount down means the buyer pays at most one rupee more than the
    exact percentage, and the amount always matches the UPI QR to the paisa.
    """
    return (amount * percent_off) // 100


@dataclass(frozen=True)
class Applied:
    """The result of using a code on an order."""

    coupon: Coupon
    discount: int
    final_amount: int
    percent_applied: int          # after the category ceiling
    capped_from: int | None = None  # the code's own percent, when it was trimmed


def check(db: Session, code: str, tier: Tier) -> Coupon:
    """Find a usable coupon, or explain why it cannot be used.

    Raises 404 for a code we do not know (or one switched off), and 400 when
    the code is real but does not work on this kind of ticket.
    """
    wanted = normalise(code)
    coupon = db.execute(
        select(Coupon).where(Coupon.code == wanted, Coupon.active.is_(True))
    ).scalar_one_or_none()
    if coupon is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=BAD_CODE)

    if tier.max_discount_percent <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Coupon codes cannot be used on {tier.name} tickets.",
        )
    return coupon


def apply(db: Session, code: str, tier: Tier, amount: int) -> Applied:
    """Check the code and work out what the buyer actually pays.

    The category's ceiling wins over the code. A 10% code on General, which
    allows 5%, takes 5% off - it is not refused, and it does not take 10%.
    """
    coupon = check(db, code, tier)
    percent = min(coupon.percent_off, tier.max_discount_percent)
    off = discount_on(amount, percent)
    return Applied(
        coupon=coupon,
        discount=off,
        final_amount=amount - off,
        percent_applied=percent,
        capped_from=coupon.percent_off if percent < coupon.percent_off else None,
    )


# --------------------------------------------------------------------------
# admin: make, list, switch off, delete
# --------------------------------------------------------------------------


def create(db: Session, *, name: str, code: str, percent_off: int, by: str) -> Coupon:
    """Make a new code. A code that already exists is a 409, not a surprise."""
    wanted = normalise(code)
    if not CODE_RE.match(wanted):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The code must be 3 to 24 letters or numbers, with no spaces.",
        )
    if not MIN_PERCENT <= percent_off <= MAX_PERCENT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"The discount must be between {MIN_PERCENT}% and {MAX_PERCENT}%.",
        )

    coupon = Coupon(
        code=wanted,
        name=name.strip(),
        percent_off=percent_off,
        active=True,
        created_by=by,
    )
    db.add(coupon)
    try:
        db.commit()
    except IntegrityError:
        # The UNIQUE index caught it: two admins made the same code at once.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"The code {wanted} already exists.",
        ) from None

    db.refresh(coupon)
    logger.info("Coupon %s created by %s: %s%% off.", coupon.code, by, coupon.percent_off)
    return coupon


def get(db: Session, code: str) -> Coupon:
    coupon = db.execute(
        select(Coupon).where(Coupon.code == normalise(code))
    ).scalar_one_or_none()
    if coupon is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Coupon code not found."
        )
    return coupon


def usage(db: Session, code: str) -> tuple[int, int]:
    """How many live orders used this code, and how much it has given away.

    Only orders that still hold seats are counted: an expired or rejected
    order never cost anything.
    """
    row = db.execute(
        select(
            func.count(Order.id),
            func.coalesce(func.sum(Order.discount), 0),
        ).where(Order.coupon_code == code, Order.status.in_(SEAT_HOLDING_STATUSES))
    ).one()
    return int(row[0]), int(row[1])


def set_active(db: Session, code: str, active: bool) -> Coupon:
    """Switch a code on or off. Orders that already used it are untouched."""
    coupon = get(db, code)
    coupon.active = active
    db.commit()
    db.refresh(coupon)
    logger.info("Coupon %s switched %s.", coupon.code, "on" if active else "off")
    return coupon


def remove(db: Session, code: str) -> str:
    """Delete a code that was never used. A used code must be switched off.

    Deleting a used code would leave orders pointing at a coupon that no
    longer exists, so the history of what was charged could not be explained.
    """
    coupon = get(db, code)
    used = int(
        db.execute(
            select(func.count(Order.id)).where(Order.coupon_code == coupon.code)
        ).scalar_one()
    )
    if used:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{coupon.code} has been used on {used} order(s), so it cannot be deleted. "
                "Switch it off instead."
            ),
        )
    wanted = coupon.code
    db.delete(coupon)
    db.commit()
    logger.info("Coupon %s deleted (never used).", wanted)
    return wanted


def all_coupons(db: Session) -> list[Coupon]:
    """Newest first."""
    return list(db.execute(select(Coupon).order_by(Coupon.id.desc())).scalars().all())
