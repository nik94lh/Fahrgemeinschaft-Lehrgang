"""Server-rendered views for the BMS operations workspace."""
from urllib.parse import urlencode

from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from accounts.access import can_view
from mailimport.participant_settings import get_functional_addresses

from .booking_delete_view import BOOKING_DELETED_SESSION_KEY
from .booking_search import booking_filters, booking_id_query, booking_sort, booking_sort_headings, order_bookings
from .booking_state import booking_missing_fields
from .booking_status import booking_status_cards, booking_status_prefetches
from .dashboard import dashboard_tasks
from .models import BookingStatus, EmailEvent, RideCase, School
from .review_actions import _recognized
from .review_queue import REASON_LABELS, pending_reviews, queue_params, queue_summary
from .rides import ride_phase_filters
from .ride_settings import get_ride_lead_days
from .visibility import production_mode, visible_events, visible_seats, visible_sessions


PENDING_BOOKING_STATUSES = (BookingStatus.APPROVED, BookingStatus.AWAITING_CONFIRMATION)


@never_cache
@require_safe
def overview(request):
    now = timezone.now()
    seats = visible_seats().aggregate(
        total=Count("pk"),
        confirmed=Count("pk", filter=Q(status=BookingStatus.CONFIRMED)),
        pending=Count("pk", filter=Q(status__in=PENDING_BOOKING_STATUSES)),
        cancelled=Count("pk", filter=Q(status=BookingStatus.CANCELLED)),
    )
    upcoming_sessions = visible_sessions().filter(starts_at__gte=now).select_related(
        "course",
    ).order_by("starts_at", "pk")[:6]
    ride_overview = None
    if can_view(request.user, "rides"):
        eligible, phases = ride_phase_filters(now=now, lead_days=get_ride_lead_days())
        ride_overview = RideCase.objects.filter(eligible).aggregate(
            ready=Count("pk", filter=phases["ready"]),
            standby=Count("pk", filter=phases["standby"]),
        )
    events = visible_events()
    booking_url = reverse("bookings") if can_view(request.user, "bookings") else ""
    dashboard_metrics = (
        {"label": "Buchungen", "value": seats["total"], "url": booking_url},
        {
            "label": "Bestätigt", "value": seats["confirmed"],
            "url": f"{booking_url}?status=confirmed" if booking_url else "",
        },
        {
            "label": "Bestätigung offen", "value": seats["pending"],
            "url": f"{booking_url}?status=pending" if booking_url else "",
        },
        {
            "label": "Storniert", "value": seats["cancelled"],
            "url": f"{booking_url}?status=cancelled" if booking_url else "",
        },
    )
    return render(request, "workspace/overview.html", {
        "section": "overview",
        "seats": seats,
        "dashboard_tasks": dashboard_tasks(request, now=now),
        "dashboard_metrics": dashboard_metrics,
        "ride_overview": ride_overview,
        "upcoming_sessions": upcoming_sessions,
        "recent_events": events.select_related("seat__session__course", "seat__participant").order_by("-imported_at", "-pk")[:8],
    })


@never_cache
@require_safe
def bookings(request):
    deleted_booking_id = None
    if request.method == "GET" and request.headers.get("X-BMS-Live") != "1":
        deleted_booking_id = request.session.pop(BOOKING_DELETED_SESSION_KEY, None)
    filters = booking_filters(request.GET)
    selected_status = filters.get("status", "")
    selected_school = filters.get("school", "")
    query = filters.get("q", "")
    sort = booking_sort(request.GET)
    sort_params = {"sort": sort} if sort else {}
    seats = visible_seats().select_related("session__course", "participant")
    if selected_status == "pending":
        seats = seats.filter(status__in=PENDING_BOOKING_STATUSES)
    elif selected_status:
        seats = seats.filter(status=selected_status)
    if selected_school == School.ONLINE:
        seats = seats.filter(Q(session__school=School.ONLINE) | Q(session__is_online=True))
    elif selected_school:
        seats = seats.filter(session__school=selected_school)
    if query:
        explicit_id, booking_id = booking_id_query(query)
        if explicit_id:
            seats = seats.filter(pk=booking_id)
        else:
            matches = (
                Q(session__course__name__icontains=query)
                | Q(participant__name__icontains=query)
                | Q(external_reference__icontains=query)
            )
            if booking_id is not None:
                matches |= Q(pk=booking_id)
            seats = seats.filter(matches)
    seats = order_bookings(seats, sort).prefetch_related(*booking_status_prefetches())
    page_obj = Paginator(seats, 25).get_page(request.GET.get("page"))
    detail_params = filters | sort_params
    if page_obj.number > 1:
        detail_params["list_page"] = page_obj.number
    imported = not production_mode() and request.GET.get("importiert") == "1"
    pagination_params = filters | sort_params
    if imported:
        pagination_params["importiert"] = "1"
    functional_addresses = set(get_functional_addresses()) if page_obj else set()
    booking_rows = [
        {
            "seat": seat,
            "status_cards": booking_status_cards(seat),
            "missing_fields": booking_missing_fields(seat, functional_addresses=functional_addresses),
        }
        for seat in page_obj
    ]
    return render(request, "workspace/bookings.html", {
        "section": "bookings",
        "deleted_booking_id": deleted_booking_id,
        "imported": imported,
        "page_obj": page_obj,
        "booking_rows": booking_rows,
        "status_choices": [("pending", "Bestätigung offen"), *BookingStatus.choices],
        "school_choices": School.choices,
        "selected_status": selected_status,
        "selected_school": selected_school,
        "query": query,
        "sort": sort,
        "sort_headings": booking_sort_headings(filters, sort),
        "clear_filters_url": reverse("bookings", query=sort_params),
        "querystring": urlencode(pagination_params),
        "detail_querystring": urlencode(detail_params),
    })


@never_cache
@require_safe
def review(request):
    params = queue_params(request)
    page = params.pop("page", 1)
    page_obj = Paginator(pending_reviews(params), 25).get_page(page)
    detail_params = dict(params)
    if page_obj.number > 1:
        detail_params["page"] = page_obj.number
    cases = []
    for event in page_obj:
        recognized = _recognized(event)
        school = recognized.get("school")
        cases.append({
            "event": event,
            "participant": recognized.get("participant_name"),
            "course": recognized.get("course_name"),
            "school": School(school).label if school else "",
        })
    return render(request, "workspace/review.html", {
        "section": "review",
        "page_obj": page_obj,
        "cases": cases,
        "queue": queue_summary(request, params),
        "reason": params.get("grund", ""),
        "reason_choices": [(key, REASON_LABELS.get(key, label)) for key, label in EmailEvent.ReviewReason.choices if key],
        "querystring": urlencode(params),
        "detail_querystring": urlencode(detail_params),
    })
