from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models.functions import Lower, Trim
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from accounts.access import is_workspace_admin
from bookings.models import RideMailDelivery

from .models import OutboundMailConfiguration
from .outbound import (
    SMTPConnectionError, SMTPDeliveryError, SMTPFailureStage, effective_release_mode, outbound_enabled, outbound_probe_available,
    pilot_ride_recipients, probe_outbound_connection,
)
from .outbound_forms import OUTBOUND_FIELDS, OutboundMailForm, ReleaseMode


_PROBE_ERRORS = {
    SMTPFailureStage.CONFIGURATION: "Speichere zuerst ein vollständiges Versandkonto mit gültigen Zugangsdaten.",
    SMTPFailureStage.DNS: "Der SMTP-Hostname konnte nicht aufgelöst oder bestätigt werden. Prüfe den Servernamen.",
    SMTPFailureStage.CONNECTION: "Der SMTP-Server ist von BMS aus nicht erreichbar. Prüfe den Port und die ausgehende Netzwerkverbindung.",
    SMTPFailureStage.TLS: "Der verschlüsselte Verbindungsaufbau ist fehlgeschlagen. Prüfe Port und Verschlüsselung anhand der Angaben deines Mailanbieters.",
    SMTPFailureStage.AUTHENTICATION: "Der SMTP-Server hat die Anmeldung abgelehnt. Prüfe die vollständige Postfachadresse und das Postfachpasswort.",
    SMTPFailureStage.LOGIN: "Die SMTP-Anmeldung konnte nicht abgeschlossen werden. Prüfe, ob dein Mailanbieter SMTP-Anmeldungen für das Postfach erlaubt.",
    "fehlgeschlagen": "SMTP-Verbindung oder Anmeldung fehlgeschlagen. Prüfe Server, Port, TLS-Einstellung und Zugangsdaten.",
}


def _require_outbound_admin(request):
    if not settings.HTTPS or not request.is_secure():
        raise Http404
    if not is_workspace_admin(request.user):
        raise PermissionDenied


@sensitive_post_parameters("password", "pilot_recipient_addresses")
@sensitive_variables()
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def outbound_settings(request):
    _require_outbound_admin(request)

    records = OutboundMailConfiguration.objects.filter(pk=1)
    if request.method == "POST":
        with transaction.atomic():
            record = records.select_for_update().first()
            form = OutboundMailForm(request.POST, configuration=record)
            if form.is_valid():
                fields = (*OUTBOUND_FIELDS, "encrypted_password", "linked_identity")
                OutboundMailConfiguration.objects.update_or_create(
                    pk=1, defaults={name: form.cleaned_data[name] for name in fields},
                )
                return redirect(reverse("outbound_settings", query={"gespeichert": "1"}))
    else:
        record = records.first()
        form = OutboundMailForm(configuration=record)

    probe_result = None
    if request.method == "GET" and request.GET.get("verbindung") in {"ok", "fehlgeschlagen"}:
        probe_result = request.session.pop("outbound_probe_result", None)
    pending = RideMailDelivery.objects.filter(
        status=RideMailDelivery.Status.PENDING, notice__participation__case__is_test=False,
    )
    mode = effective_release_mode(record)
    pilot = pilot_ride_recipients(record) if mode == ReleaseMode.PILOT else None
    return render(request, "mailimport/outbound_settings.html", {
        "section": "outbound_settings",
        "form": form,
        "saved": request.method == "GET" and request.GET.get("gespeichert") == "1",
        "smtp_release_mode": mode,
        "smtp_release_label": mode.label,
        "smtp_enabled": outbound_enabled(),
        "probe_available": outbound_probe_available(),
        "probe_result": probe_result,
        "probe_error": _PROBE_ERRORS.get(probe_result),
        "pending_ride_mail_count": pending.count(),
        "pilot_recipient_count": len(pilot) if pilot is not None else None,
        "pilot_held_count": pending.alias(
            recipient=Lower(Trim("notice__participation__email")),
        ).exclude(recipient__in=pilot).count() if pilot is not None else 0,
        "legacy_pilot_addresses": mode == ReleaseMode.PILOT and not record.release_mode,
    }, status=400 if form.is_bound else 200)


@never_cache
@require_POST
@csrf_protect
def outbound_probe(request):
    _require_outbound_admin(request)
    result = SMTPFailureStage.CONFIGURATION.value
    if outbound_probe_available():
        try:
            probe_outbound_connection()
        except SMTPConnectionError as error:
            result = error.stage.value
        except SMTPDeliveryError:
            result = "fehlgeschlagen"
        else:
            result = "ok"
    request.session["outbound_probe_result"] = result
    return redirect(reverse("outbound_settings", query={"verbindung": "ok" if result == "ok" else "fehlgeschlagen"}))
