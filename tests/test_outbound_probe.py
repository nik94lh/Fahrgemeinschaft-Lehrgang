import smtplib
import socket
import ssl
from unittest.mock import patch

from django.test import TestCase, override_settings

from mailimport import outbound
from mailimport.mailbox_settings import encrypt_password
from mailimport.models import MailboxConfiguration, OutboundMailConfiguration


USERNAME = "probe@example.org"
PASSWORD = "synthetic-smtp-probe-password"
ADDRESSES = tuple(
    (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, (f"93.184.215.{last}", 587))
    for last in (10, 11, 12)
)


@override_settings(BMS_SMTP_ENABLED=False, BMS_SMTP_LINKED_HOSTS=())
class OutboundProbeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        OutboundMailConfiguration.objects.create(
            host="smtp.example.org", username=USERNAME, sender_address=USERNAME,
            encrypted_password=outbound.encrypt_smtp_password(PASSWORD), enabled=False,
        )

    def test_available_disabled_configuration_needs_no_network_and_cannot_send(self):
        self.assertTrue(callable(getattr(outbound, "outbound_probe_available", None)))
        with (
            patch("mailimport.outbound.resolve_public_host") as resolve,
            patch("mailimport.outbound._SMTPConnection") as connect,
        ):
            self.assertTrue(outbound.outbound_probe_available())
            self.assertFalse(outbound.outbound_enabled())
            self.assertFalse(outbound.outbound_automation_enabled())
            with self.assertRaises(outbound.SMTPDeliveryError):
                outbound.send_ride_mail(
                    recipient="synthetic@example.org", subject="Test", body="Test",
                    message_id="<synthetic-probe@example.org>",
                )
            OutboundMailConfiguration.objects.filter(pk=1).update(encrypted_password="unreadable")
            self.assertFalse(outbound.outbound_probe_available())
            with self.assertRaisesMessage(outbound.SMTPDeliveryError, "gespeicherte Versandkonfiguration"):
                outbound.probe_outbound_connection()
        resolve.assert_not_called()
        connect.assert_not_called()

    def test_probe_authenticates_after_starttls_and_ignores_late_quit_error(self):
        with (
            patch("mailimport.outbound.resolve_public_host", return_value=ADDRESSES) as resolve,
            patch("mailimport.outbound._SMTPConnection") as connect,
        ):
            smtp = connect.return_value
            smtp.quit.side_effect = smtplib.SMTPServerDisconnected("synthetic-quit-error")
            self.assertIsNone(outbound.probe_outbound_connection())

        resolve.assert_called_once_with("smtp.example.org", 587)
        self.assertEqual(connect.call_args.args, ("smtp.example.org", 587))
        self.assertEqual(connect.call_args.kwargs["addresses"], ADDRESSES[:2])
        self.assertLess(connect.call_args.kwargs["timeout"], 10)
        self.assertEqual([call[0] for call in smtp.method_calls], ["starttls", "login", "quit", "close"])
        context = smtp.starttls.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        smtp.login.assert_called_once_with(USERNAME, PASSWORD)
        self.assertFalse(OutboundMailConfiguration.objects.get().enabled)

    def test_probe_implicit_tls_verifies_host_before_authentication(self):
        OutboundMailConfiguration.objects.filter(pk=1).update(security="tls", port=465)
        with (
            patch("mailimport.outbound.resolve_public_host", return_value=ADDRESSES),
            patch("mailimport.outbound._SMTPConnection") as connect,
        ):
            outbound.probe_outbound_connection()

        self.assertEqual(connect.call_args.args, ("smtp.example.org", 465))
        context = connect.call_args.kwargs["tls_context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual([call[0] for call in connect.return_value.method_calls], ["login", "quit", "close"])

    def test_private_dns_answer_is_rejected_before_opening_smtp(self):
        addresses = [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 587))]
        with (
            patch("mailimport.imap_network.socket.getaddrinfo", return_value=addresses),
            patch("mailimport.outbound._SMTPConnection") as connect,
            self.assertRaisesMessage(outbound.SMTPConnectionError, "DNS-Prüfung") as failure,
        ):
            outbound.probe_outbound_connection()
        connect.assert_not_called()
        self.assertEqual(failure.exception.stage, outbound.SMTPFailureStage.DNS)

    def test_connection_failure_has_its_own_stage(self):
        with (
            patch("mailimport.outbound.resolve_public_host", return_value=ADDRESSES),
            patch("mailimport.outbound._SMTPConnection", side_effect=ConnectionRefusedError(PASSWORD)),
            self.assertRaises(outbound.SMTPConnectionError) as failure,
        ):
            outbound.probe_outbound_connection()
        self.assertEqual(failure.exception.stage, outbound.SMTPFailureStage.CONNECTION)
        self.assertNotIn(PASSWORD, str(failure.exception))

    def test_tls_and_authentication_failures_are_sanitized_and_close_connection(self):
        failures = (
            ("starttls", ssl.SSLCertVerificationError(PASSWORD), outbound.SMTPFailureStage.TLS),
            ("login", smtplib.SMTPAuthenticationError(535, PASSWORD.encode()), outbound.SMTPFailureStage.AUTHENTICATION),
            ("login", smtplib.SMTPServerDisconnected(PASSWORD), outbound.SMTPFailureStage.LOGIN),
        )
        for method, error, stage in failures:
            with (
                self.subTest(method=method),
                patch("mailimport.outbound.resolve_public_host", return_value=ADDRESSES),
                patch("mailimport.outbound._SMTPConnection") as connect,
            ):
                smtp = connect.return_value
                getattr(smtp, method).side_effect = error
                with self.assertRaises(outbound.SMTPConnectionError) as failure:
                    outbound.probe_outbound_connection()

                self.assertEqual(failure.exception.stage, stage)
                self.assertNotIn(PASSWORD, str(failure.exception))
                self.assertIsNone(failure.exception.__cause__)
                smtp.close.assert_called_once_with()
                smtp.send_message.assert_not_called()
                if method == "starttls":
                    smtp.login.assert_not_called()

    def test_preexisting_linked_credentials_keep_the_exact_host_restriction(self):
        MailboxConfiguration.objects.create(
            pk=1, host="imap.example.org", username=USERNAME,
            encrypted_password=encrypt_password(PASSWORD), enabled=False,
        )
        credentials = outbound.linked_sender_credentials("input1")
        OutboundMailConfiguration.objects.filter(pk=1).update(
            sender_source="input1", linked_identity=credentials.identity, username="", encrypted_password="",
        )
        with (
            patch("mailimport.outbound.resolve_public_host", return_value=ADDRESSES) as resolve,
            patch("mailimport.outbound._SMTPConnection") as connect,
        ):
            self.assertFalse(outbound.outbound_probe_available())
            with self.assertRaises(outbound.SMTPDeliveryError):
                outbound.probe_outbound_connection()
            resolve.assert_not_called()
            connect.assert_not_called()

            with override_settings(BMS_SMTP_LINKED_HOSTS=("smtp.example.org",)):
                self.assertTrue(outbound.outbound_probe_available())
                outbound.probe_outbound_connection()
                connect.return_value.login.assert_called_once_with(USERNAME, PASSWORD)
