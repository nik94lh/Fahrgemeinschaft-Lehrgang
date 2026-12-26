"""Invitation safety around IMAP batches, approvals and changes since scheduling."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from bookings.models import (
    BookingStatus, Course, CourseSeat, CourseSession, EmailEvent, Participant, RideCase, RideMailDelivery, RideNotice, School,
)
from bookings.ride_mail import (
    deliver_ride_mail, invitations_waiting_for_import, queue_ride_access_request, queue_ride_resend,
)
from bookings.ride_participation import set_ride_automation, start_ride_inquiry
from bookings.rides_matching import sync_ride_cases
from mailimport import outbound
from mailimport.imap_sync import ImapConfig, ImapSyncError, SyncSummary
from mailimport.models import MailApproval, MailReceipt, MailboxConfiguration, MailboxCursor


COMMAND = "mailimport.management.commands.sync_mailbox"
Status = RideMailDelivery.Status
Kind = RideNotice.Kind


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test", BMS_PRODUCTION=True)
class InvitationDispatchTests(TestCase):
    def setUp(self):
        super().setUp()
        self.send = self.enterContext(patch.object(outbound, "send_ride_mail"))
        self.enterContext(patch.object(outbound, "outbound_enabled", return_value=True))
        self.enterContext(patch.object(outbound, "outbound_automation_enabled", return_value=True))
        self.config = ImapConfig("mail.example.org", 993, "synthetic", "")
        start = timezone.now() + timedelta(days=5)
        session = CourseSession.objects.create(
            course=Course.objects.create(name="Übung"), school=School.WUERZBURG,
            starts_at=start, ends_at=start + timedelta(hours=5),
        )
        for index in (1, 2):
            person = Participant.objects.create(name=f"Person {index}", email=f"person{index}@example.org")
            CourseSeat.objects.create(participant=person, session=session, status=BookingStatus.CONFIRMED)
        sync_ride_cases()
        self.case = RideCase.objects.get()
        self.invites = RideMailDelivery.objects.filter(notice__kind=Kind.INVITATION)

    def cycle(self, result):
        with (
            patch(f"{COMMAND}.load_configuration", side_effect=[None, self.config, None, None]),
            patch(f"{COMMAND}.sync_mailbox", side_effect=[result]),
            patch(f"{COMMAND}.sleep", side_effect=KeyboardInterrupt),
        ):
            call_command("sync_mailbox", watch=True, stdout=StringIO(), stderr=StringIO())

    def test_auto_inquiries_only_created_after_complete_poll_and_only_once(self):
        set_ride_automation(True)
        for incomplete in (ImapSyncError("Abruf fehlgeschlagen"), SyncSummary(1, 0, True)):
            self.cycle(incomplete)
            self.send.assert_not_called()
            self.assertFalse(self.case.participation_requests.exists())
        self.cycle(SyncSummary(1, 0, False))
        self.cycle(SyncSummary(0, 0, False))
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.invites.filter(status=Status.SENT).count(), 2)

    def test_standalone_command_and_incomplete_batches_leave_manual_invitations_untouched(self):
        self.assertEqual(start_ride_inquiry(self.case.pk), 2)
        call_command("send_ride_mail", stdout=StringIO())
        for incomplete in (SyncSummary(1, 0, True), ImapSyncError("Abruf fehlgeschlagen")):
            self.cycle(incomplete)
            self.send.assert_not_called()
            self.assertEqual(self.invites.filter(status=Status.PENDING, claimed_at__isnull=True).count(), 2)

        # The next batch contained a cancellation. There is no longer a match for either participant.
        CourseSeat.objects.filter(pk=self.case.seats.last().pk).update(status=BookingStatus.CANCELLED)
        self.cycle(SyncSummary(1, 0, False))
        self.send.assert_not_called()
        self.assertEqual(self.invites.filter(status=Status.CANCELLED).count(), 2)

    def test_resend_waits_while_access_request_is_still_delivered(self):
        start_ride_inquiry(self.case.pk)
        self.assertEqual(deliver_ride_mail(), 2)
        self.send.reset_mock()
        notice = self.invites.first().notice
        retry = queue_ride_resend(notice.pk)
        queue_ride_access_request(notice.participation.email)
        self.cycle(SyncSummary(5, 0, True))
        retry.refresh_from_db()
        self.assertEqual(retry.status, Status.PENDING)
        self.assertEqual(RideMailDelivery.objects.get(notice__kind=Kind.ACCESS).status, Status.SENT)
        self.send.assert_called_once()
        self.cycle(SyncSummary(1, 0, False))
        retry.refresh_from_db()
        self.assertEqual(retry.status, Status.SENT)
        self.assertEqual(self.send.call_count, 2)

    def test_recheck_peer_before_smtp_even_before_next_match_refresh(self):
        start_ride_inquiry(self.case.pk)
        self.assertEqual(deliver_ride_mail(), 2)
        self.send.reset_mock()
        notice = self.invites.first().notice
        retry = queue_ride_resend(notice.pk)
        self.case.seats.exclude(pk=notice.participation.seat_id).update(status=BookingStatus.CANCELLED)
        self.assertEqual(deliver_ride_mail(), 0)
        self.send.assert_not_called()
        retry.refresh_from_db()
        self.assertEqual(retry.status, Status.CANCELLED)

    def test_new_review_removes_the_address_even_if_two_other_bookings_still_match(self):
        session = self.case.seats.first().session
        person = Participant.objects.create(name="Person 3", email="person3@example.org")
        seat = CourseSeat.objects.create(participant=person, session=session, status=BookingStatus.CONFIRMED)
        sync_ride_cases()
        self.assertEqual(start_ride_inquiry(self.case.pk), 3)
        EmailEvent.objects.create(sha256="e" * 64, seat=seat, state=EmailEvent.State.NEEDS_REVIEW)
        self.assertEqual(deliver_ride_mail(), 2)
        self.assertEqual(self.invites.get(notice__participation__seat=seat).status, Status.CANCELLED)
        self.assertNotIn(person.email, [call.kwargs["recipient"] for call in self.send.call_args_list])

    def test_approval_submitted_during_batch_pauses_next_invitation_without_consuming_code(self):
        start_ride_inquiry(self.case.pk)
        receipt = MailReceipt.objects.create(
            source_id=self.config.source_id, uid_validity=1, uid=1, outcome=MailReceipt.Outcome.UNVERIFIED,
        )

        def queue_approval(**kwargs):
            MailApproval.objects.create(receipt=receipt)

        self.send.side_effect = queue_approval
        self.assertEqual(deliver_ride_mail(), 1)
        self.assertTrue(invitations_waiting_for_import())
        waiting = self.invites.get(status=Status.PENDING)
        self.assertIsNone(waiting.claimed_at)
        self.assertIsNone(waiting.access_code_digest)
        self.assertEqual(deliver_ride_mail(), 0)
        self.send.side_effect = None
        MailApproval.objects.update(status=MailApproval.Status.COMPLETED)
        self.assertEqual(deliver_ride_mail(), 1)
        self.assertEqual(self.send.call_count, 2)

    def test_latest_status_applies_only_to_enabled_inboxes(self):
        inbox = MailboxConfiguration.objects.create(
            host=self.config.host, username=self.config.username, port=self.config.port,
            mailbox=self.config.mailbox, enabled=True,
        )
        self.assertTrue(invitations_waiting_for_import())
        cursor = MailboxCursor.objects.create(
            source_id=self.config.source_id, last_sync_at=timezone.now(), last_sync_ok=True, last_has_more=True,
        )
        self.assertTrue(invitations_waiting_for_import())
        cursor.last_has_more = False
        cursor.save()
        self.assertFalse(invitations_waiting_for_import())
        cursor.last_sync_ok = False
        cursor.save()
        self.assertTrue(invitations_waiting_for_import())
        inbox.enabled = False
        inbox.save()
        self.assertFalse(invitations_waiting_for_import())
