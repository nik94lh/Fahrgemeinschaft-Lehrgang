from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, RideMailDelivery,
    RideNotice, RideReplyEvent, School,
)
from bookings.ride_activity import ride_activity
from bookings.ride_participation import record_ride_reply, start_ride_inquiry
from bookings.rides_matching import sync_ride_cases
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test", BMS_PRODUCTION=True)
class RideActivityTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        now = timezone.localtime()
        monday = (now + timedelta(days=14 - now.weekday())).replace(hour=9, minute=0)
        session = CourseSession.objects.create(
            course=Course.objects.create(name="Fiktiver Lehrgang"), school=School.WUERZBURG,
            starts_at=monday, ends_at=monday + timedelta(days=11, hours=5),
        )
        for i in range(2):
            person = Participant.objects.create(name=f"Person {i}", email=f"person{i}@example.org")
            CourseSeat.objects.create(session=session, participant=person, status=BookingStatus.CONFIRMED)
        sync_ride_cases()
        self.case, self.following = RideCase.objects.order_by("travel_date")
        self.url = reverse("ride_detail", args=[self.case.pk])
        with patch("mailimport.outbound.outbound_enabled", return_value=True):
            self.assertEqual(start_ride_inquiry(self.case.pk), 2)
        self.first, self.second = self.case.participation_requests.order_by("pk")
        RideNotice.objects.filter(participation__case=self.case).update(created_at=timezone.now())

    def labels(self, case=None):
        with self.assertNumQueries(1):
            activity = ride_activity(case or self.case, show_replies=True)
        return [event.label for event in activity["events"]]

    def test_correct_mail_dates_statuses_and_grouping(self):
        Kind, Status = RideNotice.Kind, RideMailDelivery.Status
        instant = timezone.now().replace(second=10, microsecond=0) + timedelta(minutes=5)
        prepared = instant - timedelta(seconds=5)
        RideNotice.objects.update(created_at=prepared)
        self.assertEqual(self.labels(), ["2 Einladungen vorbereitet", "Fahrgemeinschaft vorgeschlagen"])
        deliveries = RideMailDelivery.objects.all()
        deliveries.update(status=Status.SENT, finished_at=instant)
        reminder = RideNotice.objects.create(participation=self.first, kind=Kind.REMINDER)
        reminder_time = instant + timedelta(days=3)
        RideNotice.objects.filter(pk=reminder.pk).update(created_at=reminder_time)
        RideMailDelivery.objects.create(
            notice=reminder, status=Status.FAILED, finished_at=reminder_time + timedelta(seconds=1),
        )
        RideMailDelivery.objects.create(
            notice=reminder, status=Status.SENT, finished_at=reminder_time + timedelta(seconds=3),
        )
        access = RideNotice.objects.create(participation=self.first, kind=Kind.ACCESS)
        RideMailDelivery.objects.create(notice=access, status=Status.SENT, finished_at=reminder_time)
        self.assertEqual(self.labels(), [
            "Erinnerung versendet", "Erinnerung · Versand fehlgeschlagen", "Erinnerung vorgemerkt",
            "2 Einladungen versendet", "2 Einladungen vorbereitet", "Fahrgemeinschaft vorgeschlagen",
        ])
        self.assertEqual(ride_activity(self.case, show_replies=True)["events"][3].at, instant)
        self.assertEqual(self.labels(self.following), ["Fahrgemeinschaft vorgeschlagen"])

    def test_answer_changes_retain_original_times_and_no_contact_fields(self):
        for entry in (self.first, self.second):
            record_ride_reply(entry.pk, entry.token_digest, answer="yes", channels=["email"], consent=True)
        self.first.refresh_from_db()
        consent_time = self.first.answered_at
        record_ride_reply(
            self.first.pk, self.first.token_digest, answer="yes", channels=["email"], consent=True,
            brigade="Vertraulicher Beispielort",
        )
        self.first.refresh_from_db()
        self.assertEqual(self.first.answered_at, consent_time)
        self.assertFalse(RideReplyEvent.objects.exists())
        record_ride_reply(self.first.pk, self.first.token_digest, answer="no")
        self.assertEqual(RideReplyEvent.objects.get().answered_at, consent_time)
        labels = self.labels()
        self.assertIn("Zusage zurückgezogen", labels)
        self.assertTrue(any("Kontaktfreigabe" in label for label in labels))
        for headers in ({}, {"HTTP_X_BMS_LIVE": "1"}):
            response = self.client.get(self.url, secure=True, **headers)
            self.assertContains(response, 'id="ride-activity" data-live-preserve', count=1)
            timeline = response.content.decode().split('id="ride-activity"', 1)[1].split("</details>", 1)[0]
            self.assertIn("Zusage zurückgezogen", timeline)
            for private in (self.first.email, self.first.participant.name, self.first.token_digest, "Beispielort"):
                self.assertNotIn(private, timeline)

    def test_inspection_right_shows_current_activity_without_mail_controls_or_expired_history(self):
        self.client.force_login(self._reader("view_rides"))
        self.assertNotContains(self.client.get(self.url, secure=True), "Einladungen vorbereitet")
        self.client.force_login(self._reader("view_rides", "inspect_rides"))
        self.assertNotContains(self.client.get(self.url), "Einladungen vorbereitet")
        visible = self.client.get(self.url, secure=True)
        self.assertContains(visible, "Einladungen vorbereitet")
        self.assertNotContains(visible, 'id="ride-inquiries"')
        self.assertNotContains(visible, "Erneut senden")
        self.case.status = RideCase.Status.CLOSED
        self.case.save(update_fields=["status"])
        self.assertNotContains(self.client.get(self.url, secure=True), "Einladungen vorbereitet")

    def _reader(self, *rights):
        user = get_user_model().objects.create_user("-".join(rights))
        user.user_permissions.set(Permission.objects.filter(content_type__app_label="accounts", codename__in=rights))
        return user

    def test_legacy_and_deleted_records_only_show_dated_events(self):
        self.following.created_at = None
        self.following.save(update_fields=["created_at"])
        self.assertEqual(self.labels(self.following), [])
        page = self.client.get(reverse("ride_detail", args=[self.following.pk]), secure=True)
        self.assertContains(page, "Noch keine Aktivitäten erfasst.")
        self.following.ride_not_taken_at = timezone.now()
        self.following.removed_at = self.following.ride_not_taken_at + timedelta(minutes=5)
        self.assertEqual(self.labels(self.following), ["Vorschlag entfernt", "Fahrgemeinschaft nicht zustande gekommen"])
        self.first.seat.is_test = True
        self.first.seat.save(update_fields=["is_test"])
        self.assertEqual(self.labels(), ["Einladung vorbereitet", "Fahrgemeinschaft vorgeschlagen"])

    def test_older_events_are_bounded(self):
        instant = timezone.now()
        RideReplyEvent.objects.bulk_create([
            RideReplyEvent(participation=self.first, answer="yes", answered_at=instant + timedelta(minutes=i))
            for i in range(105)
        ])
        with self.assertNumQueries(1):
            activity = ride_activity(self.case, show_replies=True)
        self.assertTrue(activity["limited"])
        self.assertEqual(len(activity["events"]), activity["limit"])
        self.assertEqual(activity["events"][0].at, instant + timedelta(minutes=104))
