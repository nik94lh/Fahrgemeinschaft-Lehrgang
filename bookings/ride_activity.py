"""Chronological, contact-free projection of recorded ride events."""

from dataclasses import dataclass
from datetime import datetime
from itertools import groupby

from django.db.models import Value

from .models import RideMailDelivery, RideNotice, RideParticipation, RideReplyEvent
from .ride_participation import visible_ride_participation_condition


_LIMIT = 100
_Kind = RideNotice.Kind
_Status = RideMailDelivery.Status
_Answer = RideParticipation.Answer
_PREPARED = {
    "retired": ("Teilnahme nach Stornierung beendet", "Teilnahmen nach Stornierung beendet"),
    _Kind.INVITATION: ("Einladung vorbereitet", "Einladungen vorbereitet"),
    _Kind.REMINDER: ("Erinnerung vorgemerkt", "Erinnerungen vorgemerkt"),
    _Kind.CONTACTS: ("Kontaktfreigabe erteilt", "Kontaktfreigaben erteilt"),
    _Kind.WITHDRAWAL: ("Hinweis auf Widerruf erstellt", "Hinweise auf Widerruf erstellt"),
}
_MAIL = {
    _Kind.INVITATION: ("Einladung", "Einladungen"),
    _Kind.REMINDER: ("Erinnerung", "Erinnerungen"),
    _Kind.CONTACTS: ("Hinweis auf Kontaktfreigabe", "Hinweise auf Kontaktfreigabe"),
    _Kind.NEW_PEER: ("Hinweis auf weitere Zusage", "Hinweise auf weitere Zusagen"),
    _Kind.WITHDRAWAL: ("Hinweis auf Widerruf", "Hinweise auf Widerruf"),
}
_RESULTS = {
    _Status.SENT: " versendet",
    _Status.FAILED: " · Versand fehlgeschlagen",
    _Status.CANCELLED: " · Versand abgebrochen",
    _Status.UNCERTAIN: " · Versandstatus unklar",
}


@dataclass(frozen=True)
class Activity:
    at: datetime
    label: str


def _participation_rows(case):
    # One bounded query even for an inspection-only account. Neither contact data
    # nor access-code notices are part of the projection.
    entries = RideParticipation.objects.filter(visible_ride_participation_condition(include_retired=True), case=case)
    replies = entries.filter(answered_at__isnull=False, answer__in=(_Answer.YES, _Answer.NO)).values_list(
        "answered_at", "answer", Value(""), "pk",
    )
    previous = RideReplyEvent.objects.filter(participation__in=entries).values_list(
        "answered_at", "answer", Value(""), "participation_id",
    )
    notices = RideNotice.objects.filter(participation__in=entries).order_by()
    prepared = notices.filter(kind__in=_PREPARED).values_list(
        "created_at", "kind", Value(""), "participation_id",
    )
    retired = entries.filter(retired_at__isnull=False).values_list("retired_at", Value("retired"), Value(""), "pk")
    rows = replies.union(previous, prepared, retired, all=True)
    if not case.is_test:
        deliveries = RideMailDelivery.objects.filter(
            notice__in=notices, notice__kind__in=_MAIL, status__in=_RESULTS, finished_at__isnull=False,
        ).order_by().values_list("finished_at", "notice__kind", "status", "notice__participation_id")
        rows = rows.union(deliveries, all=True)
    return list(rows.order_by("-answered_at")[:_LIMIT + 1])


def _participation_events(rows):
    previous = {}
    for at, kind, status, entry_id in reversed(rows):
        if status:
            labels = tuple(name + _RESULTS[status] for name in _MAIL[kind])
        elif kind in _PREPARED:
            labels = _PREPARED[kind]
        else:
            if kind == _Answer.YES:
                labels = ("Zusage", "Zusagen")
            elif previous.get(entry_id) == _Answer.YES:
                labels = ("Zusage zurückgezogen", "Zusagen zurückgezogen")
            else:
                labels = ("Absage", "Absagen")
            previous[entry_id] = kind
        yield at, labels


def ride_activity(case, *, show_replies):
    rows = _participation_rows(case) if show_replies else []
    events = list(_participation_events(rows))
    for at, label in (
        (case.created_at, "Fahrgemeinschaft vorgeschlagen"),
        (case.ride_confirmed_at, "Fahrt bestätigt"),
        (case.ride_not_taken_at, "Fahrgemeinschaft nicht zustande gekommen"),
        (case.removed_at, "Vorschlag entfernt"),
    ):
        if at:
            events.append((at, (label, label)))
    events.sort(key=lambda event: event[0], reverse=True)
    timeline = []

    # Collapse adjacent events only. An intervening reply or withdrawal keeps
    # changes in the same minute separate and in their recorded order.
    def minute_and_type(event):
        return event[0].replace(second=0, microsecond=0), event[1]

    for (_, (single, plural)), group in groupby(events[:_LIMIT], key=minute_and_type):
        batch = list(group)
        label = single if len(batch) == 1 else f"{len(batch)} {plural}"
        timeline.append(Activity(batch[0][0], label))
    return {"events": timeline, "limited": len(events) > _LIMIT, "limit": _LIMIT}
