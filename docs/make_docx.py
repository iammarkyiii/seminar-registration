"""Builds Seminar_Registration_Documentation.docx. Run with python-docx installed."""
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor, Inches

doc = Document()
for s in doc.sections:
    s.top_margin = s.bottom_margin = Inches(0.9)
    s.left_margin = s.right_margin = Inches(1)
st = doc.styles["Normal"]
st.font.name = "Calibri"
st.font.size = Pt(11)
st.paragraph_format.space_after = Pt(6)

SITE = "https://seminar-registration-ten.vercel.app"
REPO = "https://github.com/iammarkyiii/seminar-registration"


def center(text, size, bold=False, after=4):
    para = doc.add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    para.paragraph_format.space_after = Pt(after)
    r = para.add_run(text)
    r.bold = bold
    r.font.size = Pt(size)


def h(text):
    doc.add_heading(text, 1)


def h2(text):
    doc.add_heading(text, 2)


def p(text):
    para = doc.add_paragraph(text)
    para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY


def bullets(items):
    for i in items:
        doc.add_paragraph(i, style="List Bullet")


def shot(text):
    para = doc.add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = para.add_run("[" + text + "]")
    r.italic = True
    r.font.size = Pt(10)
    r.font.color.rgb = RGBColor(0x80, 0x80, 0x80)


def table(rows):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            c = t.cell(i, j)
            c.text = val
            for para in c.paragraphs:
                para.paragraph_format.space_after = Pt(2)
                for r in para.runs:
                    r.font.size = Pt(10)
                    r.bold = i == 0
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


# ---------- title block ----------
center("Seminar Registration System", 24, True, 2)
center("Activity No. 6 Seminar Registration", 14, False, 2)
center("Project Documentation", 14, False, 8)
center("Submitted by [Your Name]   |   [Course and Section]", 11, False, 2)
center("Submitted to [Instructor]   |   [Date]", 11, False, 10)

h("1. Introduction")
p("This paper documents the Seminar Registration System, built for Activity No. 6. "
  "The system lets participants register online, receive a QR code ticket by email, "
  "and be checked in at the venue by scanning that ticket. The development followed "
  "the four instructions of the activity in order. Each instruction is covered in "
  "Section 3 together with the tools chosen and the verification performed.")
p("The live system is available at " + SITE + " and the source code is hosted at "
  + REPO + ". Every push to the main branch deploys automatically to Vercel.")

h("2. System Overview")
p("The homepage lists open events as cards. Each event has its own registration page. "
  "Staff create events with a name, date and time, venue, description and an optional "
  "seat limit, and open or close registration from the admin area. Each participant may "
  "register once per event. Closed or full events refuse new registrations.")
table([
    ["Layer", "Technology", "Purpose"],
    ["Frontend", "HTML, CSS, JavaScript served by Flask", "Registration form and pages"],
    ["Backend", "Python with Flask", "Validation, routes, ticket creation"],
    ["Database", "Neon Postgres (SQLite locally)", "Stores events and attendees"],
    ["QR code", "qrcode library with Pillow", "Generates the ticket image"],
    ["Email", "Gmail SMTP with smtplib", "Sends the ticket with the QR"],
    ["Scanner", "html5-qrcode in the browser", "Camera or barcode scanner check-in"],
    ["Hosting", "GitHub and Vercel", "Source control and deployment"],
])
p("Development was done in Visual Studio Code on Windows using Python.")

h("3. Implementation Following the Activity Instructions")
h2("Instruction 1. Create the Registration Form (Frontend)")
p("A custom HTML, CSS and JavaScript page was chosen over Google Forms or Typeform. "
  "This gives full control over the design and sends data directly to the system's own "
  "database. The form collects Full Name, Email Address, Organization and Contact Number. "
  "All four fields are required. Input is checked in the browser for fast feedback and "
  "checked again on the server, since browser checks alone can be bypassed.")
p("The design uses a bold style with a scrolling black marquee bar, a mustard header band "
  "and large rounded cards. Headings use the Anton and Bungee Google Fonts. The layout adjusts "
  "to phone screens.")
p("Verification. A test entry was submitted and the saved record in the admin page matched "
  "the submitted values exactly.")
shot("Screenshot 1. Homepage with event cards")
shot("Screenshot 2. Registration form for an event")

h2("Instruction 2. Configure the Database and QR Code Script (Backend and Automation)")
p("Python Flask was used with the qrcode library. Two tables store the data. The events "
  "table holds event details and registration status. The attendees table holds the "
  "participant details, the ticket ID, the email status and the check-in time. Neon Postgres "
  "connected through Vercel Storage is used in production, and SQLite is used during local "
  "development.")
p("On each valid registration the server generates a random unique ticket ID with Python's "
  "uuid4, which produces 32 hexadecimal characters. The qrcode library and Pillow turn this "
  "ID into a QR image in memory. The QR contains only the ticket ID, so no personal data is "
  "exposed if the code is shared or photographed.")
p("Verification. A test registration produced a QR image, and decoding the image returned the "
  "same ticket ID that was stored in the database.")
shot("Screenshot 3. Admin page showing saved attendees")

h2("Instruction 3. Set Up Automated Email Delivery (Messaging)")
p("Gmail SMTP was selected (smtp.gmail.com, port 587 with STARTTLS) and the message is sent "
  "with Python's smtplib. Authentication uses a Gmail App Password instead of the account "
  "password. The mail settings are stored as Vercel environment variables and never appear in "
  "the source code. The email is sent in HTML format and contains the event details and the "
  "embedded QR code. The admin page shows the email status of every attendee so failed "
  "deliveries can be noticed and followed up.")
p("Verification. A test registration delivered an email to the inbox, and the QR code "
  "displayed correctly inside the message.")
shot("Screenshot 4. Received email with the QR code ticket")

h2("Instruction 4. Prepare the On-Site Check-in Scanner (Event Day)")
p("A check-in page was built at the /checkin path. It works in the browser of a phone, "
  "tablet or laptop and reads QR codes through the camera using the html5-qrcode library. A "
  "USB or Bluetooth barcode scanner also works because the page includes an input box that "
  "accepts scanned text. Access requires a staff login through HTTP Basic authentication, and "
  "the password is kept in the STAFF_PASSWORD environment variable.")
p("Each scan returns one of three results.")
table([
    ["Result", "Colour", "Meaning"],
    ["Checked In", "Green", "Valid ticket, attendance recorded with the time"],
    ["Already checked in", "Amber", "Ticket was scanned before"],
    ["Ticket not found", "Red", "ID does not match any attendee"],
])
p("The admin page shows counters for registered and checked-in attendees, a search box and "
  "an event filter.")
p("Verification. Scanning a test ticket marked the attendee as Checked In, and scanning the "
  "same ticket again showed the amber warning.")
shot("Screenshot 5. Check-in result screens")

h("4. Security and Configuration")
bullets([
    "Passwords, database address and mail credentials are stored as Vercel environment "
    "variables and are not committed to GitHub.",
    "Staff pages for check-in and administration require a login.",
    "Server side validation and duplicate checks protect the data.",
    "The QR code carries only a random ticket ID.",
])

h("5. Testing")
p("An automated test script named e2e_test.py covers field validation, saving of records, "
  "duplicate registration, decoding of the QR back to the ticket ID, the email content, the "
  "three check-in states, the staff login and the creation of events. Manual tests on the "
  "live site confirmed the same behaviour after deployment.")

h("6. Conclusion")
p("The Seminar Registration System completes all four instructions of Activity No. 6. "
  "A participant registers through a web form, receives a unique QR ticket by email, and is "
  "checked in on event day by a staff scanner. The use of Flask, Neon Postgres, Gmail SMTP "
  "and Vercel keeps the system simple to maintain and free to host at small scale.")

doc.save("Seminar_Registration_Documentation.docx")
