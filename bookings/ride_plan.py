"""Read-only selection shared by the preview, inquiry start and final delivery check."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, time

from django.db.models import Exists, OuterRef, Q, Subquery
from django.utils import timezone
from django.utils.crypto import salted_hmac

from mailimport import outbound
from mailimport.email_address import normalize_contact_email
from mailimport.participant_settings import get_functional_addresses

from .booking_state import booking_missing_fields
from .models import BookingStatus, CourseSeat, RideMailDelivery, RideNotice, RideParticipation
from .ride_segments import BERLIN, ride_segments
from .rides_matching import _booking_identity, _has_review, _open_review_exclusions
from .visibility import visible_seats


@dataclass(frozen=True)
class InvitationRow:
    seat: CourseSeat
    ends_at: datetime | None
    reason: str
    available: bool
    reinvitation: bool
    linked: bool
    retry_notice_id: int | None

    @property
    def eligible(self):
        return not self.reason


@dataclass(frozen=True)
class InquiryPlan:
    rows: tuple[InvitationRow, ...]
    fingerprint: str
    blocked_reason: str
    pilot_restricted: bool

    @property
    def recipient_count(self):
        return 0 if self.blocked_reason else sum(row.eligible for row in self.rows)


def _places(case):
    # Also explain exclusions from the exact same school and travel week.
    # Only current case members may actually receive an invitation.
    linked = set(case.seats.values_list("pk", flat=True))
    same_week = Q(
        session__school=case.school, session__is_online=False,
        session__starts_at__lte=datetime.combine(case.travel_date, time.max, BERLIN),
        session__ends_at__gte=datetime.combine(case.return_date, time.min, BERLIN),
    )
    seats = visible_seats().filter(
        Q(pk__in=linked) | same_week, is_test=case.is_test,
    ).select_related("participant", "session__course").order_by("pk")
    for seat in seats:
        if seat.pk in linked or any(
            seg.departure_day == case.travel_date and seg.return_day == case.return_date
            for seg in ride_segments(seat.session)
        ):
            yield seat, seat.pk in linked


def _exclusion(seat, linked, period, now, excluded, counts, reviews):
    if seat.status != BookingStatus.CONFIRMED:
        return seat.get_status_display()
    if not seat.participant_id:
        return "Person fehlt"
    identity = _booking_identity(seat)
    if _has_review(seat, identity[1], reviews):
        return "Klärung offen"
    if counts[identity] > 1:
        return "Doppelte Buchung für denselben Termin"
    missing = booking_missing_fields(seat, functional_addresses=excluded)
    if missing:
        return "Fehlt: " + ", ".join(missing)
    if not period or period.starts_at <= now:
        return "Fahrtzeit oder Buchung passt nicht mehr"
    if not linked:
        return "Noch nicht im aktuellen Abgleich"
    return ""


def unattempted_invitation():
    """Only reuse an invitation if every attempt was cancelled before SMTP."""
    deliveries = RideMailDelivery.objects.filter(notice__participation_id=OuterRef("pk"))
    cancelled = deliveries.filter(
        notice__kind=RideNotice.Kind.INVITATION, status=RideMailDelivery.Status.CANCELLED,
    )
    return (
        Q(answer=RideParticipation.Answer.PENDING)
        & Exists(cancelled) & ~Exists(deliveries.exclude(status=RideMailDelivery.Status.CANCELLED))
    )


def ride_inquiry_plan(case, *, now=None):
    from .ride_participation import _matching_ride_period, _open_ride_case

    now = now or timezone.now()
    rows, snapshot = [], []
    if not case.return_date:
        return InquiryPlan((), "", "Keine gemeinsame Hin- und Rückfahrt.", False)
    places = list(_places(case))
    counts = Counter(_booking_identity(s) for s, _ in places if s.status != BookingStatus.CANCELLED)
    reviews = _open_review_exclusions()
    excluded = set() if case.is_test else set(get_functional_addresses())
    pilot = None if case.is_test else outbound.pilot_ride_recipients()
    invited, retired = {}, set()
    attempts = RideMailDelivery.objects.filter(
        notice__participation_id=OuterRef("pk"), notice__kind=RideNotice.Kind.INVITATION,
    )
    for entry in case.participation_requests.annotate(
        can_retry=unattempted_invitation(), notice_id=Subquery(attempts.values("notice_id")[:1]),
    ).only(
        "participant_id", "seat_id", "answer", "retired_at", "expires_at", "email", "session_id",
    ):
        if entry.retired_at is None:
            invited[entry.participant_id] = entry
        else:
            retired.add((entry.seat_id, entry.participant_id))

    seen = set()
    limited = False
    for seat, linked in places:
        person = seat.participant
        address = normalize_contact_email(person.email) if person else None
        period = _matching_ride_period(seat, case)
        reason = _exclusion(seat, linked, period, now, excluded, counts, reviews)
        prior = invited.get(seat.participant_id)
        retry = None
        if not reason and seat.participant_id in seen:
            reason = "Für diese Fahrt bereits berücksichtigt"
        available = not reason
        if available:
            seen.add(seat.participant_id)
            if pilot is not None and address not in pilot:
                limited = True
                reason = "Adresse im Pilotversand nicht freigegeben"
            if prior:
                valid = (
                    prior.seat_id == seat.pk and prior.session_id == seat.session_id
                    and prior.email == person.email and prior.expires_at > now
                )
                available = valid and prior.answer != RideParticipation.Answer.NO
                if not valid:
                    reason = "Bestehender Zugang nicht mehr gültig"
                elif not available:
                    reason = "Bereits abgesagt"
                elif prior.can_retry and not case.is_test:
                    retry = prior.notice_id
                else:
                    reason = "Bereits eingeladen oder vorgemerkt"
        repeat = (seat.pk, seat.participant_id) in retired and not prior
        rows.append(InvitationRow(seat, period.ends_at if period else None, reason, available, repeat, linked, retry))
        snapshot.append((
            seat.pk, seat.participant_id, person.name if person else "", address, seat.session_id,
            seat.session.course.name, seat.session.school, seat.session.starts_at, seat.session.ends_at,
            seat.status, seat.external_reference, linked, reason, repeat, retry,
            (prior.pk, prior.answer) if prior else None,
        ))
    blocked = ""
    if not _open_ride_case(case) or not case.currently_matches or case.earliest <= now:
        blocked = "Für diesen Vorschlag ist derzeit keine Abfrage möglich."
    elif limited:
        blocked = "Für den Pilotversand müssen alle beteiligten Adressen freigegeben sein."
    elif sum(row.available for row in rows) < 2:
        blocked = "Die Abfrage braucht mindestens zwei passende persönliche E-Mail-Adressen."
    facts = (case.pk, case.travel_date, case.return_date, case.is_test, pilot is not None, blocked, snapshot)
    fingerprint = salted_hmac("bookings.inquiry.plan", repr(facts), algorithm="sha256").hexdigest()
    return InquiryPlan(tuple(rows), fingerprint, blocked, limited)
