from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from accounts.access import is_workspace_admin
from mailimport import outbound

from .models import (
    DEFAULT_RIDE_LEAD_DAYS, MAX_RIDE_LEAD_DAYS, RideConfiguration,
    RideMailDelivery, RideNotice,
)
from .services import _lock_import


class RideSettingsForm(forms.Form):
    lead_days = forms.IntegerField(
        label="Kalendertage vor der Hinfahrt",
        min_value=0,
        max_value=MAX_RIDE_LEAD_DAYS,
        help_text="Bei 0 Tagen ist der Vorschlag am Tag der Hinfahrt bereit.",
    )


class ReminderForm(forms.Form):
    reminders_enabled = forms.BooleanField(
        label="Erinnerungen aktivieren", required=False, widget=forms.CheckboxInput(attrs={"role": "switch"}),
    )
    reminder_after_days = forms.IntegerField(
        label="Tage nach dem Versand der Einladung", min_value=1, max_value=MAX_RIDE_LEAD_DAYS,
    )


@transaction.atomic
def _save_reminders(*, reminders_enabled, reminder_after_days):
    _lock_import()
    RideConfiguration.objects.update_or_create(pk=1, defaults={
        "reminders_enabled": reminders_enabled, "reminder_after_days": reminder_after_days,
    })
    if not reminders_enabled:
        RideMailDelivery.objects.filter(
            status=RideMailDelivery.Status.PENDING, notice__kind=RideNotice.Kind.REMINDER,
        ).update(status=RideMailDelivery.Status.CANCELLED, finished_at=timezone.now())


def get_ride_lead_days() -> int:
    lead_days = RideConfiguration.objects.filter(pk=1).values_list("lead_days", flat=True).first()
    return DEFAULT_RIDE_LEAD_DAYS if lead_days is None else lead_days


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def workspace_settings(request):
    config = RideConfiguration.objects.filter(pk=1).first() or RideConfiguration()
    reminder_request = request.method == "POST" and request.POST.get("action") == "reminders"
    can_set_reminders = settings.HTTPS and request.is_secure() and is_workspace_admin(request.user)
    if reminder_request and not can_set_reminders:
        raise PermissionDenied
    form = RideSettingsForm(
        request.POST if request.method == "POST" and not reminder_request else None,
        initial={"lead_days": config.lead_days},
    )
    reminders = ReminderForm(
        request.POST if reminder_request else None,
        initial={"reminders_enabled": config.reminders_enabled, "reminder_after_days": config.reminder_after_days},
    )
    if reminder_request and reminders.is_valid():
        _save_reminders(**reminders.cleaned_data)
        return redirect(reverse("workspace_settings", query={"gespeichert": "erinnerungen"}))
    if form.is_bound and form.is_valid():
        RideConfiguration.objects.update_or_create(pk=1, defaults={"lead_days": form.cleaned_data["lead_days"]})
        return redirect(reverse("workspace_settings", query={"gespeichert": "1"}))
    saved = request.GET.get("gespeichert") if request.method == "GET" else ""
    return render(request, "workspace/ride_settings.html", {
        "section": "workspace_settings",
        "form": form,
        "saved": saved == "1",
        "reminders": reminders if can_set_reminders else None,
        "reminders_saved": saved == "erinnerungen",
        "reminders_ready": can_set_reminders and config.automatic_inquiries
        and bool(settings.RIDE_PORTAL_HOST) and outbound.outbound_automation_enabled(),
    }, status=400 if form.is_bound or reminders.is_bound else 200)


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def rides_settings(request):
    if request.method == "POST":
        return workspace_settings(request)
    return redirect(reverse("workspace_settings", query=request.GET))
