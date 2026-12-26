from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch

from django.db import connections
from django.contrib.sessions.models import Session
from django.test import Client, TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from bookings import ride_mail
from bookings.booking_deletion import BookingDeletionResult, delete_booking, deletion_token
from bookings.models import (
    BookingStatus, Course, CourseSeat, CourseSession, Participant, RideCase, RideMailDelivery, RideNotice,
    RideParticipation, School,
)
from bookings.ride_codes import code_digest, compact_code_v1, legacy_code
from bookings.ride_participation import invite_code, participation_for_code, redeem_ride_code
from mailimport import outbound


def make_notice(*, is_test=False, sequence=1, days_until_start=3):
    start = timezone.now() + timedelta(days=days_until_start)
    end = start + timedelta(days=1)
    session = CourseSession.objects.create(
        course=Course.objects.create(name="Synthetischer Lehrgang"), school=School.WUERZBURG,
        starts_at=start, ends_at=end, is_test=is_test,
    )
    case = RideCase.objects.create(
        match_key=f"synthetic-ride-mail-{sequence}", school=session.school, is_test=is_test,
        direction=RideCase.ROUND_TRIP, travel_date=timezone.localdate(start), return_date=timezone.localdate(end),
        earliest=start, latest=start, return_earliest=end, return_latest=end,
    )
    seats = [CourseSeat.objects.create(
        session=session, participant=Participant.objects.create(
            name=f"Synthetische Person {sequence}-{index}",
            email=f"ride-{sequence}-{index}@{'example.invalid' if is_test else 'example.com'}",
        ), status=BookingStatus.CONFIRMED, is_test=is_test,
    ) for index in (1, 2)]
    case.seats.set(seats)
    seat = seats[0]
    entry = RideParticipation(
        case=case, seat=seat, session=session, participant=seat.participant,
        email=seat.participant.email, expires_at=end + timedelta(days=1),
    )
    entry.token_digest = code_digest(legacy_code(entry.token_seed))
    entry.short_token_digest = code_digest(compact_code_v1(entry.token_seed))
    entry.save()
    return RideNotice.objects.create(participation=entry, kind=RideNotice.Kind.INVITATION)


def sent_code(transport):
    return transport.call_args.kwargs["body"].split("#", 1)[1].splitlines()[0]


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test")
class RideMailTests(TestCase):
    def setUp(self):
        super().setUp()
        self.enabled = self.enterContext(patch.object(outbound, "outbound_enabled", return_value=True))
        self.transport = self.enterContext(patch.object(outbound, "send_ride_mail"))

    def test_disabled_or_synthetic_notices_are_not_queued_or_retroactively_sent(self):
        live, synthetic = make_notice(), make_notice(is_test=True, sequence=2)
        self.enabled.return_value = False
        self.assertEqual(ride_mail.queue_ride_notices([live]), 0)
        self.enabled.return_value = True
        self.assertEqual(ride_mail.queue_ride_notices([synthetic]), 0)
        with self.assertRaises(ValueError):
            ride_mail.queue_ride_resend(synthetic.pk)

        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        self.assertFalse(RideMailDelivery.objects.exists())
        self.transport.assert_not_called()

    def test_failed_transport_is_recorded_and_only_explicit_resend_mints_a_new_code(self):
        notice = make_notice()
        self.transport.side_effect = outbound.SMTPDeliveryError()
        self.assertEqual(ride_mail.queue_ride_notices([notice]), 1)
        self.assertEqual(ride_mail.queue_ride_notices([notice]), 0)
        first = notice.deliveries.get()
        self.assertEqual(first.status, RideMailDelivery.Status.PENDING)

        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        first.refresh_from_db()
        self.assertEqual(first.status, RideMailDelivery.Status.FAILED)
        self.assertIsNotNone(first.finished_at)
        original_message = self.transport.call_args.kwargs
        original_code = sent_code(self.transport)
        self.assertIsNone(participation_for_code(original_code))
        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        self.assertEqual(self.transport.call_count, 1)

        second = ride_mail.queue_ride_resend(notice.pk)
        with self.assertRaises(ValueError):
            ride_mail.queue_ride_resend(notice.pk)
        self.transport.side_effect = None
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        second.refresh_from_db()
        self.assertEqual(second.status, RideMailDelivery.Status.SENT)
        self.assertIsNotNone(second.finished_at)
        resent_message = self.transport.call_args.kwargs
        resent_code = sent_code(self.transport)
        self.assertEqual(resent_message["recipient"], "ride-1-1@example.com")
        self.assertTrue(resent_code != original_code)
        self.assertEqual(second.access_code_digest, code_digest(resent_code.replace("-", "")))
        self.assertEqual(redeem_ride_code(resent_code), notice.participation)
        self.assertIsNone(redeem_ride_code(resent_code))
        self.assertNotEqual(resent_message["message_id"], original_message["message_id"])
        self.assertEqual(list(notice.deliveries.all()), [second, first])

    def test_successful_resend_replaces_only_earlier_codes_for_the_same_notice(self):
        notice = make_notice(days_until_start=10)
        ride_mail.queue_ride_notices([notice])
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        first = sent_code(self.transport)
        self.assertEqual(participation_for_code(first), notice.participation)

        ride_mail.queue_ride_resend(notice.pk)
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        second = sent_code(self.transport)
        self.assertIsNone(redeem_ride_code(first))
        self.assertEqual(participation_for_code(second), notice.participation)

        delivery = notice.deliveries.first()
        self.assertEqual(delivery.access_code_expires_at - delivery.claimed_at, timedelta(days=7))
        expiry = timezone.localtime(delivery.access_code_expires_at)
        self.assertIn(f"bis {expiry:%d.%m.%Y um %H:%M} Uhr gültig", self.transport.call_args.kwargs["body"])
        with patch("django.utils.timezone.now", return_value=delivery.claimed_at + timedelta(days=4)):
            self.assertEqual(participation_for_code(second), notice.participation)
        with patch("django.utils.timezone.now", return_value=delivery.access_code_expires_at):
            self.assertIsNone(redeem_ride_code(second))

    def test_invitation_code_expires_when_its_participation_ends(self):
        notice = make_notice()
        ride_mail.queue_ride_notices([notice])
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        delivery = notice.deliveries.get()
        self.assertEqual(delivery.access_code_expires_at, notice.participation.expires_at)
        with patch("django.utils.timezone.now", return_value=delivery.access_code_expires_at):
            self.assertIsNone(redeem_ride_code(sent_code(self.transport)))

    @override_settings(ALLOWED_HOSTS=["mitfahren.example.test"])
    def test_expired_session_can_be_reopened_with_a_code_requested_in_the_portal(self):
        notice = make_notice(days_until_start=10)
        ride_mail.queue_ride_notices([notice])
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        original_code = sent_code(self.transport)
        client = Client(enforce_csrf_checks=True)
        headers = {"HTTP_HOST": "mitfahren.example.test", "HTTP_ORIGIN": "https://mitfahren.example.test"}
        path = reverse("ride_portal")

        def post(data):
            return client.post(
                path, data, secure=True, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value, **headers,
            )

        email = notice.participation.email
        request_url = reverse("ride_portal", query={"zugang": "anfordern"})
        initial = client.get(path, secure=True, **headers)
        self.assertContains(initial, f'href="{request_url}">Neuen Code anfordern</a>')
        self.assertContains(initial, 'name="code"')
        self.assertContains(initial, 'autocomplete="one-time-code"')
        self.assertContains(initial, 'aria-describedby="portal-code-instructions"')
        self.assertNotContains(initial, 'name="email"')
        request_page = client.get(request_url, secure=True, **headers)
        self.assertContains(request_page, 'name="email"')
        self.assertNotContains(request_page, 'name="code"')
        denied = client.post(path, {"action": "request-code", "email": email}, secure=True, **headers)
        self.assertEqual(denied.status_code, 403)
        self.assertFalse(RideNotice.objects.filter(kind=RideNotice.Kind.ACCESS).exists())
        self.assertRedirects(post({"code": original_code}), path, fetch_redirect_response=False)
        self.assertIsNone(participation_for_code(original_code))

        now = notice.deliveries.get().claimed_at + timedelta(days=3)
        with patch("django.utils.timezone.now", return_value=now):
            self.assertContains(client.get(path, secure=True, **headers), "Neuen Code anfordern")
            invalid = post({"action": "request-code", "email": "ungueltig"})
            self.assertContains(invalid, 'aria-invalid="true"', status_code=400)
            self.assertContains(invalid, 'name="email"', status_code=400)
            self.assertNotContains(invalid, 'name="code"', status_code=400)
            joined = reverse("ride_portal", query={"zugang": "angefordert"})
            for address in ("unbekannt@example.com", email.upper()):
                requested = post({"action": "request-code", "email": address})
                self.assertRedirects(requested, joined, fetch_redirect_response=False)
                self.assertNotContains(requested, address, status_code=302)
                result = client.get(joined, secure=True, **headers)
                self.assertContains(result, "Wenn zu dieser Adresse eine aktive Teilnahme vorliegt")
                self.assertContains(result, f'href="{path}">Code eingeben</a>')
                self.assertNotContains(result, 'name="email"')
                self.assertNotContains(result, 'name="code"')
                self.assertNotContains(result, notice.participation.participant.name)

            self.assertEqual(self.transport.call_count, 1)
            self.assertEqual(ride_mail.deliver_ride_mail(), 1)
            self.assertEqual(self.transport.call_args.kwargs["recipient"], email)
            self.assertIn("Neuer Zugangscode zur Fahrgemeinschaft", self.transport.call_args.kwargs["subject"])
            replacement = sent_code(self.transport)
            self.assertIsNone(redeem_ride_code(original_code))
            self.assertRedirects(post({"code": replacement}), path, fetch_redirect_response=False)
            self.assertIsNone(participation_for_code(replacement))
            self.assertContains(client.get(path, secure=True, **headers), notice.participation.participant.name)

        renewal = RideMailDelivery.objects.get(notice__kind=RideNotice.Kind.ACCESS)
        self.assertEqual(renewal.access_code_expires_at - renewal.claimed_at, timedelta(hours=24))

    def test_access_request_requires_an_issued_invitation_and_rechecks_eligibility_at_delivery(self):
        notice = make_notice()
        email = notice.participation.email
        ride_mail.queue_ride_notices([notice])
        ride_mail.queue_ride_access_request(email)
        self.assertFalse(RideNotice.objects.filter(kind=RideNotice.Kind.ACCESS).exists())
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        with override_settings(BMS_SMTP_PILOT_RECIPIENTS="different@example.com"):
            ride_mail.queue_ride_access_request(email)
        self.enabled.return_value = False
        ride_mail.queue_ride_access_request(email)
        self.assertFalse(RideNotice.objects.filter(kind=RideNotice.Kind.ACCESS).exists())

        self.enabled.return_value = True
        ride_mail.queue_ride_access_request(email)
        CourseSeat.objects.filter(pk=notice.participation.seat_id).update(status=BookingStatus.CANCELLED)
        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        self.assertEqual(RideMailDelivery.objects.get(notice__kind=RideNotice.Kind.ACCESS).status,
                         RideMailDelivery.Status.CANCELLED)
        self.assertEqual(self.transport.call_count, 1)

    def test_repeat_requests_reuse_the_notice_and_only_supersede_earlier_renewal_codes(self):
        invitation = make_notice()
        email = invitation.participation.email
        ride_mail.queue_ride_notices([invitation])
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        original = sent_code(self.transport)
        ride_mail.queue_ride_access_request(email)
        ride_mail.queue_ride_access_request(email)
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        first = sent_code(self.transport)
        ride_mail.queue_ride_access_request(email)
        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        renewal = RideNotice.objects.get(kind=RideNotice.Kind.ACCESS)
        self.assertEqual(renewal.deliveries.count(), 1)
        with patch("django.utils.timezone.now", return_value=timezone.now() + timedelta(minutes=6)):
            ride_mail.queue_ride_access_request(email)
            self.assertEqual(ride_mail.deliver_ride_mail(), 1)
            self.assertIsNone(participation_for_code(first))
            self.assertEqual(redeem_ride_code(sent_code(self.transport)), invitation.participation)
            self.assertEqual(participation_for_code(original), invitation.participation)
        self.assertEqual(renewal.deliveries.count(), 2)

    def test_access_request_counts_multiple_courses_as_one_wave_across_minute_boundaries(self):
        first = make_notice(days_until_start=4)
        second = make_notice(sequence=2, days_until_start=7)
        person = first.participation.participant
        CourseSeat.objects.filter(pk=second.participation.seat_id).update(participant=person)
        RideParticipation.objects.filter(pk=second.participation_id).update(participant=person, email=person.email)
        for notice in (first, second):
            RideMailDelivery.objects.create(notice=notice, status=RideMailDelivery.Status.SENT)

        requests = RideMailDelivery.objects.filter(notice__kind=RideNotice.Kind.ACCESS)
        start = timezone.now().replace(second=59)
        for index, minute in enumerate((0, 6, 12)):
            with patch("django.utils.timezone.now", return_value=start + timedelta(minutes=minute)):
                ride_mail.queue_ride_access_request(person.email.upper())
            self.assertEqual(requests.filter(status=RideMailDelivery.Status.PENDING).count(), 2)
            if not index:
                # The first wave wrote its second row just over the minute boundary.
                requests.filter(notice__participation=second.participation).update(created_at=start + timedelta(seconds=2))
            requests.update(status=RideMailDelivery.Status.SENT)

        with patch("django.utils.timezone.now", return_value=start + timedelta(minutes=18)):
            ride_mail.queue_ride_access_request(person.email)
            self.assertEqual(requests.count(), 6)
            # Staff can still explicitly resend a notice.
            self.assertIsNotNone(ride_mail.queue_ride_resend(first.pk))
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=1, seconds=3)):
            ride_mail.queue_ride_access_request(person.email)
        self.assertEqual(requests.count(), 8)

    def test_access_limit_follows_normalized_recipient_across_retired_rides_for_24_hours(self):
        first = make_notice(days_until_start=4)
        second = make_notice(sequence=2, days_until_start=7)
        other = make_notice(sequence=3, days_until_start=8)
        person = first.participation.participant
        for notice in (first, second, other):
            RideMailDelivery.objects.create(notice=notice, status=RideMailDelivery.Status.SENT)
        requests = RideMailDelivery.objects.filter(notice__kind=RideNotice.Kind.ACCESS)
        start = timezone.now()
        for minute in (0, 6, 12, 60, 66, 72):
            with patch("django.utils.timezone.now", return_value=start + timedelta(minutes=minute)):
                ride_mail.queue_ride_access_request(person.email)
            requests.update(status=RideMailDelivery.Status.SENT)
        self.assertEqual(requests.count(), 6)

        RideParticipation.objects.filter(pk=first.participation_id).update(retired_at=start + timedelta(hours=2))
        CourseSeat.objects.filter(pk=second.participation.seat_id).update(participant=person)
        RideParticipation.objects.filter(pk=second.participation_id).update(participant=person, email=person.email)
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=23, minutes=59)):
            ride_mail.queue_ride_access_request(f" {person.email.upper()} ")
            self.assertFalse(requests.filter(notice__participation=second.participation).exists())
            ride_mail.queue_ride_access_request(other.participation.email)
            self.assertTrue(requests.filter(notice__participation=other.participation).exists())
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=24)):
            ride_mail.queue_ride_access_request(person.email)
        self.assertTrue(requests.filter(notice__participation=second.participation).exists())

    @override_settings(ALLOWED_HOSTS=["mitfahren.example.test"])
    def test_delivery_link_needs_a_csrf_checked_post_and_establishes_an_expiring_session(self):
        notice = make_notice()
        ride_mail.queue_ride_notices([notice])
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        code = sent_code(self.transport)
        client = Client(enforce_csrf_checks=True)
        headers = {"HTTP_HOST": "mitfahren.example.test", "HTTP_ORIGIN": "https://mitfahren.example.test"}
        path = reverse("ride_portal")
        self.assertEqual(client.get(path, secure=True, **headers).status_code, 200)
        self.assertEqual(client.post(path, {"code": code}, secure=True, **headers).status_code, 403)
        self.assertEqual(participation_for_code(code), notice.participation)

        response = client.post(
            path, {"code": code}, secure=True, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value, **headers,
        )
        self.assertRedirects(response, path, fetch_redirect_response=False)
        self.assertContains(client.get(path, secure=True, **headers), notice.participation.participant.name)
        self.assertIsNone(participation_for_code(code))
        session = Session.objects.get(session_key=client.cookies["sessionid"].value)
        self.assertLessEqual(session.expire_date, timezone.now() + timedelta(hours=24))
        replay = client.post(
            path, {"code": code}, secure=True, HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value, **headers,
        )
        self.assertEqual(replay.status_code, 400)
        self.assertContains(client.get(path, secure=True, **headers), notice.participation.participant.name)

    def test_removed_booking_is_rechecked_before_smtp(self):
        notice = make_notice()
        ride_mail.queue_ride_notices([notice])
        CourseSeat.objects.filter(pk=notice.participation.seat_id).update(status=BookingStatus.CANCELLED)

        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        self.assertEqual(notice.deliveries.get().status, RideMailDelivery.Status.CANCELLED)
        self.assertFalse(ride_mail.can_resend_ride_notice(notice))
        with self.assertRaises(ValueError):
            ride_mail.queue_ride_resend(notice.pk)
        self.transport.assert_not_called()

    def test_pilot_queue_skips_older_unapproved_job_and_retains_it_for_later(self):
        blocked, approved = make_notice(), make_notice(sequence=2)
        entry = approved.participation
        entry.email = entry.email.upper()
        entry.save(update_fields=["email"])
        Participant.objects.filter(pk=entry.participant_id).update(email=entry.email)
        with override_settings(BMS_SMTP_PILOT_RECIPIENTS="ride-2-1@example.com"):
            self.assertTrue(ride_mail.can_resend_ride_notice(approved))
        ride_mail.queue_ride_notices([blocked, approved])

        with override_settings(BMS_SMTP_PILOT_RECIPIENTS="RIDE-2-1@example.com"):
            self.assertEqual(ride_mail.deliver_ride_mail(limit=1), 1)

        self.assertEqual(blocked.deliveries.get().status, RideMailDelivery.Status.PENDING)
        self.assertEqual(approved.deliveries.get().status, RideMailDelivery.Status.SENT)
        self.assertEqual(self.transport.call_args.kwargs["recipient"], approved.participation.email)
        self.assertEqual(ride_mail.deliver_ride_mail(), 1)
        self.assertEqual(blocked.deliveries.get().status, RideMailDelivery.Status.SENT)

    @override_settings(BMS_SMTP_PILOT_RECIPIENTS="different@example.com")
    def test_resend_cannot_queue_address_outside_the_pilot(self):
        notice = make_notice()
        self.assertFalse(ride_mail.can_resend_ride_notice(notice))
        with self.assertRaises(ValueError):
            ride_mail.queue_ride_resend(notice.pk)
        self.assertFalse(notice.deliveries.exists())

    def test_late_transport_release_block_releases_claim_without_failing_job(self):
        notice = make_notice()
        ride_mail.queue_ride_notices([notice])

        for release_error in (outbound.SMTPPilotRecipientBlocked, outbound.SMTPReleaseBlocked):
            with self.subTest(release=release_error.__name__):
                self.transport.side_effect = release_error()

                self.assertEqual(ride_mail.deliver_ride_mail(), 0)

                delivery = notice.deliveries.get()
                self.assertEqual(delivery.status, RideMailDelivery.Status.PENDING)
                self.assertIsNone(delivery.claimed_at)
                self.assertIsNone(delivery.finished_at)

    def test_abandoned_claim_is_shown_as_uncertain_and_is_never_replayed(self):
        notice = make_notice()
        ride_mail.queue_ride_notices([notice])
        notice.deliveries.update(status=RideMailDelivery.Status.SENDING, claimed_at=timezone.now() - timedelta(hours=1))

        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        self.assertEqual(notice.deliveries.get().status, RideMailDelivery.Status.UNCERTAIN)
        self.assertTrue(ride_mail.can_resend_ride_notice(notice))
        self.transport.assert_not_called()

    def test_unacknowledged_smtp_attempt_is_not_replayed_automatically(self):
        notice = make_notice()
        ride_mail.queue_ride_notices([notice])
        self.transport.side_effect = outbound.SMTPDeliveryUncertain()

        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        self.assertEqual(notice.deliveries.get().status, RideMailDelivery.Status.UNCERTAIN)
        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        self.assertEqual(self.transport.call_count, 1)
        self.assertTrue(ride_mail.can_resend_ride_notice(notice))

    def test_staff_can_replace_expired_code_after_an_uncertain_delivery_even_during_the_course(self):
        notice = make_notice(days_until_start=10)
        self.transport.side_effect = outbound.SMTPDeliveryUncertain()
        ride_mail.queue_ride_notices([notice])
        self.assertEqual(ride_mail.deliver_ride_mail(), 0)
        first = sent_code(self.transport)
        with patch("django.utils.timezone.now", return_value=notice.participation.session.starts_at):
            self.assertIsNone(redeem_ride_code(first))
            self.assertTrue(ride_mail.can_resend_ride_notice(notice))
            resent = ride_mail.queue_ride_resend(notice.pk)
            self.transport.side_effect = None
            self.assertEqual(ride_mail.deliver_ride_mail(), 1)
            self.assertEqual(redeem_ride_code(sent_code(self.transport)), notice.participation)
        resent.refresh_from_db()
        self.assertEqual(resent.status, RideMailDelivery.Status.SENT)


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test")
class ConcurrentRideMailTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_simultaneous_public_access_requests_only_queue_one_delivery(self):
        invitation = make_notice()
        email = invitation.participation.email
        barrier = Barrier(2, timeout=5)

        def request_access():
            try:
                barrier.wait()
                ride_mail.queue_ride_access_request(email)
            finally:
                connections.close_all()

        with (
            patch.object(outbound, "outbound_enabled", return_value=True),
            patch.object(outbound, "send_ride_mail"),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            ride_mail.queue_ride_notices([invitation])
            self.assertEqual(ride_mail.deliver_ride_mail(), 1)
            requests = [pool.submit(request_access) for _ in range(2)]
            for request in requests:
                request.result(timeout=5)

        renewal = RideNotice.objects.get(participation=invitation.participation, kind=RideNotice.Kind.ACCESS)
        self.assertEqual(renewal.deliveries.get().status, RideMailDelivery.Status.PENDING)

    @skipUnlessDBFeature("has_select_for_update")
    def test_parallel_posts_can_redeem_a_delivery_code_or_legacy_alias_only_once(self):
        notice = make_notice()
        with (
            patch.object(outbound, "outbound_enabled", return_value=True),
            patch.object(outbound, "send_ride_mail") as transport,
        ):
            ride_mail.queue_ride_notices([notice])
            self.assertEqual(ride_mail.deliver_ride_mail(), 1)
            code = sent_code(transport)

        for presented in ((code, code), (invite_code(notice.participation), legacy_code(notice.participation.token_seed))):
            barrier = Barrier(2, timeout=5)

            def redeem(attempt):
                try:
                    barrier.wait()
                    return redeem_ride_code(attempt)
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(redeem, presented))
            self.assertCountEqual(results, [notice.participation, None])

    @skipUnlessDBFeature("has_select_for_update")
    def test_waiting_for_smtp_does_not_block_a_booking_change(self):
        notice = make_notice()
        other_seat = notice.participation.case.seats.exclude(pk=notice.participation.seat_id).get()
        snapshot = deletion_token(other_seat)
        sending, acknowledged, booking_changed = Event(), Event(), Event()

        def transport(**kwargs):
            sending.set()
            if not acknowledged.wait(timeout=10):
                raise AssertionError("The test did not release the transport.")

        def send():
            try:
                return ride_mail.deliver_ride_mail()
            finally:
                connections.close_all()

        def remove_booking():
            try:
                return delete_booking(other_seat.pk, snapshot)
            finally:
                connections.close_all()
                booking_changed.set()

        with (
            patch.object(outbound, "outbound_enabled", return_value=True),
            patch.object(outbound, "send_ride_mail", side_effect=transport),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            ride_mail.queue_ride_notices([notice])
            delivery = pool.submit(send)
            try:
                self.assertTrue(sending.wait(timeout=5))
                canceled = pool.submit(remove_booking)
                self.assertTrue(booking_changed.wait(timeout=3), "SMTP blocked the booking change.")
                self.assertEqual(canceled.result(), BookingDeletionResult.DELETED)
            finally:
                acknowledged.set()
            self.assertEqual(delivery.result(timeout=5), 1)

    @skipUnlessDBFeature("has_select_for_update")
    def test_two_workers_never_send_the_same_queued_job(self):
        notice = make_notice()
        started, finish = Event(), Event()

        def transport(**kwargs):
            started.set()
            if not finish.wait(timeout=5):
                raise AssertionError("The test did not release the transport.")

        def worker():
            try:
                return ride_mail.deliver_ride_mail()
            finally:
                connections.close_all()

        with (
            patch.object(outbound, "outbound_enabled", return_value=True),
            patch.object(outbound, "send_ride_mail", side_effect=transport) as sender,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            ride_mail.queue_ride_notices([notice])
            first = pool.submit(worker)
            try:
                self.assertTrue(started.wait(timeout=5))
                self.assertEqual(pool.submit(worker).result(timeout=5), 0)
            finally:
                finish.set()
            self.assertEqual(first.result(timeout=5), 1)
            self.assertEqual(sender.call_count, 1)

        self.assertEqual(notice.deliveries.get().status, RideMailDelivery.Status.SENT)
