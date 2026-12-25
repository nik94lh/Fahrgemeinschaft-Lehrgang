from contextlib import nullcontext
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from bookings.models import RideMailDelivery
from bookings.rides_matching import sync_ride_cases
from bookings.system_status import _status_lines
from config.version import BMS_VERSION
from mailimport.imap_sync import ImapSyncError, load_configuration, sync_mailbox
from mailimport.models import MailboxConfiguration, MailboxCursor, OutboundMailConfiguration, WorkerStatus
from mailimport.outbound import encrypt_smtp_password
from tests.test_imap_sync import additional_mailbox_setting, mock_mailbox
from tests.test_ride_mail import make_notice
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True)
class SystemStatusTests(WorkspaceTestCase):
    def fragment(self):
        return self.client.get(
            reverse("workspace_status"), secure=True, headers={"X-BMS-Live": "1", "X-BMS-Status": "1"},
        )

    def fresh_worker(self, **kwargs):
        now = timezone.now()
        return WorkerStatus.objects.create(last_cycle_at=now, last_match_at=now, **kwargs)

    def test_signed_in_read_only_page_and_uncached_fragment(self):
        page = self.client.get(reverse("workspace_status"), secure=True)
        self.assertTemplateUsed(page, "workspace/base.html")
        self.assertContains(page, f"Version {BMS_VERSION}")
        self.assertContains(page, 'data-system-status="unknown"')
        self.assertContains(page, "Nicht eingerichtet")
        response = self.fragment()
        self.assertNotContains(response, "<html")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertIn("X-BMS-Status", response.headers["Vary"])
        self.assertFalse(WorkerStatus.objects.exists())
        self.assertEqual(self.client.post(reverse("workspace_status"), secure=True).status_code, 405)
        self.client.logout()
        self.assertEqual(self.fragment().status_code, 401)
        anonymous = self.client.get(reverse("workspace_status"), secure=True)
        self.assertRedirects(anonymous, "/anmelden/?next=/systemstatus/", fetch_redirect_response=False)

    def test_domain_grants_do_not_open_status_and_revocation_applies_to_next_request(self):
        user = get_user_model().objects.create_user("mail-and-rides")
        grants = Permission.objects.filter(content_type__app_label="accounts")
        user.user_permissions.add(*grants.filter(codename__in=["edit_mailbox", "edit_rides"]))
        self.client.force_login(user)
        path = reverse("workspace_status")
        grant = grants.get(codename="view_system_status")

        self.assertEqual(self.client.get(path, secure=True).status_code, 403)
        self.assertEqual(self.fragment().status_code, 403)

        user.user_permissions.add(grant)
        self.assertContains(self.client.get(path, secure=True), "Hintergrunddienst")
        self.assertContains(self.fragment(), "Abgleich der Fahrgemeinschaften")

        user.user_permissions.remove(grant)
        self.assertNotContains(self.client.get("/konto/", secure=True), 'class="portal-health"')
        response = self.fragment()
        self.assertNotContains(response, "Hintergrunddienst", status_code=403)
        self.assertIn("no-store", response.headers["Cache-Control"])

    @override_settings(ALLOWED_HOSTS=["mitfahren.example.org"], RIDE_PORTAL_HOST="mitfahren.example.org")
    def test_ride_portal_cannot_open_workspace_status(self):
        response = self.client.get(reverse("workspace_status"), secure=True, HTTP_HOST="mitfahren.example.org")
        self.assertEqual(response.status_code, 404)

    def test_status_rows_and_severity_follow_the_viewers_permissions(self):
        additional_mailbox_setting()
        self.fresh_worker(issues=["imap:2", "smtp", "matching"])
        user = get_user_model().objects.create_user("status-only")
        user.user_permissions.add(Permission.objects.get(
            content_type__app_label="accounts", codename="view_system_status",
        ))
        self.client.force_login(user)
        response = self.fragment()
        self.assertContains(response, "Hintergrunddienst")
        self.assertContains(response, 'data-system-status="ok"')
        for hidden in ("IMAP", "SMTP", "Fahrgemeinschaften", "Fehlgeschlagen"):
            self.assertNotContains(response, hidden)
        user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="accounts", codename__in=["view_mailbox", "view_rides"],
        ))
        response = self.fragment()
        self.assertContains(response, "IMAP-Eingang B")
        self.assertContains(response, "Abgleich der Fahrgemeinschaften")
        self.assertContains(response, "Fehlgeschlagen", count=2)
        self.assertNotContains(response, "SMTP")
        self.assertContains(response, 'data-system-status="error"')
        with self.settings(HTTPS=False):
            self.assertNotContains(self.fragment(), "IMAP")
            self.client.force_login(self.workspace_admin)
            self.assertNotContains(self.fragment(), "SMTP")

    def test_stale_worker_uses_actual_interval_and_matching_needs_a_full_run(self):
        then = timezone.now() - timedelta(minutes=10)
        worker = WorkerStatus.objects.create(last_cycle_at=then, interval_seconds=300)
        sync_ride_cases(match_keys={"not-a-full-run"})
        self.assertContains(self.fragment(), 'data-system-status="unknown"')
        self.assertEqual(sync_ride_cases(), 0)
        self.assertContains(self.fragment(), 'data-system-status="ok"')
        worker.interval_seconds = 120
        worker.save(update_fields=["interval_seconds"])
        response = self.fragment()
        self.assertContains(response, 'data-system-status="warning"')
        self.assertContains(response, "Überfällig", count=1)

    def test_failed_fetch_preserves_success_and_changing_the_folder_resets_the_display(self):
        self.fresh_worker()
        slot = MailboxConfiguration.Slot.FIRST
        account = additional_mailbox_setting(slot)
        config = load_configuration(slot)
        then = timezone.now() - timedelta(minutes=3)
        with (
            patch("mailimport.imap_sync._open_mailbox", return_value=nullcontext(mock_mailbox(uid_next=1))),
            patch("mailimport.imap_sync.timezone.now", return_value=then),
        ):
            sync_mailbox(config)
        self.assertContains(self.fragment(), 'data-system-status="ok"')
        with (
            patch("mailimport.imap_sync._open_mailbox", side_effect=OSError("private details")),
            self.assertRaises(ImapSyncError),
        ):
            sync_mailbox(config)
        cursor = MailboxCursor.objects.get(pk=config.source_id)
        self.assertFalse(cursor.last_sync_ok)
        self.assertEqual(cursor.last_success_at, then)
        response = self.fragment()
        self.assertContains(response, timezone.localtime(then).strftime("Letzter Erfolg am %d.%m.%Y, %H:%M Uhr"))
        self.assertContains(response, 'data-system-status="error"')
        for private in (account.username, account.host, account.mailbox, config.password, cursor.pk, "private details"):
            self.assertNotContains(response, private)
        account.mailbox = "INBOX"
        account.save()
        self.assertContains(self.fragment(), 'data-system-status="unknown"')
        account.enabled = False
        account.save()
        self.assertContains(self.fragment(), "Aus")

    def test_outbound_counts_pending_jobs_and_latest_unexpired_failures(self):
        self.fresh_worker()
        status = RideMailDelivery.Status
        notice = make_notice()
        for item in (notice, make_notice(sequence=2, is_test=True), make_notice(sequence=3, days_until_start=-5)):
            RideMailDelivery.objects.create(notice=item, status=status.FAILED)
        RideMailDelivery.objects.create(notice=make_notice(sequence=4), status=status.UNCERTAIN)
        RideMailDelivery.objects.create(notice=make_notice(sequence=5), status=status.PENDING)
        RideMailDelivery.objects.create(notice=make_notice(sequence=6, days_until_start=-5), status=status.PENDING)
        response = self.fragment()
        self.assertContains(response, "1 fehlgeschlagen · 1 unklar · 2 offen")
        self.assertContains(response, 'data-system-status="error"')
        RideMailDelivery.objects.create(notice=notice, status=status.SENT)
        response = self.fragment()
        self.assertContains(response, "0 fehlgeschlagen · 1 unklar · 2 offen")
        self.assertContains(response, 'data-system-status="warning"')

    def test_four_configured_inputs_and_pilot_setting_are_batched_and_never_probed(self):
        self.fresh_worker()
        for slot in MailboxConfiguration.Slot:
            additional_mailbox_setting(slot)
        record = OutboundMailConfiguration.objects.create(
            host="smtp.example.org", username="sender@example.org", sender_address="sender@example.org",
            encrypted_password=encrypt_smtp_password("synthetic-secret"), release_mode="pilot",
            pilot_recipient_addresses="pilot@example.org",
        )
        with (
            patch("socket.getaddrinfo") as resolve,
            patch("mailimport.outbound._SMTPConnection") as smtp,
            patch("mailimport.imap_sync._open_mailbox") as imap,
        ):
            with self.assertNumQueries(5):
                rows = list(_status_lines(self.workspace_admin, secure=True))
            self.assertEqual(len(rows), 7)
            response = self.fragment()
            resolve.assert_not_called()
            smtp.assert_not_called()
            imap.assert_not_called()
        self.assertContains(response, "Pilotversand")
        self.assertContains(response, "IMAP-Eingang", count=4)
        for private in (record.username, record.host, record.pilot_recipient_addresses, "synthetic-secret"):
            self.assertNotContains(response, private)
        record.encrypted_password = ""
        record.save()
        self.assertContains(self.fragment(), "Konfiguration prüfen")
