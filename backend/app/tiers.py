"""Ticket types and offers, read from `tiers.json`.

Why a file and not the database: the prices and seat counts for a show are
decided once, before tickets go on sale, and must not change while people are
buying. A file that is read at startup makes that obvious, and it is one
place to look when somebody asks "what are we charging?".

Why not .env: three tiers and two offers with five fields each do not fit
sensibly on one line.

If the file is missing, the old single-price setup is used (TICKET_PRICE and
TOTAL_SEATS), so an older deployment keeps working.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.config import BACKEND_DIR, settings

logger = logging.getLogger(__name__)

SINGLE_TIER_CODE = "GENERAL"


@dataclass(frozen=True)
class Tier:
    """One kind of ticket, with its own price and its own block of seats."""

    code: str
    name: str
    price: int          # whole rupees, per seat
    seats: int          # how many exist in total
    food_coupon: int    # rupees of the price usable at the food stalls, per seat
    # Whether a discount code may be used on this type. The cheapest ticket
    # is usually sold at cost, so a percentage off it loses money.
    coupon_allowed: bool = True
    blurb: str = ""


@dataclass(frozen=True)
class Offer:
    """A bundle: a fixed number of seats of one tier, for a fixed price."""

    code: str
    name: str
    tier: str           # the tier code the seats come out of
    seats: int
    price: int          # whole rupees for the WHOLE bundle
    food_coupon: int    # rupees for the whole bundle
    blurb: str = ""


@dataclass(frozen=True)
class Catalogue:
    tiers: tuple[Tier, ...]
    offers: tuple[Offer, ...]

    def tier(self, code: str | None) -> Tier:
        """The tier with this code. Falls back to the first one."""
        for item in self.tiers:
            if item.code == (code or "").upper():
                return item
        return self.tiers[0]

    def has_tier(self, code: str | None) -> bool:
        return any(item.code == (code or "").upper() for item in self.tiers)

    def offer(self, code: str | None) -> Offer | None:
        for item in self.offers:
            if item.code == (code or "").upper():
                return item
        return None

    @property
    def total_seats(self) -> int:
        return sum(item.seats for item in self.tiers)

    def offers_for(self, tier_code: str) -> tuple[Offer, ...]:
        return tuple(item for item in self.offers if item.tier == tier_code)

    @property
    def any_coupon_allowed(self) -> bool:
        """True when a discount code can be used on at least one type."""
        return any(item.coupon_allowed for item in self.tiers)


def _single_tier() -> Catalogue:
    """The old setup: one price, one block of seats."""
    return Catalogue(
        tiers=(
            Tier(
                code=SINGLE_TIER_CODE,
                name="Entry",
                price=settings.ticket_price,
                seats=settings.total_seats,
                food_coupon=0,
            ),
        ),
        offers=(),
    )


def _check(catalogue: Catalogue) -> None:
    """Shout about anything that would quietly sell tickets at a wrong price."""
    codes = {tier.code for tier in catalogue.tiers}
    if len(codes) != len(catalogue.tiers):
        raise ValueError("Two ticket types have the same code in tiers.json.")

    for tier in catalogue.tiers:
        if tier.price <= 0 or tier.seats <= 0:
            raise ValueError(f"Ticket type {tier.code} needs a price and seats above zero.")
        if tier.food_coupon < 0 or tier.food_coupon > tier.price:
            raise ValueError(
                f"Ticket type {tier.code}: the food coupon cannot be more than the price."
            )

    for offer in catalogue.offers:
        if offer.tier not in codes:
            raise ValueError(f"Offer {offer.code} points at unknown ticket type {offer.tier}.")
        if offer.seats < 1 or offer.price <= 0:
            raise ValueError(f"Offer {offer.code} needs seats and a price above zero.")
        if offer.seats > catalogue.tier(offer.tier).seats:
            raise ValueError(f"Offer {offer.code} wants more seats than that type has.")


def load(path: Path | None = None) -> Catalogue:
    """Read tiers.json. Falls back to the single-price setup if it is missing."""
    file_path = path or Path(settings.tiers_file)
    if not file_path.is_absolute():
        file_path = BACKEND_DIR / file_path

    if not file_path.exists():
        logger.warning(
            "No %s - using the single price from TICKET_PRICE and TOTAL_SEATS.", file_path.name
        )
        return _single_tier()

    raw = json.loads(file_path.read_text(encoding="utf-8"))
    catalogue = Catalogue(
        tiers=tuple(
            Tier(
                code=str(item["code"]).upper(),
                name=item["name"],
                price=int(item["price"]),
                seats=int(item["seats"]),
                food_coupon=int(item.get("food_coupon", 0)),
                coupon_allowed=bool(item.get("coupon_allowed", True)),
                blurb=item.get("blurb", ""),
            )
            for item in raw["tiers"]
        ),
        offers=tuple(
            Offer(
                code=str(item["code"]).upper(),
                name=item["name"],
                tier=str(item["tier"]).upper(),
                seats=int(item["seats"]),
                price=int(item["price"]),
                food_coupon=int(item.get("food_coupon", 0)),
                blurb=item.get("blurb", ""),
            )
            for item in raw.get("offers", [])
        ),
    )
    _check(catalogue)
    logger.info(
        "Loaded %s ticket type(s) and %s offer(s): %s seats in total.",
        len(catalogue.tiers), len(catalogue.offers), catalogue.total_seats,
    )
    return catalogue


@lru_cache(maxsize=1)
def get_catalogue() -> Catalogue:
    return load()


def reload_catalogue() -> Catalogue:
    """Used by the tests."""
    get_catalogue.cache_clear()
    return get_catalogue()
