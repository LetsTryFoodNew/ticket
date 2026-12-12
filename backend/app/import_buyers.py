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
from app.tiers import get_catalogue
from app.timeutils import now_utc

HEADERS = {
    "name": ("name", "buyer", "buyer name", "customer", "customer name", "full name"),
    "phone": ("phone", "mobile", "phone number", "mobile number", "contact", "number"),
    "email": ("email", "email id", "e-mail", "mail", "email address"),
    "quantity": ("quantity", "qty", "tickets", "no of tickets", "number of tickets", "seats"),
    "amount": ("amount", "paid", "price", "total", "amount paid"),
    "utr": ("utr", "utr number", "transaction id", "txn id", "reference no", "payment id"),
    "ref": ("ref", "reference", "booking id", "order id", "id", "sr no", "s no"),
    "tier": ("tier", "type", "ticket type", "category", "pass", "pass type", "zone"),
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
    tier_code: str
    food_coupon: int


@dataclass
class Report:
    good: list[Row] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    already_in: list[str] = field(default_factory=list)

    @property
    def seats(self) -> int:
        return sum(row.quantity for row in self.good)

    def seats_by_tier(self) -> dict[str, int]:
        counted: dict[str, int] = {}
        for row in self.good:
            counted[row.tier_code] = counted.get(row.tier_code, 0) + row.quantity
        return counted


def tidy_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    for prefix in ("0091", "91", "0"):
        if digits.startswith(prefix) and len(digits) > 10:
            digits = digits[len(prefix):]
            break
    return digits


def match_tier(text: str):
    """Find the ticket type a spreadsheet cell means. Forgiving about spelling."""
    catalogue = get_catalogue()
    tidy = re.sub(r"[^a-z0-9]", "", (text or "").lower())
    if not tidy:
        return catalogue.tiers[0]
    for tier in catalogue.tiers:
        if tidy in (re.sub(r"[^a-z0-9]", "", tier.code.lower()),
                    re.sub(r"[^a-z0-9]", "", tier.name.lower())):
            return tier
    for tier in catalogue.tiers:   # "vip pass", "fan", "general entry 2"
        short = re.sub(r"[^a-z0-9]", "", tier.code.lower())
        if short and short in tidy:
            return tier
    return None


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

            tier = match_tier(value("tier"))
            if tier is None:
                names = ", ".join(t.code for t in get_catalogue().tiers)
                problems.append(f"ticket type '{value('tier')}' is not one of: {names}")
                tier = get_catalogue().tiers[0]

            amount_text = value("amount")
            if amount_text:
                try:
                    amount = int(round(float(re.sub(r"[^\d.]", "", amount_text))))
                except ValueError:
                    amount = 0
                    problems.append(f"amount '{amount_text}' is not a number")
            else:
                amount = tier.price * max(quantity, 0)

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
                Row(
                    line, name[:60], phone, email[:255], quantity, amount, utr, ref[:80],
                    tier_code=tier.code,
                    # The food coupon is an optional add-on now, and the sheet
                    # has no column for it. Record none rather than guess.
                    food_coupon=0,
                )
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
            tier_code=row.tier_code,
            food_coupon=row.food_coupon,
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

        catalogue = get_catalogue()
        wanted = report.seats_by_tier()
        over = []
        print("Seats:")
        for tier in catalogue.tiers:
            free = orders_service.seats_left(db, tier.code)
            need = wanted.get(tier.code, 0)
            flag = "  <-- NOT ENOUGH" if need > free else ""
            print(f"  {tier.name:16} file needs {need:5}   free now {free:5} of {tier.seats:5}{flag}")
            if need > free:
                over.append((tier, need, free))

        if over:
            print()
            print("STOP: the file needs more seats than are free.")
            for tier, need, free in over:
                print(f"  {tier.name}: raise its \"seats\" in tiers.json to at least "
                      f"{tier.seats + need - free}")
            print("Nothing has been written.")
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
                coupon = f"  coupon Rs {row.food_coupon}" if row.food_coupon else ""
                print(f"  {row.name}  {row.phone}  {row.email}  "
                      f"{row.tier_code} x{row.quantity}  Rs {row.amount}{coupon}")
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
