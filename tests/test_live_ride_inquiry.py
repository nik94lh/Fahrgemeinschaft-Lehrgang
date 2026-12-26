import re
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, RideMailDelivery, RideNotice, School
from bookings.ride_mail import deliver_ride_mail, queue_ride_access_request
from bookings.ride_participation import invite_code, participation_for_code, portal_overview, record_ride_reply, run_automatic_ride_inquiries
from bookings.rides_matching import sync_ride_cases
from mailimport.models import ParticipantRecognitionConfiguration
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.com")
class LiveRideInquiryTests(WorkspaceTestCase):
    def make_case(self, participant_count=2, *, is_test=False):
        starts = timezone.now() + timedelta(days=3)
        session = CourseSession.objects.create(
            course=Course.objects.create(name="Fiktiver Lehrgang"), school=School.WUERZBURG,
            starts_at=starts, ends_at=starts + timedelta(days=1), is_test=is_test,
        )
        domain = "example.invalid" if is_test else "example.com"
        for number in range(participant_count):
            address = f"person-{number}@{domain}"
            person = Participant.objects.create(name=f"Fiktive Person {number}", email=address)
            CourseSeat.objects.create(session=session, participant=person, status=BookingStatus.CONFIRMED, is_test=is_test)
        sync_ride_cases()
        return RideCase.objects.get(is_test=is_test)

    def confirm_inquiry(self, url):
        preview = self.client.post(url, secure=True)
        self.assertEqual(preview.status_code, 200)
        self.assertTrue(preview.context["confirmation"])
        return self.client.post(url, {"confirmation": preview.context["confirmation"]}, secure=True)

    def card(self, response, case):
        self.assertEqual(response.status_code, 200)
        detail = reverse("ride_detail", args=[case.pk])
        articles = re.findall(r"<article\b[^>]*>.*?</article>", response.content.decode(), flags=re.S)
        matching = [article for article in articles if f'href="{detail}' in article]
        self.assertEqual(len(matching), 1)
        return matching[0]

    def assert_disabled_start(self, card, reason):
        self.assertRegex(card, r"<button\b(?=[^>]*\sdisabled\b)[^>]*>\s*Abfrage prüfen\s*</button>")
        self.assertIn(reason, card)

    def assert_enabled_start(self, card, label):
        self.assertRegex(card, rf"<button\b(?![^>]*\sdisabled\b)[^>]*>\s*{re.escape(label)}\s*</button>")

    def login_with(self, *codenames):
        actor = get_user_model().objects.create_user("manual-inquiry-" + "-".join(codenames))
        actor.user_permissions.add(*Permission.objects.filter(content_type__app_label="accounts", codename__in=codenames))
        self.client.force_login(actor)

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    def test_live_start_needs_edit_start_and_send_rights_together(self, smtp):
        case = self.make_case()
        start = reverse("ride_live_inquiry_start", args=[case.pk])
        for grants in (
            ("edit_rides",),
            ("edit_rides", "start_ride_inquiry"),
            ("edit_rides", "send_ride_mail"),
            ("view_rides", "start_ride_inquiry", "send_ride_mail"),
        ):
            with self.subTest(grants=grants):
                self.login_with(*grants)
                self.assertNotIn("Abfrage prüfen", self.card(self.client.get(reverse("rides"), secure=True), case))
                self.assertEqual(self.client.post(start, secure=True).status_code, 403)
                self.assertFalse(case.participation_requests.exists())
                self.assertFalse(RideMailDelivery.objects.exists())

        self.login_with("edit_rides", "start_ride_inquiry", "send_ride_mail")
        self.assert_enabled_start(self.card(self.client.get(reverse("rides"), secure=True), case), "Abfrage prüfen")
        self.assertEqual(self.confirm_inquiry(start).status_code, 302)
        self.assertEqual(RideMailDelivery.objects.count(), 2)

    @patch("mailimport.outbound.outbound_enabled", return_value=False)
    def test_smtp_unavailable_disables_only_the_live_card_action(self, smtp):
        live = self.make_case()
        pilot = self.make_case(is_test=True)
        listing = self.client.get(reverse("rides"), secure=True)
        live_card = self.card(listing, live)
        self.assert_disabled_start(live_card, "E-Mail-Versand ist ausgeschaltet.")
        self.assertIn(f'href="{reverse("outbound_settings")}"', live_card)
        self.assertIn("Versandkonto einrichten", live_card)

        test_card = self.card(listing, pilot)
        self.assert_enabled_start(test_card, "Testabfrage starten")
        self.assertNotIn("E-Mail-Versand ist ausgeschaltet.", test_card)
        self.assertEqual(self.client.post(reverse("ride_live_inquiry_start", args=[live.pk]), secure=True).status_code, 404)
        self.assertFalse(live.participation_requests.exists())
        self.assertRedirects(
            self.client.post(reverse("ride_inquiry_start", args=[pilot.pk]), secure=True),
            reverse("ride_detail", args=[pilot.pk], query={"testabfrage": "vorbereitet"}), fetch_redirect_response=False,
        )
        self.assertEqual(pilot.participation_requests.count(), 2)
        self.assertFalse(RideMailDelivery.objects.exists())

    @patch("mailimport.outbound.outbound_enabled", return_value=False)
    def test_smtp_hint_is_visible_to_editors_but_only_admins_get_setup_link(self, smtp):
        case = self.make_case()
        rides = reverse("rides")

        self.login_with("edit_rides", "start_ride_inquiry", "send_ride_mail")
        editor_card = self.card(self.client.get(rides, secure=True), case)
        self.assert_disabled_start(editor_card, "E-Mail-Versand ist ausgeschaltet.")
        self.assertNotIn("Versandkonto einrichten", editor_card)
        self.assertNotIn(reverse("outbound_settings"), editor_card)

        self.login_with("view_rides")
        reader_card = self.card(self.client.get(rides, secure=True), case)
        self.assertNotIn("Abfrage prüfen", reader_card)
        self.assertNotIn("E-Mail-Versand ist ausgeschaltet.", reader_card)
        self.assertNotIn("Versandkonto einrichten", reader_card)

    @override_settings(RIDE_PORTAL_HOST="")
    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    def test_missing_participant_portal_disables_manual_action_on_the_card(self, smtp):
        case = self.make_case()
        card = self.card(self.client.get(reverse("rides"), secure=True), case)
        self.assert_disabled_start(card, "Teilnahmeportal ist nicht eingerichtet.")
        self.assertNotIn("Versandkonto einrichten", card)
        self.assertEqual(self.client.post(reverse("ride_live_inquiry_start", args=[case.pk]), secure=True).status_code, 404)
        self.assertFalse(case.participation_requests.exists())

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.send_ride_mail")
    def test_manual_button_starts_live_inquiries_and_portal_keeps_valid_codes(self, send, smtp):
        case = self.make_case()
        listing = self.client.get(reverse("rides"), secure=True)
        self.assert_enabled_start(self.card(listing, case), "Abfrage prüfen")
        start = reverse("ride_live_inquiry_start", args=[case.pk])
        self.assertEqual(self.client.get(start, secure=True).status_code, 405)
        self.assertRedirects(
            self.confirm_inquiry(start),
            reverse("ride_detail", args=[case.pk], query={"abfrage": "vorbereitet"}), fetch_redirect_response=False,
        )
        first, second = case.participation_requests.order_by("pk")
        self.assertNotContains(self.client.get(reverse("ride_detail", args=[case.pk]), secure=True), invite_code(first))
        self.assertNotContains(self.client.get(reverse("rides"), secure=True), "Abfrage prüfen")
        self.assertIsNone(participation_for_code(invite_code(first)))
        self.assertEqual(deliver_ride_mail(), 2)
        codes = {
            call.kwargs["recipient"]: call.kwargs["body"].split("#", 1)[1].splitlines()[0]
            for call in send.call_args_list
        }

        smtp.return_value = False
        self.assertEqual(participation_for_code(codes[first.email]), first)
        record_ride_reply(first.pk, first.token_digest, answer="yes", phone="+49 123 456789", channels=["call"], consent=True)
        self.assertEqual(participation_for_code(codes[second.email]), second)
        record_ride_reply(second.pk, second.token_digest, answer="yes", channels=["email"], consent=True)
        first.refresh_from_db()
        self.assertEqual(first.phone, "+49 123 456789")
        self.assertEqual(len(portal_overview(first)[1]), 1)
        ParticipantRecognitionConfiguration.objects.create(pk=1, functional_addresses=[second.email])
        self.assertIsNone(participation_for_code(codes[second.email]))
        self.assertEqual(portal_overview(first)[1], [])

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.outbound_automation_enabled", return_value=False)
    def test_automatic_mode_cannot_be_bypassed_by_direct_manual_post(self, automatic, smtp):
        case = self.make_case()
        self.client.post(reverse("ride_automation"), {"enabled": "1"}, secure=True)
        for available in (True, False):
            with self.subTest(smtp_available=available):
                smtp.return_value = available
                card = self.card(self.client.get(reverse("rides"), secure=True), case)
                self.assertNotIn("Abfrage prüfen", card)
                self.assertNotIn("E-Mail-Versand ist ausgeschaltet.", card)
        smtp.return_value = True
        self.client.post(reverse("ride_live_inquiry_start", args=[case.pk]), secure=True)
        self.assertFalse(case.participation_requests.exists())
        self.assertEqual(run_automatic_ride_inquiries(), 0)
        automatic.return_value = True
        self.assertEqual(run_automatic_ride_inquiries(), 2)
        self.assertEqual(run_automatic_ride_inquiries(), 0)

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    def test_reclassified_functional_address_stops_invitation_even_before_match_refresh(self, smtp):
        case = self.make_case()
        ParticipantRecognitionConfiguration.objects.create(pk=1, functional_addresses=["person-0@example.com"])
        self.client.post(reverse("ride_live_inquiry_start", args=[case.pk]), secure=True)
        self.assertFalse(case.participation_requests.exists())

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.send_ride_mail")
    def test_resend_is_scoped_to_one_notice_and_issues_a_new_access_code(self, send, smtp):
        case = self.make_case()
        self.confirm_inquiry(reverse("ride_live_inquiry_start", args=[case.pk]))
        detail = reverse("ride_detail", args=[case.pk])
        notice = case.participation_requests.order_by("pk").first().notices.get()
        resend = reverse("ride_notice_resend", args=[case.pk, notice.pk])
        self.assertNotContains(self.client.get(detail, secure=True), resend)
        self.assertEqual(deliver_ride_mail(), 2)
        first_mail = send.call_args_list[0].kwargs
        self.login_with("edit_rides", "start_ride_inquiry")
        self.assertNotContains(self.client.get(detail, secure=True), resend)
        self.assertEqual(self.client.post(resend, secure=True).status_code, 403)
        self.assertEqual(RideMailDelivery.objects.count(), 2)

        self.login_with("edit_rides", "send_ride_mail")
        self.assertContains(self.client.get(detail, secure=True), resend)
        self.assertEqual(self.client.get(resend, secure=True).status_code, 405)
        wrong_case = reverse("ride_notice_resend", args=[case.pk + 1, notice.pk])
        self.assertEqual(self.client.post(wrong_case, secure=True).status_code, 404)
        self.assertRedirects(
            self.client.post(resend, secure=True), f"{detail}?abfrage=erneut-vorgemerkt", fetch_redirect_response=False,
        )
        self.assertEqual(deliver_ride_mail(), 1)
        retry = send.call_args.kwargs
        self.assertEqual(retry["recipient"], first_mail["recipient"])
        self.assertTrue(retry["body"] != first_mail["body"])
        self.assertNotEqual(retry["message_id"], first_mail["message_id"])
        self.assertEqual(case.participation_requests.count(), 2)

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.send_ride_mail")
    def test_access_request_does_not_replace_a_pending_notice_about_a_new_peer(self, send, smtp):
        case = self.make_case(participant_count=3)
        self.confirm_inquiry(reverse("ride_live_inquiry_start", args=[case.pk]))
        self.assertEqual(deliver_ride_mail(), 3)
        entries = list(case.participation_requests.order_by("pk"))
        for entry in entries:
            record_ride_reply(entry.pk, entry.token_digest, answer="yes", channels=["email"], consent=True)
        queue_ride_access_request(entries[0].email)
        self.assertEqual(deliver_ride_mail(), 6)
        self.assertEqual(RideMailDelivery.objects.filter(
            notice__kind=RideNotice.Kind.NEW_PEER, status=RideMailDelivery.Status.SENT,
        ).count(), 2)

    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.send_ride_mail")
    def test_pending_provider_email_for_new_peer_is_dropped_after_withdrawal(self, send, smtp):
        case = self.make_case(participant_count=3)
        self.confirm_inquiry(reverse("ride_live_inquiry_start", args=[case.pk]))
        self.assertEqual(deliver_ride_mail(), 3)
        entries = list(case.participation_requests.order_by("pk"))
        for entry in entries:
            record_ride_reply(entry.pk, entry.token_digest, answer="yes", channels=["email"], consent=True)
        third = entries[-1]
        record_ride_reply(third.pk, third.token_digest, answer="no")
        self.assertEqual(deliver_ride_mail(), 4)
        self.assertEqual(send.call_count, 7)
        self.assertFalse(any("Weitere Zusage" in call.kwargs["subject"] for call in send.call_args_list))
        self.assertEqual(RideMailDelivery.objects.filter(
            notice__kind=RideNotice.Kind.NEW_PEER, status=RideMailDelivery.Status.CANCELLED,
        ).count(), 2)
        first = entries[0]
        codes = [
            call.kwargs["body"].split("#", 1)[1].splitlines()[0]
            for call in send.call_args_list if call.kwargs["recipient"] == first.email
        ]
        self.assertEqual(len(set(codes)), 3)
        for code in codes:
            self.assertEqual(participation_for_code(code), first)
