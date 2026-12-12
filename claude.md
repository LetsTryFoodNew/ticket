# CLAUDE.md — Concert Ticket System (Dummy / Demo)

## 1. What we are building

A small website to sell tickets for **one concert**.

- The buyer pays with **UPI** by scanning **my own UPI QR**. There is **no payment gateway**.
- After paying, the buyer presses **"I have paid"**. **Nothing is typed** — asking for a
  12-digit UTR was the worst part of buying a ticket, so it is gone.
- An operator **checks the bank app by hand**, matching the payment by **name, phone number,
  email and amount** (the order ID also travels with the payment as the UPI note), and clicks
  **Approve** or **Reject** on the operations page.
- On **Approve**, the server **creates a ticket with a signed QR code** and **emails it** to the buyer.
- At the gate, staff **scan the QR**. Each QR works **only once**. A copy or screenshot is rejected on the second scan.

This is a **dummy / demo system**. Keep it simple. But the **security rules in section 7 are must-follow**.

There are two sides:
- **Buyer side**: event page, pay page, "My ticket" page.
- **Operations side**: staff login, orders dashboard (approve / reject), gate scanner, email outbox, scan log.

```
BUYING (online)
Buyer form ──► Pays my UPI QR ──► "I have paid" ──► Order = pending
                                                        │
   Operator checks bank app (name / phone / email / amount) ◄───┘
                          │                │
                       Approve           Reject
                          │                │
          Ticket + signed QR created    "Payment not found" email
          Ticket email sent

ENTRY (concert day)
Staff scans QR ──► Server checks signature + status
                      ├─ first scan  ──► VALID, mark ticket as used
                      ├─ scan again  ──► ALREADY USED (reject)
                      └─ fake QR     ──► FAKE (reject)
```

---

## 2. Tech stack (do not change without asking me)

| Part | Choice |
|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn |
| Database | SQLite with SQLAlchemy 2.0 (typed `Mapped[...]` style) |
| Validation / config | Pydantic v2, pydantic-settings |
| QR images | `qrcode[pil]` (Pillow) |
| Staff login | PyJWT (Bearer token) |
| Email | Python stdlib `smtplib` + `email`. Two modes: `outbox` (save only) and `smtp` (really send) |
| Tests | pytest + FastAPI `TestClient` |
| Frontend | React + Vite, **JavaScript** (no TypeScript), `react-router-dom` |
| QR scanner | `html5-qrcode` |
| Styling | Plain CSS with CSS variables in one `styles.css`. No UI kit, no Tailwind. |

No payment gateway. No paid services. **Ask me before adding any other library.**

---

## 3. Folder structure

```
concert-tickets/
├── CLAUDE.md
├── README.md
├── .gitignore                 # must include .env, *.db, node_modules, .venv
├── backend/
│   ├── requirements.txt
│   ├── .env.example
│   ├── app/
│   │   ├── main.py            # FastAPI app, CORS, routers, create tables on startup
│   │   ├── config.py          # Settings from .env (pydantic-settings)
│   │   ├── db.py              # engine, SessionLocal, Base, get_db dependency
│   │   ├── models.py          # Order, Ticket, Email, ScanLog
│   │   ├── schemas.py         # Pydantic request / response models
│   │   ├── security.py        # ticket QR signing, JWT tokens, role checks
│   │   ├── ids.py             # random readable IDs (ORD-..., TKT-...)
│   │   ├── seed.py            # demo data: python -m app.seed
│   │   ├── services/
│   │   │   ├── orders.py      # create order, seats left, expire old orders, submit UTR
│   │   │   ├── tickets.py     # approve → create ticket, reject, cancel, scan logic
│   │   │   ├── qr.py          # PNG bytes / data URLs for UPI QR and ticket QR
│   │   │   └── mailer.py      # build emails, save to outbox or send by SMTP
│   │   ├── routers/
│   │   │   ├── public.py      # /api/event, /api/orders/...
│   │   │   ├── auth.py        # /api/auth/login
│   │   │   ├── admin.py       # /api/admin/...
│   │   │   └── gate.py        # /api/gate/scan
│   │   └── email_templates/   # order_received.html, ticket.html, rejected.html
│   └── tests/
│       ├── conftest.py        # fresh temp SQLite DB per test + test settings
│       └── test_flow.py
└── frontend/
    ├── package.json
    ├── vite.config.js         # proxy /api → http://localhost:8000
    ├── index.html
    └── src/
        ├── main.jsx
        ├── App.jsx            # all routes
        ├── api.js             # one fetch wrapper; adds Bearer token on ops calls
        ├── auth.js            # save / read token, role, username in localStorage
        ├── format.js          # ₹ money format, IST date/time format
        ├── styles.css
        ├── components/        # Layout, StatusBadge, CopyButton, ConfirmDialog, ErrorBox, Spinner
        └── pages/
            ├── buyer/         # EventPage.jsx, PayPage.jsx, MyTicketPage.jsx
            └── ops/           # LoginPage.jsx, OrdersPage.jsx, ScannerPage.jsx, EmailsPage.jsx, ScanLogPage.jsx
```

---

## 4. Config (`backend/.env.example`)

```env
# Event
EVENT_NAME="Ajay Hooda Live Concert"
EVENT_DATE="2026-12-25T19:00:00+05:30"
EVENT_VENUE="Shree Ram Garden, Near Ganna Shodh Parishad, Reti Road, Shahjahanpur"
EVENT_SUBTITLE="With Raga Ki Sufi Shaam"   # second line on the poster
EVENT_PRESENTER="Arambh Group"             # "Presented by ..."
EVENT_TIME_NOTE="Onwards"                  # after the time: "7:00 PM Onwards"
EVENT_CITY="Shahjahanpur"
TICKET_PRICE=500                 # fallback only; real prices live in backend/tiers.json
TOTAL_SEATS=200
MAX_TICKETS_PER_ORDER=6
PAYMENT_WINDOW_MINUTES=30        # unpaid orders expire after this
SUPPORT_CONTACT="support@example.com"

# UPI (my own UPI ID — money comes straight to my bank)
UPI_ID=yourname@okaxis
UPI_PAYEE_NAME="Arambh Group"

# Secrets — make long random strings:
# python -c "import secrets; print(secrets.token_urlsafe(48))"
TICKET_SECRET=change-me
JWT_SECRET=change-me
JWT_HOURS=12

# Staff logins
ADMIN_USERNAME=admin
ADMIN_PASSWORD=change-me         # can approve / reject / scan / see everything
GATE_USERNAME=gate
GATE_PASSWORD=change-me          # can ONLY use the scanner

# Email
EMAIL_MODE=outbox                # outbox = save only (demo), smtp = really send
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=                   # Gmail "App Password", not the normal password
EMAIL_FROM="Ajay Hooda Live <you@gmail.com>"

# App
FRONTEND_URL=http://localhost:5173   # for CORS and links inside emails
DATABASE_URL=sqlite:///./tickets.db
TIMEZONE=Asia/Kolkata
```

If `TICKET_SECRET` or `JWT_SECRET` is still `change-me`, print a **big warning** in the logs at startup.

---

## 5. Data model

### `orders`
| Column | Type | Notes |
|---|---|---|
| id | str, PK | e.g. `ORD-7K2M9Q` |
| name | str | 2–60 characters |
| email | str, nullable | **optional**: a valid email, or empty. Without one the buyer reads the ticket on the Find my ticket page (name + phone) and no email is sent or logged. |
| phone | str | Indian mobile: 10 digits, starts with 6–9 |
| quantity | int | 1 to `MAX_TICKETS_PER_ORDER` |
| amount | int | `quantity × TICKET_PRICE` in rupees. **Always calculated on the server.** |
| status | str | `awaiting_payment` / `pending` / `approved` / `rejected` / `expired` |
| utr | str, nullable, **UNIQUE** | 12 digits. The buyer never fills this in; only an operator can, when approving. |
| utr_attempts | int, default 0 | max 5 "I have paid" tries |
| reject_reason | str, nullable | |
| decided_by | str, nullable | staff username |
| created_at | datetime (UTC) | |
| expires_at | datetime (UTC) | `created_at + PAYMENT_WINDOW_MINUTES` |
| utr_submitted_at | datetime, nullable | |
| decided_at | datetime, nullable | |

### `tickets`
| Column | Type | Notes |
|---|---|---|
| id | str, PK | e.g. `TKT-8F3K-29QX` |
| order_id | str, FK → orders.id, **UNIQUE** | one ticket per order |
| seats | int | = order quantity (the group enters together) |
| status | str | `unused` / `used` / `cancelled` |
| used_at | datetime, nullable | |
| scanned_by | str, nullable | staff username |
| cancel_reason | str, nullable | |
| created_at | datetime (UTC) | |

### `coupons`
| Column | Type | Notes |
|---|---|---|
| id | int, PK | |
| code | str, **UNIQUE** | what the buyer types, always upper case, 3–24 letters/numbers |
| name | str | staff label, e.g. "Launch week" |
| percent_off | int | 1 to 90 |
| active | bool | switched off instead of deleted once used |
| created_by | str | staff username |
| created_at | datetime (UTC) | |

Orders also carry `coupon_code` (nullable) and `discount` (int rupees, default 0).
`amount` is **already** the reduced amount — it is what the buyer pays and what the UPI QR asks for.

### `emails` (log of every email — also the demo "outbox")
| Column | Type | Notes |
|---|---|---|
| id | int, PK | |
| order_id | str | |
| to_address | str | |
| subject | str | |
| kind | str | `order_received` / `ticket` / `rejected` |
| html_preview | text | QR as a `data:` URL so it shows in the browser |
| status | str | `saved` (outbox mode) / `sent` / `failed` |
| error | str, nullable | |
| created_at | datetime (UTC) | |

### `scan_logs`
| Column | Type | Notes |
|---|---|---|
| id | int, PK | |
| raw_text | str | first 200 characters of what was scanned |
| ticket_id | str, nullable | |
| result | str | `VALID` / `ALREADY_USED` / `FAKE` / `CANCELLED` |
| scanned_by | str | |
| created_at | datetime (UTC) | |

---

## 6. Order status flow

```
awaiting_payment ──(not confirmed within 30 min)──► expired
      │
      │ buyer presses "I have paid"
      ▼
   pending ──(operator: Reject)──► rejected     → "payment not found" email
      │
      │ operator checks bank app → Approve
      ▼
   approved → ticket created (unused) → ticket email with QR
                    │
                    │ first scan at gate
                    ▼
                   used → every next scan = ALREADY_USED
```

- **Seats held** = quantity of orders in `awaiting_payment` (not expired) + `pending` + `approved`.
  `seats_left = TOTAL_SEATS − seats held`.
- **Expiry is lazy**: before counting seats or reading an order, mark every `awaiting_payment` order with `expires_at < now` as `expired`. No background scheduler.

---

## 7. Security rules (MUST follow)

1. **Never trust the client for money.** `amount = quantity × TICKET_PRICE` is calculated on the server. Ignore any price sent by the frontend.
2. **The buyer is never asked for a reference number.** `POST /api/orders/{id}/paid` needs
   only the phone number that proves the order is theirs. The operator may *optionally* note
   the reference their own bank app shows when approving; when one is given it must be exactly
   12 digits (`^\d{12}$`) and stays UNIQUE in the database (DB constraint + friendly 409: "This
   UPI reference number is already used for another order."), so one bank payment can never
   approve two orders.
3. **Buyer ownership**: to view an order or submit a UTR, the buyer sends the **order ID and the phone number** used in the order. Wrong phone → 404 "Order not found." (do not say which part is wrong).
4. **Ticket QR content** = `<ticket_id>.<sig>` where `sig = HMAC-SHA256(TICKET_SECRET, ticket_id)` as hex, first 16 characters. Check it with `hmac.compare_digest`. The QR contains **no personal data**.
5. **IDs are random**, made with the `secrets` module, from the alphabet `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (no 0/O/1/I). Never sequential numbers.
6. **One-time scan must be atomic** — one SQL statement:
   ```sql
   UPDATE tickets SET status='used', used_at=:now, scanned_by=:staff
   WHERE id=:id AND status='unused'
   ```
   rowcount 1 → `VALID`. rowcount 0 → read the ticket and return `ALREADY_USED` (with `used_at`) or `CANCELLED`.
   **Never** do "read first, then write if unused" in two steps.
7. **Approve must be atomic too**:
   `UPDATE orders SET status='approved', ... WHERE id=:id AND status='pending'`. rowcount 0 → 409.
   A double-click or two operators clicking at the same time must **never** create two tickets. (Also `UNIQUE(order_id)` on tickets.)
8. **Staff auth**: JWT Bearer token with `role` = `admin` or `gate`, expires after `JWT_HOURS`.
   `/api/admin/*` needs `admin`. `/api/gate/*` needs `gate` or `admin`.
   Compare passwords with `hmac.compare_digest`. Wrong login → 401 with a general message.
9. **Secrets only in `.env`.** `.env` is in `.gitignore`. Only `.env.example` is committed.
10. **The operator must check the amount**, not only the UTR. The approve dialog shows the amount in big text.
11. Never log passwords or full tokens. Log every scan in `scan_logs`.
12. CORS: allow only `FRONTEND_URL`.
13. **Coupons are server-side money too.** The browser sends only the code; the percentage and
    the rupees off come from the `coupons` table. The discount is rounded **down** to whole
    rupees. How much a code may take off a ticket type is `max_discount_percent` in
    `tiers.json` — 5% on General, 10% above it; `0` bars codes from a type altogether. A code
    worth more is **trimmed** to the ceiling, never refused. The rupees are **stored on the
    order**, so changing or switching off a
    code never re-prices an order already placed. An unknown code and a switched-off code give
    the identical 404, and wrong guesses from one caller are capped.

---

## 8. Backend API

All JSON. Prefix `/api`. Times are returned as ISO 8601 in IST (`+05:30`).
Errors always look like: `{"detail": "Simple English message."}`

### Public (buyer)
| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/health` | – | `{"ok": true}` |
| GET | `/api/event` | – | name, date, venue, price, seats_left, max_per_order, sold_out |
| POST | `/api/orders` | `{name, phone, quantity, email?}` | `{order_id, amount, expires_at, payment: {upi_id, upi_link, upi_qr}}` |
| GET | `/api/orders/{order_id}?phone=` | – | Order view (below) |
| POST | `/api/orders/{order_id}/paid` | `{phone}` | Order view (status now `pending`). `utr` is accepted but optional and the booking page never sends it. |
| POST | `/api/coupons/check` | `{code, tier?, offer?, quantity?}` | `{code, name, percent_off, amount, discount, final_amount}` — read only, makes nothing |
| GET | `/api/orders/{order_id}/ticket.png?phone=` | – | Ticket PNG download (only when approved) |

**Order view**: `{order_id, status, name, email, quantity, amount, created_at, expires_at, reject_reason, payment, ticket}`
- `payment` = `{upi_id, upi_link, upi_qr}` only when `awaiting_payment`, else `null`.
- `ticket` = `{ticket_id, seats, status, qr_png}` only when `approved`, else `null`.

**UPI link**: `upi://pay?pa={UPI_ID}&pn={UPI_PAYEE_NAME}&am={amount}.00&cu=INR&tn={order_id}` (URL-encode the values).
`upi_qr` = PNG data URL of that link.

**Errors**: quantity more than seats left → 400 "Only N seats left."; sold out → 400; expired order → 410 "This order has expired. Please place a new order."; "I have paid" on a non-`awaiting_payment` order → 409 "You already told us you paid."; duplicate reference → 409; too many tries → 429.

### Auth
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/auth/login` | `{username, password}` | `{token, role, username}` |

### Admin (role `admin`)
| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/admin/stats` | – | total_seats, sold_seats (approved), held_seats (awaiting + pending), seats_left, pending_orders, revenue (sum of approved amounts), checked_in_seats |
| GET | `/api/admin/orders` | `?status=&q=` | List. `q` searches order ID / name / phone / UTR. Pending = oldest first (first come, first served). Others = newest first. Approved rows include `ticket_id`, `ticket_status`, `qr_text` (for testing the scanner without a camera). |
| POST | `/api/admin/orders/{id}/approve` | `{utr?}` (optional) | Order + ticket. Ticket email goes in the background. `utr` only records what the operator sees in the bank app. |
| POST | `/api/admin/orders/{id}/reject` | `{reason}` | Order. Rejected email goes in the background. |
| POST | `/api/admin/orders/{id}/resend-ticket` | – | Sends the ticket email again |
| POST | `/api/admin/tickets/{ticket_id}/cancel` | `{reason}` | Ticket status `cancelled` (for refunds) |
| GET | `/api/admin/coupons` | – | Every code, with `times_used` and `discount_given` |
| POST | `/api/admin/coupons` | `{name, code, percent_off}` | New code. Duplicate → 409 |
| POST | `/api/admin/coupons/{code}/active` | `{active}` | Switch a code on or off |
| DELETE | `/api/admin/coupons/{code}` | – | Only if never used, else 409 |
| GET | `/api/admin/emails` | – | List (without HTML) |
| GET | `/api/admin/emails/{id}` | – | One email with `html_preview` |
| GET | `/api/admin/scans` | `?limit=50` | Recent scan log |

### Gate (role `gate` or `admin`)
| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/gate/scan` | `{qr_text}` | `{result, message, ticket_id?, name?, seats?, used_at?, scanned_by?}` |

**Scan results** (simple English messages):
| result | message |
|---|---|
| `VALID` | "Valid ticket. Let them in." + name + seats |
| `ALREADY_USED` | "Already used at 7:42 PM (by gate)." |
| `FAKE` | "Fake or unknown ticket. Do not allow." |
| `CANCELLED` | "This ticket was cancelled." |

Scan check order: bad format → `FAKE`; wrong signature → `FAKE`; ticket not in DB → `FAKE`; then the atomic update from rule 6.

---

## 9. Emails

- Send in FastAPI `BackgroundTasks` so Approve returns quickly.
- **Every** email is saved in the `emails` table, in both modes.
- `EMAIL_MODE=outbox`: do not send. Status = `saved`. The ops "Emails" page shows them (demo mailbox).
- `EMAIL_MODE=smtp`: send with STARTTLS. Status = `sent`, or `failed` + error text. Failed emails show a "Resend" button.
- In the **real** email, attach the ticket PNG and show it inline with `cid:` (Gmail blocks `data:` images). In `html_preview` (DB), use a `data:` URL so it shows in the browser.
- Send `multipart/alternative`: plain text + HTML. Inline CSS only. Mobile friendly. Simple English.

**Templates**
1. `order_received` (after UTR is submitted)
   Subject: `We got your order {order_id}`
   Body: amount, UTR, "We will check your payment and send your ticket within a few hours." + link to My Ticket page.
2. `ticket` (after Approve)
   Subject: `Your ticket for {EVENT_NAME} – {date}`
   Body: name, ticket ID, seats, date, venue, QR image, "Show this QR at the gate. It works only once, so do not share it." + link to My Ticket page. Attach `ticket-{ticket_id}.png`.
3. `rejected`
   Subject: `Payment not found for order {order_id}`
   Body: reason, "If you did pay, contact {SUPPORT_CONTACT} with your UTR number."

**Ticket PNG**: the QR code, with text drawn below it using Pillow: event name, date, ticket ID, "Seats: N".

---

## 10. Frontend — buyer side

All buyer pages are **mobile-first** (max width ~480px, centered).

### `/` — Event page
- Event card: name, date and time (IST), venue, price.
  **Never show how many tickets are left** - not on the poster and not on a ticket type.
  When something is sold out, show "Sold out" (and disable the form when the whole show is).
  `seats_left` still comes down from `/api/event`; it is used only to cap the quantity
  dropdown.
- Form: name, email, phone (show `+91` before the input), quantity (1 to max).
- Live total: `2 × ₹500 = ₹1,000`.
- Submit → `POST /api/orders` → save `{order_id, phone}` in localStorage → go to `/pay/:orderId`.

### `/pay/:orderId` — Pay page
- **Step 1 — Pay ₹1,000**: big UPI QR, UPI ID with a Copy button, "Open UPI app" button (uses `upi_link`, show only on mobile), countdown "Pay within 29:41".
- Warning: "Pay the exact amount. A wrong amount means the order will be rejected."
- **Step 2 — "I have paid"**: one green button, nothing to type. It is disabled once the
  countdown runs out.
- Help box "How will you find my payment?": the order number rides along as the UPI note, and
  we can see the name and the amount in the bank app. Pay the exact amount, from an account in
  the same name where possible.
- Submit → success screen: "Order received! We are checking your payment. Your ticket will come to {email}." + link to My Ticket.
- If the order is expired → message + "Start again" button.
- If the order is already pending / approved / rejected → show the My Ticket view.

### `/ticket` and `/ticket/:orderId` — My ticket
- Inputs: order ID + phone (pre-fill from the URL or localStorage).
- Status card:
  - `awaiting_payment` → "Payment not done yet" + button to the pay page
  - `pending` → yellow "We are checking your payment" (auto-refresh every 20 s)
  - `approved` → big ticket QR, ticket ID, seats, event details, "Download ticket" button (PNG), note "Works only once"
  - `rejected` → reason + support contact
  - `expired` → "This order expired" + "Buy again" button

---

## 11. Frontend — operations side

### Access rules
- No token → go to `/ops/login`.
- `gate` role can open **only** `/ops/scan`.
- Any 401 from the API → log out and go to login.
- Top bar (admin): Orders · Scanner · Emails · Scan log · username (role) · Logout.

### `/ops/login`
Username + password → save token. Admin goes to `/ops/orders`, gate goes to `/ops/scan`.

### `/ops/orders` (admin)
- Stats cards on top: Seats sold, Seats left, Pending orders, Revenue (₹), Checked in.
- Tabs: **Pending** (default, with count badge) · Approved · Rejected · Expired · All. Search box (order ID / name / phone / UTR).
- Table columns: Time (IST + "5 min ago"), Order ID, **Buyer (name + phone + email)**, Type, Qty, **Amount (big)**, Reference (usually empty), Status badge, Actions.
- Pending row actions: **Approve** (green) and **Reject** (red).
- **Approve dialog**: the **amount in big text**, then the buyer's name, phone and email, and
  the order ID that appears as the UPI note. Plus an **optional** "Reference number from your
  bank app" box, for the operator's own records. → [Yes, approve] [Cancel].
- **Reject dialog**: reason dropdown — "Payment not found in bank", "Amount does not match", "Duplicate payment", "Other" (+ text box).
- Approved row: ticket ID, checked in yes/no, "Resend ticket", "Cancel ticket", "Copy QR text" (for testing the scanner).
- Auto-refresh every 15 s.

### `/ops/scan` (gate + admin) — mobile-first
- Camera scanner with `html5-qrcode`, back camera by default.
- After a scan: pause the camera, call the API, show a **full-screen colored result**:
  green `VALID` (name + seats in big text), red `ALREADY_USED` (with time), red `FAKE`, orange `CANCELLED`.
  Short vibration with `navigator.vibrate` if supported. "Scan next" button + auto-reset after 4 s.
- Ignore the same QR text again within 3 seconds (the camera reads one QR many times).
- In React StrictMode the effect runs twice in dev — stop and clear the scanner in the cleanup function so the camera does not start twice.
- Fallback for testing: "Type / paste QR text" input + Check button.
- Small counter: "Checked in: N seats".

### `/ops/coupons` (admin)
Make a code (name, code, percent). Table: code, name, discount, times used, rupees given away,
on/off, who made it. "Switch off" for any code; "Delete" only on a code nobody has used.
A line at the top names each ticket type's discount ceiling.

### `/ops/emails` (admin)
List (time, to, subject, kind, status) + preview pane (`<iframe sandbox srcDoc=...>`). "Resend" for failed ticket emails.

### `/ops/scans` (admin)
Last 50 scans: time, ticket ID, result (colored), scanned by.

---

## 12. UI and text style

- **Simple English everywhere.** Short sentences. No technical words on buyer pages.
- Money: `₹1,000` (`en-IN` format). Time: IST, e.g. "20 Dec 2026, 7:00 PM".
- Colors: green = approved / valid, yellow = pending, red = rejected / fake / already used, grey = expired.
- Every button shows a loading state. Every error is shown in a red box with the API `detail` message.
- Inputs have labels. Buttons have text. Good contrast. Big tap targets on mobile.

---

## 13. Build plan — work phase by phase

Do **one phase at a time**. After each phase:
1. Run the tests.
2. Tell me in simple English what you built and how I can try it.
3. **Wait for my "ok"** before starting the next phase.

| Phase | What to build |
|---|---|
| 1 | Backend base: `config`, `db`, `models`, `ids`, `/api/health`, `/api/event`, pytest setup with a temp DB |
| 2 | Buyer order API: create order, UPI link + QR, submit UTR, get order, lazy expiry, seat counting |
| 3 | Staff login + admin API: login (JWT + roles), orders list, approve (ticket + signed QR), reject, stats |
| 4 | Emails: templates, outbox + smtp modes, background sending, resend, emails API, ticket PNG |
| 5 | Gate scan API + scan log + cancel ticket. **All tests in section 14 pass.** |
| 6 | Frontend setup (Vite + router + `api.js` + styles) and buyer pages |
| 7 | Frontend operations pages |
| 8 | Seed data (`python -m app.seed`), `README.md` with run steps, final check using the demo script (section 15) |

---

## 14. Tests that must pass (`backend/tests/`)

1. `GET /api/event` on an empty DB → `seats_left == TOTAL_SEATS`.
2. Create order → status `awaiting_payment`, `amount == quantity × price`, ID matches `^ORD-[A-Z2-9]{6}$`, `upi_link` contains `am=1000.00` and `tn=ORD-...`.
3. Sending `amount: 1` in the create body is ignored (amount still correct).
4. Quantity 0 or more than max → 422. Quantity more than seats left → 400.
5. Bad phone → 422. A bad email → 422; no email at all, or an empty one → fine, and nothing is emailed for that order.
6. "I have paid": wrong phone → 404; right phone → `pending`, `utr` still `NULL`, and one
   `order_received` email row that mentions no reference number. Saying it twice → 409.
   Two different orders can both say it.
7. The operator's optional reference: noted on approve; the same reference on a second order
   → 409 and **no ticket made**; not 12 digits → 422; approving with no reference works.
8. Expired order (set `expires_at` in the past) → "I have paid" 410, and its seats count as free again.
9. Admin endpoint: no token → 401; gate token → 403; admin token → 200.
10. Approve pending → `approved`, exactly 1 ticket, 1 `ticket` email row. Approve again → 409, still exactly 1 ticket.
11. Approve an order that is `awaiting_payment` or `rejected` → 409.
12. Reject → `rejected` + reason + `rejected` email row; no ticket created.
13. Scan valid QR → `VALID` with name and seats. Scan the same QR again → `ALREADY_USED` with `used_at`.
14. QR with a changed signature → `FAKE`. Random text → `FAKE`. Correctly signed but unknown ticket ID → `FAKE`.
15. Cancelled ticket → `CANCELLED`.
16. Buyer `GET` approved order → has `ticket.qr_png`. Wrong phone → 404.
17. Sold out: when all seats are held, a new order → 400.
18. Every scan creates one `scan_logs` row.
19. Coupons: a code takes the right rupees off (rounded down); a code bigger than a type's
    `max_discount_percent` is trimmed to it (and says so); a type with a ceiling of `0` → 400
    and **no order is created**; an unknown and a switched-off code both → 404 with the same
    message;
    `amount`/`discount`/`percent_off` sent by the browser are ignored; switching a code off or
    changing its percentage leaves orders already placed untouched; a used code cannot be
    deleted (409); only wrong guesses count against the cap.

---

## 15. Manual demo script

1. Start backend and frontend (section 16) with `EMAIL_MODE=outbox`.
2. Open `http://localhost:5173` → buy 2 tickets.
3. Pay page shows a QR for ₹1,000 → press **"I have paid"**. Nothing to type.
4. Open `http://localhost:5173/ops/login` → log in as admin → **Pending** tab shows the order → **Approve**.
5. **Emails** page → the ticket email with QR is there.
6. **My ticket** page (order ID + phone) → the QR is shown.
7. **Scanner** page → paste the QR text (from "Copy QR text") or scan with the camera → green **VALID**.
   Scan again → red **ALREADY USED**.
8. Approve two orders and type the same reference number in both approve dialogs → the second
   one is refused: "This UPI reference number is already used for another order."

---

## 16. Commands

```bash
# Backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env   — then edit values
uvicorn app.main:app --reload --port 8000
pytest -q
python -m app.seed                 # optional demo data

# Frontend
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

- API docs: `http://localhost:8000/docs`
- Vite proxies `/api` to `http://localhost:8000`, so the frontend calls `/api/...` with no CORS problems in dev.
- **Phone camera**: the camera works only on `https` or `localhost`. To test the scanner on a real phone, run a tunnel to port 5173 (for example `cloudflared tunnel --url http://localhost:5173`) and add the tunnel host to Vite `server.allowedHosts`.

---

## 17. Coding rules

- Python: type hints everywhere. Business logic in `services/`. Routers stay thin.
- One DB session per request via `get_db`. Commit once per action.
- All datetimes stored as timezone-aware **UTC**. Convert to IST only for display and emails.
- Money = **integer rupees**. Never float.
- Use `logging`, not `print`.
- All "mark order as paid" logic lives in **one** function: `services/tickets.py::approve_order(db, order_id, by)`. (Later a payment gateway webhook can call the same function.)
- Frontend: function components + hooks. All fetch calls go through `api.js`. No global state library.
- Code must work on **Windows, macOS and Linux** (use `pathlib`, no shell-only tricks).
- Keep it simple — this is a demo. Do not over-engineer. Ask before adding libraries.

---

## 18. Not now (later ideas — do NOT build these now)

- Payment gateway (Razorpay / Cashfree) with webhook for auto-approve
- Sending tickets on WhatsApp
- One QR per seat (separate ticket for each person)
- Offline gate scanning
- Refund flow
- Postgres + HTTPS hosting for real use