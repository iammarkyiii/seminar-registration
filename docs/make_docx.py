"""Builds Seminar_Registration_Documentation.docx. Run with python-docx installed."""
import os
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

doc = Document()
st = doc.styles["Normal"]
st.font.name = "Calibri"
st.font.size = Pt(12)

SITE = "https://seminar-registration-ten.vercel.app"
REPO = "https://github.com/iammarkyiii/seminar-registration"


def h(text, level=1):
    doc.add_heading(text, level)


def p(text, bold=False, italic=False):
    para = doc.add_paragraph()
    r = para.add_run(text)
    r.bold = bold
    r.italic = italic
    return para


def bullets(items):
    for i in items:
        doc.add_paragraph(i, style="List Bullet")


def numbered(items):
    for i in items:
        doc.add_paragraph(i, style="List Number")


def shot(text):
    para = doc.add_paragraph()
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = para.add_run("[" + text + "]")
    r.italic = True
    r.font.color.rgb = RGBColor(0x80, 0x80, 0x80)


def table(rows, header=True):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    for i, row in enumerate(rows):
        for j, val in enumerate(row):
            c = t.cell(i, j)
            c.text = val
            if header and i == 0:
                for r in c.paragraphs[0].runs:
                    r.bold = True
    doc.add_paragraph()


# ---------- cover page ----------
for _ in range(5):
    doc.add_paragraph()
t = doc.add_paragraph()
t.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = t.add_run("Seminar Registration System")
r.bold = True
r.font.size = Pt(28)
t = doc.add_paragraph()
t.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = t.add_run("Activity No. 6 Seminar Registration")
r.font.size = Pt(16)
t = doc.add_paragraph()
t.alignment = WD_ALIGN_PARAGRAPH.CENTER
t.add_run("Project Documentation").font.size = Pt(16)
for _ in range(4):
    doc.add_paragraph()
for line in ["Submitted by [Your Name]", "[Course and Section]",
             "Submitted to [Instructor]", "[Date]"]:
    c = doc.add_paragraph(line)
    c.alignment = WD_ALIGN_PARAGRAPH.CENTER
doc.add_page_break()

# ---------- introduction ----------
h("1. Introduction and Objective")
p("This document explains the Seminar Registration System that we built for "
  "Activity No. 6. The system lets people register for a seminar online. After "
  "they register, they automatically receive an email with a QR code ticket. On "
  "the day of the event, the staff scan that QR code to mark the person as "
  "Checked In.")
p("We followed the instructions of the activity. The activity has four parts, "
  "which are the registration form, the database and QR code script, the "
  "automatic email, and the check-in scanner. Each part is explained below in "
  "the same order as the instructions. For each part we write what we did, the "
  "tool we chose from the given options, how we tested it, and the result.")
p("The objective of the project is to make seminar registration faster and "
  "easier by removing paper forms and manual checking of names.")
h("Important links", 2)
bullets([
    "Live website " + SITE,
    "Registration page " + SITE + "/",
    "Staff check-in page " + SITE + "/checkin",
    "Staff attendee list " + SITE + "/admin",
    "Source code on GitHub " + REPO,
])
p("Whenever new code is saved to the main branch on GitHub, Vercel updates the "
  "live website automatically.")

# ---------- tools ----------
h("2. Tools Used")
table([
    ["Tool", "What it is used for"],
    ["VS Code", "Writing and testing the code on a Windows computer"],
    ["Python 3.12", "The programming language of the backend"],
    ["Flask", "The Python framework that runs the website and its pages"],
    ["HTML, CSS and JavaScript", "The look of the pages and the form checking in the browser"],
    ["qrcode and Pillow", "Python libraries that create the QR code image"],
    ["psycopg", "Python library that connects the app to the Postgres database"],
    ["SQLite", "A small database file used when testing on our own computer"],
    ["Neon Postgres", "The online database used on the live website"],
    ["Gmail SMTP", "Sends the confirmation email with the QR code"],
    ["html5-qrcode", "A JavaScript library that reads QR codes with the device camera"],
    ["GitHub", "Stores the project code"],
    ["Vercel", "Hosts the live website and gives it HTTPS"],
])

# ---------- step 1 ----------
h("3. Step 1 Create the Registration Form")
h("Instruction", 2)
p("Set up a web form where attendees can enter their details such as Full Name, "
  "Email Address, Organization, and Contact Number.", italic=True)
h("What we did", 2)
p("From the tool options (Google Forms, Typeform, or a custom HTML, CSS and "
  "JavaScript web page hosted on your server), we chose the custom HTML, CSS and "
  "JavaScript web page. The page is served by our Flask app. The files are "
  "templates/register.html, templates/base.html and static/style.css.")
p("The form has four fields and all of them are required.")
bullets(["Full Name", "Email Address", "Organization", "Contact Number"])
h("How it works", 2)
p("The form checks the answers twice. It checks in the browser so the person "
  "sees mistakes right away. It checks again on the server so wrong data can "
  "never be saved, even if someone bypasses the browser. The rules are listed below.")
bullets([
    "The name must have at least 2 characters.",
    "The email must be in a valid email format.",
    "The organization must not be empty.",
    "The contact number may have digits and the signs plus, spaces, dashes and brackets. It must be 7 to 20 characters long.",
    "The email is saved in lowercase, so the same email cannot be registered twice by changing capital letters.",
    "A duplicate email is rejected with the message \"This email is already registered.\"",
])
p("Errors appear in red under the field that has the problem. After a successful "
  "registration, a success screen shows the email address where the ticket was "
  "sent. All pages share one navigation bar (Register, Check-in, Attendees) and "
  "the design also works on mobile phones.")
shot("Insert screenshot of the registration form here")
shot("Insert screenshot of the red error messages here")
shot("Insert screenshot of the success screen here")
h("Verification and result", 2)
p("We submitted a test entry and checked that every field was saved exactly as "
  "typed. We also tried wrong entries. An invalid entry was rejected, a valid "
  "entry was saved with all four fields correct, and a duplicate email was rejected. "
  "The result is a pass. The form captures the data accurately in the database.")

# ---------- step 2 ----------
h("4. Step 2 Configure the Database and QR Code Script")
h("Instruction", 2)
p("Connect your form to a backend script that runs whenever a new entry is added. "
  "The script should use the participant's unique ID or email to generate a unique "
  "QR code image.", italic=True)
h("What we did", 2)
p("From the options, we chose Python with Flask and the qrcode library. The "
  "backend is in app.py. We first built and tested everything on our own Windows "
  "computer using VS Code, and then deployed it online.")
p("For the database, the live website uses Neon Postgres, which is connected "
  "through Vercel Storage using the setting DATABASE_URL. When we test on our own "
  "computer, the same code uses a SQLite file named attendees.db. The table is "
  "named attendees and it has these columns.")
table([
    ["Column", "Meaning"],
    ["id", "Running number of the record"],
    ["ticket_id", "The unique ticket code of the person"],
    ["full_name", "Full name"],
    ["email", "Email address (lowercase)"],
    ["organization", "Organization"],
    ["phone", "Contact number"],
    ["created_at", "When the person registered"],
    ["email_status", "Whether the email was sent or failed"],
    ["checked_in_at", "When the person was checked in (empty until check-in)"],
])
h("How it works", 2)
numbered([
    "The person submits the form.",
    "The backend checks the answers and saves a new row in the attendees table.",
    "The backend creates a unique random ticket ID using uuid4, which is 32 letters and numbers.",
    "The backend makes a QR code image of that ticket ID. The image is created in memory, so no file needs to be saved on the server.",
])
p("The QR code holds only the ticket ID. It does not hold the name, email or any "
  "other personal data, so it is safe if someone sees or copies the picture. Staff "
  "can view the QR code of any attendee at the address /qr/<ticket_id>.png.")
shot("Insert screenshot of a generated QR code image here")
shot("Insert screenshot of the attendee list in the database or admin page here")
h("Verification and result", 2)
p("We ran a test submission and checked that a QR code was created for it. Our "
  "automated test script (e2e_test.py) also decodes the QR image and confirms that "
  "it contains exactly the ticket ID of the test entry. Two different "
  "registrations always get two different ticket IDs. The result is a pass.")

# ---------- step 3 ----------
h("5. Step 3 Set Up Automated Email Delivery")
h("Instruction", 2)
p("Configure an email automation service to automatically send a confirmation "
  "email to the participant containing their generated QR code ticket.", italic=True)
h("What we did", 2)
p("The options were Gmail API, SendGrid, or Google Apps Script MailApp. We used "
  "Gmail through SMTP, which is the Gmail email service reached with Python's "
  "smtplib. It plays the same role as the Gmail API option, which is to send "
  "emails automatically from a Gmail account. We connect to smtp.gmail.com on "
  "port 587 with STARTTLS (secure connection) and log in with a Gmail App "
  "Password, which is a special password made only for apps.")
h("How it works", 2)
p("Right after the registration is saved, the backend builds the email and sends "
  "it. The email has a plain text part and an HTML part. The HTML part shows the "
  "event name, the event information, the ticket ID and the QR code picture. The "
  "QR code is embedded inside the message itself, so the person does not need to "
  "download anything to see it.")
p("The email settings are not written in the code, because secrets must not be "
  "public. They are saved as environment variables in Vercel.")
table([
    ["Setting", "Meaning"],
    ["SMTP_HOST", "The mail server, which is smtp.gmail.com"],
    ["SMTP_PORT", "The port, which is 587"],
    ["SMTP_USER", "The Gmail address that sends the email"],
    ["SMTP_PASSWORD", "The Gmail App Password"],
    ["MAIL_FROM", "The sender address shown in the email"],
    ["EVENT_NAME", "The name of the seminar"],
    ["EVENT_INFO", "Date, time and place of the seminar"],
    ["STAFF_PASSWORD", "The password for the staff pages"],
])
p("The admin page shows the email status of every attendee, either sent or failed, "
  "so the staff can see if a ticket did not go out.")
shot("Insert screenshot of the confirmation email in the inbox here")
shot("Insert screenshot of the opened email showing the QR code here")
h("Verification and result", 2)
p("We registered with a test email address and checked the inbox. The email "
  "arrived within a few seconds and the QR code image was displayed correctly. "
  "Our test script also confirms that the email contains the HTML part and the QR "
  "image. The result is a pass.")

# ---------- step 4 ----------
h("6. Step 4 Prepare the On-Site Check-in Scanner")
h("Instruction", 2)
p("Install a QR code scanning app on check-in devices or use a barcode scanner "
  "connected to a laptop running your check-in database.", italic=True)
h("What we did", 2)
p("We built the scanner as a web page at /checkin, so no app has to be installed. "
  "Staff only need to open the page in the browser of a smartphone, a tablet or a "
  "laptop. The page uses the device camera through the html5-qrcode library. "
  "Phone cameras only work on secure pages, and Vercel provides HTTPS for this.")
p("The page also supports a USB or Bluetooth barcode scanner. Such a scanner types "
  "the code into the input box and presses Enter, so it works with the same page.")
p("The page needs a staff login. The username is staff and the password is the "
  "value of STAFF_PASSWORD that was set in Vercel. The password is not written in "
  "this document.")
h("How it works", 2)
p("When a code is scanned, the page sends it to the server, which looks for the "
  "ticket ID in the database and shows one of three results.")
table([
    ["Result", "Meaning"],
    ["Green, Checked In", "The ticket is valid. The name and organization are shown, and the check-in time is saved."],
    ["Yellow, Already checked in", "The ticket was used before. The earlier check-in time is shown."],
    ["Red, Ticket not found", "The code is not a valid ticket."],
])
p("The /admin page shows the check-in time of each person. It also has counters "
  "for Registered, Checked in and Pending, and a search box to find a person.")
shot("Insert screenshot of the check-in scanner page here")
shot("Insert screenshot of the green Checked In result here")
shot("Insert screenshot of the yellow Already checked in result here")
shot("Insert screenshot of the admin page with the counters here")
h("Verification and result", 2)
p("We scanned the test QR code with a check-in device and the attendee was marked "
  "as Checked In. Scanning the same code again showed the yellow message, and a "
  "wrong code showed the red message. The staff pages ask for a login, and our "
  "test script confirmed that they cannot be opened without it. The result is a pass.")

# ---------- testing ----------
h("7. Automated Test Summary")
p("We also wrote a test script named e2e_test.py. It runs the whole system from "
  "start to finish and confirmed the following.")
bullets([
    "An invalid entry is rejected.",
    "A valid entry is saved with all fields exactly as typed.",
    "A duplicate email is rejected.",
    "The QR image decodes back to the ticket ID.",
    "The email contains the HTML part and the QR image.",
    "Check-in works, a second scan says already checked in, and an unknown code says not found.",
    "The staff pages require a login.",
])

# ---------- how to use ----------
h("8. How to Use the System")
h("For attendees", 2)
numbered([
    "Open " + SITE + " on a phone or computer.",
    "Fill in Full Name, Email Address, Organization and Contact Number.",
    "Press the register button and read the success message.",
    "Open the email and keep the QR code. Show it at the entrance on the event day.",
])
h("For staff", 2)
numbered([
    "Open " + SITE + "/checkin and log in with the staff username and password.",
    "Allow the camera, then point it at the QR code of the attendee. If you use a barcode scanner, click the input box and scan.",
    "Read the result color. Green means the person may enter.",
    "Open " + SITE + "/admin to see the full list, the email status, the check-in times and the counters.",
])

# ---------- problems ----------
h("9. Problems We Met and How We Solved Them")
table([
    ["Problem", "Solution"],
    ["Python was not found on Windows", "We installed Python and turned off the Microsoft Store alias that was blocking it."],
    ["The qrcode module was missing", "We installed the packages into the same Python that runs the app."],
    ["TemplateNotFound error", "The HTML files were not inside the templates folder. We moved them there because Flask only looks in that folder."],
    ["Vercel crashed when the app tried to save files", "Vercel cannot save files, so we changed the app to use the Neon online database and to create QR codes in memory."],
    ["Registration failed on the live site", "The email settings were missing. We added them as environment variables in Vercel."],
])

# ---------- conclusion ----------
h("10. Conclusion")
p("We followed all four instructions of the activity. We built a registration "
  "form, connected it to a database, created a unique QR code for each person, "
  "sent the QR ticket by email automatically, and prepared a check-in scanner "
  "that works on phones, tablets and laptops. Each step was tested and passed. "
  "The system is online and works from start to finish.")
p("We learned how a form, a database, an email service and a scanner can work "
  "together in one system, and how to put a project online with GitHub and Vercel.")

out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "Seminar_Registration_Documentation.docx")
doc.save(out)
print(out)
