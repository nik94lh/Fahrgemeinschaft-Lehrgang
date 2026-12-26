"""Workspace editor for participation mail and portal text."""

import json
from datetime import datetime
from hashlib import sha256

from django import forms
from django.conf import settings
from django.core.validators import RegexValidator
from django.db import transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .models import RideConfiguration, RideNotice
from .ride_codes import mail_code_lifetime
from .ride_segments import BERLIN
from .ride_texts import DEFAULT_RIDE_TEXTS, PORTAL_TEXT_KEY, render_ride_mail, ride_texts


_TEMPLATE_LABELS = {
    RideNotice.Kind.INVITATION: "Einladung",
    RideNotice.Kind.REMINDER: "Erinnerung",
    RideNotice.Kind.CONTACTS: "Kontaktfreigabe",
    RideNotice.Kind.NEW_PEER: "Weitere Zusage",
    RideNotice.Kind.WITHDRAWAL: "Zusage zurückgezogen",
    RideNotice.Kind.ACCESS: "Neuer Zugangscode",
    PORTAL_TEXT_KEY: "Teilnahmeportal",
}
_PORTAL_FIELDS = {
    "access_hint": "Hinweis beim Zugang",
    "reply_question": "Frage zur Teilnahme",
    "waiting_hint": "Hinweis beim Warten auf weitere Zusagen",
    "contacts_heading": "Überschrift der Kontaktliste",
}


class RideTextForm(forms.Form):
    revision = forms.CharField(max_length=64, widget=forms.HiddenInput)

    def __init__(self, *args, kind, **kwargs):
        super().__init__(*args, **kwargs)
        if kind == PORTAL_TEXT_KEY:
            for name, label in _PORTAL_FIELDS.items():
                self.fields[name] = forms.CharField(label=label, max_length=250)
        else:
            self.fields["subject"] = forms.CharField(
                label="Betreff",
                max_length=150,
                help_text="BMS ergänzt den Schulungsort und den Zeitraum.",
                validators=[RegexValidator(r"\A[^\r\n\x85\u2028\u2029]+\Z", "Der Betreff muss einzeilig sein.")],
            )
            self.fields["body"] = forms.CharField(
                label="Nachrichtentext",
                max_length=5000,
                widget=forms.Textarea(attrs={"rows": 9}),
                help_text="BMS ergänzt Anrede, Lehrgangsdaten, Teilnahmelink und Zugangscode.",
            )


def _revision(text):
    return sha256(json.dumps(text, sort_keys=True).encode()).hexdigest()


@transaction.atomic
def _save_text(kind, text, revision):
    config, _ = RideConfiguration.objects.select_for_update().get_or_create(pk=1)
    if revision != _revision(ride_texts(kind, overrides=config.text_overrides)):
        transaction.set_rollback(True)
        return False
    config.text_overrides[kind] = text
    config.save(update_fields=["text_overrides"])
    return True


@sensitive_post_parameters()
@sensitive_variables()
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def ride_text_editor(request):
    if not settings.HTTPS or not request.is_secure():
        raise Http404
    kind = request.GET.get("vorlage", RideNotice.Kind.INVITATION)
    if kind not in _TEMPLATE_LABELS:
        raise Http404
    saved = ride_texts(kind)
    text = saved
    status = 200
    preview_requested = False
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in {"preview", "save"}:
            return HttpResponseBadRequest("Wähle „Vorschau aktualisieren“ oder „Speichern“.")
        form = RideTextForm(request.POST, kind=kind)
        if not form.is_valid():
            status = 400
        else:
            text = {key: form.cleaned_data[key] for key in DEFAULT_RIDE_TEXTS[kind]}
            if action == "preview":
                preview_requested = True
            else:
                if _save_text(kind, text, form.cleaned_data["revision"]):
                    return redirect(reverse("ride_text_editor", query={"vorlage": kind, "gespeichert": "1"}))
                form.add_error(None, "Dieser Text wurde inzwischen geändert. Kopiere deine Änderungen und lade die Seite neu.")
                status = 409
    else:
        if request.GET.get("standard") == "1":
            text = DEFAULT_RIDE_TEXTS[kind]
        form = RideTextForm(kind=kind, initial=text | {"revision": _revision(saved)})
    portal_preview = []
    mail_preview = None
    if kind == PORTAL_TEXT_KEY:
        portal_preview = [(label, text[key]) for key, label in _PORTAL_FIELDS.items()]
    else:
        mail_preview = render_ride_mail(
            text, name="Alex Beispiel", course="Übungslehrgang", school="SFS Würzburg",
            period="10.05.2027 bis 14.05.2027", portal="https://mitfahren.example.invalid/teilnahme/",
            code="BEISPIEL-CODE",
            code_expires_at=datetime(2027, 5, 7, 9, 15, tzinfo=BERLIN) + mail_code_lifetime(kind),
        )
    return render(request, "workspace/ride_text_editor.html", {
        "section": "ride_text_editor",
        "kind": kind,
        "label": _TEMPLATE_LABELS[kind],
        "form": form,
        "template_links": [
            {"kind": key, "label": label, "url": reverse("ride_text_editor", query={"vorlage": key})}
            for key, label in _TEMPLATE_LABELS.items()
        ],
        "editor_url": reverse("ride_text_editor", query={"vorlage": kind}),
        "standard_url": reverse("ride_text_editor", query={"vorlage": kind, "standard": "1"}),
        "saved": request.method == "GET" and request.GET.get("gespeichert") == "1",
        "mail_preview": mail_preview,
        "portal_preview": portal_preview,
        "preview_requested": preview_requested,
    }, status=status)
