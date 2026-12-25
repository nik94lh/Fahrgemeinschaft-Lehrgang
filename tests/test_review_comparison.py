from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse

from bookings.models import EmailEvent
from bookings.services import ingest
from mailimport.models import MailReceipt
from tests.test_participant_identity import booking_mail
from tests.workspace_client import WorkspaceTestCase


class ReviewComparisonTests(WorkspaceTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.seat = ingest(booking_mail(reference="SYNTH-17", address="bestand@example.invalid")).seat

    def review(self, fields, *, linked=True):
        event = EmailEvent.objects.create(
            sha256="d" * 64, kind=EmailEvent.Kind.SCHEDULE_CHANGE, state=EmailEvent.State.NEEDS_REVIEW,
            review_reason=EmailEvent.ReviewReason.SCHEDULE_CHANGE, review_context=fields,
            seat=self.seat if linked else None,
        )
        return self.client.get(reverse("review_detail", args=[event.pk]), secure=True)

    def test_schedule_change_aligns_old_and_new_times_in_berlin(self):
        response = self.review({
            "participant_name": "ALEX   Beispiel",
            "course_name": "gruppenführer",
            "school": "wuerzburg",
            "starts_at": "2027-05-10T07:45:00Z",
            "ends_at": "2027-05-14T14:00:00Z",
        })
        changes = [r for r in response.context["comparison_rows"] if r.changed]
        self.assertEqual([(r.label, r.current, r.incoming) for r in changes], [
            ("Ende", "14.05.2027 15:00", "14.05.2027 16:00"),
        ])
        self.assertContains(response, 'class="review-changed"', count=1)
        self.assertContains(response, "Ende weicht ab")
        self.assertNotContains(response, "Beginn weicht ab")
        self.assertNotContains(response, "Buchungsreferenz weicht ab")
        self.assertNotContains(response, "bestand@example.invalid")

    def test_online_notice_at_same_school_differs_from_in_person_booking(self):
        response = self.review({"school": "wuerzburg", "is_online": True})
        self.assertContains(response, "Schule weicht ab")
        self.assertContains(response, "Online · SFS Würzburg")

    def test_candidate_remains_distinct_and_mail_data_is_escaped(self):
        response = self.review({
            "candidate_seat_id": self.seat.pk,
            "participant_name": "<strong>Andere Person</strong>",
            "booking_reference": "SYNTH-18",
            "ends_at": "unbekannt",
        }, linked=False)
        self.assertContains(response, "Mögliche Lehrgangsbuchung")
        self.assertContains(response, "Teilnehmer weicht ab")
        self.assertContains(response, "Buchungsreferenz weicht ab")
        self.assertNotContains(response, "Ende weicht ab")
        self.assertContains(response, "&lt;strong&gt;Andere Person&lt;/strong&gt;")
        self.assertNotContains(response, "<strong>Andere Person</strong>")
        self.assertIsNone(response.context["event"].seat_id)

    def test_only_review_access_shows_email_without_booking_or_comparison(self):
        user = get_user_model().objects.create_user("review-only")
        user.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="view_review"))
        self.client.force_login(user)
        response = self.review({"participant_name": "Pat Musterfall"})
        self.assertContains(response, "Pat Musterfall")
        self.assertNotContains(response, "Alex Beispiel")
        self.assertNotContains(response, "SYNTH-17")
        self.assertNotContains(response, "Teilnehmer weicht ab")
        self.assertNotContains(response, reverse("booking_detail", args=[self.seat.pk]))
        self.assertFalse(any(row.current or row.changed for row in response.context["comparison_rows"]))

    @override_settings(HTTPS=True)
    def test_address_conflict_highlights_only_the_released_addresses(self):
        receipt = MailReceipt(source_id="1" * 64, uid_validity=1, uid=1)
        event = ingest(booking_mail(
            kind="confirmation", address="eingang@example.invalid", reference="SYNTH-17",
        ), receipt=receipt)
        response = self.client.get(reverse("review_detail", args=[event.pk]), secure=True)
        self.assertContains(response, "E-Mail-Adresse weicht ab", count=1)
        changes = [r for r in response.context["comparison_rows"] if r.changed]
        self.assertEqual([(r.current, r.incoming) for r in changes], [
            ("bestand@example.invalid", "eingang@example.invalid"),
        ])
        self.assertContains(response, reverse("booking_participant", args=[self.seat.pk]))
        self.assertContains(response, reverse("mail_receipt", args=[receipt.pk]))
