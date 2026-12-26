from datetime import timedelta

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import BookingHistory, BookingStatus, Course, CourseSeat, CourseSession, EmailEvent, Participant, School
from mailimport.models import MailReceipt
from tests.workspace_client import WorkspaceTestCase


@override_settings(BMS_PRODUCTION=True)
class ProductionBookingTests(WorkspaceTestCase):
    @classmethod
    def setUpTestData(cls):
        start = timezone.localtime().replace(hour=9, minute=0, second=0, microsecond=0) + timedelta(days=8)
        cls.regular_session = CourseSession.objects.create(
            course=Course.objects.create(name="Regulärer synthetischer Lehrgang"), school=School.WUERZBURG,
            starts_at=start, ends_at=start + timedelta(days=1),
        )
        cls.test_session = CourseSession.objects.create(
            course=Course.objects.create(name="Verborgener synthetischer Testlehrgang"), school=School.WUERZBURG,
            starts_at=start, ends_at=start + timedelta(days=1), is_test=True,
        )
        cls.regular_person = Participant.objects.create(name="Reguläre Beispielsfigur", email="regulaer@example.org")
        cls.test_person = Participant.objects.create(name="Verborgene Testfigur", email="nur-test@example.invalid")
        cls.former_test_person = Participant.objects.create(name="Frühere Testfigur", email="frueher@example.invalid")
        cls.unclassified_person = Participant.objects.create(name="Person ohne Buchungen")
        cls.regular_seat = CourseSeat.objects.create(
            session=cls.regular_session, participant=cls.regular_person, status=BookingStatus.CONFIRMED,
        )
        cls.test_seat = CourseSeat.objects.create(
            session=cls.test_session, participant=cls.test_person, status=BookingStatus.CONFIRMED, is_test=True,
        )
        cls.test_seat_in_regular_session = CourseSeat.objects.create(
            session=cls.regular_session, participant=cls.regular_person, status=BookingStatus.APPROVED, is_test=True,
        )
        cls.regular_seat_in_test_session = CourseSeat.objects.create(
            session=cls.test_session, participant=cls.regular_person, status=BookingStatus.APPROVED,
        )
        BookingHistory.objects.create(seat=cls.test_seat, previous_participant=cls.former_test_person)

    def get(self, name, params=None, *args):
        return self.client.get(reverse(name, args=args), params or {}, secure=True)

    def test_production_hides_test_details_and_scopes_lists_and_aggregates(self):
        raw_list = self.get("bookings")
        self.assertEqual(list(raw_list.context["page_obj"]), [self.regular_seat])
        for seat in (self.test_seat, self.test_seat_in_regular_session, self.regular_seat_in_test_session):
            for route in ("booking_detail", "booking_participant", "booking_edit", "booking_delete"):
                with self.subTest(seat=seat.pk, route=route):
                    self.assertEqual(self.get(route, None, seat.pk).status_code, 404)
            for route in ("booking_participant", "booking_edit", "booking_delete"):
                self.assertEqual(self.client.post(reverse(route, args=[seat.pk]), secure=True).status_code, 404)

        start = timezone.localtime(self.regular_session.starts_at)
        calendar = self.get("calendar", {"month": start.strftime("%Y-%m")})
        session, = calendar.context["sessions"]
        self.assertEqual(session, self.regular_session)
        self.assertEqual((session.seat_count, session.participant_count), (1, 1))
        self.assertEqual(self.get("calendar_detail", None, self.test_session.pk).status_code, 404)
        calendar_detail = self.get("calendar_detail", None, self.regular_session.pk)
        self.assertEqual(list(calendar_detail.context["seats"]), [self.regular_seat])

        overview = self.get("overview")
        self.assertEqual(overview.context["seats"], {"total": 1, "confirmed": 1, "pending": 0, "cancelled": 0})
        self.assertEqual(list(overview.context["upcoming_sessions"]), [self.regular_session])

        statistics = self.get("statistics", {"year": start.year, "month": start.month})
        metrics = statistics.context["metrics"]
        self.assertEqual((metrics["sessions"], metrics["bookings"], metrics["people"]), (1, 1, 1))
        self.assertEqual(statistics.context["trend"][start.month - 1]["bookings"], 1)
        self.assertNotContains(statistics, self.test_session.course.name)

    def test_test_only_people_disappear_and_regular_profiles_keep_only_their_regular_bookings(self):
        people = self.get("people")
        self.assertCountEqual(people.context["page_obj"], [self.regular_person, self.unclassified_person])
        shown = next(record for record in people.context["page_obj"] if record.pk == self.regular_person.pk)
        self.assertEqual(shown.booking_count, 1)
        self.assertEqual(shown.featured_bookings, [self.regular_seat])
        profile = self.get("booking_participant", None, self.regular_seat.pk)
        self.assertEqual(list(profile.context["profile_bookings"]), [self.regular_seat])

    def test_reserved_orphan_profiles_are_hidden_unless_they_have_regular_evidence(self):
        orphan = Participant.objects.create(name="Verwaiste Testfigur", email="verwaist@example.invalid")
        unclassified = Participant.objects.create(name="Offene Beispielsfigur", email="offen@example.org")
        assigned = Participant.objects.create(name="Regulär gebuchte Beispielsfigur", email="gebucht@example.invalid")
        former = Participant.objects.create(name="Ehemals gebuchte Beispielsfigur", email="ehemals@example.invalid")
        CourseSeat.objects.create(session=self.regular_session, participant=assigned, status=BookingStatus.CONFIRMED)
        BookingHistory.objects.create(seat=self.regular_seat, previous_participant=former)

        people = self.get("people")
        self.assertCountEqual(people.context["page_obj"], [
            self.regular_person, self.unclassified_person, unclassified, assigned, former,
        ])
        with override_settings(BMS_PRODUCTION=False):
            self.assertContains(self.get("people"), orphan.name)

    def test_testing_mode_retains_seed_data_and_its_booking_controls(self):
        with override_settings(BMS_PRODUCTION=False):
            self.assertEqual(self.get("booking_detail", None, self.test_seat.pk).status_code, 200)
            people = self.get("people")
            self.assertContains(people, self.test_person.name)
            self.assertContains(self.get("booking_create"), 'name="is_test"')
        self.assertEqual(CourseSeat.objects.count(), 4)

    def test_production_creation_has_no_test_field_and_rejects_forged_test_mode(self):
        form = self.get("booking_create")
        self.assertNotContains(form, 'name="is_test"')
        url = reverse("booking_create")
        data = {
            "participant_name": "Neue Beispielsfigur", "participant_email": "neue-person@example.org",
            "course_name": "Neuer synthetischer Lehrgang", "school": School.WUERZBURG,
            "starts_at": "2031-05-12T09:00", "ends_at": "2031-05-14T15:00", "status": BookingStatus.APPROVED,
        }
        self.assertEqual(self.client.post(url, {**data, "is_test": "on"}, secure=True).status_code, 400)
        self.assertFalse(Participant.objects.filter(email=data["participant_email"]).exists())

        response = self.client.post(url, data, secure=True)
        seat = CourseSeat.objects.get(participant__email=data["participant_email"])
        self.assertRedirects(response, reverse("booking_detail", args=[seat.pk]), fetch_redirect_response=False)
        self.assertFalse(seat.is_test)
        self.assertFalse(seat.session.is_test)

    @override_settings(HTTPS=True)
    def test_review_and_mail_receipts_keep_unlinked_records_but_hide_test_linked_records(self):
        regular_event, hidden_event, unlinked_event = [
            EmailEvent.objects.create(sha256=str(index) * 64, state=EmailEvent.State.NEEDS_REVIEW, seat=seat)
            for index, seat in enumerate((self.regular_seat, self.test_seat, None), start=1)
        ]
        regular_receipt, hidden_receipt, unlinked_receipt = [
            MailReceipt.objects.create(
                source_id="b" * 64, uid_validity=1, uid=index, event=event, outcome=MailReceipt.Outcome.REVIEW,
            )
            for index, event in enumerate((regular_event, hidden_event, None), start=1)
        ]
        self.assertCountEqual(self.get("review").context["page_obj"], [regular_event, unlinked_event])
        self.assertEqual(self.get("review_detail", None, hidden_event.pk).status_code, 404)
        self.assertEqual(self.client.post(reverse("review_detail", args=[hidden_event.pk]), secure=True).status_code, 404)
        self.assertCountEqual(self.get("overview").context["recent_events"], [regular_event, unlinked_event])
        self.assertCountEqual(self.get("mail_receipts").context["page_obj"], [regular_receipt, unlinked_receipt])
        self.assertEqual(self.get("mail_receipt", None, hidden_receipt.pk).status_code, 404)
        self.assertEqual(self.client.post(reverse("mail_receipt_recheck", args=[hidden_receipt.pk]), secure=True).status_code, 404)
