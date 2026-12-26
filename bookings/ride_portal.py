"""Participant-host views for ride inquiries."""

from datetime import timedelta
from functools import wraps
from pathlib import Path

from django import forms
from django.http import FileResponse, HttpResponse
from django.middleware.csrf import rotate_token
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import add_never_cache_headers
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.login_throttle import reserve_login_attempt
from mailimport.email_address import normalize_contact_email

from .models import RideNotice, RideParticipation
from .ride_calendar_export import ride_calendar
from .ride_mail import queue_ride_access_request
from .ride_participation import (
    CONTACT_CHANNELS,
    active_participation,
    portal_overview,
    record_ride_reply,
    redeem_ride_code,
    validate_ride_phone,
)
from .ride_texts import DEFAULT_RIDE_TEXTS, PORTAL_TEXT_KEY, ride_texts


PORTAL_GRANT = "ride_participation_grant"
SESSION_LIFETIME = timedelta(hours=24)
CODE_ERROR = "Dieser Zugangscode ist ungültig, abgelaufen oder bereits verwendet. Fordere bei Bedarf einen neuen Code an."
SESSION_ERROR = "Dieser Zugang ist nicht mehr gültig. Fordere einen neuen Zugangscode an."
THROTTLE_ERROR = "Zu viele Versuche. Warte kurz und gib dann deinen Zugangscode ein."
PHONE_CHANNELS = {"whatsapp", "call"}
ACCESS_REQUESTS_PER_MINUTE = 60


class AccessCodeForm(forms.Form):
    code = forms.CharField(
        label="Zugangscode", label_suffix="", max_length=43,
        widget=forms.TextInput(attrs={
            "autocomplete": "one-time-code", "autocapitalize": "none", "spellcheck": "false",
            "aria-describedby": "portal-code-instructions", "placeholder": "XXXX-XXXX-XXXX-XXXX",
        }),
    )


class RequestAccessCodeForm(forms.Form):
    email = forms.EmailField(
        label="E-Mail-Adresse", max_length=254,
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autocapitalize": "none", "spellcheck": "false"}),
    )

    def clean_email(self):
        email = normalize_contact_email(self.cleaned_data["email"])
        if email is None:
            raise forms.ValidationError("Gib eine gültige E-Mail-Adresse ein.")
        return email


class RideReplyForm(forms.Form):
    answer = forms.ChoiceField(
        choices=(("yes", "Ja"), ("no", "Nein")),
        widget=forms.RadioSelect,
    )
    brigade = forms.CharField(label="Feuerwehr (optional)", max_length=120, required=False)
    channels = forms.MultipleChoiceField(
        label="Wie dürfen dich die anderen erreichen?", choices=CONTACT_CHANNELS,
        widget=forms.CheckboxSelectMultiple, required=False,
    )
    phone = forms.CharField(
        label="Telefonnummer mit Vorwahl", max_length=25, required=False,
        widget=forms.TextInput(attrs={"inputmode": "tel", "autocomplete": "off"}),
    )
    consent = forms.BooleanField(
        label="Ich willige ein, dass BMS meinen Namen, meine angegebene Feuerwehr und die gewählten Kontaktdaten mit den zustimmenden Personen dieser Fahrgemeinschaft teilt.",
        required=False,
    )

    def __init__(self, *args, is_test=True, reply_question=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.is_test = is_test
        self.fields["answer"].label = reply_question or DEFAULT_RIDE_TEXTS[PORTAL_TEXT_KEY]["reply_question"]
        if is_test:
            self.fields["phone"].label = "Testtelefon"
            self.fields["phone"].help_text = "Zum Beispiel 000 000 001."

    def clean(self):
        values = super().clean()
        if values.get("answer") != "yes":
            return values
        channels = values.get("channels", ())
        if "channels" in values and not channels:
            self.add_error("channels", "Wähle mindestens einen Kontaktkanal.")
        if "phone" in values:
            if PHONE_CHANNELS.intersection(channels):
                try:
                    validate_ride_phone(values["phone"], is_test=self.is_test)
                except ValueError as error:
                    self.add_error("phone", str(error))
            else:
                values["phone"] = ""
        if not values.get("consent"):
            self.add_error("consent", "Stimme der Weitergabe zu, um mit Ja zu antworten.")
        return values


def _private_response(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        add_never_cache_headers(response)
        response.headers["Referrer-Policy"] = "no-referrer"
        if response.headers.get("Content-Type", "").startswith("text/html"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; img-src data:; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; "
                "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
            )
        return response

    return wrapped


def _grant(request):
    grant = request.session.get(PORTAL_GRANT)
    return (grant["participation_id"], grant["token_digest"]) if grant else (None, None)


def latest_contact_note(participation):
    if participation.answer != RideParticipation.Answer.YES or not participation.consented_at:
        return ""
    # A later release or consent supersedes an older withdrawal.
    kind = participation.notices.filter(
        created_at__gte=participation.consented_at,
        kind__in=(RideNotice.Kind.CONTACTS, RideNotice.Kind.NEW_PEER, RideNotice.Kind.WITHDRAWAL),
    ).order_by("-created_at", "-pk").values_list("kind", flat=True).first()
    if kind == RideNotice.Kind.WITHDRAWAL:
        return "Eine Zusage wurde nachträglich zurückgezogen."
    return ""


def _portal_scope(request):
    # An open tab is bound to the session that rendered it, even when another tab redeems a new link.
    return salted_hmac("bookings.ride_portal.live", request.session.session_key, algorithm="sha256").hexdigest()


def _overview_context(participation):
    possible_peer_count, contacts = portal_overview(participation)
    return {
        "participation": participation,
        "possible_peer_count": possible_peer_count,
        "contacts": contacts,
        "contact_note": latest_contact_note(participation),
        "calendar_available": not participation.case.is_test,
    }


@sensitive_variables()
def _render_portal(
    request, *, participation=None, form=None, access_error="", session_ended=False,
    status=200, text=None, code_request_form=None,
):
    if text is None:
        text = ride_texts(PORTAL_TEXT_KEY)
    access_step = request.GET.get("zugang") if request.method in {"GET", "HEAD"} else None
    if code_request_form is not None:
        access_step = "anfordern"
    context = {
        "code_form": AccessCodeForm(), "access_error": access_error,
        "session_ended": session_ended, "portal_text": text,
        "code_request_form": code_request_form if code_request_form is not None else RequestAccessCodeForm(),
        "access_step": access_step,
    }
    if participation is not None:
        if form is None:
            form = RideReplyForm(is_test=participation.case.is_test, reply_question=text["reply_question"], initial={
                "answer": participation.answer if participation.answer != "pending" else "",
                "brigade": participation.brigade,
                "channels": participation.channels,
                "phone": participation.phone,
                "consent": bool(participation.consented_at),
            })
        context.update(_overview_context(participation), reply_form=form, portal_scope=_portal_scope(request))
    return render(request, "ride_portal/page.html", context, status=status)


@sensitive_variables("email", "form")
def _request_access_code(request):
    form = RequestAccessCodeForm(request.POST)
    email = form.cleaned_data["email"] if form.is_valid() else None
    retry_after = reserve_login_attempt(
        request, scope="bookings.ride-access-request", account_identifier=email,
        group_ipv6=True, shared_limit=ACCESS_REQUESTS_PER_MINUTE,
    )
    if email is None:
        return _render_portal(request, code_request_form=form, status=400)
    if retry_after is None:
        queue_ride_access_request(email)
    return redirect(reverse("ride_portal", query={"zugang": "angefordert"}))


@sensitive_variables()
def _calendar_download(request):
    grant = _grant(request)
    participation = active_participation(*grant) if grant[0] is not None else None
    if (
        participation is None or participation.case.is_test
        or not constant_time_compare(request.POST.get("portal_scope", ""), _portal_scope(request))
    ):
        return _render_portal(request, access_error=SESSION_ERROR, status=403)
    day = participation.case.travel_date
    response = HttpResponse(ride_calendar(participation), content_type="text/calendar; charset=utf-8")
    response.headers["Content-Disposition"] = f'attachment; filename="BMS-Lehrgang-{day:%Y-%m-%d}.ics"'
    return response


@sensitive_post_parameters("code", "email", "portal_scope")
@sensitive_variables("form", "participation", "code")
@_private_response
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def ride_portal(request):
    if request.method == "POST":
        action = request.POST.get("action", "code")
        if action == "calendar":
            return _calendar_download(request)
        if action == "logout":
            request.session.flush()
            rotate_token(request)
            return redirect("ride_portal")
        if action == "request-code":
            return _request_access_code(request)
        retry_after = reserve_login_attempt(request, scope="bookings.ride-portal-throttle")
        if retry_after is not None:
            response = _render_portal(request, access_error=THROTTLE_ERROR, status=429)
            response.headers["Retry-After"] = str(retry_after)
            return response
        form = AccessCodeForm(request.POST)
        if action == "code" and form.is_valid():
            code = form.cleaned_data["code"]
            participation = redeem_ride_code(code)
            if participation is not None:
                request.session.flush()
                request.session[PORTAL_GRANT] = {
                    "participation_id": participation.pk, "token_digest": participation.token_digest,
                }
                request.session.set_expiry(min(participation.expires_at, timezone.now() + SESSION_LIFETIME))
                rotate_token(request)
                return redirect("ride_portal")
        grant = _grant(request)
        participation = active_participation(*grant) if grant[0] is not None else None
        return _render_portal(request, participation=participation, access_error=CODE_ERROR, status=400)

    grant = _grant(request)
    participation = active_participation(*grant) if grant[0] is not None else None
    session_ended = grant[0] is not None and participation is None
    if session_ended:
        request.session.pop(PORTAL_GRANT, None)
    if request.headers.get("X-BMS-Live") == "1":
        scope = request.headers.get("X-BMS-Portal-View", "")
        if participation is None or not constant_time_compare(scope, _portal_scope(request)):
            return HttpResponse(status=403, content_type="text/plain")
        return render(request, "ride_portal/overview.html", {
            **_overview_context(participation), "portal_text": ride_texts(PORTAL_TEXT_KEY),
        })
    return _render_portal(request, participation=participation, session_ended=session_ended)


@sensitive_post_parameters("phone", "brigade")
@sensitive_variables("participation", "form", "grant", "values")
@_private_response
@require_POST
@csrf_protect
def ride_portal_reply(request):
    grant = _grant(request)
    participation = active_participation(*grant) if grant[0] is not None else None
    if participation is None:
        request.session.pop(PORTAL_GRANT, None)
        return _render_portal(request, access_error=SESSION_ERROR, status=403)

    text = ride_texts(PORTAL_TEXT_KEY)
    form = RideReplyForm(request.POST, is_test=participation.case.is_test, reply_question=text["reply_question"])
    if form.is_valid():
        try:
            record_ride_reply(*grant, **form.cleaned_data)
        except ValueError as error:
            participation = active_participation(*grant)
            if participation is None:
                request.session.pop(PORTAL_GRANT, None)
                return _render_portal(request, access_error=SESSION_ERROR, status=403)
            form.add_error(None, str(error))
        else:
            return redirect("ride_portal")
    return _render_portal(request, participation=participation, form=form, status=400, text=text)


@_private_response
@require_safe
def ride_portal_script(request):
    script = Path(__file__).with_name("ride_portal.js")
    return FileResponse(script.open("rb"), content_type="text/javascript; charset=utf-8")
