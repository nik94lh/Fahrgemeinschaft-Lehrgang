from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from bookings.models import BookingStatus, RideMailDelivery, RideNotice
from bookings.ride_participation import invite_code
from tests.test_ride_mail import make_notice
from tests.test_ride_participation import PORTAL, PORTAL_HOST, PORTAL_REQUEST, WORKSPACE_HOST


@override_settings(HTTPS=True, RIDE_PORTAL_HOST=PORTAL_HOST, ALLOWED_HOSTS=[PORTAL_HOST, WORKSPACE_HOST])
class RideCalendarExportTests(TestCase):
    def setUp(self):
        self.enterContext(patch("django.utils.timezone.now", return_value=datetime(2032, 3, 19, 8, 15, tzinfo=UTC)))
        self.client = Client(enforce_csrf_checks=True)
        self.entry = make_notice().participation
        self.client.get(PORTAL, **PORTAL_REQUEST)

    def post(self, **data):
        return self.client.post(
            PORTAL, data, HTTP_ORIGIN=f"https://{PORTAL_HOST}",
            HTTP_X_CSRFTOKEN=self.client.cookies["csrftoken"].value, **PORTAL_REQUEST,
        )

    def login(self, entry):
        self.assertEqual(self.post(code=invite_code(entry)).status_code, 302)
        page = self.client.get(PORTAL, **PORTAL_REQUEST)
        if not entry.case.is_test:
            self.assertContains(page, 'form="ride-calendar-export"', count=1)
        return page.context["portal_scope"]

    def download(self, scope, **extra):
        return self.post(action="calendar", portal_scope=scope, **extra)

    def calendar(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/calendar; charset=utf-8")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("private", response["Cache-Control"])
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertTrue(response.content.endswith(b"END:VCALENDAR\r\n"))
        for line in response.content.split(b"\r\n"):
            self.assertLessEqual(len(line), 75)
            line.decode("utf-8")
        return response.content.decode("utf-8").replace("\r\n ", "")

    def test_calendar_is_private_and_contains_only_this_course_without_changing_the_reply(self):
        other = make_notice(sequence=2).participation
        other.session.course.name = "Anderer Termin"
        other.session.course.save()
        scope = self.login(self.entry)
        response = self.download(scope, participation_id=other.pk, answer="yes")
        data = self.calendar(response)
        self.assertEqual(response["Content-Disposition"], 'attachment; filename="BMS-Lehrgang-2032-03-22.ics"')
        self.assertIn("DTSTART:20320322T081500Z\r\nDTEND:20320323T081500Z", data)
        self.assertIn("SUMMARY:Synthetischer Lehrgang\r\nLOCATION:SFS Würzburg", data)
        self.assertIn("Hinfahrt am 22.03.2032 · Lehrgangsbeginn um 09:15 Uhr", data)
        self.assertIn("Rückfahrt am 23.03.2032 · Lehrgangsende um 09:15 Uhr", data)
        self.assertIn("CLASS:PRIVATE", data)
        self.assertEqual(data, self.calendar(self.download(scope)))
        for private in (self.entry.participant.name, self.entry.email, self.entry.token_digest,
                        invite_code(self.entry), scope, "Anderer Termin", "ATTENDEE", "https://"):
            self.assertNotIn(private, data)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.answer, "pending")
        self.assertEqual(RideNotice.objects.count(), 2)
        self.assertFalse(RideMailDelivery.objects.exists())

    def test_split_course_uses_week_dates_without_inventing_times_and_respects_summer_time(self):
        for index, (first, last, expected, absent) in enumerate((
            ("20320322", "20320327", "Lehrgangsbeginn um 09:15 Uhr", "Lehrgangsende"),
            ("20320329", "20320403", "Lehrgangsende um 16:00 Uhr", "Lehrgangsbeginn"),
        )):
            with self.subTest(first=first):
                entry = make_notice(sequence=index + 2).participation
                session = entry.session
                session.ends_at = datetime(2032, 4, 2, 14, tzinfo=UTC)
                session.save()
                entry.expires_at = session.ends_at + timedelta(days=1)
                entry.save()
                case = entry.case
                case.travel_date += timedelta(days=index * 7)
                case.return_date = case.travel_date + timedelta(days=4)
                case.save()
                data = self.calendar(self.download(self.login(entry)))
                self.assertIn(f"DTSTART;VALUE=DATE:{first}\r\nDTEND;VALUE=DATE:{last}", data)
                self.assertIn(expected, data)
                self.assertNotIn(absent, data)
                self.assertNotIn("00:00 Uhr", data)
                self.assertNotIn("23:59 Uhr", data)

    def test_untrusted_course_title_cannot_inject_calendar_fields_or_split_multibyte_text(self):
        title = "🚒" * 25 + " Überprüfung, Geräte; Teil 1\\2\r\nATTENDEE:abc\nBEGIN:VALARM\x01"
        self.entry.session.course.name = title
        self.entry.session.course.save()
        data = self.calendar(self.download(self.login(self.entry)))
        self.assertIn("🚒" * 25 + r" Überprüfung\, Geräte\; Teil 1\\2 ATTENDEE:abc BEGIN:VALARM", data)
        for injected in ("\r\nATTENDEE:", "\r\nBEGIN:VALARM", "\x01"):
            self.assertNotIn(injected, data)
        self.assertEqual(data.count("\r"), data.count("\r\n"))
        self.assertEqual(data.count("\n"), data.count("\r\n"))

    def test_requires_an_active_participant_session_csrf_and_current_tab(self):
        self.assertEqual(self.download("").status_code, 403)
        old_scope = self.login(self.entry)
        payload = {"action": "calendar", "portal_scope": old_scope}
        self.assertEqual(self.client.post(PORTAL, payload, **PORTAL_REQUEST).status_code, 403)
        self.assertEqual(self.client.post(PORTAL, payload, secure=True, HTTP_HOST=WORKSPACE_HOST).status_code, 404)
        self.assertEqual(self.client.post(PORTAL, payload, HTTP_HOST=PORTAL_HOST).status_code, 404)
        new_scope = self.login(make_notice(sequence=2).participation)
        self.assertEqual(self.download(old_scope).status_code, 403)
        self.calendar(self.download(new_scope))

    def test_booking_cancellation_or_expiry_immediately_blocks_download(self):
        scope = self.login(self.entry)
        self.entry.seat.status = BookingStatus.CANCELLED
        self.entry.seat.save()
        self.assertEqual(self.download(scope).status_code, 403)
        self.entry.seat.status = BookingStatus.CONFIRMED
        self.entry.seat.save()
        self.entry.expires_at = timezone.now()
        self.entry.save()
        self.assertEqual(self.download(scope).status_code, 403)

    def test_no_calendar_in_a_simulated_participation(self):
        scope = self.login(make_notice(sequence=2, is_test=True).participation)
        self.assertNotContains(self.client.get(PORTAL, **PORTAL_REQUEST), "ride-calendar-export")
        self.assertEqual(self.download(scope).status_code, 403)

    def test_live_view_keeps_button_but_does_not_replace_download_form(self):
        scope = self.login(self.entry)
        fragment = self.client.get(
            PORTAL, headers={"X-BMS-Live": "1", "X-BMS-Portal-View": scope}, **PORTAL_REQUEST,
        )
        self.assertContains(fragment, 'form="ride-calendar-export"')
        self.assertNotContains(fragment, "<form")
        self.assertNotContains(fragment, scope)
