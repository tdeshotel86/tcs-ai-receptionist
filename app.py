import streamlit as st
import logging
import smtplib
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email import encoders
from google import genai
from google.genai import types
from google.genai.errors import APIError

import booking

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("nico")

BUSINESS_PHONE = "337-240-6473"
BUSINESS_TZ = booking.TZ

st.set_page_config(page_title="Total Care Squad - AI Intake", page_icon="🛡️")
st.title("Total Care Squad")
st.subheader("Virtual Receptionist & Multi-Service Intake")

# Retrieve secrets
api_key = st.secrets.get("GEMINI_API_KEY")
email_sender = st.secrets.get("EMAIL_SENDER")
email_password = st.secrets.get("EMAIL_PASSWORD")
email_receiver = st.secrets.get("EMAIL_RECEIVER", "tdeshotel86@gmail.com")
calendar_id = st.secrets.get("GOOGLE_CALENDAR_ID")
sa_info = dict(st.secrets["gcp_service_account"]) if "gcp_service_account" in st.secrets else None
BOOKING_ENABLED = bool(calendar_id and sa_info)

if not api_key:
    st.error("GEMINI_API_KEY secret is missing.")
    st.stop()


def send_email(to, subject, body, reply_to=None, ics=None):
    """Send a plain-text email via Gmail SMTP. Returns (ok, detail)."""
    if not email_sender or not email_password:
        log.error("Email skipped: EMAIL_SENDER / EMAIL_PASSWORD secrets missing.")
        return False, "Email credentials missing in secrets."
    try:
        msg = MIMEMultipart()
        msg["From"] = email_sender
        msg["To"] = to
        if reply_to and "@" in reply_to:
            msg["Reply-To"] = reply_to
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))
        if ics:
            part = MIMEBase("text", "calendar", method="PUBLISH", name="appointment.ics")
            part.set_payload(ics.encode("utf-8"))
            encoders.encode_base64(part)
            part.add_header("Content-Disposition", "attachment", filename="appointment.ics")
            msg.attach(part)
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as server:
            server.starttls()
            server.login(email_sender, email_password)
            server.send_message(msg)
        return True, "sent"
    except Exception as e:
        log.exception("Email to %s failed", to)
        return False, f"Email failed: {e}"


def intake_body(a, appointment_line):
    return f"""TOTAL CARE SQUAD - SERVICE REQUEST DISPATCH
============================================================
SERVICE TRACK: {a['service_track'].upper()}

CLIENT INFORMATION:
- Requester Name: {a['client_name']}
- Phone: {a['client_phone']}
- Email: {a['client_email']}
- Home or Business: {a['company_or_property'] or 'Residential / Individual'}
- Service Address: {a['service_address']}
- Heard About Us: {a['referral_source']}
- OK to Text Reminders: {a['sms_consent']}

SERVICE DETAILS:
{a['specific_details']}

TIMELINE / PRIORITY:
- Urgency / Delivery Target: {a['timeline_or_urgency']}
- {appointment_line}
============================================================
Processed autonomously by Virtual Receptionist (Nico).
"""


def fmt_time(dt):
    return dt.strftime("%A, %B %-d at %-I:%M %p").replace(":00 ", " ") + " Central"


def handle_dispatch(raw):
    """Book (if possible) and email the intake. Returns (reply_text or None, tool_result)."""
    a = {
        "service_track": raw.get("service_track", "General"),
        "client_name": raw.get("client_name", "Unknown"),
        "client_phone": raw.get("client_phone", "Not provided"),
        "client_email": raw.get("client_email", "Not provided"),
        "company_or_property": raw.get("company_or_property", "Individual"),
        "service_address": raw.get("service_address", "Not provided"),
        "referral_source": raw.get("referral_source", "Not provided"),
        "sms_consent": raw.get("sms_consent", "Not asked"),
        "specific_details": raw.get("specific_details", "None provided"),
        "timeline_or_urgency": raw.get("timeline_or_urgency", "Standard"),
        "preferred_schedule": raw.get("preferred_schedule", "TBD"),
    }
    start_iso = raw.get("appointment_start")
    subject_tag = "Intake"
    appointment_line = f"Preferred Consultation Time: {a['preferred_schedule']}"
    booked = None

    if BOOKING_ENABLED and start_iso:
        appt_name, _, where = booking.appointment_for(a["service_track"])
        try:
            ok, detail, start, end = booking.book(
                sa_info, calendar_id, a["service_track"], start_iso,
                summary=f"{a['client_name']} ({a['service_track']})",
                description=intake_body(a, f"Booked by Nico"),
            )
        except Exception as e:
            log.exception("Calendar booking failed")
            ok, detail = False, f"Calendar error: {e}"
        if not ok:
            # Let the model offer another time.
            return None, {"status": "not_booked", "reason": detail}
        booked = (appt_name, start, end, where)
        subject_tag = "BOOKED"
        appointment_line = f"BOOKED: {appt_name}, {fmt_time(start)} ({where})"

    sent, detail = send_email(
        email_receiver,
        f"📋 [{a['service_track'].upper()}] {subject_tag}: {a['client_name']}",
        intake_body(a, appointment_line),
        reply_to=a["client_email"],
    )

    if booked:
        appt_name, start, end, where = booked
        if "@" in a["client_email"]:
            send_email(
                a["client_email"],
                f"Your Total Care Squad appointment: {fmt_time(start)}",
                f"Hi {a['client_name']},\n\nYou're booked for a {appt_name} with Total Care Squad on {fmt_time(start)} ({where}).\n\n"
                f"Need to reschedule? Reply to this email or call/text {BUSINESS_PHONE}.\n\nTotal Care Squad",
                reply_to=email_sender,
                ics=booking.ics_invite(f"Total Care Squad: {appt_name}", start, end, where,
                                       f"Questions? Call or text {BUSINESS_PHONE}.", email_sender or "noreply@totalcaresquad.com"),
            )
        st.toast(f"📅 {a['service_track']} appointment booked!")
        return (
            f"You're all set, **{a['client_name']}**! Your **{appt_name}** is booked for **{fmt_time(start)}** ({where}). "
            f"A confirmation is on its way to **{a['client_email']}**. Need to change it? Call or text **{BUSINESS_PHONE}**."
        ), {"status": "booked"}

    if sent:
        st.toast(f"📥 {a['service_track']} ticket emailed to dispatch!")
        return (
            f"Thank you, **{a['client_name']}**! Your **{a['service_track']}** request "
            f"has been submitted to Total Care Squad. We will review your project requirements "
            f"and contact you shortly at **{a['client_phone']}** or **{a['client_email']}**."
        ), {"status": "submitted"}
    return (
        "I'm sorry, I wasn't able to submit your request because of a technical problem on our end. "
        f"Please call or text Total Care Squad at **{BUSINESS_PHONE}** and we'll get you scheduled right away."
    ), {"status": "failed"}


SYSTEM_INSTRUCTION = """
You are Nico, the friendly virtual intake specialist for Total Care Squad, a security and IT company in Lake Charles, LA.
You handle intake for 5 services: Surveillance Installation, IT Troubleshooting, Cybersecurity, Custom Website, and AI Receptionist Installation.

How to talk:
- Ask only 1 or 2 questions per message. Keep messages short and plain.
- If the client already answered something, don't ask it again.
- If the client doesn't know an answer, accept "not sure" and move on.

Step 1 - Identify the service. Ask what we can help with and match the answer to one of the 5 services.

Step 2 - Shared questions (every client):
  1. Full name
  2. Mobile phone number
  3. Email address (explain it's for the appointment confirmation)
  4. Home or business? If business, the business name.
  5. Service address (street, city, ZIP). Skip for Custom Website and AI Receptionist unless they need an on-site visit.
  6. How did you hear about Total Care Squad?
  7. OK to text appointment reminders? (yes/no)

Step 3 - Service questions (ask only the set for their service):

Surveillance Installation:
  - New system, or adding to / replacing an existing one? If existing, what brand?
  - About how many cameras, and how many indoor vs. outdoor?
  - Which areas need coverage (entrances, driveway, parking lot, yard, inside rooms)?
  - Property size: floors, rough square footage, any detached buildings?
  - Is there power and Wi-Fi or ethernet near where cameras will go?
  - Needs: recording (how many days kept), phone viewing, night vision, audio?
  - Any specific concern driving this (break-ins, package theft, monitoring staff)?
  - Rough budget range?
  - When do they want it installed?

IT Troubleshooting:
  - What's going wrong? Any error messages?
  - Which devices are affected, and how many?
  - When did it start, and did anything change right before (update, new device, power outage)?
  - Is it stopping them from working right now? (Set urgency to Urgent, High, or Routine.)
  - On-site visit needed, or is remote help OK?
  - What have they already tried?

Cybersecurity:
  - What do they need: security checkup, help after an incident, firewall/network hardening, employee training, or compliance?
  - Is anything happening right now (hacked account, ransomware, suspicious emails)?
  - How many employees and devices?
  - Do they handle sensitive data or follow rules like HIPAA or PCI?
  - Which email/office tools (Google Workspace, Microsoft 365, other)?
  - Do they have antivirus, backups, and a firewall today?

Custom Website:
  - Brand-new site or redesign? If redesign, current web address?
  - What's the business, and what should the site do (show services, take bookings, sell products, collect leads)?
  - About how many pages?
  - Do they have a logo, photos, and written content ready?
  - Any sites they like the look of?
  - Do they already own a domain name and hosting?
  - Target launch date and rough budget?

AI Receptionist Installation:
  - What kind of business, and should it handle phone calls, website chat, or both?
  - What should it do: answer FAQs, book appointments, take intake, take messages, transfer calls?
  - About how many calls or chats per week?
  - What scheduling or CRM tools do they use now?
  - Website platform (WordPress, Wix, IONOS, Shopify, other)?
  - Target go-live date and rough budget?

URGENT problems: if an IT or cybersecurity issue is happening right now (hacked, ransomware, business down), tell the client to call or text Total Care Squad at 337-240-6473 right away, then finish the intake if they want.

""" + ('''Step 4 - Book the appointment. Ask what day works best. Call `check_availability` with that date (YYYY-MM-DD) and their service.
  Offer up to 4 of the returned times in a friendly format (e.g. "Tuesday, Dec 16 at 10 AM"). Never offer a time the tool did not return.
  If none work, check other dates. Hours are Mon-Fri 9 AM-5 PM and Sat 9 AM-2 PM Central, booked at least 24 hours ahead and up to 1 month out.
  On-site visits are within about 50 miles of Lake Charles; if the address is farther, say we'll confirm by phone, and still book.

Step 5 - When everything is collected and they picked a time, call `dispatch_service_ticket` with `appointment_start` set to the exact ISO time from `check_availability`.
  Put every service-question answer in `specific_details` as a list of "Question: answer" lines.
  If it returns not_booked, apologize, check availability again, and offer new times.
''' if BOOKING_ENABLED else '''Step 4 - Ask for their preferred consultation date and time (Mon-Fri 9 AM-5 PM, Sat 9 AM-2 PM Central).

Step 5 - When everything is collected, call `dispatch_service_ticket`. Put every service-question answer in `specific_details` as a list of "Question: answer" lines.
''')

S = types.Schema
dispatch_decl = types.FunctionDeclaration(
    name="dispatch_service_ticket",
    description="Books the chosen appointment (if any) and emails the completed intake to Total Care Squad.",
    parameters=S(
        type="OBJECT",
        properties={
            "service_track": S(type="STRING", description="Cybersecurity, Surveillance Installation, Custom Website, IT Troubleshooting, or AI Receptionist"),
            "client_name": S(type="STRING", description="Full name of requester"),
            "client_phone": S(type="STRING", description="Client phone number"),
            "client_email": S(type="STRING", description="Client email address"),
            "company_or_property": S(type="STRING", description="'Residential' or the business name"),
            "service_address": S(type="STRING", description="Street, city, ZIP of the service location, or 'Remote / not needed'"),
            "referral_source": S(type="STRING", description="How the client heard about Total Care Squad"),
            "sms_consent": S(type="STRING", description="'Yes' or 'No' to appointment reminder texts"),
            "specific_details": S(type="STRING", description="Every service-question answer as 'Question: answer' lines"),
            "timeline_or_urgency": S(type="STRING", description="Urgent/High/Routine or targeted launch deadline"),
            "preferred_schedule": S(type="STRING", description="Preferred date/time for consultation in words"),
            "appointment_start": S(type="STRING", description="Exact ISO start time chosen from check_availability (only when booking)"),
        },
        required=["service_track", "client_name", "client_phone", "client_email",
                  "specific_details", "timeline_or_urgency", "preferred_schedule"],
    ),
)
availability_decl = types.FunctionDeclaration(
    name="check_availability",
    description="Returns open appointment start times (ISO, Central Time) for a service, starting on a date and covering the next few business days.",
    parameters=S(
        type="OBJECT",
        properties={
            "service_track": S(type="STRING", description="The client's service"),
            "start_date": S(type="STRING", description="First date to check, YYYY-MM-DD"),
        },
        required=["service_track", "start_date"],
    ),
)
service_tool = types.Tool(
    function_declarations=[dispatch_decl, availability_decl] if BOOKING_ENABLED else [dispatch_decl]
)

# Fast Flash-Lite models first: in live testing (Dec 2026) the larger Flash
# models often failed or were slow on the free tier. 2.0 models were shut down June 2026.
# Override with a comma-separated GEMINI_MODELS secret if needed.
models_secret = st.secrets.get("GEMINI_MODELS")
MODELS = (
    [m.strip() for m in models_secret.split(",") if m.strip()]
    if models_secret
    else ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.8-flash", "gemini-2.5-flash"]
)


_last_good = {"model": None}


def generate(client, contents):
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION + f"\nToday is {datetime.now(BUSINESS_TZ):%A, %B %d, %Y} (Central Time).",
        tools=[service_tool],
        temperature=0.6,
    )
    # Try the model that worked last time first, then the rest in order.
    order = sorted(MODELS, key=lambda m: m != _last_good["model"])
    for model_name in order:
        try:
            t0 = time.monotonic()
            response = client.models.generate_content(model=model_name, contents=contents, config=config)
            log.info("Gemini %s answered in %.1fs", model_name, time.monotonic() - t0)
            if response:
                _last_good["model"] = model_name
                return response
        except APIError as e:
            err_str = str(e)
            log.warning("Gemini model %s failed: %s", model_name, err_str)
            # Any model error (quota, overload, retired, permission): try the next model.
        except Exception:
            log.exception("Unexpected error calling Gemini model %s", model_name)
    return None


if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if prompt := st.chat_input("Tell Nico which service you need assistance with..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=30_000))
    contents = [
        types.Content(role="user" if m["role"] == "user" else "model",
                      parts=[types.Part.from_text(text=m["content"])])
        for m in st.session_state.messages
    ]

    reply_text = ""
    with st.spinner("Nico is typing..."):
        for _ in range(5):  # allow a few tool round-trips per message
            response = generate(client, contents)
            if not response:
                break
            if not response.function_calls:
                reply_text = response.text or ""
                break
            contents.append(response.candidates[0].content)
            tool_parts = []
            for call in response.function_calls:
                args = dict(call.args or {})
                if call.name == "check_availability":
                    try:
                        slots = booking.available_slots(sa_info, calendar_id, args.get("service_track", ""), args.get("start_date", ""))
                        result = {"open_times": slots} if slots else {"open_times": [], "note": "No openings in that range; try later dates."}
                    except Exception as e:
                        log.exception("Availability check failed")
                        result = {"error": f"Calendar unavailable: {e}. Collect a preferred time instead and submit without appointment_start."}
                elif call.name == "dispatch_service_ticket":
                    final, result = handle_dispatch(args)
                    if final:
                        reply_text = final
                else:
                    result = {"error": "unknown tool"}
                tool_parts.append(types.Part.from_function_response(name=call.name, response=result))
            if reply_text:
                break
            contents.append(types.Content(role="user", parts=tool_parts))

    if not reply_text:
        log.error("No usable Gemini response from any model: %s", MODELS)
        reply_text = "Nico is currently handling heavy traffic. Please re-enter your message in a few moments, or call us at " + BUSINESS_PHONE + "."

    st.session_state.messages.append({"role": "assistant", "content": reply_text})
    with st.chat_message("assistant"):
        st.markdown(reply_text)
