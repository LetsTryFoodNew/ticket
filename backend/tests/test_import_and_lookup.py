"""Bringing buyers in from a spreadsheet, and buyers finding their own ticket."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.import_buyers import main as import_main
from app.import_buyers import read_file, tidy_phone, write_rows
from app.models import ORDER_APPROVED, Order, Ticket
from app.services import lookup
from tests.test_flow import admin_headers, next_utr, pending_order

GOOD_CSV = """Name,Mobile,Email,Qty
Riya Sharma,9876543210,riya@example.com,2
Arun Nair,+91 90000 00001,arun@example.com,1
Meena Iyer,09000000002,meena@example.com,3
"""


@pytest.fixture(autouse=True)
def clear_rate_limit():
    lookup.forget_tries()
    yield
    lookup.forget_tries()


def write_csv(tmp_path: Path, text: str, name: str = "buyers.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# reading the file
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "given,expected",
    [
        ("9876543210", "9876543210"),
        ("+91 98765 43210", "9876543210"),
        ("09876543210", "9876543210"),
        ("91-98765-43210", "9876543210"),
        ("(98765) 43210", "9876543210"),
    ],
)
def test_messy_phone_numbers_are_tidied(given: str, expected: str) -> None:
    assert tidy_phone(given) == expected


def test_reads_a_good_file(tmp_path: Path, db: Session) -> None:
    report = read_file(write_csv(tmp_path, GOOD_CSV), db)
    assert report.problems == []
    assert len(report.good) == 3
    assert report.seats == 6
    assert [row.phone for row in report.good] == ["9876543210", "9000000001", "9000000002"]
    # amount is worked out from the ticket price when the file has no amount
    assert report.good[0].amount == settings.ticket_price * 2


def test_column_names_can_be_spelt_differently(tmp_path: Path, db: Session) -> None:
    other = "Customer Name,Phone Number,Email Address,No of tickets\nX Y,9876543210,x@example.com,2\n"
    report = read_file(write_csv(tmp_path, other), db)
    assert report.problems == [] and len(report.good) == 1


def test_a_missing_column_is_explained(tmp_path: Path, db: Session) -> None:
    report = read_file(write_csv(tmp_path, "Name,Qty\nRiya,2\n"), db)
    assert report.good == []
    assert "phone" in report.problems[0] and "email" in report.problems[0]


def test_bad_rows_are_listed_with_their_line_number(tmp_path: Path, db: Session) -> None:
    messy = (
        "Name,Phone,Email,Qty\n"
        "Good Person,9876543210,good@example.com,1\n"
        "Bad Phone,12345,bad@example.com,1\n"
        "Bad Email,9876543211,not-an-email,1\n"
        "Bad Qty,9876543212,q@example.com,zero\n"
        ",,,\n"
    )
    report = read_file(write_csv(tmp_path, messy), db)
    assert len(report.good) == 1
    assert len(report.problems) == 3
    assert "line 3" in report.problems[0] and "not a 10-digit" in report.problems[0]
    assert "line 4" in report.problems[1] and "email" in report.problems[1]
    assert "line 5" in report.problems[2]


# --------------------------------------------------------------------------
# writing the rows
# --------------------------------------------------------------------------


def test_import_makes_approved_orders_with_tickets(tmp_path: Path, db: Session) -> None:
    report = read_file(write_csv(tmp_path, GOOD_CSV), db)
    made = write_rows(db, report.good)
    assert len(made) == 3

    orders = db.execute(select(Order)).scalars().all()
    assert len(orders) == 3
    assert {order.status for order in orders} == {ORDER_APPROVED}
    assert all(order.decided_by == "import" for order in orders)
    assert db.query(Ticket).count() == 3
    seats = {ticket.order_id: ticket.seats for ticket in db.query(Ticket).all()}
    assert sorted(seats.values()) == [1, 2, 3]


def test_running_the_same_file_twice_makes_nothing_new(tmp_path: Path, db: Session) -> None:
    path = write_csv(tmp_path, GOOD_CSV)
    write_rows(db, read_file(path, db).good)
    assert db.query(Ticket).count() == 3

    second = read_file(path, db)
    assert second.good == []
    assert len(second.already_in) == 3
    assert db.query(Ticket).count() == 3   # nobody got a second ticket


def test_a_repeated_reference_inside_one_file_is_refused(tmp_path: Path, db: Session) -> None:
    same_ref = (
        "Booking ID,Name,Phone,Email,Qty\n"
        "B1,Riya,9876543210,riya@example.com,1\n"
        "B1,Riya Again,9876543211,riya2@example.com,1\n"
    )
    report = read_file(write_csv(tmp_path, same_ref), db)
    assert len(report.good) == 1
    assert "appears twice" in report.problems[0]


def test_duplicate_utr_in_the_file_does_not_break_the_import(tmp_path: Path, db: Session) -> None:
    same_utr = (
        "Name,Phone,Email,Qty,UTR\n"
        "A A,9876543210,a@example.com,1,412345678901\n"
        "B B,9876543211,b@example.com,1,412345678901\n"
    )
    report = read_file(write_csv(tmp_path, same_utr), db)
    write_rows(db, report.good)
    orders = db.execute(select(Order).order_by(Order.name)).scalars().all()
    assert len(orders) == 2
    assert orders[0].utr == "412345678901"
    assert orders[1].utr is None   # the second one keeps its ticket, loses the UTR


def test_dry_run_writes_nothing(tmp_path: Path, db: Session, capsys) -> None:
    path = write_csv(tmp_path, GOOD_CSV)
    assert import_main([str(path)]) == 0
    assert db.query(Order).count() == 0
    assert "only a look" in capsys.readouterr().out


def use_catalogue(tmp_path: Path, monkeypatch, seats: int) -> None:
    """Point the app at a one-type catalogue with this many seats."""
    from app.tiers import get_catalogue

    path = tmp_path / f"tiers-{seats}.json"
    path.write_text(
        json.dumps(
            {"tiers": [{"code": "GENERAL", "name": "Entry", "price": 500, "seats": seats}],
             "offers": []}
        )
    )
    monkeypatch.setattr(settings, "tiers_file", str(path), raising=False)
    get_catalogue.cache_clear()


def test_commit_writes_and_refuses_to_overfill_the_venue(
    tmp_path: Path, db: Session, capsys, monkeypatch
) -> None:
    use_catalogue(tmp_path, monkeypatch, seats=4)
    path = write_csv(tmp_path, GOOD_CSV)      # 6 seats, only 4 exist
    assert import_main([str(path), "--commit"]) == 1
    assert db.query(Order).count() == 0
    out = capsys.readouterr().out
    assert "STOP" in out
    assert "tiers.json" in out          # tells you exactly what to raise

    use_catalogue(tmp_path, monkeypatch, seats=200)
    assert import_main([str(path), "--commit"]) == 0
    db.expire_all()
    assert db.query(Order).count() == 3


# --------------------------------------------------------------------------
# the buyer finding their own ticket
# --------------------------------------------------------------------------


def imported(client: TestClient, db: Session, tmp_path: Path) -> None:
    write_rows(db, read_file(write_csv(tmp_path, GOOD_CSV), db).good)


def test_find_ticket_with_phone_and_name(client: TestClient, db: Session, tmp_path: Path) -> None:
    imported(client, db, tmp_path)
    response = client.post("/api/find-ticket", json={"phone": "9876543210", "name": "Riya"})
    assert response.status_code == 200, response.text

    orders = response.json()["orders"]
    assert len(orders) == 1
    assert orders[0]["status"] == "approved"
    assert orders[0]["quantity"] == 2
    assert orders[0]["ticket"]["qr_png"].startswith("data:image/png;base64,")
    assert orders[0]["ticket"]["seats"] == 2


@pytest.mark.parametrize("typed", ["Riya", "riya", "  RIYA  ", "Sharma", "Riya Sharma"])
def test_the_name_may_be_typed_loosely(
    client: TestClient, db: Session, tmp_path: Path, typed: str
) -> None:
    imported(client, db, tmp_path)
    response = client.post("/api/find-ticket", json={"phone": "9876543210", "name": typed})
    assert response.status_code == 200


def test_the_phone_number_alone_is_not_enough(
    client: TestClient, db: Session, tmp_path: Path
) -> None:
    imported(client, db, tmp_path)
    response = client.post("/api/find-ticket", json={"phone": "9876543210", "name": "Someone Else"})
    assert response.status_code == 404
    # the same answer as an unknown number, so nobody can fish for who booked
    unknown = client.post("/api/find-ticket", json={"phone": "9111111111", "name": "Someone Else"})
    assert unknown.json()["detail"] == response.json()["detail"]


def test_a_pending_order_is_not_a_ticket(client: TestClient, db: Session) -> None:
    pending_order(client, quantity=1)   # paid but not approved yet
    response = client.post("/api/find-ticket", json={"phone": "9876543210", "name": "Asha"})
    assert response.status_code == 404


def test_an_approved_order_from_the_website_is_found_too(
    client: TestClient, db: Session
) -> None:
    order_id = pending_order(client, quantity=2)
    client.post(f"/api/admin/orders/{order_id}/approve", headers=admin_headers(client), json={"utr": next_utr()})
    buyer = db.execute(select(Order).where(Order.id == order_id)).scalar_one()

    response = client.post(
        "/api/find-ticket", json={"phone": buyer.phone, "name": buyer.name.split()[0]}
    )
    assert response.status_code == 200
    assert response.json()["orders"][0]["order_id"] == order_id


def test_guessing_is_capped(client: TestClient, db: Session, tmp_path: Path) -> None:
    imported(client, db, tmp_path)
    codes = [
        client.post("/api/find-ticket", json={"phone": "9111111111", "name": "Guess"}).status_code
        for _ in range(lookup.MAX_TRIES + 2)
    ]
    assert codes[: lookup.MAX_TRIES] == [404] * lookup.MAX_TRIES
    assert codes[lookup.MAX_TRIES:] == [429, 429]


def test_a_bad_phone_number_is_refused_politely(client: TestClient) -> None:
    response = client.post("/api/find-ticket", json={"phone": "12345", "name": "Riya"})
    assert response.status_code == 422
