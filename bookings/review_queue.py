"""One shared work queue for open and postponed mail reviews."""

from datetime import datetime, time, timedelta

from django.db.models import Count, Q
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone

from .booking_search import positive_integer
from .models import EmailEvent
from .visibility import visible_events


NOTICE_KEY = "review_queue_notice"
REVIEW_ORDER = ("-imported_at", "-pk")
LATER = "spaeter"
# Keep the filter legible on phones. Each case still shows the full reason.
REASON_LABELS = {
    EmailEvent.ReviewReason.UNRECOGNIZED_TYPE: "E-Mail-Typ unklar",
    EmailEvent.ReviewReason.UNSUPPORTED_TYPE: "E-Mail-Typ manuell prüfen",
    EmailEvent.ReviewReason.REASSIGNMENT: "Ummeldung",
    EmailEvent.ReviewReason.SCHEDULE_CHANGE: "Terminänderung",
    EmailEvent.ReviewReason.INVALID_REFERENCE: "Referenz unklar",
    EmailEvent.ReviewReason.PARTICIPANT_UNCLEAR: "Name unklar",
    EmailEvent.ReviewReason.COURSE_UNCLEAR: "Lehrgang unklar",
    EmailEvent.ReviewReason.SCHOOL_UNCLEAR: "Schulungsort unklar",
    EmailEvent.ReviewReason.PERIOD_UNCLEAR: "Zeitraum unklar",
    EmailEvent.ReviewReason.REFERENCE_MISMATCH: "Referenz weicht ab",
    EmailEvent.ReviewReason.MULTIPLE_SESSIONS: "Mehrere Termine",
    EmailEvent.ReviewReason.MULTIPLE_SEATS: "Mehrere Buchungen",
    EmailEvent.ReviewReason.MULTIPLE_COURSES: "Mehrere Lehrgänge",
    EmailEvent.ReviewReason.PREVIOUS_PARTICIPANT: "Früherer Teilnehmer",
    EmailEvent.ReviewReason.PREVIOUS_BOOKING_DATA: "Frühere Buchungsdaten",
    EmailEvent.ReviewReason.NO_MATCHING_BOOKING: "Keine passende Buchung",
    EmailEvent.ReviewReason.EVENT_ORDER_UNCLEAR: "Reihenfolge unklar",
    EmailEvent.ReviewReason.PROTECTED_STATUS: "Buchungsstatus prüfen",
    EmailEvent.ReviewReason.PARTICIPANT_EMAIL_CONFLICT: "E-Mail-Konflikt",
    EmailEvent.ReviewReason.PARTICIPANT_IDENTITY_UNCLEAR: "Zuordnung unklar",
}


def queue_params(request, event=None):
    """Only carry known list filters, never the seat search or a submitted return URL."""
    reason = request.POST.get("grund", request.GET.get("grund", ""))
    later = event.review_deferred_at is not None if event else request.GET.get("liste") == LATER
    page = positive_integer(request.POST.get("page", request.GET.get("page")))
    params = {}
    if reason and reason in EmailEvent.ReviewReason.values:
        params["grund"] = reason
    if later:
        params["liste"] = LATER
    if page and page > 1:
        params["page"] = page
    return params


def _filtered_events(params):
    events = visible_events()
    if "grund" in params:
        events = events.filter(review_reason=params["grund"])
    return events


def pending_reviews(params):
    return _filtered_events(params).filter(
        state=EmailEvent.State.NEEDS_REVIEW, review_deferred_at__isnull="liste" not in params,
    ).order_by(*REVIEW_ORDER)


def queue_summary(request, params):
    # The daily total includes all still-open cases, even those postponed on a previous day.
    zone = timezone.get_default_timezone()
    midnight = datetime.combine(timezone.localdate(timezone=zone), time.min, tzinfo=zone)
    closed_today = Q(
        state__in=(EmailEvent.State.REVIEWED, EmailEvent.State.DISMISSED),
        reviewed_at__gte=midnight, reviewed_at__lt=midnight + timedelta(days=1),
    )
    pending = Q(state=EmailEvent.State.NEEDS_REVIEW)
    counts = _filtered_events(params).filter(pending | closed_today).aggregate(
        active=Count("pk", filter=pending & Q(review_deferred_at__isnull=True)),
        later=Count("pk", filter=pending & Q(review_deferred_at__isnull=False)),
        done=Count("pk", filter=closed_today),
    )
    counts["total"] = sum(counts.values())
    counts["deferred"] = "liste" in params
    counts["filtered"] = "grund" in params
    filters = {"grund": params["grund"]} if "grund" in params else {}
    counts["active_url"] = reverse("review", query=filters)
    counts["later_url"] = reverse("review", query={**filters, "liste": LATER})
    if request.method == "GET" and request.headers.get("X-BMS-Live") != "1":
        counts["notice"] = request.session.pop(NOTICE_KEY, "")
    return counts


def after_change(request, event, params, *, notice, advance):
    """Continue in the same list, wrapping once for cases above the current row."""
    request.session[NOTICE_KEY] = notice
    if advance:
        remaining = pending_reviews(params).exclude(pk=event.pk)
        successor = remaining.filter(
            Q(imported_at__lt=event.imported_at) | Q(imported_at=event.imported_at, pk__lt=event.pk)
        ).values_list("pk", flat=True).first()
        if successor is None:
            params = {key: value for key, value in params.items() if key != "page"}
            successor = remaining.values_list("pk", flat=True).first()
        if successor:
            return redirect(reverse("review_detail", args=[successor], query=params))
    return redirect(reverse("review", query=params))
