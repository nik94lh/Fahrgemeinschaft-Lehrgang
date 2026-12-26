"""Read-only participant perspective on the authenticated workspace host."""

from django.conf import settings
from django.db.models import Max
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.access import is_workspace_admin

from .booking_search import positive_integer
from .models import RideCase, RideParticipation
from .ride_participation import (
    CONTACT_CHANNELS, current_portal_entries, portal_enabled, portal_peers, shared_contact,
    visible_ride_participation_condition,
)
from .ride_portal import latest_contact_note
from .ride_texts import PORTAL_TEXT_KEY, ride_texts
from .rides import ongoing_rides, ride_list_filters, upcoming_rides
from .visibility import visible_seat_condition


_ANSWERS = {
    RideParticipation.Answer.YES: "Zugesagt",
    RideParticipation.Answer.NO: "Abgesagt",
    RideParticipation.Answer.PENDING: "Antwort offen",
}


def _status(entry, previous_invitation):
    if not portal_enabled():
        return "Portal inaktiv"
    if entry is None:
        return "Zugang beendet" if previous_invitation else "Nicht eingeladen"
    if not entry.invitation_issued:
        return "Versand ausstehend"
    return _ANSWERS[entry.answer]


def _last_redemption(entry):
    # A newer message does not invalidate a previous successful redemption.
    latest = entry.notices.aggregate(last=Max("deliveries__access_code_redeemed_at"))["last"]
    return max((stamp for stamp in (entry.legacy_code_redeemed_at, latest) if stamp is not None), default=None)


def _perspective(current, entry, previous_invitation, *, show_contact_details):
    if not portal_enabled():
        return {"inspection_message": "Das Teilnahmeportal ist nicht eingerichtet."}
    if not entry:
        if previous_invitation:
            return {"inspection_message": "Für diese Buchung ist kein Zugang mehr aktiv."}
        return {"inspection_message": "Für diese Buchung wurde noch keine Einladung erstellt."}
    if not entry.invitation_issued:
        return {"inspection_message": "Für diese Buchung ist noch kein Einladungsversand bestätigt."}

    possible_count, peers = portal_peers(current, entry.pk)
    return {
        "possible_peer_count": possible_count,
        "contact_note": latest_contact_note(entry),
        "contacts": [
            shared_contact(peer) if show_contact_details else {
                "name": peer.participant.name,
                "channel_labels": [label for key, label in CONTACT_CHANNELS if key in peer.channels],
            }
            for peer in peers
        ],
    }


@never_cache
@require_safe
def ride_inspection(request, case_id):
    # The workspace middleware checks inspect_rides. Never enter the participant session or mail flow.
    if not settings.HTTPS or not request.is_secure() or case_id > (1 << 63) - 1:
        raise Http404
    now = timezone.now()
    case = get_object_or_404(RideCase, upcoming_rides(now) | ongoing_rides(now), pk=case_id)
    filters = ride_list_filters(request.GET, include_page=True)
    if request.GET.get("von") == "details":
        back_url = reverse("ride_detail", args=[case_id], query=filters)
        filters["von"] = "details"
    else:
        back_url = reverse("rides", query=filters)

    admin = is_workspace_admin(request.user)
    current = current_portal_entries(case, now=now, masked=not admin) if portal_enabled() else {}
    active = {(entry.seat_id, entry.participant_id): entry for entry in current.values()}
    invited = set(case.participation_requests.filter(
        visible_ride_participation_condition(),
    ).values_list("seat_id", "participant_id"))
    seats = case.seats.filter(visible_seat_condition(), participant__isnull=False).order_by(
        "participant__name", "pk",
    ).values_list("pk", "participant_id", "participant__name", "session__course__name")
    people = {}
    seat_entries = {}
    for pk, participant_id, name, course in seats:
        entry = active.get((pk, participant_id))
        seat_entries[pk] = entry
        invited_before = (pk, participant_id) in invited
        people[pk] = {
            "id": pk, "name": name, "course": course,
            "status": _status(entry, invited_before), "invited": invited_before,
            "answer": entry.answer if entry and entry.invitation_issued else "",
            "url": reverse("ride_inspection", args=[case_id], query=filters | {"buchung": pk}),
        }
    if "buchung" in request.GET:
        selection = positive_integer(request.GET["buchung"])
    else:
        selection = next((p["id"] for p in people.values() if p["answer"] == "yes"), next(iter(people), None))
    if selection not in people:
        raise Http404
    selected = people[selection]
    entry = seat_entries[selection]
    perspective = _perspective(current, entry, selected["invited"], show_contact_details=admin)
    if admin and entry is not None:
        perspective["last_code_redemption"] = _last_redemption(entry)

    response = render(request, "workspace/ride_inspection.html", {
        "back_url": back_url,
        "from_details": filters.get("von") == "details",
        "people": list(people.values()),
        "selected": selected,
        "inspection_admin": admin,
        "participation": {
            "answer": selected["answer"],
            "case": {
                "get_school_display": case.get_school_display(),
                "travel_date": case.travel_date, "return_date": case.return_date,
                "departure_time_unknown": case.departure_time_unknown, "return_time_unknown": case.return_time_unknown,
            },
            "seat": {"session": {"course": {"name": selected["course"]}}},
        },
        "portal_text": ride_texts(PORTAL_TEXT_KEY),
        **perspective,
    })
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response
