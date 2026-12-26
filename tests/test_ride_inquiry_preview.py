from datetime import timedelta
from time import time
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, RideMailDelivery,
    RideNotice, RideParticipation, School,
)
from bookings.ride_participation import set_ride_automation
from bookings.rides_matching import sync_ride_cases
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True, BMS_PRODUCTION=True, RIDE_PORTAL_HOST="mitfahren.example.test")
class RideInquiryPreviewTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("mailimport.outbound.outbound_enabled", return_value=True))
        self.send = self.enterContext(patch("mailimport.outbound.send_ride_mail"))
        start = timezone.localtime() + timedelta(days=8)
        self.session = CourseSession.objects.create(
            course=Course.objects.create(name="Übung <Süd>"), school=School.WUERZBURG,
            starts_at=start, ends_at=start + timedelta(hours=5),
        )
        self.first = self.seat(1)
        self.second = self.seat(2)
        self.cancelled = self.seat(3, status=BookingStatus.CANCELLED)
        sync_ride_cases()
        self.case = RideCase.objects.get()
        self.url = reverse("ride_live_inquiry_start", args=[self.case.pk])
        self.detail = reverse("ride_detail", args=[self.case.pk])

    def seat(self, number, *, status=BookingStatus.CONFIRMED):
        return CourseSeat.objects.create(
            session=self.session, status=status,
            participant=Participant.objects.create(name=f"Person {number}", email=f"person-{number}@example.org"),
        )

    def assert_no_inquiry(self):
        self.assertFalse(RideParticipation.objects.exists())
        self.assertFalse(RideMailDelivery.objects.exists())
        self.assertFalse(RideNotice.objects.exists())
        self.send.assert_not_called()

    def post(self, confirmation=None, *, url=None):
        data = {} if confirmation is None else {"confirmation": confirmation}
        return self.client.post(url or self.url, data, secure=True)

    def test_preview_is_read_only_scoped_and_preserves_filters(self):
        for url in (reverse("rides"), self.detail):
            page = self.client.get(url, secure=True)
            self.assertContains(page, self.url)
            self.assertContains(page, "Abfrage prüfen")
        with patch("bookings.ride_inquiry_views.invitations_waiting_for_import", return_value=True):
            preview = self.post(url=f"{self.url}?phase=ready&von=details&next=//other.example.org")
        self.assertContains(preview, "2 Einladungen vormerken")
        self.assertContains(preview, "Vorgemerkte Einladungen warten")
        self.assertContains(preview, "Übung &lt;Süd&gt;")
        self.assertContains(preview, self.first.participant.email)
        self.assertContains(preview, self.cancelled.participant.name)
        self.assertContains(preview, self.cancelled.get_status_display())
        self.assertNotContains(preview, self.cancelled.participant.email)
        self.assertNotContains(preview, "other.example.org")
        self.assertEqual(preview.context["back_url"], self.detail + "?phase=ready")
        self.assertIn("no-store", preview["Cache-Control"])
        self.assert_no_inquiry()
        confirmation = preview.context["confirmation"]
        self.assertEqual(self.post(confirmation, url=preview.context["submit_url"]).status_code, 302)
        self.assertEqual(RideMailDelivery.objects.count(), 2)
        self.send.assert_not_called()
        self.assertEqual(self.post(confirmation).status_code, 409)
        self.assertEqual(RideMailDelivery.objects.count(), 2)

    def test_change_between_preview_and_start_requires_a_fresh_confirmation(self):
        original = self.post().context["confirmation"]
        Participant.objects.filter(pk=self.first.participant_id).update(email="replacement@example.org")
        changed = self.post(original)
        self.assertContains(changed, "Vorschau ist nicht mehr aktuell", status_code=409)
        self.assertContains(changed, "replacement@example.org", status_code=409)
        extra = self.seat(4)
        sync_ride_cases()
        changed_again = self.post(changed.context["confirmation"])
        self.assertContains(changed_again, "3 Einladungen vormerken", status_code=409)
        self.assert_no_inquiry()
        self.assertEqual(self.post(changed_again.context["confirmation"]).status_code, 302)
        self.assertEqual(set(RideParticipation.objects.values_list("seat_id", flat=True)), {
            self.first.pk, self.second.pk, extra.pk,
        })

    def test_previous_contacts_and_newcomers_are_separated(self):
        self.post(self.post().context["confirmation"])
        self.seat(4)
        sync_ride_cases()
        preview = self.post()
        self.assertContains(preview, "Bereits eingeladen oder vorgemerkt", count=2)
        self.assertContains(preview, "1 Einladung vormerken")
        self.assertNotContains(preview, self.first.participant.email)
        self.assertEqual(RideMailDelivery.objects.count(), 2)

    def test_preview_bound_to_actor_and_does_not_confer_booking_rights(self):
        original = self.post().context["confirmation"]
        user = get_user_model().objects.create_user("disposition")
        user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="accounts", codename__in=("edit_rides", "start_ride_inquiry", "send_ride_mail"),
        ))
        self.client.force_login(user)
        wrong_actor = self.post(original)
        self.assertEqual(wrong_actor.status_code, 409)
        preview = self.post()
        self.assertContains(preview, self.first.participant.name)
        self.assertNotContains(preview, self.first.participant.email)
        self.assertNotContains(preview, self.cancelled.participant.name)
        self.assertTrue(preview.context["confirmation"])
        user.user_permissions.clear()
        self.assertEqual(self.post(preview.context["confirmation"]).status_code, 403)
        self.assert_no_inquiry()

    def test_invalid_or_expired_confirmation_and_changed_settings_are_safe(self):
        original = self.post().context["confirmation"]
        self.assertEqual(self.post(original + "x").status_code, 409)
        with patch("django.core.signing.time.time", return_value=time() + 901):
            self.assertEqual(self.post(original).status_code, 409)
        browser = self.authenticated_client(enforce_csrf_checks=True)
        self.assertEqual(browser.post(self.url, {"confirmation": original}, secure=True).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"confirmation": original}).status_code, 404)
        set_ride_automation(True)
        self.assertNotContains(self.client.get(self.detail, secure=True), self.url)
        self.assertEqual(self.post(original).status_code, 302)
        self.assert_no_inquiry()
