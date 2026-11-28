import json

from django.conf import settings
from django.http import Http404
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe


PAGE_TITLES = {"impressum": "Impressum", "datenschutz": "Datenschutzhinweise"}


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


def legal_links(request):
    return {"legal_links_available": bool(_configured_notices())}


@never_cache
@require_safe
def _legal_page(request, key):
    text = _configured_notices().get(key)
    if text is None:
        raise Http404
    return render(request, "legal/page.html", {"title": PAGE_TITLES[key], "notice_text": text})


def legal_notice(request):
    return _legal_page(request, "impressum")


def privacy_notice(request):
    return _legal_page(request, "datenschutz")
