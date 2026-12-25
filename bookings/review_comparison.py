"""Read-only comparison of a review message and its current or candidate booking."""

from dataclasses import dataclass

from django.utils import timezone
from django.utils.formats import date_format

from mailimport.email_address import normalize_contact_email

from .models import School
from .services import _normalized_name


@dataclass(frozen=True)
class ComparisonRow:
    label: str
    current: str
    incoming: str
    changed: bool


def booking_comparisons(recognized, seat):
    """Use the same normalized values for operator decisions and visual differences."""
    return (
        ("Teilnehmer", _normalized_name(recognized.get("participant_name", "")),
         _normalized_name(seat.participant.name) if seat.participant else ""),
        ("Lehrgang", recognized.get("course_name", "").casefold(), seat.session.course.name.casefold()),
        ("Schule", recognized.get("school"), seat.session.school),
        ("Beginn", recognized.get("starts_at"), seat.session.starts_at),
        ("Ende", recognized.get("ends_at"), seat.session.ends_at),
        ("Buchungsreferenz", recognized.get("booking_reference"), seat.external_reference),
    )


def _timestamp(value):
    if not value:
        return ""
    return date_format(timezone.localtime(value), "d.m.Y H:i:s" if value.second else "d.m.Y H:i")


def comparison_rows(context):
    """Only compare known values. The view has already applied booking and mail access checks."""
    seat = context["comparison_seat"]
    recognized = context["recognized"]
    session = seat.session if seat else None
    participant = seat.participant if seat else None
    changes = set()
    if seat:
        changes = {
            label for label, incoming, current in booking_comparisons(recognized, seat)
            if incoming and current and incoming != current
        }
    school = context["school_name"]
    if recognized.get("is_online") and recognized.get("school") != School.ONLINE:
        school = f"Online · {school}" if school else "Online"
        if session and not session.is_online and session.school != School.ONLINE:
            changes.add("Schule")

    fields = [("Teilnehmer", participant and participant.name, recognized.get("participant_name"))]
    if context["address_conflict"] and seat:
        current = participant.email if participant else ""
        incoming = context.get("incoming_address")
        saved = normalize_contact_email(current)
        if saved and incoming and saved != incoming:
            changes.add("E-Mail-Adresse")
        fields.append(("E-Mail-Adresse", current, incoming))
    fields.extend((
        ("Lehrgang", session and session.course.name, recognized.get("course_name")),
        ("Schule", session and session.get_venue_display(), school),
        ("Beginn", _timestamp(session and session.starts_at), _timestamp(recognized.get("starts_at"))),
        ("Ende", _timestamp(session and session.ends_at), _timestamp(recognized.get("ends_at"))),
        ("Buchungsreferenz", seat and seat.external_reference, recognized.get("booking_reference")),
    ))
    return [
        ComparisonRow(label, current or "", incoming or "", label in changes)
        for label, current, incoming in fields if current or incoming
    ]
