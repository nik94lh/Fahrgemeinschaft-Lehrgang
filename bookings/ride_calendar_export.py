"""A private iCalendar snapshot of one participant's course and ride period."""

from datetime import UTC, timedelta
from uuid import NAMESPACE_URL, uuid5

from django.conf import settings
from django.utils import timezone

from .ride_segments import BERLIN


def _text(value):
    # Course titles can originate in e-mail. Keep them within a single TEXT property.
    clean = "".join(char for char in value if char.isprintable() or char.isspace())
    return " ".join(clean.split()).replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")


def _fold(line):
    # RFC 5545 counts octets, including the leading space on continuation lines.
    part = bytearray()
    for char in line:
        encoded = char.encode("utf-8")
        if len(part) + len(encoded) > 75:
            yield bytes(part)
            part = bytearray(b" ")
        part.extend(encoded)
    yield bytes(part)


def _utc(instant):
    return instant.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def ride_calendar(participation):
    session = participation.seat.session
    first, last = participation.case.travel_date, participation.case.return_date
    start, end = session.starts_at.astimezone(BERLIN), session.ends_at.astimezone(BERLIN)
    outbound = f"Hinfahrt am {first:%d.%m.%Y}"
    inbound = f"Rückfahrt am {last:%d.%m.%Y}"
    if first == start.date():
        outbound += f" · Lehrgangsbeginn um {start:%H:%M} Uhr"
    if last == end.date():
        inbound += f" · Lehrgangsende um {end:%H:%M} Uhr"

    if first == start.date() and last == end.date():
        dates = [f"DTSTART:{_utc(start)}", f"DTEND:{_utc(end)}"]
    else:
        # Weekly split boundaries are dates, never midnight departures. DTEND is exclusive.
        dates = [f"DTSTART;VALUE=DATE:{first:%Y%m%d}", f"DTEND;VALUE=DATE:{last + timedelta(days=1):%Y%m%d}"]

    uid = uuid5(NAMESPACE_URL, f"https://{settings.RIDE_PORTAL_HOST}/course/{session.pk}/{first}")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//BMS//Lehrgang//DE",
        "BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{_utc(timezone.now())}", "CLASS:PRIVATE",
        *dates,
        f"SUMMARY:{_text(session.course.name)}",
        f"LOCATION:{_text(session.get_school_display())}",
        f"DESCRIPTION:{outbound}\\n{inbound}\\nDie Abfahrtszeiten vereinbart ihr selbst.",
        "END:VEVENT", "END:VCALENDAR",
    ]
    return b"\r\n".join(part for line in lines for part in _fold(line)) + b"\r\n"
