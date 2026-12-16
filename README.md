# Concert Ticket System (demo)

Sell tickets for **one concert**, take the money by **UPI**, check the payment **by hand**, and
let people in with a **QR code that works only once**.

There is no payment gateway and no paid service. The money goes straight to your own UPI ID.

```
BUYING (online)
Buyer form ──► Pays your UPI QR ──► Presses "I have paid" ──► Order = pending
                                                                   │
        Operator checks the bank app (name / phone / amount) ◄──────┘
                               │                   │
                            Approve              Reject
                               │                   │
              Ticket + signed QR created     "Payment not found" email
              Ticket email sent

ENTRY (concert day)
Staff scans QR ──► first scan  → VALID (person goes in)
                   scan again  → ALREADY USED
                   fake QR     → FAKE
```

---

## 1. What you need

- Python 3.11 or newer
- Node.js 18 or newer
- Your own UPI ID (for example `yourname@okaxis`)

---

## 2. Quick start from the root folder

One `package.json` at the repo root runs everything. No npm packages are installed at the root.

```bash
npm run setup          # creates backend/.venv, installs Python + frontend packages
cp backend/.env.example backend/.env    # then edit the values (see below)
npm run dev            # backend :8000, frontend :5173, website :3000
```

Other root commands:

| Command | What it does |
|---|---|
| `npm run setup` | create `backend/.venv` (Python 3.11+), install backend + frontend packages |
| `npm run dev` | start all three together |
| `npm run dev:backend` | uvicorn on port 8000 |
| `npm run dev:frontend` | Vite on port 5173 |
| `npm run dev:website` | static site on port 3000 |
| `npm run build` | build the frontend |
| `npm test` | run backend pytest |
| `npm run seed` / `npm run seed:reset` | demo data |

The scripts in `scripts/` are plain Node, so they work on Windows, macOS and Linux.
`npm run setup` picks a Python 3.11+ interpreter by itself. Set `PYTHON=/path/to/python3.12`
to force one.

---

## 3. Start the backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env
```

Now open `backend/.env` and change these:

| Setting | What to put |
|---|---|
| `UPI_ID`, `UPI_PAYEE_NAME` | your UPI ID and the name shown in the UPI app |
| `TICKET_SECRET`, `JWT_SECRET` | long random strings (see below) |
| `ADMIN_PASSWORD`, `GATE_PASSWORD` | your own passwords |
| `EVENT_NAME`, `EVENT_DATE`, `EVENT_VENUE`, `TICKET_PRICE`, `TOTAL_SEATS` | your event |

Make the secrets with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

If a secret is still `change-me`, the server prints a big warning when it starts.

Run it:

```bash
uvicorn app.main:app --reload --port 8000
```

- API: `http://localhost:8000`
- API documentation you can click through: `http://localhost:8000/docs`

Optional demo data:

```bash
python -m app.seed            # fills an empty database
python -m app.seed --reset    # deletes everything first, then fills
```

---

## 4. Start the frontend

```bash
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

Vite sends `/api/...` to `http://localhost:8000`, so there is no CORS problem while developing.
If port 8000 is busy and you run the API somewhere else:

```bash
VITE_API_TARGET=http://localhost:8010 npm run dev
```

---

## 5. The pages

**Buyer** (works on a phone)

| Page | What it does |
|---|---|
| `/` | Event details and the booking form |
| `/pay/:orderId` | UPI QR, countdown, and one "I have paid" button |
| `/ticket` or `/ticket/:orderId` | Order status, and the ticket QR once it is approved |

**Operations** (staff only — log in at `/ops/login`)

| Page | Who | What it does |
|---|---|---|
| `/ops/orders` | admin | Stats, pending orders, Approve / Reject, Resend ticket, Cancel ticket |
| `/ops/scan` | gate + admin | Camera scanner for the gate |
| `/ops/emails` | admin | Every email the system made (the demo mailbox) |
| `/ops/scans` | admin | The last 50 scans |

Two logins come from `.env`: `ADMIN_USERNAME` (can do everything) and `GATE_USERNAME`
(can **only** use the scanner).

---

## 6. Try the whole thing in 2 minutes

1. Start the backend and the frontend with `EMAIL_MODE=outbox`.
2. Open `http://localhost:5173` and book **2 tickets**.
3. The pay page shows a UPI QR for ₹1,000. Press **"I have paid"** — nothing to type.
4. Open `http://localhost:5173/ops/login`, log in as admin, and press **Approve** on the order.
5. Go to **Emails** — the ticket email with the QR code is there.
6. Open **My ticket** (order ID + mobile number) — the QR is shown.
7. Go to **Scanner**, paste the ticket text (**Copy QR text** on the orders page) and press Check.
   You get a green **VALID**. Do it again: red **ALREADY USED**.
8. Approve two orders and type the same reference number in both approve dialogs. The second
   is refused: "This UPI reference number is already used for another order."

---

## 6b. Testing with real money (one full round)

Do this once before the show. It costs only the ticket price, and you pay yourself.

1. **Make the test cheap.** In `backend/.env` set `TICKET_PRICE=1`, and put it back to the real
   price afterwards.
2. **Restart the API** after any `.env` change. `--reload` watches Python files, not `.env`.
3. Open `http://localhost:5173`, book 1 ticket, and use an email you can open.
4. On the pay page, scan the UPI QR with your phone and pay the **exact** amount.
   If your UPI app refuses because the money would go to your own account, pay from another
   person's phone, or from a second bank account.
5. Press **"I have paid"**. The buyer types nothing — that is the whole point.
6. Open `http://localhost:5173/ops/login`, log in as the admin user from `.env`.
7. On **Orders → Pending**, find the payment in your bank or UPI app by the **amount** and the
   **name** (the order number is also in the payment note), then press
   **Approve → Yes, approve**. If you want the reference number on record, copy it from your
   bank app into the optional box in the dialog first.
8. The ticket email arrives in a few seconds. **Emails** shows it as `Sent` (green). If it says
   `Failed`, the reason is printed on that row.
9. Open `http://localhost:5173/ops/scan` **on the same computer** (the camera is allowed on
   `localhost`), and hold the phone with the ticket QR in front of the webcam:
   green **VALID** with the name and seats. Scan it again: red **ALREADY USED**.
   No webcam? Use **Copy QR text** on the orders page and paste it into the box on the
   scanner page.
10. **Scan log** shows both scans. **Orders → Approved** now says "Checked in".

A ticket QR only works against the database it was made in. A ticket from a test database will
show as **FAKE** on another server, which is correct behaviour, not a bug.

---

## 6c. Sending the ticket to the buyer's phone (WhatsApp)

There are two ways, and the system picks the right one by itself:

| | Manual (default) | Automatic |
|---|---|---|
| Switched on by | nothing — it always works | `WHATSAPP_PHONE_NUMBER_ID` + `WHATSAPP_ACCESS_TOKEN` in `backend/.env` |
| What the button does | opens WhatsApp with the message written; **you** press send | the server sends it, no window opens |
| What the buyer gets | a message with a **link** to the ticket page | the **QR picture** itself, in the chat |
| Needs an account with Meta | no | yes |
| Cost | free | about ₹0.11–0.20 per message in India |

The ticket is also sent automatically right after you press **Approve**, so for most orders you
never touch the button at all. Every message is written to the **Emails** page as
`ticket on WhatsApp`, with `Sent` or `Failed` and Meta's reason, and a failed one has a
**Send on WhatsApp again** button.

**If WhatsApp fails, nothing else breaks.** The order is still approved, the ticket still exists
and the email still goes out. WhatsApp is an extra, never a gate.

### Manual: no account, no cost

On **Orders → Approved**, each row has a **Send on WhatsApp** button. It opens WhatsApp (the
phone app, or WhatsApp Web on a computer) with the message already written:

```
Hello Asha Rao,

Your payment of ₹1,099 is confirmed. Here is your ticket for Ajay Hooda Live Concert.

Ticket ID: TKT-Z9EF-2DMH
Seats: 2
When: 20 Dec 2026, 7:00 pm
Where: Open Air Grounds, New Delhi

Open your ticket (QR code):
https://your-site/ticket/ORD-XRG7U2

Show the QR code at the gate. It works only once, so please do not share it.
The same ticket is also in your email.
```

**The link must be reachable from the buyer's phone.** While you run on `localhost` the page
warns you, because a `localhost` link opens nothing on someone else's phone. Start a tunnel
first (section 10) or host the site.

### Automatic: setting it up (about an hour)

1. Go to <https://developers.facebook.com>, **Create app** → type **Business** → add the
   **WhatsApp** product. You do not need to own a phone number: Meta gives you a free test
   number to send from.
2. Open **WhatsApp → API Setup**. Copy two things:
   * **Phone number ID** (a long number under the "From" box — not the phone number itself)
   * **Temporary access token** (valid 24 hours; good enough to test today)
3. In the **To** box, add your own phone number and type in the code WhatsApp sends you. While
   you are on the test number you may only message numbers added here.
4. Put them in `backend/.env`:

   ```env
   WHATSAPP_PHONE_NUMBER_ID=123456789012345
   WHATSAPP_ACCESS_TOKEN=EAAG...
   ```
5. **Restart the backend** — `.env` is read only when it starts.
6. Check it before the event:

   ```bash
   cd backend
   python -m app.check_whatsapp 9876543210
   ```

   It first asks Meta whether your account is allowed to start conversations, then uploads a
   sample ticket and sends it, explaining any error in simple English. When it works, the ops
   page starts sending automatically on **Approve**.

> **Meta answers `200 OK` for messages it never delivers.** A blocked account, or a message
> outside the 24-hour window, still gets you a message id. That is why `check_whatsapp` asks
> about the account health separately, and why anything other than `accepted` is written to the
> Emails page as **Failed** — so you never think a buyer has a ticket they never received.

### If nothing arrives

Run `python -m app.check_whatsapp <your number>` and read the first block. These three stop
delivery even though sending "works":

| Meta says | What to do |
|---|---|
| `141006` payment method | Add a payment method to the WhatsApp Business Account. Without one, Meta blocks every message *you* start. |
| `141010` business not verified | Meta Business Suite → Settings → **Business Info**: start verification. |
| `131000` profile incomplete | Fill in **Legal Name**, **Country** and **Website**. Verification cannot even begin until all three are there. |

Until those are cleared, a message only arrives if that person wrote to your WhatsApp number in
the **last 24 hours**. That is a useful way to test today: message your own test number from
your phone, then press **Send on WhatsApp**.

### Automatic: reaching real buyers (the part that takes time)

Steps 1–6 only reach numbers **you** added, or buyers who messaged you in the last 24 hours.
WhatsApp calls this the *customer service window*, and it is the one rule that catches people
out: a buyer who just paid has never messaged you, so a plain message to them is refused.

To reach anyone, you need an **approved template**:

1. **WhatsApp Manager → Message templates → Create**, category **Utility** (not Marketing —
   Utility is cheaper and approved faster).
2. Header: **Image**. Body: six variables, in this order —
   name, amount, ticket ID, seats, when, venue. For example:

   ```
   Hello {{1}}, your payment of {{2}} is confirmed.
   Ticket ID: {{3}}
   Seats: {{4}}
   {{5}} · {{6}}
   Show the QR above at the gate. It works only once, so please do not share it.
   ```
3. Approval usually takes minutes, sometimes a day. Then:

   ```env
   WHATSAPP_TEMPLATE_NAME=ticket_ready
   WHATSAPP_TEMPLATE_LANG=en
   ```
   and restart. The ops page stops showing the "testing mode" warning.

A business that is **not** verified may message **250 different people per 24 hours**, which is
enough for a 200-seat show. Verification (uploading company documents) only matters above that.

If WhatsApp is still waiting on approval on the day of the show, nothing is lost: emails go out
as usual and the manual button is still there.

### All the WhatsApp settings

| Setting | Meaning |
|---|---|
| `WHATSAPP_PHONE_NUMBER_ID` | The "From" number's id. Empty = automatic sending off. |
| `WHATSAPP_ACCESS_TOKEN` | Temporary (24 h) or a permanent System User token. Empty = off. |
| `WHATSAPP_TEMPLATE_NAME` | Empty = plain image, 24-hour window only. Set = reaches every buyer. |
| `WHATSAPP_TEMPLATE_LANG` | The template's language code, e.g. `en` or `en_US`. Must match exactly. |
| `WHATSAPP_COUNTRY_CODE` | Put in front of the 10-digit phone number. `91` for India. |
| `WHATSAPP_API_VERSION` | Graph API version, `v23.0`. |
| `WHATSAPP_API_BASE` | Only for testing — point it at a fake server instead of Meta. |

### Other ways to reach a phone

| Way | What it needs |
|---|---|
| SMS (MSG91, Fast2SMS, Gupshup) | DLT registration with the telcos (one-time fee, a few days), then about ₹0.11–0.25 per SMS. SMS cannot carry a picture, only the link. |

Check the provider's own rate card before budgeting; published prices disagree.

---

## 6d. Buyers you already sold to (spreadsheet import)

If the sale happened somewhere else — a spreadsheet, a phone call, an older site — bring those
buyers in and the system makes each one an approved order with a ticket.

1. Save your sheet as **CSV** (Excel: File → Save As → CSV).
2. Look first. Nothing is written:

   ```bash
   cd backend
   python -m app.import_buyers buyers.csv
   ```
3. If it looks right, do it:

   ```bash
   python -m app.import_buyers buyers.csv --commit
   ```

**Tested with 1500 rows: 1500 orders and 1500 tickets in under a second.**

### What the file needs

The first line is the header. Capitals do not matter, and these spellings all work:

| Needed | Column may be called |
|---|---|
| yes | `name`, `buyer`, `customer`, `customer name`, `full name` |
| yes | `phone`, `mobile`, `mobile number`, `contact`, `number` |
| yes | `email`, `email id`, `e-mail`, `email address` |
| no | `quantity`, `qty`, `tickets`, `no of tickets`, `seats` — missing means 1 |
| no | `amount`, `paid`, `price`, `total` — missing means price × quantity |
| no | `utr`, `transaction id`, `txn id`, `payment id` — only a record; nothing needs it |
| no | `ref`, `reference`, `booking id`, `order id`, `id` |

`+91 98765 43210`, `098765 43210`, `91-98765-43210` and `9876543210` are all read as the same
number.

### Things it refuses to do

* **It will not run twice.** The `ref` column (or, if there is none, the file name and line
  number) is remembered, so re-running the same file makes nothing new. No buyer gets two
  tickets because someone ran the command again.
* **It will not oversell.** If the file needs more seats than `TOTAL_SEATS` leaves free, it
  stops and tells you what to raise it to. Nothing is written.
* **It will not import a half-broken file.** Bad rows are listed with their line numbers and
  nothing is written until they are fixed or removed.

Emails are **not** sent unless you add `--email`, so an import cannot accidentally mail 1500
people. Gmail stops at about 500 a day, so for 1500 use a bulk provider (section 7) or leave
emails off and let buyers use the page below.

---

## 6e. "Find my ticket" — no sending needed

Buyers reach `/find`, type the **mobile number** and the **name** they booked with, and their
QR appears. It works for buyers from the website and from the spreadsheet import alike.

This is the one delivery route with no third party, no daily cap and no cost. For 1500 buyers
it is the dependable one: WhatsApp has limits, email has limits, this has neither.

**Why it asks for the name as well.** The QR is what gets somebody through the gate. If a phone
number alone were enough, anyone who knows a buyer's number could pull up their ticket and walk
in first. So:

* the name on the booking must match too (a first name is enough — `riya` finds `Riya Sharma`);
* "wrong name" and "no such booking" give the **same** answer, so nobody can use the page to
  find out who booked;
* 8 tries per computer per 15 minutes, then it stops answering.

Put the link wherever your buyers already are — a WhatsApp broadcast, an Instagram bio, a
printed sign at the gate:

```
https://<your-site>/find
```

---

## 6f. Ticket types and offers

The show sells four kinds of ticket, each with its **own block of seats**, plus two bundle
offers. All of it lives in one file, `backend/tiers.json`:

| Type | MRP | Price you charge | Seats | Benefit coupon | Max coupon |
|---|---|---|---|---|---|
| General Access | ₹999 | **₹699** | 1,000 | — | 5% |
| Silver Access | ₹1,599 | **₹999** | 600 | ₹200 → ₹220 | 10% |
| Gold Access | ₹1,999 | **₹1,499** | 400 | ₹200 → ₹220 | 10% |
| Platinum Access | ₹2,499 | **₹1,699** | 200 | ₹300 → ₹330 | 10% |
| | | | **2,200** | | |

| Offer | What it is | MRP | Price you charge | Benefit coupon |
|---|---|---|---|---|
| Couple Gold Experience | 2 × Gold Access, with seating | ₹3,199 | **₹2,399** | ₹400 → ₹440 |
| Gold Group Combo | 5 Gold Access + 1 free | ₹11,994 | **₹7,295** | ₹1,200 → ₹1,320 |

At full capacity the early-bird prices come to **₹22,37,800**; the same seats at MRP would be
₹32,57,800.

### The benefit coupon

The coupon is an **optional add-on**, never part of the ticket price. The buyer turns it on
with the toggle on the ticket card or in the booking panel, and only then is it added to the
total.

It is worth **more than it costs**. `food_coupon_bonus_percent` at the top of `tiers.json`
(10 today) is added on top, so ₹200 paid buys ₹220 at the stalls and ₹300 buys ₹330. The
rupees **paid** are what is charged and what is stored on the order; the **value** is worked
out from them and is the number on the ticket, in the email, on the gate screen and in the
ops total. Set the bonus to `0` and a coupon is worth exactly what it cost.

The ops stats show both: `food_coupons` is what you banked, `coupon_value_owed` is what the
stalls will hand over. Reconcile against the second one.

### MRP and the early-bird price

Every type and offer has two numbers:

* `price` — what the buyer actually pays. This is the **early-bird** price, and it is the
  only number used for money: the order amount, the UPI QR, the email, the revenue total.
* `mrp` — the higher list price. It is only ever **shown crossed out**, next to the price,
  with a "Save ₹300" badge.

There is **no expiry date** on the early bird. When you want the discount to end, set
`price` equal to `mrp` (or just raise `price`) in `tiers.json` and restart. Orders already
placed keep the amount they were charged.

### Changing the prices

Edit `backend/tiers.json` and restart the server. Nothing else needs touching — the buyer
page, the ops page, the ticket picture, the email and the gate scanner all read from it.

The file is checked when the server starts, and the server **refuses to start** on a mistake
that would sell tickets wrongly: two types with the same code, a price or seat count of zero,
a negative food coupon, an `mrp` *below* the price, a `max_discount_percent`
outside 0–100, or an offer pointing at a type that does not exist.

### Each type has its own seats

Selling out Gold does **not** stop General. "Sold out" on the whole event only
happens when every type is gone. An offer disappears by itself when its type has fewer seats
left than the bundle needs.

### The price always comes from the server

The browser sends a **code** — `"tier": "GOLD"` or `"offer": "COUPLE_GOLD"` — never a price.
Every rupee is worked out from `tiers.json`. An order that also sends `amount: 1` is charged
the real price; there is a test for exactly that. With an offer, even the quantity the browser
sends is thrown away, because the bundle decides how many seats it holds.

### Where the type shows up

* **Buyer**: picks a type or an offer on the event page; the total shows the ticket price, plus
  the food coupon only if the buyer adds it.
* **Ticket picture, email and WhatsApp**: the type is printed in big letters under the event
  name, with the coupon value below the seat count.
* **Gate scanner**: the result screen shows **PLATINUM** and the coupon, so staff know where to
  send people without asking.
* **Ops page**: a table of sold / holding / left / revenue for each type, and a Type column on
  every order.

### Spreadsheet imports

Add a `tier` (or `type`, `category`, `pass`, `zone`) column to your CSV with `GENERAL`,
`SILVER`, `GOLD` or `PLATINUM`. Missing means the first type. The importer checks each type's seats
separately and tells you which one to raise.

---

## 6g. Coupon codes

A coupon takes a **percentage off one order**. You make them yourself on the ops page —
no code change, no restart.

**Make one:** log in as admin → **Coupons** → give it a name (only staff see this), a code
the buyer types, and a percentage. For example *Launch week* / `SAVE10` / 10%.

**The buyer** types the code in the "Coupon code" box on the booking page and presses
**Apply**. The saving is shown straight away, and the total updates:

```
2 × Gold at ₹1,499          ₹2,998
Coupon SAVE10              − ₹299
To pay                      ₹2,699
```

The UPI QR then asks for ₹2,699, so the operator sees that exact amount in the bank app.

### How much a code may take off

Each type has its **own ceiling**, because General is already the cheapest ticket:

| Type | Most a code can take off |
|---|---|
| General Access | 5% |
| Silver, Gold, Platinum Access | 10% |
| Offers | the ceiling of the type behind them (Gold, so 10%) |

A code worth more than the ceiling is **trimmed**, not refused. `SAVE25` on a General ticket
takes 5% off, and the buyer is told so: *"5% is the most this ticket allows."* So you can run
one code across the whole show without hand-picking types.

This is a setting, not something written into the code. Each type in `backend/tiers.json`
has a `max_discount_percent`:

```json
{ "code": "GENERAL", "name": "General", "price": 699, "mrp": 999, "seats": 1000,
  "max_discount_percent": 5 }
```

Leave it out and any percentage is allowed. Set it to `0` to bar codes from that type
altogether — then the box says *"Coupon codes cannot be used on General tickets."* The ops
Coupons page shows each type's ceiling.

### Rules

| Rule | What happens |
|---|---|
| Discount | 1% to 90%. 100% would ask for ₹0, which UPI cannot do. |
| Rounding | Always **down**, in whole rupees. 10% of ₹1,199 is ₹119, not ₹119.90. |
| Ceiling | A code is trimmed to the type's `max_discount_percent`, never above it. |
| Code | 3–24 letters and numbers. Stored in capitals, so `save10` and `SAVE10` are one code. |
| Duplicates | Refused by the database, not just by the app. |
| Wrong code | "This coupon code is not valid." A switched-off code says exactly the same, so nobody can use the box to find out which codes exist. |
| Guessing | 20 **wrong** codes from one computer per 15 minutes. Checking a code you really have is free. |

### Switching off and deleting

**Switch off** stops new orders using a code. Orders already placed keep the price they were
told — the rupees are stored on the order, not worked out again later. Changing a code's
percentage afterwards does not re-price anything.

**Delete** only works on a code nobody has used. A used code can only be switched off, so the
history of what was charged can still be explained.

### Where you can see what codes cost you

* **Coupons page**: each code shows how many orders used it and the rupees it gave away.
* **Orders page**: the amount column shows `₹2,879` with `SAVE10 −₹319` under it, and the
  stats line adds up everything given away on approved orders.
* **The buyer's email** shows the code and the saving above the amount paid.

---

## 6h. The event page (the poster)

The home page opens with the show itself, not a form:

```
PRESENTED BY ARAMBH GROUP
Ajay Hooda Live Concert
With Raga Ki Sufi Shaam
-------------------------------------------
DATE   Friday, 25 December 2026
TIME   7:00 PM Onwards
VENUE  Shree Ram Garden, Near Ganna Shodh
       Parishad, Reti Road, Shahjahanpur
-------------------------------------------
Tickets from ₹699            [ Book now ]
```

How many tickets are left is **never shown** to a buyer. A count only ever worries
somebody who was about to book, and a stale one (the page is cached) is worse than
none at all. A ticket type that has genuinely run out says "Sold out", and that is
the only thing a buyer is told about supply.

**Book now** jumps straight down to the ticket picker. Below the poster the page
continues: choose a ticket type, choose an offer, fill in the form, pay by UPI.

### Changing the words

Everything on the poster comes from `.env`, so no code change is needed for the next show:

| Setting | What it is | Leave empty? |
|---|---|---|
| `EVENT_NAME` | the big title | no |
| `EVENT_SUBTITLE` | the italic line under it | yes — the line disappears |
| `EVENT_PRESENTER` | shown as "Presented by ..." | yes |
| `EVENT_DATE` | date **and** time, with `+05:30` on the end | no |
| `EVENT_TIME_NOTE` | a word after the time, e.g. `Onwards` | yes |
| `EVENT_VENUE` | the full address | no |
| `EVENT_CITY` | short place name | yes |

Change them, restart the backend, and the poster, the emails, the WhatsApp message and
the ticket picture all follow.

### The one thing that is NOT in `.env`

The browser tab title and the link preview (what people see when the link is pasted into
WhatsApp) live in `frontend/index.html`. They are plain text baked in at build time,
because a crawler reading the link never runs the page's JavaScript. Edit the `<title>`
and the `og:` tags there, then rebuild.

### Long addresses

The ticket picture wraps a long venue onto as many lines as it needs. Before this show the
address was short enough that it never came up; now it is two lines, and there is a test
that checks nothing is drawn in the margins.

---

## 6i. The concert website (`website/`)

There are **two sites**:

| Address | What it is | Folder |
|---|---|---|
| `arambh-group.com` | the concert information site — the one you share | `website/` |
| `ticket.arambh-group.com` | the booking app: pay, get a QR, scan it at the gate | `frontend/` |

The information site is **plain HTML, CSS and one small JS file**. No React, no npm,
no build step — the files in `website/` *are* the site. Open `website/index.html` in a
browser and you are looking at the real thing.

### What is on it

Hero with the **concert poster** · the show · **the artists** (Ajay Hooda, and Raga Ki
Sufi Shaam with its tour history) · **how the night runs** (6 PM gates to 11 PM close) ·
ticket prices and combo offers · venue and how to get there · FAQ · **things to know
before you go** · **terms and conditions** · **contact** (the Garud Gym address and the
founders' phone numbers) · footer. A gold "Book tickets" bar is pinned to the bottom on
phones.

### The poster

`website/banner.jpg` (1920 × 1080) sits under the hero text, with `banner-960.jpg`
served to small screens through `srcset`. The same image is the `og:image`, so a link
pasted into WhatsApp shows the poster instead of a grey box. Both files were rendered
from the artwork PDF. To change the poster, drop in new JPEGs under the same two names
and keep the 16:9 shape.

### Things to know, and the terms

Two sections sit between the venue and the footer:

* **`#know` — Things to know.** Eight short cards: paid parking, ten minutes from the
  railway station, gates at 6 PM, open-air ground, tickets needed from age five, no pets,
  seats for Gold, Platinum and the combo offers, no re-entry once you leave.
* **`#terms` — Terms and conditions.** Seven collapsible headings (general acceptance;
  admission and entry; tickets and purchases; changes and liability; security and
  prohibited items; conduct and safety; recording and media). They are closed by default,
  so the page stays short, and open on a tap.

Both are plain HTML in `website/index.html` — edit the words there.

### Dark and light

A sun/moon button sits in the top bar. The choice is saved in `localStorage`, and the
first visit follows the phone's own setting. The theme is applied by a tiny script in
`<head>` **before** the page paints, so a dark-mode visitor never gets a white flash.

Every colour is a CSS variable defined twice — once under `html[data-theme='dark']`,
once under `html[data-theme='light']`. No other rule in the file knows which theme is on,
so a new component gets both themes for free.

### Prices: written in, then refreshed

The prices and the crossed-out MRPs are **typed into the HTML**, so the page is correct
and readable with no JavaScript and no server. On load, `script.js` asks
`ticket.arambh-group.com/api/event` for the live numbers and quietly replaces them.
If the ticket server is asleep (free plan) it gives up after 6 seconds and the written-in
numbers stay. The booking app is still the only place a price is ever *decided*.

For this to work, `https://arambh-group.com` must be in `EXTRA_ORIGINS` on the API, or
the browser blocks the call.

### The logo

`mark.svg` is the Arambh "A" with its gold ribbon and star, redrawn as SVG so it stays
sharp and follows the theme — the letter uses `currentColor`, so it is brown on cream and
cream on brown. It is **inlined** into the HTML rather than loaded with `<img>`, because
`currentColor` does not cross an `<img>` boundary. `favicon.svg` is the square version.

To use the original artwork instead, drop the file in as `website/logo.png` and replace
the `<span class="brand__mark">…</span>` contents with `<img src="/logo.png" alt="Arambh Group">`.

### Changing the words

Open `website/index.html` and edit it. It is one file and the sections are commented.

---

## 6j. Ad conversion tracking (Meta + Google)

The buying flow has no payment gateway, so the Purchase is sent from the server
when an operator approves the payment in the bank app.

What happens on each booking:

1. On `arambh-group.com`, accepting the cookie banner stores `arambh_consent`
   and `arambh_attribution` cookies on `.arambh-group.com`. On the booking site
   the consent checkbox starts **unchecked**; nothing is captured until it is
   ticked. Consent Mode v2 defaults everything to `denied` and GTM is loaded
   only after consent.
2. The browser sends `gclid`, `gbraid`, `wbraid`, `fbclid`, UTM values, `_fbp`,
   `_fbc` (built as `fb.1.<ms>.<fbclid>` when missing), page URL, IP and user
   agent with the order only when consent is true. The server stores them
   unchanged on the order; without consent they are dropped.
3. On **Approve**, the operator must enter the 12-digit UTR from the bank app.
   The same UTR is refused on a second order. The ticket is created and, only
   for consented orders, one queued event per platform is added
   (`conversion_events`, UNIQUE per order and platform).
4. A background task attempts the uploads immediately; a retry worker retries
   queued/failed events up to `CONVERSION_MAX_ATTEMPTS`. Every attempt, payload
   and response is logged. Failed uploads and pending orders older than
   `PENDING_ALERT_HOURS` appear as a banner on `/ops/orders`.

Until `CONVERSION_SENDING_ENABLED=true` and credentials are present in
`backend/.env`, events stay `queued` and no network call is made.

### Google Ads setup

1. Turn on **auto-tagging** in Google Ads (Admin > Account settings >
   Auto-tagging) so clicks carry `gclid`.
2. Create a conversion action with type **Website (Import from clicks)** /
   `UPLOAD_CLICKS` (offline conversion upload). Copy its ID and your 10-digit
   customer ID.
3. In Google Cloud enable the **Data Manager API**, create OAuth credentials,
   and get a refresh token with the `https://www.googleapis.com/auth/datamanager`
   scope. The Google account must have access to the Ads account (Standard or
   manager/MCC; set `GOOGLE_ADS_LOGIN_CUSTOMER_ID` for MCC).
4. Fill the `GOOGLE_ADS_*` and `GOOGLE_OAUTH_*` values in `backend/.env`.
   Keep `GOOGLE_DATAMANAGER_VALIDATE_ONLY=true` first; the API validates the
   payload without ingesting it. Set it to `false` only when you are ready.
   Google accepts offline conversions up to 90 days after the click, and a new
   conversion action may take a few hours before it accepts uploads.

### Meta setup

1. In Meta Events Manager choose your **dataset/pixel**. For testing, use a
   separate test dataset and copy its Test Event Code into
   `META_TEST_EVENT_CODE` (leave it empty in production).
2. Flat conversions are sent to the Conversions API endpoint
   `https://graph.facebook.com/v26.0/<PIXEL_ID>/events` with hashed email and
   phone, `_fbp`/`_fbc`, IP, user agent, amount in INR, `event_id=order_id`,
   and the verification time. `Purchase` is sent once per order.
3. Generate a Conversions API access token in Events Manager > dataset
   Settings > Generate access token and set `META_PIXEL_ID` and
   `META_CAPI_TOKEN`.

### GTM container (`GTM-N9LQJN3C`)

Both `arambh-group.com` and `ticket.arambh-group.com` load GTM only after
consent. In the GTM container add:

- Consent Mode v2 is already sent by the pages; make sure the container's
  consent checks use `ad_storage`, `ad_user_data`, `ad_personalization` and
  `analytics_storage`.
- **Google tag** for your Google Ads ID, and the **Conversion Linker** tag on
  all pages (needed to keep `gclid`/`gbraid`/`wbraid`).
- **Meta Pixel** base tag on all pages, with advanced matching allowed by
  consent; add a **Meta Lead** tag on Custom Event `lead` using `event_id`
  from the dataLayer so browser Lead and server Purchase share the order ID
  space. Server-to-server Purchase is sent by the backend, not GTM, so do not
  add a browser Purchase tag.

Browser `lead` dataLayer push (only after consent and successful order create):

```json
{ "event": "lead", "event_id": "ORD-XXXXXX", "value": 1000, "currency": "INR" }
```

### Testing checklist

- Run tests: `cd backend && .venv/bin/pytest -q`. `test_conversions.py` fakes
  both HTTP endpoints, checks test click IDs reach the database unchanged, and
  compares the stored payload with the sent payload.
- Manual: add `?gclid=TEST_GCLID&fbclid=TEST_FBCLID&utm_campaign=TEST` when
  opening the site, accept cookies/consent, book with a test email, approve
  with a 12-digit test UTR, then check `/ops/orders` alerts and
  `GET /api/admin/alerts`. Use `CONVERSION_SENDING_ENABLED=false` until the
  credentials are real.
- Google `validateOnly=true` returns validation warnings without recording a
  real conversion; Meta test events appear under Test Events for the test
  dataset.

## 7. Email

| `EMAIL_MODE` | What happens |
|---|---|
| `outbox` (default) | Nothing is sent. Every email is saved and shown on the Emails page. |
| `smtp` | The email is really sent with STARTTLS, and the result (sent / failed) is saved. |

Every email is saved in the database in both modes, so there is always a record.

### Buyers with no email address

The email box on the booking form is **optional**. An order without one is a normal order:
it is paid for, approved and given a ticket exactly the same way. The only difference is
that nothing is sent and **no row is written to the emails table** — there is no address to
send to, so a "saved" row would be a lie.

Those buyers read their ticket on **Find my ticket** (`/find`) with the name and mobile
number they booked with. The ops table shows "no email" in the buyer column, and the approve
dialog says so too, so an operator is never left wondering why no email went out.

### Sending real emails with Gmail

1. Turn on **2-Step Verification** on your Google account (needed for the next step).
2. Make an **App Password** at <https://myaccount.google.com/apppasswords>. You get 16 letters.
3. In `backend/.env`, put it in `SMTP_PASSWORD` **without the spaces**, and set:

   ```env
   EMAIL_MODE=smtp
   SMTP_USER=you@gmail.com
   SMTP_PASSWORD=abcdefghijklmnop
   EMAIL_FROM="Ajay Hooda Live <you@gmail.com>"
   ```
4. **Restart the server** — `.env` is read only when it starts.
5. Check it works before the event:

   ```bash
   cd backend
   python -m app.check_email you@example.com
   ```

   It sends one test email and explains the problem in simple English if it fails.

Your normal Gmail password will **not** work: Google blocks it for SMTP. Gmail also has a daily
sending limit (about 500 emails), which is plenty for one show.

---

## 8. Tests

```bash
cd backend
pytest                        # 161 tests
```

They cover the whole flow: seats, expiry, "I have paid", approve, reject, emails, WhatsApp, the
gate scan, and two tests where 8 requests arrive at the same moment (one ticket, one entry).
The WhatsApp tests never touch the network — Meta is replaced by a fake, so they check the
exact JSON that would have been sent.

---

## 9. How the safety works

- The **amount is always worked out on the server** (`quantity × TICKET_PRICE`). Anything the
  browser sends about money is ignored.
- The buyer is **never asked for a reference number**. Saying "I have paid" needs the order ID
  and the mobile number used to book, and it works only once per order.
- If an operator does note a reference number when approving, it can be used **only once**
  (unique in the database), so one bank payment can never approve two orders.
- To see an order you need the **order ID and the mobile number** used to book it.
- The ticket QR is `TKT-xxxx-xxxx.<signature>`. The signature is HMAC-SHA256 with
  `TICKET_SECRET`, so nobody can make a working ticket without that secret. The QR holds **no**
  personal data.
- **Approve** and **scan** are each a single conditional SQL `UPDATE`, so a double click or two
  gates scanning at once can never make two tickets or let two people in.
- Staff use a JWT token with a role (`admin` or `gate`) that expires after `JWT_HOURS`.
- Every scan is written to the scan log — good, used and fake.
- `.env` is never committed. Only `.env.example` is.

---

## 10. Testing the camera on a real phone

Browsers only allow the camera on `https` or `localhost`. To use a real phone:

```bash
cloudflared tunnel --url http://localhost:5173
```

Then add the tunnel host to `server.allowedHosts` in `frontend/vite.config.js`.

---

## 11. Common problems

| Problem | What to do |
|---|---|
| `address already in use` on port 8000 | Run the API on another port and start Vite with `VITE_API_TARGET=http://localhost:<port>` |
| Big warning about `change-me` at startup | Put real random values in `TICKET_SECRET` and `JWT_SECRET` |
| The scanner shows "No camera here" | You are not on `https` or `localhost`, or the camera is blocked. Use the "type the ticket text" box. |
| Ticket QR not visible in Gmail | Only the saved preview uses a `data:` image. The real email attaches the PNG and shows it with `cid:`. |
| `python -m app.seed` says nothing was changed | The database already has orders. Use `--reset` or `--add`. |

---

## 12. Not included (on purpose)

Payment gateway with auto-approval, one QR per seat, offline gate scanning, refund flow, and
hosting with Postgres + HTTPS. See section 18 of `claude.md`.

(WhatsApp tickets *were* on this list and have since been built — see section 6c.)
