from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import Client, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, RideMailDelivery, RideNotice, School,
)
from bookings.ride_mail import deliver_ride_mail
from bookings.ride_participation import (
    invite_code, participation_for_code, portal_overview, record_ride_reply, start_ride_inquiry,
)
from bookings.ride_portal import PORTAL_GRANT
from bookings.rides_matching import sync_ride_cases
from tests.test_ride_mail import sent_code
from tests.workspace_client import WorkspaceTestCase


PORTAL = "mitfahren.example.test"


@override_settings(HTTPS=True, RIDE_PORTAL_HOST=PORTAL, ALLOWED_HOSTS=["testserver", PORTAL])
class RideInspectionTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        now = timezone.localtime()
        monday = (now + timedelta(days=14 - now.weekday())).replace(hour=9, minute=0)
        session = CourseSession.objects.create(
            course=Course.objects.create(name="Fiktiver Lehrgang"), school=School.WUERZBURG,
            starts_at=monday, ends_at=monday + timedelta(days=11, hours=5), is_test=True,
        )
        self.seats = []
        for i in range(3):
            person = Participant.objects.create(name=f"Person {i}", email=f"person{i}@example.invalid")
            self.seats.append(CourseSeat.objects.create(
                session=session, participant=person, status=BookingStatus.CONFIRMED, is_test=True,
            ))
        sync_ride_cases()
        self.case, self.following = RideCase.objects.order_by("travel_date")
        self.url = reverse("ride_inspection", args=[self.case.pk])

    def invite(self):
        self.assertEqual(start_ride_inquiry(self.case.pk), 3)
        return tuple(self.case.participation_requests.order_by("seat_id"))

    def agree(self, entry):
        return record_ride_reply(
            entry.pk, entry.token_digest, answer="yes", brigade="Fiktive Feuerwehr", phone="000 654 321",
            channels=["email", "whatsapp"], consent=True,
        )

    def test_requires_extra_grant_and_existing_view_permission_even_for_direct_requests(self):
        self.assertEqual(Client().get(self.url, secure=True).status_code, 302)
        self.assertEqual(self.client.get(self.url, secure=True, HTTP_HOST=PORTAL).status_code, 404)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        with override_settings(HTTPS=False):
            self.assertEqual(self.client.get(self.url, secure=True).status_code, 404)
        for i, grants in enumerate((["view_rides"], ["edit_rides"], ["inspect_rides"], ["view_rides", "inspect_rides"])):
            user = get_user_model().objects.create_user(f"tester-{i}")
            user.user_permissions.set(Permission.objects.filter(content_type__app_label="accounts", codename__in=grants))
            self.client.force_login(user)
            allowed = len(grants) == 2
            for headers in ({}, {"HTTP_X_BMS_LIVE": "1"}):
                result = self.client.get(self.url, secure=True, **headers)
                self.assertEqual(result.status_code, 200 if allowed else 403)
            if "view_rides" in grants or "edit_rides" in grants:
                for url in (reverse("rides"), reverse("ride_detail", args=[self.case.pk])):
                    self.assertEqual(self.url in self.client.get(url, secure=True).content.decode(), allowed)
        self.assertContains(self.client.get(self.url, secure=True), '<a class="portal-brand" href="/fahrgemeinschaften/"')
        self.assertEqual(self.client.post(reverse("ride_detail", args=[self.case.pk]), secure=True).status_code, 403)

    def test_before_inquiry_preserves_only_known_navigation_without_creating_an_invitation(self):
        response = self.client.get(self.url, {"phase": "ready", "page": 2, "next": "https://example.invalid"}, secure=True)
        self.assertContains(response, '<a class="portal-brand" href="/"', count=1)
        self.assertContains(response, "noch keine Einladung")
        self.assertNotContains(response, "Keine Einlösung erfasst")
        self.assertNotContains(response, "example.invalid")
        self.assertEqual(response.context["back_url"], reverse("rides") + "?phase=ready&page=2")
        detail = self.client.get(self.url, {"von": "details", "zeitraum": "monat"}, secure=True)
        self.assertEqual(detail.context["back_url"], reverse("ride_detail", args=[self.case.pk]) + "?zeitraum=monat")
        self.assertFalse(self.case.participation_requests.exists())
        self.assertFalse(RideMailDelivery.objects.exists())

    def test_admin_sees_shared_details_without_writes_code_redemption_or_contact_actions(self):
        first, second, pending = self.invite()
        self.agree(first)
        self.agree(second)
        code = invite_code(first)
        self.assertTrue(participation_for_code(code))
        key = self.client.session.session_key
        with CaptureQueriesContext(connection) as captured:
            for headers in ({}, {"HTTP_X_BMS_LIVE": "1"}):
                response = self.client.get(self.url, {"buchung": first.seat_id}, secure=True, **headers)
                self.assertEqual(response.status_code, 200)
                self.assertIn("no-store", response.headers["Cache-Control"])
                self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
                self.assertContains(response, second.email)
                self.assertContains(response, "000 654 321")
                self.assertContains(response, "Fiktive Feuerwehr")
                self.assertContains(response, "WhatsApp")
                self.assertContains(response, "Als Admin")
                self.assertNotContains(response, "Kontaktdaten sind ausgeblendet")
                for private in (
                    code, first.token_digest, second.token_digest, str(first.token_seed), first.email, pending.email,
                    "mailto:", "tel:", "<form", "<button", "<input", "/teilnahme/",
                ):
                    self.assertNotContains(response, private)
            self.assertEqual(self.client.head(self.url, secure=True).status_code, 200)
        writes = [q["sql"].split()[0] for q in captured if q["sql"].split()[0].upper() in {
            "INSERT", "UPDATE", "DELETE", "REPLACE",
        }]
        self.assertEqual(writes, [])
        self.assertEqual(self.client.session.session_key, key)
        self.assertNotIn(PORTAL_GRANT, self.client.session)
        self.assertTrue(participation_for_code(code))
        for method in ("post", "put", "delete"):
            self.assertEqual(getattr(self.client, method)(self.url, secure=True).status_code, 405)

    def test_legacy_redemption_is_independent_of_reply_and_scoped_to_the_booking_and_week(self):
        first, second, _ = self.invite()
        self.agree(second)
        params = {"buchung": first.seat_id}
        self.assertContains(self.client.get(self.url, params, secure=True), "Keine Einlösung erfasst")
        code = invite_code(first)
        participant = Client()
        result = participant.post(reverse("ride_portal"), {"code": code}, secure=True, HTTP_HOST=PORTAL)
        self.assertEqual(result.status_code, 302)
        first.refresh_from_db()
        stamp = timezone.localtime(first.legacy_code_redeemed_at)
        for headers in ({}, {"HTTP_X_BMS_LIVE": "1"}):
            response = self.client.get(self.url, params, secure=True, **headers)
            self.assertContains(response, "Zugangscode zuletzt eingelöst")
            self.assertContains(response, stamp.strftime("%d.%m.%Y, %H:%M Uhr"))
            self.assertContains(response, "Die Antwort steht noch aus.")
            self.assertNotContains(response, code)
            self.assertNotContains(response, "Keine Einlösung erfasst")
        self.assertNotContains(participant.get(reverse("ride_portal"), secure=True, HTTP_HOST=PORTAL),
                               "Zugangscode zuletzt eingelöst")
        self.assertEqual(start_ride_inquiry(self.following.pk), 3)
        following_url = reverse("ride_inspection", args=[self.following.pk])
        for url, seat_id in ((self.url, second.seat_id), (following_url, first.seat_id)):
            other = self.client.get(url, {"buchung": seat_id}, secure=True)
            self.assertContains(other, "Keine Einlösung erfasst")
            self.assertNotContains(other, "Zugangscode zuletzt eingelöst")
        first.retired_at = timezone.now()
        first.save(update_fields=["retired_at"])
        retired = self.client.get(self.url, params, secure=True, HTTP_X_BMS_LIVE="1")
        self.assertNotIn("last_code_redemption", retired.context)
        self.assertNotContains(retired, "Zugangscode zuletzt eingelöst")

    def test_last_success_across_messages_survives_unused_reissue_and_uses_berlin_time(self):
        first, _, _ = self.invite()
        params = {"buchung": first.seat_id}
        older = datetime(2025, 1, 6, 12, 45, tzinfo=UTC)
        latest = datetime(2025, 6, 8, 23, 15, tzinfo=UTC)
        first.legacy_code_redeemed_at = older
        first.save(update_fields=["legacy_code_redeemed_at"])
        self.assertContains(self.client.get(self.url, params, secure=True), "06.01.2025, 13:45 Uhr")
        replacement = first.notices.create(kind=RideNotice.Kind.ACCESS)
        replacement.deliveries.create(status=RideMailDelivery.Status.UNCERTAIN, access_code_redeemed_at=latest)
        first.notices.get(kind=RideNotice.Kind.INVITATION).deliveries.create(
            status=RideMailDelivery.Status.SENT, access_code_redeemed_at=older,
        )
        replacement.deliveries.create(status=RideMailDelivery.Status.SENT)
        response = self.client.get(self.url, params, secure=True, HTTP_X_BMS_LIVE="1")
        self.assertContains(response, "09.06.2025, 01:15 Uhr")
        self.assertNotContains(response, "06.01.2025, 13:45 Uhr")
        first.legacy_code_redeemed_at = latest + timedelta(hours=1)
        first.save(update_fields=["legacy_code_redeemed_at"])
        self.assertContains(self.client.get(self.url, params, secure=True), "09.06.2025, 02:15 Uhr")

    def test_staff_with_inspection_and_edit_permissions_stays_masked_after_admin_revocation(self):
        first, second, _ = self.invite()
        self.agree(first)
        self.agree(second)
        first.legacy_code_redeemed_at = datetime(2025, 1, 6, 12, 45, tzinfo=UTC)
        first.save(update_fields=["legacy_code_redeemed_at"])
        params = {"buchung": first.seat_id, "inspection_admin": "1", "admin": "1"}
        admin = self.client.get(self.url, params, secure=True)
        self.assertContains(admin, second.email)
        self.assertContains(admin, "06.01.2025, 13:45 Uhr")
        self.workspace_admin.user_permissions.set(Permission.objects.filter(
            content_type__app_label="accounts", codename__in=["edit_rides", "inspect_rides"],
        ))
        self.workspace_admin.is_superuser = False
        self.workspace_admin.save(update_fields=["is_superuser"])
        for headers in ({"HTTP_X_BMS_LIVE": "1"}, {}):
            response = self.client.get(self.url, params, secure=True, **headers)
            self.assertEqual(response.context["contacts"], [
                {"name": second.participant.name, "channel_labels": ["E-Mail", "WhatsApp"]},
            ])
            self.assertContains(response, "E-Mail · WhatsApp")
            self.assertContains(response, "Kontaktdaten sind ausgeblendet")
            self.assertNotIn("last_code_redemption", response.context)
            self.assertNotContains(response, "06.01.2025")
            self.assertNotContains(response, "Zugangscode")
            self.assertNotContains(response, "Keine Einlösung erfasst")
            for value in ("@example.invalid", "000 654 321", "Fiktive Feuerwehr", "Als Admin", "mailto:", "tel:"):
                self.assertNotContains(response, value)

    def test_admin_only_sees_mutually_shared_values_for_selected_contact_channels(self):
        first, mail, phone = self.invite()
        self.agree(first)
        record_ride_reply(mail.pk, mail.token_digest, answer="yes", brigade="Feuerwehr <Test>",
                          channels=["email"], consent=True)
        record_ride_reply(phone.pk, phone.token_digest, answer="yes", phone="000 222 333",
                          channels=["whatsapp", "call"], consent=True)
        for headers in ({}, {"HTTP_X_BMS_LIVE": "1"}):
            response = self.client.get(self.url, {"buchung": first.seat_id}, secure=True, **headers)
            self.assertContains(response, mail.email)
            self.assertContains(response, "Feuerwehr &lt;Test&gt;")
            self.assertContains(response, "000 222 333")
            self.assertContains(response, "WhatsApp · Anruf")
            for value in (phone.email, first.email, "000 654 321", "Feuerwehr <Test>", "mailto:", "tel:"):
                self.assertNotContains(response, value)
        record_ride_reply(mail.pk, mail.token_digest, answer="no")
        response = self.client.get(self.url, {"buchung": first.seat_id}, secure=True, HTTP_X_BMS_LIVE="1")
        self.assertNotContains(response, mail.email)
        self.assertNotContains(response, "Feuerwehr &lt;Test&gt;")
        self.assertContains(response, "000 222 333")
        declined = self.client.get(self.url, {"buchung": mail.seat_id}, secure=True)
        self.assertNotContains(declined, "000 222 333")
        self.assertNotContains(declined, "@example.invalid")

    @override_settings(BMS_PRODUCTION=True)
    @patch("mailimport.outbound.outbound_enabled", return_value=True)
    @patch("mailimport.outbound.send_ride_mail")
    def test_regular_access_depends_on_actual_dispatch_and_never_uses_an_issued_code(self, send, smtp):
        CourseSession.objects.update(is_test=False)
        CourseSeat.objects.update(is_test=False)
        for person in Participant.objects.all():
            person.email = f"synthetic{person.pk}@example.org"
            person.save()
        sync_ride_cases()
        case = RideCase.objects.filter(is_test=False).order_by("travel_date").first()
        self.assertEqual(start_ride_inquiry(case.pk), 3)
        url = reverse("ride_inspection", args=[case.pk])
        unsent = self.client.get(url, secure=True)
        self.assertContains(unsent, "Versand ausstehend")
        self.assertNotContains(unsent, "Keine Einlösung erfasst")
        self.assertFalse(send.called)
        self.assertEqual(deliver_ride_mail(), 3)
        self.assertEqual(send.call_count, 3)
        self.assertContains(self.client.get(url, secure=True), "Antwort offen")
        self.assertEqual(send.call_count, 3)
        self.assertFalse(RideMailDelivery.objects.filter(access_code_redeemed_at__isnull=False).exists())
        delivery = RideMailDelivery.objects.get(
            notice__participation__case=case, notice__participation__email=send.call_args.kwargs["recipient"],
        )
        params = {"buchung": delivery.notice.participation.seat_id}
        code = sent_code(send)
        login = Client().post(reverse("ride_portal"), {"code": code}, secure=True, HTTP_HOST=PORTAL)
        self.assertEqual(login.status_code, 302)
        delivery.refresh_from_db()
        self.assertIsNotNone(delivery.access_code_redeemed_at)
        response = self.client.get(url, params, secure=True, HTTP_X_BMS_LIVE="1")
        self.assertEqual(response.context["last_code_redemption"], delivery.access_code_redeemed_at)
        self.assertContains(response, "Zugangscode zuletzt eingelöst")
        self.assertNotContains(response, code)
        self.assertNotContains(response, delivery.access_code_digest)
        self.assertEqual(send.call_count, 3)

    def test_same_consent_rules_withdrawal_and_week_boundaries_as_portal(self):
        first, second, pending = self.invite()
        first = self.agree(first)
        second = self.agree(second)
        for person in (first, second, pending):
            response = self.client.get(self.url, {"buchung": person.seat_id}, secure=True)
            count, peers = portal_overview(person)
            self.assertEqual(response.context["possible_peer_count"], count)
            self.assertEqual([p["name"] for p in response.context["contacts"]], [p["name"] for p in peers])
        other_week = reverse("ride_inspection", args=[self.following.pk])
        other = self.client.get(other_week, {"buchung": first.seat_id}, secure=True)
        self.assertContains(other, "noch keine Einladung")
        self.assertNotContains(other, "@example.invalid")
        self.assertNotContains(other, "000 654 321")
        record_ride_reply(second.pk, second.token_digest, answer="no")
        response = self.client.get(self.url, {"buchung": first.seat_id}, secure=True, HTTP_X_BMS_LIVE="1")
        self.assertContains(response, "nachträglich zurückgezogen")
        self.assertNotContains(response, "WhatsApp")
        self.assertContains(self.client.get(self.url, {"buchung": second.seat_id}, secure=True), "Du hast abgesagt.")

    def test_missing_stale_or_foreign_booking_and_invalid_cases(self):
        first, second, pending = self.invite()
        self.agree(first)
        self.agree(second)
        first.expires_at = timezone.now()
        first.save(update_fields=["expires_at"])
        self.assertContains(self.client.get(self.url, {"buchung": first.seat_id}, secure=True), "kein Zugang mehr aktiv")
        self.assertNotContains(self.client.get(self.url, {"buchung": second.seat_id}, secure=True), "WhatsApp")
        self.case.seats.remove(pending.seat)
        for selection in ("", "abc", "-1", "9" * 22, pending.seat_id):
            self.assertEqual(self.client.get(self.url, {"buchung": selection}, secure=True).status_code, 404)
        with override_settings(BMS_PRODUCTION=True):
            self.assertEqual(self.client.get(self.url, secure=True).status_code, 404)
        for updates in ({"currently_matches": False}, {"removed_at": timezone.now()}, {"status": RideCase.Status.CLOSED}):
            RideCase.objects.filter(pk=self.case.pk).update(removed_at=None, currently_matches=True, status=RideCase.Status.OPEN)
            RideCase.objects.filter(pk=self.case.pk).update(**updates)
            self.assertEqual(self.client.get(self.url, secure=True).status_code, 404)
