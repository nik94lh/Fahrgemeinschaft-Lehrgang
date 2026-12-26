from datetime import datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

from bookings.models import BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, School
from bookings.ride_participation import record_ride_reply, start_ride_inquiry
from bookings.ride_segments import BERLIN
from bookings.rides_matching import sync_ride_cases
from tests.workspace_client import WorkspaceTestCase


def may(day, hour=9):
    return datetime(2031, 5, day, hour, tzinfo=BERLIN)


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test")
class CalendarRideTests(WorkspaceTestCase):
    def setUp(self):
        now = patch("django.utils.timezone.now", return_value=may(1))
        self.now = now.start()
        self.addCleanup(now.stop)
        super().setUp()
        self.long = self.add_session("Zwei Wochen", 12, 23)
        self.first = self.add_session("Erster Lehrgang", 12, 16)
        self.second = self.add_session("Zweiter Lehrgang", 19, 23)
        self.assertEqual(sync_ride_cases(), 2)
        self.one, self.two = RideCase.objects.order_by("travel_date")

    @staticmethod
    def add_session(name, start, end, *, is_test=True):
        session = CourseSession.objects.create(
            course=Course.objects.create(name=name), school=School.WUERZBURG,
            starts_at=may(start), ends_at=may(end, 15), is_test=is_test,
        )
        domain = "example.invalid" if is_test else "example.org"
        participant = Participant.objects.create(name=f"Testperson {name}", email=f"person{session.pk}@{domain}")
        CourseSeat.objects.create(session=session, participant=participant, status=BookingStatus.CONFIRMED, is_test=is_test)
        return session

    def calendar(self, **params):
        return self.client.get("/kalender/", params or {"month": "2031-05"}, secure=True)

    @staticmethod
    def agree(case):
        for entry in case.participation_requests.all():
            record_ride_reply(entry.pk, entry.token_digest, answer="yes", channels=["email"], consent=True)

    def test_weekly_marks_are_tied_to_the_course_and_period_without_extra_bars(self):
        self.assertNotContains(self.calendar(), 'class="calendar-ride-key"')
        start_ride_inquiry(self.one.pk)
        start_ride_inquiry(self.two.pk)
        self.agree(self.one)
        page = self.calendar()
        self.assertContains(page, 'class="calendar-ride-key"', count=1)
        self.assertContains(page, 'class="calendar-bar calendar-month-bar"', count=3)
        self.assertContains(page, 'data-ride="matched"', count=2)
        self.assertContains(page, 'data-ride="waiting"', count=2)
        self.assertContains(page, "12.05.–16.05. Fahrgemeinschaft gefunden")
        self.assertContains(page, "19.05.–23.05. Abfrage läuft")
        self.assertNotContains(page, "Testperson")
        self.assertNotContains(page, "@example.invalid")
        self.assertNotContains(page, 'data-ride="unmatched"')
        week = self.calendar(view="week", day="2031-05-19")
        self.assertContains(week, 'data-ride="waiting"', count=2)
        self.assertNotContains(week, "Fahrgemeinschaft gefunden")
        self.assertNotContains(self.calendar(view="year", year="2031"), 'class="calendar-ride-key"')

    def test_single_course_replies_in_a_shared_trip_require_personal_access(self):
        third = self.add_session("Dritter Lehrgang", 12, 16)
        sync_ride_cases()
        start_ride_inquiry(self.one.pk)
        self.agree(self.one)
        entry = self.one.participation_requests.get(session=third)
        record_ride_reply(entry.pk, entry.token_digest, answer="no")
        viewer = get_user_model().objects.create_user("gruppe")
        viewer.user_permissions.set(Permission.objects.filter(
            content_type__app_label="accounts", codename__in=["view_calendar", "view_rides"],
        ))
        self.client.force_login(viewer)
        summary = self.calendar()
        self.assertContains(summary, 'data-ride="matched"', count=3)
        self.assertNotContains(summary, 'data-ride="unmatched"')
        viewer.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="inspect_rides"))
        details = self.calendar()
        self.assertContains(details, 'data-ride="matched"', count=2)
        self.assertContains(details, 'data-ride="unmatched"', count=1)

    def test_withdrawal_and_inactive_cases_refresh_the_markers(self):
        start_ride_inquiry(self.one.pk)
        entry = self.one.participation_requests.first()
        record_ride_reply(entry.pk, entry.token_digest, answer="no")
        self.assertContains(self.calendar(), 'data-ride="waiting"', count=2)
        self.agree(self.one)
        record_ride_reply(entry.pk, entry.token_digest, answer="no")
        page = self.calendar()
        self.assertContains(page, 'data-ride="unmatched"', count=2)
        self.assertNotContains(page, 'data-ride="matched"')
        for change in ({"removed_at": may(2)}, {"status": RideCase.Status.CLOSED}, {"currently_matches": False}):
            with self.subTest(change=change):
                values = {"removed_at": None, "status": RideCase.Status.OPEN, "currently_matches": True}
                RideCase.objects.filter(pk=self.one.pk).update(**(values | change))
                self.assertNotContains(self.calendar(), 'class="calendar-ride-key"')

    def test_recorded_ride_outcome_takes_precedence_after_return(self):
        start_ride_inquiry(self.one.pk)
        self.agree(self.one)
        self.now.return_value = may(25)
        self.client.force_login(self.workspace_admin)
        RideCase.objects.filter(pk=self.one.pk).update(currently_matches=False, ride_not_taken_at=may(25))
        self.assertContains(self.calendar(), 'data-ride="unmatched"', count=2)
        RideCase.objects.filter(pk=self.one.pk).update(ride_confirmed_at=may(25), ride_not_taken_at=None)
        self.assertContains(self.calendar(), 'data-ride="matched"', count=2)

    def test_no_marks_on_restricted_calendar_and_invisible_test_data(self):
        start_ride_inquiry(self.one.pk)
        with override_settings(BMS_PRODUCTION=True):
            self.assertNotContains(self.calendar(), "Abfrage läuft")
        self.assertNotContains(self.client.get("/kalender/?month=2031-05"), "Abfrage läuft")
        viewer = get_user_model().objects.create_user("kalender")
        viewer.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="view_calendar"))
        self.client.force_login(viewer)
        with CaptureQueriesContext(connection) as queries:
            page = self.calendar()
        self.assertContains(page, "Zwei Wochen")
        self.assertNotContains(page, "Abfrage läuft")
        self.assertFalse(any("bookings_rideparticipation" in q["sql"] for q in queries))

    @override_settings(BMS_PRODUCTION=True)
    def test_same_week_production_calendar_excludes_test_matches(self):
        self.add_session("Lehrgang A", 12, 16, is_test=False)
        self.add_session("Lehrgang B", 12, 16, is_test=False)
        sync_ride_cases()
        case = RideCase.objects.get(is_test=False)
        with (
            patch("mailimport.outbound.outbound_enabled", return_value=True),
            patch("bookings.ride_mail.queue_ride_notices"),
        ):
            start_ride_inquiry(case.pk)
        page = self.calendar()
        self.assertContains(page, 'data-ride="waiting"', count=2)
        self.assertNotContains(page, "Zwei Wochen")
        self.assertNotContains(page, "@example.org")

    def test_query_count_is_independent_of_ride_and_participant_counts(self):
        start_ride_inquiry(self.one.pk)
        with CaptureQueriesContext(connection) as first:
            self.calendar()
        start_ride_inquiry(self.two.pk)
        self.agree(self.two)
        with CaptureQueriesContext(connection) as second:
            self.calendar()
        self.assertEqual(len(first), len(second))
