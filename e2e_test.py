import os, base64, email, glob, tempfile
d=tempfile.mkdtemp(); os.environ["DB_PATH"]=d+"/t.db"
import app as A
c=A.app.test_client()
h={"Authorization":"Basic "+base64.b64encode(b"staff:change-me").decode()}
bad=c.post("/register",json={"full_name":"A","email":"x","organization":"","phone":"1"}); print("invalid ->",bad.status_code,list(bad.json["errors"]))
r=c.post("/register",json={"full_name":"Jane Doe","email":"Jane@Example.com","organization":"Acme","phone":"+1 555 123 4567"}); print("register ->",r.status_code,r.json)
print("duplicate ->",c.post("/register",json={"full_name":"Jane Doe","email":"jane@example.com","organization":"Acme","phone":"+1 555 123 4567"}).status_code)
with A.app.app_context():
    row=[tuple(r.values()) if isinstance(r,dict) else tuple(r) for r in A.q("select ticket_id,full_name,email,organization,phone from attendees").fetchall()]
print("db ->",row)
tid=row[0][0]
qr=c.get(f"/qr/{tid}.png",headers=h); print("qr route ->",qr.status_code,qr.content_type,len(qr.data),"| noauth ->",c.get(f"/qr/{tid}.png").status_code)
try:
    import cv2, numpy as np; txt,_,_=cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(np.frombuffer(qr.data,np.uint8),cv2.IMREAD_COLOR)); print("qr decodes to ticket id ->",txt==tid)
except ImportError: print("no decoder")
f=sorted(glob.glob(str(A.outbox_dir()/"*.eml")))[-1]
m=email.message_from_bytes(open(f,"rb").read())
print("email to",m["To"],"| parts:",[p.get_content_type() for p in m.walk()])
os.remove(f)
print("noauth ->",c.post("/api/checkin",json={"ticket_id":tid}).status_code)
for i in (tid,tid,"nope"):
    x=c.post("/api/checkin",json={"ticket_id":i},headers=h); print("checkin ->",x.status_code,x.json)
print("pages ->",c.get("/").status_code,c.get("/checkin",headers=h).status_code,c.get("/admin",headers=h).status_code)
rb=c.get("/robots.txt"); print("robots ->",rb.status_code,"Disallow: /admin" in rb.text,"Sitemap:" in rb.text)
sm=c.get("/sitemap.xml"); print("sitemap ->",sm.status_code,"xml" in sm.content_type,"<loc>" in sm.text)
hp=c.get("/").text; print("home meta description ->",'name="description"' in hp,"| noindex absent ->","noindex" not in hp)
ad=c.get("/admin",headers=h); print("admin X-Robots-Tag ->",ad.headers.get("X-Robots-Tag"),"| meta noindex ->",'content="noindex,nofollow"' in ad.text)
print("401 X-Robots-Tag ->",c.get("/admin").status_code,c.get("/admin").headers.get("X-Robots-Tag"))
print("healthz ->",c.get("/healthz").status_code)
# --- Postgres URL handling and Vercel guards (no Postgres server needed) ---
A.DATABASE_URL="postgres://u:p@h/db?sslmode=require&pgbouncer=true&supa=x"
print("pg_url ->",A.pg_url()=="postgresql://u:p@h/db?sslmode=require")
A.DATABASE_URL=""
A.ON_VERCEL=True
r=c.post("/register",json={"full_name":"Jo Bloggs","email":"jo@example.com","organization":"X","phone":"+1 555 123 4567"}); print("vercel no db ->",r.status_code)
A.DATABASE_URL="postgres://x"; A.SMTP_HOST=None
r=c.post("/register",json={"full_name":"Jo Bloggs","email":"jo@example.com","organization":"X","phone":"+1 555 123 4567"}); print("vercel no smtp ->",r.status_code)
A.ON_VERCEL=False; A.DATABASE_URL=""
