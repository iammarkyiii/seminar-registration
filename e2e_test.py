import os, base64, email, glob, tempfile
# Runs on SQLite by default. With DATABASE_URL set it runs on that Postgres
# database and DROPS the events/attendees tables first, so use a scratch DB.
d=tempfile.mkdtemp(); os.environ["DB_PATH"]=d+"/t.db"
import app as A
c=A.app.test_client()
FAILS=[]
def ck(label,cond):
    print(("PASS " if cond else "FAIL ")+label)
    if not cond: FAILS.append(label)
def reset_db():
    A._schema_ready=False
    if A.USE_PG:
        import psycopg
        with psycopg.connect(A.pg_url()) as cn: cn.execute("DROP TABLE IF EXISTS attendees, events CASCADE")
reset_db()
h={"Authorization":"Basic "+base64.b64encode(b"staff:change-me").decode()}
c.get("/")  # creates the schema
with A.app.app_context(): ck("fresh DB has no placeholder event", A.q("select count(*) n from events").fetchone()["n"]==0)
ck("empty home page ok", c.get("/").status_code==200)
c.post("/admin/events",json={"name":"Annual Tech Seminar","description":"Talks"},headers=h)
with A.app.app_context(): DEF=A.q("select * from events order by id").fetchone()
SLUG=DEF["slug"]
bad=c.post("/register",json={"full_name":"A","email":"x","organization":"","phone":"1","slug":SLUG}); print("invalid ->",bad.status_code,list(bad.json["errors"]))
r=c.post("/register",json={"full_name":"Jane Doe","email":"Jane@Example.com","organization":"Acme","phone":"+1 555 123 4567","slug":SLUG}); print("register ->",r.status_code,r.json)
print("duplicate ->",c.post("/register",json={"full_name":"Jane Doe","email":"jane@example.com","organization":"Acme","phone":"+1 555 123 4567","slug":SLUG}).status_code)
with A.app.app_context():
    row=[tuple(r.values()) if isinstance(r,dict) else tuple(r) for r in A.q("select ticket_id,full_name,email,organization,phone from attendees").fetchall()]
print("db ->",row)
tid=row[0][0]
qr=c.get(f"/qr/{tid}.png",headers=h); print("qr route ->",qr.status_code,qr.content_type,len(qr.data),"| noauth ->",c.get(f"/qr/{tid}.png").status_code)
try:
    import cv2, numpy as np; txt,_,_=cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(np.frombuffer(qr.data,np.uint8),cv2.IMREAD_COLOR)); print("qr decodes to ticket id ->",txt==tid)
except ImportError: print("no decoder")
f=str(A.outbox_dir()/f"{tid}.eml")
m=email.message_from_bytes(open(f,"rb").read())
print("email to",m["To"],"| parts:",[p.get_content_type() for p in m.walk()])
os.remove(f)
print("noauth ->",c.post("/api/checkin",json={"ticket_id":tid}).status_code)
for i in (tid,tid,"nope"):
    x=c.post("/api/checkin",json={"ticket_id":i},headers=h); print("checkin ->",x.status_code,x.json)
print("pages ->",c.get("/").status_code,c.get(f"/events/{SLUG}").status_code,c.get("/checkin",headers=h).status_code,c.get("/admin",headers=h).status_code)
rb=c.get("/robots.txt"); print("robots ->",rb.status_code,"Disallow: /admin" in rb.text,"Sitemap:" in rb.text)
sm=c.get("/sitemap.xml"); print("sitemap ->",sm.status_code,"xml" in sm.content_type,"<loc>" in sm.text)
hp=c.get("/").text; print("home meta description ->",'name="description"' in hp,"| noindex absent ->","noindex" not in hp)
ad=c.get("/admin",headers=h); print("admin X-Robots-Tag ->",ad.headers.get("X-Robots-Tag"),"| meta noindex ->",'content="noindex,nofollow"' in ad.text)
print("401 X-Robots-Tag ->",c.get("/admin").status_code,c.get("/admin").headers.get("X-Robots-Tag"))
print("healthz ->",c.get("/healthz").status_code)

# --- multi-event flows ---
ck("default event on homepage", DEF["name"] in c.get("/").text)
ck("sitemap lists event", f"/events/{SLUG}" in c.get("/sitemap.xml").text)
ck("unauthenticated create -> 401", c.post("/admin/events",json={"name":"Nope Event"}).status_code==401)
ck("unauthenticated toggle -> 401", c.post("/admin/events/1/toggle").status_code==401)
ck("admin/events page needs login", c.get("/admin/events").status_code==401)
ap=c.get("/admin/events",headers=h); ck("admin/events noindex", ap.status_code==200 and ap.headers.get("X-Robots-Tag")=="noindex, nofollow")
ck("empty name rejected", c.post("/admin/events",json={"name":" "},headers=h).status_code==400)
ck("bad date rejected", c.post("/admin/events",json={"name":"Bad Date","event_date":"tomorrow"},headers=h).status_code==400)
ck("bad capacity rejected", c.post("/admin/events",json={"name":"Bad Cap","capacity":"-3"},headers=h).status_code==400)
XSS='<script>alert(1)</script> Expo'
r=c.post("/admin/events",json={"name":XSS,"event_date":"2030-05-01","venue":"Main Hall","description":"Learn <b>things</b>","capacity":"2"},headers=h)
ck("staff creates event -> 201", r.status_code==201); S2=r.json["slug"]
r=c.post("/admin/events",data={"name":"Workshop Day","event_date":"2030-06-01","venue":"Lab","description":"Hands on","is_open":"1"},headers=h,follow_redirects=False)
ck("form create redirects", r.status_code==303)
r=c.post("/admin/events",json={"name":"Workshop Day"},headers=h); ck("duplicate name gets new slug", r.status_code==201 and r.json["slug"]=="workshop-day-2")
r=c.post("/admin/events",data={"name":"Evil"},headers={**h,"Origin":"https://evil.example"}); ck("cross-site form blocked", r.status_code==403)
home=c.get("/").text
ck("homepage lists new events", "Workshop Day" in home and "Main Hall" in home and "Hands on" in home)
ck("XSS in event name escaped (home)", "<script>alert(1)" not in home and "&lt;script&gt;alert(1)" in home)
ep=c.get(f"/events/{S2}"); ck("event page 200 + escaped", ep.status_code==200 and "<script>alert(1)" not in ep.text and "&lt;b&gt;things" in ep.text)
ck("unknown event page 404", c.get("/events/nope").status_code==404)
ap=c.get("/admin/events",headers=h); ck("XSS escaped in admin/events", "<script>alert(1)" not in ap.text)
P={"full_name":"Sam Lee","email":"sam@example.com","organization":"Org","phone":"+1 555 123 4567"}
r=c.post("/register",json={**P,"slug":S2}); ck("register for event 2", r.status_code==200 and r.json["ok"])
ck("same email same event -> 409", c.post("/register",json={**P,"slug":S2}).status_code==409)
with A.app.app_context(): E2=A.find_event(slug=S2)["id"]
r=c.post("/register",json={**P,"event_id":str(DEF["id"])}); ck("same email other event (by event_id) -> OK", r.status_code==200)
ck("missing event -> 400", c.post("/register",json={**P,"email":"z@example.com"}).status_code==400)
ck("unknown slug -> 404", c.post("/register",json={**P,"slug":"nope"}).status_code==404)
ck("unknown event_id -> 404", c.post("/register",json={**P,"event_id":9999}).status_code==404)
ck("garbage event_id -> 400", c.post("/register",json={**P,"event_id":"abc"}).status_code==400)
c.post("/register",json={**P,"email":"two@example.com","slug":S2})
r=c.post("/register",json={**P,"email":"three@example.com","slug":S2}); ck("full event -> 409", r.status_code==409)
ck("full event page shows notice", "event is full" in c.get(f"/events/{S2}").text)
with A.app.app_context(): tid2=A.q("select ticket_id from attendees where event_id=? and email='sam@example.com'",(E2,)).fetchone()["ticket_id"]
x=c.post("/api/checkin",json={"ticket_id":tid2},headers=h); ck("checkin returns event name", x.status_code==200 and x.json["event"]==XSS)
em=email.message_from_bytes(open(A.outbox_dir()/f"{tid2}.eml","rb").read())
htm=[p for p in em.walk() if p.get_content_type()=="text/html"][0].get_payload(decode=True).decode()
ck("email HTML escapes event name", "<script>alert(1)" not in htm and "&lt;script&gt;" in htm)
# toggle close
r=c.post(f"/admin/events/{E2}/toggle",headers=h); ck("toggle -> 303", r.status_code==303)
ck("closed event rejects", c.post("/register",json={**P,"email":"late@example.com","slug":S2}).status_code==409)
ck("closed event hidden from homepage", "Expo" not in c.get("/").text)
ck("closed event page notice", "closed" in c.get(f"/events/{S2}").text)
c.post(f"/admin/events/{E2}/toggle",headers=h); ck("reopened event listed", "Expo" in c.get("/").text)
a=c.get(f"/admin?event={E2}",headers=h).text; ck("admin filter by event", "sam@example.com" in a and "jane@example.com" not in a)
ck("admin all events", "jane@example.com" in c.get("/admin",headers=h).text)

# --- migration of an old single-event database ---
import sqlite3 as _s3
def old_schema(cur):
    cur.execute("""CREATE TABLE attendees (id %s, ticket_id TEXT NOT NULL UNIQUE, full_name TEXT NOT NULL,
      email TEXT NOT NULL %s, organization TEXT NOT NULL, phone TEXT NOT NULL, created_at TEXT NOT NULL,
      email_status TEXT NOT NULL DEFAULT 'pending', checked_in_at TEXT)""" % (("BIGSERIAL PRIMARY KEY","CONSTRAINT legacy_mail_uq UNIQUE") if A.USE_PG else ("INTEGER PRIMARY KEY AUTOINCREMENT","UNIQUE")))
OLD=[(7,"a"*32,"Old One","old1@example.com","Acme","123456789","2024-01-01T00:00:00+00:00","sent",None),
     (9,"b"*32,"Old Two","old2@example.com","Acme","123456789","2024-01-02T00:00:00+00:00","sent","2024-02-01T00:00:00+00:00")]
INS="INSERT INTO attendees (id,ticket_id,full_name,email,organization,phone,created_at,email_status,checked_in_at) VALUES (%s)"
if A.USE_PG:
    reset_db(); import psycopg
    with psycopg.connect(A.pg_url()) as cn:
        old_schema(cn.cursor())
        for row in OLD: cn.execute(INS%",".join(["%s"]*9),row)
        cn.execute("SELECT setval(pg_get_serial_sequence('attendees','id'),9)")
else:
    A.DB_PATH=__import__("pathlib").Path(d)/"old.db"; A._schema_ready=False
    cn=_s3.connect(A.DB_PATH); old_schema(cn); cn.executemany(INS%",".join("?"*9),OLD); cn.commit(); cn.close()
c2=A.app.test_client()
ck("old DB: homepage works after migration", c2.get("/").status_code==200)
with A.app.app_context():
    rows=[dict(r) for r in A.q("select * from attendees order by id").fetchall()]
    evs=[dict(r) for r in A.q("select * from events").fetchall()]
ck("old DB: no rows lost, ids kept", [r["id"] for r in rows]==[7,9] and [r["ticket_id"] for r in rows]==["a"*32,"b"*32])
ck("old DB: attached to default event", len(evs)==1 and evs[0]["name"]==A.EVENT_NAME and all(r["event_id"]==evs[0]["id"] for r in rows))
ck("old DB: check-in works", c2.post("/api/checkin",json={"ticket_id":"a"*32},headers=h).json.get("event")==A.EVENT_NAME)
ck("old DB: earlier check-in kept", c2.post("/api/checkin",json={"ticket_id":"b"*32},headers=h).status_code==409)
A._schema_ready=False; c2.get("/")  # run migration again
with A.app.app_context():
    ck("migration idempotent", A.q("select count(*) n from attendees").fetchone()["n"]==2 and A.q("select count(*) n from events").fetchone()["n"]==1)
r=c2.post("/admin/events",json={"name":"Second Event"},headers=h); S3=r.json["slug"]
ck("old DB: same email other event OK", c2.post("/register",json={**P,"email":"old1@example.com","slug":S3}).status_code==200)
ck("old DB: same email same event 409", c2.post("/register",json={**P,"email":"old1@example.com","slug":A.slugify(A.EVENT_NAME)}).status_code==409)
with A.app.app_context(): ck("old DB: new ids continue after old max", A.q("select max(id) m from attendees").fetchone()["m"]>9)
if A.USE_PG:
    with A.app.app_context():
        ck("PG: legacy email constraint (custom name) dropped", A.q("select count(*) n from pg_constraint where conrelid='attendees'::regclass and contype='u' and conname<>'attendees_ticket_id_key'").fetchone()["n"]==0)
        ck("PG: event_id is NOT NULL after migration", A.q("select is_nullable n from information_schema.columns where table_name='attendees' and column_name='event_id'").fetchone()["n"]=="NO")
# concurrent registrations never exceed capacity
import threading
cap=c2.post("/admin/events",json={"name":"Tiny Room","capacity":"3"},headers=h).json["slug"]
codes=[]
def go(i): codes.append(A.app.test_client().post("/register",json={**P,"email":f"race{i}@example.com","slug":cap}).status_code)
ts=[threading.Thread(target=go,args=(i,)) for i in range(10)]
[t.start() for t in ts]; [t.join() for t in ts]
with A.app.app_context(): n=A.q("select count(*) n from attendees a join events e on e.id=a.event_id where e.slug=?",(cap,)).fetchone()["n"]
ck("capacity holds under concurrency (%s)"%sorted(codes), n==3 and codes.count(200)==3 and codes.count(409)==7)
reset_db(); A.DB_PATH=__import__("pathlib").Path(d)/"t.db"; A._schema_ready=False

# --- Postgres URL handling and Vercel guards (no Postgres server needed) ---
A.DATABASE_URL="postgres://u:p@h/db?sslmode=require&pgbouncer=true&supa=x"
print("pg_url ->",A.pg_url()=="postgresql://u:p@h/db?sslmode=require")
A.DATABASE_URL=""
A.ON_VERCEL=True
r=c.post("/register",json={"full_name":"Jo Bloggs","email":"jo@example.com","organization":"X","phone":"+1 555 123 4567","slug":SLUG}); print("vercel no db ->",r.status_code)
A.DATABASE_URL="postgres://x"; A.SMTP_HOST=None
r=c.post("/register",json={"full_name":"Jo Bloggs","email":"jo@example.com","organization":"X","phone":"+1 555 123 4567","slug":SLUG}); print("vercel no smtp ->",r.status_code)
A.ON_VERCEL=False; A.DATABASE_URL=""

if FAILS:
    print("FAILED:",FAILS); raise SystemExit(1)
print("ALL OK")
