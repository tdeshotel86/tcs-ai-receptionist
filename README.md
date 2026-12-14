# Nico: AI receptionist for Total Care Squad

Nico is the website receptionist for [Total Care Squad](https://totalcaresquad.com), a security and IT services company in Lake Charles, Louisiana. Customers chat with Nico to describe what they need. Nico asks the intake questions for that service, offers open appointment times from the business calendar, books the one the customer picks, and emails both sides a confirmation.

**Live app:** [totalcaresquad-receptionist.streamlit.app](https://totalcaresquad-receptionist.streamlit.app)

## What it does

- **Per-service intake.** Five service tracks (security cameras, IT troubleshooting, cybersecurity, custom websites, AI receptionist setup), each with its own short list of intake questions.
- **Real calendar booking.** Nico reads free/busy times from Google Calendar and only offers slots inside business hours (Mon to Fri 9 to 5, Sat 9 to 2 Central), with 24 hours' notice, a 30 minute buffer between visits, and up to a month out. Appointment length depends on the service.
- **Confirmations.** The business gets an intake email with the customer's answers. The customer gets a confirmation with an `.ics` calendar invite attached.
- **Graceful fallback.** If calendar booking isn't configured, Nico still collects a preferred time and sends the intake. Urgent IT or security issues are pointed to the business phone line.

## How it works

| Part | Technology |
| :--- | :--- |
| Chat UI and hosting | Streamlit, deployed on Streamlit Community Cloud from `main` |
| Conversation | Google Gemini via the `google-genai` SDK, using function calling (`check_availability`, `dispatch_service_ticket`) |
| Scheduling | Google Calendar API with a service account that the business calendar is shared with ([booking.py](booking.py)) |
| Email | Gmail SMTP with an app password; `.ics` invite built in code |

### Reliability

- Gemini calls try an ordered list of models and move to the next one on **any** error, starting with the model that last worked. The list can be overridden with a `GEMINI_MODELS` secret.
- Gemini calls time out after 30 seconds, and calendar and email calls after 20, so a slow upstream service never hangs the chat.
- Booking and email failures are reported honestly to the customer instead of claiming success.

## Run it yourself

```bash
pip install -r requirements.txt
streamlit run app.py
```

Put your settings in `.streamlit/secrets.toml` (ignored by git, never commit it):

| Secret | Purpose |
| :--- | :--- |
| `GEMINI_API_KEY` | Google AI Studio API key |
| `EMAIL_SENDER`, `EMAIL_PASSWORD` | Gmail address and app password used to send emails |
| `EMAIL_RECEIVER` | Where intake emails go |
| `GOOGLE_CALENDAR_ID` | Calendar to book into (optional; booking is off without it) |
| `[gcp_service_account]` | Service account key fields, with the calendar shared to that account (optional) |
| `GEMINI_MODELS` | Comma-separated model list to try, in order (optional) |

Business hours, buffers, and appointment lengths are constants at the top of [booking.py](booking.py).
