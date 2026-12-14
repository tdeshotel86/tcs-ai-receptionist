"""Google Calendar booking for Nico.

Uses a Google service account that the business calendar is shared with
("Make changes to events"). Configure with Streamlit secrets:

    GOOGLE_CALENDAR_ID = "you@gmail.com"
    [gcp_service_account]
    type = "service_account"
    ... (the rest of the JSON key file's fields)

If those secrets are missing, booking is disabled and Nico falls back to
collecting a preferred time.
"""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger("nico.booking")

TZ = ZoneInfo("America/Chicago")

# Weekday (Mon=0) -> (open, close). Missing day = closed.
BUSINESS_HOURS = {
    0: (time(9), time(17)),
    1: (time(9), time(17)),
    2: (time(9), time(17)),
    3: (time(9), time(17)),
    4: (time(9), time(17)),
    5: (time(9), time(14)),
}
BUFFER = timedelta(minutes=30)
MIN_NOTICE = timedelta(hours=24)
MAX_DAYS_AHEAD = 31
SLOT_STEP = timedelta(minutes=30)

# Service -> (appointment name, minutes, where)
APPOINTMENTS = {
    "surveillance installation": ("Site survey and quote", 60, "Customer's property"),
    "it troubleshooting": ("Diagnostic visit or remote session", 60, "On-site or remote"),
    "cybersecurity": ("Security consultation", 45, "Phone or video"),
    "custom website": ("Discovery call", 30, "Phone or video"),
    "ai receptionist": ("Discovery call", 30, "Phone or video"),
}


def appointment_for(service_track: str):
    key = (service_track or "").lower()
    for name, appt in APPOINTMENTS.items():
        if name in key or key in name:
            return appt
    return ("Consultation", 30, "Phone or video")


def _service(service_account_info: dict):
    import httplib2
    from google.oauth2 import service_account
    from google_auth_httplib2 import AuthorizedHttp
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_info(
        service_account_info, scopes=["https://www.googleapis.com/auth/calendar"]
    )
    http = AuthorizedHttp(creds, http=httplib2.Http(timeout=20))
    return build("calendar", "v3", http=http, cache_discovery=False)


def _busy_periods(svc, calendar_id: str, start: datetime, end: datetime):
    resp = svc.freebusy().query(
        body={
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "timeZone": str(TZ),
            "items": [{"id": calendar_id}],
        }
    ).execute()
    cal = resp.get("calendars", {}).get(calendar_id, {})
    if cal.get("errors"):
        raise RuntimeError(f"Calendar not readable: {cal['errors']}")
    return [
        (datetime.fromisoformat(b["start"]).astimezone(TZ), datetime.fromisoformat(b["end"]).astimezone(TZ))
        for b in cal.get("busy", [])
    ]


def compute_slots(day: datetime.date, minutes: int, busy, now: datetime):
    """Open start times on `day` for an appointment of `minutes`, honoring hours, buffer and notice."""
    hours = BUSINESS_HOURS.get(day.weekday())
    if not hours:
        return []
    length = timedelta(minutes=minutes)
    t = datetime.combine(day, hours[0], TZ)
    close = datetime.combine(day, hours[1], TZ)
    earliest = now + MIN_NOTICE
    latest_day = (now + timedelta(days=MAX_DAYS_AHEAD)).date()
    if day > latest_day:
        return []
    slots = []
    while t + length <= close:
        if t >= earliest and not any(t < b_end + BUFFER and t + length > b_start - BUFFER for b_start, b_end in busy):
            slots.append(t)
        t += SLOT_STEP
    return slots


def available_slots(sa_info, calendar_id, service_track, start_date: str, days: int = 3, now=None, max_slots=8):
    """Return human-readable open slots starting on start_date (YYYY-MM-DD) over `days` business days."""
    now = now or datetime.now(TZ)
    _, minutes, _ = appointment_for(service_track)
    day = max(datetime.fromisoformat(start_date).date(), (now + MIN_NOTICE).date())
    window_end = datetime.combine(day + timedelta(days=days + 3), time(23, 59), TZ)
    busy = _busy_periods(_service(sa_info), calendar_id, datetime.combine(day, time(0), TZ), window_end)
    found, checked = [], 0
    while checked < days and len(found) < max_slots and day <= (now + timedelta(days=MAX_DAYS_AHEAD)).date():
        if day.weekday() in BUSINESS_HOURS:
            found += compute_slots(day, minutes, busy, now)
            checked += 1
        day += timedelta(days=1)
    return [s.isoformat() for s in found[:max_slots]]


def book(sa_info, calendar_id, service_track, start_iso: str, summary: str, description: str, now=None):
    """Create the event if the slot is still valid and free. Returns (ok, message, start, end)."""
    now = now or datetime.now(TZ)
    appt_name, minutes, where = appointment_for(service_track)
    try:
        start = datetime.fromisoformat(start_iso)
    except ValueError:
        return False, "Invalid time format; use an ISO time from check_availability.", None, None
    start = start.replace(tzinfo=TZ) if start.tzinfo is None else start.astimezone(TZ)
    end = start + timedelta(minutes=minutes)
    svc = _service(sa_info)
    busy = _busy_periods(svc, calendar_id, start - timedelta(hours=2), end + timedelta(hours=2))
    if start not in compute_slots(start.date(), minutes, busy, now):
        return False, "That time is no longer available or is outside booking rules. Check availability again.", None, None
    svc.events().insert(
        calendarId=calendar_id,
        body={
            "summary": f"{appt_name}: {summary}",
            "location": where,
            "description": description,
            "start": {"dateTime": start.isoformat(), "timeZone": str(TZ)},
            "end": {"dateTime": end.isoformat(), "timeZone": str(TZ)},
        },
    ).execute()
    log.info("Booked %s at %s", summary, start)
    return True, f"{appt_name} booked", start, end


def ics_invite(summary: str, start: datetime, end: datetime, location: str, description: str, organizer: str) -> str:
    """Minimal iCalendar invite so the customer can add the appointment to their calendar."""
    fmt = "%Y%m%dT%H%M%SZ"
    utc = ZoneInfo("UTC")
    esc = lambda s: (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    return "\r\n".join([
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Total Care Squad//Nico//EN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{start.strftime(fmt)}-{abs(hash(summary))}@totalcaresquad.com",
        f"DTSTAMP:{datetime.now(utc).strftime(fmt)}",
        f"DTSTART:{start.astimezone(utc).strftime(fmt)}",
        f"DTEND:{end.astimezone(utc).strftime(fmt)}",
        f"SUMMARY:{esc(summary)}",
        f"LOCATION:{esc(location)}",
        f"DESCRIPTION:{esc(description)}",
        f"ORGANIZER:mailto:{organizer}",
        "END:VEVENT",
        "END:VCALENDAR",
        "",
    ])
