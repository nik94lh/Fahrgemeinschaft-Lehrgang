from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, School
from bookings.workspace_search import _search


class WorkspaceSearchTests(TestCase):
    headers = {"X-BMS-Live": "1", "X-BMS-Search": "1"}

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user("testsuche")
        cls.person = Participant.objects.create(name="Alex Beispiel", email="freiwillig@example.org")
        cls.course = Course.objects.create(name="Gruppenführer")
        cls.start = timezone.now() + timedelta(days=8)
        cls.session = CourseSession.objects.create(
            course=cls.course, school=School.WUERZBURG, starts_at=cls.start, ends_at=cls.start + timedelta(days=2),
        )
        cls.seat = CourseSeat.objects.create(
            session=cls.session, participant=cls.person, status=BookingStatus.CONFIRMED,
        )
        cls.case = cls.ride("aktuell", cls.start)
        cls.case.seats.add(cls.seat)

    @staticmethod
    def ride(key, start, **kwargs):
        end = start + timedelta(days=2)
        return RideCase.objects.create(
            direction=RideCase.ROUND_TRIP, school=School.WUERZBURG, match_key=key,
            travel_date=timezone.localdate(start), earliest=start, latest=start,
            return_date=timezone.localdate(end), return_earliest=end, return_latest=end, **kwargs,
        )

    def login(self, *permissions):
        self.user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="accounts", codename__in=permissions,
        ))
        self.client.force_login(self.user)

    def search(self, query, *, fragment=True):
        return self.client.post(
            reverse("workspace_search"), {"q": query}, headers=self.headers if fragment else {},
        )

    def test_scoped_login_post_csrf_and_no_store(self):
        path = reverse("workspace_search")
        self.assertEqual(self.search("Alex").status_code, 401)
        self.login("view_overview")
        self.assertEqual(self.search("Alex").status_code, 403)
        self.login("view_people")
        self.assertEqual(self.client.get(path, {"q": "Alex"}).status_code, 405)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.user)
        self.assertEqual(protected.post(path, {"q": "Alex"}, headers=self.headers).status_code, 403)
        protected.get(reverse("people"))
        result = protected.post(path, {"q": "Alex"}, headers={
            **self.headers, "X-CSRFToken": protected.cookies["csrftoken"].value,
        })
        self.assertContains(result, "data-search-results")
        self.assertNotContains(result, "<html")
        self.assertIn("no-store", result.headers["Cache-Control"])

    @override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test", ALLOWED_HOSTS=["mitfahren.example.test"])
    def test_search_does_not_exist_on_participant_host(self):
        self.login("view_people")
        response = self.client.post(
            reverse("workspace_search"), {"q": "Alex"}, HTTP_HOST="mitfahren.example.test", secure=True,
        )
        self.assertEqual(response.status_code, 404)

    def test_people_name_email_and_person_link_never_expose_unauthorized_bookings(self):
        Participant.objects.create(name="Alex Beispiel", email="andere@example.org")
        self.login("view_people")
        result = self.search("  FREIWILLIG@EXAMPLE.ORG  ")
        url = reverse("people", query={"person": self.person.pk})
        self.assertContains(result, f'href="{url}"')
        self.assertContains(result, self.person.name)
        self.assertNotContains(result, "Buchungs-ID")
        self.assertNotContains(result, self.course.name)
        self.assertNotContains(result, "Fahrgemeinschaft")
        page = self.client.get(url)
        self.assertContains(page, self.person.email)
        self.assertNotContains(page, "andere@example.org")
        self.assertNotContains(page, self.course.name)
        self.assertContains(page, "Suche zurücksetzen")
        self.assertContains(self.search("Alex"), "andere@example.org")
        invalid = self.client.get(reverse("people"), {"person": "99999999999999999999999"})
        self.assertNotContains(invalid, self.person.name)

    def test_booking_grant_finds_exact_identifiers_and_emails_without_directory(self):
        self.login("edit_bookings")
        pk = self.seat.pk
        for query in (str(pk), f"#{pk}", f"Buchungs-ID {pk}", f"Buchungs ID: {pk}", "FREIWILLIG@EXAMPLE.ORG", "Alex"):
            with self.subTest(query=query):
                result = self.search(query)
                self.assertContains(result, f'href="{reverse("booking_detail", args=[pk])}"')
                self.assertContains(result, self.person.name)
                self.assertNotContains(result, self.person.email)
                self.assertNotContains(result, "/personen/")
                self.assertNotContains(result, "/kalender/")
                self.assertNotContains(result, "/fahrgemeinschaften/")

    def test_explicit_identifier_resolves_only_the_requested_category(self):
        self.login("view_bookings", "view_rides")
        number = 123456
        CourseSeat.objects.create(pk=number, session=self.session)
        self.ride("gleiche-id", self.start, pk=number)
        booking = reverse("booking_detail", args=[number])
        ride = reverse("ride_detail", args=[number])
        result = self.search(str(number))
        self.assertContains(result, f'href="{booking}"')
        self.assertContains(result, f'href="{ride}"')
        for query in (f"#{number}", f"Buchungs-ID {number}"):
            result = self.search(query)
            self.assertContains(result, f'href="{booking}"')
            self.assertNotContains(result, f'href="{ride}"')
        result = self.search(f"Fahrgemeinschaftsvorschlag {number}")
        self.assertContains(result, f'href="{ride}"')
        self.assertNotContains(result, f'href="{booking}"')

    def test_calendar_matches_active_courses_only_and_no_personal_queries(self):
        self.login("view_calendar")
        month = timezone.localdate(self.start).strftime("%Y-%m")
        url = reverse("calendar_detail", args=[self.session.pk], query={"month": month})
        for query in ("Gruppen", "wuerzburg", "SFS Würz"):
            result = self.search(query)
            self.assertContains(result, f'href="{url}"')
            self.assertContains(result, self.course.name)
            self.assertNotContains(result, self.person.name)
            self.assertNotContains(result, "Buchungs-ID")
        self.assertContains(self.search(self.person.name), "Keine Treffer")
        CourseSeat.objects.update(status=BookingStatus.CANCELLED)
        self.assertContains(self.search(self.course.name), "Keine Treffer")

    def test_rides_include_history_exclude_removed_and_hidden_proposals(self):
        self.login("view_rides")
        past = self.ride("frueher", self.start - timedelta(days=30), currently_matches=False)
        ongoing = self.ride("läuft", timezone.now() - timedelta(days=1), currently_matches=False)
        self.ride("entfernt", self.start, removed_at=timezone.now())
        self.ride("nicht-mehr-passend", self.start, currently_matches=False)
        active = reverse("ride_detail", args=[self.case.pk])
        historic = reverse("ride_detail", args=[past.pk], query={"verlauf": "regulaer"})
        result = self.search("Würzburg")
        self.assertContains(result, 'class="workspace-search-hit"', count=3)
        self.assertContains(result, f'href="{reverse("ride_detail", args=[ongoing.pk])}"')
        self.assertContains(result, f'href="{active}"')
        self.assertContains(result, f'href="{historic}"')
        self.assertContains(self.search(f"Fahrgemeinschaft {past.pk}"), f'href="{historic}"')
        self.assertContains(self.search(self.course.name), f'href="{active}"')
        self.assertContains(self.search(self.person.email), "Keine Treffer")
        self.assertContains(self.search(self.person.name), "Keine Treffer")
        self.login("view_bookings")
        self.assertContains(self.search(self.person.email), f'href="{active}"')

    @override_settings(BMS_PRODUCTION=True)
    def test_production_search_excludes_test_people_sessions_seats_and_linked_data(self):
        self.login("view_people", "view_bookings", "view_calendar", "view_rides")
        person = Participant.objects.create(name="Verborgener Name", email="verborgen@example.invalid")
        session = CourseSession.objects.create(
            course=Course.objects.create(name="Verborgener Kurs"), school=School.WUERZBURG,
            starts_at=self.start, ends_at=self.start + timedelta(days=1), is_test=True,
        )
        seat = CourseSeat.objects.create(session=session, participant=person)
        self.case.seats.add(seat)
        self.ride("test", self.start, is_test=True).seats.add(self.seat)
        self.assertContains(self.search("Verborgen"), "Keine Treffer")
        self.assertContains(self.search(f"#{seat.pk}"), "Keine Treffer")
        self.assertContains(self.search("Würzburg"), "Fahrgemeinschaft ", count=1)
        self.assertNotContains(self.client.get(reverse("people"), {"person": person.pk}), person.name)

    def test_text_validation_escaping_and_bounded_fallback(self):
        self.login("view_people")
        for query in ("", "A", "A" * 101, "Alex\x00", "99999999999999999999999"):
            self.assertNotContains(self.search(query), 'class="workspace-search-hit"')
        Participant.objects.create(name="Beispiel <Code>")
        self.assertContains(self.search("<Code>"), "Beispiel &lt;Code&gt;")
        Participant.objects.bulk_create([Participant(name=f"Gruppe {n}") for n in range(25)])
        self.assertContains(self.search("Gruppe"), 'class="workspace-search-hit"', count=4)
        page = self.search("Gruppe", fragment=False)
        self.assertContains(page, 'class="workspace-search-hit"', count=20)
        self.assertContains(page, "Suchergebnisse")
        self.assertContains(page, 'value="Gruppe"')
        self.assertIn("no-store", page.headers["Cache-Control"])

    def test_one_query_per_authorized_category(self):
        self.login("view_people", "view_bookings", "view_calendar", "view_rides")
        self.user.get_user_permissions()
        with self.assertNumQueries(4):
            groups = {label: list(rows) for label, rows in _search(self.user, "Gruppe", 5)}
        self.assertEqual(len(groups["Buchungen"]), 1)
        self.assertEqual(len(groups["Lehrgänge"]), 1)
        self.assertEqual(len(groups["Fahrgemeinschaften"]), 1)
