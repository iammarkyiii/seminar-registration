"""PythonAnywhere WSGI example.

On the Web tab, open the WSGI configuration file, delete its contents and paste
this file. Replace USERNAME and every placeholder value.
"""
import os
import sys

project_home = "/home/USERNAME/seminar-registration"  # folder containing app.py
if project_home not in sys.path:
    sys.path.insert(0, project_home)

os.environ["EVENT_NAME"] = "Annual Tech Seminar"
os.environ["EVENT_INFO"] = "Date and venue to be announced."
os.environ["STAFF_USER"] = "staff"
os.environ["STAFF_PASSWORD"] = "CHANGE-ME-to-a-long-password"
# Free accounts can only send mail to allowlisted hosts; smtp.gmail.com:587 works.
os.environ["SMTP_HOST"] = "smtp.gmail.com"
os.environ["SMTP_PORT"] = "587"
os.environ["SMTP_USER"] = "you@gmail.com"
os.environ["SMTP_PASSWORD"] = "your-16-char-app-password"
os.environ["MAIL_FROM"] = "you@gmail.com"
# Optional: value from Google Search Console "HTML tag" verification
os.environ["GOOGLE_SITE_VERIFICATION"] = ""

from app import app as application  # noqa: E402
