import re

from django.db.models import F, Value
from django.db.models.functions import Lower, Replace
from django.urls import reverse

from .models import BookingStatus, School


BOOKING_ID_WITH_LABEL = re.compile(r"Buchungs(?:-|\s+)ID(?:\s*:\s*|\s+)([0-9]+)", re.IGNORECASE)
BOOKING_SORT_LABELS = {"name": "Name", "course": "Lehrgang", "period": "Zeitraum"}
_BOOKING_ORDER = ("session__starts_at", "session__course__name", "pk")


def positive_integer(value):
    if value and value.isascii() and value.isdecimal() and len(value) <= 19:
        number = int(value)
        if 0 < number <= (1 << 63) - 1:
            return number
    return None


def booking_id_query(value):
    """Identify an explicit internal booking ID or a numeric text query."""
    match = BOOKING_ID_WITH_LABEL.fullmatch(value)
    if match:
        return True, positive_integer(match[1])
    return False, positive_integer(value)


def booking_filters(parameters):
    filters = {}
    query = parameters.get("q", "").strip()[:100]
    school = parameters.get("school", "")
    status = parameters.get("status", "")
    if query:
        filters["q"] = query
    if school in School.values:
        filters["school"] = school
    if status == "pending" or status in BookingStatus.values:
        filters["status"] = status
    return filters


def booking_sort(parameters):
    value = parameters.get("sort", "")
    return value if value.removeprefix("-") in BOOKING_SORT_LABELS else ""


def _german_text_key(field):
    key = Lower(field)
    # Keep German umlauts near their base letters on PostgreSQL and SQLite.
    for source, target in (("ä", "a"), ("ö", "o"), ("ü", "u"), ("ß", "ss"),
                           ("Ä", "a"), ("Ö", "o"), ("Ü", "u"), ("ẞ", "ss")):
        key = Replace(key, Value(source), Value(target))
    return key


def order_bookings(seats, sort):
    if not sort:
        return seats.order_by(*_BOOKING_ORDER)
    column = sort.removeprefix("-")
    if column == "period":
        keys = (F("session__starts_at"), F("session__ends_at"))
    else:
        field = "participant__name" if column == "name" else "session__course__name"
        keys = (_german_text_key(field),)
    descending = sort.startswith("-")
    order = [key.desc(nulls_last=True) if descending else key.asc(nulls_last=True) for key in keys]
    return seats.order_by(*order, *_BOOKING_ORDER)


def booking_sort_headings(filters, sort):
    headings = {}
    for column, label in BOOKING_SORT_LABELS.items():
        direction, arrow, next_sort = "", "↕", column
        if sort == column:
            direction, arrow, next_sort = "ascending", "↑", f"-{column}"
        elif sort == f"-{column}":
            direction, arrow, next_sort = "descending", "↓", ""
        query = filters | ({"sort": next_sort} if next_sort else {})
        headings[column] = {
            "key": column, "label": label, "direction": direction, "arrow": arrow,
            "url": reverse("bookings", query=query, fragment="buchungsliste"),
        }
    return headings


def booking_list_navigation(parameters):
    list_params = booking_filters(parameters)
    if sort := booking_sort(parameters):
        list_params["sort"] = sort
    detail_params = list_params.copy()
    list_page = positive_integer(parameters.get("list_page"))
    if list_page and list_page > 1:
        list_params["page"] = list_page
        detail_params["list_page"] = list_page
    return reverse("bookings", query=list_params), detail_params
