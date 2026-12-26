"""Small action list for the overview, scoped to the viewer's existing permissions."""

from typing import NamedTuple

from django.conf import settings
from django.db.models import Count, Min, Q
from django.urls import reverse

from accounts.access import can_action, can_view, is_workspace_admin
from mailimport.models import MailApproval, MailReceipt
from mailimport.participant_settings import get_functional_addresses

from .models import EmailEvent, RideCase, RideMailDelivery
from .review_queue import LATER
from .ride_history import completed_ride_cases, with_contact_release
from .ride_inquiry_views import inquiry_controls_available
from .rides import OPEN_RIDE_OUTCOMES, ongoing_rides, outstanding_ride_replies, upcoming_rides
from .system_status import current_deliveries, mailbox_issue_count
from .visibility import visible_event_condition, visible_events


class DashboardTask(NamedTuple):
    count: int
    label: str
    url: str


def _ride_tasks(request, now):
    outcomes = with_contact_release(completed_ride_cases(now=now)).filter(OPEN_RIDE_OUTCOMES).aggregate(
        total=Count("pk"), first=Min("pk"),
    )
    if count := outcomes["total"]:
        url = (
            reverse("ride_detail", args=[outcomes["first"]], fragment="ride-outcome-label")
            if count == 1 else reverse("rides", query={"ergebnisse": "offen"}, fragment="vergangene-fahrgemeinschaften")
        )
        yield DashboardTask(count, "Fahrtergebnis offen" if count == 1 else "Fahrtergebnisse offen", url)

    if inquiry_controls_available(request):
        cases = RideCase.objects.filter(upcoming_rides(now) | ongoing_rides(now), is_test=False)
        replies = outstanding_ride_replies(cases, now=now, functional_addresses=get_functional_addresses())
        if count := replies.total():
            yield DashboardTask(
                count, "Antwort offen" if count == 1 else "Antworten offen", reverse("rides", query={"phase": "waiting"}),
            )


def _delivery_tasks(request, now):
    status = RideMailDelivery.Status
    case = "notice__participation__case_id"
    issues = current_deliveries(now).filter(status__in=(status.FAILED, status.UNCERTAIN)).values("status").annotate(
        total=Count("pk"), rides=Count(case, distinct=True), first=Min(case),
    ).order_by("status")
    for issue in issues:
        label = "Versandfehler"
        if issue["status"] == status.UNCERTAIN:
            label = "Zustellung unklar" if issue["total"] == 1 else "Zustellungen unklar"
        url = (
            reverse("ride_detail", args=[issue["first"]], fragment="ride-inquiries")
            if issue["rides"] == 1 and inquiry_controls_available(request) else reverse("workspace_status")
        )
        yield DashboardTask(issue["total"], label, url)


def dashboard_tasks(request, *, now):
    user = request.user
    secure = settings.HTTPS and request.is_secure()
    tasks = []
    if can_view(user, "review"):
        reviews = visible_events().filter(state=EmailEvent.State.NEEDS_REVIEW).aggregate(
            active=Count("pk", filter=Q(review_deferred_at__isnull=True)),
            deferred=Count("pk", filter=Q(review_deferred_at__isnull=False)),
        )
        if count := reviews["active"]:
            tasks.append(DashboardTask(count, "Klärungsfall" if count == 1 else "Klärungsfälle", reverse("review")))
        if count := reviews["deferred"]:
            tasks.append(DashboardTask(
                count, "Klärung zurückgestellt" if count == 1 else "Klärungen zurückgestellt",
                reverse("review", query={"liste": LATER}),
            ))
    if secure and can_view(user, "mail_receipts"):
        count = MailReceipt.objects.filter(
            visible_event_condition("event__"), outcome=MailReceipt.Outcome.UNVERIFIED,
        ).exclude(manual_approval__status__in=(MailApproval.Status.QUEUED, MailApproval.Status.COMPLETED)).count()
        if count:
            tasks.append(DashboardTask(
                count, "E-Mail ungeprüft" if count == 1 else "E-Mails ungeprüft",
                reverse("mail_receipts", query={"herkunft": "ungeprueft"}),
            ))
    if secure and is_workspace_admin(user):
        tasks.extend(_delivery_tasks(request, now))
    if secure and can_action(user, "view_system_status") and can_view(user, "mailbox"):
        if count := mailbox_issue_count(now):
            tasks.append(DashboardTask(count, "Postfach prüfen" if count == 1 else "Postfächer prüfen", reverse("mailbox")))
    if can_view(user, "rides"):
        tasks.extend(_ride_tasks(request, now))
    return tasks
