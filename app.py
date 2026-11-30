"""Seminar registration: form -> SQLite -> QR ticket -> email -> check-in scanner."""
import os
import re
import secrets
import smtplib
import sqlite3
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import qrcode
from flask import (Flask, Response, g, jsonify, render_template, request,
                   send_from_directory)

BASE = Path(__file__).parent
DB_PATH = Path(os.environ.get("DB_PATH", BASE / "attendees.db"))
QR_DIR = Path(os.environ.get("QR_DIR", BASE / "qrcodes"))
OUTBOX = BASE / "outbox"  # emails are saved here when SMTP is not configured

EVENT_NAME = os.environ.get("EVENT_NAME", "Annual Tech Seminar")
EVENT_INFO = os.environ.get("EVENT_INFO", "Date and venue to be announced.")
STAFF_USER = os.environ.get("STAFF_USER", "staff")
STAFF_PASSWORD = os.environ.get("STAFF_PASSWORD", "change-me")

SMTP_HOST = os.environ.get("SMTP_HOST")  # e.g. smtp.gmail.com / smtp.sendgrid.net
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD")
MAIL_FROM = os.environ.get("MAIL_FROM", SMTP_USER or "noreply@example.com")

GOOGLE_SITE_VERIFICATION = os.environ.get("GOOGLE_SITE_VERIFICATION", "")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^\+?[0-9][0-9\s\-()]{6,19}$")

app = Flask(__name__)
QR_DIR.mkdir(exist_ok=True)
OUTBOX.mkdir(exist_ok=True)


@app.context_processor
def inject_site_settings():
    return {"google_verification": GOOGLE_SITE_VERIFICATION}


PRIVATE_PREFIXES = ("/checkin", "/admin", "/qr/", "/api/")


@app.after_request
def no_index_private(resp):
    """Keep staff pages, QR images and the API out of search results."""
    if request.path.startswith(PRIVATE_PREFIXES):
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    return resp


# ---------- database ----------
def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn:
        conn.close()


def init_db():
    with sqlite3.connect(DB_PATH) as c:
        c.execute("""CREATE TABLE IF NOT EXISTS attendees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id TEXT NOT NULL UNIQUE,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            organization TEXT NOT NULL,
            phone TEXT NOT NULL,
            created_at TEXT NOT NULL,
            email_status TEXT NOT NULL DEFAULT 'pending',
            checked_in_at TEXT)""")


init_db()


# ---------- auth for staff pages ----------
def staff_required(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*a, **kw):
        auth = request.authorization
        ok = (auth and secrets.compare_digest(auth.username or "", STAFF_USER)
              and secrets.compare_digest(auth.password or "", STAFF_PASSWORD))
        if not ok:
            return Response("Staff login required", 401,
                            {"WWW-Authenticate": 'Basic realm="Staff"'})
        return fn(*a, **kw)
    return wrapper


# ---------- QR + email ----------
def make_qr(ticket_id: str) -> Path:
    path = QR_DIR / f"{ticket_id}.png"
    qrcode.make(ticket_id, box_size=10, border=4).save(path)
    return path


def send_ticket(name: str, email: str, ticket_id: str, qr_path: Path) -> str:
    msg = EmailMessage()
    msg["Subject"] = f"Your ticket for {EVENT_NAME}"
    msg["From"] = MAIL_FROM
    msg["To"] = email
    msg.set_content(
        f"Hi {name},\n\nYou are registered for {EVENT_NAME}.\n{EVENT_INFO}\n\n"
        f"Show the attached QR code at check-in.\nTicket ID: {ticket_id}\n")
    msg.add_alternative(
        f"""<html><body style="font-family:Arial,sans-serif">
        <h2>You're registered, {name}!</h2>
        <p><b>{EVENT_NAME}</b><br>{EVENT_INFO}</p>
        <p>Show this QR code at the check-in desk:</p>
        <img src="cid:qr" alt="QR ticket" width="260" height="260">
        <p style="color:#666">Ticket ID: {ticket_id}</p></body></html>""",
        subtype="html")
    msg.get_payload()[1].add_related(qr_path.read_bytes(), "image", "png",
                                     cid="<qr>", filename="ticket.png")
    if not SMTP_HOST:  # dev/test mode: save instead of sending
        (OUTBOX / f"{ticket_id}.eml").write_bytes(bytes(msg))
        return "saved_to_outbox"
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
            s.starttls()
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASSWORD)
            s.send_message(msg)
        return "sent"
    except Exception as exc:  # keep the registration even if mail fails
        app.logger.error("Email failed for %s: %s", email, exc)
        return "failed"


# ---------- public routes ----------
@app.get("/")
def form():
    return render_template("register.html", event=EVENT_NAME, info=EVENT_INFO)


@app.get("/robots.txt")
def robots():
    body = ("User-agent: *\nAllow: /\n"
            "Disallow: /checkin\nDisallow: /admin\n"
            "Disallow: /qr/\nDisallow: /api/\n\n"
            f"Sitemap: {request.url_root}sitemap.xml\n")
    return Response(body, mimetype="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"  <url><loc>{request.url_root}</loc></url>\n</urlset>\n")
    return Response(body, mimetype="application/xml")


@app.get("/healthz")
def healthz():
    return "ok"


@app.post("/register")
def register():
    data = request.get_json(silent=True) or request.form
    f = {k: (data.get(k) or "").strip() for k in
         ("full_name", "email", "organization", "phone")}
    f["email"] = f["email"].lower()
    errors = {}
    if len(f["full_name"]) < 2:
        errors["full_name"] = "Enter your full name."
    if not EMAIL_RE.match(f["email"]):
        errors["email"] = "Enter a valid email address."
    if not f["organization"]:
        errors["organization"] = "Enter your organization."
    if not PHONE_RE.match(f["phone"]):
        errors["phone"] = "Enter a valid contact number."
    if errors:
        return jsonify(ok=False, errors=errors), 400

    ticket_id = uuid.uuid4().hex
    try:
        db().execute(
            "INSERT INTO attendees (ticket_id, full_name, email, organization,"
            " phone, created_at) VALUES (?,?,?,?,?,?)",
            (ticket_id, f["full_name"], f["email"], f["organization"],
             f["phone"], datetime.now(timezone.utc).isoformat(timespec="seconds")))
        db().commit()
    except sqlite3.IntegrityError:
        return jsonify(ok=False,
                       errors={"email": "This email is already registered."}), 409

    qr_path = make_qr(ticket_id)
    status = send_ticket(f["full_name"], f["email"], ticket_id, qr_path)
    db().execute("UPDATE attendees SET email_status=? WHERE ticket_id=?",
                 (status, ticket_id))
    db().commit()
    return jsonify(ok=True, email_status=status)


# ---------- staff routes ----------
@app.get("/checkin")
@staff_required
def checkin_page():
    return render_template("checkin.html", event=EVENT_NAME)


@app.post("/api/checkin")
@staff_required
def checkin():
    ticket_id = ((request.get_json(silent=True) or {}).get("ticket_id") or "").strip()
    row = db().execute("SELECT * FROM attendees WHERE ticket_id=?",
                       (ticket_id,)).fetchone()
    if not row:
        return jsonify(status="invalid", message="Ticket not found."), 404
    if row["checked_in_at"]:
        return jsonify(status="duplicate", name=row["full_name"],
                       organization=row["organization"],
                       message=f"Already checked in at {row['checked_in_at']}"), 409
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    db().execute("UPDATE attendees SET checked_in_at=? WHERE ticket_id=?",
                 (now, ticket_id))
    db().commit()
    return jsonify(status="ok", name=row["full_name"],
                   organization=row["organization"], message="Checked In")


@app.get("/admin")
@staff_required
def admin():
    rows = db().execute("SELECT * FROM attendees ORDER BY id DESC").fetchall()
    return render_template("admin.html", rows=rows, event=EVENT_NAME)


@app.get("/qr/<ticket_id>.png")
@staff_required
def qr_file(ticket_id):
    if not re.fullmatch(r"[0-9a-f]{32}", ticket_id):
        return "Not found", 404
    return send_from_directory(QR_DIR, f"{ticket_id}.png")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
