"""Seminar registration: form -> database (SQLite or Postgres) -> QR ticket -> email -> check-in scanner."""
import os
import re
import secrets
import smtplib
import sqlite3
import tempfile
import uuid
from io import BytesIO
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import qrcode
from flask import Flask, Response, g, jsonify, render_template, request

BASE = Path(__file__).parent
ON_VERCEL = bool(os.environ.get("VERCEL"))
# SQLite file used when no Postgres URL is set. Not allowed on Vercel, where the
# filesystem is ephemeral: there a database URL is required (see check_config).
DB_PATH = Path(os.environ.get("DB_PATH", BASE / "attendees.db"))
OUTBOX = BASE / "outbox"  # emails are saved here when SMTP is not configured

# Postgres (for example Neon via the Vercel Marketplace). If none is set, SQLite.
# Use the pooled URL: a connection is opened per request, and the non-pooling
# URL would exhaust the database's connection limit under load.
DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""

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


class ConfigError(RuntimeError):
    """Deployment is missing settings that would otherwise lose data silently."""


def check_config(need_mail=False):
    """On Vercel, fail loudly instead of using ephemeral storage or dropped email."""
    if ON_VERCEL and not DATABASE_URL:
        raise ConfigError("No database configured. Connect a Neon/Postgres "
                          "database to this Vercel project (DATABASE_URL or POSTGRES_URL).")
    if need_mail and ON_VERCEL and not SMTP_HOST:
        raise ConfigError("SMTP_HOST is not set. Tickets cannot be delivered on "
                          "Vercel without SMTP settings.")


@app.errorhandler(ConfigError)
def config_error(exc):
    app.logger.error("Configuration error: %s", exc)
    if request.path.startswith(("/register", "/api/")):
        return jsonify(ok=False, errors={"server": "The service is not configured yet."}), 503
    return Response("Service not configured. See the server log.", 503)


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
USE_PG = bool(DATABASE_URL)
_schema_ready = False

SCHEMA_SQLITE = """CREATE TABLE IF NOT EXISTS attendees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    organization TEXT NOT NULL,
    phone TEXT NOT NULL,
    created_at TEXT NOT NULL,
    email_status TEXT NOT NULL DEFAULT 'pending',
    checked_in_at TEXT)"""
SCHEMA_PG = SCHEMA_SQLITE.replace("INTEGER PRIMARY KEY AUTOINCREMENT",
                                  "BIGSERIAL PRIMARY KEY")


def pg_url():
    """libpq-friendly URL: postgres:// -> postgresql://, drop pooler-only options."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
    url = DATABASE_URL
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query)
             if k not in ("supa", "pgbouncer")]
    return urlunsplit(parts._replace(query=urlencode(query)))


def connect():
    if USE_PG:
        import psycopg
        from psycopg.rows import dict_row
        # prepare_threshold=None: safe behind Neon/Supabase connection poolers
        return psycopg.connect(pg_url(), row_factory=dict_row,
                               prepare_threshold=None)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def integrity_errors():
    if USE_PG:
        import psycopg
        return (psycopg.errors.UniqueViolation,)
    return (sqlite3.IntegrityError,)


def db():
    """Per-request connection. The table is created once per process, on first use."""
    global _schema_ready
    if "db" not in g:
        check_config()
        g.db = connect()
        if not _schema_ready:
            if USE_PG:
                # serialise parallel cold starts; the lock is released on commit
                g.db.execute("SELECT pg_advisory_xact_lock(727274)")
            g.db.execute(SCHEMA_PG if USE_PG else SCHEMA_SQLITE)
            g.db.commit()
            _schema_ready = True
    return g.db


def q(sql, params=()):
    """Run SQL written with ? placeholders on either database."""
    if USE_PG:
        sql = sql.replace("?", "%s")
    return db().execute(sql, params)


@app.teardown_appcontext
def close_db(_):
    conn = g.pop("db", None)
    if conn:
        conn.close()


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
def make_qr(ticket_id: str) -> bytes:
    """Return the QR code as PNG bytes. Nothing is written to disk."""
    buf = BytesIO()
    qrcode.make(ticket_id, box_size=10, border=4).save(buf, format="PNG")
    return buf.getvalue()


def outbox_dir() -> Path:
    """Folder for saved emails; falls back to the temp folder if not writable."""
    for d in (OUTBOX, Path(tempfile.gettempdir()) / "outbox"):
        try:
            d.mkdir(exist_ok=True)
            return d
        except OSError:
            continue
    return Path(tempfile.gettempdir())


def send_ticket(name: str, email: str, ticket_id: str, qr_png: bytes) -> str:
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
    msg.get_payload()[1].add_related(qr_png, "image", "png",
                                     cid="<qr>", filename="ticket.png")
    if not SMTP_HOST:  # dev/test mode: save instead of sending
        try:
            (outbox_dir() / f"{ticket_id}.eml").write_bytes(bytes(msg))
        except OSError as exc:
            app.logger.error("Could not save email for %s: %s", email, exc)
            return "failed"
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

    check_config(need_mail=True)
    ticket_id = uuid.uuid4().hex
    try:
        q("INSERT INTO attendees (ticket_id, full_name, email, organization,"
          " phone, created_at) VALUES (?,?,?,?,?,?)",
          (ticket_id, f["full_name"], f["email"], f["organization"],
           f["phone"], datetime.now(timezone.utc).isoformat(timespec="seconds")))
        db().commit()
    except integrity_errors():
        db().rollback()
        return jsonify(ok=False,
                       errors={"email": "This email is already registered."}), 409

    status = send_ticket(f["full_name"], f["email"], ticket_id,
                         make_qr(ticket_id))
    q("UPDATE attendees SET email_status=? WHERE ticket_id=?",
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
    row = q("SELECT * FROM attendees WHERE ticket_id=?", (ticket_id,)).fetchone()
    if not row:
        return jsonify(status="invalid", message="Ticket not found."), 404
    if row["checked_in_at"]:
        return jsonify(status="duplicate", name=row["full_name"],
                       organization=row["organization"],
                       message=f"Already checked in at {row['checked_in_at']}"), 409
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    q("UPDATE attendees SET checked_in_at=? WHERE ticket_id=?", (now, ticket_id))
    db().commit()
    return jsonify(status="ok", name=row["full_name"],
                   organization=row["organization"], message="Checked In")


@app.get("/admin")
@staff_required
def admin():
    rows = q("SELECT * FROM attendees ORDER BY id DESC").fetchall()
    return render_template("admin.html", rows=rows, event=EVENT_NAME)


@app.get("/qr/<ticket_id>.png")
@staff_required
def qr_file(ticket_id):
    if not re.fullmatch(r"[0-9a-f]{32}", ticket_id):
        return "Not found", 404
    return Response(make_qr(ticket_id), mimetype="image/png")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
