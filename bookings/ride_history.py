"""Show past ride proposals and their recorded outcomes."""

from urllib.parse import urlencode

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import RideCase, RideNotice
from .ride_participation import visible_ride_participation_condition
from .rides_matching import ride_scope


HISTORY_MODES = {"regulaer": "Regulär", "test": "Test", "entfernt": "Entfernte"}


def ride_history_modes():
    return {mode: label for mode, label in HISTORY_MODES.items() if mode != "test" or not settings.BMS_PRODUCTION}


@never_cache
@require_safe
def ride_history(request):
    modes = ride_history_modes()
    mode = request.GET.get("verlauf", "regulaer")
    if mode not in modes:
        mode = "regulaer"

    cases = RideCase.objects.filter(ride_scope(), direction=RideCase.ROUND_TRIP)
    if mode == "entfernt":
        cases = cases.filter(removed_at__isnull=False).order_by("-removed_at", "-pk")
    else:
        cases = cases.filter(
            Q(earliest__lte=timezone.now()) | Q(status=RideCase.Status.CLOSED),
            removed_at__isnull=True, is_test=(mode == "test"),
        ).order_by("-travel_date", "-earliest", "-pk")

    page_obj = Paginator(cases, 25).get_page(request.GET.get("page"))
    totals = {
        "proposals": page_obj.paginator.count,
        "people": RideNotice.objects.filter(
            visible_ride_participation_condition("participation__"),
            participation__case__in=cases, kind=RideNotice.Kind.CONTACTS,
        ).aggregate(people=Count("participation__participant_id", distinct=True))["people"],
        "confirmed": cases.filter(ride_confirmed_at__isnull=False).count(),
    }
    params = {"verlauf": mode}
    detail_params = params | ({"page": page_obj.number} if page_obj.number > 1 else {})
    return render(request, "workspace/ride_history.html", {
        "section": "ride_history",
        "page_obj": page_obj,
        "selected_mode": mode,
        "modes": modes.items(),
        "totals": totals,
        "removed": request.GET.get("entfernt") == "1",
        "restored": request.GET.get("wiederhergestellt") == "1",
        "querystring": urlencode(params),
        "detail_query": urlencode(detail_params),
    })
