from datetime import UTC, datetime, timedelta
from html import escape

from django.urls import reverse

from bookings.models import BookingStatus, Course, CourseSeat, CourseSession, Participant, School
from tests.workspace_client import WorkspaceTestCase


class BookingSortTests(WorkspaceTestCase):
    @classmethod
    def setUpTestData(cls):
        start = datetime(2026, 12, 30, 8, tzinfo=UTC)

        def session(course, starts, ends, school=School.WUERZBURG):
            return CourseSession.objects.create(
                course=Course.objects.create(name=course), school=school, starts_at=starts, ends_at=ends,
            )

        def booking(name, course_session):
            return CourseSeat.objects.create(
                session=course_session,
                participant=Participant.objects.create(name=name, email=""),
                status=BookingStatus.CONFIRMED,
            )

        early = session("Sortierkurs Übung", start, start + timedelta(days=3))
        for index in range(25):
            booking(f"Musterperson {index:02}", early)
        cls.short = booking("Zoe Muster", session("Sortierkurs Zulu", start, start + timedelta(days=1)))
        cls.late = booking("Änne Beispiel", session("Sortierkurs Alpha", start + timedelta(days=4), start + timedelta(days=6)))
        booking("Aaa anderer Ort", session("Sortierkurs Aaa", start, start + timedelta(days=1), School.GERETSRIED))

    def listing(self, **params):
        return self.client.get(reverse("bookings"), params)

    def test_name_sort_changes_the_result_before_pagination_and_cycles_to_default(self):
        filters = {"q": "Sortierkurs", "school": School.WUERZBURG, "status": BookingStatus.CONFIRMED}
        original = self.listing(**filters)
        original_ids = [seat.pk for seat in original.context["page_obj"]]
        self.assertNotIn(self.late.pk, original_ids)

        name = self.listing(**filters, sort="name")
        self.assertEqual(name.context["page_obj"][0], self.late)
        self.assertContains(name, 'data-sort-column="name" aria-sort="ascending"')
        self.assertContains(name, 'aria-sort=', count=1)
        self.assertContains(name, escape(reverse("bookings", query=filters | {"sort": "-name"}, fragment="buchungsliste")))
        self.assertContains(name, '?q=Sortierkurs&amp;school=wuerzburg&amp;status=confirmed&amp;sort=name&amp;page=2')
        second = self.listing(**filters, sort="name", page=2)
        self.assertEqual(second.context["page_obj"][-1], self.short)
        self.assertEqual(second.context["page_obj"].paginator.count, 27)

        reverse_name = self.listing(**filters, sort="-name")
        self.assertEqual(reverse_name.context["page_obj"][0], self.short)
        self.assertContains(reverse_name, 'data-sort-column="name" aria-sort="descending"')
        self.assertContains(reverse_name, escape(reverse("bookings", query=filters, fragment="buchungsliste")))

        reset = self.client.get(reverse_name.context["sort_headings"]["name"]["url"].split("#", 1)[0])
        self.assertEqual([seat.pk for seat in reset.context["page_obj"]], original_ids)
        self.assertNotContains(reset, 'aria-sort=')

    def test_switching_columns_starts_ascending_and_period_uses_exact_dates(self):
        selected = self.listing(school=School.WUERZBURG, sort="-name")
        self.assertEqual(selected.context["sort_headings"]["course"]["direction"], "")
        course = self.client.get(selected.context["sort_headings"]["course"]["url"].split("#", 1)[0])
        self.assertEqual(course.context["page_obj"][0], self.late)
        self.assertContains(course, 'data-sort-column="course" aria-sort="ascending"')
        self.assertNotContains(course, 'data-sort-column="name" aria-sort=')

        earliest = self.listing(school=School.WUERZBURG, sort="period")
        self.assertEqual(earliest.context["page_obj"][0], self.short)
        latest = self.listing(school=School.WUERZBURG, sort="-period")
        self.assertEqual(latest.context["page_obj"][0], self.late)
        self.assertContains(latest, 'data-sort-column="period" aria-sort="descending"')

        invalid = self.listing(sort="session__course__name")
        self.assertEqual(invalid.context["sort"], "")
        self.assertNotContains(invalid, 'aria-sort=')
