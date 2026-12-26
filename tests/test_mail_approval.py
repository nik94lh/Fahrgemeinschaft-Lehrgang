from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import timedelta
from hashlib import sha256
from io import StringIO
from threading import Event
from unittest.mock import call, patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import connections
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.utils import timezone

from bookings.models import CourseSeat, EmailEvent
from mailimport.imap_sync import load_configuration, sync_mailbox
from mailimport.mail_approval import MAX_MAIL_APPROVALS, MailApprovalError, process_mail_approvals, queue_mail_approvals
from mailimport.models import MailApproval, MailboxConfiguration, MailboxImportPolicy, MailReceipt
from tests.test_imap_sync import body_result, mock_mailbox
from tests.test_mailbox_import_policy import inbox_with_new_mail, store_mailbox
from tests.test_participant_identity import booking_mail


def operator(*rights):
    user = get_user_model().objects.create_user("mail-approval-operator")
    user.user_permissions.add(*Permission.objects.filter(content_type__app_label="accounts", codename__in=rights))
    return user


def exact_mail(uid=1, *, uid_validity=11, raw=None):
    raw = booking_mail() if raw is None else raw
    client = mock_mailbox(uid_validity=uid_validity, uid_next=uid + 1)
    client.uid.side_effect = [("OK", [f"1 (UID {uid} RFC822.SIZE {len(raw)})".encode()]), body_result(uid, raw)]
    return client


def journal(uid=1):
    with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(inbox_with_new_mail(uid))):
        sync_mailbox(load_configuration())
    return MailReceipt.objects.get(uid=uid, outcome=MailReceipt.Outcome.UNVERIFIED)


@override_settings(HTTPS=True, BMS_PRODUCTION=True, BMS_IMAP_TRUSTED_SOURCE_A="", BMS_IMAP_TRUSTED_SOURCE_B="")
class MailApprovalTests(TestCase):
    def setUp(self):
        self.mailbox = store_mailbox()
        self.editor = operator("edit_mail_receipts", "edit_bookings")

    def test_selected_receipts_reuse_the_journal_record_and_do_not_create_source_trust(self):
        first = journal()
        second = journal(2)
        self.assertEqual(first.message_sha256, sha256(booking_mail()).hexdigest())
        self.assertEqual(queue_mail_approvals([first.pk], user=self.editor), 1)
        self.assertFalse(CourseSeat.objects.exists())
        self.assertEqual(first.manual_approval.status, MailApproval.Status.QUEUED)

        client = exact_mail()
        with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(client)):
            self.assertEqual(process_mail_approvals(), 1)

        client.select.assert_called_once_with('"IMPORT"', readonly=True)
        self.assertEqual(client.uid.call_args_list, [
            call("FETCH", "1", "(UID RFC822.SIZE)"),
            call("FETCH", "1", "(UID BODY.PEEK[])"),
        ])
        client.store.assert_not_called()
        client.expunge.assert_not_called()
        self.assertEqual(MailReceipt.objects.count(), 2)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.outcome, MailReceipt.Outcome.APPLIED)
        self.assertFalse(first.trusted_delivery)
        self.assertIsNone(first.event.occurred_at)
        self.assertEqual(first.manual_approval.status, MailApproval.Status.COMPLETED)
        self.assertEqual(first.manual_approval.requested_by, self.editor)
        self.assertEqual(second.outcome, MailReceipt.Outcome.UNVERIFIED)
        self.assertFalse(load_configuration().automatic_import_allowed)
        self.assertEqual(process_mail_approvals(), 0)

    def test_existing_receipts_can_be_approved_after_the_same_source_moves_slots(self):
        receipt = journal()
        MailReceipt.objects.filter(pk=receipt.pk).update(message_sha256="")
        queue_mail_approvals([receipt.pk], user=self.editor)
        self.mailbox.delete()
        store_mailbox(MailboxConfiguration.Slot.THIRD)

        with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(exact_mail())) as connect:
            self.assertEqual(process_mail_approvals(), 1)

        self.assertEqual(connect.call_args.args[0].slot, MailboxConfiguration.Slot.THIRD)
        receipt.refresh_from_db()
        self.assertEqual(receipt.mailbox_slot, MailboxConfiguration.Slot.FIRST)
        self.assertEqual(receipt.message_sha256, sha256(booking_mail()).hexdigest())
        self.assertEqual(receipt.outcome, MailReceipt.Outcome.APPLIED)

    def test_queue_is_all_or_nothing_for_stale_duplicate_or_excessive_selections(self):
        first = journal()
        second = journal(2)
        for invalid in ([first.pk, second.pk + 1], [first.pk, first.pk], list(range(MAX_MAIL_APPROVALS + 1))):
            with self.assertRaises(MailApprovalError):
                queue_mail_approvals(invalid, user=self.editor)
            self.assertFalse(MailApproval.objects.exists())

        self.assertEqual(queue_mail_approvals([first.pk], user=self.editor), 1)
        with self.assertRaises(MailApprovalError):
            queue_mail_approvals([first.pk, second.pk], user=self.editor)
        self.assertEqual(list(MailApproval.objects.values_list("receipt_id", flat=True)), [first.pk])

    def test_queue_and_worker_require_both_permissions_from_current_account(self):
        receipt = journal()
        booking = self.editor.user_permissions.get(codename="edit_bookings")
        self.editor.user_permissions.remove(booking)
        with self.assertRaises(MailApprovalError):
            queue_mail_approvals([receipt.pk], user=self.editor)
        self.editor.user_permissions.add(booking)
        queue_mail_approvals([receipt.pk], user=self.editor)
        self.editor.user_permissions.remove(booking)
        with patch("mailimport.imap_sync._open_mailbox") as connect:
            self.assertEqual(process_mail_approvals(), 0)
        connect.assert_not_called()
        self.assertEqual(MailApproval.objects.get().status, MailApproval.Status.FAILED)
        self.assertFalse(EmailEvent.objects.exists())

    def test_changed_folder_generation_or_message_fingerprint_fail_without_booking_changes(self):
        receipt = journal()
        changed = booking_mail() + b"\n"
        for client, detail in ((exact_mail(uid_validity=12), "Ordnergeneration"), (exact_mail(raw=changed), "Inhalt")):
            queue_mail_approvals([receipt.pk], user=self.editor)
            with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(client)):
                self.assertEqual(process_mail_approvals(), 0)
            self.assertIn(detail, MailApproval.objects.get().error_message)
            self.assertFalse(EmailEvent.objects.exists())
            self.assertFalse(CourseSeat.objects.exists())
        receipt.refresh_from_db()
        self.assertEqual(receipt.outcome, MailReceipt.Outcome.UNVERIFIED)

    def test_mail_must_still_exist_under_the_selected_uid(self):
        receipt = journal()
        queue_mail_approvals([receipt.pk], user=self.editor)
        client = mock_mailbox()
        client.uid.return_value = ("OK", [None])
        with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(client)):
            self.assertEqual(process_mail_approvals(), 0)
        self.assertEqual(MailApproval.objects.get().status, MailApproval.Status.FAILED)
        self.assertFalse(EmailEvent.objects.exists())
        client.uid.assert_called_once_with("FETCH", "1", "(UID RFC822.SIZE)")

    def test_a_policy_change_while_reading_rolls_back_booking_import(self):
        receipt = journal()
        queue_mail_approvals([receipt.pk], user=self.editor)
        client = exact_mail()
        responses = client.uid.side_effect

        def revision_changed_during_read(*args):
            if args[2] == "(UID BODY.PEEK[])":
                MailboxImportPolicy.objects.update_or_create(pk=1, defaults={"revision": uuid4()})
            return next(responses)

        client.uid.side_effect = revision_changed_during_read
        with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(client)):
            self.assertEqual(process_mail_approvals(), 0)
        job = MailApproval.objects.get()
        self.assertEqual(job.status, MailApproval.Status.FAILED)
        self.assertIn("während des Abrufs", job.error_message)
        self.assertFalse(EmailEvent.objects.exists())

    def test_disabled_source_cannot_be_queued_or_imported_after_queueing(self):
        receipt = journal()
        queue_mail_approvals([receipt.pk], user=self.editor)
        MailboxConfiguration.objects.filter(pk=self.mailbox.pk).update(enabled=False)
        with patch("mailimport.imap_sync._open_mailbox") as connect:
            self.assertEqual(process_mail_approvals(), 0)
        connect.assert_not_called()
        self.assertEqual(MailApproval.objects.get().status, MailApproval.Status.FAILED)
        with self.assertRaises(MailApprovalError):
            queue_mail_approvals([receipt.pk], user=self.editor)

    def test_watch_processes_expired_claims_and_leaves_valid_claims_in_place(self):
        first, second = journal(), journal(2)
        queue_mail_approvals([first.pk, second.pk], user=self.editor)
        now = timezone.now()
        MailApproval.objects.filter(receipt=first).update(lease_token=uuid4(), lease_expires_at=now - timedelta(seconds=1))
        MailApproval.objects.filter(receipt=second).update(lease_token=uuid4(), lease_expires_at=now + timedelta(minutes=5))
        with (
            patch("mailimport.management.commands.sync_mailbox.load_configuration", return_value=None),
            patch("mailimport.management.commands.sync_mailbox.deliver_ride_mail") as deliver,
            patch("mailimport.management.commands.sync_mailbox.sleep", side_effect=KeyboardInterrupt),
            patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(exact_mail())),
        ):
            call_command("sync_mailbox", "--watch", stdout=StringIO())
        deliver.assert_called_once_with(defer_invitations=True)
        self.assertEqual(MailApproval.objects.get(receipt=first).status, MailApproval.Status.COMPLETED)
        self.assertEqual(MailApproval.objects.get(receipt=second).status, MailApproval.Status.QUEUED)


@override_settings(HTTPS=True, BMS_PRODUCTION=True, BMS_IMAP_TRUSTED_SOURCE_A="", BMS_IMAP_TRUSTED_SOURCE_B="")
class ConcurrentMailApprovalTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_two_workers_fetch_and_import_only_once(self):
        store_mailbox()
        receipt = journal()
        queue_mail_approvals([receipt.pk], user=operator("edit_mail_receipts", "edit_bookings"))
        started, allow_read = Event(), Event()

        def open_mailbox(config):
            started.set()
            if not allow_read.wait(5):
                raise AssertionError("Synthetic mailbox read was not released.")
            return nullcontext(exact_mail())

        def process():
            try:
                return process_mail_approvals()
            finally:
                connections.close_all()

        with patch("mailimport.imap_sync._open_mailbox", side_effect=open_mailbox) as connect, ThreadPoolExecutor(2) as pool:
            first = pool.submit(process)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(pool.submit(process).result(5), 0)
            finally:
                allow_read.set()
            self.assertEqual(first.result(5), 1)
        connect.assert_called_once()
        self.assertEqual(EmailEvent.objects.count(), 1)
        self.assertEqual(MailReceipt.objects.get().pk, receipt.pk)
