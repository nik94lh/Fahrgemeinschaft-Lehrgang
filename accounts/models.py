from django.conf import settings
from django.db import models

from .access import SECTIONS, SPECIAL_PERMISSIONS, section_actions


PERMISSION_LABELS = {"view": "ansehen", "edit": "bearbeiten"}


class WorkspaceAccess(models.Model):
    """Content type for access rights managed by Django's authorization backend."""

    class Meta:
        managed = False
        default_permissions = ()
        permissions = tuple(
            (f"{action}_{section}", f"{name} {PERMISSION_LABELS[action]}")
            for section, name in SECTIONS.items()
            for action in section_actions(section)
        ) + tuple(SPECIAL_PERMISSIONS.items())


class LoginAttemptBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    window_start = models.DateTimeField(db_index=True)
    attempts = models.PositiveSmallIntegerField()

    class Meta:
        default_permissions = ()


class AccountSessionRevision(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True)
    revision = models.UUIDField(editable=False)

    class Meta:
        default_permissions = ()


class LegalNoticeSettings(models.Model):
    """Private draft and independently published public legal texts."""

    draft_impressum = models.TextField(blank=True)
    draft_datenschutz = models.TextField(blank=True)
    draft_saved_at = models.DateTimeField(null=True, editable=False)
    published_impressum = models.TextField(blank=True)
    published_datenschutz = models.TextField(blank=True)
    published_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        default_permissions = ()


class AdminMFA(models.Model):
    """Encrypted authenticator state. An empty secret means recovery requires setup."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True)
    secret_encrypted = models.TextField(blank=True)
    last_step = models.PositiveBigIntegerField(null=True)

    class Meta:
        default_permissions = ()


class AdminMFAPolicy(models.Model):
    """Workspace-wide second-factor setting, stored as a singleton with pk 1."""

    required = models.BooleanField(default=False)
    revision = models.PositiveBigIntegerField(default=0)

    class Meta:
        default_permissions = ()
