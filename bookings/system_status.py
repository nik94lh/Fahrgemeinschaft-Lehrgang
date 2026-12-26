"""Read-only workspace status, scoped to the viewer's existing BMS permissions."""

import os
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Exists, OuterRef, Q
from django.http import HttpResponse
from django.shortcuts import render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_safe
from django.views.decorators.vary import vary_on_headers

from accounts.access import can_view, is_workspace_admin
from config.version import BMS_VERSION
from mailimport.imap_sync import ImapSyncError, load_configuration
from mailimport.mailbox_settings import mailbox_source_id
from mailimport.models import MailboxConfiguration, MailboxCursor, OutboundMailConfiguration, WorkerStatus
from mailimport.outbound import effective_release_mode, outbound_enabled

from .models import RideMailDelivery


LABELS = {"error": "Störung", "warning": "System prüfen", "unknown": "Status offen", "ok": "System bereit"}


@dataclass(frozen=True)
class StatusLine:
    title: str
    detail: str
    state: str
    badge: str
    target: str = ""


def _recent_line(title, last_success, cutoff, *, failed=False, disabled=False, target=""):
    detail = (
        timezone.localtime(last_success).strftime("%d.%m.%Y, %H:%M Uhr")
        if last_success else "Noch kein erfolgreicher Lauf"
    )
    if last_success and failed and not disabled:
        detail = f"Letzter Erfolg am {detail}"
    if disabled:
        state, badge = "off", "Aus"
    elif failed:
        state, badge = "error", "Fehlgeschlagen"
    elif not last_success:
        state, badge = "unknown", "Ausstehend"
    elif last_success < cutoff:
        state, badge = "warning", "Überfällig"
    else:
        state, badge = "ok", "Aktuell"
    return StatusLine(title, detail, state, badge, target)


@sensitive_variables()
def _mailbox_lines(worker, cutoff):
    # Reuse the cursor identity rather than binding history to a slot which may change mailbox.
    sources = {
        record.pk: (mailbox_source_id(record.host, record.port, record.username, record.mailbox), record.enabled)
        for record in MailboxConfiguration.objects.defer("encrypted_password")
    }
    slots = MailboxConfiguration.Slot
    if slots.FIRST not in sources and os.environ.get("BMS_IMAP_ENABLED") == "1":
        try:
            config = load_configuration(slots.FIRST)
        except ImapSyncError:
            yield StatusLine(slots.FIRST.label, "Einstellungen prüfen", "error", "Fehler", "mailbox")
        else:
            if config:
                sources[slots.FIRST] = config.source_id, True

    cursors = MailboxCursor.objects.only(
        "source_id", "last_sync_ok", "last_sync_at", "last_success_at", "last_has_more",
    ).in_bulk([source for source, _enabled in sources.values()])
    for slot in slots:
        if slot not in sources:
            continue
        source, enabled = sources[slot]
        cursor = cursors.get(source)
        failed = f"imap:{slot.value}" in worker.issues
        success = None
        if cursor:
            success = cursor.last_success_at
            if cursor.last_sync_ok:
                success = cursor.last_sync_at
                if success and worker.last_cycle_at and success > worker.last_cycle_at:
                    failed = False
            elif cursor.last_sync_ok is False:
                failed = True
        line = _recent_line(slot.label, success, cutoff, failed=failed, disabled=not enabled, target="mailbox")
        if cursor and cursor.last_has_more and line.state == "ok":
            line = StatusLine(line.title, line.detail, "warning", "Rückstand", line.target)
        yield line


def _worker_status(now):
    worker = WorkerStatus.objects.filter(pk=1).first() or WorkerStatus()
    # The worker waits between completed cycles. Allow three intervals and time for slow IMAP responses.
    return worker, now - timedelta(seconds=max(300, worker.interval_seconds * 3))


def mailbox_issue_count(now):
    return sum(row.state in {"warning", "error"} for row in _mailbox_lines(*_worker_status(now)))


def current_deliveries(now):
    # Keep the queue count consistent with the SMTP page. Past failures drop out
    # when the participation expires or a newer delivery replaces the failed one.
    status = RideMailDelivery.Status
    later = RideMailDelivery.objects.filter(notice_id=OuterRef("notice_id"), pk__gt=OuterRef("pk"))
    unresolved = Q(status__in=[status.FAILED, status.UNCERTAIN], notice__participation__expires_at__gt=now)
    return RideMailDelivery.objects.filter(
        ~Exists(later), Q(status=status.PENDING) | unresolved, notice__participation__case__is_test=False,
    )


@sensitive_variables()
def _outbound_line(worker, now):
    status = RideMailDelivery.Status
    counts = current_deliveries(now).aggregate(
        failed=Count("pk", filter=Q(status=status.FAILED)),
        uncertain=Count("pk", filter=Q(status=status.UNCERTAIN)),
        pending=Count("pk", filter=Q(status=status.PENDING)),
    )
    config = OutboundMailConfiguration.objects.filter(pk=1).first()
    mode = effective_release_mode(config)
    badge = mode.label
    state = "off"
    if not config:
        badge = "Nicht eingerichtet"
    elif mode != OutboundMailConfiguration.ReleaseMode.OFF:
        if outbound_enabled(configuration=config):
            state = "ok"
        else:
            state, badge = "error", "Konfiguration prüfen"
    if counts["failed"] or "smtp" in worker.issues:
        state = "error"
    elif state != "error" and (counts["uncertain"] or (counts["pending"] and state == "off")):
        state = "warning"
    details = f'{counts["failed"]} fehlgeschlagen · {counts["uncertain"]} unklar · {counts["pending"]} offen'
    if "smtp" in worker.issues:
        details = f"Warteschlange gestört · {details}"
    return StatusLine("SMTP-Versand", details, state, badge, "outbound_settings")


def _status_lines(user, secure):
    now = timezone.now()
    worker, cutoff = _worker_status(now)
    cycle = _recent_line("Hintergrunddienst", worker.last_cycle_at, cutoff)
    rides = can_view(user, "rides")
    if cycle.state == "ok" and (
        (rides and "inquiries" in worker.issues)
        or (secure and can_view(user, "mail_receipts") and {"contacts", "approval"}.intersection(worker.issues))
    ):
        cycle = StatusLine(cycle.title, cycle.detail, "warning", "Teilweise gestört")
    yield cycle

    if rides:
        yield _recent_line(
            "Abgleich der Fahrgemeinschaften", worker.last_match_at, cutoff, target="rides",
            failed="matching" in worker.issues and (
                not worker.last_match_at or not worker.last_cycle_at or worker.last_match_at <= worker.last_cycle_at
            ),
        )
    if secure and can_view(user, "mailbox"):
        yield from _mailbox_lines(worker, cutoff)
    if secure and is_workspace_admin(user):
        yield _outbound_line(worker, now)


@never_cache
@require_safe
@vary_on_headers("X-BMS-Status")
def workspace_status(request):
    rows = list(_status_lines(request.user, settings.HTTPS and request.is_secure()))
    severity = next(key for key in LABELS if any(row.state == key for row in rows))
    context = {
        "section": "workspace_status", "status_rows": rows, "status_state": severity,
        "status_label": LABELS[severity], "bms_version": BMS_VERSION,
    }
    if request.headers.get("X-BMS-Status") == "1":
        # Skip unrelated page context processors on the periodic header request.
        return HttpResponse(render_to_string("workspace/system_status.html", context))
    return render(request, "workspace/system_status_page.html", context)
