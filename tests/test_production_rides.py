from datetime import timedelta
from unittest.mock import patch

from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import BookingStatus, Carpool, Course, CourseSeat, CourseSession, Participant, RideCase, RideNotice, School
from bookings.ride_participation import (
    invite_code, participation_for_code, run_automatic_ride_inquiries, set_ride_automation, start_ride_inquiry,
)
from bookings.rides_matching import sync_ride_cases
from tests.workspace_client import WorkspaceTestCase


PORTAL_HOST = "mitfahren.example.test"


@override_settings(
    HTTPS=True, RIDE_PORTAL_HOST=PORTAL_HOST, ALLOWED_HOSTS=["testserver", PORTAL_HOST],
    BMS_PRODUCTION=True, BMS_SMTP_PILOT_RECIPIENTS="",
)
class ProductionRideTests(WorkspaceTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.now = timezone.now()
        cls.bookings(cls.now + timedelta(days=4), is_test=False, suffix="live")
        cls.bookings(cls.now + timedelta(days=4), is_test=True, suffix="test")
        with override_settings(BMS_PRODUCTION=False):
            sync_ride_cases(now=cls.now)
        cls.regular = RideCase.objects.get(is_test=False)
        cls.test_case = RideCase.objects.get(is_test=True)

    @staticmethod
    def bookings(start, *, is_test, suffix):
        session = CourseSession.objects.create(
            course=Course.objects.create(name=f"Synthetischer Lehrgang {suffix}"), school=School.WUERZBURG,
            starts_at=start, ends_at=start + timedelta(hours=6), is_test=is_test,
        )
        domain = "example.invalid" if is_test else "example.com"
        for index in (1, 2):
            person = Participant.objects.create(
                name=f"Fiktive Person {suffix}-{index}", email=f"{suffix}-{index}@{domain}",
            )
            CourseSeat.objects.create(session=session, participant=person, status=BookingStatus.CONFIRMED, is_test=is_test)
        return session

    def test_listing_and_history_show_only_regular_proposals(self):
        listing = self.client.get(reverse("rides"), secure=True)
        self.assertEqual(listing.context["active_count"], 1)
        self.assertContains(listing, reverse("ride_detail", args=[self.regular.pk]))
        self.assertNotContains(listing, reverse("ride_detail", args=[self.test_case.pk]))
        self.assertNotContains(listing, reverse("ride_simulation"))

        RideCase.objects.filter(pk__in=[self.regular.pk, self.test_case.pk]).update(removed_at=self.now)
        history = self.client.get(reverse("ride_history"), {"verlauf": "entfernt"}, secure=True)
        self.assertEqual(history.context["totals"]["proposals"], 1)
        self.assertEqual({mode for mode, _ in history.context["modes"]}, {"regulaer", "entfernt"})
        self.assertContains(history, reverse("ride_detail", args=[self.regular.pk]))
        self.assertNotContains(history, reverse("ride_detail", args=[self.test_case.pk]))
        self.assertNotContains(history, "Testvorschläge")
        direct_test_tab = self.client.get(reverse("ride_history"), {"verlauf": "test"}, secure=True)
        self.assertEqual(direct_test_tab.context["selected_mode"], "regulaer")

    def test_direct_test_details_and_actions_are_denied(self):
        test_id = [self.test_case.pk]
        for route in ("ride_detail", "ride_remove"):
            with self.subTest(route=route, method="get"):
                self.assertEqual(self.client.get(reverse(route, args=test_id), secure=True).status_code, 404)
        actions = {
            "ride_detail": {"status": "in_review", "expected_status": "open"}, "ride_remove": {"confirm": "1"},
            "ride_restore": {}, "ride_confirm": {"confirmed": "1"}, "ride_inquiry_start": {},
        }
        for route, data in actions.items():
            with self.subTest(route=route, method="post"):
                self.assertEqual(self.client.post(reverse(route, args=test_id), data, secure=True).status_code, 404)

        self.test_case.refresh_from_db()
        self.assertEqual(self.test_case.status, RideCase.Status.OPEN)
        self.assertIsNone(self.test_case.removed_at)
        self.assertFalse(self.test_case.participation_requests.exists())

    def test_old_test_code_and_active_portal_session_stop_working(self):
        portal = Client()
        portal_url = reverse("ride_portal")
        request = {"secure": True, "HTTP_HOST": PORTAL_HOST}
        with override_settings(BMS_PRODUCTION=False):
            self.assertEqual(start_ride_inquiry(self.test_case.pk), 2)
            entry = self.test_case.participation_requests.order_by("pk").first()
            code = invite_code(entry)
            self.assertEqual(portal.post(portal_url, {"code": code}, **request).status_code, 302)
            self.assertContains(portal.get(portal_url, **request), entry.participant.name)

        reply = portal.post(reverse("ride_portal_reply"), {"answer": "no"}, **request)
        self.assertNotContains(reply, entry.participant.name, status_code=403)
        self.assertNotContains(portal.post(portal_url, {"code": code}, **request), entry.participant.name, status_code=400)
        entry.refresh_from_db()
        self.assertEqual(entry.answer, "pending")

    def test_reconciliation_skips_new_test_bookings_and_leaves_old_test_rows_intact(self):
        self.bookings(self.now + timedelta(days=8), is_test=True, suffix="new-test")
        self.assertEqual(sync_ride_cases(now=self.now), 1)
        self.assertEqual(RideCase.objects.filter(is_test=True).count(), 1)
        self.test_case.refresh_from_db()
        self.assertTrue(self.test_case.currently_matches)
        self.assertEqual(self.test_case.seats.count(), 2)

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.outbound_automation_enabled", return_value=False)
    def test_automation_skips_tests_and_manual_regular_inquiries_still_work(self, automatic, smtp):
        set_ride_automation(True)
        self.assertEqual(run_automatic_ride_inquiries(now=self.now), 0)
        self.assertFalse(self.test_case.participation_requests.exists())
        set_ride_automation(False)

        url = reverse("ride_live_inquiry_start", args=[self.regular.pk])
        preview = self.client.post(url, secure=True)
        start = self.client.post(url, {"confirmation": preview.context["confirmation"]}, secure=True)
        self.assertEqual(start.status_code, 302)
        self.assertEqual(self.regular.participation_requests.count(), 2)
        self.assertTrue(self.regular.participation_requests.filter(notices__deliveries__status="pending").exists())

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.outbound_automation_enabled", return_value=True)
    def test_opted_in_real_automation_does_not_start_existing_test_proposals(self, automatic, smtp):
        set_ride_automation(True)
        self.assertEqual(run_automatic_ride_inquiries(now=self.now), 2)
        self.assertEqual(self.regular.participation_requests.count(), 2)
        self.assertFalse(self.test_case.participation_requests.exists())

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    def test_pilot_rejects_entire_group_until_all_recipients_are_approved(self, smtp):
        url = reverse("ride_live_inquiry_start", args=[self.regular.pk])
        with override_settings(BMS_SMTP_PILOT_RECIPIENTS="live-1@example.com"):
            mixed = self.client.post(url, secure=True)
        self.assertFalse(mixed.context["confirmation"])
        self.assertContains(mixed, "Für den Pilotversand müssen alle beteiligten Adressen freigegeben sein.")
        self.assertNotContains(mixed, "live-2@example.com")
        self.assertFalse(self.regular.participation_requests.exists())

        with override_settings(BMS_SMTP_PILOT_RECIPIENTS="live-1@example.com,live-2@example.com"):
            preview = self.client.post(url, secure=True)
            approved = self.client.post(url, {"confirmation": preview.context["confirmation"]}, secure=True)
        self.assertEqual(approved.status_code, 302)
        self.assertEqual(self.regular.participation_requests.count(), 2)

    def test_legacy_test_single_legs_are_hidden(self):
        archive = RideCase.objects.create(
            match_key="synthetic-test-archive", school=School.WUERZBURG, direction=Carpool.Direction.OUTBOUND,
            travel_date=self.now.date(), earliest=self.now, latest=self.now, is_test=True,
        )
        self.assertNotContains(
            self.client.get(reverse("rides"), {"archiv": "1"}, secure=True), reverse("ride_detail", args=[archive.pk]),
        )

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    def test_mixed_regular_case_hides_test_session_seats_and_their_existing_invites(self, smtp):
        start = self.regular.earliest
        hidden_session = self.bookings(start, is_test=False, suffix="mismarked")
        hidden_session.is_test = True
        hidden_session.save(update_fields=["is_test"])
        with override_settings(BMS_PRODUCTION=False):
            sync_ride_cases(now=self.now)
            self.assertEqual(start_ride_inquiry(self.regular.pk, now=self.now), 4)
        hidden_entry = self.regular.participation_requests.filter(session=hidden_session).order_by("pk").first()

        listing = self.client.get(reverse("rides"), secure=True)
        self.assertEqual(listing.context["ride_cards"][0]["case"].participant_count, 2)
        detail = self.client.get(reverse("ride_detail", args=[self.regular.pk]), secure=True)
        self.assertNotContains(detail, hidden_entry.participant.name)
        self.assertIsNone(participation_for_code(invite_code(hidden_entry)))
        resend = reverse("ride_notice_resend", args=[self.regular.pk, hidden_entry.notices.get().pk])
        self.assertEqual(self.client.post(resend, secure=True).status_code, 404)
        self.assertEqual(sync_ride_cases(now=self.now), 1)
        self.assertFalse(self.regular.seats.filter(session=hidden_session).exists())

        regular_entry = self.regular.participation_requests.exclude(session=hidden_session).order_by("pk").first()
        for entry in (regular_entry, hidden_entry):
            RideNotice.objects.create(participation=entry, kind=RideNotice.Kind.CONTACTS)
        RideCase.objects.filter(pk=self.regular.pk).update(status=RideCase.Status.CLOSED)
        history = self.client.get(reverse("ride_history"), secure=True)
        self.assertEqual(history.context["totals"]["people"], 1)

    def test_test_only_linked_regular_case_is_hidden_without_losing_empty_historical_case(self):
        hidden_session = self.bookings(self.now + timedelta(days=8), is_test=False, suffix="only-mismarked")
        hidden_session.is_test = True
        hidden_session.save(update_fields=["is_test"])
        with override_settings(BMS_PRODUCTION=False):
            sync_ride_cases(now=self.now)
        hidden = RideCase.objects.get(seats__session=hidden_session, is_test=False, seats__pk=hidden_session.seats.first().pk)

        self.assertEqual(self.client.get(reverse("ride_detail", args=[hidden.pk]), secure=True).status_code, 404)
        listing = self.client.get(reverse("rides"), secure=True)
        self.assertEqual(listing.context["active_count"], 1)
        self.assertNotContains(listing, reverse("ride_detail", args=[hidden.pk]))

        past = self.now - timedelta(days=5)
        empty = RideCase.objects.create(
            match_key="synthetic-empty-regular-history", school=School.WUERZBURG, direction=RideCase.ROUND_TRIP,
            travel_date=past.date(), return_date=past.date(), earliest=past, latest=past,
            return_earliest=past, return_latest=past, currently_matches=False,
        )
        self.assertContains(
            self.client.get(reverse("ride_history"), secure=True), reverse("ride_detail", args=[empty.pk]),
        )
