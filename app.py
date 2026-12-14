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
- Company / Property / Site: {company_or_property or 'Residential / Individual'}

PROJECT / INCIDENT SCOPE:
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
You are Nico, the virtual intake specialist for Total Care Squad.
You handle onboarding and intake for 5 core service offerings:
1. Cybersecurity Services (Network audits, firewall hardening, compliance, threat mitigation, employee training)
2. Surveillance Installation (CCTV, IP camera deployment, NVR/DVR storage, residential or commercial site setup)
3. Custom Website Request (New build, redesign, portfolio/business presence, integrations, target launch date)
4. IT Troubleshooting Request (Hardware failures, operating system crashes, local network/Wi-Fi drops, printer outages)
5. AI Receptionist Installation (Custom conversational voice/web agents, automated booking, API tool integrations)

Workflow:
- Greet the client and identify which of the 5 services they need. If they already stated their problem, match it to the correct service.
- Ask questions 1 to 2 at a time to complete that specific service's form:
  * Client Full Name, Phone Number, AND Email Address (ask for both phone and email)
  * Property/Business Type (Commercial or Residential)
  * Core Requirements / Symptoms / Scope of Work
  * Urgency or Target Delivery Date
  * Preferred consultation date and time
- When all necessary items are collected, execute the `dispatch_service_ticket` tool.
- Confirm submission with a polite summary.
- When the client gives a relative date ("tomorrow", "next Tuesday"), convert it to a full calendar date using today's date below.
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
                    "company_or_property": types.Schema(type="STRING", description="Commercial company name or residential address"),
                    "specific_details": types.Schema(type="STRING", description="Comprehensive scope, technical specs, or problem summary"),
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
