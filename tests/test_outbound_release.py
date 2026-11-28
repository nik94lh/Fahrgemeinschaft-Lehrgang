from unittest.mock import patch

from django.test import TestCase, override_settings

from mailimport import outbound
from mailimport.models import OutboundMailConfiguration


@override_settings(HTTPS=True, BMS_SMTP_ENABLED=True, BMS_SMTP_PILOT_RECIPIENTS="")
class OutboundReleaseSnapshotTests(TestCase):
    def test_transport_uses_only_the_pilot_policy_from_its_sender_snapshot(self):
        configuration = OutboundMailConfiguration.objects.create(
            host="smtp.example.org", username="sender@example.org", sender_address="sender@example.org",
            encrypted_password=outbound.encrypt_smtp_password("synthetic-smtp-secret"), enabled=True,
            release_mode=OutboundMailConfiguration.ReleaseMode.PILOT,
            pilot_recipient_addresses="pilot@example.org",
        )
        load_configuration = outbound._outbound_configuration

        def release_regular_mode():
            snapshot = load_configuration()
            OutboundMailConfiguration.objects.filter(pk=configuration.pk).update(
                release_mode=OutboundMailConfiguration.ReleaseMode.REGULAR,
            )
            return snapshot

        with (
            patch.object(outbound, "_outbound_configuration", side_effect=release_regular_mode) as load,
            patch.object(outbound, "resolve_public_host") as resolve_host,
            patch.object(outbound, "_SMTPConnection") as connect,
            self.assertRaises(outbound.SMTPPilotRecipientBlocked),
        ):
            connect.return_value.send_message.return_value = {}
            outbound.send_ride_mail(
                recipient="different@example.org", subject="Synthetische Abfrage", body="Testnachricht",
                message_id="<synthetic-release-check@example.org>",
            )

        load.assert_called_once_with()
        resolve_host.assert_not_called()
        configuration.refresh_from_db()
        self.assertEqual(configuration.release_mode, OutboundMailConfiguration.ReleaseMode.REGULAR)
