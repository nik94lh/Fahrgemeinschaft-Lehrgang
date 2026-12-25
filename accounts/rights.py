"""Role templates are starting points for direct grants, never a second source of access."""

from django.conf import settings

from .access import NAVIGATION_GROUPS, PRIMARY_NAVIGATION, SECTIONS, SPECIAL_PERMISSIONS, section_actions

ACCESS_GROUPS = (("Hauptmenü", PRIMARY_NAVIGATION), *NAVIGATION_GROUPS)
ROLE_CHOICES = (
    ("custom", "Individuell"),
    ("viewer", "Betrachter"),
    ("operator", "Sachbearbeiter"),
    ("admin", "Administrator"),
)
# Admin elevation uses the separately confirmed role change, never these presets.
VIEWER = dict.fromkeys(("overview", "calendar", "rides", "statistics"), "view")
PRESETS = {
    "viewer": VIEWER,
    "operator": VIEWER | {
        "bookings": "edit", "review": "edit", "rides": "edit",
        "brigades": "view", "people": "view", "mail_receipts": "view", "preview": "view",
    },
}


def booking_dependents():
    # The test import is disabled on production servers.
    sections = ("review", "mail_receipts")
    return sections if settings.BMS_PRODUCTION else (*sections, "preview")


def preset_values(role):
    return {f"access_{section}": PRESETS[role].get(section, "none") for section in SECTIONS}


def rights_values(codenames):
    values = {}
    for section in SECTIONS:
        values[f"access_{section}"] = next((
            action for action in reversed(section_actions(section)) if f"{action}_{section}" in codenames
        ), "none")
    if settings.BMS_PRODUCTION and values["access_preview"] == "edit":
        values["access_preview"] = "view"
    for action in SPECIAL_PERMISSIONS:
        values[f"action_{action}"] = action in codenames
    return values


def matching_template(values):
    if not any(values[f"action_{action}"] for action in SPECIAL_PERMISSIONS):
        for role in PRESETS:
            if all(values[key] == level for key, level in preset_values(role).items()):
                return role
    return "custom"
