"""Bring buyers you already sold to into the system, from a spreadsheet.

    python -m app.import_buyers buyers.csv            # shows what it WOULD do
    python -m app.import_buyers buyers.csv --commit   # actually does it

Each row becomes an APPROVED order with a ticket, because these people have
already paid. Nothing is emailed unless you ask for it with --email.

The file must be a CSV (in Excel: File > Save As > CSV). The first line is the
header. These names are understood, in any upper/lower case:

    name      name, buyer, buyer name, customer, full name
    phone     phone, mobile, phone number, contact, number
    email     email, email id, e-mail, mail
    quantity  quantity, qty, tickets, no of tickets, seats   (missing = 1)
    amount    amount, paid, price, total                     (missing = price x qty)
    utr       utr, utr number, transaction id, txn id, reference no
    ref       ref, reference, booking id, order id, id

`ref` is what makes a second run safe: a row already brought in is skipped
instead of making a second ticket. If the file has no `ref` column, the file
name and the line number are used instead, so re-running the SAME file is
still safe.
"""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, create_all
from app.ids import new_order_id, new_ticket_id
from app.models import ORDER_APPROVED, Order, Ticket
from app.services import orders as orders_service
from app.timeutils import now_utc

HEADERS = {
    "name": ("name", "buyer", "buyer name", "customer", "customer name", "full name"),
    "phone": ("phone", "mobile", "phone number", "mobile number", "contact", "number"),
    "email": ("email", "email id", "e-mail", "mail", "email address"),
    "quantity": ("quantity", "qty", "tickets", "no of tickets", "number of tickets", "seats"),
    "amount": ("amount", "paid", "price", "total", "amount paid"),
    "utr": ("utr", "utr number", "transaction id", "txn id", "reference no", "payment id"),
    "ref": ("ref", "reference", "booking id", "order id", "id", "sr no", "s no"),
}

PHONE_RE = re.compile(r"^[6-9]\d{9}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
UTR_RE = re.compile(r"^\d{12}$")


@dataclass
class Row:
    line: int
    name: str
    phone: str
    email: str
    quantity: int
    amount: int
    utr: str | None
    ref: str


@dataclass
class Report:
    good: list[Row] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    already_in: list[str] = field(default_factory=list)

    @property
    def seats(self) -> int:
        return sum(row.quantity for row in self.good)


def tidy_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    for prefix in ("0091", "91", "0"):
        if digits.startswith(prefix) and len(digits) > 10:
            digits = digits[len(prefix):]
            break
    return digits


def map_headers(fieldnames: list[str] | None) -> dict[str, str]:
    """Work out which column in the file is which."""
    found: dict[str, str] = {}
    for column in fieldnames or []:
        tidy = (column or "").strip().lower()
        for key, names in HEADERS.items():
            if tidy in names and key not in found:
                found[key] = column
    return found


def read_file(path: Path, db: Session) -> Report:
    """Check every row. Nothing is written."""
    report = Report()
    stem = path.stem.lower().replace(" ", "-")

    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        columns = map_headers(reader.fieldnames)

        missing = [key for key in ("name", "phone", "email") if key not in columns]
        if missing:
            report.problems.append(
                f"The file has no column for: {', '.join(missing)}. "
                f"Found these columns: {', '.join(reader.fieldnames or ['(none)'])}"
            )
            return report

        seen_refs: set[str] = set()
        for line, raw in enumerate(reader, start=2):   # line 1 is the header
            def value(key: str) -> str:
                return (raw.get(columns[key]) or "").strip() if key in columns else ""

            name = value("name")
            phone = tidy_phone(value("phone"))
            email = value("email")
            ref = value("ref") or f"{stem}:{line}"

            if not any([name, phone, email]):
                continue   # a blank line at the bottom of the sheet

            problems = []
            if len(name) < 2:
                problems.append("name is missing")
            if not PHONE_RE.match(phone):
                problems.append(f"phone '{value('phone')}' is not a 10-digit mobile number")
            if not EMAIL_RE.match(email):
                problems.append(f"email '{email}' does not look like an email")

            quantity_text = value("quantity") or "1"
            try:
                quantity = int(float(quantity_text))
            except ValueError:
                quantity = 0
                problems.append(f"quantity '{quantity_text}' is not a number")
            if quantity < 1:
                problems.append("quantity must be at least 1")

            amount_text = value("amount")
            if amount_text:
                try:
                    amount = int(round(float(re.sub(r"[^\d.]", "", amount_text))))
                except ValueError:
                    amount = 0
                    problems.append(f"amount '{amount_text}' is not a number")
            else:
                amount = settings.ticket_price * max(quantity, 0)

            utr = re.sub(r"\s", "", value("utr")) or None
            if utr and not UTR_RE.match(utr):
                utr = None   # keep the row; a bad UTR is not worth refusing a paid buyer

            if ref in seen_refs:
                problems.append(f"reference '{ref}' appears twice in this file")
            seen_refs.add(ref)

            if problems:
                report.problems.append(f"line {line}: " + "; ".join(problems))
                continue

            if db.execute(select(Order.id).where(Order.source_ref == ref)).first():
                report.already_in.append(ref)
                continue

            report.good.append(
                Row(line, name[:60], phone, email[:255], quantity, amount, utr, ref[:80])
            )

    return report


def write_rows(db: Session, rows: list[Row]) -> list[tuple[str, str]]:
    """Make an approved order and a ticket for each row. Returns (order, ticket)."""
    made: list[tuple[str, str]] = []
    now = now_utc()
    used_utrs = {
        utr for (utr,) in db.execute(select(Order.utr).where(Order.utr.is_not(None))).all()
    }

    for row in rows:
        utr = row.utr if row.utr and row.utr not in used_utrs else None
        if utr:
            used_utrs.add(utr)

        order = Order(
            id=new_order_id(),
            name=row.name,
            email=row.email,
            phone=row.phone,
            quantity=row.quantity,
            amount=row.amount,
            status=ORDER_APPROVED,
            utr=utr,
            source_ref=row.ref,
            created_at=now,
            expires_at=now,
            utr_submitted_at=now,
            decided_at=now,
            decided_by="import",
        )
        db.add(order)
        db.flush()

        ticket = Ticket(id=new_ticket_id(), order_id=order.id, seats=row.quantity)
        db.add(ticket)
        made.append((order.id, ticket.id))

    db.commit()
    return made


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}

    if not args:
        print(__doc__)
        return 2

    path = Path(args[0])
    if not path.exists():
        print(f"No such file: {path}")
        return 2

    commit = "--commit" in flags
    send_email = "--email" in flags

    create_all()   # so this also works against a brand-new database
    db = SessionLocal()
    try:
        report = read_file(path, db)

        print(f"File          : {path}")
        print(f"Good rows     : {len(report.good)}  ({report.seats} seats)")
        print(f"Already in    : {len(report.already_in)}")
        print(f"Problem rows  : {len(report.problems)}")
        print()

        for problem in report.problems[:25]:
            print("  !", problem)
        if len(report.problems) > 25:
            print(f"  ... and {len(report.problems) - 25} more")
        if report.problems:
            print()

        free = orders_service.seats_left(db)
        print(f"Seats free now: {free} of {settings.total_seats}")
        if report.seats > free:
            print()
            print(f"STOP: this file needs {report.seats} seats but only {free} are free.")
            print(f"Raise TOTAL_SEATS to at least {settings.total_seats + report.seats - free}")
            print("and run this again.")
            return 1

        if report.problems:
            print("Fix the problem rows first, or delete them from the file.")
            print("Nothing has been written.")
            return 1

        if not report.good:
            print("Nothing new to bring in.")
            return 0

        if not commit:
            print()
            print("This was only a look. Examples of what would be made:")
            for row in report.good[:5]:
                print(f"  {row.name}  {row.phone}  {row.email}  x{row.quantity}  Rs {row.amount}")
            print()
            print(f"Run it for real:  python -m app.import_buyers {path} --commit")
            return 0

        made = write_rows(db, report.good)
        print()
        print(f"Done. {len(made)} orders and {len(made)} tickets made.")
        print("The buyers can now find their ticket on the website with their phone number.")

        if send_email:
            from app.services import mailer

            print()
            print(f"Emailing {len(made)} tickets. This takes a while; leave it running.")
            sent = failed = 0
            for index, (order_id, _ticket_id) in enumerate(made, start=1):
                try:
                    mailer.send_ticket_email(order_id)
                    sent += 1
                except Exception as error:  # noqa: BLE001 - keep going down the list
                    failed += 1
                    print(f"  ! {order_id}: {error}")
                if index % 50 == 0:
                    print(f"  ...{index} of {len(made)}")
            print(f"Emails: {sent} sent, {failed} failed. The Emails page has the detail.")
        else:
            print()
            print(f"No emails were sent. To send them: add --email to this command.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
