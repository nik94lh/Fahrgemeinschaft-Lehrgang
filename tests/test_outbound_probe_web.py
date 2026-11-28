from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, override_settings
from django.urls import reverse

from bookings.models import RideMailDelivery
from mailimport.models import OutboundMailConfiguration
from mailimport.outbound import SMTPConnectionError, SMTPDeliveryError, SMTPFailureStage, encrypt_smtp_password, outbound_enabled
from tests.test_ride_mail import make_notice
from tests.workspace_client import WorkspaceTestCase


SETTINGS_URL = "/postfach/versand/"
PROBE = "mailimport.outbound_views.probe_outbound_connection"
SMTP_PASSWORD = "synthetic-smtp-probe-password"


@override_settings(HTTPS=True, BMS_SMTP_ENABLED=False)
class OutboundProbeWebTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        dns = self.enterContext(patch("mailimport.outbound.resolve_public_host"))
        self.addCleanup(dns.assert_not_called)

    def save_account(self):
        return OutboundMailConfiguration.objects.create(
            host="smtp.example.org", username="probe@example.org", sender_address="probe@example.org",
            encrypted_password=encrypt_smtp_password(SMTP_PASSWORD),
        )

    def test_probe_button_requires_a_saved_usable_account_even_with_sending_turned_off(self):
        self.assertNotContains(self.client.get(SETTINGS_URL, secure=True), "Verbindung prüfen")
        account = self.save_account()

        page = self.client.get(SETTINGS_URL, secure=True)
        self.assertContains(page, "Verbindung prüfen")
        self.assertContains(page, f'action="{reverse("outbound_probe")}"')
        self.assertNotContains(page, SMTP_PASSWORD)
        self.assertNotContains(page, account.encrypted_password)
        self.assertFalse(outbound_enabled())
        unverified = self.client.get(f"{SETTINGS_URL}?verbindung=ok", secure=True)
        self.assertNotContains(unverified, "SMTP-Verbindung und Anmeldung erfolgreich.")

        account.encrypted_password = ""
        account.save(update_fields=["encrypted_password"])
        self.assertNotContains(self.client.get(SETTINGS_URL, secure=True), "Verbindung prüfen")

    def test_probe_reports_its_failure_stage_without_exposing_provider_details(self):
        self.save_account()
        outcomes = (
            (SMTPFailureStage.DNS, "Der SMTP-Hostname konnte nicht aufgelöst"),
            (SMTPFailureStage.CONNECTION, "Der SMTP-Server ist von BMS aus nicht erreichbar."),
            (SMTPFailureStage.TLS, "Der verschlüsselte Verbindungsaufbau ist fehlgeschlagen."),
            (SMTPFailureStage.AUTHENTICATION, "Der SMTP-Server hat die Anmeldung abgelehnt."),
        )
        for stage, description in outcomes:
            with self.subTest(stage=stage), patch(PROBE, side_effect=SMTPConnectionError(stage, SMTP_PASSWORD)):
                response = self.client.post(reverse("outbound_probe"), secure=True)
                self.assertRedirects(response, f"{SETTINGS_URL}?verbindung=fehlgeschlagen", fetch_redirect_response=False)
                page = self.client.get(response.url, secure=True)
                self.assertContains(page, description)
                self.assertNotContains(page, SMTP_PASSWORD)
                self.assertNotContains(self.client.get(response.url, secure=True), description)
        self.assertFalse(outbound_enabled())

    def test_probe_is_https_admin_post_only_and_csrf_protected(self):
        self.save_account()
        url = reverse("outbound_probe")
        with patch(PROBE) as probe:
            self.assertEqual(self.client.get(url, secure=True).status_code, 405)
            self.assertEqual(self.client.post(url).status_code, 404)
            self.assertRedirects(Client().post(url, secure=True), f"/anmelden/?next={url}", fetch_redirect_response=False)

            strict = self.authenticated_client(enforce_csrf_checks=True)
            self.assertEqual(strict.post(url, secure=True).status_code, 403)

            reader = get_user_model().objects.create_user("smtp-mailbox-reader")
            reader.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="view_mailbox"))
            self.client.force_login(reader)
            self.assertEqual(self.client.post(url, secure=True).status_code, 403)

            inactive = get_user_model().objects.create_user("smtp-inactive-admin", is_superuser=True, is_active=False)
            self.client.force_login(inactive)
            self.assertRedirects(self.client.post(url, secure=True), f"/anmelden/?next={url}", fetch_redirect_response=False)
        probe.assert_not_called()

    def test_successful_probe_keeps_configuration_and_delivery_queue_unchanged(self):
        account = self.save_account()
        statuses = RideMailDelivery.Status
        for sequence, (is_test, status) in enumerate((
            (False, statuses.PENDING), (False, statuses.SENDING), (False, statuses.SENT), (True, statuses.PENDING),
        ), start=1):
            notice = make_notice(sequence=sequence, is_test=is_test)
            RideMailDelivery.objects.create(notice=notice, status=status)
        queue_before = list(RideMailDelivery.objects.order_by("pk").values())
        config_before = OutboundMailConfiguration.objects.values().get(pk=account.pk)
        strict = self.authenticated_client(enforce_csrf_checks=True)
        page = strict.get(SETTINGS_URL, secure=True)
        self.assertContains(page, "Vorgemerkte E-Mails")
        self.assertEqual(page.context["pending_ride_mail_count"], 1)

        with patch(PROBE) as probe:
            response = strict.post(
                reverse("outbound_probe"), {
                    "csrfmiddlewaretoken": strict.cookies["csrftoken"].value,
                    "enabled": "on", "allow_automatic_inquiries": "on",
                },
                secure=True, HTTP_ORIGIN="https://testserver",
            )
        probe.assert_called_once_with()
        self.assertRedirects(response, f"{SETTINGS_URL}?verbindung=ok", fetch_redirect_response=False)
        page = strict.get(response.url, secure=True)
        self.assertContains(page, "SMTP-Verbindung und Anmeldung erfolgreich.")
        self.assertEqual(page.context["pending_ride_mail_count"], 1)
        self.assertEqual(OutboundMailConfiguration.objects.values().get(pk=account.pk), config_before)
        self.assertEqual(list(RideMailDelivery.objects.order_by("pk").values()), queue_before)
        self.assertFalse(outbound_enabled())

    def test_probe_failure_only_discloses_a_safe_status_and_unconfigured_post_does_not_probe(self):
        url = reverse("outbound_probe")
        with patch(PROBE) as probe:
            self.assertRedirects(
                self.client.post(url, secure=True), f"{SETTINGS_URL}?verbindung=fehlgeschlagen",
                fetch_redirect_response=False,
            )
        probe.assert_not_called()
        account = self.save_account()
        private_detail = f"synthetic-provider-diagnostic: {SMTP_PASSWORD}"
        with patch(PROBE, side_effect=SMTPDeliveryError(private_detail)) as probe:
            response = self.client.post(url, secure=True)
        probe.assert_called_once_with()

        self.assertRedirects(response, f"{SETTINGS_URL}?verbindung=fehlgeschlagen", fetch_redirect_response=False)
        page = self.client.get(response.url, secure=True)
        self.assertContains(page, "SMTP-Verbindung oder Anmeldung fehlgeschlagen.")
        self.assertNotContains(page, "synthetic-provider-diagnostic")
        self.assertNotContains(page, SMTP_PASSWORD)
        self.assertNotContains(page, account.encrypted_password)
        self.assertFalse(outbound_enabled())
