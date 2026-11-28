"""Workspace projections for tagged test data in production mode."""

from django.conf import settings
from django.db.models import Exists, OuterRef, Q

from .models import BookingHistory, CourseSeat, CourseSession, EmailEvent, Participant


def production_mode():
    return getattr(settings, "BMS_PRODUCTION", False)


def visible_seat_condition(prefix=""):
    if production_mode():
        return Q(**{f"{prefix}is_test": False, f"{prefix}session__is_test": False})
    return Q()


def visible_seats():
    return CourseSeat.objects.filter(visible_seat_condition())


def visible_sessions():
    sessions = CourseSession.objects.all()
    return sessions.filter(is_test=False) if production_mode() else sessions


def visible_event_condition(prefix=""):
    if production_mode():
        return ~Q(**{f"{prefix}seat__is_test": True}) & ~Q(**{f"{prefix}seat__session__is_test": True})
    return Q()


def visible_events():
    return EmailEvent.objects.filter(visible_event_condition())


def visible_participants():
    participants = Participant.objects.all()
    if not production_mode():
        return participants

    seats = CourseSeat.objects.filter(participant_id=OuterRef("pk"))
    history = BookingHistory.objects.filter(Q(participant_id=OuterRef("pk")) | Q(previous_participant_id=OuterRef("pk")))
    regular_seat = visible_seat_condition()
    regular_history = visible_seat_condition("seat__")
    # Regular evidence takes precedence, including for older profiles with a reserved address.
    return participants.filter(
        Exists(seats.filter(regular_seat)) | Exists(history.filter(regular_history))
        | (~Q(email__iendswith=".invalid") & ~Exists(seats.exclude(regular_seat)) & ~Exists(history.exclude(regular_history))),
    )
