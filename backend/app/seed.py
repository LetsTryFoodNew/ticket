"""Demo data, so the operations pages are not empty.

    python -m app.seed            # fill an empty database
    python -m app.seed --reset    # delete everything first, then fill
    python -m app.seed --add      # add another set of demo orders

It makes one order in every status, plus the emails and the scan log rows
that go with them, exactly as the real flow would.
"""

from __future__ import annotations

import logging
import sys
from datetime import timedelta

from sqlalchemy import delete, func, select

from app.config import settings
from app.db import SessionLocal, create_all
from app.ids import new_order_id, new_ticket_id
from app.models import (
    ORDER_APPROVED,
    ORDER_AWAITING_PAYMENT,
    ORDER_EXPIRED,
    ORDER_PENDING,
    ORDER_REJECTED,
    TICKET_UNUSED,
    TICKET_USED,
    Email,
    Order,
    ScanLog,
    Ticket,
)
from app.services import mailer
from app.timeutils import now_utc

logging.basicConfig(level=logging.WARNING, format="%(message)s")

PEOPLE = [
    ("Asha Rao", "asha@example.com", "9876543210"),
    ("Bhanu Singh", "bhanu@example.com", "9811122233"),
    ("Chetan Iyer", "chetan@example.com", "9700011122"),
    ("Divya Nair", "divya@example.com", "9633344455"),
    ("Imran Khan", "imran@example.com", "9555566677"),
    ("Farah Sheikh", "farah@example.com", "9444455566"),
]


def _order(index: int, quantity: int, status: str, minutes_ago: int, utr: str | None) -> Order:
    name, email, phone = PEOPLE[index % len(PEOPLE)]
    created = now_utc() - timedelta(minutes=minutes_ago)
    return Order(
        id=new_order_id(),
        name=name,
        email=email,
        phone=phone,
        quantity=quantity,
        amount=quantity * settings.ticket_price,
        status=status,
        utr=utr,
        utr_attempts=1 if utr else 0,
        created_at=created,
        expires_at=created + timedelta(minutes=settings.payment_window_minutes),
        utr_submitted_at=created + timedelta(minutes=3) if utr else None,
    )


def wipe(db) -> None:
    for model in (ScanLog, Email, Ticket, Order):
        db.execute(delete(model))
    db.commit()
    print("Old data deleted.")


def seed(db) -> None:
    unique = new_order_id()[-4:]   # keeps UTRs unique if you seed twice

    # 1. waiting for payment (the buyer has not paid yet)
    waiting = _order(0, 2, ORDER_AWAITING_PAYMENT, minutes_ago=2, utr=None)

    # 2. expired (nobody paid in time)
    expired = _order(1, 1, ORDER_EXPIRED, minutes_ago=90, utr=None)

    # 3. two orders waiting for the operator
    pending_one = _order(2, 2, ORDER_PENDING, minutes_ago=25, utr=f"41{unique[0]}345678901"[:12])
    pending_two = _order(3, 4, ORDER_PENDING, minutes_ago=12, utr=f"52{unique[1]}987654321"[:12])

    # 4. approved, ticket not used yet
    approved = _order(4, 2, ORDER_APPROVED, minutes_ago=180, utr=f"63{unique[2]}111222333"[:12])
    approved.decided_by = settings.admin_username
    approved.decided_at = now_utc() - timedelta(minutes=170)

    # 5. approved and already checked in at the gate
    checked_in = _order(5, 3, ORDER_APPROVED, minutes_ago=200, utr=f"74{unique[3]}444555666"[:12])
    checked_in.decided_by = settings.admin_username
    checked_in.decided_at = now_utc() - timedelta(minutes=190)

    # 6. rejected (money never arrived)
    rejected = _order(1, 1, ORDER_REJECTED, minutes_ago=240, utr=f"85{unique[0]}777888999"[:12])
    rejected.reject_reason = "UTR not found in bank"
    rejected.decided_by = settings.admin_username
    rejected.decided_at = now_utc() - timedelta(minutes=235)

    orders = [waiting, expired, pending_one, pending_two, approved, checked_in, rejected]
    db.add_all(orders)
    db.commit()

    unused_ticket = Ticket(
        id=new_ticket_id(),
        order_id=approved.id,
        seats=approved.quantity,
        status=TICKET_UNUSED,
        created_at=approved.decided_at,
    )
    used_ticket = Ticket(
        id=new_ticket_id(),
        order_id=checked_in.id,
        seats=checked_in.quantity,
        status=TICKET_USED,
        used_at=now_utc() - timedelta(minutes=20),
        scanned_by=settings.gate_username,
        created_at=checked_in.decided_at,
    )
    db.add_all([unused_ticket, used_ticket])
    db.commit()

    # Emails, built the same way the real flow builds them.
    for order in (pending_one, pending_two, approved, checked_in, rejected):
        mailer.record_and_send(db, order.id, mailer.build_order_received(order))
    mailer.record_and_send(db, approved.id, mailer.build_ticket(approved, unused_ticket))
    mailer.record_and_send(db, checked_in.id, mailer.build_ticket(checked_in, used_ticket))
    mailer.record_and_send(db, rejected.id, mailer.build_rejected(rejected))

    # Scan log: one real entry in, and one fake QR someone tried.
    db.add_all(
        [
            ScanLog(
                raw_text=f"{used_ticket.id}.0000000000000000",
                ticket_id=None,
                result="FAKE",
                scanned_by=settings.gate_username,
                created_at=now_utc() - timedelta(minutes=25),
            ),
            ScanLog(
                raw_text=used_ticket.id,
                ticket_id=used_ticket.id,
                result="VALID",
                scanned_by=settings.gate_username,
                created_at=used_ticket.used_at,
            ),
        ]
    )
    db.commit()

    print("Demo data ready:")
    print(f"  {len(orders)} orders  (2 waiting for the operator, 2 approved, 1 rejected)")
    print(f"  tickets: {unused_ticket.id} (not used), {used_ticket.id} (checked in)")
    print(f"  emails: {db.execute(select(func.count()).select_from(Email)).scalar_one()}")
    print(f"  scans:  {db.execute(select(func.count()).select_from(ScanLog)).scalar_one()}")
    print()
    print(f"Log in at /ops/login as {settings.admin_username} to see them.")


def main(argv: list[str]) -> int:
    create_all()
    db = SessionLocal()
    try:
        existing = db.execute(select(func.count()).select_from(Order)).scalar_one()
        if "--reset" in argv:
            wipe(db)
        elif existing and "--add" not in argv:
            print(f"The database already has {existing} order(s). Nothing was changed.")
            print("Use  python -m app.seed --reset  to start again,")
            print("or   python -m app.seed --add    to add more demo orders.")
            return 1
        seed(db)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
