from django.conf import settings
from django.urls import reverse

from config.middleware import is_ride_portal_host


SECTIONS = {
    "overview": "Übersicht",
    "bookings": "Buchungen",
    "people": "Personen",
    "calendar": "Kalender",
    "rides": "Fahrgemeinschaften",
    "statistics": "Statistik",
    "brigades": "Feuerwehren",
    "review": "Klärung",
    "preview": "E-Mail-Vorschau",
    "mailbox": "Postfach",
    "mail_receipts": "Mail-Eingang",
    "workspace_settings": "Vermittlung",
}
HTTPS_SECTIONS = frozenset({"mailbox", "mail_receipts"})
READ_ONLY_SECTIONS = frozenset({"overview", "calendar", "people", "statistics"})
SPECIAL_PERMISSIONS = {
    "delete_bookings": "Buchungen löschen",
    "delete_rides": "Fahrgemeinschaften entfernen",
    "inspect_rides": "Teilnehmeransicht einsehen",
    "start_ride_inquiry": "Teilnehmerabfragen starten",
    "send_ride_mail": "Teilnehmermails versenden",
    "view_system_status": "Systemstatus ansehen",
}
ACTION_REQUIREMENTS = {
    "delete_bookings": ("bookings", "edit"),
    "delete_rides": ("rides", "edit"),
    "inspect_rides": ("rides", "view"),
    "start_ride_inquiry": ("rides", "edit"),
    "send_ride_mail": ("rides", "edit"),
}

PRIMARY_NAVIGATION = ("overview", "bookings", "calendar", "review", "rides", "mail_receipts", "statistics")
NAVIGATION_GROUPS = (
    ("Stammdaten", ("people", "brigades")),
    ("Fahrten", ("ride_history",)),
    ("E-Mail", ("preview", "mailbox", "outbound_settings")),
    ("Verwaltung", ("account_list", "workspace_settings", "ride_text_editor", "admin_mfa_policy", "legal_settings_save")),
)
NAVIGATION_LABELS = SECTIONS | {
    "ride_history": "Verlauf",
    "preview": "Vorschau",
    "outbound_settings": "Versandkonto",
    "account_list": "Benutzer",
    "admin_mfa_policy": "Sicherheit",
    "legal_settings_save": "Rechtstexte",
    "ride_text_editor": "Teilnahmetexte",
}
_SECURE_ADMIN_PAGES = frozenset({"outbound_settings", "admin_mfa_policy", "legal_settings_save", "ride_text_editor"})


def section_actions(section):
    return ("view",) if section in READ_ONLY_SECTIONS else ("view", "edit")


def section_permission(section, action):
    if section not in SECTIONS or action not in section_actions(section):
        raise ValueError(f"Unbekanntes BMS-Recht: {action} {section}")
    return f"accounts.{action}_{section}"


def is_active_user(user):
    return user.is_authenticated and user.is_active


def is_workspace_admin(user):
    return is_active_user(user) and user.is_superuser


def _has_section_permission(user, section, action):
    # The account administration controls direct workspace grants.
    return is_active_user(user) and (
        user.is_superuser or section_permission(section, action) in user.get_user_permissions()
    )


def can_edit(user, section):
    return "edit" in section_actions(section) and _has_section_permission(user, section, "edit")


def can_view(user, section):
    return _has_section_permission(user, section, "view") or can_edit(user, section)


def can_action(user, action):
    if action not in SPECIAL_PERMISSIONS or not is_active_user(user):
        return False
    if user.is_superuser:
        return True
    if f"accounts.{action}" not in user.get_user_permissions():
        return False
    # A standalone extra grant must never confer access to the underlying data.
    if action not in ACTION_REQUIREMENTS:
        return True
    section, level = ACTION_REQUIREMENTS[action]
    return can_view(user, section) if level == "view" else can_edit(user, section)


def can_search(user):
    return any(can_view(user, section) for section in ("bookings", "people", "calendar", "rides"))


def home_url(user):
    if not is_active_user(user):
        return reverse("login")
    for section in SECTIONS:
        if (settings.HTTPS or section not in HTTPS_SECTIONS) and can_view(user, section):
            return reverse(section)
    return reverse("account")


def workspace_permissions(request):
    user = request.user
    view_permissions = {section: can_view(user, section) for section in SECTIONS}
    edit_permissions = {section: can_edit(user, section) for section in SECTIONS}
    admin = is_workspace_admin(user)
    secure = settings.HTTPS and request.is_secure()
    visible_pages = {
        section for section, allowed in view_permissions.items() if allowed and (secure or section not in HTTPS_SECTIONS)
    }
    if view_permissions["rides"]:
        visible_pages.add("ride_history")
    if admin:
        visible_pages.add("account_list")
        if secure:
            visible_pages.update(_SECURE_ADMIN_PAGES)

    navigation_links = {
        page: {"section": page, "label": NAVIGATION_LABELS[page], "href": reverse(page)}
        for page in visible_pages
    }
    groups = []
    for label, pages in NAVIGATION_GROUPS:
        links = [navigation_links[page] for page in pages if page in navigation_links]
        if links:
            groups.append({"label": label, "links": links})
    return {
        "workspace_view": view_permissions,
        "workspace_can_search": can_search(user),
        "workspace_edit": edit_permissions,
        "workspace_actions": {key: can_action(user, key) for key in SPECIAL_PERMISSIONS},
        "workspace_admin": admin,
        "workspace_secure": secure,
        "workspace_home": reverse("ride_portal") if is_ride_portal_host(request) else home_url(user),
        "workspace_primary_links": [navigation_links[page] for page in PRIMARY_NAVIGATION if page in navigation_links],
        "workspace_navigation_groups": groups,
    }
