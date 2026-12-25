from datetime import datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import EmailEvent
from bookings.rides_matching import _open_review_exclusions
from bookings.services import ingest
from tests.test_reconciliation import eml
from tests.workspace_client import WorkspaceTestCase


class ReviewWorkflowTests(WorkspaceTestCase):
    reason = EmailEvent.ReviewReason.PARTICIPANT_EMAIL_CONFLICT
    decision = {"action": "dismiss", "reason": "not_relevant", "confirm": "on", "continue": "next"}

    @classmethod
    def setUpTestData(cls):
        cls.seat = ingest(eml("Teilnahmebestätigung", reference="TEST-43")).seat
        cls.a, cls.b, cls.other, cls.c = [
            EmailEvent.objects.create(
                sha256=f"{number:064x}", kind=EmailEvent.Kind.CONFIRMATION,
                state=EmailEvent.State.NEEDS_REVIEW, seat=cls.seat if number == 4 else None,
                review_reason=cls.reason if number != 3 else EmailEvent.ReviewReason.COURSE_UNCLEAR,
            ) for number in range(1, 5)
        ]

    def path(self, event):
        return reverse("review_detail", args=[event.pk])

    def test_move_out_and_back_is_shared_and_keeps_case_unresolved(self):
        path = self.path(self.c)
        response = self.client.post(path, {"queue_action": "defer", "grund": self.reason})
        self.assertRedirects(response, self.path(self.b) + f"?grund={self.reason}")
        self.c.refresh_from_db()
        self.assertIsNotNone(self.c.review_deferred_at)
        self.assertEqual(self.c.state, EmailEvent.State.NEEDS_REVIEW)
        self.assertFalse(self.c.review_resolution)
        self.assertIsNone(self.c.reviewed_at)
        self.assertEqual(self.c.seat_id, self.seat.pk)
        self.assertIn(self.seat.pk, _open_review_exclusions()[0])
        second = self.authenticated_client()
        self.assertNotContains(second.get("/klaerung/"), path)
        later = second.get("/klaerung/?liste=spaeter")
        self.assertContains(later, path + "?liste=spaeter")
        self.assertEqual(later.context["queue"]["active"], 3)
        self.assertEqual(later.context["queue"]["later"], 1)
        self.assertEqual(later.context["queue"]["done"], 0)
        self.assertContains(second.get(path), "Zurück in den Eingang")
        self.assertEqual(second.post(path, {"queue_action": "defer"}).status_code, 409)
        self.assertRedirects(second.post(path, {"queue_action": "resume"}), "/klaerung/?liste=spaeter")
        self.c.refresh_from_db()
        self.assertIsNone(self.c.review_deferred_at)
        self.assertContains(second.get("/klaerung/"), path)

    def test_next_keeps_reason_skips_deferred_and_resolved_and_wraps(self):
        EmailEvent.objects.filter(pk=self.other.pk).update(review_reason=self.reason, review_deferred_at=timezone.now())
        # Equal mail timestamps are ordered by id, so stepping from B opens A.
        EmailEvent.objects.filter(state=EmailEvent.State.NEEDS_REVIEW).update(imported_at=timezone.now())
        data = self.decision | {"grund": self.reason, "page": "2"}
        first = self.client.post(self.path(self.b), data)
        self.assertRedirects(first, self.path(self.a) + f"?grund={self.reason}&page=2")
        wrapped = self.client.post(self.path(self.a), data)
        self.assertRedirects(wrapped, self.path(self.c) + f"?grund={self.reason}")
        final = self.client.post(self.path(self.c), data, follow=True)
        self.assertEqual(final.redirect_chain, [(f"/klaerung/?grund={self.reason}", 302)])
        self.assertContains(final, "Zurückgestellte Fälle ansehen")
        self.assertContains(final, "3 von 4")
        self.assertEqual(final.context["queue"]["active"], 0)
        self.assertEqual(final.context["queue"]["later"], 1)

    def test_save_from_later_stays_in_later_and_finishes_cleanly(self):
        for event in (self.c, self.a):
            self.client.post(self.path(event), {"queue_action": "defer"})
        page = self.client.get(self.path(self.c), {"aktion": "link", "grund": self.reason})
        self.assertContains(page, 'name="liste" value="spaeter"')
        self.assertContains(page, "Speichern und nächster Fall")
        data = self.decision | {"grund": self.reason}
        self.assertRedirects(self.client.post(self.path(self.c), data),
                             self.path(self.a) + f"?grund={self.reason}&liste=spaeter")
        self.c.refresh_from_db()
        self.assertIsNone(self.c.review_deferred_at)
        self.assertEqual(self.c.state, EmailEvent.State.DISMISSED)
        self.assertRedirects(self.client.post(self.path(self.a), data), f"/klaerung/?grund={self.reason}&liste=spaeter")
        self.assertEqual(self.client.post(self.path(self.a), {"queue_action": "defer"}).status_code, 409)

    def test_progress_uses_local_day_and_active_filter(self):
        midnight = datetime(2027, 3, 28, tzinfo=ZoneInfo("Europe/Berlin"))
        for event, when in (
            (self.a, midnight - timedelta(seconds=1)),
            (self.b, midnight),
            (self.other, midnight + timedelta(minutes=45)),
        ):
            EmailEvent.objects.filter(pk=event.pk).update(state=EmailEvent.State.REVIEWED, reviewed_at=when)
        with patch("bookings.review_queue.timezone.localdate", return_value=midnight.date()):
            response = self.client.get("/klaerung/", {"grund": self.reason})
            self.assertContains(response, "1 von 2")
            self.assertContains(self.client.get("/klaerung/"), "2 von 3")
            self.assertContains(self.client.get(self.path(self.c), {"grund": self.reason}), "1 von 2")

    def test_invalid_decision_keeps_current_case_and_cannot_move_it(self):
        path = self.path(self.c)
        response = self.client.post(path, self.decision | {"confirm": ""})
        self.assertEqual(response.status_code, 200)
        self.assertIn("confirm", response.context["form"].errors)
        for payload in (self.decision | {"queue_action": "defer"}, {"queue_action": "bad"}):
            self.assertEqual(self.client.post(path, payload).status_code, 409)
        self.c.refresh_from_db()
        self.assertIsNone(self.c.review_deferred_at)
        self.assertEqual(self.c.state, EmailEvent.State.NEEDS_REVIEW)

    def test_queue_changes_need_post_csrf_and_both_edit_permissions(self):
        path = self.path(self.b)
        payload = {"queue_action": "defer"}
        self.assertEqual(self.authenticated_client(enforce_csrf_checks=True).post(path, payload).status_code, 403)
        self.assertEqual(self.client.get(path, payload).status_code, 200)
        for role in ("view_review", "edit_review", "edit_bookings"):
            user = get_user_model().objects.create_user(username=role)
            user.user_permissions.add(*Permission.objects.filter(
                content_type__app_label="accounts", codename__in=("view_review", role),
            ))
            self.client.force_login(user)
            self.assertNotContains(self.client.get(path), "Für später zurückstellen")
            self.assertEqual(self.client.post(path, payload).status_code, 403)
        self.b.refresh_from_db()
        self.assertIsNone(self.b.review_deferred_at)

    @override_settings(BMS_PRODUCTION=True)
    def test_live_queue_excludes_test_bookings_and_ignores_external_urls(self):
        self.seat.is_test = True
        self.seat.save(update_fields=["is_test"])
        response = self.client.post(self.path(self.a), self.decision | {
            "next": "https://example.invalid/", "page": "not-a-page", "liste": "external",
            "grund": self.reason,
        })
        self.assertRedirects(response, self.path(self.b) + f"?grund={self.reason}")
        self.assertEqual(self.client.get(self.path(self.c)).status_code, 404)
        self.assertEqual(self.client.get("/klaerung/").context["queue"]["total"], 3)
