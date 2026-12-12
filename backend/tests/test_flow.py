"""End-to-end tests for the ticket system (section 14 of CLAUDE.md)."""

from __future__ import annotations

import itertools
import re
import threading
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ids import ALPHABET, new_order_id, new_ticket_id
from app.security import ticket_qr_text
from app.models import ORDER_AWAITING_PAYMENT, ORDER_PENDING, Email, Order, ScanLog, Ticket
from app.timeutils import now_utc

ORDER_ID_RE = re.compile(r"^ORD-[A-Z2-9]{6}$")
TICKET_ID_RE = re.compile(r"^TKT-[A-Z2-9]{4}-[A-Z2-9]{4}$")

BUYER = {"name": "Asha Rao", "email": "asha@example.com", "phone": "9876543210"}
UTR = "412345678901"


def make_order(client: TestClient, quantity: int = 2, **overrides) -> dict:
    body = {**BUYER, "quantity": quantity, **overrides}
    response = client.post("/api/orders", json=body)
    assert response.status_code == 201, response.text
    return response.json()


# --------------------------------------------------------------------------
# basics
# --------------------------------------------------------------------------


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


# Section 14, test 1
def test_event_on_empty_db_has_all_seats_free(client: TestClient, test_settings) -> None:
    response = client.get("/api/event")
    assert response.status_code == 200
    body = response.json()
    assert body["seats_left"] == test_settings.total_seats
    assert body["sold_out"] is False
    assert body["name"] == "Test Concert"
    assert body["price"] == test_settings.ticket_price
    assert body["max_per_order"] == test_settings.max_tickets_per_order
    assert body["date"].endswith("+05:30")


# Section 7, rule 5: random IDs from a safe alphabet
def test_ids_are_random_and_readable() -> None:
    assert ORDER_ID_RE.match(new_order_id())
    assert TICKET_ID_RE.match(new_ticket_id())
    assert not set("01OI") & set(ALPHABET)
    assert len({new_order_id() for _ in range(200)}) == 200


# --------------------------------------------------------------------------
# creating an order
# --------------------------------------------------------------------------


# Section 14, test 2
def test_create_order(client: TestClient, db: Session, test_settings) -> None:
    body = make_order(client, quantity=2)

    assert ORDER_ID_RE.match(body["order_id"])
    assert body["amount"] == 2 * test_settings.ticket_price
    assert "am=1000.00" in body["payment"]["upi_link"]
    assert f"tn={body['order_id']}" in body["payment"]["upi_link"]
    assert body["payment"]["upi_qr"].startswith("data:image/png;base64,")
    assert body["payment"]["upi_id"] == test_settings.upi_id

    order = db.get(Order, body["order_id"])
    assert order is not None
    assert order.status == ORDER_AWAITING_PAYMENT
    assert order.utr is None and order.utr_attempts == 0
    # Seats are held straight away
    assert client.get("/api/event").json()["seats_left"] == test_settings.total_seats - 2


# Section 14, test 3: never trust the client for money
def test_amount_sent_by_the_browser_is_ignored(client: TestClient, test_settings) -> None:
    response = client.post(
        "/api/orders",
        json={**BUYER, "quantity": 2, "amount": 1, "price": 1, "ticket_price": 1},
    )
    assert response.status_code == 201
    assert response.json()["amount"] == 2 * test_settings.ticket_price


# Section 14, test 4
def test_bad_quantity(client: TestClient, test_settings) -> None:
    for bad in (0, -3, test_settings.max_tickets_per_order + 1):
        response = client.post("/api/orders", json={**BUYER, "quantity": bad})
        assert response.status_code == 422, bad
        assert isinstance(response.json()["detail"], str)


def test_quantity_more_than_seats_left(client: TestClient, db: Session) -> None:
    db.add(
        Order(
            id="ORD-FULLAA",
            name="Block",
            email="block@example.com",
            phone="9999999999",
            quantity=197,
            amount=197 * 500,
            status=ORDER_PENDING,
            created_at=now_utc(),
            expires_at=now_utc() + timedelta(minutes=30),
        )
    )
    db.commit()

    response = client.post("/api/orders", json={**BUYER, "quantity": 4})
    assert response.status_code == 400
    assert response.json()["detail"] == "Only 3 seats left."


# Section 14, test 5
def test_bad_phone_and_email(client: TestClient) -> None:
    for bad_phone in ("12345", "1234567890", "98765432100", "abcdefghij"):
        response = client.post("/api/orders", json={**BUYER, "phone": bad_phone, "quantity": 1})
        assert response.status_code == 422, bad_phone

    response = client.post("/api/orders", json={**BUYER, "email": "not-an-email", "quantity": 1})
    assert response.status_code == 422

    response = client.post("/api/orders", json={**BUYER, "name": "A", "quantity": 1})
    assert response.status_code == 422


def test_phone_with_plus91_is_accepted(client: TestClient, db: Session) -> None:
    body = make_order(client, quantity=1, phone="+91 98765 43210")
    order = db.get(Order, body["order_id"])
    assert order is not None and order.phone == "9876543210"


# Section 14, test 17
def test_sold_out(client: TestClient, db: Session, test_settings) -> None:
    db.add(
        Order(
            id="ORD-SOLDAA",
            name="Block",
            email="block@example.com",
            phone="9999999999",
            quantity=test_settings.total_seats,
            amount=test_settings.total_seats * 500,
            status=ORDER_PENDING,
            created_at=now_utc(),
            expires_at=now_utc() + timedelta(minutes=30),
        )
    )
    db.commit()

    event = client.get("/api/event").json()
    assert event["seats_left"] == 0 and event["sold_out"] is True

    response = client.post("/api/orders", json={**BUYER, "quantity": 1})
    assert response.status_code == 400
    assert response.json()["detail"] == "Sorry, all tickets are sold out."


# --------------------------------------------------------------------------
# reading an order
# --------------------------------------------------------------------------


def test_get_order_needs_the_right_phone(client: TestClient) -> None:
    order_id = make_order(client, quantity=1)["order_id"]

    ok = client.get(f"/api/orders/{order_id}", params={"phone": BUYER["phone"]})
    assert ok.status_code == 200
    view = ok.json()
    assert view["status"] == ORDER_AWAITING_PAYMENT
    assert view["payment"] is not None and view["ticket"] is None

    wrong = client.get(f"/api/orders/{order_id}", params={"phone": "9000000000"})
    assert wrong.status_code == 404
    assert wrong.json()["detail"] == "Order not found."

    missing = client.get("/api/orders/ORD-ZZZZZZ", params={"phone": BUYER["phone"]})
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Order not found."


# --------------------------------------------------------------------------
# UTR
# --------------------------------------------------------------------------


# Section 14, test 6
def test_submit_utr(client: TestClient, db: Session) -> None:
    order_id = make_order(client, quantity=2)["order_id"]

    short = client.post(f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": "123"})
    assert short.status_code == 422
    assert short.json()["detail"] == "The UPI reference number must be exactly 12 digits."

    letters = client.post(
        f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": "41234567890A"}
    )
    assert letters.status_code == 422

    wrong_phone = client.post(
        f"/api/orders/{order_id}/utr", json={"phone": "9000000000", "utr": UTR}
    )
    assert wrong_phone.status_code == 404

    good = client.post(f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": UTR})
    assert good.status_code == 200
    body = good.json()
    assert body["status"] == ORDER_PENDING
    assert body["payment"] is None and body["ticket"] is None

    order = db.get(Order, order_id)
    assert order is not None
    assert order.utr == UTR and order.utr_submitted_at is not None


def test_the_buyer_only_has_to_say_they_paid(client: TestClient, db: Session) -> None:
    """No reference number is asked for: phone number alone proves the order."""
    order_id = make_order(client, quantity=2)["order_id"]

    wrong_phone = client.post(f"/api/orders/{order_id}/paid", json={"phone": "9000000000"})
    assert wrong_phone.status_code == 404
    assert wrong_phone.json()["detail"] == "Order not found."

    good = client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]})
    assert good.status_code == 200
    body = good.json()
    assert body["status"] == ORDER_PENDING
    assert body["payment"] is None and body["ticket"] is None

    order = db.get(Order, order_id)
    assert order is not None
    assert order.utr is None                  # nothing to type, nothing stored
    assert order.utr_submitted_at is not None  # but we know when they said it


def test_saying_paid_needs_no_body_beyond_the_phone(client: TestClient) -> None:
    """A missing `utr` key is fine; an empty string is fine too."""
    first = make_order(client, quantity=1)["order_id"]
    assert client.post(f"/api/orders/{first}/paid", json={"phone": BUYER["phone"]}).status_code == 200

    second = make_order(client, quantity=1, email="b@example.com")["order_id"]
    blank = client.post(f"/api/orders/{second}/paid", json={"phone": BUYER["phone"], "utr": ""})
    assert blank.status_code == 200


def test_saying_paid_twice_is_refused(client: TestClient) -> None:
    order_id = make_order(client, quantity=1)["order_id"]
    assert client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]}).status_code == 200

    again = client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]})
    assert again.status_code == 409
    assert "already told us you paid" in again.json()["detail"]


def test_two_buyers_can_both_say_they_paid(client: TestClient) -> None:
    """With no reference number there is nothing to collide on."""
    first = make_order(client, quantity=1)["order_id"]
    second = make_order(client, quantity=1, email="b@example.com")["order_id"]
    assert client.post(f"/api/orders/{first}/paid", json={"phone": BUYER["phone"]}).status_code == 200
    assert client.post(f"/api/orders/{second}/paid", json={"phone": BUYER["phone"]}).status_code == 200


def test_saying_paid_on_an_expired_order(client: TestClient, db: Session) -> None:
    order_id = make_order(client, quantity=1)["order_id"]
    order = db.get(Order, order_id)
    assert order is not None
    order.expires_at = now_utc() - timedelta(minutes=1)
    db.commit()

    response = client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]})
    assert response.status_code == 410


def test_the_order_email_goes_out_without_a_reference(client: TestClient, db: Session) -> None:
    order_id = make_order(client, quantity=1)["order_id"]
    client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]})

    email = db.execute(
        select(Email).where(Email.order_id == order_id, Email.kind == "order_received")
    ).scalar_one()
    assert "UTR" not in email.html_preview
    assert "Reference" not in email.html_preview
    assert "name" in email.html_preview or "phone number" in email.html_preview


def test_utr_on_an_order_that_is_already_pending(client: TestClient) -> None:
    order_id = make_order(client, quantity=1)["order_id"]
    first = client.post(f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": UTR})
    assert first.status_code == 200

    again = client.post(
        f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": "412345678999"}
    )
    assert again.status_code == 409


# Section 14, test 7
def test_same_utr_on_a_second_order(client: TestClient) -> None:
    first_id = make_order(client, quantity=1)["order_id"]
    client.post(f"/api/orders/{first_id}/utr", json={"phone": BUYER["phone"], "utr": UTR})

    second_id = make_order(client, quantity=1, email="b@example.com")["order_id"]
    response = client.post(
        f"/api/orders/{second_id}/utr", json={"phone": BUYER["phone"], "utr": UTR}
    )
    assert response.status_code == 409
    assert response.json()["detail"] == (
        "This UPI reference number is already used for another order."
    )


def test_too_many_utr_tries(client: TestClient, db: Session) -> None:
    taken_id = make_order(client, quantity=1)["order_id"]
    client.post(f"/api/orders/{taken_id}/utr", json={"phone": BUYER["phone"], "utr": UTR})

    order_id = make_order(client, quantity=1, email="c@example.com")["order_id"]
    for _ in range(5):
        response = client.post(
            f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": UTR}
        )
        assert response.status_code == 409

    blocked = client.post(
        f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": "412345678955"}
    )
    assert blocked.status_code == 429

    db.expire_all()
    order = db.get(Order, order_id)
    assert order is not None and order.utr_attempts == 5


# Section 14, test 8
def test_expired_order(client: TestClient, db: Session, test_settings) -> None:
    order_id = make_order(client, quantity=3)["order_id"]
    assert client.get("/api/event").json()["seats_left"] == test_settings.total_seats - 3

    order = db.get(Order, order_id)
    assert order is not None
    order.expires_at = now_utc() - timedelta(minutes=1)
    db.commit()

    response = client.post(f"/api/orders/{order_id}/utr", json={"phone": BUYER["phone"], "utr": UTR})
    assert response.status_code == 410
    assert response.json()["detail"] == "This order has expired. Please place a new order."

    # The seats are free again
    assert client.get("/api/event").json()["seats_left"] == test_settings.total_seats
    db.expire_all()
    order = db.get(Order, order_id)
    assert order is not None and order.status == "expired"


# --------------------------------------------------------------------------
# staff login and roles
# --------------------------------------------------------------------------


def login(client: TestClient, username: str, password: str) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def admin_headers(client: TestClient) -> dict[str, str]:
    return login(client, "admin", "admin-test-pass")


def gate_headers(client: TestClient) -> dict[str, str]:
    return login(client, "gate", "gate-test-pass")


_utr_counter = itertools.count(1)


def next_utr() -> str:
    """A different valid 12-digit UTR every time (they must be unique)."""
    return f"4000{next(_utr_counter):08d}"


def pending_order(client: TestClient, quantity: int = 2, **overrides) -> str:
    """Make an order and say it is paid, so it is waiting for the operator.

    This is the real buyer flow: no reference number is typed. Pass
    `utr="412345678901"` to go through the old route instead, which a browser
    holding the old page still uses.
    """
    utr = overrides.pop("utr", None)
    order_id = make_order(client, quantity=quantity, **overrides)["order_id"]
    phone = overrides.get("phone", BUYER["phone"])
    body = {"phone": phone} if utr is None else {"phone": phone, "utr": utr}
    response = client.post(f"/api/orders/{order_id}/paid", json=body)
    assert response.status_code == 200, response.text
    return order_id


def test_login(client: TestClient) -> None:
    body = client.post(
        "/api/auth/login", json={"username": "admin", "password": "admin-test-pass"}
    ).json()
    assert body["role"] == "admin" and body["username"] == "admin" and body["token"]

    for username, password in (
        ("admin", "wrong"),
        ("nobody", "admin-test-pass"),
        ("gate", "admin-test-pass"),
    ):
        response = client.post(
            "/api/auth/login", json={"username": username, "password": password}
        )
        assert response.status_code == 401, (username, password)
        assert response.json()["detail"] == "Wrong username or password."


# Section 14, test 9
def test_admin_endpoints_need_the_admin_role(client: TestClient) -> None:
    assert client.get("/api/admin/stats").status_code == 401
    assert client.get("/api/admin/stats", headers={"Authorization": "Bearer nonsense"}).status_code == 401
    assert client.get("/api/admin/stats", headers=gate_headers(client)).status_code == 403
    assert client.get("/api/admin/stats", headers=admin_headers(client)).status_code == 200


def test_expired_token_is_refused(client: TestClient) -> None:
    import jwt

    from app.config import settings as live_settings

    stale = jwt.encode(
        {"sub": "admin", "role": "admin", "exp": 1_000_000_000},
        live_settings.jwt_secret,
        algorithm="HS256",
    )
    response = client.get("/api/admin/stats", headers={"Authorization": f"Bearer {stale}"})
    assert response.status_code == 401
    assert "log in" in response.json()["detail"].lower()


def test_token_signed_with_another_secret_is_refused(client: TestClient) -> None:
    import jwt

    forged = jwt.encode({"sub": "admin", "role": "admin", "exp": 4_000_000_000}, "not-the-secret")
    response = client.get("/api/admin/stats", headers={"Authorization": f"Bearer {forged}"})
    assert response.status_code == 401


# --------------------------------------------------------------------------
# approve and reject
# --------------------------------------------------------------------------


# Section 14, test 10
def test_approve_makes_exactly_one_ticket(client: TestClient, db: Session) -> None:
    order_id = pending_order(client, quantity=2)
    headers = admin_headers(client)

    first = client.post(f"/api/admin/orders/{order_id}/approve", headers=headers)
    assert first.status_code == 200, first.text
    row = first.json()
    assert row["status"] == "approved"
    assert TICKET_ID_RE.match(row["ticket_id"])
    assert row["ticket_status"] == "unused"
    assert row["qr_text"].startswith(row["ticket_id"] + ".")
    assert row["decided_by"] == "admin" and row["decided_at"]

    again = client.post(f"/api/admin/orders/{order_id}/approve", headers=headers)
    assert again.status_code == 409

    db.expire_all()
    tickets = db.query(Ticket).filter(Ticket.order_id == order_id).all()
    assert len(tickets) == 1
    assert tickets[0].seats == 2


# Section 14, test 11
def test_approve_only_works_on_pending_orders(client: TestClient) -> None:
    headers = admin_headers(client)

    waiting_id = make_order(client, quantity=1)["order_id"]
    assert client.post(f"/api/admin/orders/{waiting_id}/approve", headers=headers).status_code == 409

    rejected_id = pending_order(client, quantity=1, email="r@example.com")
    client.post(
        f"/api/admin/orders/{rejected_id}/reject",
        headers=headers,
        json={"reason": "UTR not found in bank"},
    )
    assert client.post(f"/api/admin/orders/{rejected_id}/approve", headers=headers).status_code == 409

    assert client.post("/api/admin/orders/ORD-ZZZZZZ/approve", headers=headers).status_code == 404


def test_the_operator_can_note_the_bank_reference(client: TestClient, db: Session) -> None:
    """The buyer never types it; the operator may copy it from their bank app."""
    headers = admin_headers(client)
    order_id = pending_order(client, quantity=1)
    assert db.get(Order, order_id).utr is None

    response = client.post(
        f"/api/admin/orders/{order_id}/approve", headers=headers, json={"utr": "412345678901"}
    )
    assert response.status_code == 200
    assert response.json()["utr"] == "412345678901"
    db.expire_all()
    assert db.get(Order, order_id).utr == "412345678901"


def test_approving_without_a_reference_still_works(client: TestClient, db: Session) -> None:
    headers = admin_headers(client)
    order_id = pending_order(client, quantity=1)
    assert client.post(f"/api/admin/orders/{order_id}/approve", headers=headers).status_code == 200
    db.expire_all()
    assert db.get(Order, order_id).utr is None


def test_the_same_reference_cannot_be_noted_on_two_orders(
    client: TestClient, db: Session
) -> None:
    """One bank payment cannot be used to approve two orders."""
    headers = admin_headers(client)
    first = pending_order(client, quantity=1)
    client.post(
        f"/api/admin/orders/{first}/approve", headers=headers, json={"utr": "412345678901"}
    )

    second = pending_order(client, quantity=1, email="b@example.com")
    clash = client.post(
        f"/api/admin/orders/{second}/approve", headers=headers, json={"utr": "412345678901"}
    )
    assert clash.status_code == 409
    assert "already used for another order" in clash.json()["detail"]

    # and the clash stopped the approve: no ticket was made
    db.expire_all()
    order = db.get(Order, second)
    assert order is not None and order.status == ORDER_PENDING and order.ticket is None


def test_a_bad_reference_from_the_operator_is_refused(client: TestClient) -> None:
    headers = admin_headers(client)
    order_id = pending_order(client, quantity=1)
    bad = client.post(
        f"/api/admin/orders/{order_id}/approve", headers=headers, json={"utr": "123"}
    )
    assert bad.status_code == 422


# Section 14, test 12
def test_reject(client: TestClient, db: Session, test_settings) -> None:
    order_id = pending_order(client, quantity=3)
    headers = admin_headers(client)

    response = client.post(
        f"/api/admin/orders/{order_id}/reject",
        headers=headers,
        json={"reason": "Amount does not match"},
    )
    assert response.status_code == 200
    row = response.json()
    assert row["status"] == "rejected"
    assert row["reject_reason"] == "Amount does not match"
    assert row["decided_by"] == "admin"
    assert row["ticket_id"] is None

    db.expire_all()
    assert db.query(Ticket).count() == 0
    # Rejected orders free their seats again
    assert client.get("/api/event").json()["seats_left"] == test_settings.total_seats

    again = client.post(
        f"/api/admin/orders/{order_id}/reject", headers=headers, json={"reason": "Other"}
    )
    assert again.status_code == 409


# Section 14, test 16 (buyer side of an approved order)
def test_buyer_sees_the_ticket_qr_after_approval(client: TestClient) -> None:
    order_id = pending_order(client, quantity=2)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client))

    view = client.get(f"/api/orders/{order_id}", params={"phone": BUYER["phone"]})
    assert view.status_code == 200
    body = view.json()
    assert body["status"] == "approved"
    assert body["payment"] is None
    assert body["ticket"]["qr_png"].startswith("data:image/png;base64,")
    assert body["ticket"]["seats"] == 2
    assert body["ticket"]["status"] == "unused"

    assert client.get(f"/api/orders/{order_id}", params={"phone": "9000000000"}).status_code == 404


# --------------------------------------------------------------------------
# dashboard list and stats
# --------------------------------------------------------------------------


def test_orders_list_filter_search_and_order(client: TestClient) -> None:
    headers = admin_headers(client)
    first = pending_order(client, quantity=1, email="one@example.com")
    second = pending_order(client, quantity=1, email="two@example.com", name="Bhanu Singh")

    pending = client.get("/api/admin/orders", params={"status": "pending"}, headers=headers).json()
    assert [row["order_id"] for row in pending] == [first, second]  # oldest first

    client.post(f"/api/admin/orders/{first}/approve", headers=headers)
    approved = client.get(
        "/api/admin/orders", params={"status": "approved"}, headers=headers
    ).json()
    assert len(approved) == 1 and approved[0]["order_id"] == first
    assert approved[0]["qr_text"]

    found = client.get("/api/admin/orders", params={"q": "Bhanu"}, headers=headers).json()
    assert [row["order_id"] for row in found] == [second]

    by_id = client.get("/api/admin/orders", params={"q": second[-4:]}, headers=headers).json()
    assert [row["order_id"] for row in by_id] == [second]

    everything = client.get("/api/admin/orders", headers=headers).json()
    assert len(everything) == 2


def test_stats(client: TestClient, test_settings) -> None:
    headers = admin_headers(client)
    approved_id = pending_order(client, quantity=2, email="a@example.com")
    client.post(f"/api/admin/orders/{approved_id}/approve", headers=headers)
    pending_order(client, quantity=3, email="b@example.com")        # pending
    make_order(client, quantity=1, email="c@example.com")           # awaiting payment

    stats = client.get("/api/admin/stats", headers=headers).json()
    assert stats["total_seats"] == test_settings.total_seats
    assert stats["sold_seats"] == 2
    assert stats["held_seats"] == 4
    assert stats["seats_left"] == test_settings.total_seats - 6
    assert stats["pending_orders"] == 1
    assert stats["revenue"] == 2 * test_settings.ticket_price
    assert stats["checked_in_seats"] == 0


# Section 7, rule 7: a double click must never make two tickets
def test_eight_simultaneous_approve_clicks_make_one_ticket(client: TestClient, db: Session) -> None:
    order_id = pending_order(client, quantity=2)
    headers = admin_headers(client)

    results: list[int] = []
    lock = threading.Lock()
    start = threading.Barrier(8)

    def click() -> None:
        start.wait()
        code = client.post(f"/api/admin/orders/{order_id}/approve", headers=headers).status_code
        with lock:
            results.append(code)

    threads = [threading.Thread(target=click) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results.count(200) == 1, results
    assert set(results) <= {200, 409}, results
    db.expire_all()
    assert db.query(Ticket).filter(Ticket.order_id == order_id).count() == 1


# --------------------------------------------------------------------------
# emails (section 9) and the ticket image
# --------------------------------------------------------------------------


def emails(db: Session, kind: str | None = None) -> list[Email]:
    db.expire_all()
    query = db.query(Email)
    if kind:
        query = query.filter(Email.kind == kind)
    return query.order_by(Email.id).all()


# Section 14, test 6 (email part)
def test_utr_creates_one_order_received_email(client: TestClient, db: Session) -> None:
    order_id = pending_order(client, quantity=2, utr=UTR)

    rows = emails(db)
    assert len(rows) == 1
    row = rows[0]
    assert row.kind == "order_received"
    assert row.order_id == order_id
    assert row.to_address == BUYER["email"]
    assert row.subject == f"We got your order {order_id}"
    assert row.status == "saved"            # outbox mode: nothing was really sent
    assert "₹1,000" in row.html_preview
    assert UTR in row.html_preview          # the UTR is shown back to the buyer


# Section 14, test 10 (email part)
def test_approve_sends_the_ticket_email(client: TestClient, db: Session) -> None:
    order_id = pending_order(client, quantity=2)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client))

    ticket_emails = emails(db, "ticket")
    assert len(ticket_emails) == 1
    row = ticket_emails[0]
    assert row.order_id == order_id
    assert "Your ticket for Test Concert" in row.subject
    assert "data:image/png;base64," in row.html_preview   # QR shows in the browser
    assert "Seats: 2" in row.html_preview or ">2<" in row.html_preview


# Section 14, test 12 (email part)
def test_reject_sends_the_rejected_email_and_makes_no_ticket(
    client: TestClient, db: Session
) -> None:
    order_id = pending_order(client, quantity=1)
    client.post(
        f"/api/admin/orders/{order_id}/reject",
        headers=admin_headers(client),
        json={"reason": "UTR not found in bank"},
    )

    rejected = emails(db, "rejected")
    assert len(rejected) == 1
    assert rejected[0].subject == f"Payment not found for order {order_id}"
    assert "UTR not found in bank" in rejected[0].html_preview
    assert db.query(Ticket).count() == 0


def test_resend_ticket(client: TestClient, db: Session) -> None:
    headers = admin_headers(client)
    order_id = pending_order(client, quantity=1)

    not_yet = client.post(f"/api/admin/orders/{order_id}/resend-ticket", headers=headers)
    assert not_yet.status_code == 409

    client.post(f"/api/admin/orders/{order_id}/approve", headers=headers)
    assert len(emails(db, "ticket")) == 1

    again = client.post(f"/api/admin/orders/{order_id}/resend-ticket", headers=headers)
    assert again.status_code == 200
    assert BUYER["email"] in again.json()["detail"]
    assert len(emails(db, "ticket")) == 2

    missing = client.post("/api/admin/orders/ORD-ZZZZZZ/resend-ticket", headers=headers)
    assert missing.status_code == 404


def test_emails_api(client: TestClient) -> None:
    headers = admin_headers(client)
    order_id = pending_order(client, quantity=1)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=headers)

    assert client.get("/api/admin/emails").status_code == 401
    assert client.get("/api/admin/emails", headers=gate_headers(client)).status_code == 403

    listing = client.get("/api/admin/emails", headers=headers).json()
    assert [row["kind"] for row in listing] == ["ticket", "order_received"]  # newest first
    assert "html_preview" not in listing[0]

    one = client.get(f"/api/admin/emails/{listing[0]['id']}", headers=headers).json()
    assert one["html_preview"].startswith("<!doctype html>")

    assert client.get("/api/admin/emails/9999", headers=headers).status_code == 404


def test_ticket_png_download(client: TestClient) -> None:
    order_id = pending_order(client, quantity=2)

    too_early = client.get(f"/api/orders/{order_id}/ticket.png", params={"phone": BUYER["phone"]})
    assert too_early.status_code == 409

    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client))

    response = client.get(f"/api/orders/{order_id}/ticket.png", params={"phone": BUYER["phone"]})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert "attachment; filename=\"ticket-TKT-" in response.headers["content-disposition"]
    assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(response.content) > 2000

    wrong = client.get(f"/api/orders/{order_id}/ticket.png", params={"phone": "9000000000"})
    assert wrong.status_code == 404


def test_real_email_message_has_text_html_and_an_attached_qr(client: TestClient, db: Session) -> None:
    from app.services.mailer import QR_CID, _as_message, build_ticket

    order_id = pending_order(client, quantity=2)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client))
    db.expire_all()
    order = db.get(Order, order_id)
    ticket = db.query(Ticket).filter(Ticket.order_id == order_id).one()

    built = build_ticket(order, ticket)
    assert f"cid:{QR_CID}" in built.html_send          # real mail apps block data: images
    assert "data:image/png;base64," in built.html_preview

    message = _as_message(built)
    types = {part.get_content_type() for part in message.walk()}
    assert {"text/plain", "text/html", "image/png"} <= types
    attachments = [part.get_filename() for part in message.iter_attachments() if part.get_filename()]
    assert attachments == [f"ticket-{ticket.id}.png"]


def test_smtp_mode_records_sent_and_failed(client: TestClient, db: Session, monkeypatch) -> None:
    from app.config import settings as live_settings
    from app.services import mailer

    monkeypatch.setattr(live_settings, "email_mode", "smtp")

    sent: list[str] = []
    monkeypatch.setattr(mailer, "_send_over_smtp", lambda built: sent.append(built.subject))
    good_id = pending_order(client, quantity=1, email="good@example.com")
    assert len(sent) == 1
    assert emails(db)[-1].status == "sent"

    def boom(_built) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(mailer, "_send_over_smtp", boom)
    pending_order(client, quantity=1, email="bad@example.com")
    failed = emails(db)[-1]
    assert failed.status == "failed"
    assert "connection refused" in (failed.error or "")
    # A failed email must not break the request itself
    assert client.get(f"/api/orders/{good_id}", params={"phone": BUYER["phone"]}).status_code == 200


# --------------------------------------------------------------------------
# the gate (section 7 rule 6, section 14 tests 13-15 and 18)
# --------------------------------------------------------------------------


def approved_ticket(client: TestClient, quantity: int = 2, **overrides) -> dict:
    """Make an order, pay it, approve it, and return the admin row."""
    order_id = pending_order(client, quantity=quantity, **overrides)
    response = client.post(
        f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client)
    )
    assert response.status_code == 200, response.text
    return response.json()


def scan(client: TestClient, qr_text: str, headers: dict[str, str] | None = None) -> dict:
    response = client.post(
        "/api/gate/scan",
        json={"qr_text": qr_text},
        headers=headers if headers is not None else gate_headers(client),
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_gate_needs_a_token(client: TestClient) -> None:
    assert client.post("/api/gate/scan", json={"qr_text": "x"}).status_code == 401
    # Admins may scan too
    row = approved_ticket(client, quantity=1)
    assert scan(client, row["qr_text"], headers=admin_headers(client))["result"] == "VALID"


# Section 14, test 13
def test_first_scan_is_valid_and_the_second_is_already_used(
    client: TestClient, db: Session
) -> None:
    row = approved_ticket(client, quantity=2)

    first = scan(client, row["qr_text"])
    assert first["result"] == "VALID"
    assert first["message"] == "Valid ticket. Let them in."
    assert first["name"] == BUYER["name"]
    assert first["seats"] == 2
    assert first["ticket_id"] == row["ticket_id"]
    assert first["used_at"]

    second = scan(client, row["qr_text"])
    assert second["result"] == "ALREADY_USED"
    assert second["message"].startswith("Already used at ")
    assert "(by gate)" in second["message"]
    assert second["used_at"] == first["used_at"]

    db.expire_all()
    ticket = db.query(Ticket).filter(Ticket.id == row["ticket_id"]).one()
    assert ticket.status == "used" and ticket.scanned_by == "gate"


# Section 14, test 14
def test_fake_qr_codes(client: TestClient) -> None:
    row = approved_ticket(client, quantity=1)
    ticket_id, signature = row["qr_text"].split(".")

    changed_signature = f"{ticket_id}.{'0' * len(signature)}"
    unknown_but_signed = ticket_qr_text("TKT-ZZZZ-ZZZZ")

    for bad in (
        changed_signature,          # signature edited
        unknown_but_signed,         # signed right, no such ticket
        "hello world",              # random text
        "TKT-8F3K-29QX",            # no signature at all
        "TKT-8F3K-29QX.a.b",        # wrong shape
        "https://example.com",      # some other QR code
    ):
        answer = scan(client, bad)
        assert answer["result"] == "FAKE", bad
        assert answer["message"] == "Fake or unknown ticket. Do not allow."
        assert answer["ticket_id"] is None

    # The real ticket still works afterwards
    assert scan(client, row["qr_text"])["result"] == "VALID"


# Section 14, test 15
def test_cancelled_ticket(client: TestClient, db: Session) -> None:
    headers = admin_headers(client)
    row = approved_ticket(client, quantity=1)

    cancelled = client.post(
        f"/api/admin/tickets/{row['ticket_id']}/cancel",
        headers=headers,
        json={"reason": "Refund given"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["cancel_reason"] == "Refund given"

    answer = scan(client, row["qr_text"])
    assert answer["result"] == "CANCELLED"
    assert answer["message"] == "This ticket was cancelled."

    again = client.post(
        f"/api/admin/tickets/{row['ticket_id']}/cancel",
        headers=headers,
        json={"reason": "Refund given"},
    )
    assert again.status_code == 409

    assert client.post(
        "/api/admin/tickets/TKT-ZZZZ-ZZZZ/cancel", headers=headers, json={"reason": "Refund given"}
    ).status_code == 404


def test_a_used_ticket_cannot_be_cancelled(client: TestClient) -> None:
    row = approved_ticket(client, quantity=1)
    scan(client, row["qr_text"])

    response = client.post(
        f"/api/admin/tickets/{row['ticket_id']}/cancel",
        headers=admin_headers(client),
        json={"reason": "Too late"},
    )
    assert response.status_code == 409
    assert "already used" in response.json()["detail"].lower()


# Section 14, test 18
def test_every_scan_is_logged(client: TestClient, db: Session) -> None:
    headers = admin_headers(client)
    row = approved_ticket(client, quantity=2)

    scan(client, row["qr_text"])        # VALID
    scan(client, row["qr_text"])        # ALREADY_USED
    scan(client, "rubbish")             # FAKE

    db.expire_all()
    assert db.query(ScanLog).count() == 3

    log = client.get("/api/admin/scans", headers=headers).json()
    assert [entry["result"] for entry in log] == ["FAKE", "ALREADY_USED", "VALID"]  # newest first
    assert log[0]["ticket_id"] is None and log[0]["raw_text"] == "rubbish"
    assert log[2]["ticket_id"] == row["ticket_id"]
    assert all(entry["scanned_by"] == "gate" for entry in log)

    assert client.get("/api/admin/scans", params={"limit": 2}, headers=headers).json().__len__() == 2
    assert client.get("/api/admin/scans").status_code == 401
    assert client.get("/api/admin/scans", headers=gate_headers(client)).status_code == 403


def test_long_qr_text_is_cut_to_200_characters(client: TestClient, db: Session) -> None:
    scan(client, "x" * 400)
    db.expire_all()
    assert len(db.query(ScanLog).one().raw_text) == 200


def test_checked_in_seats_show_in_stats(client: TestClient) -> None:
    headers = admin_headers(client)
    row = approved_ticket(client, quantity=3)
    assert client.get("/api/admin/stats", headers=headers).json()["checked_in_seats"] == 0

    scan(client, row["qr_text"])
    stats = client.get("/api/admin/stats", headers=headers).json()
    assert stats["checked_in_seats"] == 3

    orders = client.get("/api/admin/orders", params={"status": "approved"}, headers=headers).json()
    assert orders[0]["ticket_status"] == "used"
    assert orders[0]["checked_in_at"]


# Section 7, rule 6: two gates scanning the same QR at the same moment
def test_eight_simultaneous_scans_let_exactly_one_person_in(
    client: TestClient, db: Session
) -> None:
    row = approved_ticket(client, quantity=1)
    headers = gate_headers(client)

    results: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(8)

    def scan_now() -> None:
        start.wait()
        answer = client.post(
            "/api/gate/scan", json={"qr_text": row["qr_text"]}, headers=headers
        ).json()
        with lock:
            results.append(answer["result"])

    threads = [threading.Thread(target=scan_now) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results.count("VALID") == 1, results
    assert set(results) <= {"VALID", "ALREADY_USED"}, results
    db.expire_all()
    assert db.query(ScanLog).count() == 8


def test_the_api_docs_build(client: TestClient) -> None:
    """A badly declared body breaks /docs without breaking any endpoint."""
    response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/api/orders/{order_id}/paid" in paths
    # the old route is still served, just hidden from the docs
    assert "/api/orders/{order_id}/utr" not in paths


# --------------------------------------------------------------------------
# the email address is optional
# --------------------------------------------------------------------------


def no_email_buyer(**extra) -> dict:
    """The booking form with the email box left empty."""
    return {"name": BUYER["name"], "phone": BUYER["phone"], "quantity": 1, **extra}


def test_an_order_can_be_made_with_no_email(client: TestClient, db: Session) -> None:
    response = client.post("/api/orders", json=no_email_buyer())
    assert response.status_code == 201, response.text
    order_id = response.json()["order_id"]

    order = db.execute(select(Order).where(Order.id == order_id)).scalar_one()
    assert order.email is None

    view = client.get(f"/api/orders/{order_id}", params={"phone": BUYER["phone"]}).json()
    assert view["email"] is None


def test_an_empty_email_box_is_the_same_as_none(client: TestClient, db: Session) -> None:
    """A browser that posts "" must not store an empty string."""
    for blank in ("", "   "):
        response = client.post("/api/orders", json=no_email_buyer(email=blank))
        assert response.status_code == 201, response.text
        order = db.execute(
            select(Order).where(Order.id == response.json()["order_id"])
        ).scalar_one()
        assert order.email is None


def test_a_wrong_email_is_still_refused(client: TestClient) -> None:
    """Optional does not mean anything goes."""
    response = client.post("/api/orders", json=no_email_buyer(email="not-an-address"))
    assert response.status_code == 422


def test_no_email_means_no_email_is_sent(client: TestClient, db: Session) -> None:
    """Nothing to send, and no row claiming we sent something."""
    order_id = client.post("/api/orders", json=no_email_buyer()).json()["order_id"]
    assert client.post(
        f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]}
    ).status_code == 200
    assert client.post(
        f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client)
    ).status_code == 200

    db.expire_all()
    assert db.query(Ticket).filter(Ticket.order_id == order_id).count() == 1
    assert db.query(Email).filter(Email.order_id == order_id).count() == 0


def test_a_buyer_with_no_email_still_gets_the_ticket(client: TestClient) -> None:
    """The My ticket page is the whole delivery route for them."""
    order_id = client.post("/api/orders", json=no_email_buyer()).json()["order_id"]
    client.post(f"/api/orders/{order_id}/paid", json={"phone": BUYER["phone"]})
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client))

    view = client.get(f"/api/orders/{order_id}", params={"phone": BUYER["phone"]}).json()
    assert view["status"] == "approved"
    assert view["ticket"]["qr_png"].startswith("data:image/png;base64,")

    png = client.get(f"/api/orders/{order_id}/ticket.png", params={"phone": BUYER["phone"]})
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"


def test_an_order_with_an_email_still_gets_one(client: TestClient, db: Session) -> None:
    """The ordinary path must not have been broken by making it optional."""
    order_id = pending_order(client, quantity=1)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client))
    db.expire_all()
    kinds = {
        row.kind for row in db.query(Email).filter(Email.order_id == order_id).all()
    }
    assert kinds == {"order_received", "ticket"}
