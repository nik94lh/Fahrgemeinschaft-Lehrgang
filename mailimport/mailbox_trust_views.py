from uuid import uuid4

from django import forms
from django.conf import settings
from django.contrib.auth import HASH_SESSION_KEY, get_user_model
from django.contrib.auth.hashers import check_password
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_POST

from accounts.access import is_workspace_admin
from accounts.login_throttle import reserve_login_attempt
from accounts.sessions import session_revision_is_current
from accounts.views import administrator_required

from .mailbox_policy import lock_mailbox_policy
from .mailbox_views import TRUST_SAVED_SESSION_KEY, _input_status, render_mailbox
from .models import MailboxConfiguration


class MailboxTrustForm(forms.Form):
    slot = forms.TypedChoiceField(choices=MailboxConfiguration.Slot.choices, coerce=int)
    action = forms.ChoiceField(choices=(("grant", "Freigeben"), ("revoke", "Widerrufen")))
    source = forms.RegexField(r"\A[0-9a-f]{64}\Z", max_length=64)
    revision = forms.UUIDField(required=False)
    acknowledged = forms.BooleanField(required=False)
    password = forms.CharField(max_length=4096, strip=False, widget=forms.PasswordInput)


@sensitive_post_parameters("password")
@sensitive_variables()
@never_cache
@administrator_required
@require_POST
@csrf_protect
def mailbox_trust(request):
    if not settings.HTTPS or not settings.BMS_PRODUCTION or not request.is_secure():
        raise Http404

    retry_after = reserve_login_attempt(
        request, scope="mailimport.import-approval", account_identifier=request.user.get_username(),
    )
    if retry_after is not None:
        response = render_mailbox(request, trust_error="Zu viele Versuche. Warte kurz und versuche es erneut.", status=429)
        response.headers["Retry-After"] = str(retry_after)
        return response

    form = MailboxTrustForm(request.POST)
    if not form.is_valid():
        return render_mailbox(request, trust_error="Prüfe die Angaben und gib dein Passwort für die BMS-Anmeldung ein.", status=400)
    values = form.cleaned_data
    granting = values["action"] == "grant"
    if granting and not values["acknowledged"]:
        return render_mailbox(request, trust_error="Bestätige zuerst die kontrollierte Zustellung beim Mailanbieter.", status=400)

    error = ""
    status = 409
    with transaction.atomic():
        administrator = get_user_model().objects.select_for_update().filter(pk=request.user.pk).first()
        if (
            administrator is None or not is_workspace_admin(administrator)
            or not session_revision_is_current(request, administrator)
            or not constant_time_compare(administrator.get_session_auth_hash(), request.session.get(HASH_SESSION_KEY, ""))
        ):
            raise PermissionDenied
        # Password confirmation authenticates this action without changing the password hash or session.
        if not check_password(values["password"], administrator.password):
            error = "Das Passwort für die BMS-Anmeldung stimmt nicht."
            status = 400
        else:
            slot = MailboxConfiguration.Slot(values["slot"])
            policy = lock_mailbox_policy(slot)
            record = MailboxConfiguration.objects.filter(pk=slot).first()
            current = _input_status(slot, record, policy=policy)
            if (
                values["source"] != current["source_id"] or values["revision"] != policy.revision
                or (granting and (not current["approval_available"] or current["approval_current"]))
                or (not granting and not current["approval_current"])
            ):
                error = "Postfach oder Freigabe wurden inzwischen geändert. Prüfe den angezeigten Stand."
            else:
                policy.approved_source_id = values["source"] if granting else ""
                policy.revision = uuid4()
                policy.save(update_fields=["approved_source_id", "revision"])
    if error:
        return render_mailbox(request, trust_error=error, status=status)
    request.session[TRUST_SAVED_SESSION_KEY] = {"slot": int(slot), "action": values["action"]}
    return redirect(reverse("mailbox", fragment=f"import-approval-{slot.value}"))
