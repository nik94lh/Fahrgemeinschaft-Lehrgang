"""Read-only explanation of the ride proposals for one booking."""

from dataclasses import dataclass
from datetime import date

from django.db.models import OuterRef, Subquery
from django.utils import timezone

from accounts.access import can_action, can_edit, can_view
from mailimport.participant_settings import get_functional_addresses

from .booking_state import booking_missing_fields
from .models import BookingStatus, RideCase, RideMailDelivery, RideNotice, RideParticipation, School
from .ride_inquiry_views import inquiry_controls_available
from .ride_segments import RideSegment, ride_segments
from .ride_settings import get_ride_lead_days
from .rides import _active_inquiry_ids, _inquiry_participations, _inquiry_summary, _mediation
from .rides_matching import _seat_links, booking_matches, ride_scope


@dataclass(frozen=True)
class _Week:
    segment: RideSegment
    label: str
    tone: str = "neutral"
    case_id: int | None = None
    starts_on: date | None = None
    group: str = ""
    reply: str = ""


def _reply(seat, entries, active):
    for entry in entries:
        if (entry.seat_id, entry.session_id, entry.participant_id, entry.email) != (
            seat.pk, seat.session_id, seat.participant_id, seat.participant.email,
        ):
            continue
        if entry.pk not in active:
            return "Zugang beendet"
        if entry.answer == RideParticipation.Answer.YES:
            return "Zugesagt"
        if entry.answer == RideParticipation.Answer.NO:
            return "Abgesagt"
        if entry.delivery and entry.delivery != RideMailDelivery.Status.SENT:
            return RideMailDelivery.Status(entry.delivery).label
        return "Antwort offen" if entry.invitation_issued else "Einladung vorbereitet"
    return "Noch nicht eingeladen"


def _inquiries(request, seat, cases, now, addresses):
    if not cases or not inquiry_controls_available(request):
        return {}
    # Use the same visibility rules as the group cards and the individual replies on the detail page.
    personal = can_action(request.user, "start_ride_inquiry") if seat.is_test else can_edit(request.user, "rides")
    entries = _inquiry_participations().filter(case_id__in=cases).select_related("case").only(
        "email", "expires_at", "answer", "consented_at", "session_id", "participant__email",
        "seat__status", "seat__is_test", "seat__participant__email", "seat__session__starts_at",
        "seat__session__ends_at", "seat__session__school", "seat__session__is_test", "seat__session__is_online",
        "case__is_test", "case__school", "case__travel_date", "case__return_date", "case__currently_matches",
    )
    if personal:
        latest = RideMailDelivery.objects.filter(
            notice__participation_id=OuterRef("pk"), notice__kind=RideNotice.Kind.INVITATION,
        ).order_by("-created_at", "-pk")
        entries = entries.annotate(delivery=Subquery(latest.values("status")[:1]))
    grouped = {pk: [] for pk in cases}
    for entry in entries:
        grouped[entry.case_id].append(entry)
    result = {}
    for pk, group in grouped.items():
        active = _active_inquiry_ids(cases[pk], group, now=now, functional_addresses=addresses)
        summary = _inquiry_summary(group, active)
        answer = _reply(seat, group, active) if group and personal else ""
        result[pk] = (summary, answer)
    return result


def _weeks(request, seat, segments, now, addresses, matches):
    cases = {
        (case.travel_date, case.return_date): case
        for case in RideCase.objects.filter(
            ride_scope(), direction=RideCase.ROUND_TRIP, is_test=seat.is_test, school=seat.session.school,
            travel_date__range=(segments[0].departure_day, segments[-1].departure_day),
        )
    }
    links = _seat_links(cases.values())
    inquiries = _inquiries(request, seat, {
        case.pk: case for case in cases.values()
        if seat.pk in links[case.pk] and case.return_latest > now and not case.removed_at
        and case.status != RideCase.Status.CLOSED
    }, now, addresses)
    lead_days = get_ride_lead_days() if cases else 0
    for segment in segments:
        key = segment.departure_day, segment.return_day
        case = cases.get(key)
        linked = case and seat.pk in links[case.pk]
        if case and case.removed_at and (linked or key in matches):
            yield _Week(segment, "Manuell entfernt", "review", case.pk if linked else None)
        elif linked and case.status == RideCase.Status.CLOSED and not case.ride_outcome_at:
            yield _Week(segment, case.get_status_display(), case_id=case.pk)
        elif segment.starts_at > now and key not in matches:
            yield _Week(segment, "Noch keine zweite passende Buchung")
        elif segment.starts_at > now and (
            not linked or not case.currently_matches or links[case.pk] != matches[key]
        ):
            existing = case.pk if linked and case.currently_matches else None
            yield _Week(segment, "Passende Personen gefunden · Abgleich ausstehend", "review", existing)
        elif not linked:
            yield _Week(segment, "Zeitraum beendet" if now >= segment.ends_at else "Lehrgang läuft")
        else:
            phase = _mediation(case, now=now, lead_days=lead_days)
            inquiry, reply = inquiries.get(case.pk, (None, ""))
            if inquiry and inquiry.total and phase.state in {"ready", "standby"}:
                # A manual invitation can already have started ahead of the scheduled date.
                tone = {"contacts-released": "confirmed", "awaiting-replies": "review"}.get(inquiry.state, "neutral")
                yield _Week(segment, inquiry.label, tone, case.pk, reply=reply)
                continue
            label = case.ride_outcome.label if case.ride_outcome_at else phase.label
            tone = {"standby": "review", "ready": "confirmed"}.get(phase.state, "neutral")
            yield _Week(segment, label, tone, case.pk, phase.starts_on, inquiry.label if inquiry else "", reply)


def booking_mediation(request, seat):
    if not can_view(request.user, "rides"):
        return None
    if seat.session.is_online or seat.session.school == School.ONLINE:
        return {"reason": "Online-Lehrgang · keine Fahrt erforderlich"}

    addresses = set(get_functional_addresses())
    missing = booking_missing_fields(seat, functional_addresses=addresses)
    email_missing = "persönliche E-Mail-Adresse" in missing
    confirmed = seat.status == BookingStatus.CONFIRMED
    summary = {
        "complete": not missing, "email": not email_missing, "confirmed": confirmed,
        "completed": seat.status == BookingStatus.COMPLETED,
    }
    if seat.status == BookingStatus.CANCELLED:
        return summary | {"reason": "Buchung storniert"}
    if missing:
        return summary | {"reason": "Bitte ergänzen · " + ", ".join(missing)}
    if seat.status == BookingStatus.REASSIGNED:
        return summary | {"reason": "Buchung umgemeldet"}
    if not confirmed and seat.status != BookingStatus.COMPLETED:
        reason = "Klärung offen" if seat.status == BookingStatus.NEEDS_REVIEW else "Bestätigung steht aus"
        return summary | {"reason": reason}

    now = timezone.now()
    segments = ride_segments(seat.session)
    matches = {}
    if segments[-1].starts_at > now:
        reason, matches = booking_matches(seat, now=now, functional_addresses=addresses)
        if reason:
            return summary | {"reason": reason}
    return summary | {"weeks": list(_weeks(request, seat, segments, now, addresses, matches))}
