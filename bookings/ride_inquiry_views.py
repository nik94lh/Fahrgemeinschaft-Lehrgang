"""Workspace entry points for participation inquiries and mail retries."""

from django.conf import settings
from django.core import signing
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST

from accounts.access import can_view, is_workspace_admin
from mailimport import outbound

from .models import RideCase, RideConfiguration, RideNotice
from .ride_mail import invitations_waiting_for_import, queue_ride_resend
from .ride_participation import (
    portal_enabled, set_ride_automation, start_ride_inquiry,
    visible_ride_participation_condition,
)
from .ride_plan import ride_inquiry_plan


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


@sensitive_variables("plan", "confirmation")
def _live_inquiry_preview(request, case_id):
    from .rides import ride_list_filters, upcoming_rides

    if not outbound.outbound_enabled():
        raise Http404
    filters = ride_list_filters(request.GET, include_page=True)
    # Bind confirmation to the account, case and exact recipient plan. The
    # service recomputes that plan under the import lock before any writes.
    signer = signing.TimestampSigner(salt=f"ride-inquiry:{request.user.pk}:{case_id}")
    confirmation = request.POST.get("confirmation")
    if confirmation is not None:
        try:
            fingerprint = signer.unsign(confirmation, max_age=15 * 60)
            prepared = start_ride_inquiry(case_id, automatic=False, expected_fingerprint=fingerprint)
        except (signing.BadSignature, ValueError):
            # An old, changed or invalid preview cannot authorize a different plan.
            pass
        else:
            result = "vorbereitet" if prepared else "unveraendert"
            return redirect(reverse("ride_detail", args=[case_id], query={"abfrage": result, **filters}))

    now = timezone.now()
    case = get_object_or_404(RideCase, pk=case_id, is_test=False)
    if get_ride_automation() or not RideCase.objects.filter(upcoming_rides(now), pk=case.pk).exists():
        return redirect(reverse("ride_detail", args=[case.pk], query={"abfrage": "nicht-moeglich", **filters}))
    plan = ride_inquiry_plan(case, now=now)
    can_confirm = plan.recipient_count > 0
    can_view_bookings = can_view(request.user, "bookings")
    if request.GET.get("von") == "details":
        back_url = reverse("ride_detail", args=[case_id], query=filters)
        filters["von"] = "details"
    else:
        back_url = reverse("rides", query=filters)
    return render(request, "workspace/ride_inquiry_preview.html", {
        "section": "rides",
        "case": case,
        "back_url": back_url,
        "submit_url": reverse("ride_live_inquiry_start", args=[case.pk], query=filters),
        "recipients": [row for row in plan.rows if row.eligible],
        "excluded": [row for row in plan.rows if not row.eligible and (row.linked or can_view_bookings)],
        "blocked_reason": plan.blocked_reason,
        "waiting_for_import": can_confirm and invitations_waiting_for_import(),
        "confirmation": signer.sign(plan.fingerprint) if can_confirm else "",
        "refresh_required": confirmation is not None,
    }, status=409 if confirmation is not None else 200)


@never_cache
@require_POST
@csrf_protect
@sensitive_post_parameters("confirmation")
def ride_inquiry_start(request, case_id, *, is_test=True):
    if (is_test and settings.BMS_PRODUCTION) or not inquiry_controls_available(request) or case_id > (1 << 63) - 1:
        raise Http404
    if not is_test:
        return _live_inquiry_preview(request, case_id)
    get_object_or_404(RideCase, pk=case_id, is_test=True)
    try:
        prepared = start_ride_inquiry(case_id, automatic=False)
    except ValueError:
        result = "nicht-moeglich"
    else:
        result = "vorbereitet" if prepared else "unveraendert"
    return redirect(reverse("ride_detail", args=[case_id], query={"testabfrage": result}))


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
