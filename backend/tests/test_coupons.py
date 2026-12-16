"""Discount codes.

These run against tests/tiers_multi.json, where General Entry has
"coupon_allowed": false and the other two types allow codes - the same shape
as the real show: no discount on the cheapest ticket.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Coupon, Email, Order
from app.services import coupons as coupons_service
from app.tiers import get_catalogue
from tests.test_flow import admin_headers, gate_headers, next_utr

BUYER = {"name": "Riya Sharma", "email": "riya@example.com", "phone": "9876543210"}


@pytest.fixture(autouse=True)
def multi_tier(monkeypatch):
    """Three ticket types, with coupons barred on General Entry."""
    path = Path(__file__).resolve().parent / "tiers_multi.json"
    monkeypatch.setattr(settings, "tiers_file", str(path), raising=False)
    get_catalogue.cache_clear()
    yield
    get_catalogue.cache_clear()


@pytest.fixture(autouse=True)
def fresh_limiter():
    """The guess limiter is in memory, so empty it between tests."""
    coupons_service.forget_tries()
    yield
    coupons_service.forget_tries()


def make_coupon(client: TestClient, code="SAVE10", percent=10, name="Launch week"):
    return client.post(
        "/api/admin/coupons",
        json={"name": name, "code": code, "percent_off": percent},
        headers=admin_headers(client),
    )


def buy(client: TestClient, **extra):
    return client.post("/api/orders", json={**BUYER, **extra})


def check(client: TestClient, code: str, **extra):
    return client.post("/api/coupons/check", json={"code": code, **extra})


# --------------------------------------------------------------------------
# the admin makes codes
# --------------------------------------------------------------------------


def test_admin_creates_a_coupon(client: TestClient) -> None:
    response = make_coupon(client, code="save10", percent=10, name="Launch week")
    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "SAVE10"          # stored upper case
    assert body["name"] == "Launch week"
    assert body["percent_off"] == 10
    assert body["active"] is True
    assert body["created_by"] == "admin"
    assert (body["times_used"], body["discount_given"]) == (0, 0)


def test_the_same_code_cannot_be_made_twice(client: TestClient) -> None:
    assert make_coupon(client, code="SAVE10").status_code == 201
    again = make_coupon(client, code="save10", name="Something else")
    assert again.status_code == 409
    assert "already exists" in again.json()["detail"]


def test_a_code_with_punctuation_is_refused(client: TestClient) -> None:
    response = make_coupon(client, code="SAVE@10")
    assert response.status_code == 400
    assert "letters or numbers" in response.json()["detail"]


@pytest.mark.parametrize("percent", [0, -5, 91, 100, 500])
def test_a_silly_discount_is_refused(client: TestClient, percent: int) -> None:
    assert make_coupon(client, code="BIG", percent=percent).status_code == 422


def test_only_the_admin_may_make_codes(client: TestClient) -> None:
    body = {"name": "No", "code": "NOPE10", "percent_off": 10}
    assert client.post("/api/admin/coupons", json=body).status_code == 401
    assert client.post(
        "/api/admin/coupons", json=body, headers=gate_headers(client)
    ).status_code == 403
    assert client.get("/api/admin/coupons").status_code == 401


# --------------------------------------------------------------------------
# the buyer checks a code
# --------------------------------------------------------------------------


def test_checking_a_code_shows_the_saving(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    response = check(client, "save10", tier="VIP", quantity=2)
    assert response.status_code == 200
    body = response.json()
    # 2 x 1599 = 3198, 10% = 319.8 -> 319 off (rounded down)
    assert body == {
        "code": "SAVE10",
        "name": "Launch week",
        "percent_off": 10,
        "capped_from": None,
        "amount": 3198,
        "discount": 319,
        "final_amount": 2879,
    }


def test_the_discount_is_rounded_down_so_we_never_undercharge(client: TestClient) -> None:
    make_coupon(client, code="FIFTEEN", percent=15)
    body = check(client, "FIFTEEN", tier="FANZONE", quantity=1).json()
    # 15% of 1099 is 164.85
    assert (body["amount"], body["discount"], body["final_amount"]) == (1099, 164, 935)


def test_a_code_does_not_work_on_general_entry(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    response = check(client, "SAVE10", tier="GENERAL", quantity=1)
    assert response.status_code == 400
    assert response.json()["detail"] == "Coupon codes cannot be used on General Entry tickets."


def test_an_unknown_code_is_not_valid(client: TestClient) -> None:
    response = check(client, "NOSUCHCODE", tier="VIP", quantity=1)
    assert response.status_code == 404
    assert response.json()["detail"] == "This coupon code is not valid."


def test_a_switched_off_code_looks_exactly_like_an_unknown_one(client: TestClient) -> None:
    """So the check endpoint cannot be used to find out which codes exist."""
    make_coupon(client, code="OLD20", percent=20)
    off = client.post(
        "/api/admin/coupons/OLD20/active",
        json={"active": False},
        headers=admin_headers(client),
    )
    assert off.status_code == 200 and off.json()["active"] is False

    response = check(client, "OLD20", tier="VIP", quantity=1)
    assert response.status_code == 404
    assert response.json()["detail"] == "This coupon code is not valid."


def test_a_code_works_on_an_offer(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    body = check(client, "SAVE10", offer="COUPLE_VIP").json()
    # Couple Entry is 2599; the offer decides the seats, so quantity is ignored
    assert (body["amount"], body["discount"], body["final_amount"]) == (2599, 259, 2340)


def test_guessing_codes_is_capped(client: TestClient) -> None:
    for _ in range(coupons_service.MAX_TRIES):
        assert check(client, "GUESS", tier="VIP", quantity=1).status_code == 404
    blocked = check(client, "GUESS", tier="VIP", quantity=1)
    assert blocked.status_code == 429
    assert "Too many coupon codes" in blocked.json()["detail"]


# --------------------------------------------------------------------------
# using a code on a real order
# --------------------------------------------------------------------------


def test_an_order_with_a_code_is_charged_less(client: TestClient, db: Session) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    response = buy(client, tier="VIP", quantity=2, coupon="save10")
    assert response.status_code == 201
    body = response.json()
    assert body["amount"] == 2879                       # 3198 - 319

    order = db.execute(select(Order).where(Order.id == body["order_id"])).scalar_one()
    assert (order.amount, order.discount, order.coupon_code) == (2879, 319, "SAVE10")
    assert order.quantity == 2                          # the discount costs no seats

    # the UPI QR must ask for the discounted amount, not the list price
    assert "am=2879.00" in body["payment"]["upi_link"]


def test_the_browser_cannot_choose_its_own_discount(client: TestClient, db: Session) -> None:
    """amount, discount and percent_off sent by the browser are all ignored."""
    make_coupon(client, code="SAVE10", percent=10)
    body = buy(
        client,
        tier="VIP",
        quantity=1,
        coupon="SAVE10",
        amount=1,
        discount=1598,
        percent_off=99,
        final_amount=1,
    ).json()
    assert body["amount"] == 1440                       # 1599 - 159

    order = db.execute(select(Order).where(Order.id == body["order_id"])).scalar_one()
    assert (order.amount, order.discount) == (1440, 159)


def test_a_made_up_code_stops_the_order(client: TestClient, db: Session) -> None:
    response = buy(client, tier="VIP", quantity=1, coupon="FREEVIP")
    assert response.status_code == 404
    assert db.execute(select(Order)).first() is None    # nothing was created


def test_a_code_on_general_entry_stops_the_order(client: TestClient, db: Session) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    response = buy(client, tier="GENERAL", quantity=1, coupon="SAVE10")
    assert response.status_code == 400
    assert "General Entry" in response.json()["detail"]
    assert db.execute(select(Order)).first() is None


def test_an_order_without_a_code_pays_the_full_price(client: TestClient, db: Session) -> None:
    body = buy(client, tier="VIP", quantity=1).json()
    order = db.execute(select(Order).where(Order.id == body["order_id"])).scalar_one()
    assert (order.amount, order.discount, order.coupon_code) == (1599, 0, None)


def test_the_buyer_sees_the_code_on_their_order(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10, name="Launch week")
    order_id = buy(client, tier="VIP", quantity=2, coupon="SAVE10").json()["order_id"]
    view = client.get(f"/api/orders/{order_id}?phone={BUYER['phone']}").json()
    assert view["coupon_code"] == "SAVE10"
    assert view["coupon_name"] == "Launch week"
    assert (view["full_amount"], view["discount"], view["amount"]) == (3198, 319, 2879)


def test_switching_a_code_off_does_not_change_orders_already_made(
    client: TestClient, db: Session
) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    order_id = buy(client, tier="VIP", quantity=1, coupon="SAVE10").json()["order_id"]
    client.post(
        "/api/admin/coupons/SAVE10/active",
        json={"active": False},
        headers=admin_headers(client),
    )

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one()
    assert (order.amount, order.discount) == (1440, 159)
    # but a new order cannot use it any more
    assert buy(client, tier="VIP", quantity=1, coupon="SAVE10").status_code == 404


def test_changing_the_percentage_later_does_not_reprice_an_old_order(
    client: TestClient, db: Session
) -> None:
    """What the buyer was told to pay is stored on the order, not recomputed."""
    make_coupon(client, code="SAVE10", percent=10)
    order_id = buy(client, tier="VIP", quantity=1, coupon="SAVE10").json()["order_id"]

    coupon = db.execute(select(Coupon).where(Coupon.code == "SAVE10")).scalar_one()
    coupon.percent_off = 50
    db.commit()

    view = client.get(f"/api/orders/{order_id}?phone={BUYER['phone']}").json()
    assert (view["amount"], view["discount"]) == (1440, 159)


# --------------------------------------------------------------------------
# the operations side
# --------------------------------------------------------------------------


def approve(client: TestClient, order_id: str) -> None:
    utr = next_utr()
    assert client.post(
        f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": utr}
    ).status_code == 200
    assert client.post(
        f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()}
    ).status_code == 200


def test_the_orders_table_shows_the_code_and_the_rupees_off(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    order_id = buy(client, tier="VIP", quantity=2, coupon="SAVE10").json()["order_id"]
    rows = client.get(
        "/api/admin/orders?status=all", headers=admin_headers(client)
    ).json()
    row = next(item for item in rows if item["order_id"] == order_id)
    assert row["coupon_code"] == "SAVE10"
    assert (row["full_amount"], row["discount"], row["amount"]) == (3198, 319, 2879)


def test_the_coupon_list_counts_what_each_code_has_cost(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    buy(client, tier="VIP", quantity=1, coupon="SAVE10")
    buy(client, tier="FANZONE", quantity=1, coupon="SAVE10")

    row = client.get("/api/admin/coupons", headers=admin_headers(client)).json()[0]
    assert row["times_used"] == 2
    assert row["discount_given"] == 159 + 109      # 10% of 1599 and of 1099


def test_stats_add_up_the_discounts_on_approved_orders(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    order_id = buy(client, tier="VIP", quantity=2, coupon="SAVE10").json()["order_id"]
    approve(client, order_id)

    numbers = client.get("/api/admin/stats", headers=admin_headers(client)).json()
    assert numbers["discount_given"] == 319
    assert numbers["revenue"] == 2879              # revenue is what was charged


def test_an_unused_code_can_be_deleted(client: TestClient) -> None:
    make_coupon(client, code="OOPS10", percent=10)
    gone = client.request(
        "DELETE", "/api/admin/coupons/oops10", headers=admin_headers(client)
    )
    assert gone.status_code == 200
    assert client.get("/api/admin/coupons", headers=admin_headers(client)).json() == []


def test_a_used_code_cannot_be_deleted(client: TestClient) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    buy(client, tier="VIP", quantity=1, coupon="SAVE10")
    response = client.request(
        "DELETE", "/api/admin/coupons/SAVE10", headers=admin_headers(client)
    )
    assert response.status_code == 409
    assert "Switch it off instead" in response.json()["detail"]


def test_the_event_page_says_which_types_take_a_code(client: TestClient) -> None:
    tiers = {tier["code"]: tier for tier in client.get("/api/event").json()["tiers"]}
    assert tiers["GENERAL"]["coupon_allowed"] is False
    assert tiers["FANZONE"]["coupon_allowed"] is True
    assert tiers["VIP"]["coupon_allowed"] is True


def test_the_order_email_shows_the_saving(client: TestClient, db: Session) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    order_id = buy(client, tier="VIP", quantity=2, coupon="SAVE10").json()["order_id"]
    client.post(
        f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": next_utr()}
    )
    email = db.execute(
        select(Email).where(Email.order_id == order_id, Email.kind == "order_received")
    ).scalar_one()
    assert "SAVE10" in email.html_preview
    assert "319" in email.html_preview


def test_checking_a_real_code_many_times_is_free(client: TestClient) -> None:
    """Only wrong guesses count, so changing the quantity cannot lock a buyer out."""
    make_coupon(client, code="SAVE10", percent=10)
    for _ in range(coupons_service.MAX_TRIES + 5):
        assert check(client, "SAVE10", tier="VIP", quantity=1).status_code == 200
    # and a wrong guess still works afterwards (it is the first miss)
    assert check(client, "WRONG", tier="VIP", quantity=1).status_code == 404


# --------------------------------------------------------------------------
# Per-type discount ceilings: a code can never take off more than the
# ticket type allows (5% on General Entry, 10% higher up).
# --------------------------------------------------------------------------


@pytest.fixture
def capped_tiers(monkeypatch):
    path = Path(__file__).resolve().parent / "tiers_capped.json"
    monkeypatch.setattr(settings, "tiers_file", str(path), raising=False)
    get_catalogue.cache_clear()
    yield
    get_catalogue.cache_clear()


def test_a_big_code_is_trimmed_to_the_type_ceiling(client, capped_tiers) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    body = check(client, "SAVE10", tier="GENERAL", quantity=2).json()
    # 2 x 699 = 1398. The code says 10%, General Entry allows only 5%.
    assert body["percent_off"] == 5
    assert body["capped_from"] == 10
    assert body["discount"] == 69  # 1398 * 5 // 100 = 69.9 -> 69
    assert body["final_amount"] == 1329


def test_a_small_code_is_left_alone(client, capped_tiers) -> None:
    make_coupon(client, code="SAVE3", percent=3)
    body = check(client, "SAVE3", tier="GENERAL", quantity=2).json()
    assert body["percent_off"] == 3
    assert body["capped_from"] is None
    assert body["discount"] == 41  # 1398 * 3 // 100 = 41.9 -> 41


def test_the_ceiling_also_applies_to_the_real_order(client, capped_tiers) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    order_id = buy(client, tier="GENERAL", quantity=2, coupon="SAVE10").json()["order_id"]
    view = client.get(
        f"/api/orders/{order_id}", params={"phone": BUYER["phone"]}
    ).json()
    assert view["discount"] == 69
    assert view["amount"] == 1329
    assert view["full_amount"] == 1398


def test_a_type_with_a_zero_ceiling_takes_no_code(client, capped_tiers) -> None:
    make_coupon(client, code="SAVE10", percent=10)
    response = check(client, "SAVE10", tier="NOCODE", quantity=1)
    assert response.status_code == 400
    assert "No Code" in response.json()["detail"]


def test_the_event_page_shows_the_mrp_and_the_ceiling(client, capped_tiers) -> None:
    tiers = {tier["code"]: tier for tier in client.get("/api/event").json()["tiers"]}
    assert tiers["GENERAL"]["mrp"] == 999
    assert tiers["GENERAL"]["saving"] == 300
    assert tiers["GENERAL"]["max_discount_percent"] == 5
    assert tiers["GENERAL"]["coupon_allowed"] is True
    assert tiers["NOCODE"]["coupon_allowed"] is False
    offer = client.get("/api/event").json()["offers"][0]
    assert offer["mrp"] == 3199
    assert offer["normal_price"] == 3199
    assert offer["saving"] == 400
