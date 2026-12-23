from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    BookingStatus, Carpool, Course, CourseSeat, CourseSession, Participant, RideCase, RideMailDelivery,
    RideNotice, RideParticipation, School,
)
from tests.workspace_client import WorkspaceTestCase


class RideHistoryTests(WorkspaceTestCase):
    url = "/fahrgemeinschaften/verlauf/"

    def setUp(self):
        super().setUp()
        self.now = timezone.now()

    def history(self, **filters):
        with patch("bookings.ride_history.timezone.now", return_value=self.now):
            return self.client.get(self.url, filters)

    def case(self, name, *, days=-1, direction=RideCase.ROUND_TRIP, **fields):
        start = self.now + timedelta(days=days)
        end = start + timedelta(days=1)
        round_trip = direction == RideCase.ROUND_TRIP
        return RideCase.objects.create(
            match_key=name, school=School.WUERZBURG, direction=direction,
            travel_date=timezone.localdate(start), earliest=start, latest=start,
            return_date=timezone.localdate(end) if round_trip else None,
            return_earliest=end if round_trip else None, return_latest=end if round_trip else None,
            **fields,
        )

    def notice(self, case, participant, *kinds, answer=RideParticipation.Answer.NO):
        entry = RideParticipation.objects.create(
            case=case, participant=participant, email=participant.email,
            token_digest=f"{case.pk:032x}{participant.pk:032x}", expires_at=self.now - timedelta(minutes=1),
            answer=answer, consented_at=self.now - timedelta(days=2) if answer == RideParticipation.Answer.YES else None,
        )
        RideNotice.objects.bulk_create([RideNotice(participation=entry, kind=kind) for kind in kinds])
        return entry

    def test_history_requires_ride_view_access(self):
        self.assertRedirects(Client().get(self.url), f"/anmelden/?next={self.url}", fetch_redirect_response=False)
        reader = get_user_model().objects.create_user("ride-history-reader")
        self.client.force_login(reader)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        reader.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="view_rides"))
        self.assertContains(self.client.get(self.url), "Verlauf der Fahrgemeinschaften")
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_history_separates_regular_test_and_removed_proposals(self):
        past = self.case("past", days=-3)
        self.case("started", days=0)
        closed = self.case("closed", days=4, status=RideCase.Status.CLOSED)
        self.case("future-open", days=7)
        self.case("legacy", direction=Carpool.Direction.OUTBOUND)
        test = self.case("past-test", is_test=True)
        removed = self.case("future-removed", days=9, removed_at=self.now)
        removed_test = self.case("past-removed-test", is_test=True, removed_at=self.now - timedelta(minutes=1))

        for mode, cases in (
            ("regulaer", [closed, past]),
            ("test", [test]),
            ("entfernt", [removed, removed_test]),
        ):
            with self.subTest(mode=mode):
                response = self.history(verlauf=mode)
                self.assertEqual(list(response.context["page_obj"]), cases)
                for case in cases:
                    self.assertContains(response, f'{reverse("ride_detail", args=[case.pk])}?verlauf={mode}')
        self.assertEqual(list(self.history(verlauf="invalid").context["page_obj"]), [closed, past])
        self.assertEqual(list(self.history().context["page_obj"]), [closed, past])

    def test_cards_paginate_the_completed_periods_independently_of_the_active_list(self):
        past = [self.case(f"archive-{index}", days=-index) for index in range(1, 6)]
        upcoming = self.case("upcoming", days=2)
        first = self.client.get(reverse("rides"), {"phase": "ready", "zeitraum": "monat"})
        self.assertEqual(list(first.context["page_obj"]), [upcoming])
        self.assertEqual(list(first.context["history_page"]), past[:4])
        self.assertContains(first, 'id="vergangene-fahrgemeinschaften"')
        self.assertContains(first, "?phase=ready&amp;zeitraum=monat&amp;verlauf_seite=2#vergangene-fahrgemeinschaften")
        second = self.client.get(reverse("rides"), {"phase": "ready", "zeitraum": "monat", "verlauf_seite": "2"})
        self.assertEqual(list(second.context["page_obj"]), [upcoming])
        self.assertEqual(list(second.context["history_page"]), past[4:])
        self.assertContains(second, '?phase=ready&amp;zeitraum=jahr&amp;verlauf_seite=2">Jahr</a>')

    def test_card_actions_preserve_both_pages_and_filters_and_recalculate_the_summary(self):
        past = [self.case(f"previous-{i}", days=-i) for i in range(1, 6)]
        for i in range(26):
            self.case(f"next-{i}", days=100 + i)
        target = past[-1]
        person = Participant.objects.create(name="Testperson", email="card@example.invalid")
        self.notice(target, person, RideNotice.Kind.CONTACTS, answer=RideParticipation.Answer.YES)
        filters = {"status": "open", "phase": "standby", "zeitraum": "gesamt", "page": "2", "verlauf_seite": "2"}
        listing = self.client.get(reverse("rides"), filters)
        self.assertContains(listing, f'id="fahrt-{target.pk}"')
        self.assertEqual(listing.context["history_metrics"]["awaiting_confirmation"], 1)
        for key, value in filters.items():
            self.assertContains(listing, f'name="{key}" value="{value}"')
        action = reverse("ride_confirm", args=[target.pk])
        for previous, result, confirmed, not_taken in (
            ("0", "not_taken", 0, 1), ("not_taken", "0", 0, 0), ("0", "1", 1, 0), ("1", "0", 0, 0),
        ):
            with self.subTest(previous=previous, result=result):
                response = self.client.post(action, filters | {
                    "quelle": "kachel", "expected_outcome": previous, "confirmed": result,
                }, follow=True)
                self.assertRedirects(response, reverse("rides", query=filters, fragment=f"fahrt-{target.pk}"))
                self.assertEqual(response.context["page_obj"].number, 2)
                self.assertEqual(list(response.context["history_page"]), [target])
                self.assertContains(response, f'name="expected_outcome" value="{result}"')
                metrics = response.context["history_metrics"]
                self.assertEqual(metrics["confirmed"], confirmed)
                self.assertEqual(metrics["not_taken"], not_taken)
                self.assertEqual(metrics["awaiting_confirmation"], 1 - confirmed - not_taken)
                self.assertEqual(metrics["yes"], 1)

    def test_metric_periods_use_berlin_departure_day_for_past_rides_and_open_replies(self):
        self.now = datetime(2026, 11, 30, 23, 30, tzinfo=UTC)
        prior_year = self.case("prior-year", days=-400, ride_not_taken_at=self.now)
        previous_month = self.case("previous-month", days=-1, ride_confirmed_at=self.now)
        person = Participant.objects.create(name="Synthetische Person", email="periods@example.com")
        self.notice(prior_year, person)
        self.notice(previous_month, person, RideNotice.Kind.CONTACTS, answer=RideParticipation.Answer.YES)

        course = Course.objects.create(name="Synthetischer Lehrgang")
        for case in (self.case("current-month", days=1), self.case("next-year", days=35)):
            session = CourseSession.objects.create(
                course=course, school=case.school, starts_at=case.earliest, ends_at=case.return_latest,
            )
            seat = CourseSeat.objects.create(session=session, participant=person, status=BookingStatus.CONFIRMED)
            case.seats.add(seat)
            entry = RideParticipation.objects.create(
                case=case, participant=person, email=person.email, seat=seat, session=session,
                token_digest=f"{case.pk:032x}{person.pk:032x}", expires_at=case.return_latest,
            )
            invite = RideNotice.objects.create(participation=entry, kind=RideNotice.Kind.INVITATION)
            RideMailDelivery.objects.create(notice=invite, status=RideMailDelivery.Status.SENT)

        all_metrics = {
            "proposals": 2, "confirmed": 1, "not_taken": 1, "released": 1, "yes": 1, "no": 1, "outstanding": 2,
        }
        with patch("django.utils.timezone.now", return_value=self.now):
            client = self.authenticated_client()
            for value, label, expected in (
                ("monat", "Monat", dict.fromkeys(all_metrics, 0) | {"outstanding": 1}),
                ("jahr", "Jahr", all_metrics | {"proposals": 1, "not_taken": 0, "no": 0, "outstanding": 1}),
                ("gesamt", "Gesamt", all_metrics),
                ("unbekannt", "Gesamt", all_metrics),
            ):
                with self.subTest(period=value):
                    response = client.get(reverse("rides"), {"zeitraum": value}, headers={"X-BMS-Live": "1"})
                    self.assertContains(response, f'aria-current="page">{label}</a>')
                    metrics = response.context["history_metrics"]
                    self.assertEqual({key: metrics[key] for key in expected}, expected)
                    self.assertEqual(response.context["active_count"], 2)
                    self.assertEqual(list(response.context["history_page"]), [previous_month, prior_year])

    def test_summary_separates_confirmations_answers_and_estimated_legs(self):
        confirmed = self.case("confirmed", days=-3, ride_confirmed_at=self.now)
        awaiting = self.case("awaiting", days=-2)
        hidden = self.case("removed", days=-3, removed_at=self.now, ride_confirmed_at=self.now)
        test = self.case("test", days=-3, is_test=True, ride_confirmed_at=self.now)
        days_until_tuesday = (1 - timezone.localtime(self.now).weekday()) % 7 or 7
        upcoming = self.case("active-requests", days=days_until_tuesday)
        people = [
            Participant.objects.create(name=f"Synthetische Person {number}", email=f"history-{number}@example.com")
            for number in range(4)
        ]
        contacts = RideNotice.Kind.CONTACTS
        for person in people[:3]:
            self.notice(confirmed, person, contacts, contacts, answer=RideParticipation.Answer.YES)
        sent = self.notice(confirmed, people[3], RideNotice.Kind.INVITATION, answer=RideParticipation.Answer.PENDING)
        RideMailDelivery.objects.create(notice=sent.notices.get(), status=RideMailDelivery.Status.SENT)
        for person in people[:2]:
            self.notice(awaiting, person, contacts, answer=RideParticipation.Answer.YES)
        self.notice(awaiting, people[2], contacts, RideNotice.Kind.WITHDRAWAL)
        unsent = self.notice(awaiting, people[3], RideNotice.Kind.INVITATION, answer=RideParticipation.Answer.PENDING)
        RideMailDelivery.objects.create(notice=unsent.notices.get())
        self.notice(hidden, people[0], contacts, answer=RideParticipation.Answer.YES)
        self.notice(test, people[1], contacts, answer=RideParticipation.Answer.YES)
        session = CourseSession.objects.create(
            course=Course.objects.create(name="Synthetischer Lehrgang"),
            school=upcoming.school, starts_at=upcoming.earliest, ends_at=upcoming.return_latest,
        )
        for person in people[2:]:
            seat = CourseSeat.objects.create(session=session, participant=person, status=BookingStatus.CONFIRMED)
            upcoming.seats.add(seat)
            entry = RideParticipation.objects.create(
                case=upcoming, participant=person, email=person.email, seat=seat, session=session,
                token_digest=f"{upcoming.pk:032x}{person.pk:032x}", expires_at=upcoming.return_latest,
            )
            invite = RideNotice.objects.create(participation=entry, kind=RideNotice.Kind.INVITATION)
            if person == people[2]:
                RideMailDelivery.objects.create(notice=invite, status=RideMailDelivery.Status.SENT)

        with patch("django.utils.timezone.now", return_value=self.now):
            response = self.client.get(reverse("rides"), {"phase": "ongoing"})
        self.assertEqual(response.context["history_metrics"], {
            "proposals": 2, "released": 2, "confirmed": 1, "not_taken": 0, "awaiting_confirmation": 1,
            "yes": 5, "no": 1, "unanswered": 1, "response_rate": 86,
            "potential_saved_legs": 6, "outstanding": 1,
        })
        self.assertContains(response, "<div><dt>Rücklauf</dt><dd>86 %</dd></div>", html=True)
        self.assertContains(response, 'aria-current="page">Gesamt</a>')
        self.assertContains(response, "Einzelstrecken geschätzt")
        for person in people:
            self.assertNotContains(response, person.name)
            self.assertNotContains(response, person.email)

    def test_negative_outcome_resolves_only_this_ride_and_preserves_responses(self):
        first = self.case("first", days=-2)
        second = self.case("second", days=-3)
        for number in range(2):
            person = Participant.objects.create(name=f"Testperson {number}", email=f"ride-{number}@example.invalid")
            for case in (first, second):
                self.notice(case, person, RideNotice.Kind.CONTACTS, answer=RideParticipation.Answer.YES)

        overview = reverse("rides")
        before = self.client.get(overview)
        metrics = before.context["history_metrics"]
        self.assertEqual(metrics["awaiting_confirmation"], 2)
        self.assertEqual(metrics["potential_saved_legs"], 4)
        self.assertContains(before, "Fahrtergebnis offen", count=2)
        action = reverse("ride_confirm", args=[first.pk])
        saved = self.client.post(action, {
            "confirmed": "not_taken", "expected_outcome": "0", "verlauf": "regulaer", "page": "2",
        }, follow=True)
        self.assertContains(saved, "Fahrtergebnis gespeichert.")
        self.assertContains(saved, "Nicht zustande gekommen")
        self.assertContains(saved, "Ergebnis zurücksetzen")
        self.assertContains(saved, 'name="page" value="2"')
        first.refresh_from_db()
        self.assertIsNotNone(first.ride_not_taken_at)
        self.assertIsNone(first.ride_confirmed_at)
        history = self.history()
        self.assertContains(history, "Nicht zustande gekommen")
        self.assertContains(history, timezone.localtime(first.ride_not_taken_at).strftime("%d.%m.%Y"))
        self.assertEqual(history.context["totals"]["confirmed"], 0)
        updated = self.client.get(overview, headers={"X-BMS-Live": "1"})
        self.assertContains(updated, "Fahrtergebnis offen", count=1)
        self.assertContains(updated, "Nicht zustande gekommen", count=1)
        self.assertContains(updated, "<div><dt>Ausgefallen</dt><dd>1</dd></div>", html=True)
        self.assertEqual(updated.context["history_metrics"], metrics | {
            "not_taken": 1, "awaiting_confirmation": 1, "potential_saved_legs": 2,
        })

        self.client.post(action, {"confirmed": "0", "expected_outcome": "not_taken"})
        self.assertEqual(self.client.get(overview).context["history_metrics"], metrics)
        self.client.post(action, {"confirmed": "1", "expected_outcome": "0"})
        self.assertEqual(self.client.get(overview).context["history_metrics"], metrics | {
            "confirmed": 1, "awaiting_confirmation": 1,
        })

    def test_counts_only_explicit_confirmation_and_deduplicates_release_evidence(self):
        confirmed = self.case("confirmed", ride_confirmed_at=self.now)
        closed = self.case("closed", status=RideCase.Status.CLOSED)
        test = self.case("test", is_test=True, ride_confirmed_at=self.now)
        removed = self.case("removed", removed_at=self.now, ride_confirmed_at=self.now)
        first, second, third = [
            Participant.objects.create(name=f"Synthetische Person {number}", email=f"history-{number}@example.invalid")
            for number in range(3)
        ]
        self.notice(confirmed, first, RideNotice.Kind.CONTACTS, RideNotice.Kind.CONTACTS, RideNotice.Kind.WITHDRAWAL)
        self.notice(closed, first, RideNotice.Kind.CONTACTS)
        self.notice(closed, second, RideNotice.Kind.CONTACTS)
        self.notice(closed, third, RideNotice.Kind.INVITATION, RideNotice.Kind.NEW_PEER)
        self.notice(test, third, RideNotice.Kind.CONTACTS)
        self.notice(removed, third, RideNotice.Kind.CONTACTS)

        response = self.history()
        self.assertEqual(response.context["totals"], {"proposals": 2, "people": 2, "confirmed": 1})
        self.assertContains(response, "Fahrt bestätigt")
        self.assertContains(response, "Abgeschlossen")
        for participant in (first, second, third):
            self.assertNotContains(response, participant.name)
            self.assertNotContains(response, participant.email)
        for mode in ("test", "entfernt"):
            self.assertEqual(self.history(verlauf=mode).context["totals"], {"proposals": 1, "people": 1, "confirmed": 1})

    def test_pagination_preserves_mode_and_totals_cover_the_full_selection(self):
        cases = [self.case(f"test-{index}", is_test=True) for index in range(26)]
        first = self.history(verlauf="test")
        self.assertContains(first, "?verlauf=test&amp;page=2")

        second = self.history(verlauf="test", page=2)
        self.assertEqual(list(second.context["page_obj"]), [cases[0]])
        self.assertEqual(second.context["totals"], {"proposals": 26, "people": 0, "confirmed": 0})
        self.assertContains(second, f'{reverse("ride_detail", args=[cases[0].pk])}?verlauf=test&amp;page=2')
