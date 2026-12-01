from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Event
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connections
from django.test import Client, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse

from bookings.models import CourseSeat, EmailEvent
from mailimport.contact_replay import ContactReplayError, process_contact_replay, queue_contact_replay
from mailimport.imap_sync import ImapSyncError, load_configuration, sync_mailbox
from mailimport.mailbox_policy import mailbox_policy
from mailimport.mailbox_settings import encrypt_password, mailbox_source_id
from mailimport.models import ContactReplayJob, MailboxConfiguration, MailboxCursor, MailboxImportPolicy, MailReceipt
from tests.test_imap_sync import body_result, mock_mailbox
from tests.test_participant_identity import booking_mail
from tests.workspace_client import WorkspaceTestCase


PASSWORD = "Testkonto-Nur-Fuer-Fixtures-127!"
MAILBOX = {
    "host": "imap.example.org",
    "port": 993,
    "username": "inbox@example.invalid",
    "mailbox": "IMPORT",
    "enabled": True,
}


def store_mailbox(slot=MailboxConfiguration.Slot.FIRST, **overrides):
    return MailboxConfiguration.objects.create(
        pk=slot, **(MAILBOX | overrides), encrypted_password=encrypt_password("fixture-imap-password"),
    )


def trust_payload(record, action="grant", **overrides):
    policy = mailbox_policy(record.pk)
    return {
        "slot": record.pk, "action": action, "acknowledged": "on", "password": PASSWORD,
        "source": mailbox_source_id(record.host, record.port, record.username, record.mailbox),
        "revision": str(policy.revision) if policy.revision else "",
    } | overrides


def inbox_with_new_mail(uid=1):
    raw = booking_mail()
    mock = mock_mailbox(uid_next=uid + 1)
    mock.uid.side_effect = [
        ("OK", [str(uid).encode()]), ("OK", [f"1 (UID {uid} RFC822.SIZE {len(raw)})".encode()]),
        body_result(uid, raw),
    ]
    return mock


@override_settings(
    HTTPS=True, BMS_PRODUCTION=True,
    BMS_IMAP_TRUSTED_SOURCE_A="", BMS_IMAP_TRUSTED_SOURCE_B="",
    BMS_IMAP_TRUSTED_SOURCE_C="", BMS_IMAP_TRUSTED_SOURCE_D="",
)
class MailboxImportPolicyTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.workspace_admin.set_password(PASSWORD)
        self.workspace_admin.save(update_fields=["password"])
        self.client.force_login(self.workspace_admin)
        self.record = store_mailbox()
        self.url = reverse("mailbox_trust")

    def submit(self, action="grant", **values):
        return self.client.post(self.url, trust_payload(self.record, action, **values), secure=True)

    def test_grant_requires_admin_https_post_csrf_correct_password_and_acknowledgment(self):
        page = self.client.get(reverse("mailbox"), secure=True)
        self.assertContains(page, "Importordner freigeben")
        self.assertContains(page, "Passwort für deine Anmeldung im BMS-Portal")
        self.assertContains(page, 'aria-describedby="import-approval-password-hint-1"')
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 405)
        with override_settings(HTTPS=False):
            self.assertEqual(self.submit().status_code, 404)
        strict = self.authenticated_client(enforce_csrf_checks=True)
        self.assertEqual(strict.post(self.url, trust_payload(self.record), secure=True).status_code, 403)
        self.assertContains(
            self.submit(password="fixture-imap-password"), "Das Passwort für die BMS-Anmeldung stimmt nicht", status_code=400,
        )
        self.assertContains(self.submit(acknowledged=""), "Bestätige zuerst", status_code=400)
        self.assertFalse(MailboxImportPolicy.objects.exists())

        csrf_token = strict.get(reverse("mailbox"), secure=True).cookies["csrftoken"].value
        valid = strict.post(
            self.url, trust_payload(self.record) | {"csrfmiddlewaretoken": csrf_token},
            secure=True, HTTP_ORIGIN="https://testserver",
        )
        self.assertRedirects(valid, reverse("mailbox", fragment="import-approval-1"), fetch_redirect_response=False)
        self.assertTrue(load_configuration().automatic_import_allowed)

    def test_grant_for_fourth_slot_leaves_other_scopes_unverified(self):
        slots = MailboxConfiguration.Slot
        second = store_mailbox(slots.SECOND, mailbox="INBOX")
        third = store_mailbox(slots.THIRD, mailbox="ARCHIVE")
        fourth = store_mailbox(slots.FOURTH, mailbox="OTHER")
        self.assertFalse(load_configuration(fourth.pk).automatic_import_allowed)

        response = self.client.post(self.url, trust_payload(fourth), secure=True)

        self.assertRedirects(response, reverse("mailbox", fragment="import-approval-4"), fetch_redirect_response=False)
        self.assertTrue(load_configuration(fourth.pk).automatic_import_allowed)
        for slot in (second.pk, third.pk, slots.FIRST):
            self.assertFalse(load_configuration(slot).automatic_import_allowed)

    def test_delegated_editor_has_no_import_approval_control_or_write_permission(self):
        editor = get_user_model().objects.create_user("fixture-mail-editor", password=PASSWORD)
        editor.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="accounts", codename__in=["edit_mailbox", "edit_bookings"],
        ))
        self.client.force_login(editor)
        self.assertNotContains(self.client.get(reverse("mailbox"), secure=True), "Importordner freigeben")
        self.assertEqual(self.submit().status_code, 403)
        self.assertFalse(MailboxImportPolicy.objects.exists())

    def test_revoke_overrides_existing_server_fallback_without_affecting_the_other_slot(self):
        second = store_mailbox(
            MailboxConfiguration.Slot.SECOND, username="other@example.invalid",
        )
        with override_settings(
            BMS_IMAP_TRUSTED_SOURCE_A=trust_payload(self.record)["source"],
            BMS_IMAP_TRUSTED_SOURCE_B=trust_payload(second)["source"],
        ):
            first = load_configuration()
            self.assertTrue(first.automatic_import_allowed)
            self.assertTrue(load_configuration(second.pk).automatic_import_allowed)
            self.assertEqual(self.submit("revoke").status_code, 302)
            self.assertFalse(load_configuration().automatic_import_allowed)
            self.assertTrue(load_configuration(second.pk).automatic_import_allowed)

            with (
                patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(inbox_with_new_mail())),
                self.assertRaises(ImapSyncError),
            ):
                sync_mailbox(first)
            self.assertFalse(MailReceipt.objects.exists())
            self.assertFalse(EmailEvent.objects.exists())

        with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(inbox_with_new_mail())):
            self.assertEqual(sync_mailbox(load_configuration()).unverified, 1)
        self.assertEqual(MailReceipt.objects.get().outcome, MailReceipt.Outcome.UNVERIFIED)
        self.assertFalse(CourseSeat.objects.exists())

    def test_switching_needs_new_approval_and_invalidates_open_forms(self):
        payload = trust_payload(self.record)
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(self.client.post(self.url, payload, secure=True).status_code, 409)
        self.assertTrue(load_configuration().automatic_import_allowed)
        for folder in ("OTHER", self.record.mailbox):
            self.assertEqual(self.client.post(
                reverse("mailbox"), MAILBOX | {"mailbox": folder, "password": "fixture-imap-password"},
                secure=True,
            ).status_code, 302)
            self.assertFalse(load_configuration().automatic_import_allowed)
        self.assertEqual(self.client.post(self.url, payload, secure=True).status_code, 409)

    def test_unverified_receipt_stays_unverified_after_grant_and_only_new_mail_imports(self):
        with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(inbox_with_new_mail())):
            self.assertEqual(sync_mailbox(load_configuration()).unverified, 1)
        first = MailReceipt.objects.get()
        self.assertEqual(self.submit().status_code, 302)
        self.assertEqual(self.client.post(reverse("mail_receipt_recheck", args=[first.pk]), secure=True).status_code, 302)
        self.assertFalse(ContactReplayJob.objects.exists())
        with patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(inbox_with_new_mail(uid=2))):
            self.assertEqual(sync_mailbox(load_configuration()).processed, 1)
        first.refresh_from_db()
        self.assertFalse(first.trusted_delivery)
        self.assertIsNone(first.event_id)
        self.assertTrue(MailReceipt.objects.get(uid=2).trusted_delivery)

    def test_pause_invalidates_previous_worker_snapshot_and_existing_replay_job(self):
        self.assertEqual(self.submit().status_code, 302)
        config = load_configuration()
        MailboxCursor.objects.create(source_id=config.source_id, uid_validity=11, last_uid=1)
        job = queue_contact_replay()
        paused = MAILBOX | {"enabled": "", "password": ""}
        self.assertEqual(self.client.post(reverse("mailbox"), paused, secure=True).status_code, 302)
        self.assertIsNone(load_configuration())
        self.assertEqual(self.client.post(
            reverse("mailbox"), MAILBOX | {"password": ""}, secure=True,
        ).status_code, 302)
        with patch("mailimport.imap_sync._open_mailbox") as connect:
            failed = process_contact_replay()
            self.assertEqual(failed.pk, job.pk)
            self.assertEqual(failed.status, ContactReplayJob.Status.FAILED)
            connect.assert_not_called()
        self.assertTrue(load_configuration().automatic_import_allowed)
        self.assertEqual(self.submit("revoke").status_code, 302)
        with self.assertRaises(ContactReplayError):
            queue_contact_replay()


@override_settings(HTTPS=True, BMS_PRODUCTION=True, BMS_IMAP_TRUSTED_SOURCE_A="")
class MailboxPolicyConcurrencyTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_revocation_commits_while_the_worker_is_fetching_and_reverts_its_batch(self):
        user = get_user_model().objects.create_superuser("fixture-admin", password=PASSWORD)
        client = Client()
        client.force_login(user)
        record = store_mailbox()
        url = reverse("mailbox_trust")
        self.assertEqual(client.post(url, trust_payload(record), secure=True).status_code, 302)
        config = load_configuration()
        fetching, resume = Event(), Event()
        inbox = inbox_with_new_mail()
        responses = inbox.uid.side_effect

        def wait_in_fetch(command, *args):
            if command == "FETCH" and args[-1] == "(UID BODY.PEEK[])":
                fetching.set()
                if not resume.wait(5):
                    raise TimeoutError
            return next(responses)

        inbox.uid.side_effect = wait_in_fetch

        def poll():
            try:
                return sync_mailbox(config)
            finally:
                connections.close_all()

        with (
            patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(inbox)),
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            running = executor.submit(poll)
            try:
                self.assertTrue(fetching.wait(5))
                self.assertEqual(client.post(url, trust_payload(record, "revoke"), secure=True).status_code, 302)
            finally:
                resume.set()
            with self.assertRaises(ImapSyncError):
                running.result(timeout=5)

        self.assertFalse(MailReceipt.objects.exists())
        self.assertFalse(CourseSeat.objects.exists())
