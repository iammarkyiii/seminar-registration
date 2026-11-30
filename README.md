# Seminar Registration

A Flask website: registration form -> database (SQLite locally, Postgres online) -> unique QR ticket -> emailed ticket -> staff check-in scanner.
This guide assumes Windows and VS Code, and no prior deployment experience.

| URL | Who | Purpose |
|---|---|---|
| `/` | everyone | home page: list of open events, pick one to register (search engines index it) |
| `/events/<name>` | everyone | registration form for one event (also indexed) |
| `/admin/events` | staff (login) | create events, open/close registration, see counts per event |
| `/checkin` | staff (login) | camera QR scanner + input for USB/Bluetooth barcode scanners |
| `/admin` | staff (login) | attendee list (filter by event), email status, check-in times, QR images |
| `/robots.txt`, `/sitemap.xml` | search engines | tell crawlers what to index |
| `/healthz` | monitoring | returns `ok` |

Staff login: user `staff` (override with `STAFF_USER`), password from `STAFF_PASSWORD`.
Camera access needs HTTPS (or localhost). PythonAnywhere provides HTTPS.

## Folder layout
```
app.py                    Flask routes, DB, QR, email, robots/sitemap
wsgi_pythonanywhere.py    example WSGI file for PythonAnywhere
templates/base.html       shared layout (navbar, footer, SEO meta tags)
templates/events.html (home), register.html (one event), admin_events.html, checkin.html, admin.html, not_found.html   pages extending base.html
static/style.css          shared styles (no build step)
e2e_test.py               end-to-end test
requirements.txt          Python dependencies
```
Flask only finds pages in `templates/` and CSS in `static/`, so keep this layout.

## Creating events (staff)
1. Open `/admin/events` and log in (user `staff`, password from `STAFF_PASSWORD`).
2. Under **Create a new event** type the name (required). Optionally add the date, venue, details and number of seats. Leave seats empty for no limit.
3. Click **Create event**. It appears on the home page (`/`) straight away, and people click **Register** on the event they want.
4. In the **All events** table use **Close** to stop registrations (the event disappears from the home page) and **Reopen** to start them again. **Attendees** shows the people registered for that event.

Good to know:
- One registration per email address **per event**. The same person can register for two different events, but not twice for the same one. A full event (seats used up) or a closed event refuses new registrations.
- Event text is shown as plain text, so characters like `<` cannot break the pages.
- Check-in works with any ticket and shows which event it belongs to.
- Existing data: the first time the new version runs, the app updates the database by itself. Everyone who registered before is moved to a default event named from `EVENT_NAME` (details from `EVENT_INFO`), keeping their tickets and check-in status. Nothing is deleted. The old rule "one email in the whole database" is removed in the process (on SQLite the table is copied in a single transaction; on Postgres any unique constraint or index on `email` alone is found and dropped, `event_id` is set to `NOT NULL`, and the migration fails loudly if the old rule is still there). A brand-new database starts with no events; create the first one at `/admin/events`.
- `SITE_TITLE` (optional) sets the name shown in the top bar.

## 1. Run on your computer (Windows + VS Code)
1. Install [Python 3.10+](https://www.python.org/downloads/) (tick "Add python.exe to PATH") and VS Code.
2. In VS Code: File > Open Folder, choose this project. Open a terminal with Terminal > New Terminal (Command Prompt works best; in PowerShell, use `$env:STAFF_PASSWORD="..."` instead of `set`).
3. Run:
```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
set STAFF_PASSWORD=choose-a-password
py app.py
```
4. Open http://localhost:5000. Stop the server with Ctrl+C.

To run the test: `py e2e_test.py`. To test against Postgres, set `DATABASE_URL` to an empty scratch database first (the test drops the `events` and `attendees` tables there).

## 2. Email setup (Gmail App Password)
Without `SMTP_HOST`, emails are saved to `outbox/<ticket>.eml` instead of being sent (open them in any mail client).
For real delivery with Gmail:
1. Go to your Google Account > Security and turn on 2-Step Verification.
2. Open https://myaccount.google.com/apppasswords, create an app password named "seminar", and copy the 16 characters.
3. Set these variables (locally with `set`, on PythonAnywhere in the WSGI file):
```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=<the 16-character app password>
MAIL_FROM=you@gmail.com
```
Never commit these values to GitHub. Other settings: `EVENT_NAME`, `EVENT_INFO`.
(SendGrid: `SMTP_HOST=smtp.sendgrid.net`, `SMTP_USER=apikey`, `SMTP_PASSWORD=<API key>`.)

## 3. Put it online with PythonAnywhere (free)
1. Create a free "Beginner" account at [pythonanywhere.com](https://www.pythonanywhere.com). Your site will be `https://USERNAME.pythonanywhere.com`.
2. Open the **Consoles** tab and start a **Bash** console. Get the code with either:
   - `git clone https://github.com/iammarkyiii/seminar-registration` (make sure the `deploy-ready-website` branch is merged, or run `git checkout deploy-ready-website`), or
   - the **Files** tab: upload the project files, keeping the `templates/` and `static/` folders.
3. In the Bash console:
```
cd seminar-registration
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
   (`mkvirtualenv seminar` also works. Either way, remember the path of the virtualenv.)
4. Open the **Web** tab > **Add a new web app** > Next > **Manual configuration** > pick the Python version that matches your console (check with `python3 --version`).
5. On the Web tab set **Virtualenv** to `/home/USERNAME/seminar-registration/.venv`.
6. Click the **WSGI configuration file** link. Delete its contents and paste in `wsgi_pythonanywhere.py`. Replace `USERNAME`, `STAFF_PASSWORD` and the Gmail values. Save.
7. Click the green **Reload** button, then visit `https://USERNAME.pythonanywhere.com`. Register once to test, then open `/admin` and log in.
8. If something fails, read the **Error log** link on the Web tab.

Notes for the free tier:
- Free sites expire unless you click **Run until 3 months from today** on the Web tab. Do this every 3 months.
- Free accounts can only make outbound connections to an allowlist of hosts. `smtp.gmail.com` on port 587 works.
- The SQLite database is stored on the PythonAnywhere disk. Download `attendees.db` as a backup after the event. QR images are generated on demand and are not stored.

## 3b. Put it online with Vercel (free, uses a Neon Postgres database)
Vercel cannot keep files, so SQLite does not persist there. The app uses a free Postgres database instead, and QR codes are generated in memory. Locally and on PythonAnywhere nothing changes (SQLite is used when no database URL is set).

1. Push this folder to GitHub and import the repository in [Vercel](https://vercel.com/new). Vercel detects `app.py` as a Flask app.
2. In your Vercel project open the **Storage** tab (or **Marketplace**), choose **Neon** (Postgres), create a free database and **Connect** it to the project. Vercel adds `DATABASE_URL` (and `POSTGRES_URL`) automatically. The app creates and updates its tables on first use. Use the pooled connection string (the app opens one connection per request).
3. Open **Settings > Environment Variables** and add:

| Name | Value |
|---|---|
| `STAFF_PASSWORD` | a long password for `/admin` and `/checkin` |
| `STAFF_USER` | optional, default `staff` |
| `SMTP_HOST` | `smtp.gmail.com` |
| `SMTP_PORT` | `587` |
| `SMTP_USER` | your Gmail address |
| `SMTP_PASSWORD` | your 16-character Gmail App Password (see section 2) |
| `MAIL_FROM` | your Gmail address |
| `EVENT_NAME`, `EVENT_INFO` | only used to name the default event that holds earlier registrations (new events are created at `/admin/events`) |
| `SITE_TITLE` | optional, name in the top bar |
| `GOOGLE_SITE_VERIFICATION` | optional, see section 4 |

4. Go to **Deployments**, open the latest one and choose **Redeploy** so the new variables apply.
5. If you see `500` or `FUNCTION_INVOCATION_FAILED`, open the project's **Logs** tab (Runtime Logs) and read the error. The app refuses to run on Vercel (HTTP 503 and a log line naming the setting) when no database URL or no `SMTP_HOST` is set, so a missing variable shows up as an error instead of lost registrations. Other common cause: a variable has a typo.

## 4. Get found in search
The public page already has a title, description, canonical link, Open Graph tags, `robots.txt` and `sitemap.xml`. Staff pages are marked `noindex`. Now tell the search engines:

**Google**
1. Go to [Google Search Console](https://search.google.com/search-console) > Add property > **URL prefix** and enter `https://USERNAME.pythonanywhere.com/`.
2. Choose the **HTML tag** verification method. Copy only the `content` value from the tag, for example `abc123...` from `<meta name="google-site-verification" content="abc123...">`.
3. In your WSGI file set `os.environ["GOOGLE_SITE_VERIFICATION"] = "abc123..."`, save, and click **Reload**. The site now adds the tag to its pages.
4. Back in Search Console click **Verify**.
5. Open **Sitemaps**, enter `sitemap.xml` and submit.
6. Use **URL Inspection** on your homepage URL and click **Request indexing**.

**Bing**: sign in to [Bing Webmaster Tools](https://www.bing.com/webmasters), add the site (you can import it from Search Console), and submit `https://USERNAME.pythonanywhere.com/sitemap.xml`.

Be realistic: indexing usually takes days to weeks, and a free `pythonanywhere.com` subdomain cannot be guaranteed to rank for any search. Searching the exact event name or the full site address is the most reliable way to find it. For better results use a custom domain (paid PythonAnywhere plan), link to the site from your organisation's pages and social media, and use a distinctive `EVENT_NAME` and `EVENT_INFO`.

## Notes
- QR content is a random 32-hex ticket ID, so no personal data is in the code.
- Second scan of the same ticket shows "Already checked in".
- Without `SMTP_HOST` emails are saved as `.eml` files in `outbox/` (or the system temp folder if that is read-only) instead of being sent.
- `attendees.db`, `outbox/` and `.venv/` are git-ignored.
