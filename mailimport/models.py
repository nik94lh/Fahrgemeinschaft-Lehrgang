from django.conf import settings
from django.db import models
from django.utils import timezone


class MailboxSlot(models.IntegerChoices):
    FIRST = 1, "IMAP-Eingang A"
    SECOND = 2, "IMAP-Eingang B"
    THIRD = 3, "IMAP-Eingang C"
    FOURTH = 4, "IMAP-Eingang D"


class MailboxConfiguration(models.Model):
    Slot = MailboxSlot

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    host = models.CharField(max_length=253)
    port = models.PositiveSmallIntegerField(default=993)
    username = models.CharField(max_length=255)
    mailbox = models.CharField(max_length=255, default="INBOX")
    encrypted_password = models.TextField(blank=True)
    enabled = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(id__in=MailboxSlot.values), name="mailimport_valid_mailbox_slot"),
            models.UniqueConstraint(fields=("host", "port", "username", "mailbox"), name="mailimport_unique_mailbox"),
        ]


class MailboxCursor(models.Model):
    source_id = models.CharField(max_length=64, primary_key=True, editable=False)
    uid_validity = models.PositiveBigIntegerField(default=0)
    last_uid = models.PositiveBigIntegerField(default=0)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    last_sync_ok = models.BooleanField(null=True, blank=True)
    last_sync_error = models.CharField(max_length=255, blank=True, default="", db_default="")
    last_processed = models.PositiveSmallIntegerField(null=True, blank=True)
    last_skipped = models.PositiveSmallIntegerField(null=True, blank=True)
    last_unverified = models.PositiveSmallIntegerField(null=True, blank=True)
    last_has_more = models.BooleanField(null=True, blank=True)


class WorkerStatus(models.Model):
    """Last completed worker cycle and full ride reconciliation, even when no rides match."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    last_cycle_at = models.DateTimeField(null=True, blank=True)
    interval_seconds = models.PositiveIntegerField(default=120)
    last_match_at = models.DateTimeField(null=True, blank=True)
    # Only fixed stage identifiers, never provider errors, addresses or credentials.
    issues = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="single_worker_status")]


class MailboxImportPolicy(models.Model):
    slot = models.PositiveSmallIntegerField(primary_key=True, choices=MailboxConfiguration.Slot.choices)
    # NULL defers to the server. An empty string explicitly revokes its fallback.
    approved_source_id = models.CharField(max_length=64, null=True, blank=True)
    revision = models.UUIDField(null=True, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(slot__in=MailboxSlot.values), name="mailimport_valid_import_policy_slot",
            ),
        ]


class MailReceipt(models.Model):
    class Outcome(models.TextChoices):
        APPLIED = "applied", "Verarbeitet"
        REVIEW = "review", "Klärung nötig"
        DUPLICATE = "duplicate", "Bereits verarbeitet"
        ADDRESS_ADDED = "address_added", "Adresse ergänzt"
        SKIPPED = "skipped", "Übersprungen"
        UNVERIFIED = "unverified", "Herkunft ungeprüft"

    source_id = models.CharField(max_length=64)
    mailbox_slot = models.PositiveSmallIntegerField(choices=MailboxConfiguration.Slot.choices, db_default=1)
    uid_validity = models.PositiveBigIntegerField()
    uid = models.PositiveBigIntegerField()
    observed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    event = models.ForeignKey(
        "bookings.EmailEvent", null=True, blank=True, on_delete=models.CASCADE,
        related_name="mail_receipts",
    )
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    trusted_delivery = models.BooleanField(default=False, db_default=False)
    message_sha256 = models.CharField(max_length=64, blank=True, default="", db_default="", editable=False)
    detail = models.CharField(max_length=255, blank=True)
    fields = models.JSONField(default=dict, blank=True)
    address_checked_at = models.DateTimeField(null=True, blank=True)
    address_check_detail = models.CharField(max_length=255, blank=True, default="", db_default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source_id", "uid_validity", "uid"], name="mailimport_unique_mail_receipt",
            ),
        ]


class MailApproval(models.Model):
    """One explicit operator decision for a journaled message."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Vorgemerkt"
        COMPLETED = "completed", "Ausgewertet"
        FAILED = "failed", "Fehlgeschlagen"

    receipt = models.OneToOneField(MailReceipt, on_delete=models.CASCADE, related_name="manual_approval")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    requested_at = models.DateTimeField(default=timezone.now, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    finished_at = models.DateTimeField(null=True, editable=False)
    error_message = models.CharField(max_length=255, blank=True)
    lease_token = models.UUIDField(null=True, editable=False)
    lease_expires_at = models.DateTimeField(null=True, editable=False)

    class Meta:
        indexes = [models.Index(fields=("status", "requested_at", "id"), name="mailimport_approval_queue")]


class ParticipantRecognitionConfiguration(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    functional_addresses = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(id=1), name="single_participant_recognition_configuration")
        ]


class ContactReplayJob(models.Model):
    """Progress of an explicit one-time reread of previously imported mail."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Vorgemerkt"
        RUNNING = "running", "Läuft"
        COMPLETED = "completed", "Abgeschlossen"
        FAILED = "failed", "Unterbrochen"

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.QUEUED)
    source_id = models.CharField(max_length=64)
    policy_revision = models.UUIDField(null=True, editable=False)
    uid_validity = models.PositiveBigIntegerField()
    upper_uid = models.PositiveBigIntegerField()
    last_uid = models.PositiveBigIntegerField(default=0)
    scanned_count = models.PositiveBigIntegerField(default=0)
    enriched_count = models.PositiveBigIntegerField(default=0)
    outcome_counts = models.JSONField(default=dict, db_default={}, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error_message = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                models.Value(1),
                condition=models.Q(status__in=["queued", "running"]),
                name="mailimport_one_active_contact_replay",
            ),
        ]


class OutboundMailConfiguration(models.Model):
    class SenderSource(models.TextChoices):
        SEPARATE = "separate", "Separates Versandkonto"
        INPUT_ONE = "input1", "Zugangsdaten von IMAP-Eingang A"
        INPUT_TWO = "input2", "Zugangsdaten von IMAP-Eingang B"
        INPUT_THREE = "input3", "Zugangsdaten von IMAP-Eingang C"
        INPUT_FOUR = "input4", "Zugangsdaten von IMAP-Eingang D"

    class Security(models.TextChoices):
        STARTTLS = "starttls", "STARTTLS"
        TLS = "tls", "Direktes TLS"

    class ReleaseMode(models.TextChoices):
        OFF = "off", "Aus"
        PILOT = "pilot", "Pilotversand"
        REGULAR = "regular", "Regulärer Versand"

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    sender_source = models.CharField(max_length=8, choices=SenderSource.choices, default=SenderSource.SEPARATE)
    host = models.CharField(max_length=253)
    port = models.PositiveSmallIntegerField(default=587)
    security = models.CharField(max_length=8, choices=Security.choices, default=Security.STARTTLS)
    sender_address = models.EmailField()
    username = models.CharField(max_length=255, blank=True)
    encrypted_password = models.TextField(blank=True)
    linked_identity = models.CharField(max_length=64, blank=True)
    enabled = models.BooleanField(default=False)
    release_mode = models.CharField(max_length=7, choices=ReleaseMode.choices, blank=True, default="", db_default="")
    pilot_recipient_addresses = models.TextField(blank=True, default="", db_default="")
    allow_automatic_inquiries = models.BooleanField(default=False)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=1), name="single_outbound_mail_configuration")]
