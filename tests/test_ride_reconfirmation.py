"""Reinstating one cancelled booking must never reopen its original access."""

from datetime import timedelta
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    BookingHistory, BookingStatus, CourseSeat, EmailEvent, Participant, RideCase, RideMailDelivery, RideNotice, RideParticipation,
)
from bookings.ride_activity import ride_activity
from bookings.ride_history import ride_history_metrics
from bookings.ride_mail import deliver_ride_mail, queue_ride_resend
from bookings.ride_participation import (
    active_participation, participation_for_code, portal_overview, record_ride_reply, run_automatic_ride_inquiries,
    set_ride_automation, start_ride_inquiry,
)
from bookings.ride_plan import ride_inquiry_plan
from bookings.rides_matching import sync_ride_cases
from bookings.services import ingest
from mailimport import outbound
from tests.test_participant_identity import booking_mail
from tests.test_reconciliation import eml
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True, BMS_PRODUCTION=True, RIDE_PORTAL_HOST="mitfahren.example.test")
class RideReconfirmationTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.send = self.enterContext(patch.object(outbound, "send_ride_mail"))
        for flag in ("outbound_enabled", "outbound_automation_enabled"):
            self.enterContext(patch.object(outbound, flag, return_value=True))
        self.now = timezone.localtime()
        monday = self.now + timedelta(days=14 - self.now.weekday())
        self.period = f"{monday:%d.%m.%Y} 09:45 Uhr – {monday + timedelta(days=4):%d.%m.%Y} 15:00 Uhr"
        self.mail = booking_mail(
            kind="confirmation", address="alex.beispiel@example.org", reference="TEST-45", period=self.period,
        )
        self.seat = ingest(self.mail, occurred_at=self.now - timedelta(days=4)).seat
        self.partner = CourseSeat.objects.create(
            session=self.seat.session, status=BookingStatus.CONFIRMED,
            participant=Participant.objects.create(name="Kim Test", email="kim@example.org"),
        )
        sync_ride_cases()
        self.case = RideCase.objects.get()
        self.assertEqual(start_ride_inquiry(self.case.pk), 2)
        self.old = self.case.participation_requests.get(seat=self.seat)
        self.peer = self.case.participation_requests.get(seat=self.partner)

    def cancel(self, *, timed=True):
        return ingest(
            eml("Stornierung", reference="TEST-45", period=self.period),
            occurred_at=self.now - timedelta(days=2) if timed else None,
        )

    def confirm(self, *, timed=True):
        return ingest(
            b"X-Fixture: new-confirmation\r\n" + self.mail, occurred_at=self.now if timed else None,
        )

    def approve(self, event, action, field):
        url = reverse("review_detail", args=[event.pk])
        response = self.client.get(url, {"aktion": action}, secure=True)
        value = response.context["form"][field].value()
        self.assertTrue(value)
        return url, {"action": action, field: value, "confirm": "on"}

    def yes(self, entry):
        return record_ride_reply(
            entry.pk, entry.token_digest, answer="yes", channels=["call"],
            phone="01234 1234567", brigade="Beispieldorf", consent=True,
        )

    def test_strictly_newer_verified_confirmation_invites_only_returning_person(self):
        self.assertEqual(deliver_ride_mail(), 2)
        body = next(call.kwargs["body"] for call in self.send.call_args_list if call.kwargs["recipient"] == self.old.email)
        code = body.split("/teilnahme/#")[1].splitlines()[0]
        self.assertEqual(participation_for_code(code), self.old)
        self.yes(self.old)
        self.yes(self.peer)
        self.assertEqual(len(portal_overview(self.peer)[1]), 1)
        self.assertEqual(self.cancel().seat.status, BookingStatus.CANCELLED)
        self.old.refresh_from_db()
        self.assertIsNotNone(self.old.retired_at)
        self.assertIsNone(self.old.consented_at)
        self.assertEqual((self.old.brigade, self.old.phone, self.old.channels), ("", "", []))
        self.assertFalse(self.old.notices.filter(deliveries__status="pending").exists())
        self.assertTrue(self.peer.notices.filter(kind=RideNotice.Kind.WITHDRAWAL).exists())
        self.assertEqual(self.confirm().seat.status, BookingStatus.CONFIRMED)
        sync_ride_cases()
        plan = ride_inquiry_plan(self.case)
        self.assertEqual(plan.recipient_count, 1)
        self.assertEqual([r.seat.pk for r in plan.rows if r.eligible and r.reinvitation], [self.seat.pk])
        set_ride_automation(True)
        self.assertEqual(run_automatic_ride_inquiries(), 1)
        self.assertEqual(run_automatic_ride_inquiries(), 0)
        new = self.case.participation_requests.get(seat=self.seat, retired_at=None)
        self.assertNotEqual(new.pk, self.old.pk)
        self.assertNotEqual(new.token_digest, self.old.token_digest)
        self.assertEqual(new.answer, RideParticipation.Answer.PENDING)
        self.assertIsNone(new.consented_at)
        self.assertIsNone(participation_for_code(code))
        self.assertIsNone(active_participation(self.old.pk, self.old.token_digest))
        with self.assertRaises(ValueError):
            self.yes(self.old)
        with self.assertRaises(ValueError):
            queue_ride_resend(self.old.notices.get(kind=RideNotice.Kind.INVITATION).pk)
        self.assertEqual(portal_overview(self.peer)[1], [])
        self.assertEqual(ride_history_metrics(RideCase.objects.all())["yes"], 1)
        self.assertIn("Teilnahme nach Stornierung beendet", [r.label for r in ride_activity(self.case, show_replies=True)["events"]])
        self.assertEqual(self.peer.notices.filter(kind=RideNotice.Kind.INVITATION).count(), 1)
        deliver_ride_mail()
        self.yes(new)
        self.assertEqual(len(portal_overview(self.peer)[1]), 1)

    def test_untimed_confirmation_needs_explicit_review_and_new_permission(self):
        event = self.cancel(timed=False)
        url, data = self.approve(event, "apply_cancellation", "cancellation_snapshot")
        self.assertEqual(self.client.post(url, data, secure=True).status_code, 302)
        event = self.confirm(timed=False)
        self.assertEqual(event.review_reason, EmailEvent.ReviewReason.PROTECTED_STATUS)
        url, data = self.approve(event, "reconfirm", "reconfirmation_snapshot")
        tampered = self.client.post(url, data | {"reconfirmation_snapshot": "x"}, secure=True)
        self.assertContains(tampered, "Buchung hat sich geändert")
        self.seat.refresh_from_db()
        self.assertEqual(self.seat.status, BookingStatus.CANCELLED)
        self.assertEqual(self.client.post(url, data, secure=True).status_code, 302)
        self.assertEqual(self.client.post(url, data, secure=True).status_code, 409)
        event.refresh_from_db()
        self.assertEqual(event.review_resolution, EmailEvent.ReviewResolution.RECONFIRMED)
        self.assertEqual(event.seat.status, BookingStatus.CONFIRMED)
        sync_ride_cases()
        self.assertEqual(run_automatic_ride_inquiries(), 0)
        page = self.client.post(reverse("ride_live_inquiry_start", args=[self.case.pk]), secure=True)
        self.assertContains(page, "Neue Einladung nach Stornierung")
        self.send.assert_not_called()

    def test_cancellation_during_backlog_requeues_unattempted_peer_exactly_once(self):
        self.cancel()
        sync_ride_cases()
        self.assertEqual(deliver_ride_mail(), 0)
        self.assertEqual(RideMailDelivery.objects.filter(status="cancelled").count(), 2)
        self.confirm()
        sync_ride_cases()
        set_ride_automation(True)
        self.assertEqual(run_automatic_ride_inquiries(), 2)
        self.assertEqual(deliver_ride_mail(), 2)
        self.assertEqual(run_automatic_ride_inquiries(), 0)
        self.assertEqual(self.peer.notices.get(kind="invitation").deliveries.count(), 2)
        self.assertEqual(self.send.call_count, 2)

    def test_stale_review_and_review_only_account_cannot_restore(self):
        self.cancel()
        event = self.confirm(timed=False)
        url, data = self.approve(event, "reconfirm", "reconfirmation_snapshot")
        user = get_user_model().objects.create_user("review-only")
        user.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="edit_review"))
        reader = self.client_class()
        reader.force_login(user)
        reader.post(url, data, secure=True)
        self.seat.refresh_from_db()
        self.assertEqual(self.seat.status, BookingStatus.CANCELLED)
        self.seat.participant.name = "Person geändert"
        self.seat.participant.save()
        self.client.post(url, data, secure=True)
        self.seat.refresh_from_db()
        self.assertEqual(self.seat.status, BookingStatus.CANCELLED)
        self.send.assert_not_called()

    def test_older_confirmation_does_not_restore_access(self):
        self.cancel()
        ingest(b"X-Fixture: late\r\n" + self.mail, occurred_at=self.now - timedelta(days=3))
        self.seat.refresh_from_db()
        self.assertEqual(self.seat.status, BookingStatus.CANCELLED)
        self.assertIsNone(active_participation(self.old.pk, self.old.token_digest))
        self.assertEqual(self.case.participation_requests.count(), 2)

    def test_existing_reconfirmed_booking_retires_access_at_migration_without_sending(self):
        # Before 0.46 a cancelled & subsequently confirmed seat could still
        # have a participation, even if its old access had been expired.
        self.yes(self.old)
        for previous, status in (
            (BookingStatus.CONFIRMED, BookingStatus.CANCELLED),
            (BookingStatus.CANCELLED, BookingStatus.CONFIRMED),
        ):
            BookingHistory.objects.create(
                seat=self.seat, previous_participant=self.seat.participant,
                participant=self.seat.participant, previous_status=previous, status=status,
            )
        migration = import_module("bookings.migrations.0029_fresh_ride_participation")
        migration.retire_previous_cancellations(apps, SimpleNamespace(connection=connection))
        self.old.refresh_from_db()
        self.assertIsNotNone(self.old.retired_at)
        self.assertIsNone(self.old.consented_at)
        self.assertIsNone(active_participation(self.old.pk, self.old.token_digest))
        self.assertEqual(self.old.notices.get(kind="invitation").deliveries.get().status, "cancelled")
        self.assertEqual(self.peer.notices.get(kind="invitation").deliveries.get().status, "pending")
        self.assertEqual(ride_inquiry_plan(self.case).recipient_count, 1)
        self.send.assert_not_called()

    def test_never_automatically_requeue_an_uncertain_invitation(self):
        self.send.side_effect = outbound.SMTPDeliveryUncertain()
        self.assertEqual(deliver_ride_mail(), 0)
        self.cancel()
        self.confirm()
        sync_ride_cases()
        set_ride_automation(True)
        self.assertEqual(run_automatic_ride_inquiries(), 1)
        self.assertEqual(self.peer.notices.get(kind="invitation").deliveries.count(), 1)
        self.assertEqual(run_automatic_ride_inquiries(), 0)
