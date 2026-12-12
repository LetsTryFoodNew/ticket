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
    price: int          # whole rupees, per seat - what the buyer actually pays
    seats: int          # how many exist in total
    food_coupon: int    # optional food coupon add-on, rupees per seat (0 = not offered)
    # The higher list price, shown struck through next to `price`. 0 means
    # there is no "was" price to show.
    mrp: int = 0
    # The most a coupon code may take off this category. 0 means codes do not
    # work on it. A 10% code used on a 5% category gives 5%: the category is
    # the ceiling, because the margin belongs to the category, not the code.
    max_discount_percent: int = 100
    blurb: str = ""

    @property
    def coupon_allowed(self) -> bool:
        return self.max_discount_percent > 0

    @property
    def saving(self) -> int:
        """Rupees off the list price, per seat."""
        return max(0, self.mrp - self.price)


@dataclass(frozen=True)
class Offer:
    """A bundle: a fixed number of seats of one tier, for a fixed price."""

    code: str
    name: str
    tier: str           # the tier code the seats come out of
    seats: int
    price: int          # whole rupees for the WHOLE bundle
    food_coupon: int    # optional food coupon add-on, rupees for the whole bundle
    mrp: int = 0        # list price for the whole bundle, shown struck through
    blurb: str = ""


@dataclass(frozen=True)
class Catalogue:
    tiers: tuple[Tier, ...]
    offers: tuple[Offer, ...]
    # The extra the buyer gets on the food coupon add-on. At 10, Rs 200 paid
    # buys Rs 220 of food. The rupees paid are the ones on the Tier; this is
    # the only place the bonus lives, so one number changes every ticket.
    food_coupon_bonus_percent: int = 0

    def coupon_value(self, paid: int) -> int:
        """What a food coupon is worth at the stalls, for rupees paid.

        Rounded down to whole rupees, like every other discount here: the
        stall cannot give change in paise.
        """
        if paid <= 0:
            return 0
        return paid + (paid * self.food_coupon_bonus_percent) // 100

    def tier(self, code: str | None) -> Tier:
        """The tier with this code. Falls back to the first one.

        An empty code is the normal "no type chosen" case. A code that is
        filled in but unknown means an old order is pointing at a ticket type
        that has since been renamed or removed in tiers.json: the order still
        reads, but it is shown as the first type, so say so in the log.
        """
        wanted = (code or "").upper()
        for item in self.tiers:
            if item.code == wanted:
                return item
        if wanted:
            logger.warning(
                "Unknown ticket type %r - showing it as %s. An old order may be "
                "pointing at a type that is no longer in tiers.json.",
                wanted, self.tiers[0].code,
            )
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
                max_discount_percent=100,
            ),
        ),
        offers=(),
    )


def _max_discount(item: dict) -> int:
    """How much a coupon may take off this ticket type.

    `max_discount_percent` is the real setting. `coupon_allowed` is the older
    true/false form and still works: false means 0, true means no cap.
    """
    if "max_discount_percent" in item:
        return int(item["max_discount_percent"])
    if "coupon_allowed" in item:
        return 100 if item["coupon_allowed"] else 0
    return 100


def _check(catalogue: Catalogue) -> None:
    """Shout about anything that would quietly sell tickets at a wrong price."""
    if not 0 <= catalogue.food_coupon_bonus_percent <= 100:
        raise ValueError("food_coupon_bonus_percent must be between 0 and 100.")

    codes = {tier.code for tier in catalogue.tiers}
    if len(codes) != len(catalogue.tiers):
        raise ValueError("Two ticket types have the same code in tiers.json.")

    for tier in catalogue.tiers:
        if tier.price <= 0 or tier.seats <= 0:
            raise ValueError(f"Ticket type {tier.code} needs a price and seats above zero.")
        if tier.food_coupon < 0:
            raise ValueError(
                f"Ticket type {tier.code}: the food coupon add-on cannot be negative."
            )
        if not 0 <= tier.max_discount_percent <= 100:
            raise ValueError(
                f"Ticket type {tier.code}: max_discount_percent must be between 0 and 100."
            )
        if tier.mrp and tier.mrp < tier.price:
            raise ValueError(
                f"Ticket type {tier.code}: the MRP cannot be lower than the price charged."
            )

    for offer in catalogue.offers:
        if offer.tier not in codes:
            raise ValueError(f"Offer {offer.code} points at unknown ticket type {offer.tier}.")
        if offer.seats < 1 or offer.price <= 0:
            raise ValueError(f"Offer {offer.code} needs seats and a price above zero.")
        if offer.seats > catalogue.tier(offer.tier).seats:
            raise ValueError(f"Offer {offer.code} wants more seats than that type has.")
        if offer.mrp and offer.mrp < offer.price:
            raise ValueError(f"Offer {offer.code}: the MRP cannot be lower than the price.")
        if offer.food_coupon < 0:
            raise ValueError(f"Offer {offer.code}: the food coupon add-on cannot be negative.")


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
                mrp=int(item.get("mrp", 0)),
                max_discount_percent=_max_discount(item),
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
                mrp=int(item.get("mrp", 0)),
                blurb=item.get("blurb", ""),
            )
            for item in raw.get("offers", [])
        ),
        food_coupon_bonus_percent=int(raw.get("food_coupon_bonus_percent", 0)),
    )
    _check(catalogue)
    logger.info(
        "Loaded %s ticket type(s) and %s offer(s): %s seats in total. "
        "Food coupon bonus: %s%%.",
        len(catalogue.tiers), len(catalogue.offers), catalogue.total_seats,
        catalogue.food_coupon_bonus_percent,
    )
    return catalogue


@lru_cache(maxsize=1)
def get_catalogue() -> Catalogue:
    return load()


def reload_catalogue() -> Catalogue:
    """Used by the tests."""
    get_catalogue.cache_clear()
    return get_catalogue()
