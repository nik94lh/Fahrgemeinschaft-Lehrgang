"""Operator views for persisted ride matches."""
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Prefetch, Q, prefetch_related_objects
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.access import can_action, can_edit, is_workspace_admin
from mailimport import outbound
from mailimport.participant_settings import get_functional_addresses

from .booking_search import positive_integer
from .models import RideCase, RideMailDelivery, RideNotice, RideParticipation
from .ride_activity import ride_activity
from .ride_history import completed_ride_cases, ride_history_metrics, ride_history_modes, with_contact_release
from .ride_inquiry_views import get_ride_automation, inquiry_controls_available
from .ride_mail import can_resend_ride_notice
from .ride_participation import (
    _has_access, _open_ride_case, notice_preview, uninvited_participants, visible_ride_participation_condition,
    with_case_membership,
)
from .ride_settings import get_ride_lead_days
from .rides_matching import BERLIN, ride_scope, set_ride_case_status, sync_ride_cases
from .visibility import visible_seat_condition


RIDE_PHASE_CHOICES = {
    "ready": "Bereit zur Vermittlung", "standby": "Standby", "ongoing": "Lehrgang läuft",
    "waiting": "Antworten offen",
}
OPEN_RIDE_OUTCOMES = Q(
    is_test=False, contacts_were_released=True, ride_confirmed_at__isnull=True, ride_not_taken_at__isnull=True,
)
RIDE_METRIC_PERIODS = {"monat": "Monat", "jahr": "Jahr", "gesamt": "Gesamt"}
INQUIRY_MESSAGES = {
    "vorbereitet": "Testabfrage vorbereitet. Die Einladungen stehen als Vorschau bereit.",
    "unveraendert": "Für diesen Vorschlag sind bereits Testeinladungen vorbereitet.",
    "nicht-moeglich": "Die Testabfrage lässt sich für diesen Vorschlag derzeit nicht starten.",
}
LIVE_INQUIRY_MESSAGES = {
    "vorbereitet": "Die Einladungen sind für den Versand vorgemerkt.",
    "unveraendert": "Für die passenden Personen gibt es bereits Einladungen.",
    "nicht-moeglich": "Die Abfrage ist nicht mehr verfügbar. Prüfe, ob die Fahrt noch aktuell und die Automatik ausgeschaltet ist.",
    "erneut-vorgemerkt": "Die Nachricht ist für den erneuten Versand vorgemerkt.",
    "erneut-nicht-moeglich": "Die Nachricht kann derzeit nicht erneut gesendet werden.",
}
INQUIRY_ANSWER_LABELS = {
    RideParticipation.Answer.PENDING: "Einladung vorbereitet",
    RideParticipation.Answer.YES: "Zugesagt",
    RideParticipation.Answer.NO: "Abgesagt",
}


class RideCaseStatusForm(forms.Form):
    status = forms.ChoiceField(label="Bearbeitungsstand", choices=RideCase.Status.choices)
    expected_status = forms.ChoiceField(choices=RideCase.Status.choices, widget=forms.HiddenInput)


def ride_list_filters(params, *, archived=False, include_page=False):
    filters = {"archiv": "1"} if archived else {}
    status = params.get("status", "")
    phase = params.get("phase", "")
    if status in RideCase.Status.values:
        filters["status"] = status
    if not archived and phase in RIDE_PHASE_CHOICES:
        filters["phase"] = phase
    if not archived and params.get("ergebnisse") == "offen":
        filters["ergebnisse"] = "offen"
    metric_period = params.get("zeitraum", "")
    if not archived and metric_period in RIDE_METRIC_PERIODS:
        filters["zeitraum"] = metric_period
    if include_page:
        page = positive_integer(params.get("page"))
        if page and page > 1:
            filters["page"] = page
        history_page = positive_integer(params.get("verlauf_seite"))
        if not archived and history_page and history_page > 1:
            filters["verlauf_seite"] = history_page
    return filters


def _metric_period_filter(period, *, now):
    if period == "gesamt":
        return Q()
    today = timezone.localdate(now, timezone=BERLIN)
    if period == "monat":
        start = today.replace(day=1)
        stop = (start + timedelta(days=32)).replace(day=1)
    else:
        start, stop = date(today.year, 1, 1), date(today.year + 1, 1, 1)
    return Q(travel_date__gte=start, travel_date__lt=stop)


def _ride_window_end(*, now: datetime, lead_days: int) -> date:
    return timezone.localdate(now, timezone=BERLIN) + timedelta(days=lead_days)


def upcoming_rides(now):
    return ride_scope() & Q(
        direction=RideCase.ROUND_TRIP, currently_matches=True, removed_at__isnull=True, earliest__gt=now,
    ) & ~Q(status=RideCase.Status.CLOSED)


def ongoing_rides(now):
    return ride_scope() & Q(
        direction=RideCase.ROUND_TRIP, removed_at__isnull=True, earliest__lte=now, return_latest__gt=now,
    ) & ~Q(status=RideCase.Status.CLOSED)


def ride_phase_filters(*, now: datetime, lead_days: int) -> tuple[Q, dict[str, Q]]:
    """Return shared eligibility and the two phase predicates for the proposal list and dashboard."""
    window_end = _ride_window_end(now=now, lead_days=lead_days)
    eligible = upcoming_rides(now)
    return eligible, {"ready": Q(travel_date__lte=window_end), "standby": Q(travel_date__gt=window_end)}


@dataclass(frozen=True)
class _Mediation:
    state: str
    label: str
    starts_on: date | None = None

    @property
    def can_inspect(self):
        return self.state in {"started", "ready", "standby"}


def _mediation(case: RideCase, *, now: datetime, lead_days: int) -> _Mediation:
    if case.removed_at is not None:
        return _Mediation("removed", "Manuell entfernt")
    if case.status == RideCase.Status.CLOSED:
        return _Mediation("closed", case.get_status_display())
    if case.return_latest is not None and case.return_latest <= now:
        return _Mediation("elapsed", "Zeitraum beendet")
    if now >= case.earliest:
        return _Mediation("started", "Lehrgang läuft")
    if not case.currently_matches:
        return _Mediation("inactive", "Kein aktueller Treffer")
    if case.travel_date > _ride_window_end(now=now, lead_days=lead_days):
        return _Mediation("standby", "Standby", case.travel_date - timedelta(days=lead_days))
    return _Mediation("ready", "Bereit zur Vermittlung")


@dataclass(frozen=True)
class _InquirySummary:
    state: str
    label: str
    total: int
    pending: int
    yes: int
    no: int
    unavailable: int


def _inquiry_participations():
    release_notices = RideNotice.objects.filter(
        participation_id=OuterRef("pk"), kind=RideNotice.Kind.CONTACTS,
    )
    participations = RideParticipation.objects.filter(visible_ride_participation_condition()).select_related(
        "participant", "seat__participant", "seat__session",
    )
    return with_case_membership(participations).annotate(
        had_release=Exists(release_notices),
    )


def _active_inquiry_ids(case, participations, *, now, functional_addresses=None):
    if not participations or not _open_ride_case(case):
        return set()
    excluded = () if case.is_test else functional_addresses
    if excluded is None:
        excluded = get_functional_addresses()
    return {entry.pk for entry in participations if _has_access(entry, now, functional_addresses=excluded)}


def _inquiry_summary(participations, active_ids):
    answers = RideParticipation.Answer
    counts = Counter(entry.answer for entry in participations)
    active = [entry for entry in participations if entry.pk in active_ids]
    pending = sum(entry.answer == answers.PENDING for entry in active)
    consents = sum(entry.answer == answers.YES and entry.consented_at is not None for entry in active)
    released_before = any(entry.had_release for entry in participations)
    if not participations:
        state, label = "not-started", "Noch nicht gestartet"
    elif consents >= 2:
        state, label = "contacts-released", "Kontakte freigegeben"
    elif pending:
        state = "awaiting-replies"
        label = "Kontaktfreigabe beendet, weitere Antworten offen" if released_before else "Antworten ausstehend"
    else:
        state = "no-match"
        label = "Kontaktfreigabe beendet" if released_before else ("Zu wenig Zusagen" if active else "Beendet")
    return _InquirySummary(
        state=state, label=label, total=len(participations), pending=pending, yes=counts[answers.YES],
        no=counts[answers.NO], unavailable=counts[answers.PENDING] - pending,
    )


def outstanding_ride_replies(cases, *, now, functional_addresses):
    """Count eligible replies per ride, without treating uncertain deliveries as sent."""
    sent = RideMailDelivery.objects.filter(
        notice__participation_id=OuterRef("pk"), notice__kind=RideNotice.Kind.INVITATION,
        status=RideMailDelivery.Status.SENT,
    )
    entries = _inquiry_participations().filter(
        Exists(sent), case__in=cases, answer=RideParticipation.Answer.PENDING, expires_at__gt=now,
    ).select_related("case")
    return Counter(
        entry.case_id for entry in entries.iterator()
        if _has_access(entry, now, functional_addresses=functional_addresses)
    )


@never_cache
@require_safe
def rides(request):
    archived = request.GET.get("archiv") == "1"
    params = ride_list_filters(request.GET, archived=archived)
    show_inquiries = not archived and inquiry_controls_available(request)
    if not show_inquiries and params.get("phase") == "waiting":
        del params["phase"]
    selected_status = params.get("status", "")
    selected_phase = params.get("phase", "")
    metric_period = params.get("zeitraum", "gesamt")
    if not archived and selected_status == RideCase.Status.CLOSED:
        return redirect("ride_history")
    now = timezone.now()
    lead_days = get_ride_lead_days() if not archived else None
    active_count = 0
    history_page = None
    history_metrics = None
    history_querystring = ""
    all_outcomes_url = ""
    metric_period_links = []
    clear_filters_url = ""
    functional_addresses = ()
    current_query = params
    participant_count = Count("seats__participant_id", filter=visible_seat_condition("seats__"), distinct=True)
    if archived:
        cases = RideCase.objects.filter(ride_scope()).exclude(direction=RideCase.ROUND_TRIP)
    else:
        eligible, phases = ride_phase_filters(now=now, lead_days=lead_days)
        ongoing = ongoing_rides(now)
        cases = RideCase.objects.filter(eligible | ongoing)
        active_count = cases.count()
        past_cases = completed_ride_cases(now=now)
        metric_scope = Q(is_test=False) & _metric_period_filter(metric_period, now=now)
        functional_addresses = get_functional_addresses()
        history_metrics = ride_history_metrics(past_cases.filter(metric_scope))
        outstanding = outstanding_ride_replies(
            cases.filter(metric_scope), now=now, functional_addresses=functional_addresses,
        )
        history_metrics["outstanding"] = outstanding.total()
        past_cards = with_contact_release(past_cases).annotate(participant_count=participant_count).order_by(
            "-return_latest", "-earliest", "-pk",
        )
        if "ergebnisse" in params:
            past_cards = past_cards.filter(OPEN_RIDE_OUTCOMES)
        history_page = Paginator(past_cards, 4).get_page(request.GET.get("verlauf_seite"))
        if history_page.number > 1:
            current_query = params | {"verlauf_seite": history_page.number}
        if selected_phase == "ongoing":
            cases = cases.filter(ongoing)
        elif selected_phase == "waiting":
            # Changing the statistics period must not change which cards are visible.
            if metric_period != "gesamt":
                outstanding = outstanding_ride_replies(
                    cases.filter(is_test=False), now=now, functional_addresses=functional_addresses,
                )
            cases = cases.filter(pk__in=outstanding.keys())
        elif selected_phase:
            cases = cases.filter(eligible, phases[selected_phase])
    if selected_status:
        cases = cases.filter(status=selected_status)
    manual_inquiries = (
        not archived and request.is_secure() and can_action(request.user, "start_ride_inquiry")
        and not get_ride_automation()
    )
    may_start_live = manual_inquiries and can_action(request.user, "send_ride_mail")
    live_manual = may_start_live and show_inquiries and outbound.outbound_enabled()
    outbound_settings_url = ""
    if may_start_live and show_inquiries and not live_manual and is_workspace_admin(request.user):
        outbound_settings_url = reverse("outbound_settings")
    if manual_inquiries:
        cases = cases.annotate(has_uninvited=uninvited_participants())
    cases = cases.annotate(participant_count=participant_count).order_by(
        "-currently_matches", "travel_date", "earliest", "pk",
    )
    page_obj = Paginator(cases, 25).get_page(request.GET.get("page"))
    page_params = {"page": page_obj.number} if page_obj.number > 1 else {}
    detail_params = current_query | page_params
    if not archived:
        history_querystring = urlencode(params | page_params)
        if "ergebnisse" in params:
            all_outcomes_url = reverse("rides", query={
                key: value for key, value in (params | page_params).items() if key != "ergebnisse"
            }, fragment="vergangene-fahrgemeinschaften")
        metric_period_links = [
            {"label": label, "current": value == metric_period,
             "url": reverse("rides", query=detail_params | {"zeitraum": value})}
            for value, label in RIDE_METRIC_PERIODS.items()
        ]
        clear_filters_url = reverse("rides", query={
            key: value for key, value in current_query.items() if key not in {"status", "phase"}
        })
    ride_cards = []
    if not archived and page_obj:
        if show_inquiries:
            prefetch_related_objects(
                list(page_obj),
                Prefetch("participation_requests", queryset=_inquiry_participations(), to_attr="inquiry_participations"),
            )
        for case in page_obj:
            mediation = _mediation(case, now=now, lead_days=lead_days)
            can_start = mediation.state in {"ready", "standby"}
            inquiry = None
            can_launch = can_start and (case.is_test or live_manual)
            if show_inquiries and (can_launch or case.inquiry_participations):
                active_ids = _active_inquiry_ids(
                    case, case.inquiry_participations, now=now, functional_addresses=functional_addresses,
                )
                inquiry = _inquiry_summary(case.inquiry_participations, active_ids)
            may_start = manual_inquiries if case.is_test else may_start_live
            show_start = may_start and can_start and case.has_uninvited
            blocker = ""
            if show_start and not show_inquiries:
                blocker = "portal"
            elif show_start and not case.is_test and not live_manual:
                blocker = "outbound"
            ride_cards.append({
                "case": case,
                "mediation": mediation,
                "inquiry": inquiry,
                "show_start_inquiry": show_start,
                "inquiry_blocker": blocker,
            })
    return render(request, "workspace/rides.html", {
        "section": "rides",
        "page_obj": page_obj,
        "ride_cards": ride_cards,
        "ride_simulation_available": not settings.BMS_PRODUCTION,
        "outbound_settings_url": outbound_settings_url,
        "active_count": active_count,
        "history_page": history_page,
        "card_filters": detail_params,
        "card_conflict": request.GET.get("ergebnis") == "konflikt",
        "history_metrics": history_metrics,
        "metric_period": metric_period,
        "metric_period_links": metric_period_links,
        "clear_filters_url": clear_filters_url,
        "history_querystring": history_querystring,
        "status_choices": [choice for choice in RideCase.Status.choices if archived or choice[0] != RideCase.Status.CLOSED],
        "selected_status": selected_status,
        "all_outcomes_url": all_outcomes_url,
        "phase_choices": [
            (key, label) for key, label in RIDE_PHASE_CHOICES.items() if show_inquiries or key != "waiting"
        ],
        "selected_phase": selected_phase,
        "archived": archived,
        "querystring": urlencode(current_query),
        "detail_query": urlencode(detail_params),
        "synced": request.GET.get("abgleich") == "1",
        "removed": request.GET.get("entfernt") == "1",
        "restored": request.GET.get("wiederhergestellt") == "1",
    })


@never_cache
@require_POST
@csrf_protect
def rides_sync(request):
    sync_ride_cases()
    params = {"abgleich": "1"} | ride_list_filters(request.POST, include_page=True)
    return redirect(f"{reverse('rides')}?{urlencode(params)}")


def _status_form(case):
    return RideCaseStatusForm(initial={"status": case.status, "expected_status": case.status})


@sensitive_variables("rows", "previews")
def _inquiry_rows(participations, active_ids, *, is_test, can_send, now):
    rows = []
    for participation in participations:
        previews, messages = [], []
        for notice in participation.notices.all():
            message = {"id": notice.pk, "kind": notice.kind, "label": notice.get_kind_display()}
            if is_test:
                previews.append(message | notice_preview(notice))
            else:
                delivery = next(iter(notice.deliveries.all()), None)
                messages.append(message | {
                    "delivery": delivery,
                    "can_resend": can_send and participation.pk in active_ids and can_resend_ride_notice(notice, now=now),
                })
        rows.append({
            "participant_name": participation.participant.name,
            "answer": participation.answer,
            "answer_label": "Antwort offen" if not is_test and participation.answer == RideParticipation.Answer.PENDING
            else INQUIRY_ANSWER_LABELS[participation.answer],
            "access_active": participation.pk in active_ids,
            "answered_at": participation.answered_at,
            "previews": previews,
            "messages": messages,
        })
    return rows


@sensitive_variables("inquiry_rows", "participations")
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def ride_detail(request, case_id):
    case = get_object_or_404(RideCase, ride_scope(), pk=case_id)
    round_trip = case.direction == RideCase.ROUND_TRIP
    list_filters = ride_list_filters(request.GET, archived=not round_trip, include_page=True)
    history_mode = request.GET.get("verlauf", "")
    if round_trip and case.removed_at is not None:
        history_mode = "entfernt"
    history_url = ""
    if round_trip and history_mode in ride_history_modes():
        list_filters = {"verlauf": history_mode} | ({"page": list_filters["page"]} if "page" in list_filters else {})
        history_url = reverse("ride_history", query=list_filters)
    status = 200
    conflict = ""
    if request.method == "POST":
        form = RideCaseStatusForm(request.POST)
        status = 400
        if form.is_valid():
            try:
                set_ride_case_status(
                    case.pk, form.cleaned_data["status"], expected_status=form.cleaned_data["expected_status"],
                )
            except ValueError as error:
                case.refresh_from_db()
                form = _status_form(case)
                conflict = str(error)
                status = 409
            else:
                params = {"gespeichert": "1"} | list_filters
                return redirect(f"{reverse('ride_detail', args=[case.pk])}?{urlencode(params)}")
    else:
        form = _status_form(case)

    seats = case.seats.filter(visible_seat_condition()).select_related("participant", "session__course").order_by(
        "participant__name", "pk",
    )
    show_inquiries = round_trip and inquiry_controls_available(request) and (
        can_action(request.user, "start_ride_inquiry") if case.is_test else can_edit(request.user, "rides")
    )
    now = timezone.now()
    participations = []
    if show_inquiries:
        related_notices = "notices" if case.is_test else "notices__deliveries"
        participations = list(_inquiry_participations().filter(case=case).select_related("case", "session__course")
                              .prefetch_related(related_notices).order_by("pk"))
    active_ids = _active_inquiry_ids(case, participations, now=now)
    inquiry_rows = _inquiry_rows(
        participations, active_ids, is_test=case.is_test, can_send=can_action(request.user, "send_ride_mail"), now=now,
    )
    mediation = _mediation(case, now=now, lead_days=get_ride_lead_days()) if round_trip else None
    show_replies = show_inquiries or (
        mediation and mediation.can_inspect and inquiry_controls_available(request)
        and can_action(request.user, "inspect_rides")
    )
    live_mail = show_inquiries and not case.is_test and outbound.outbound_enabled()
    show_preview = (
        live_mail and mediation.state in {"ready", "standby"}
        and can_action(request.user, "start_ride_inquiry") and can_action(request.user, "send_ride_mail")
        and not get_ride_automation() and RideCase.objects.filter(uninvited_participants(), pk=case.pk).exists()
    )
    inquiry_result = request.GET.get("testabfrage" if case.is_test else "abfrage") if show_inquiries else None
    inquiry_messages = INQUIRY_MESSAGES if case.is_test else LIVE_INQUIRY_MESSAGES
    return render(request, "workspace/ride_detail.html", {
        "section": "rides",
        "case": case,
        "round_trip": round_trip,
        "list_query": urlencode(list_filters),
        "history_url": history_url,
        "history_mode": history_mode if history_url else "",
        "history_page": list_filters.get("page", "") if history_url else "",
        "mediation": mediation,
        "activity": ride_activity(case, show_replies=show_replies) if round_trip else None,
        "seats": seats,
        "form": form,
        "conflict": conflict,
        "saved": request.method == "GET" and request.GET.get("gespeichert") == "1",
        "show_inquiries": show_inquiries and (case.is_test or bool(participations) or live_mail),
        "show_inquiry_preview": show_preview,
        "inquiry_rows": inquiry_rows,
        "inquiry_summary": _inquiry_summary(participations, active_ids) if participations else None,
        "inquiry_message": inquiry_messages.get(inquiry_result),
        "inquiry_failed": inquiry_result in {"nicht-moeglich", "erneut-nicht-moeglich"},
        "can_confirm_ride": round_trip and case.removed_at is None and case.return_latest <= now,
        "action_failed": request.GET.get("aktion") == "nicht-moeglich",
        "restored": request.GET.get("wiederhergestellt") == "1",
        "outcome_saved": request.GET.get("fahrt") == case.ride_outcome,
    }, status=status)
