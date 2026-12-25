from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Permission

from .access import ACTION_REQUIREMENTS, NAVIGATION_LABELS, SECTIONS, SPECIAL_PERMISSIONS, section_actions
from .rights import (
    ACCESS_GROUPS, PRESETS, ROLE_CHOICES, booking_dependents, matching_template, preset_values, rights_values,
)


User = get_user_model()
ACCESS_CHOICES = (
    ("none", "Kein Zugriff"),
    ("view", "Ansehen"),
    ("edit", "Bearbeiten"),
)
_OPTIONAL_ACCESS_FIELDS = frozenset({"statistics", "workspace_settings"})


def _workspace_permissions():
    codenames = {
        f"{action}_{section}" for section in SECTIONS for action in section_actions(section)
    } | set(SPECIAL_PERMISSIONS)
    return {
        permission.codename: permission
        for permission in Permission.objects.filter(
            content_type__app_label="accounts", content_type__model="workspaceaccess", codename__in=codenames,
        )
    }


class WorkspaceRightsMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        direct_rights = set()
        if self.instance.pk:
            direct_rights = set(self.instance.user_permissions.filter(
                content_type__app_label="accounts", content_type__model="workspaceaccess",
            ).values_list("codename", flat=True))
        self.current = rights_values(direct_rights)
        self.fields["role_template"] = forms.ChoiceField(
            label="Rollenvorlage", choices=ROLE_CHOICES, initial=matching_template(self.current),
            required=False, widget=forms.RadioSelect,
        )
        for section in SECTIONS:
            name = f"access_{section}"
            actions = section_actions(section)
            if settings.BMS_PRODUCTION and section == "preview":
                actions = ("view",)
            choices = [(key, label) for key, label in ACCESS_CHOICES if key == "none" or key in actions]
            self.fields[name] = forms.ChoiceField(
                label=NAVIGATION_LABELS[section], choices=choices, initial=self.current[name],
                required=section not in _OPTIONAL_ACCESS_FIELDS,
            )
        for key, label in SPECIAL_PERMISSIONS.items():
            name = f"action_{key}"
            self.fields[name] = forms.BooleanField(label=label, required=False, initial=self.current[name])

        if self.is_bound:
            # Resolve presets server-side as well, including submissions without JavaScript.
            role = self.data.get("role_template")
            if role in PRESETS or role == "admin":
                self.data = self.data.copy()
                if role == "admin":
                    values = self.current
                else:
                    values = preset_values(role) | {f"action_{key}": False for key in SPECIAL_PERMISSIONS}
                for key, value in values.items():
                    self.data[key] = value

    def access_groups(self):
        for label, pages in ACCESS_GROUPS:
            fields = [self[f"access_{section}"] for section in pages if section in SECTIONS]
            if fields:
                yield label, fields

    def action_fields(self):
        return [self[f"action_{key}"] for key in SPECIAL_PERMISSIONS]

    def rights_config(self):
        return {
            "presets": {role: preset_values(role) for role in PRESETS},
            "requirements": ACTION_REQUIREMENTS,
            "bookingDependents": booking_dependents(),
            "live": settings.BMS_PRODUCTION,
        }

    def clean(self):
        data = super().clean()
        if data.get("role_template") == "admin":
            if self.instance.pk and not data.get("is_active"):
                self.add_error("is_active", "Aktiviere das Konto vor der Vergabe des Admin-Rechts.")
            return data
        for section in _OPTIONAL_ACCESS_FIELDS:
            name = f"access_{section}"
            if name in data and not data[name]:
                data[name] = self.current[name]

        # A form opened before the upgrade had no checkboxes. Keep existing grants
        # only while their prerequisite is still present.
        legacy = not self.data.get("actions_present") and not self.data.get("role_template")
        for action in SPECIAL_PERMISSIONS:
            name = f"action_{action}"
            if action in ACTION_REQUIREMENTS:
                parent, level = ACTION_REQUIREMENTS[action]
                if data.get(f"access_{parent}") not in (level, "edit"):
                    if data.get(name):
                        required = "mindestens „Ansehen“" if level == "view" else "die Stufe „Bearbeiten“"
                        self.add_error(name, f"Wähle für „{SECTIONS[parent]}“ {required}.")
                    continue
            if legacy and name not in self.data:
                data[name] = self.current[name]
        if settings.BMS_PRODUCTION and data.get("action_start_ride_inquiry") and not data.get("action_send_ride_mail"):
            self.add_error("action_start_ride_inquiry", "Zum Starten muss auch der Versand von Teilnehmermails erlaubt sein.")
        if data.get("access_bookings") != "edit":
            for section in booking_dependents():
                name = f"access_{section}"
                if data.get(name) == "edit" and (
                    self.current[name] != "edit" or self.current["access_bookings"] == "edit"
                ):
                    self.add_error(name, "Dafür ist „Buchungen bearbeiten“ erforderlich.")
        return data

    def save_rights(self, user):
        if self.cleaned_data.get("role_template") == "admin":
            return
        permissions = _workspace_permissions()
        selected = set()
        for section in SECTIONS:
            level = self.cleaned_data[f"access_{section}"]
            if level in ("view", "edit"):
                selected.add(permissions[f"view_{section}"])
            if level == "edit":
                selected.add(permissions[f"edit_{section}"])
        for action in SPECIAL_PERMISSIONS:
            if self.cleaned_data[f"action_{action}"]:
                selected.add(permissions[action])
        user.user_permissions.remove(*(set(permissions.values()) - selected))
        user.user_permissions.add(*selected)


class AccountCreateForm(WorkspaceRightsMixin, UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username",)


class AccountEditForm(WorkspaceRightsMixin, forms.ModelForm):
    is_active = forms.BooleanField(label="Konto aktiv", required=False)

    class Meta:
        model = User
        fields = ("is_active",)


class AccountAdminRoleForm(forms.Form):
    action = forms.ChoiceField(
        choices=(("grant", "Admin-Recht vergeben"), ("revoke", "Admin-Recht entziehen")),
        widget=forms.HiddenInput,
    )
    confirmation = forms.CharField(max_length=120, widget=forms.HiddenInput)
