from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from bookings.models import (
    BookingStatus, Course, CourseSeat, CourseSession, EmailEvent, Participant, RideCase, RideConfiguration,
    RideMailDelivery, RideNotice, RideParticipation, School,
)
from bookings.ride_segments import BERLIN
from bookings.rides_matching import remove_ride_case, sync_ride_cases
from mailimport.models import ParticipantRecognitionConfiguration, WorkerStatus
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test")
class BookingMediationTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        today = timezone.localdate(timezone=BERLIN)
        self.monday = datetime.combine(today + timedelta(days=14 - today.weekday()), time(9), BERLIN)
        self.first = self.booking("Erste")
        self.url = reverse("booking_detail", args=[self.first.pk])

    def booking(self, name, *, start=0, end=4, school=School.WUERZBURG):
        session = CourseSession.objects.create(
            course=Course.objects.create(name=f"Kurs {name}"), school=school,
            starts_at=self.monday + timedelta(days=start), ends_at=self.monday + timedelta(days=end, hours=5),
        )
        return CourseSeat.objects.create(
            session=session, status=BookingStatus.CONFIRMED,
            participant=Participant.objects.create(name=f"{name} Testperson", email=f"{name.lower()}@example.test"),
        )

    def detail(self):
        return self.client.get(self.url, secure=True)

    def test_exact_school_and_both_dates_required_before_read_only_pending_match(self):
        self.booking("FalscherOrt", school=School.GERETSRIED)
        self.booking("Kurz", end=3)
        self.assertContains(self.detail(), "Noch keine zweite passende Buchung")
        other = self.booking("Andere")
        response = self.detail()
        self.assertContains(response, "Abgleich ausstehend")
        self.assertNotContains(response, other.participant.name)
        self.assertNotContains(response, self.first.participant.email)
        self.assertFalse(RideCase.objects.exists())
        self.assertFalse(WorkerStatus.objects.exists())
        self.assertFalse(RideMailDelivery.objects.exists())

    def test_weekly_state_and_lead_days_use_each_berlin_departure(self):
        self.first.session.ends_at += timedelta(days=7)
        self.first.session.save()
        self.booking("ErsteWoche")
        RideConfiguration.objects.create(lead_days=14)
        sync_ride_cases()
        case = RideCase.objects.get()
        with CaptureQueriesContext(connection) as queries:
            response = self.detail()
        self.assertContains(response, "Woche 1")
        self.assertContains(response, "Woche 2")
        self.assertContains(response, "Bereit zur Vermittlung", count=1)
        self.assertContains(response, reverse("ride_detail", args=[case.pk]))
        self.assertContains(response, "Noch keine zweite passende Buchung", count=1)
        self.booking("ZweiteWoche", start=7, end=11)
        sync_ride_cases()
        with self.assertNumQueries(len(queries)):
            response = self.detail()
        self.assertContains(response, "Standby")
        self.assertContains(response, (self.monday - timedelta(days=7)).strftime("%d.%m.%Y"))
        self.assertContains(response, "Vermittlung ab")
        self.assertContains(response, "Noch nicht gestartet", count=2)

    def test_open_review_by_candidate_blocks_until_resolved_then_needs_sync(self):
        self.booking("Andere")
        event = EmailEvent.objects.create(
            kind=EmailEvent.Kind.APPROVAL, sha256="d" * 64, state=EmailEvent.State.NEEDS_REVIEW,
            review_context={"candidate_seat_id": self.first.pk},
        )
        self.assertContains(self.detail(), "Klärung offen")
        event.state = EmailEvent.State.REVIEWED
        event.save()
        self.assertContains(self.detail(), "Abgleich ausstehend")
        sync_ride_cases()
        self.assertContains(self.detail(), "Bereit zur Vermittlung")

    def test_no_stale_link_after_peer_lost_and_no_deduplication_across_ids(self):
        other = self.booking("Andere")
        sync_ride_cases()
        url = reverse("ride_detail", args=[RideCase.objects.get().pk])
        other.status = BookingStatus.CANCELLED
        other.save()
        response = self.detail()
        self.assertContains(response, "Noch keine zweite passende Buchung")
        self.assertNotContains(response, url)
        CourseSeat.objects.create(
            participant=self.first.participant, session=self.first.session, status=BookingStatus.CONFIRMED,
        )
        self.assertContains(self.detail(), "Mehrere Buchungen derselben Person")

    def test_missing_personal_address_and_non_matching_statuses_are_specific(self):
        configuration = ParticipantRecognitionConfiguration.objects.create(
            functional_addresses=[self.first.participant.email],
        )
        response = self.detail()
        self.assertContains(response, "Persönliche E-Mail fehlt")
        self.assertNotContains(response, "Abgleich ausstehend")
        configuration.delete()
        for status, label in (
            (BookingStatus.APPROVED, "Bestätigung steht aus"),
            (BookingStatus.CANCELLED, "Buchung storniert"),
            (BookingStatus.NEEDS_REVIEW, "Klärung offen"),
        ):
            self.first.status = status
            self.first.save()
            self.assertContains(self.detail(), label)
        self.first.session.is_online = True
        self.first.session.save()
        self.assertContains(self.detail(), "Online-Lehrgang")

    def test_removed_ride_is_not_awaiting_sync_and_completed_ride_shows_outcome(self):
        self.booking("Andere")
        sync_ride_cases()
        case = RideCase.objects.get()
        remove_ride_case(case.pk)
        response = self.detail()
        self.assertContains(response, "Manuell entfernt")
        self.assertNotContains(response, "Abgleich ausstehend")
        self.assertContains(response, reverse("ride_detail", args=[case.pk]))
        after = self.first.session.ends_at + timedelta(hours=5)
        RideCase.objects.filter(pk=case.pk).update(removed_at=None, ride_not_taken_at=after)
        with patch("bookings.booking_mediation.timezone") as clock:
            clock.now.return_value = after
            self.assertContains(self.detail(), "Nicht zustande gekommen")

    def test_personal_reply_is_scoped_to_this_seat_and_permissions(self):
        other = self.booking("Andere")
        sync_ride_cases()
        case = RideCase.objects.get()
        for seat, answer in ((self.first, "no"), (other, "yes")):
            RideParticipation.objects.create(
                seat=seat, case=case, session=seat.session, participant=seat.participant, answer=answer,
                email=seat.participant.email, token_digest=str(seat.pk).zfill(64), expires_at=seat.session.ends_at,
            )
        response = self.detail()
        self.assertContains(response, "Diese Buchung · Abgesagt")
        self.assertNotContains(response, "Zugesagt")
        self.assertNotContains(response, other.participant.email)
        self.assertNotContains(self.client.get(self.url), "Diese Buchung · Abgesagt")
        user = get_user_model().objects.create_user("booking-reader")
        grants = Permission.objects.filter(content_type__app_label="accounts")
        user.user_permissions.add(grants.get(codename="view_bookings"))
        self.client.force_login(user)
        restricted = self.detail()
        self.assertNotContains(restricted, 'id="booking-mediation-title"')
        self.assertNotContains(restricted, reverse("ride_detail", args=[case.pk]))
        user.user_permissions.add(grants.get(codename="view_rides"))
        reader = self.detail()
        self.assertContains(reader, reverse("ride_detail", args=[case.pk]))
        self.assertNotContains(reader, "Diese Buchung · Abgesagt")

    def test_invitation_delivery_failure_is_not_displayed_as_an_open_reply(self):
        self.booking("Andere")
        sync_ride_cases()
        entry = RideParticipation.objects.create(
            seat=self.first, case=RideCase.objects.get(), session=self.first.session,
            participant=self.first.participant, email=self.first.participant.email,
            token_digest="f" * 64, expires_at=self.first.session.ends_at,
        )
        notice = RideNotice.objects.create(participation=entry, kind=RideNotice.Kind.INVITATION)
        delivery = RideMailDelivery.objects.create(notice=notice, status=RideMailDelivery.Status.FAILED)
        self.assertContains(self.detail(), "Diese Buchung · Versand fehlgeschlagen")
        delivery.status = RideMailDelivery.Status.SENT
        delivery.save()
        self.assertContains(self.detail(), "Diese Buchung · Antwort offen")

    def test_manual_start_replaces_standby_and_personal_replies_do_not_follow_a_changed_email(self):
        other = self.booking("Andere")
        RideConfiguration.objects.create(lead_days=1)
        sync_ride_cases()
        case = RideCase.objects.get()
        self.assertContains(self.detail(), "Standby")
        for seat in (self.first, other):
            RideParticipation.objects.create(
                seat=seat, case=case, session=seat.session, participant=seat.participant, answer="yes",
                consented_at=timezone.now(), email=seat.participant.email,
                token_digest=str(seat.pk).zfill(64), expires_at=seat.session.ends_at,
            )
        response = self.detail()
        self.assertNotContains(response, "Standby")
        self.assertContains(response, "Kontakte freigegeben")
        self.assertContains(response, "Diese Buchung · Zugesagt")
        self.first.participant.email = "neu@example.test"
        self.first.participant.save()
        response = self.detail()
        self.assertNotContains(response, "Kontakte freigegeben")
        self.assertNotContains(response, "Diese Buchung · Zugesagt")
