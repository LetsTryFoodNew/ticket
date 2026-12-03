"""Finding a buyer's own ticket from the phone number they booked with.

A ticket QR is what gets someone through the gate, so a phone number alone
must not be enough to pull one up: phone numbers are easy to guess and easy
to come by. The buyer has to type the name on the booking as well, and the
number of tries from one computer is capped.
"""

from __future__ import annotations

import re
import time
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ORDER_APPROVED, Order

# How many tries one computer gets, and over how long.
MAX_TRIES = 8
WINDOW_SECONDS = 15 * 60

_tries: dict[str, list[float]] = defaultdict(list)


def too_many_tries(caller: str) -> bool:
    """True when this caller has guessed too often lately."""
    now = time.monotonic()
    recent = [moment for moment in _tries[caller] if now - moment < WINDOW_SECONDS]
    _tries[caller] = recent
    if len(recent) >= MAX_TRIES:
        return True
    recent.append(now)
    return False


def forget_tries() -> None:
    """Used by the tests."""
    _tries.clear()


def tidy(text: str) -> str:
    """Lower case, no punctuation, single spaces."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (text or "").lower())).strip()


def name_matches(typed: str, stored: str) -> bool:
    """Forgiving, but not so forgiving that any name works.

    "riya" matches "Riya Sharma". "sharma" matches it too. "r" does not.
    """
    typed_tidy, stored_tidy = tidy(typed), tidy(stored)
    if not typed_tidy or not stored_tidy:
        return False
    if typed_tidy == stored_tidy:
        return True
    typed_words = typed_tidy.split()
    stored_words = stored_tidy.split()
    # every word they typed has to be one of the words on the booking
    if all(word in stored_words for word in typed_words):
        return True
    # or what they typed is the start of the name, at least 3 letters
    return len(typed_tidy) >= 3 and stored_tidy.startswith(typed_tidy)


def find_orders(db: Session, phone: str, name: str) -> list[Order]:
    """Approved orders for this phone number whose name matches."""
    rows = (
        db.execute(
            select(Order)
            .where(Order.phone == phone, Order.status == ORDER_APPROVED)
            .order_by(Order.created_at.desc())
        )
        .scalars()
        .all()
    )
    return [order for order in rows if name_matches(name, order.name)]
