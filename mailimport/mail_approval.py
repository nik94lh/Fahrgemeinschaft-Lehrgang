"""Batch approval of existing, individually selected IMAP journal entries."""

import imaplib
from datetime import timedelta
from hashlib import sha256
from itertools import islice
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts.access import can_edit
from bookings.services import _lock_import, ingest

from .imap_sync import (
    MAX_UID,
    ImapSyncError,
    _connect_readonly,
    _read_message,
    _response_number,
    configuration_for_source,
    load_configuration,
)
from .mailbox_policy import lock_mailbox_policy
from .models import MailApproval, MailReceipt
from .parser import MailParseError


MAX_MAIL_APPROVALS = 25
_LEASE_TIMEOUT = timedelta(minutes=5)
_SOURCE_UNAVAILABLE = "Das Postfach ist nicht aktiv oder kann nicht geladen werden. Prüfe den ursprünglichen Eingang unter Postfach."
_STALE_SELECTION = "Die Auswahl wurde geändert oder bereits vorgemerkt. Lade den Mail-Eingang neu."
_PERMISSION_ERROR = "Für die Übernahme brauchst du Bearbeitungsrechte für den Mail-Eingang und die Buchungen."
_Status = MailApproval.Status


class MailApprovalError(ValueError):
    """A safe message for the mailbox operator."""


def _require_approver(user_id, *, locked=False):
    users = get_user_model().objects
    if locked:
        users = users.select_for_update()
    user = users.filter(pk=user_id).first() if user_id else None
    if not (settings.HTTPS and user and can_edit(user, "mail_receipts") and can_edit(user, "bookings")):
        raise MailApprovalError(_PERMISSION_ERROR)
    return user


def receipt_can_be_approved(receipt):
    return (
        receipt.outcome == MailReceipt.Outcome.UNVERIFIED and receipt.event_id is None
        and not receipt.trusted_delivery and 1 <= receipt.uid_validity <= MAX_UID and 1 <= receipt.uid <= MAX_UID
    )


@sensitive_variables()
def _original_config(source_id):
    try:
        config = configuration_for_source(source_id)
    except ImapSyncError:
        raise MailApprovalError(_SOURCE_UNAVAILABLE) from None
    if config is None:
        raise MailApprovalError(_SOURCE_UNAVAILABLE)
    return config


@transaction.atomic
def queue_mail_approvals(receipt_ids, *, user):
    ids = list(islice(receipt_ids, MAX_MAIL_APPROVALS + 1))
    if not 1 <= len(ids) <= MAX_MAIL_APPROVALS or any(
        type(pk) is not int or not 1 <= pk <= (1 << 63) - 1 for pk in ids
    ) or len(set(ids)) != len(ids):
        raise MailApprovalError("Wähle zwischen 1 und 25 unterschiedliche Nachrichten aus.")
    actor = _require_approver(user.pk, locked=True)
    receipts = list(MailReceipt.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    if len(receipts) != len(ids) or not all(receipt_can_be_approved(receipt) for receipt in receipts):
        raise MailApprovalError(_STALE_SELECTION)
    if MailApproval.objects.filter(receipt_id__in=ids).exclude(status=_Status.FAILED).exists():
        raise MailApprovalError(_STALE_SELECTION)
    for source_id in {receipt.source_id for receipt in receipts}:
        _original_config(source_id)

    now = timezone.now()
    MailApproval.objects.bulk_create(
        [MailApproval(receipt=receipt, requested_by=actor, requested_at=now) for receipt in receipts],
        update_conflicts=True, unique_fields=("receipt",),
        update_fields=("requested_by", "requested_at", "status", "finished_at", "error_message",
                       "lease_token", "lease_expires_at"),
    )
    return len(receipts)


def _available_approvals(now):
    return MailApproval.objects.filter(
        Q(lease_expires_at__isnull=True) | Q(lease_expires_at__lte=now),
        status=_Status.QUEUED,
    )


@transaction.atomic(durable=True)
def _claim(approval_id):
    now = timezone.now()
    token = uuid4()
    claimed = _available_approvals(now).filter(pk=approval_id).update(
        lease_token=token, lease_expires_at=now + _LEASE_TIMEOUT,
    )
    return token if claimed else None


def _message_identity(receipt):
    return receipt.source_id, receipt.uid_validity, receipt.uid, receipt.message_sha256


@sensitive_variables()
def _read_original(receipt, config):
    with _connect_readonly(config) as client:
        if _response_number(client, "UIDVALIDITY") != receipt.uid_validity:
            raise MailApprovalError("Der Importordner hat seine Ordnergeneration geändert.")
        if _response_number(client, "UIDNEXT") <= receipt.uid:
            raise MailApprovalError("Die Nachricht liegt außerhalb des aktuellen UID-Bereichs.")
        raw, detail = _read_message(client, receipt.uid)
    if raw is None:
        raise MailApprovalError(detail)
    if receipt.message_sha256 and sha256(raw).hexdigest() != receipt.message_sha256:
        raise MailApprovalError("Der gelesene Inhalt stimmt nicht mit dem ursprünglichen Eingang überein.")
    return raw


@sensitive_variables()
@transaction.atomic
def _apply_approval(approval, token, config, raw):
    _require_approver(approval.requested_by_id, locked=True)
    # Match the import worker's lock order. No mailbox connection is open here.
    _lock_import()
    receipt = MailReceipt.objects.select_for_update().filter(pk=approval.receipt_id).first()
    job = MailApproval.objects.select_for_update().filter(pk=approval.pk, status=_Status.QUEUED, lease_token=token).first()
    if job is None:
        return False
    if not receipt or not receipt_can_be_approved(receipt) or _message_identity(receipt) != _message_identity(approval.receipt):
        raise MailApprovalError(_STALE_SELECTION)

    lock_mailbox_policy(config.slot)
    if config != load_configuration(config.slot, only_source_id=receipt.source_id):
        raise MailApprovalError("Postfach oder Freigabe wurden während des Abrufs geändert. Wähle die Nachricht erneut aus.")
    # A decision applies to this message only. Its Date header remains untrusted.
    receipt.trusted_delivery = False
    receipt.message_sha256 = sha256(raw).hexdigest()
    ingest(raw, occurred_at=None, receipt=receipt)
    _complete_approval(approval.pk, token, _Status.COMPLETED)
    return True


def _complete_approval(approval_id, token, status, error_message=""):
    MailApproval.objects.filter(pk=approval_id, status=_Status.QUEUED, lease_token=token).update(
        status=status, finished_at=timezone.now(), lease_token=None, lease_expires_at=None,
        error_message=error_message,
    )


@sensitive_variables()
def _process_approval(approval_id, token):
    approval = MailApproval.objects.filter(pk=approval_id, lease_token=token).select_related("receipt").first()
    if approval is None:
        return False
    try:
        _require_approver(approval.requested_by_id)
        if not receipt_can_be_approved(approval.receipt):
            raise MailApprovalError(_STALE_SELECTION)
        config = _original_config(approval.receipt.source_id)
        raw = _read_original(approval.receipt, config)
        return _apply_approval(approval, token, config, raw)
    except MailApprovalError as error:
        detail = str(error)
    except (OSError, imaplib.IMAP4.error, ImapSyncError):
        detail = "Die Nachricht konnte nicht aus dem ursprünglichen Postfach gelesen werden."
    except MailParseError:
        detail = "Die Nachricht konnte nicht ausgewertet werden."
    except DatabaseError:
        # An interrupted worker releases the durable claim after its lease expires.
        raise
    except Exception:
        detail = "Die ausgewählte Nachricht konnte wegen eines unerwarteten Fehlers nicht übernommen werden."
    _complete_approval(approval_id, token, _Status.FAILED, detail)
    return False


def process_mail_approvals():
    """Read at most one bounded set of selected messages during a worker poll."""
    ids = list(_available_approvals(timezone.now()).order_by("requested_at", "pk").values_list(
        "pk", flat=True,
    )[:MAX_MAIL_APPROVALS])
    completed = 0
    for approval_id in ids:
        if token := _claim(approval_id):
            completed += _process_approval(approval_id, token)
    return completed
