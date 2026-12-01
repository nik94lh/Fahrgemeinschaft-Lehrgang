"""Operator views for the IMAP import journal."""

from datetime import date
from urllib.parse import urlencode

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe

from accounts.access import can_edit, can_view
from bookings.models import EmailEvent, School
from bookings.participant_views import _receipt_address
from bookings.services import ACTIVATION_EVENTS, ACTIVE_STATUSES
from bookings.visibility import visible_event_condition, visible_events

from .contact_replay import ACTIVE_STATES, ContactReplayError, queue_receipt_contact_replay, receipt_can_be_rechecked
from .imap_sync import ImapSyncError, configuration_for_source, load_configuration
from .mail_approval import MAX_MAIL_APPROVALS, MailApprovalError, queue_mail_approvals, receipt_can_be_approved
from .models import ContactReplayJob, MailApproval, MailReceipt, MailboxConfiguration, MailboxCursor


CASE_STATES = (
    EmailEvent.State.NEEDS_REVIEW, EmailEvent.State.REVIEWED, EmailEvent.State.DISMISSED,
)
RECHECK_ERROR_SESSION_KEY = "mail_receipt_recheck_error"
APPROVAL_FEEDBACK_SESSION_KEY = "mail_receipt_approval_feedback"
MAILBOX_FILTER_SLOTS = {str(slot.value): slot for slot in MailboxConfiguration.Slot}


def _recent_receipts(request, *, unverified):
    query = request.GET.get("q", "").strip()[:100]
    mailbox_slot = request.GET.get("postfach", "")
    records = MailReceipt.objects.filter(visible_event_condition("event__")).select_related(
        "manual_approval",
    ).order_by("-observed_at", "-pk")
    filters = {}
    if query:
        filters["q"] = query
        matches = (
            Q(fields__participant_name__icontains=query)
            | Q(fields__course_name__icontains=query)
            | Q(fields__booking_reference__icontains=query)
        )
        if len(query) <= 10 and query.isascii() and query.isdecimal():
            matches |= Q(uid=int(query))
        records = records.filter(matches)
    if slot := MAILBOX_FILTER_SLOTS.get(mailbox_slot):
        filters["postfach"] = mailbox_slot
        records = records.filter(mailbox_slot=slot)
    if unverified:
        filters["herkunft"] = "ungeprueft"
        records = records.filter(outcome=MailReceipt.Outcome.UNVERIFIED)
    return Paginator(records, MAX_MAIL_APPROVALS).get_page(request.GET.get("page")), filters


def _can_approve_receipts(user):
    return settings.BMS_PRODUCTION and can_edit(user, "mail_receipts") and can_edit(user, "bookings")


def _selectable_receipt_ids(page):
    ids = set()
    for receipt in page:
        approval = getattr(receipt, "manual_approval", None)
        if receipt_can_be_approved(receipt) and (approval is None or approval.status == MailApproval.Status.FAILED):
            ids.add(receipt.pk)
    return ids


def _receipt_approval_ids(request, page):
    selected = request.POST.getlist("receipt_ids")
    if request.POST.getlist("confirm_origin") != ["1"]:
        raise MailApprovalError("Bestätige die unabhängige Herkunftsprüfung der ausgewählten Mails.")
    if not 1 <= len(selected) <= MAX_MAIL_APPROVALS:
        raise MailApprovalError(f"Wähle 1 bis {MAX_MAIL_APPROVALS} Mails auf dieser Seite aus.")
    if any(not (value.isascii() and value.isdecimal() and len(value) <= 19) for value in selected):
        raise MailApprovalError("Die Auswahl ist ungültig. Lade die Liste neu und wähle die Mails erneut aus.")
    receipt_ids = [int(value) for value in selected]
    if len(set(receipt_ids)) != len(receipt_ids) or not set(receipt_ids) <= _selectable_receipt_ids(page):
        raise MailApprovalError("Die Auswahl ist ungültig oder veraltet. Wähle die Mails auf dieser Seite erneut aus.")
    return receipt_ids


@never_cache
@require_safe
def mail_receipts(request):
    if not settings.HTTPS or not request.is_secure():
        raise Http404

    mailbox_statuses = _mailbox_statuses()
    archive = request.GET.get("ansicht") == "frueher"
    unverified = not archive and request.GET.get("herkunft") == "ungeprueft"
    if archive:
        records = visible_events().filter(mail_receipts__isnull=True).select_related(
            "seat__participant", "seat__session__course",
        ).order_by("-imported_at", "-pk")
        page = Paginator(records, MAX_MAIL_APPROVALS).get_page(request.GET.get("page"))
        filters = {"ansicht": "frueher"}
    else:
        page, filters = _recent_receipts(request, unverified=unverified)
    approval_mode = unverified and _can_approve_receipts(request.user)
    approval_urls = {}
    if approval_mode:
        page_filters = {**filters, "page": page.number}
        approval_urls = {
            "approve_url": reverse("mail_receipt_approve_batch", query=page_filters),
            "approval_refresh_url": reverse("mail_receipts", query=page_filters),
        }
    return render(request, "mailimport/receipts.html", {
        "section": "mail_receipts",
        "archive": archive,
        "unverified": unverified,
        "mailbox_statuses": mailbox_statuses,
        "mailbox_slot": MAILBOX_FILTER_SLOTS.get(filters.get("postfach")),
        "query": filters.get("q", ""),
        "case_states": CASE_STATES,
        "page_obj": page,
        "querystring": urlencode(filters),
        "approval_mode": approval_mode,
        "selectable_receipt_ids": _selectable_receipt_ids(page) if approval_mode else (),
        "approval_feedback": request.session.pop(APPROVAL_FEEDBACK_SESSION_KEY, {}) if approval_mode else {},
        **approval_urls,
    })


@never_cache
@require_POST
@csrf_protect
def mail_receipt_approve_batch(request):
    if not settings.BMS_PRODUCTION or not settings.HTTPS or not request.is_secure():
        raise Http404
    if not _can_approve_receipts(request.user):
        raise PermissionDenied
    if request.GET.get("herkunft") != "ungeprueft" or request.GET.get("ansicht") == "frueher":
        raise Http404

    page, filters = _recent_receipts(request, unverified=True)
    try:
        count = queue_mail_approvals(_receipt_approval_ids(request, page), user=request.user)
    except MailApprovalError as error:
        feedback = {"error": str(error)}
    else:
        feedback = {"queued": count}
    request.session[APPROVAL_FEEDBACK_SESSION_KEY] = feedback
    return redirect(reverse("mail_receipts", query={**filters, "page": page.number}))


def _mailbox_statuses():
    statuses = []
    sources = {}
    for slot in MailboxConfiguration.Slot:
        source = None
        journal_only = False
        message = "Der automatische Abruf ist deaktiviert."
        try:
            config = load_configuration(slot)
        except ImapSyncError:
            message = "Die Importkonfiguration ist unvollständig oder konnte nicht geladen werden."
        else:
            if config is not None:
                if config.source_id in sources:
                    message = f"Dieses Postfach ist bereits beim {sources[config.source_id].label} aktiv."
                else:
                    source = config.source_id
                    sources[source] = slot
                    journal_only = not config.automatic_import_allowed
                    message = "Für das aktive Importpostfach wurde noch kein Abruf erfasst."
        statuses.append({"slot": slot, "source_id": source, "message": message, "journal_only": journal_only})
    cursors = MailboxCursor.objects.filter(last_sync_at__isnull=False).in_bulk(sources)
    for status in statuses:
        status["cursor"] = cursors.get(status["source_id"])
    return statuses


def _get_mail_receipt(receipt_id):
    receipts = MailReceipt.objects.filter(visible_event_condition("event__"))
    return get_object_or_404(receipts.select_related("event__seat__participant", "manual_approval"), pk=receipt_id)


def _can_recheck(receipt, seat, config):
    return (
        config is not None and config.automatic_import_allowed and receipt.source_id == config.source_id
        and receipt_can_be_rechecked(receipt)
        and receipt.event is not None and receipt.event.state == EmailEvent.State.APPLIED
        and receipt.event.kind in ACTIVATION_EVENTS
        and seat is not None and seat.status in ACTIVE_STATUSES and seat.participant_id is not None
        and not seat.participant.email
        and MailboxCursor.objects.filter(
            source_id=receipt.source_id, uid_validity=receipt.uid_validity, last_uid__gte=receipt.uid,
        ).exists()
    )


def _receipt_recheck_job(receipt):
    active = Q(status__in=ACTIVE_STATES, last_uid__lt=receipt.uid, upper_uid__gte=receipt.uid)
    failed = Q(status=ContactReplayJob.Status.FAILED, last_uid=receipt.uid - 1, upper_uid=receipt.uid)
    if receipt.address_checked_at:
        failed &= Q(created_at__gt=receipt.address_checked_at)
    return ContactReplayJob.objects.filter(
        active | failed, source_id=receipt.source_id, uid_validity=receipt.uid_validity,
    ).order_by("-created_at", "-pk").first()


@never_cache
@require_POST
@csrf_protect
def mail_receipt_recheck(request, receipt_id):
    if not settings.HTTPS or not request.is_secure():
        raise Http404

    receipt = _get_mail_receipt(receipt_id)
    try:
        queue_receipt_contact_replay(receipt)
    except ContactReplayError as error:
        request.session[RECHECK_ERROR_SESSION_KEY] = {"receipt_id": receipt_id, "message": str(error)}
    return redirect("mail_receipt", receipt_id=receipt_id)


@never_cache
@require_safe
def mail_receipt(request, receipt_id):
    if not settings.HTTPS or not request.is_secure():
        raise Http404

    receipt = _get_mail_receipt(receipt_id)
    seat = receipt.event.seat if receipt.event_id else None
    try:
        config = configuration_for_source(receipt.source_id, load=load_configuration)
    except ImapSyncError:
        config = None
    can_recheck = _can_recheck(receipt, seat, config)
    recheck_error = request.session.get(RECHECK_ERROR_SESSION_KEY, {})
    if recheck_error.get("receipt_id") == receipt_id:
        request.session.pop(RECHECK_ERROR_SESSION_KEY)
    else:
        recheck_error = {}
    fields = receipt.fields.copy()
    for field in ("starts_at", "ends_at"):
        if value := fields.get(field):
            fields[field] = parse_datetime(value)
    for field in ("confirmation_deadline", "cancellation_date"):
        if value := fields.get(field):
            fields[field] = date.fromisoformat(value)

    show_booking = bool(
        can_view(request.user, "bookings") and seat
        and receipt.event.state in (EmailEvent.State.APPLIED, EmailEvent.State.REVIEWED)
    )
    show_profile = show_booking and bool(seat.participant_id)
    current_profile_address = seat.participant.email if show_profile else ""
    address_handoff = False
    address_handoff_issue = ""
    if (
        show_profile and not current_profile_address and can_edit(request.user, "bookings")
        and receipt.event.state == EmailEvent.State.APPLIED
        and fields.get("participant_email_candidate") and not fields.get("participant_email")
    ):
        suggestion, issue = _receipt_address(seat, str(receipt.pk))
        address_handoff = suggestion is not None
        if not address_handoff:
            address_handoff_issue = issue or "unavailable"

    return render(request, "mailimport/receipt_detail.html", {
        "section": "mail_receipts",
        "receipt": receipt,
        "fields": fields,
        "school_name": dict(School.choices).get(fields.get("school")),
        "has_review": receipt.event and receipt.event.state in CASE_STATES,
        "show_booking": show_booking,
        "show_profile": show_profile,
        "current_profile_address": current_profile_address,
        "address_handoff": address_handoff,
        "address_handoff_issue": address_handoff_issue,
        "mailbox": config.mailbox if config and config.source_id == receipt.source_id else "",
        "can_recheck": can_recheck,
        "recheck_job": _receipt_recheck_job(receipt) if can_recheck else None,
        "recheck_error": recheck_error.get("message"),
        "can_approve_receipts": _can_approve_receipts(request.user),
    })
