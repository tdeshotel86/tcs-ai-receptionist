import streamlit as st
import logging
import smtplib
from datetime import datetime
from zoneinfo import ZoneInfo
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from google import genai
from google.genai import types
from google.genai.errors import APIError

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("nico")

BUSINESS_PHONE = "337-240-6473"
BUSINESS_TZ = ZoneInfo("America/Chicago")

st.set_page_config(page_title="Total Care Squad - AI Intake", page_icon="🛡️")
st.title("Total Care Squad")
st.subheader("Virtual Receptionist & Multi-Service Intake")

# Retrieve secrets
api_key = st.secrets.get("GEMINI_API_KEY")
email_sender = st.secrets.get("EMAIL_SENDER")
email_password = st.secrets.get("EMAIL_PASSWORD")
email_receiver = st.secrets.get("EMAIL_RECEIVER", "tdeshotel86@gmail.com")

if not api_key:
    st.error("GEMINI_API_KEY secret is missing.")
    st.stop()

def dispatch_service_ticket(
    service_track: str,
    client_name: str,
    client_phone: str,
    client_email: str,
    company_or_property: str,
    service_address: str,
    referral_source: str,
    sms_consent: str,
    specific_details: str,
    timeline_or_urgency: str,
    preferred_schedule: str
):
    """Sends structured service form data to the support inbox.

    Returns (ok, detail) so the caller can tell the customer the truth.
    """
    if not email_sender or not email_password:
        log.error("Dispatch skipped: EMAIL_SENDER / EMAIL_PASSWORD secrets missing.")
        return False, "Email credentials missing in secrets."

    try:
        msg = MIMEMultipart()
        msg["From"] = email_sender
        msg["To"] = email_receiver
        if client_email and "@" in client_email:
            msg["Reply-To"] = client_email
        msg["Subject"] = f"📋 [{service_track.upper()}] Intake: {client_name}"

        body = f"""TOTAL CARE SQUAD - SERVICE REQUEST DISPATCH
============================================================
SERVICE TRACK: {service_track.upper()}

CLIENT INFORMATION:
- Requester Name: {client_name}
- Phone: {client_phone}
- Email: {client_email}
- Home or Business: {company_or_property or 'Residential / Individual'}
- Service Address: {service_address}
- Heard About Us: {referral_source}
- OK to Text Reminders: {sms_consent}

SERVICE DETAILS:
{specific_details}

TIMELINE / PRIORITY:
- Urgency / Delivery Target: {timeline_or_urgency}
- Preferred Consultation Time: {preferred_schedule}
============================================================
Processed autonomously by Virtual Receptionist (Nico).
"""
        msg.attach(MIMEText(body, "plain"))

        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(email_sender, email_password)
            server.send_message(msg)

        log.info("Dispatched %s intake for %s", service_track, client_name)
        return True, "Ticket dispatched successfully."
    except Exception as e:
        log.exception("Dispatch failed")
        return False, f"Dispatch failed: {e}"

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

Step 4 - Ask for their preferred consultation date and time. Convert relative dates ("tomorrow") to a full date using today's date below.

Step 5 - When everything is collected, call `dispatch_service_ticket`. Put every service-question answer in `specific_details` as a list of "Question: answer" lines.
"""

service_tool = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="dispatch_service_ticket",
            description="Logs and emails the completed service intake form to Total Care Squad dispatch.",
            parameters=types.Schema(
                type="OBJECT",
                properties={
                    "service_track": types.Schema(type="STRING", description="Cybersecurity, Surveillance Installation, Custom Website, IT Troubleshooting, or AI Receptionist"),
                    "client_name": types.Schema(type="STRING", description="Full name of requester"),
                    "client_phone": types.Schema(type="STRING", description="Client phone number"),
                    "client_email": types.Schema(type="STRING", description="Client email address"),
                    "company_or_property": types.Schema(type="STRING", description="'Residential' or the business name"),
                    "service_address": types.Schema(type="STRING", description="Street, city, ZIP of the service location, or 'Remote / not needed'"),
                    "referral_source": types.Schema(type="STRING", description="How the client heard about Total Care Squad"),
                    "sms_consent": types.Schema(type="STRING", description="'Yes' or 'No' to appointment reminder texts"),
                    "specific_details": types.Schema(type="STRING", description="Every service-question answer as 'Question: answer' lines"),
                    "timeline_or_urgency": types.Schema(type="STRING", description="Critical/High/Routine or targeted launch deadline"),
                    "preferred_schedule": types.Schema(type="STRING", description="Preferred date/time for consultation"),
                },
                required=[
                    "service_track",
                    "client_name",
                    "client_phone",
                    "client_email",
                    "specific_details",
                    "timeline_or_urgency",
                    "preferred_schedule"
                ]
            )
        )
    ]
)

if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if prompt := st.chat_input("Tell Nico which service you need assistance with..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    client = genai.Client(api_key=api_key)

    contents = []
    for m in st.session_state.messages:
        role = "user" if m["role"] == "user" else "model"
        contents.append(
            types.Content(
                role=role,
                parts=[types.Part.from_text(text=m["content"])]
            )
        )

    # Current Gemini Flash models (2.0 models were shut down June 2026).
    # Override with a comma-separated GEMINI_MODELS secret if needed.
    models_secret = st.secrets.get("GEMINI_MODELS")
    models_to_try = (
        [m.strip() for m in models_secret.split(",") if m.strip()]
        if models_secret
        else ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"]
    )
    response = None

    for model_name in models_to_try:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_INSTRUCTION
                    + f"\nToday is {datetime.now(BUSINESS_TZ):%A, %B %d, %Y} (Central Time).",
                    tools=[service_tool],
                    temperature=0.6,
                )
            )
            if response:
                break
        except APIError as e:
            err_str = str(e)
            log.warning("Gemini model %s failed: %s", model_name, err_str)
            if any(code in err_str for code in ["429", "503", "404", "RESOURCE_EXHAUSTED", "UNAVAILABLE"]):
                continue
            else:
                break
        except Exception:
            log.exception("Unexpected error calling Gemini model %s", model_name)
            continue

    reply_text = ""
    if response and response.function_calls:
        for call in response.function_calls:
            if call.name == "dispatch_service_ticket":
                args = call.args
                ok, detail = dispatch_service_ticket(
                    service_track=args.get("service_track", "General"),
                    client_name=args.get("client_name", "Unknown"),
                    client_phone=args.get("client_phone", "Not provided"),
                    client_email=args.get("client_email", "Not provided"),
                    company_or_property=args.get("company_or_property", "Individual"),
                    service_address=args.get("service_address", "Not provided"),
                    referral_source=args.get("referral_source", "Not provided"),
                    sms_consent=args.get("sms_consent", "Not asked"),
                    specific_details=args.get("specific_details", "None provided"),
                    timeline_or_urgency=args.get("timeline_or_urgency", "Standard"),
                    preferred_schedule=args.get("preferred_schedule", "TBD")
                )
                if ok:
                    reply_text = (
                        f"Thank you, **{args.get('client_name')}**! Your **{args.get('service_track')}** request "
                        f"has been submitted to Total Care Squad. We will review your project requirements "
                        f"and contact you shortly at **{args.get('client_phone')}** or **{args.get('client_email')}**."
                    )
                    st.toast(f"📥 {args.get('service_track')} ticket emailed to dispatch!")
                else:
                    reply_text = (
                        "I'm sorry, I wasn't able to submit your request because of a technical problem on our end. "
                        f"Please call or text Total Care Squad at **{BUSINESS_PHONE}** and we'll get you scheduled right away."
                    )
    elif response and response.text:
        reply_text = response.text
    else:
        log.error("No usable Gemini response from any model: %s", models_to_try)
        reply_text = "Nico is currently handling heavy traffic. Please re-enter your message in a few moments, or call us at " + BUSINESS_PHONE + "."

    st.session_state.messages.append({"role": "assistant", "content": reply_text})
    with st.chat_message("assistant"):
        st.markdown(reply_text)
