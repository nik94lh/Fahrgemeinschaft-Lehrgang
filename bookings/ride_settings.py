from django import forms
from django.conf import settings
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from accounts.access import is_workspace_admin
from accounts.mfa import portal_policy

from .models import DEFAULT_RIDE_LEAD_DAYS, MAX_RIDE_LEAD_DAYS, RideConfiguration


class RideSettingsForm(forms.Form):
    lead_days = forms.IntegerField(
        label="Vermittlungsvorlauf in Kalendertagen",
        min_value=0,
        max_value=MAX_RIDE_LEAD_DAYS,
        help_text="Der Vorlauf zählt ab dem Tag der Hinfahrt zurück. Bei 0 Tagen ist der Vorschlag am Tag der Hinfahrt bereit.",
    )


def get_ride_lead_days() -> int:
    lead_days = RideConfiguration.objects.filter(pk=1).values_list("lead_days", flat=True).first()
    return DEFAULT_RIDE_LEAD_DAYS if lead_days is None else lead_days


def render_workspace_settings(request, *, form=None, legal_form=None, status=200):
    context = {
        "section": "workspace_settings",
        "form": form if form is not None else RideSettingsForm(initial={"lead_days": get_ride_lead_days()}),
        "saved": request.method == "GET" and request.GET.get("gespeichert") == "1",
    }
    if settings.HTTPS and request.is_secure() and is_workspace_admin(request.user):
        from config.legal_pages import legal_editor_context

        context.update(legal_editor_context(legal_form))
        context["admin_mfa_required"] = settings.BMS_ADMIN_MFA_REQUIRED or portal_policy().required
        if request.method == "GET":
            context["legal_result"] = request.GET.get("rechtliches")
    return render(request, "workspace/ride_settings.html", context, status=status)


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def workspace_settings(request):
    if request.method == "POST":
        form = RideSettingsForm(request.POST)
        if form.is_valid():
            RideConfiguration.objects.update_or_create(pk=1, defaults={"lead_days": form.cleaned_data["lead_days"]})
            return redirect(reverse("workspace_settings", query={"gespeichert": "1"}))
        return render_workspace_settings(request, form=form, status=400)
    return render_workspace_settings(request)


@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def rides_settings(request):
    if request.method == "POST":
        return workspace_settings(request)
    return redirect(reverse("workspace_settings", query=request.GET))
