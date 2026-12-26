"""Small, permission-scoped markers for the weekly trips of visible courses."""

from collections import defaultdict
from datetime import timedelta

from django.db.models import F, Q
from django.utils import timezone

from accounts.access import can_action, can_edit, can_view
from mailimport.participant_settings import get_functional_addresses

from .models import BookingStatus, RideCase, RideParticipation, School
from .ride_inquiry_views import inquiry_controls_available
from .ride_segments import ride_segments
from .rides import _active_inquiry_ids, _inquiry_participations, _inquiry_summary
from .rides_matching import ride_scope
from .visibility import visible_seat_condition


_LABELS = {
    "matched": "Fahrgemeinschaft gefunden",
    "waiting": "Abfrage läuft",
    "unmatched": "Keine Fahrgemeinschaft",
}


def _case_states(case, session_ids, entries, now, addresses):
    # A ride can combine courses. Only a consenting member's course shares a match.
    if case.ride_outcome_at:
        state = "matched" if case.ride_confirmed_at else "unmatched"
        return dict.fromkeys(session_ids, state)
    if case.return_latest <= now:
        # After the return date, use actual releases and respect later withdrawals.
        released = [
            entry for entry in entries if entry.had_release
            and entry.answer == RideParticipation.Answer.YES and entry.consented_at
        ]
        states = {entry.session_id: "unmatched" for entry in entries if entry.invitation_issued}
        if len(released) >= 2:
            states.update({entry.session_id: "matched" for entry in released})
        return states

    active = _active_inquiry_ids(case, entries, now=now, functional_addresses=addresses)
    group = _inquiry_summary(entries, active)
    states = {}
    for entry in entries:
        if entry.pk not in active:
            continue
        if entry.answer == RideParticipation.Answer.YES and entry.consented_at and group.state == "contacts-released":
            states[entry.session_id] = "matched"
        else:
            states.setdefault(entry.session_id, "waiting" if group.pending else "unmatched")
    return states


def _visible_trips(user, session_ids, period, now):
    links = RideCase.objects.filter(
        ride_scope(), visible_seat_condition("seats__"),
        Q(currently_matches=True) | Q(earliest__lte=now),
        direction=RideCase.ROUND_TRIP, removed_at__isnull=True,
        travel_date__lt=period.stop, return_date__gte=period.start,
        seats__session_id__in=session_ids, seats__participant__isnull=False,
        seats__status__in=(BookingStatus.CONFIRMED, BookingStatus.COMPLETED), seats__is_test=F("is_test"),
    ).exclude(status=RideCase.Status.CLOSED, return_latest__gt=now).annotate(
        calendar_session_id=F("seats__session_id"),
    ).order_by("travel_date", "pk").distinct()
    cases, linked = {}, defaultdict(set)
    for case in links:
        cases[case.pk] = case
        linked[case.pk].add(case.calendar_session_id)
    if not cases:
        return

    # Check eligibility across courses. E-mails are used only for validation.
    entries = _inquiry_participations().filter(
        case_id__in=cases, is_case_member=True, seat__session_id=F("session_id"),
        seat__participant_id=F("participant_id"), seat__is_test=F("case__is_test"),
        seat__status__in=(BookingStatus.CONFIRMED, BookingStatus.COMPLETED), seat__session__school=F("case__school"),
    ).select_related("case").only(
        "email", "expires_at", "answer", "consented_at", "session_id", "participant__email",
        "seat__status", "seat__is_test", "seat__participant__email", "seat__session__starts_at",
        "seat__session__ends_at", "seat__session__school", "seat__session__is_test", "seat__session__is_online",
        "case__is_test", "case__school", "case__travel_date", "case__return_date", "case__currently_matches",
    )
    by_case = defaultdict(list)
    for entry in entries:
        by_case[entry.case_id].append(entry)
    addresses = get_functional_addresses()
    for pk, case in cases.items():
        states = _case_states(case, linked[pk], by_case[pk], now, addresses)
        # A course may have just one person. Respect the detail view's reply permissions.
        personal = can_action(user, "start_ride_inquiry") if case.is_test else can_edit(user, "rides")
        if states and not (personal or (case.return_latest > now and can_action(user, "inspect_rides"))):
            group = next(state for state in _LABELS if state in states.values())
            states = dict.fromkeys(linked[pk], group)
        for session_id in linked[pk]:
            if session_id in states:
                yield session_id, case, states[session_id]


def calendar_ride_markers(request, bars, period):
    """Keep the original course bar and position one marker per visible ride week."""
    if not can_view(request.user, "rides") or not inquiry_controls_available(request):
        return []
    visible = {
        bar["session"].pk: bar for bar in bars
        if not bar["session"].is_online and bar["session"].school != School.ONLINE
    }
    if not visible:
        return []
    trips = defaultdict(dict)
    for session_id, case, state in _visible_trips(request.user, visible, period, timezone.now()):
        if case.school == visible[session_id]["session"].school:
            trips[session_id][case.travel_date, case.return_date] = state

    legend = set()
    for session_id, weeks in trips.items():
        bar = visible[session_id]
        session = bar["session"]
        left = period.start + timedelta(days=bar["start_column"] - 1)
        right = period.start + timedelta(days=bar["end_column"] - 2)
        marks = []
        for segment in ride_segments(session):
            start, end = segment.departure_day, segment.return_day
            state = weeks.get((start, end))
            if not state or start > right or end < left:
                continue
            first, last = max(left, start), min(right, end)
            center = (first - left).days + ((last - first).days + 1) / 2
            dates = f"{start:%d.%m.}–{end:%d.%m.}" if start != end else f"{start:%d.%m.}"
            marks.append({
                "state": state, "position": round(100 * center / ((right - left).days + 1)),
                "label": f"{dates} {_LABELS[state]}",
            })
            legend.add(state)
        session.ride_marks = marks
        session.ride_description = " · ".join(mark["label"] for mark in marks)
    return [(state, label) for state, label in _LABELS.items() if state in legend]
