from django import forms
from django.contrib.auth import HASH_SESSION_KEY, get_user_model, login, update_session_auth_hash
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponseBadRequest
from django.middleware.csrf import rotate_token
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .access import home_url, is_workspace_admin
from .login_throttle import reserve_login_attempt
from .mfa import (
    CHALLENGE_SECONDS,
    LOGIN_CHALLENGE,
    MFA_VERIFIED,
    SETUP_CHALLENGE,
    decrypt_secret,
    factor_for,
    new_secret,
    verified_step,
)
from .models import AdminMFA
from .sessions import (
    account_session_revision,
    remember_session_revision,
    revoke_account_sessions,
    session_revision_is_current,
)
from .views import administrator_required


class CodeForm(forms.Form):
    code = forms.RegexField(
        r"\A[0-9]{6}\Z",
        label="Sechsstelliger Code",
        max_length=6,
        min_length=6,
        widget=forms.PasswordInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "autofocus": True}),
        error_messages={"invalid": "Gib den sechsstelligen Code aus deiner Authenticator-App ein."},
    )


class SetupPasswordForm(forms.Form):
    password = forms.CharField(
        label="Aktuelles Passwort", strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


def _current_challenge(request, key, now):
    challenge = request.session.get(key)
    if challenge and now.timestamp() >= challenge["until"]:
        request.session.pop(key, None)
        return None
    return challenge


def _password_proof_is_current(user, challenge):
    return (
        constant_time_compare(user.get_session_auth_hash(), challenge["password_proof"])
        and account_session_revision(user) == challenge["revision"]
    )


def _rate_limited(request, template, context, retry_after):
    response = render(request, template, context | {"retry_after": retry_after}, status=429)
    response.headers["Retry-After"] = str(retry_after)
    return response


@sensitive_post_parameters("code")
@sensitive_variables()
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def account_mfa_challenge(request):
    pending = _current_challenge(request, LOGIN_CHALLENGE, timezone.now())
    if pending is None:
        return redirect("login")

    template = "accounts/mfa_challenge.html"
    if request.method != "POST":
        return render(request, template, {"form": CodeForm()})

    retry_after = reserve_login_attempt(request, scope="accounts.admin-mfa", account_identifier=pending["username"])
    if retry_after is not None:
        return _rate_limited(request, template, {"form": CodeForm()}, retry_after)

    form = CodeForm(request.POST)
    if form.is_valid():
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(pk=pending["user_id"]).first()
            now = timezone.now()
            # A completed challenge rotates the key and deletes its prior server-side session.
            if not request.session.exists(request.session.session_key):
                return redirect("login")
            if (
                user is None or not is_workspace_admin(user) or now.timestamp() >= pending["until"]
                or not _password_proof_is_current(user, pending)
            ):
                request.session.pop(LOGIN_CHALLENGE, None)
                return redirect("login")
            factor = factor_for(user)
            if factor is None or not factor.secret_encrypted:
                request.session.pop(LOGIN_CHALLENGE, None)
                return redirect("login")
            step = verified_step(factor.secret_encrypted, form.cleaned_data["code"], now, last_step=factor.last_step)
            if step is not None:
                factor.last_step = step
                factor.save(update_fields=["last_step"])
                request.session.pop(LOGIN_CHALLENGE)
                login(request, user, backend=pending["backend"])
                request.session[MFA_VERIFIED] = True
                remember_session_revision(request, user)
                target = pending["next"]
                if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
                    return redirect(target)
                return redirect(home_url(user))
        form.add_error("code", "Der Code ist ungültig oder wurde bereits verwendet. Warte auf den nächsten Code.")
    return render(request, template, {"form": form}, status=400)


@sensitive_post_parameters("password", "code")
@sensitive_variables()
@never_cache
@administrator_required
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def account_mfa_setup(request):
    template = "accounts/mfa_setup.html"
    context = {
        "section": "account", "password_form": SetupPasswordForm(), "code_form": CodeForm(), "secret": None,
    }
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if (
            not is_workspace_admin(user)
            or not session_revision_is_current(request, user)
            or not constant_time_compare(user.get_session_auth_hash(), request.session.get(HASH_SESSION_KEY, ""))
        ):
            raise PermissionDenied

        factor = factor_for(user)
        if factor is not None and factor.secret_encrypted:
            return render(request, template, context | {"enabled": True})

        now = timezone.now()
        pending = _current_challenge(request, SETUP_CHALLENGE, now)
        if pending and not _password_proof_is_current(user, pending):
            request.session.pop(SETUP_CHALLENGE, None)
            pending = None
        if pending:
            context["secret"] = decrypt_secret(pending["encrypted"])

        if request.method != "POST":
            return render(request, template, context)
        retry_after = reserve_login_attempt(request, scope="accounts.admin-mfa-setup", account_identifier=user.get_username())
        if retry_after is not None:
            return _rate_limited(request, template, context, retry_after)

        action = request.POST.get("action")
        if action == "start":
            form = SetupPasswordForm(request.POST)
            if not (form.is_valid() and user.check_password(form.cleaned_data["password"])):
                form.add_error("password", "Das aktuelle Passwort stimmt nicht.")
                return render(request, template, context | {"password_form": form}, status=400)
            update_session_auth_hash(request, user)
            rotate_token(request)
            encrypted = new_secret()
            request.session[SETUP_CHALLENGE] = {
                "encrypted": encrypted,
                "password_proof": user.get_session_auth_hash(),
                "revision": account_session_revision(user),
                "until": timezone.now().timestamp() + CHALLENGE_SECONDS,
            }
            return render(request, template, context | {"secret": decrypt_secret(encrypted)})
        if action != "confirm":
            return HttpResponseBadRequest("Unbekannter Einrichtungsschritt.")
        if pending is None or context["secret"] is None:
            return redirect("account_mfa_setup")

        form = CodeForm(request.POST)
        if form.is_valid():
            step = verified_step(pending["encrypted"], form.cleaned_data["code"], now)
            if step is not None:
                AdminMFA.objects.update_or_create(
                    user=user, defaults={"secret_encrypted": pending["encrypted"], "last_step": step},
                )
                request.session.pop(SETUP_CHALLENGE, None)
                revoke_account_sessions(user)
                remember_session_revision(request, user)
                update_session_auth_hash(request, user)
                rotate_token(request)
                request.session[MFA_VERIFIED] = True
                return redirect("account_mfa_setup")
            form.add_error("code", "Der Code stimmt nicht. Prüfe die Uhrzeit auf deinem Gerät und versuche es erneut.")
        return render(request, template, context | {"code_form": form}, status=400)
