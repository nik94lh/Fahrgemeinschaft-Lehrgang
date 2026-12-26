from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import DatabaseError
from django.test import TestCase

from mailimport.models import WorkerStatus


COMMAND = "mailimport.management.commands.sync_mailbox"


class RideWorkerTests(TestCase):
    def test_watch_reconciles_ride_cases_even_without_active_imap(self):
        with (
            patch(f"{COMMAND}.load_configuration", return_value=None),
            patch(f"{COMMAND}.process_mail_approvals") as approve,
            patch(f"{COMMAND}.sync_ride_cases") as reconcile,
            patch(f"{COMMAND}.process_contact_replay") as replay,
            patch(f"{COMMAND}.deliver_ride_mail"),
            patch(f"{COMMAND}.sleep", side_effect=KeyboardInterrupt),
        ):
            call_command("sync_mailbox", watch=True, interval=75, stdout=StringIO())

        approve.assert_called_once_with()
        reconcile.assert_called_once_with()
        replay.assert_called_once_with()
        status = WorkerStatus.objects.get()
        self.assertIsNotNone(status.last_cycle_at)
        self.assertEqual(status.interval_seconds, 75)
        self.assertEqual(status.issues, [])

    def test_partial_cycle_records_only_stage_codes_and_survives_a_failed_slot(self):
        with (
            patch(f"{COMMAND}.load_configuration", side_effect=[None, ValueError("private"), None, None]),
            patch(f"{COMMAND}.process_mail_approvals", side_effect=DatabaseError),
            patch(f"{COMMAND}.run_automatic_ride_inquiries") as inquiries,
            patch(f"{COMMAND}.process_contact_replay", side_effect=DatabaseError),
            patch(f"{COMMAND}.deliver_ride_mail", side_effect=RuntimeError("private")),
            patch(f"{COMMAND}.sleep", side_effect=KeyboardInterrupt),
        ):
            call_command("sync_mailbox", watch=True, stderr=StringIO())
        status = WorkerStatus.objects.get()
        inquiries.assert_not_called()
        self.assertIsNotNone(status.last_match_at)
        self.assertGreaterEqual(status.last_cycle_at, status.last_match_at)
        self.assertEqual(status.issues, ["imap:2", "approval", "contacts", "smtp"])

    def test_automatic_inquiry_failure_holds_invitations_and_skips_reminder_preparation(self):
        with (
            patch(f"{COMMAND}.load_configuration", return_value=None),
            patch(f"{COMMAND}.run_automatic_ride_inquiries", side_effect=DatabaseError),
            patch(f"{COMMAND}.queue_due_reminders") as reminders,
            patch(f"{COMMAND}.deliver_ride_mail") as deliver,
            patch(f"{COMMAND}.sleep", side_effect=KeyboardInterrupt),
        ):
            call_command("sync_mailbox", watch=True, stderr=StringIO())
        self.assertEqual(WorkerStatus.objects.get().issues, ["inquiries"])
        reminders.assert_not_called()
        deliver.assert_called_once_with(defer_invitations=True)

    def test_watch_retries_a_failed_ride_sync_without_exposing_error_details(self):
        errors = StringIO()
        with (
            patch(f"{COMMAND}.load_configuration", return_value=None),
            patch(f"{COMMAND}.process_mail_approvals"),
            patch(f"{COMMAND}.sync_ride_cases", side_effect=[DatabaseError("internal detail"), None]) as reconcile,
            patch(f"{COMMAND}.process_contact_replay"),
            patch(f"{COMMAND}.deliver_ride_mail"),
            patch(f"{COMMAND}.sleep", side_effect=[None, KeyboardInterrupt]),
        ):
            call_command("sync_mailbox", watch=True, stderr=errors)

        self.assertEqual(reconcile.call_count, 2)
        self.assertIn("Abgleich der Fahrgemeinschaften ist fehlgeschlagen", errors.getvalue())
        self.assertNotIn("internal detail", errors.getvalue())
        self.assertEqual(WorkerStatus.objects.get().issues, [])
