"""Workspace entry points for participation inquiries and mail retries."""

from django.conf import settings
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST

from accounts.access import is_workspace_admin
from mailimport import outbound

from .models import RideCase, RideConfiguration, RideNotice
from .ride_mail import queue_ride_resend
from .ride_participation import (
    RideInquiryPilotRestricted, portal_enabled, set_ride_automation, start_ride_inquiry,
    visible_ride_participation_condition,
)


def get_ride_automation() -> bool:
    return bool(RideConfiguration.objects.filter(pk=1).values_list("automatic_inquiries", flat=True).first())


def inquiry_controls_available(request) -> bool:
    return request.is_secure() and portal_enabled()


def ride_automation_header(request):
    if not is_workspace_admin(request.user) or not inquiry_controls_available(request):
        return {}
    return {"workspace_ride_automation": {"enabled": get_ride_automation()}}


@never_cache
@require_POST
@csrf_protect
def ride_automation(request):
    if not inquiry_controls_available(request):
        raise Http404
    enabled = request.POST.get("enabled")
    if enabled not in {"0", "1"}:
        return HttpResponseBadRequest("Wähle einen gültigen Wert für die Automatik.")
    set_ride_automation(enabled == "1")
    destination = request.POST.get("next", "")
    if (
        destination.startswith("/") and not destination.startswith("//")
        and url_has_allowed_host_and_scheme(destination, allowed_hosts=set())
    ):
        return redirect(destination)
    return redirect("rides")


@never_cache
@require_POST
@csrf_protect
def ride_inquiry_start(request, case_id, *, is_test=True):
    if (is_test and settings.BMS_PRODUCTION) or not inquiry_controls_available(request):
        raise Http404
    get_object_or_404(RideCase, pk=case_id, is_test=is_test)
    if not is_test and not outbound.outbound_enabled():
        raise Http404
    try:
        prepared = start_ride_inquiry(case_id, automatic=False)
    except RideInquiryPilotRestricted:
        result = "pilot-nicht-moeglich"
    except ValueError:
        result = "nicht-moeglich"
    else:
        result = "vorbereitet" if prepared else "unveraendert"
    return redirect(reverse("ride_detail", args=[case_id], query={"testabfrage" if is_test else "abfrage": result}))


@never_cache
@require_POST
@csrf_protect
def ride_notice_resend(request, case_id, notice_id):
    if not inquiry_controls_available(request):
        raise Http404
    get_object_or_404(
        RideNotice, visible_ride_participation_condition("participation__"),
        pk=notice_id, participation__case_id=case_id, participation__case__is_test=False,
    )
    try:
        queue_ride_resend(notice_id)
    except ValueError:
        result = "erneut-nicht-moeglich"
    else:
        result = "erneut-vorgemerkt"
    return redirect(reverse("ride_detail", args=[case_id], query={"abfrage": result}))
