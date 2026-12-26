from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, RideConfiguration,
    RideMailDelivery, RideNotice, School,
)
from bookings.ride_mail import can_resend_ride_notice, deliver_ride_mail, queue_ride_resend
from bookings.ride_participation import participation_for_code, record_ride_reply, start_ride_inquiry
from bookings.ride_reminders import queue_due_reminders
from bookings.rides_matching import sync_ride_cases
from mailimport import outbound
from mailimport.imap_sync import ImapConfig, ImapSyncError, SyncSummary

COMMAND = "mailimport.management.commands.sync_mailbox"
Status = RideMailDelivery.Status
Kind = RideNotice.Kind
SETTINGS = dict(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test", BMS_PRODUCTION=True)


class ReminderSetup:
    def setUp(self):
        super().setUp()
        self.send = self.enterContext(patch.object(outbound, "send_ride_mail"))
        self.automation = self.enterContext(patch.object(outbound, "outbound_automation_enabled", return_value=True))
        self.enterContext(patch.object(outbound, "outbound_enabled", return_value=True))
        self.config = RideConfiguration.objects.create(automatic_inquiries=True, reminders_enabled=True)
        self.now = timezone.now()
        local = timezone.localtime(self.now)
        monday = (local + timedelta(days=14 - local.weekday())).replace(hour=9, minute=0)
        session = CourseSession.objects.create(
            course=Course.objects.create(name="Übung"), school=School.WUERZBURG,
            starts_at=monday, ends_at=monday + timedelta(days=3),
        )
        for n in (1, 2):
            person = Participant.objects.create(name=f"Person {n}", email=f"person{n}@example.org")
            CourseSeat.objects.create(participant=person, session=session, status=BookingStatus.CONFIRMED)
        sync_ride_cases()
        self.case = RideCase.objects.get()
        self.assertEqual(start_ride_inquiry(self.case.pk, automatic=True), 2)
        self.assertEqual(deliver_ride_mail(), 2)
        self.send.reset_mock()
        self.first, self.second = self.case.participation_requests.order_by("pk")
        self.sent_at = self.now - timedelta(days=3)
        self.invitations = RideMailDelivery.objects.filter(notice__kind=Kind.INVITATION)
        self.invitations.update(finished_at=self.sent_at)
        self.reminders = RideMailDelivery.objects.filter(notice__kind=Kind.REMINDER)

    def answer(self, person, answer):
        return record_ride_reply(person.pk, person.token_digest, answer=answer, channels=["email"], consent=True)


@override_settings(**SETTINGS)
class RideReminderTests(ReminderSetup, TestCase):
    def test_once_from_confirmed_delivery_with_editable_copy_and_new_access(self):
        self.answer(self.first, "yes")
        self.config.text_overrides = {"reminder": {"body": "Gib uns gern kurz Bescheid."}}
        self.config.save()
        self.assertEqual(queue_due_reminders(now=self.now - timedelta(seconds=1)), 0)
        self.assertEqual(queue_due_reminders(now=self.now), 1)
        self.assertEqual(queue_due_reminders(), 0)
        self.assertEqual(deliver_ride_mail(), 1)
        self.assertEqual(queue_due_reminders(), 0)
        self.assertEqual(deliver_ride_mail(), 0)
        self.send.assert_called_once()
        mail = self.send.call_args.kwargs
        self.assertEqual(mail["recipient"], self.second.email)
        self.assertIn("Erinnerung", mail["subject"])
        self.assertIn("Gib uns gern kurz Bescheid.", mail["body"])
        self.assertNotIn(self.first.email, mail["body"])
        code = mail["body"].split("https://mitfahren.example.test/teilnahme/#")[1].splitlines()[0]
        self.assertEqual(participation_for_code(code), self.second)
        notice = self.reminders.get().notice
        self.assertFalse(can_resend_ride_notice(notice))
        with self.assertRaises(ValueError):
            queue_ride_resend(notice.pk)

    def test_switch_automation_and_smtp_are_required_also_after_queueing(self):
        for setting in ("reminders_enabled", "automatic_inquiries"):
            RideConfiguration.objects.update(**{setting: False})
            self.assertEqual(queue_due_reminders(), 0)
            RideConfiguration.objects.update(**{setting: True})
        self.automation.return_value = False
        self.assertEqual(queue_due_reminders(), 0)
        self.automation.return_value = True
        self.assertEqual(queue_due_reminders(), 2)
        self.automation.return_value = False
        self.assertEqual(deliver_ride_mail(), 0)
        self.assertEqual(self.reminders.filter(status=Status.CANCELLED).count(), 2)
        self.send.assert_not_called()

    def test_never_assume_unsent_failed_or_uncertain_mail_reached_recipient(self):
        for state in (Status.PENDING, Status.CANCELLED, Status.FAILED, Status.UNCERTAIN, Status.SENDING):
            self.invitations.update(status=state)
            self.assertEqual(queue_due_reminders(), 0)
        self.invitations.update(status=Status.SENT)
        self.assertEqual(queue_due_reminders(now=self.case.earliest), 0)
        self.send.assert_not_called()

    def test_last_manual_invitation_restarts_delay(self):
        self.answer(self.second, "yes")
        queue_ride_resend(self.first.notices.get(kind=Kind.INVITATION).pk)
        self.assertEqual(queue_due_reminders(), 0)
        self.assertEqual(deliver_ride_mail(), 1)
        self.assertEqual(queue_due_reminders(), 0)

    def test_no_reminder_when_last_possible_peer_declines_before_sending(self):
        self.assertEqual(queue_due_reminders(), 2)
        self.answer(self.first, "no")
        self.assertEqual(deliver_ride_mail(), 0)
        self.assertEqual(self.reminders.filter(status=Status.CANCELLED).count(), 2)
        self.send.assert_not_called()

    def test_recheck_reply_and_cancellation_before_sending(self):
        self.assertEqual(queue_due_reminders(), 2)
        self.answer(self.first, "yes")
        CourseSeat.objects.filter(pk=self.second.seat_id).update(status=BookingStatus.CANCELLED)
        self.assertEqual(deliver_ride_mail(), 0)
        self.send.assert_not_called()

    def test_no_reminder_for_a_removed_case_or_failed_attempt(self):
        RideCase.objects.update(removed_at=self.now)
        self.assertEqual(queue_due_reminders(), 0)
        RideCase.objects.update(removed_at=None)
        self.assertEqual(queue_due_reminders(), 2)
        self.send.side_effect = outbound.SMTPDeliveryUncertain()
        self.assertEqual(deliver_ride_mail(), 0)
        self.assertEqual(queue_due_reminders(), 0)
        self.assertEqual(self.reminders.filter(status=Status.UNCERTAIN).count(), 2)

    def test_standalone_sender_cannot_skip_sync_checks(self):
        self.assertEqual(queue_due_reminders(), 2)
        call_command("send_ride_mail", stdout=StringIO())
        self.send.assert_not_called()
        self.assertEqual(self.reminders.filter(status=Status.PENDING).count(), 2)

    def test_only_pre_smtp_cancellations_can_be_rescheduled_after_delay_change(self):
        self.assertEqual(queue_due_reminders(), 2)
        RideConfiguration.objects.update(reminder_after_days=4)
        self.assertEqual(deliver_ride_mail(), 0)
        self.assertEqual(queue_due_reminders(), 0)
        self.invitations.update(finished_at=self.sent_at - timedelta(days=1))
        self.assertEqual(queue_due_reminders(), 2)
        self.send.side_effect = [None, outbound.SMTPDeliveryError()]
        self.assertEqual(deliver_ride_mail(), 1)
        self.assertEqual(queue_due_reminders(), 0)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(RideNotice.objects.filter(kind=Kind.REMINDER).count(), 2)

    def test_worker_defers_queued_reminders_until_import_catches_up(self):
        self.assertEqual(queue_due_reminders(), 2)
        config = ImapConfig("mail.example.org", 993, "synthetic", "")
        for sync in (ImapSyncError("Abruf fehlgeschlagen"), SyncSummary(1, 0, True), SyncSummary(0, 0, False)):
            with (
                patch(f"{COMMAND}.load_configuration", side_effect=[config, None, None, None]),
                patch.object(ImapConfig, "automatic_import_allowed", True),
                patch(f"{COMMAND}.sync_mailbox", side_effect=[sync]),
                patch(f"{COMMAND}.sleep", side_effect=KeyboardInterrupt),
            ):
                call_command("sync_mailbox", watch=True, stdout=StringIO(), stderr=StringIO())
            if not isinstance(sync, SyncSummary) or sync.has_more:
                self.send.assert_not_called()
        self.assertEqual(self.send.call_count, 2)

    def test_admin_can_turn_off_queued_reminders_without_touching_lead_time(self):
        self.assertEqual(queue_due_reminders(), 2)
        url = reverse("workspace_settings")
        self.client.force_login(get_user_model().objects.create_superuser("leitung"))
        data = {"action": "reminders", "reminder_after_days": 4}
        self.assertEqual(self.client.post(url, data, secure=True).status_code, 302)
        self.config.refresh_from_db()
        self.assertFalse(self.config.reminders_enabled)
        self.assertEqual(self.config.reminder_after_days, 4)
        self.assertTrue(self.config.automatic_inquiries)
        self.assertEqual(self.config.lead_days, 14)
        self.assertEqual(self.reminders.filter(status=Status.CANCELLED).count(), 2)
        self.assertEqual(deliver_ride_mail(), 0)


@override_settings(**SETTINGS)
class ReminderSettingsTests(TestCase):
    def test_admin_switch_defaults_off_and_saves_independently_on_https(self):
        admin = get_user_model().objects.create_superuser("leitung")
        self.client.force_login(admin)
        url = reverse("workspace_settings")
        page = self.client.get(url, secure=True)
        self.assertContains(page, 'name="reminders_enabled"')
        self.assertFalse(page.context["reminders"].initial["reminders_enabled"])
        self.assertEqual(page.context["reminders"].initial["reminder_after_days"], 3)
        data = {"action": "reminders", "reminders_enabled": "on", "reminder_after_days": 5}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        csrf = Client(enforce_csrf_checks=True)
        csrf.force_login(admin)
        self.assertEqual(csrf.post(url, data, secure=True).status_code, 403)
        for invalid in ("", "abc", 0, 366):
            self.assertEqual(self.client.post(url, data | {"reminder_after_days": invalid}, secure=True).status_code, 400)
        self.assertFalse(RideConfiguration.objects.exists())
        self.assertEqual(self.client.post(url, data, secure=True).status_code, 302)
        self.assertContains(self.client.get(url, secure=True), "Pausiert")
        editor = get_user_model().objects.create_user("disposition")
        editor.user_permissions.add(Permission.objects.get(
            content_type__app_label="accounts", codename="edit_workspace_settings",
        ))
        self.client.force_login(editor)
        self.assertNotContains(self.client.get(url, secure=True), 'name="reminders_enabled"')
        self.assertEqual(self.client.post(url, data, secure=True).status_code, 403)
        self.assertEqual(self.client.post(url, {"lead_days": 12}, secure=True).status_code, 302)
        saved = RideConfiguration.objects.get()
        self.assertTrue(saved.reminders_enabled)
        self.assertEqual(saved.reminder_after_days, 5)
        self.assertEqual(saved.lead_days, 12)


@override_settings(**SETTINGS)
@skipUnlessDBFeature("has_select_for_update")
class ConcurrentReminderTests(ReminderSetup, TransactionTestCase):
    def test_two_workers_create_one_reminder_per_participation(self):
        barrier = Barrier(2)

        def worker():
            try:
                barrier.wait(timeout=10)
                return queue_due_reminders()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(lambda _: worker(), range(2))), 2)
        self.assertEqual(self.reminders.count(), 2)
