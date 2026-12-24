import json
import re

from django import forms
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_safe

from accounts.access import is_workspace_admin
from accounts.models import LegalNoticeSettings

from .middleware import is_ride_portal_host


PAGE_TITLES = {"impressum": "Impressum", "datenschutz": "Datenschutzhinweise"}
EDITOR_SECTION = "rechtliche-angaben"
BRACKETED_TEXT = re.compile(r"\[([^\[\]\r\n]+)\]")
EDIT_MARKER = re.compile(r"^(?:todo|platzhalter)\b|\b(?:ergänzen|eintragen|einfügen|ausfüllen)$")
PLACEHOLDER_PROMPTS = {
    "impressum": (
        "Vollständiger Name der verantwortlichen Person oder Organisation",
        "Organisation oder Team und Rechtsform, falls zutreffend",
        "Ladungsfähige Anschrift",
        "E-Mail-Adresse und weiterer direkter Kontakt",
        "Name, Funktion und dienstliche Anschrift der Vertretungsberechtigten, falls zutreffend",
        "Registereintrag, Aufsichtsbehörde und Identifikationsnummern, soweit zutreffend",
    ),
    "datenschutz": (
        "Verantwortliche Stelle und Datenschutzkontakt",
        "Zwecke und Rechtsgrundlagen der Datenverarbeitung",
        "Empfänger der Daten und Speicherdauer",
        "Betroffenenrechte und zuständige Beschwerdestelle",
    ),
}
KNOWN_PLACEHOLDERS = {prompt.casefold() for prompts in PLACEHOLDER_PROMPTS.values() for prompt in prompts}


def _placeholder(field):
    return "\n".join(f"[{prompt}]" for prompt in PLACEHOLDER_PROMPTS[field])


def _contains_placeholder(text):
    for value in BRACKETED_TEXT.findall(text):
        prompt = " ".join(value.split()).casefold()
        if prompt in KNOWN_PLACEHOLDERS or prompt in {"...", "…"} or EDIT_MARKER.search(prompt):
            return True
    return False


class LegalNoticeForm(forms.Form):
    impressum = forms.CharField(
        label="Impressum",
        required=False,
        widget=forms.Textarea(attrs={"rows": 10, "placeholder": _placeholder("impressum")}),
        help_text="Ergänze die Angaben, die auf den Betreiber zutreffen. Die Texte werden als Klartext angezeigt.",
    )
    datenschutz = forms.CharField(
        label="Datenschutzhinweise",
        required=False,
        widget=forms.Textarea(attrs={"rows": 12, "placeholder": _placeholder("datenschutz")}),
        help_text="Beschreibe die Datenverarbeitung im BMS und im Teilnahmeportal.",
    )
    revision = forms.CharField(required=False, max_length=40, widget=forms.HiddenInput)

    def __init__(self, *args, publishing=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.publishing = publishing

    def clean(self):
        texts = super().clean()
        if self.publishing:
            for field in PAGE_TITLES:
                if field not in texts:
                    continue
                if not texts[field]:
                    self.add_error(field, "Gib vor dem Veröffentlichen den vollständigen Text ein.")
                elif _contains_placeholder(texts[field]):
                    self.add_error(field, "Ersetze die Platzhalter vor dem Veröffentlichen.")
        return texts


def _configured_notices():
    try:
        data = json.loads(settings.BMS_LEGAL_NOTICE_JSON)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    notices = {key: data.get(key) for key in PAGE_TITLES}
    if any(not isinstance(text, str) or not text.strip() for text in notices.values()):
        return {}
    return notices


def _published_notices():
    return LegalNoticeSettings.objects.filter(pk=1, published_at__isnull=False)


def legal_links(request):
    return {"legal_links_available": bool(_configured_notices()) or _published_notices().exists()}


@never_cache
@require_safe
def _legal_page(request, key):
    text = _published_notices().values_list(f"published_{key}", flat=True).first()
    if text is None:
        text = _configured_notices().get(key)
    if text is None:
        raise Http404
    response = render(request, "legal/page.html", {"title": PAGE_TITLES[key], "notice_text": text})
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
        "form-action 'none'; base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def legal_notice(request):
    return _legal_page(request, "impressum")


def privacy_notice(request):
    return _legal_page(request, "datenschutz")


def _require_editor_access(request):
    if not settings.HTTPS or not request.is_secure() or is_ride_portal_host(request):
        raise Http404
    if not is_workspace_admin(request.user):
        raise PermissionDenied


def _draft_revision(record):
    return record.draft_saved_at.isoformat() if record and record.draft_saved_at else ""


@never_cache
@require_safe
def legal_draft(request):
    _require_editor_access(request)
    return redirect(reverse("legal_settings_save", fragment=EDITOR_SECTION))


@sensitive_variables()
def legal_editor_context(form=None):
    record = LegalNoticeSettings.objects.filter(pk=1).first()
    published_at = record.published_at if record else None
    has_draft = record is not None and record.draft_saved_at is not None
    if published_at:
        public = {"impressum": record.published_impressum, "datenschutz": record.published_datenschutz}
        source = "published"
    else:
        environment = _configured_notices()
        public = environment or {"impressum": "", "datenschutz": ""}
        source = "env" if environment else "none"
    draft = {"impressum": record.draft_impressum, "datenschutz": record.draft_datenschutz} if has_draft else public
    return {
        "legal_form": LegalNoticeForm(initial=draft | {"revision": _draft_revision(record)}) if form is None else form,
        "legal_source": source,
        "legal_has_draft": has_draft,
        "legal_draft_changed": has_draft and draft != public,
        "legal_published_at": published_at,
    }


@sensitive_variables()
@transaction.atomic
def _save_notices(values, *, publish):
    record, _ = LegalNoticeSettings.objects.select_for_update().get_or_create(pk=1)
    if values["revision"] != _draft_revision(record):
        return False

    saved_at = timezone.now()
    updates = {
        "draft_impressum": values["impressum"],
        "draft_datenschutz": values["datenschutz"],
        "draft_saved_at": saved_at,
    }
    if publish:
        updates.update(
            published_impressum=values["impressum"],
            published_datenschutz=values["datenschutz"],
            published_at=saved_at,
        )
    LegalNoticeSettings.objects.filter(pk=record.pk).update(**updates)
    return True


@sensitive_post_parameters("impressum", "datenschutz")
@sensitive_variables()
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def legal_settings_save(request):
    _require_editor_access(request)
    status = 200
    form = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action not in {"save", "publish"}:
            return HttpResponseBadRequest("Wähle, ob der Entwurf gespeichert oder veröffentlicht werden soll.")

        publish = action == "publish"
        form = LegalNoticeForm(request.POST, publishing=publish)
        status = 400
        if form.is_valid():
            if _save_notices(form.cleaned_data, publish=publish):
                result = "veroeffentlicht" if publish else "gespeichert"
                return redirect(reverse("legal_settings_save", query={"rechtliches": result}, fragment=EDITOR_SECTION))
            form.add_error(None, "Die Rechtstexte wurden inzwischen geändert. Kopiere deine Änderungen und lade die Seite neu.")
            status = 409

    return render(request, "workspace/legal_settings.html", {
        **legal_editor_context(form),
        "section": "legal_settings_save",
        "legal_result": request.GET.get("rechtliches") if request.method == "GET" else None,
    }, status=status)
