# Putting this on Render

Three pieces: a **database** (Postgres), an **API** (FastAPI) and a **website** (React).
`render.yaml` in this folder describes all three, so Render can make them in one go.

Tested before writing this: the app creates its tables on Postgres, the one-ticket-one-entry
rule still holds when 8 gate scans arrive at the same moment, 8 simultaneous Approves still
make exactly one ticket, and a duplicate UTR is still refused.

---

## 1. Push to GitHub

```bash
cd "ticket payment system"
git init                       # if it is not a repository yet
git add -A
git commit -m "Concert ticket system"
git branch -M main
git remote add origin https://github.com/<you>/<repo>.git
git push -u origin main
```

`backend/.env` is in `.gitignore`, so your UPI id, Gmail password and WhatsApp token stay on
your machine. **Check that before you push**: `git status` must not list `.env`.

## 2. Create the services

Render dashboard → **New** → **Blueprint** → pick the repository. Render reads `render.yaml`
and offers `ticket-db`, `letstry-ticket-api` and `letstry-ticket-web`. It will ask you for every value marked
`sync: false` — that is the list in section 3.

`TICKET_SECRET` and `JWT_SECRET` are **invented by Render**, not typed by you. They never
appear in the repository.

## 3. The values Render will ask for

| Key | Example | Notes |
|---|---|---|
| `EVENT_NAME` | `Ajay Hooda Live Concert` | |
| `EVENT_SUBTITLE` | `With Raga Ki Sufi Shaam` | second line on the poster; may be empty |
| `EVENT_PRESENTER` | `Arambh Group` | shown as "Presented by ..."; may be empty |
| `EVENT_TIME_NOTE` | `Onwards` | after the time: "7:00 PM Onwards"; may be empty |
| `EVENT_CITY` | `Shahjahanpur` | short place name; may be empty |
| `EVENT_DATE` | `2026-12-20T19:00:00+05:30` | keep the `+05:30` |
| `EVENT_VENUE` | `Open Air Grounds, New Delhi` | |
| `TICKET_PRICE` | `500` | whole rupees |
| `TOTAL_SEATS` | `1500` | the real number for your show |
| `UPI_ID` | `8851951492@ptyes` | money lands here |
| `UPI_PAYEE_NAME` | `Arambh Group` | shown in the buyer's UPI app |
| `SUPPORT_CONTACT` | your email or phone | printed on every page |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | **pick a long password** | can approve money |
| `GATE_USERNAME` / `GATE_PASSWORD` | a different one | scanner only |
| `SMTP_HOST` | `smtp.gmail.com` | |
| `SMTP_USER` | `you@gmail.com` | |
| `SMTP_PASSWORD` | the 16-letter app password | no spaces |
| `EMAIL_FROM` | `Ajay Hooda Live <you@gmail.com>` | |
| `FRONTEND_URL` | `https://letstry-ticket-web.onrender.com` | **after** the website's first deploy |
| `WHATSAPP_*` | leave blank for now | see README section 5c |

The staff passwords are the only thing standing between a stranger and your approve button.
Use something long. Do not reuse `admin12345`.

## 4. Two things to fix after the first deploy

1. **The API's real address.** If `letstry-ticket-api` was taken, Render names it something else. Open
   `render.yaml`, change the rewrite destination to the real address, and push:

   ```yaml
   - type: rewrite
     source: /api/*
     destination: https://<your-real-api-name>.onrender.com/api/*
   ```
2. **`FRONTEND_URL`.** Set it to the website's address. Every ticket link in every email is
   built from it, so if it is wrong, 1500 emails carry a broken link.

## 5. Plans, and why the free ones will hurt you on event day

| | Free | What goes wrong | Paid |
|---|---|---|---|
| Postgres | free 30 days, then **deleted** | your sales records disappear | ~$7/month |
| API | sleeps after 15 min idle | first buyer (and the first gate scan) waits ~50 seconds | Starter ~$7/month |
| Website | free, no sleep | fine | — |

`render.yaml` already asks for the paid **starter** API, because a gate scanner that takes 50
seconds to wake up is a queue at the gate. About ₹1,200/month for both — against 1500 tickets,
that is nothing. **Take a database backup after the show.**

## 5b. Buyers you already sold to

Render gives you a shell on the API service (**Shell** tab in the dashboard). Upload the CSV
there, or commit it to the repository temporarily, then:

```bash
python -m app.import_buyers buyers.csv            # look first
python -m app.import_buyers buyers.csv --commit   # do it
```

Set `TOTAL_SEATS` high enough **before** importing, or it will refuse and tell you the number
to use. Then tell your buyers to go to `https://<your-site>/find` with the phone number and
name they booked with.

---

## 6. Check it before you sell anything

```
https://<your-site>/                 buy a ticket (use ₹1 by setting TICKET_PRICE=1 first)
https://<your-site>/ops/login        admin login -> approve it
                                     the email arrives with the QR
https://<your-site>/ops/scanner      gate login -> scan it -> VALID
                                     scan the same one again -> ALREADY_USED
https://<your-site>/find             phone + name -> the same QR appears
```

Then set `TICKET_PRICE` back to the real price and **delete the test order** before you open
sales. The camera scanner only works over HTTPS, which Render gives you automatically.

## 7. On the night

* Open the scanner on two phones (gate login) so one queue does not form.
* Keep the Orders page open on a laptop with **Pending** showing — that is your approve queue.
* If the internet at the venue fails, the scanner stops working. Have the **Scan log** page
  open beforehand and a printed list of valid ticket IDs as a fallback.
