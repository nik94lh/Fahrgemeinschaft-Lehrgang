from django import forms
from django.conf import settings
from django.contrib.auth import update_session_auth_hash
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .access import is_workspace_admin
from .login_throttle import reserve_login_attempt
from .mfa import MFA_VERIFIED, decrypt_secret, factor_for, portal_policy
from .mfa_views import SetupPasswordForm
from .models import AdminMFAPolicy
from .sessions import session_revision_is_current
from .views import _lock_current_account, administrator_required


class AdminMFAPolicyForm(SetupPasswordForm):
    required = forms.TypedChoiceField(
        label="Zwei-Faktor-Anmeldung für Administratorkonten",
        choices=(("enabled", "Verpflichtend"), ("disabled", "Freiwillige Einrichtung")),
        coerce=lambda choice: choice == "enabled",
    )
    revision = forms.IntegerField(min_value=0, widget=forms.HiddenInput)
    field_order = ["required", "password", "revision"]


def _admin_has_verified_factor(request, user):
    if not request.session.get(MFA_VERIFIED):
        return False
    factor = factor_for(user)
    return bool(factor and factor.secret_encrypted and decrypt_secret(factor.secret_encrypted))


def _policy_page(request, policy, *, form=None, status=200, retry_after=None):
    server_required = settings.BMS_ADMIN_MFA_REQUIRED
    can_edit = not server_required and _admin_has_verified_factor(request, request.user)
    if can_edit and form is None:
        form = AdminMFAPolicyForm(initial={
            "required": "enabled" if policy.required else "disabled",
            "revision": policy.revision,
        })
    response = render(request, "accounts/mfa_policy.html", {
        "section": "workspace_settings",
        "required": server_required or policy.required,
        "server_required": server_required,
        "form": form,
        "saved": request.method == "GET" and request.GET.get("gespeichert") == "1",
        "stale": status == 409,
        "retry_after": retry_after,
    }, status=status)
    if retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)
    return response


@sensitive_post_parameters("password")
@sensitive_variables()
@never_cache
@administrator_required
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def admin_mfa_policy(request):
    if not (settings.HTTPS and request.is_secure()):
        raise Http404
    if request.method != "POST":
        return _policy_page(request, portal_policy())
    if settings.BMS_ADMIN_MFA_REQUIRED:
        raise PermissionDenied

    retry_after = reserve_login_attempt(
        request, scope="accounts.admin-mfa-policy", account_identifier=request.user.get_username(),
    )
    if retry_after is not None:
        return _policy_page(request, portal_policy(), status=429, retry_after=retry_after)

    form = AdminMFAPolicyForm(request.POST)
    with transaction.atomic():
        user = _lock_current_account(request.user)
        if (
            user is None or not is_workspace_admin(user)
            or not session_revision_is_current(request, user)
            or not _admin_has_verified_factor(request, user)
        ):
            raise PermissionDenied
        if not form.is_valid():
            return _policy_page(request, portal_policy(), form=form, status=400)
        if not user.check_password(form.cleaned_data["password"]):
            form.add_error("password", "Das aktuelle Passwort stimmt nicht.")
            return _policy_page(request, portal_policy(), form=form, status=400)
        if request.user.password != user.password:
            update_session_auth_hash(request, user)

        policy, _ = AdminMFAPolicy.objects.select_for_update().get_or_create(pk=1)
        if form.cleaned_data["revision"] != policy.revision:
            return _policy_page(request, policy, status=409)
        if policy.required != form.cleaned_data["required"]:
            policy.required = form.cleaned_data["required"]
            policy.revision += 1
            policy.save(update_fields=["required", "revision"])

    return redirect(reverse("admin_mfa_policy", query={"gespeichert": "1"}))
