from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import EmailEvent, RideMailDelivery, RideNotice, RideParticipation
from mailimport.mailbox_settings import mailbox_source_id
from mailimport.models import MailApproval, MailboxConfiguration, MailboxCursor, MailReceipt
from tests.test_ride_mail import make_notice
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True, RIDE_PORTAL_HOST="mitfahren.example.test")
class DashboardTaskTests(WorkspaceTestCase):
    def setUp(self):
        self.enterContext(patch("django.utils.timezone.now", return_value=datetime(2027, 5, 7, 9, tzinfo=UTC)))
        super().setUp()

    def overview(self):
        response = self.client.get(reverse("overview"), secure=True, HTTP_X_BMS_LIVE="1")
        self.assertEqual(response.status_code, 200)
        return response

    def reader(self, *permissions):
        user = get_user_model().objects.create_user("dashboard-reader")
        user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="accounts", codename__in=["view_overview", *permissions],
        ))
        self.client.force_login(user)

    def test_scoped_review_and_origin_links_skip_already_queued_mail(self):
        for index, deferred in enumerate((None, None, timezone.now())):
            EmailEvent.objects.create(
                sha256=str(index) * 64, kind=EmailEvent.Kind.INVITATION,
                state=EmailEvent.State.NEEDS_REVIEW, review_deferred_at=deferred,
            )
        for uid in (1, 2):
            receipt = MailReceipt.objects.create(
                source_id="a" * 64, uid_validity=1, uid=uid, outcome=MailReceipt.Outcome.UNVERIFIED,
            )
        MailApproval.objects.create(receipt=receipt)
        response = self.overview()
        self.assertContains(response, 'id="dashboard-tasks-title"', count=1)
        self.assertEqual(
            {item.url: item.count for item in response.context["dashboard_tasks"]},
            {reverse("review"): 2, reverse("review", query={"liste": "spaeter"}): 1,
             reverse("mail_receipts", query={"herkunft": "ungeprueft"}): 1},
        )
        self.reader("view_mail_receipts")
        self.assertEqual([task.label for task in self.overview().context["dashboard_tasks"]], ["E-Mail ungeprüft"])
        with self.settings(HTTPS=False):
            self.assertNotContains(self.overview(), 'id="dashboard-tasks-title"')

    def test_answers_require_an_eligible_participation_with_sent_invitation(self):
        status = RideMailDelivery.Status
        waiting = make_notice()
        for _ in range(2):
            RideMailDelivery.objects.create(notice=waiting, status=status.SENT)
        RideMailDelivery.objects.create(notice=make_notice(sequence=2), status=status.PENDING)
        RideMailDelivery.objects.create(notice=make_notice(sequence=3, is_test=True), status=status.SENT)
        RideMailDelivery.objects.create(notice=make_notice(sequence=4), status=status.UNCERTAIN)
        changed = make_notice(sequence=5)
        RideMailDelivery.objects.create(notice=changed, status=status.SENT)
        changed.participation.case.seats.remove(changed.participation.seat)
        expired = make_notice(sequence=6)
        RideMailDelivery.objects.create(notice=expired, status=status.SENT)
        RideParticipation.objects.filter(pk=expired.participation_id).update(expires_at=timezone.now())
        self.reader("view_rides")
        response = self.overview()
        url = reverse("rides", query={"phase": "waiting"})
        self.assertEqual(response.context["dashboard_tasks"], [(1, "Antwort offen", url)])
        self.assertNotContains(response, waiting.participation.email)
        for link in (url, url + "&zeitraum=monat"):
            with self.subTest(link=link):
                listing = self.client.get(link, secure=True)
                self.assertEqual(list(listing.context["page_obj"]), [waiting.participation.case])
                self.assertContains(listing, '<option value="waiting" selected>Antworten offen</option>')
                self.assertEqual(listing.context["history_metrics"]["outstanding"], 1)
        RideParticipation.objects.filter(pk=waiting.participation_id).update(answer=RideParticipation.Answer.NO)
        self.assertNotContains(self.overview(), 'id="dashboard-tasks-title"')

    def test_only_unresolved_past_outcomes_with_contact_release(self):
        past = make_notice(days_until_start=-3)
        make_notice(sequence=2, days_until_start=-3)
        RideNotice.objects.create(participation=past.participation, kind=RideNotice.Kind.CONTACTS)
        case = past.participation.case
        url = reverse("ride_detail", args=[case.pk], fragment="ride-outcome-label")
        self.assertEqual(self.overview().context["dashboard_tasks"], [(1, "Fahrtergebnis offen", url)])
        self.assertContains(self.client.get(url, secure=True), 'id="ride-outcome-label"')
        case.ride_not_taken_at = timezone.now()
        case.save(update_fields=["ride_not_taken_at"])
        self.assertEqual(self.overview().context["dashboard_tasks"], [])

    def test_open_outcomes_link_filters_history_and_stays_after_recording_an_outcome(self):
        requests = [make_notice(sequence=i, days_until_start=-3) for i in range(3)]
        first, second = [notice.participation.case for notice in requests[:2]]
        for notice in requests[:2]:
            RideNotice.objects.create(participation=notice.participation, kind=RideNotice.Kind.CONTACTS)
        url = reverse("rides", query={"ergebnisse": "offen"}, fragment="vergangene-fahrgemeinschaften")
        self.assertEqual(self.overview().context["dashboard_tasks"], [(2, "Fahrtergebnisse offen", url)])
        listing = self.client.get(url, secure=True)
        self.assertCountEqual(listing.context["history_page"], [first, second])
        self.assertContains(listing, 'name="ergebnisse" value="offen"')
        update = self.client.post(reverse("ride_confirm", args=[first.pk]), {
            "confirmed": "not_taken", "expected_outcome": "0", "quelle": "kachel", "ergebnisse": "offen",
        }, secure=True, follow=True)
        self.assertRedirects(update, url)
        self.assertCountEqual(update.context["history_page"], [second])

    def test_only_admin_sees_current_dispatch_problems(self):
        status = RideMailDelivery.Status
        failed = make_notice()
        RideMailDelivery.objects.create(notice=failed, status=status.FAILED)
        RideMailDelivery.objects.create(notice=make_notice(sequence=2), status=status.UNCERTAIN)
        RideMailDelivery.objects.create(notice=make_notice(sequence=3, days_until_start=-5), status=status.FAILED)
        RideMailDelivery.objects.create(notice=make_notice(sequence=4, is_test=True), status=status.FAILED)
        self.assertEqual(
            [task.label for task in self.overview().context["dashboard_tasks"]], ["Versandfehler", "Zustellung unklar"],
        )
        RideMailDelivery.objects.create(notice=failed, status=status.PENDING)
        self.assertEqual([task.label for task in self.overview().context["dashboard_tasks"]], ["Zustellung unklar"])
        self.reader("view_system_status", "view_rides", "view_mailbox")
        self.assertEqual(self.overview().context["dashboard_tasks"], [])

    def test_mailbox_backlog_failure_staleness_and_removal(self):
        account = MailboxConfiguration.objects.create(host="imap.example.test", username="synthetic", enabled=True)
        cursor = MailboxCursor.objects.create(
            source_id=mailbox_source_id(account.host, account.port, account.username, account.mailbox),
            last_sync_ok=True, last_sync_at=timezone.now(), last_has_more=True,
        )
        response = self.overview()
        self.assertEqual(response.context["dashboard_tasks"], [(1, "Postfach prüfen", reverse("mailbox"))])
        self.assertNotContains(response, account.host)
        self.assertContains(self.client.get(reverse("workspace_status"), secure=True), "Rückstand")
        cursor.last_has_more = False
        cursor.save()
        self.assertEqual(self.overview().context["dashboard_tasks"], [])
        cursor.last_sync_at -= timedelta(hours=2)
        cursor.save()
        self.assertEqual(self.overview().context["dashboard_tasks"][0].count, 1)
        cursor.last_sync_ok = False
        cursor.save()
        self.assertEqual(self.overview().context["dashboard_tasks"][0].count, 1)
        self.reader("view_mailbox")
        self.assertEqual(self.overview().context["dashboard_tasks"], [])
        self.client.force_login(self.workspace_admin)
        account.enabled = False
        account.save()
        self.assertEqual(self.overview().context["dashboard_tasks"], [])
