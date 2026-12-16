"""Ticket types and offers.

These run against tests/tiers_multi.json, a small catalogue with the same
shape as the real one: General 699 x 10, Fan Zone 1099 x 6, VIP 1599 x 4,
plus the Couple and Combo offers.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Order
from app.tiers import get_catalogue, load
from tests.test_flow import admin_headers, next_utr

BUYER = {"name": "Riya Sharma", "email": "riya@example.com", "phone": "9876543210"}


@pytest.fixture(autouse=True)
def multi_tier(monkeypatch):
    """Use the three-type catalogue for every test in this file."""
    path = Path(__file__).resolve().parent / "tiers_multi.json"
    monkeypatch.setattr(settings, "tiers_file", str(path), raising=False)
    get_catalogue.cache_clear()
    yield
    get_catalogue.cache_clear()


def buy(client: TestClient, **extra):
    return client.post("/api/orders", json={**BUYER, **extra})


def approve(client: TestClient, order_id: str) -> None:
    utr = next_utr()
    phone = BUYER["phone"]
    assert client.post(f"/api/orders/{order_id}/utr", json={"phone": phone, "utr": utr}).status_code == 200
    assert client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()}).status_code == 200


# --------------------------------------------------------------------------
# the catalogue itself
# --------------------------------------------------------------------------


def test_the_event_page_lists_every_type_and_offer(client: TestClient) -> None:
    body = client.get("/api/event").json()
    assert body["price"] == 699              # "from Rs 699" = the cheapest
    assert body["seats_left"] == 20          # 10 + 6 + 4
    assert [tier["code"] for tier in body["tiers"]] == ["GENERAL", "FANZONE", "VIP"]

    vip = body["tiers"][2]
    assert (vip["price"], vip["food_coupon"], vip["seats_left"]) == (1599, 300, 4)

    couple = next(o for o in body["offers"] if o["code"] == "COUPLE_VIP")
    assert couple["normal_price"] == 3198    # 2 x 1599
    assert couple["price"] == 2599
    assert couple["saving"] == 599
    assert couple["food_coupon"] == 500
    assert couple["available"] is True


def test_a_broken_catalogue_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({
        "tiers": [{"code": "A", "name": "A", "price": 100, "seats": 5}],
        "offers": [{"code": "O", "name": "O", "tier": "NOPE", "seats": 1, "price": 90}],
    }))
    with pytest.raises(ValueError, match="unknown ticket type"):
        load(bad)

    worse = tmp_path / "worse.json"
    worse.write_text(json.dumps({
        "tiers": [{"code": "A", "name": "A", "price": 100, "seats": 5, "food_coupon": -50}],
    }))
    with pytest.raises(ValueError, match="food coupon add-on cannot be negative"):
        load(worse)


# --------------------------------------------------------------------------
# price comes from the server, never the browser
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tier,quantity,expected_amount",
    [("GENERAL", 1, 699), ("GENERAL", 3, 2097),
     ("FANZONE", 2, 2198), ("VIP", 2, 3198)],
)
def test_the_server_works_out_the_price(
    client: TestClient, tier: str, quantity: int, expected_amount: int
) -> None:
    body = buy(client, tier=tier, quantity=quantity).json()
    assert body["amount"] == expected_amount
    assert f"am={expected_amount}.00" in body["payment"]["upi_link"]

    view = client.get(f"/api/orders/{body['order_id']}?phone={BUYER['phone']}").json()
    assert view["tier_code"] == tier
    assert view["food_coupon"] == 0          # the add-on is off by default


@pytest.mark.parametrize(
    "tier,quantity,expected_amount,expected_coupon",
    [("FANZONE", 2, 2598, 400), ("VIP", 2, 3798, 600)],
)
def test_the_food_coupon_is_an_optional_add_on(
    client: TestClient, tier: str, quantity: int, expected_amount: int, expected_coupon: int
) -> None:
    body = buy(client, tier=tier, quantity=quantity, food_coupon=True).json()
    assert body["amount"] == expected_amount

    view = client.get(f"/api/orders/{body['order_id']}?phone={BUYER['phone']}").json()
    assert view["food_coupon"] == expected_coupon


def test_general_access_has_no_food_coupon_to_add(client: TestClient) -> None:
    body = buy(client, tier="GENERAL", quantity=2, food_coupon=True).json()
    assert body["amount"] == 1398            # nothing to add


def test_a_price_sent_by_the_browser_is_ignored(client: TestClient) -> None:
    body = buy(client, tier="VIP", quantity=1, amount=1, price=1, food_coupon=False).json()
    assert body["amount"] == 1599


def test_an_unknown_type_or_offer_is_refused(client: TestClient) -> None:
    assert buy(client, tier="PLATINUM", quantity=1).status_code == 400
    assert buy(client, offer="FREE_TICKETS").status_code == 400


def test_no_type_given_means_the_cheapest_one(client: TestClient) -> None:
    body = buy(client, quantity=1).json()
    assert body["amount"] == 699


# --------------------------------------------------------------------------
# offers
# --------------------------------------------------------------------------


def test_couple_offer_is_two_vip_seats_for_one_price(client: TestClient, db: Session) -> None:
    body = buy(client, offer="COUPLE_VIP").json()
    assert body["amount"] == 2599            # not 2 x 1599

    order = db.execute(select(Order).where(Order.id == body["order_id"])).scalar_one()
    assert order.quantity == 2
    assert order.tier_code == "VIP"
    assert order.offer_code == "COUPLE_VIP"
    assert order.food_coupon == 0        # add-on is off unless asked for


def test_combo_offer_gives_six_seats_for_the_price_of_five(
    client: TestClient, db: Session
) -> None:
    body = buy(client, offer="FANZONE_5PLUS1").json()
    assert body["amount"] == 5495            # 5 x 1099, six seats

    order = db.execute(select(Order).where(Order.id == body["order_id"])).scalar_one()
    assert order.quantity == 6
    assert order.food_coupon == 0        # add-on is off unless asked for


def test_an_offer_ignores_the_quantity_the_browser_sends(client: TestClient, db: Session) -> None:
    # 99 is far over MAX_TICKETS_PER_ORDER: the offer decides the seats, so
    # whatever the browser sent is thrown away rather than refused.
    body = buy(client, offer="COUPLE_VIP", quantity=99).json()
    assert body["amount"] == 2599
    order = db.execute(select(Order).where(Order.id == body["order_id"])).scalar_one()
    assert order.quantity == 2


def test_an_offer_may_exceed_the_per_order_limit(client: TestClient) -> None:
    # 6 seats, and MAX_TICKETS_PER_ORDER is 6 - the offer is one purchase.
    assert buy(client, offer="FANZONE_5PLUS1").status_code == 201
    # but buying 6 one by one is still capped the normal way
    assert buy(client, tier="GENERAL", quantity=7).status_code in (400, 422)


def test_an_offer_is_hidden_when_its_seats_run_out(client: TestClient) -> None:
    buy(client, offer="COUPLE_VIP")          # 2 of the 4 VIP seats
    body = client.get("/api/event").json()
    couple = next(o for o in body["offers"] if o["code"] == "COUPLE_VIP")
    assert couple["available"] is True       # 2 left, exactly enough

    buy(client, tier="VIP", quantity=1)      # 1 left now
    body = client.get("/api/event").json()
    couple = next(o for o in body["offers"] if o["code"] == "COUPLE_VIP")
    assert couple["available"] is False
    assert buy(client, offer="COUPLE_VIP").status_code == 400


# --------------------------------------------------------------------------
# each type has its own seats
# --------------------------------------------------------------------------


def test_one_type_selling_out_does_not_block_the_others(client: TestClient) -> None:
    for _ in range(4):
        assert buy(client, tier="VIP", quantity=1).status_code == 201

    sold_out = buy(client, tier="VIP", quantity=1)
    assert sold_out.status_code == 400
    assert sold_out.json()["detail"] == "Sorry, VIP Pass is sold out."

    # the other two are untouched
    assert buy(client, tier="GENERAL", quantity=1).status_code == 201
    assert buy(client, tier="FANZONE", quantity=1).status_code == 201

    body = client.get("/api/event").json()
    by_code = {tier["code"]: tier for tier in body["tiers"]}
    assert by_code["VIP"]["sold_out"] is True
    assert by_code["GENERAL"]["sold_out"] is False
    assert body["sold_out"] is False


def test_asking_for_more_than_a_type_has_names_that_type(client: TestClient) -> None:
    buy(client, tier="VIP", quantity=2)
    response = buy(client, tier="VIP", quantity=3)
    assert response.status_code == 400
    assert response.json()["detail"] == "Only 2 VIP Pass seats left."


def test_everything_sold_out_means_sold_out(client: TestClient) -> None:
    for tier, seats in (("GENERAL", 10), ("FANZONE", 6), ("VIP", 4)):
        left = seats
        while left:
            take = min(left, 6)
            assert buy(client, tier=tier, quantity=take).status_code == 201
            left -= take
    body = client.get("/api/event").json()
    assert body["seats_left"] == 0 and body["sold_out"] is True


# --------------------------------------------------------------------------
# what the staff and the gate see
# --------------------------------------------------------------------------


def test_stats_are_broken_down_by_type(client: TestClient) -> None:
    approve(client, buy(client, tier="VIP", quantity=2).json()["order_id"])
    approve(client, buy(client, tier="GENERAL", quantity=3).json()["order_id"])
    buy(client, tier="FANZONE", quantity=1)      # held, not approved

    body = client.get("/api/admin/stats", headers=admin_headers(client)).json()
    assert body["total_seats"] == 20
    assert body["sold_seats"] == 5
    assert body["revenue"] == 3198 + 2097
    assert body["food_coupons"] == 0             # nobody asked for the add-on

    by_code = {row["code"]: row for row in body["tiers"]}
    assert by_code["VIP"]["sold_seats"] == 2 and by_code["VIP"]["revenue"] == 3198
    assert by_code["VIP"]["seats_left"] == 2
    assert by_code["GENERAL"]["sold_seats"] == 3
    assert by_code["FANZONE"]["held_seats"] == 1
    assert by_code["FANZONE"]["sold_seats"] == 0


def test_the_orders_table_shows_the_type_and_offer(client: TestClient) -> None:
    order_id = buy(client, offer="COUPLE_VIP").json()["order_id"]
    approve(client, order_id)

    rows = client.get("/api/admin/orders?status=approved", headers=admin_headers(client)).json()
    row = next(r for r in rows if r["order_id"] == order_id)
    assert row["tier_name"] == "VIP Pass"
    assert row["offer_name"] == "Couple Entry"
    assert row["food_coupon"] == 0
    assert row["quantity"] == 2


def test_the_gate_is_told_which_type_it_is(client: TestClient) -> None:
    order_id = buy(client, tier="VIP", quantity=2).json()["order_id"]
    approve(client, order_id)
    rows = client.get("/api/admin/orders?status=approved", headers=admin_headers(client)).json()
    qr_text = next(r for r in rows if r["order_id"] == order_id)["qr_text"]

    body = client.post(
        "/api/gate/scan", json={"qr_text": qr_text}, headers=admin_headers(client)
    ).json()
    assert body["result"] == "VALID"
    assert body["tier_name"] == "VIP Pass"     # staff must know where to send them
    assert body["food_coupon"] == 0
    assert body["seats"] == 2


def test_the_ticket_picture_names_the_type(client: TestClient) -> None:
    order_id = buy(client, tier="FANZONE", quantity=1).json()["order_id"]
    approve(client, order_id)
    response = client.get(f"/api/orders/{order_id}/ticket.png?phone={BUYER['phone']}")
    assert response.status_code == 200
    assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
    # a picture with a type and a coupon line is taller than a plain one
    from app.services import qr as qr_service

    plain = qr_service.ticket_png("TKT-AAAA-AAAA.0000000000000000", "TKT-AAAA-AAAA", 1)
    withtier = qr_service.ticket_png(
        "TKT-AAAA-AAAA.0000000000000000", "TKT-AAAA-AAAA", 1, "Fan Zone", 200
    )
    assert len(withtier) > len(plain)


# --------------------------------------------------------------------------
# older orders, made before there were types
# --------------------------------------------------------------------------


def test_an_order_with_no_type_counts_as_the_first_one(
    client: TestClient, db: Session
) -> None:
    order_id = buy(client, tier="GENERAL", quantity=2).json()["order_id"]
    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one()
    order.tier_code = None            # as an order made before this feature
    db.commit()

    body = client.get("/api/event").json()
    by_code = {tier["code"]: tier for tier in body["tiers"]}
    assert by_code["GENERAL"]["seats_left"] == 8     # the 2 seats are still held

    view = client.get(f"/api/orders/{order_id}?phone={BUYER['phone']}").json()
    assert view["tier_name"] == "General Entry"


def test_the_ticket_email_names_the_type_and_coupon(client: TestClient, db: Session) -> None:
    order_id = buy(client, offer="COUPLE_VIP", food_coupon=True).json()["order_id"]
    approve(client, order_id)

    rows = client.get("/api/admin/emails", headers=admin_headers(client)).json()
    row = next(r for r in rows if r["kind"] == "ticket" and r["order_id"] == order_id)
    body = client.get(f"/api/admin/emails/{row['id']}", headers=admin_headers(client)).json()
    assert "VIP Pass" in body["html_preview"]
    # Rs 500 was paid for the coupon; the stall honours Rs 550, so that is
    # the number the email and the ticket carry.
    assert "Benefit coupon: Rs 550" in body["html_preview"]
    assert "Rs 500" not in body["html_preview"]


def test_a_long_venue_does_not_run_off_the_ticket(client: TestClient, monkeypatch) -> None:
    """The venue is different for every show, so it must wrap, not overflow."""
    from PIL import Image
    from io import BytesIO
    from app.services import qr as qr_service

    monkeypatch.setattr(
        settings, "event_venue",
        "Shree Ram Garden, Near Ganna Shodh Parishad, Reti Road, Shahjahanpur, Uttar Pradesh",
        raising=False,
    )
    order_id = buy(client, tier="VIP", quantity=1).json()["order_id"]
    approve(client, order_id)

    response = client.get(f"/api/orders/{order_id}/ticket.png?phone={BUYER['phone']}")
    assert response.status_code == 200
    picture = Image.open(BytesIO(response.content))

    # Nothing is drawn in the left or right margin: those columns stay white.
    pixels = picture.convert("RGB").load()
    margin = 20
    for x in (margin // 2, picture.width - 1 - margin // 2):
        column = {pixels[x, y] for y in range(4, picture.height - 4)}
        assert column == {(255, 255, 255)}, f"ink found in the margin at x={x}"


# --------------------------------------------------------------------------
# the benefit coupon: worth more than it costs
# --------------------------------------------------------------------------


def test_the_benefit_coupon_is_worth_more_than_it_costs(client: TestClient) -> None:
    body = client.get("/api/event").json()
    by_code = {tier["code"]: tier for tier in body["tiers"]}

    # 10% on top, from food_coupon_bonus_percent in the catalogue
    assert (by_code["FANZONE"]["food_coupon"], by_code["FANZONE"]["coupon_value"]) == (200, 220)
    assert (by_code["VIP"]["food_coupon"], by_code["VIP"]["coupon_value"]) == (300, 330)
    # A type with no add-on has nothing to be worth
    assert (by_code["GENERAL"]["food_coupon"], by_code["GENERAL"]["coupon_value"]) == (0, 0)

    offers = {offer["code"]: offer for offer in body["offers"]}
    assert (offers["COUPLE_VIP"]["food_coupon"], offers["COUPLE_VIP"]["coupon_value"]) == (500, 550)


def test_the_bonus_is_given_but_never_charged_for(client: TestClient, db: Session) -> None:
    """The buyer pays the coupon's price. The stall honours its value."""
    order_id = buy(client, tier="VIP", quantity=2, food_coupon=True).json()["order_id"]

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one()
    assert order.food_coupon == 600                  # 2 x Rs 300 paid
    assert order.amount == 2 * 1599 + 600            # the bonus costs nothing

    view = client.get(f"/api/orders/{order_id}", params={"phone": BUYER["phone"]}).json()
    assert view["food_coupon"] == 600
    assert view["coupon_value"] == 660               # 2 x Rs 330 to spend


def test_no_add_on_means_nothing_to_spend(client: TestClient) -> None:
    order_id = buy(client, tier="VIP", quantity=1).json()["order_id"]
    view = client.get(f"/api/orders/{order_id}", params={"phone": BUYER["phone"]}).json()
    assert (view["food_coupon"], view["coupon_value"]) == (0, 0)


def test_the_bonus_is_rounded_down() -> None:
    """Whole rupees only - the stall cannot give change in paise."""
    catalogue = load(Path(__file__).resolve().parent / "tiers_multi.json")

    seven = dataclasses.replace(catalogue, food_coupon_bonus_percent=7)
    assert seven.coupon_value(150) == 160            # 10.5 of bonus becomes 10
    assert seven.coupon_value(0) == 0

    # Turning the bonus off leaves the coupon worth exactly what it cost.
    assert dataclasses.replace(catalogue, food_coupon_bonus_percent=0).coupon_value(200) == 200


def test_the_stalls_are_owed_the_value_not_the_takings(client: TestClient) -> None:
    """Staff reconcile against what the stalls honour, not what we banked."""
    order_id = buy(client, tier="VIP", quantity=1, food_coupon=True).json()["order_id"]
    approve(client, order_id)

    stats = client.get("/api/admin/stats", headers=admin_headers(client)).json()
    assert stats["food_coupons"] == 300              # collected
    assert stats["coupon_value_owed"] == 330         # owed at the stalls
