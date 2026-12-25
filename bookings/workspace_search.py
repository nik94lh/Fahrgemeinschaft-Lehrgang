"""Read-only, section-scoped lookup for the workspace header."""

import re
from typing import NamedTuple

from django.db.models import Case, Exists, F, OuterRef, Q, When
from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from django.views.decorators.vary import vary_on_headers

from accounts.access import can_view

from .booking_search import booking_id_query, positive_integer
from .calendar import _calendar_sessions
from .models import RideCase, School
from .rides_matching import ride_scope
from .visibility import visible_participants, visible_seats, visible_sessions


RIDE_ID = re.compile(r"(?:Fahrgemeinschaft(?:svorschlag)?|Fahrt|Vorschlag)\s*(?:-?ID)?\s*[:#]?\s*([0-9]+)", re.I)


class Hit(NamedTuple):
    url: str
    title: str
    detail: str


def _by_period(rows, start, end, now):
    # Ongoing and upcoming first, most recent history next.
    upcoming = Case(When(**{f"{end}__gte": now}, then=F(start)))
    return rows.order_by(upcoming.asc(nulls_last=True), f"-{start}", "pk")


def _session_label(session):
    start = timezone.localtime(session.starts_at)
    return f"{session.get_venue_display()} · {start:%d.%m.%Y, %H:%M} Uhr"


def _booking_hits(seats, now, limit):
    rows = seats.select_related("participant", "session__course").only(
        "participant__name", "session__course__name", "session__school", "session__is_online", "session__starts_at",
    )
    for seat in _by_period(rows, "session__starts_at", "session__ends_at", now)[:limit]:
        name = seat.participant.name if seat.participant else "Ohne Zuordnung"
        yield Hit(
            reverse("booking_detail", args=[seat.pk]), f"Buchungs-ID {seat.pk} · {name}",
            f"{seat.session.course.name} · {_session_label(seat.session)}",
        )


def _people_hits(query, limit):
    rows = visible_participants().filter(Q(name__icontains=query) | Q(email__icontains=query))
    for person in rows.only("name", "email").order_by("name", "pk")[:limit]:
        yield Hit(reverse("people", query={"person": person.pk}), person.name, person.email or "Keine E-Mail-Adresse")


def _course_hits(query, schools, now, limit):
    matches = Q(course__name__icontains=query) | Q(school__in=schools)
    if School.ONLINE in schools:
        matches |= Q(is_online=True)
    rows = _calendar_sessions(visible_sessions().filter(matches)).select_related("course")
    for session in _by_period(rows, "starts_at", "ends_at", now)[:limit]:
        month = timezone.localdate(session.starts_at).strftime("%Y-%m")
        url = reverse("calendar_detail", args=[session.pk], query={"month": month})
        yield Hit(url, session.course.name, _session_label(session))


def _ride_hits(matches, now, limit):
    # Suppressed future proposals stay out of search, just as on the cards.
    rows = RideCase.objects.filter(
        ride_scope(), matches, direction=RideCase.ROUND_TRIP, removed_at__isnull=True,
    ).filter(Q(currently_matches=True) | Q(earliest__lte=now) | Q(status=RideCase.Status.CLOSED))
    for case in _by_period(rows, "earliest", "return_latest", now)[:limit]:
        past = case.status == RideCase.Status.CLOSED or case.return_latest <= now
        history = {"verlauf": "test" if case.is_test else "regulaer"} if past else {}
        period = f"{case.travel_date:%d.%m.%Y}"
        if case.return_date and case.return_date != case.travel_date:
            period += f" – {case.return_date:%d.%m.%Y}"
        yield Hit(
            reverse("ride_detail", args=[case.pk], query=history),
            f"Fahrgemeinschaft {case.pk} · {case.get_school_display()}",
            f"Verlauf · {period}" if past else period,
        )


def _search(user, query, limit):
    now = timezone.now()
    bookings = can_view(user, "bookings")
    rides = can_view(user, "rides")
    explicit, number = booking_id_query(query)
    if query.startswith("#"):
        explicit, number = True, positive_integer(query[1:].strip())
    ride = RIDE_ID.fullmatch(query)
    if ride:
        case_id = positive_integer(ride[1])
        if rides and case_id:
            yield "Fahrgemeinschaften", _ride_hits(Q(pk=case_id), now, limit)
        return
    if explicit or query.isdecimal():
        if number and bookings:
            yield "Buchungen", _booking_hits(visible_seats().filter(pk=number), now, limit)
        if number and rides and not explicit:
            yield "Fahrgemeinschaften", _ride_hits(Q(pk=number), now, limit)
        return

    key = query.casefold()
    schools = [s for s in School if key in s.label.casefold() or key in s.value]
    seat_filter = Q(session__course__name__icontains=query)
    if bookings:
        seat_filter |= Q(participant__name__icontains=query) | Q(participant__email__icontains=query)
        yield "Buchungen", _booking_hits(visible_seats().filter(seat_filter), now, limit)
    if can_view(user, "people"):
        yield "Personen", _people_hits(query, limit)
    if can_view(user, "calendar"):
        yield "Lehrgänge", _course_hits(query, schools, now, limit)
    if rides:
        # Only the booking grant permits using personal seat details as a search key.
        linked = visible_seats().filter(seat_filter, ride_cases=OuterRef("pk"))
        yield "Fahrgemeinschaften", _ride_hits(Q(school__in=schools) | Exists(linked), now, limit)


@never_cache
@require_POST
@csrf_protect
@sensitive_post_parameters("q")
@vary_on_headers("X-BMS-Search")
def workspace_search(request):
    fragment = request.headers.get("X-BMS-Search") == "1"
    raw = request.POST.get("q", "")
    valid = len(raw) <= 100 and "\x00" not in raw
    query = " ".join(raw.split()) if valid else ""
    groups = []
    limit = 4 if fragment else 20
    if not valid:
        note = "Bitte gib einen gültigen Suchbegriff mit höchstens 100 Zeichen ein."
    elif len(query) < 2 and not positive_integer(query):
        note = "Gib mindestens zwei Zeichen oder eine Buchungs-ID ein."
    else:
        for label, results in _search(request.user, query, limit + 1):
            hits = list(results)
            if hits:
                groups.append({"label": label, "hits": hits[:limit], "more": len(hits) > limit})
        note = "" if groups else "Keine Treffer gefunden."
        if any(group["more"] for group in groups):
            note = "Mit der Eingabetaste siehst du mehr Treffer." if fragment else "Grenze deine Suche weiter ein."
    context = {"search_groups": groups, "search_note": note}
    if fragment:
        # Skip unrelated page context processors on typeahead requests.
        return HttpResponse(render_to_string("workspace/search_results.html", context))
    return render(request, "workspace/search_page.html", context | {
        "section": "workspace_search", "search_query": query,
    })
