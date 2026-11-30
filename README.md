# Seminar Registration

Flask app: registration form -> SQLite -> unique QR ticket -> emailed ticket -> check-in scanner.

## Run
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
STAFF_PASSWORD=choose-a-password .venv/bin/python app.py     # http://localhost:5000
```

| URL | Who | Purpose |
|---|---|---|
| `/` | attendees | registration form |
| `/checkin` | staff (login) | camera QR scanner + input for USB/Bluetooth barcode scanners |
| `/admin` | staff (login) | attendee list, email status, check-in times, QR images |

Staff login: user `staff` (override with `STAFF_USER`), password from `STAFF_PASSWORD`.
Camera access needs HTTPS (or localhost) in the phone's browser.

## Folder layout
```
app.py                  Flask routes, DB, QR, email
templates/base.html     shared layout (navbar, footer)
templates/register.html, checkin.html, admin.html   pages extending base.html
static/style.css        shared styles (no build step)
e2e_test.py             end-to-end test
```

## Email
Without `SMTP_HOST`, emails are saved to `outbox/<ticket>.eml` (open in any mail client to inspect).
For real delivery set:
```
SMTP_HOST=smtp.gmail.com SMTP_PORT=587 SMTP_USER=you@gmail.com SMTP_PASSWORD=<app password> MAIL_FROM=you@gmail.com
```
(SendGrid: `SMTP_HOST=smtp.sendgrid.net`, `SMTP_USER=apikey`, `SMTP_PASSWORD=<API key>`.)
Also: `EVENT_NAME`, `EVENT_INFO`.

## Test
`.venv/bin/python e2e_test.py` runs register -> QR -> email -> check-in against a temp database.

## Notes
- QR content is a random 32-hex ticket ID, so no personal data is in the code.
- Second scan of the same ticket shows "Already checked in".
