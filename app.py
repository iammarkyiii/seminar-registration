"""Seminar registration: form -> database (SQLite or Postgres) -> QR ticket -> email -> check-in scanner."""
import html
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
from flask import (Flask, Response, g, jsonify, redirect, render_template,
                   request, url_for)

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
SITE_TITLE = os.environ.get("SITE_TITLE", "Seminars & Events")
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
    return {"google_verification": GOOGLE_SITE_VERIFICATION,
            "site_title": SITE_TITLE}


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

# Schema changes are additive and applied automatically on first use (see
# migrate()). Old databases only had the `attendees` table, so every existing
# attendee is attached to a default event built from EVENT_NAME / EVENT_INFO.
EVENTS_SQLITE = """CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    event_date TEXT NOT NULL DEFAULT '',
    venue TEXT NOT NULL DEFAULT '',
    capacity INTEGER,
    is_open INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL)"""
# The email column is deliberately NOT unique on its own: the rule is one
# registration per email per event (unique index attendees_event_email).
ATTENDEES_SQLITE = """CREATE TABLE IF NOT EXISTS {name} (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    organization TEXT NOT NULL,
    phone TEXT NOT NULL,
    created_at TEXT NOT NULL,
    email_status TEXT NOT NULL DEFAULT 'pending',
    checked_in_at TEXT,
    event_id INTEGER NOT NULL REFERENCES events(id))"""
EVENTS_PG = EVENTS_SQLITE.replace("INTEGER PRIMARY KEY AUTOINCREMENT",
                                  "BIGSERIAL PRIMARY KEY")
ATTENDEES_PG = ATTENDEES_SQLITE.replace(
    "INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY").replace(
    "event_id INTEGER", "event_id BIGINT")
ATTENDEE_COLS = ("id, ticket_id, full_name, email, organization, phone, "
                 "created_at, email_status, checked_in_at")
EVENT_INDEX = ("CREATE UNIQUE INDEX IF NOT EXISTS attendees_event_email "
               "ON attendees (event_id, email)")


def slugify(text):
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-")
    return slug or "event"


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def migrate(conn):
    """Create or upgrade the schema. Safe to run many times; never deletes rows."""
    run = conn.execute
    run(EVENTS_PG if USE_PG else EVENTS_SQLITE)
    run((ATTENDEES_PG if USE_PG else ATTENDEES_SQLITE).format(name="attendees"))
    if USE_PG:
        cols = {r["column_name"] for r in run(
            "SELECT column_name FROM information_schema.columns WHERE "
            "table_name='attendees' AND table_schema=current_schema()")}
    else:
        cols = {r["name"] for r in run("PRAGMA table_info(attendees)")}
    # 1. old attendees need a default event; fresh databases get none
    if (not run("SELECT 1 FROM events LIMIT 1").fetchone()
            and run("SELECT 1 FROM attendees LIMIT 1").fetchone()):
        ph4 = "%s,%s,%s,%s" if USE_PG else "?,?,?,?"
        run("INSERT INTO events (slug, name, description, created_at) "
            f"VALUES ({ph4})",
            (slugify(EVENT_NAME), EVENT_NAME, EVENT_INFO, now_iso()))
    default_id = run("SELECT MIN(id) AS id FROM events").fetchone()["id"]
    # (default_id is None only when there are no attendees to attach)
    ph = "%s" if USE_PG else "?"
    if "event_id" not in cols:  # old single-event database
        if USE_PG:
            run("ALTER TABLE attendees ADD COLUMN IF NOT EXISTS event_id "
                "BIGINT REFERENCES events(id)")
        else:
            # SQLite cannot drop the old UNIQUE(email), so copy every row (ids
            # included) into a new table inside one transaction, then swap.
            conn.commit()
            run("BEGIN")
            try:
                run(ATTENDEES_SQLITE.format(name="attendees_new"))
                run(f"INSERT INTO attendees_new ({ATTENDEE_COLS}, event_id) "
                    f"SELECT {ATTENDEE_COLS}, {ph} FROM attendees", (default_id,))
                run("DROP TABLE attendees")
                run("ALTER TABLE attendees_new RENAME TO attendees")
                run("COMMIT")
            except Exception:
                conn.rollback()
                raise
    if USE_PG:
        # constraints/indexes only: no rows are touched. Find every unique
        # constraint covering exactly (email), whatever its name.
        legacy = run("""SELECT c.conname FROM pg_constraint c
            WHERE c.conrelid='attendees'::regclass AND c.contype='u'
            AND array_length(c.conkey,1)=1 AND c.conkey[1]=(
                SELECT attnum FROM pg_attribute
                WHERE attrelid='attendees'::regclass AND attname='email')""").fetchall()
        for r in legacy:
            run('ALTER TABLE attendees DROP CONSTRAINT "%s"' % r["conname"].replace('"', '""'))
        # a bare unique index on (email) (not a constraint) would do the same harm
        for r in run("""SELECT i.indexrelid::regclass::text AS name FROM pg_index i
            WHERE i.indrelid='attendees'::regclass AND i.indisunique
            AND NOT i.indisprimary AND i.indnatts=1 AND i.indpred IS NULL
            AND i.indkey[0]=(SELECT attnum FROM pg_attribute
                WHERE attrelid='attendees'::regclass AND attname='email')""").fetchall():
            run("DROP INDEX %s" % r["name"])
        run(f"UPDATE attendees SET event_id={ph} WHERE event_id IS NULL",
            (default_id,))
        if run("SELECT 1 FROM information_schema.columns WHERE table_name="
               "'attendees' AND table_schema=current_schema() AND "
               "column_name='event_id' AND is_nullable='YES'").fetchone():
            run("ALTER TABLE attendees ALTER COLUMN event_id SET NOT NULL")
        if not run("SELECT 1 FROM pg_indexes WHERE indexname="
                   "'attendees_event_email'").fetchone():
            run(EVENT_INDEX)
        if run("""SELECT 1 FROM pg_index i WHERE i.indrelid='attendees'::regclass
                  AND i.indisunique AND i.indnatts=1 AND NOT i.indisprimary
                  AND i.indkey[0]=(SELECT attnum FROM pg_attribute WHERE
                  attrelid='attendees'::regclass AND attname='email')""").fetchone():
            raise RuntimeError("migration failed: attendees.email is still unique on its own")
    else:
        run(f"UPDATE attendees SET event_id={ph} WHERE event_id IS NULL",
            (default_id,))
        run(EVENT_INDEX)
    conn.commit()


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


def db_down_errors():
    if USE_PG:
        import psycopg
        return (psycopg.OperationalError,)
    return (sqlite3.OperationalError,)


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
            migrate(g.db)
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


def send_ticket(name: str, email: str, ticket_id: str, qr_png: bytes,
                event) -> str:
    ev_name, ev_info = event["name"], event_summary(event)
    msg = EmailMessage()
    msg["Subject"] = f"Your ticket for {ev_name}"
    msg["From"] = MAIL_FROM
    msg["To"] = email
    msg.set_content(
        f"Hi {name},\n\nYou are registered for {ev_name}.\n{ev_info}\n\n"
        f"Show the attached QR code at check-in.\nTicket ID: {ticket_id}\n")
    # names and event details are user input: escape them in the HTML body
    e_name, e_info = html.escape(name), html.escape(ev_info).replace("\n", "<br>")
    msg.add_alternative(
        f"""<html><body style="font-family:Arial,sans-serif">
        <h2>You're registered, {e_name}!</h2>
        <p><b>{html.escape(ev_name)}</b><br>{e_info}</p>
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


# ---------- events ----------
EVENT_SELECT = (
    "SELECT e.*, (SELECT COUNT(*) FROM attendees a WHERE a.event_id=e.id) "
    "AS registered, (SELECT COUNT(*) FROM attendees a WHERE a.event_id=e.id "
    "AND a.checked_in_at IS NOT NULL) AS checked_in FROM events e")
EVENT_ORDER = " ORDER BY (e.event_date=''), e.event_date, e.id"


def event_summary(ev):
    """One short plain-text line (or two) describing when/where the event is."""
    parts = [p for p in (ev["event_date"], ev["venue"]) if p]
    lines = [" at ".join(parts)] if parts else []
    if ev["description"]:
        lines.append(ev["description"])
    return "\n".join(lines)


def is_full(ev):
    return ev["capacity"] is not None and ev["registered"] >= ev["capacity"]


def find_event(slug=None, event_id=None):
    if slug is not None:
        return q(EVENT_SELECT + " WHERE e.slug=?", (slug,)).fetchone()
    return q(EVENT_SELECT + " WHERE e.id=?", (event_id,)).fetchone()


def short(text, n=160):
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + "..."


@app.get("/")
def home():
    try:
        events = q(EVENT_SELECT + " WHERE e.is_open=1" + EVENT_ORDER).fetchall()
    except db_down_errors():
        return render_template("unavailable.html"), 503
    return render_template("events.html", events=events, is_full=is_full,
                           short=short)


@app.get("/events/<slug>")
def event_page(slug):
    ev = find_event(slug=slug)
    if not ev:
        return render_template("not_found.html"), 404
    notice = None
    if not ev["is_open"]:
        notice = "Registration for this event is closed."
    elif is_full(ev):
        notice = "Sorry, this event is full."
    return render_template("register.html", ev=ev, notice=notice)


@app.get("/robots.txt")
def robots():
    body = ("User-agent: *\nAllow: /\n"
            "Disallow: /checkin\nDisallow: /admin\n"
            "Disallow: /qr/\nDisallow: /api/\n\n"
            f"Sitemap: {request.url_root}sitemap.xml\n")
    return Response(body, mimetype="text/plain")


@app.get("/sitemap.xml")
def sitemap():
    urls = [request.url_root] + [
        f"{request.url_root}events/{r['slug']}" for r in
        q("SELECT slug FROM events WHERE is_open=1 ORDER BY id").fetchall()]
    body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(f"  <url><loc>{html.escape(u)}</loc></url>\n" for u in urls)
            + "</urlset>\n")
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
    slug = (data.get("slug") or data.get("event_slug") or "")
    slug = slug.strip() if isinstance(slug, str) else ""
    raw_id = data.get("event_id")
    event_id = None
    if not slug and raw_id not in (None, ""):
        try:
            event_id = int(raw_id)
        except (TypeError, ValueError):
            errors["event"] = "Choose an event."
    elif not slug:
        errors["event"] = "Choose an event."
    if errors:
        return jsonify(ok=False, errors=errors), 400

    check_config(need_mail=True)
    ev = find_event(slug=slug) if slug else find_event(event_id=event_id)
    if not ev:
        return jsonify(ok=False, errors={"event": "Event not found."}), 404
    if not ev["is_open"]:
        return jsonify(ok=False, errors={
            "event": "Registration for this event is closed."}), 409
    if is_full(ev):
        return jsonify(ok=False, errors={"event": "This event is full."}), 409
    ticket_id = uuid.uuid4().hex
    try:
        if USE_PG:  # serialise registrations for this event so the seat check holds
            q("SELECT id FROM events WHERE id=? FOR UPDATE", (ev["id"],))
        # the seat check and the insert are one statement
        cur = q("INSERT INTO attendees (ticket_id, full_name, email, organization,"
                " phone, created_at, event_id) SELECT ?,?,?,?,?,?,e.id FROM events e"
                " WHERE e.id=? AND (e.capacity IS NULL OR e.capacity > (SELECT"
                " COUNT(*) FROM attendees a WHERE a.event_id=e.id))",
                (ticket_id, f["full_name"], f["email"], f["organization"],
                 f["phone"], now_iso(), ev["id"]))
        full = cur.rowcount == 0
        db().commit()
    except integrity_errors():
        db().rollback()
        return jsonify(ok=False,
                       errors={"email": "This email is already registered for this event."}), 409
    if full:
        return jsonify(ok=False, errors={"event": "This event is full."}), 409

    status = send_ticket(f["full_name"], f["email"], ticket_id,
                         make_qr(ticket_id), ev)
    q("UPDATE attendees SET email_status=? WHERE ticket_id=?",
      (status, ticket_id))
    db().commit()
    return jsonify(ok=True, email_status=status)


# ---------- staff routes ----------
@app.get("/checkin")
@staff_required
def checkin_page():
    return render_template("checkin.html")


@app.post("/api/checkin")
@staff_required
def checkin():
    ticket_id = ((request.get_json(silent=True) or {}).get("ticket_id") or "").strip()
    row = q("SELECT a.*, e.name AS event_name FROM attendees a "
            "LEFT JOIN events e ON e.id=a.event_id WHERE a.ticket_id=?",
            (ticket_id,)).fetchone()
    if not row:
        return jsonify(status="invalid", message="Ticket not found."), 404
    if row["checked_in_at"]:
        return jsonify(status="duplicate", name=row["full_name"],
                       organization=row["organization"],
                       event=row["event_name"],
                       message=f"Already checked in at {row['checked_in_at']}"), 409
    q("UPDATE attendees SET checked_in_at=? WHERE ticket_id=?",
      (now_iso(), ticket_id))
    db().commit()
    return jsonify(status="ok", name=row["full_name"],
                   organization=row["organization"], event=row["event_name"],
                   message="Checked In")


@app.get("/admin")
@staff_required
def admin():
    events = q(EVENT_SELECT + " ORDER BY e.id").fetchall()
    selected = request.args.get("event", type=int)
    sql = ("SELECT a.*, e.name AS event_name FROM attendees a "
           "LEFT JOIN events e ON e.id=a.event_id")
    if selected:
        rows = q(sql + " WHERE a.event_id=? ORDER BY a.id DESC",
                 (selected,)).fetchall()
    else:
        rows = q(sql + " ORDER BY a.id DESC").fetchall()
    return render_template("admin.html", rows=rows, events=events,
                           selected=selected)


def same_origin():
    """Block cross-site form posts (browsers resend staff login automatically)."""
    origin = request.headers.get("Origin")
    return not origin or origin.split("://", 1)[-1] == request.host


def clean_line(text):
    return " ".join((text or "").split())


@app.get("/admin/events")
@staff_required
def admin_events():
    events = q(EVENT_SELECT + " ORDER BY e.id DESC").fetchall()
    return render_template("admin_events.html", events=events, errors={},
                           values={}, created=request.args.get("created"))


@app.post("/admin/events")
@staff_required
def create_event():
    if not request.is_json and not same_origin():
        return Response("Cross-site request blocked", 403)
    data = request.get_json(silent=True) if request.is_json else request.form
    data = data or {}
    v = {k: data.get(k) if isinstance(data.get(k), str) else ""
         for k in ("name", "event_date", "venue", "description", "capacity")}
    v["name"], v["venue"] = clean_line(v["name"]), clean_line(v["venue"])
    v["event_date"], v["capacity"] = v["event_date"].strip(), v["capacity"].strip()
    v["description"] = v["description"].strip()
    is_open = 0 if data.get("is_open") in (0, False, "0", "false") else 1
    if not request.is_json and "is_open" not in data:
        is_open = 0  # an unticked checkbox is not sent at all
    errors = {}
    if not 3 <= len(v["name"]) <= 120:
        errors["name"] = "Enter an event name (3 to 120 characters)."
    if len(v["venue"]) > 200:
        errors["venue"] = "Venue is too long (200 characters at most)."
    if len(v["description"]) > 2000:
        errors["description"] = "Details are too long (2000 characters at most)."
    if v["event_date"]:
        try:
            datetime.strptime(v["event_date"], "%Y-%m-%d")
        except ValueError:
            errors["event_date"] = "Use a date like 2025-09-30."
    capacity = None
    if v["capacity"]:
        if v["capacity"].isdigit() and 1 <= int(v["capacity"]) <= 100000:
            capacity = int(v["capacity"])
        else:
            errors["capacity"] = "Enter a whole number from 1 to 100000, or leave empty."
    if errors:
        if request.is_json:
            return jsonify(ok=False, errors=errors), 400
        events = q(EVENT_SELECT + " ORDER BY e.id DESC").fetchall()
        return render_template("admin_events.html", events=events, errors=errors,
                               values=v, created=None), 400
    base = slugify(v["name"])
    for n in range(1, 50):
        slug = base if n == 1 else f"{base[:55]}-{n}"
        try:
            q("INSERT INTO events (slug, name, description, event_date, venue,"
              " capacity, is_open, created_at) VALUES (?,?,?,?,?,?,?,?)",
              (slug, v["name"], v["description"], v["event_date"], v["venue"],
               capacity, is_open, now_iso()))
            db().commit()
            break
        except integrity_errors():
            db().rollback()
    else:
        return Response("Could not create a unique web address", 500)
    if request.is_json:
        return jsonify(ok=True, slug=slug), 201
    return redirect(url_for("admin_events", created=slug), 303)


@app.post("/admin/events/<int:event_id>/toggle")
@staff_required
def toggle_event(event_id):
    if not same_origin():
        return Response("Cross-site request blocked", 403)
    ev = find_event(event_id=event_id)
    if not ev:
        return Response("Event not found", 404)
    q("UPDATE events SET is_open=? WHERE id=?", (0 if ev["is_open"] else 1, event_id))
    db().commit()
    return redirect(url_for("admin_events"), 303)


@app.get("/qr/<ticket_id>.png")
@staff_required
def qr_file(ticket_id):
    if not re.fullmatch(r"[0-9a-f]{32}", ticket_id):
        return "Not found", 404
    return Response(make_qr(ticket_id), mimetype="image/png")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
