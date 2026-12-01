from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from mailimport.imap_sync import ImapSyncError, load_configuration, mailbox_source_id, sync_mailbox
from mailimport.mailbox_policy import mailbox_policy
from mailimport.mailbox_settings import MailboxSettingsError, load_mailbox_settings
from mailimport.models import MailboxConfiguration, MailboxCursor
from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True)
class StoredMailboxSettingsTests(TestCase):
    def test_missing_browser_configuration_returns_none(self):
        self.assertIsNone(load_mailbox_settings())

    def test_unreadable_secret_does_not_fall_back(self):
        MailboxConfiguration.objects.create(
            host="imap.example.org",
            username="bms@example.org",
            encrypted_password="invalid-ciphertext",
            enabled=True,
        )
        with self.assertRaises(MailboxSettingsError):
            load_mailbox_settings()


@override_settings(HTTPS=True)
class MailboxSettingsViewTests(WorkspaceTestCase):
    def config(self, **overrides):
        settings = {
            "host": "imap.example.org",
            "port": "993",
            "username": "bms@example.org",
            "mailbox": "INBOX",
            "password": "test-confidential-mailbox-value",
            "enabled": "on",
        }
        return settings | overrides

    def server_configuration(self, **overrides):
        return {
            "BMS_IMAP_ENABLED": "1",
            "BMS_IMAP_HOST": "imap.server.example.invalid",
            "BMS_IMAP_PORT": "993",
            "BMS_IMAP_USERNAME": "server-import@example.invalid",
            "BMS_IMAP_PASSWORD": "test-server-only-password",
            "BMS_IMAP_MAILBOX": "IMPORT",
        } | overrides

    def test_insecure_request_cannot_change_configuration(self):
        plain = self.client.post("/postfach/", self.config())
        self.assertIn(plain.status_code, (301, 404))
        self.assertFalse(MailboxConfiguration.objects.exists())

        with override_settings(HTTPS=False):
            disabled = self.client.post("/postfach/", self.config(), secure=True)
        self.assertEqual(disabled.status_code, 404)
        self.assertFalse(MailboxConfiguration.objects.exists())

    def test_saves_and_pauses_the_second_input_independently(self):
        self.client.post("/postfach/", self.config(), secure=True)
        backup = self.config(slot="2", username="second@example.invalid")
        saved = self.client.post("/postfach/", backup, secure=True)
        self.assertEqual(saved.status_code, 302)
        self.client.post("/postfach/", backup | {"enabled": "", "password": ""}, secure=True)

        self.assertTrue(MailboxConfiguration.objects.get(pk=1).enabled)
        second = MailboxConfiguration.objects.filter(pk=2).first()
        self.assertIsNotNone(second)
        self.assertEqual(second.username, "second@example.invalid")
        self.assertFalse(second.enabled)
        self.assertTrue(second.encrypted_password)

    def test_rejects_the_same_source_as_a_second_input(self):
        self.client.post("/postfach/", self.config(), secure=True)
        response = self.client.post("/postfach/", self.config(slot="2", host="IMAP.Example.org."), secure=True)
        self.assertContains(response, "ist bereits beim anderen IMAP-Eingang eingerichtet")
        self.assertFalse(MailboxConfiguration.objects.filter(pk=2).exists())

    def test_fourth_input_accepts_another_folder_of_the_same_account(self):
        folders = ("INBOX", "BMS-Import", "Archiv")
        for slot, folder in enumerate(folders, 1):
            self.assertEqual(self.client.post("/postfach/", self.config(slot=str(slot), mailbox=folder), secure=True).status_code, 302)
        for folder in folders:
            with self.subTest(folder=folder):
                duplicate = self.client.post("/postfach/", self.config(slot="4", mailbox=folder), secure=True)
                self.assertContains(duplicate, "ist bereits beim anderen IMAP-Eingang eingerichtet")
        self.assertFalse(MailboxConfiguration.objects.filter(pk=4).exists())

        data = self.config(slot="4", read_scope="folder", mailbox="Weiterleitungen")
        saved = self.client.post("/postfach/", data, secure=True)
        self.assertRedirects(saved, "/postfach/?gespeichert=4", fetch_redirect_response=False)
        self.assertTrue(load_configuration(4).pin_public_host)
        self.client.post("/postfach/", data | {"enabled": "", "password": ""}, secure=True)
        self.assertEqual(MailboxConfiguration.objects.filter(enabled=True).count(), 3)
        self.assertIsNone(load_configuration(4))
        self.assertTrue(MailboxConfiguration.objects.get(pk=4).encrypted_password)

    def test_scopes_are_shown_for_all_slots_and_existing_custom_folder_is_selected(self):
        backup = self.config(slot="2", username="second@example.invalid", mailbox="Import/Lehrgaenge")
        self.assertEqual(self.client.post("/postfach/", backup, secure=True).status_code, 302)
        response = self.client.get("/postfach/", secure=True)
        first, second, third, fourth = response.context["inputs"]
        self.assertContains(response, "Gesamter Posteingang (INBOX)", count=4)
        self.assertContains(response, "Bestimmter IMAP-Ordner", count=4)
        self.assertContains(response, 'id="mailbox-3-heading">IMAP-Eingang C')
        self.assertContains(response, 'id="mailbox-4-heading">IMAP-Eingang D')
        self.assertEqual(first["form"]["read_scope"].value(), "inbox")
        self.assertEqual(second["form"]["read_scope"].value(), "folder")
        self.assertEqual(second["form"]["mailbox"].value(), backup["mailbox"])
        self.assertEqual(third["form"]["read_scope"].value(), "inbox")
        self.assertFalse(third["enabled"])
        self.assertEqual(fourth["form"]["read_scope"].value(), "inbox")
        self.assertFalse(fourth["enabled"])

    def test_posteingang_scope_sets_inbox_independently_of_the_custom_folder_input(self):
        saved = self.client.post(
            "/postfach/", self.config(read_scope="inbox", mailbox="UNSELECTED"), secure=True,
        )
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(MailboxConfiguration.objects.get().mailbox, "INBOX")

    def test_custom_scope_requires_an_exact_folder_name_even_when_paused(self):
        data = self.config(read_scope="folder", mailbox="", enabled="", password="", port="1993")
        invalid = self.client.post("/postfach/", data, secure=True)
        self.assertIn("mailbox", invalid.context["inputs"][0]["form"].errors)
        self.assertFalse(MailboxConfiguration.objects.exists())
        saved = self.client.post("/postfach/", data | {"mailbox": "Import / Direct"}, secure=True)
        self.assertEqual(saved.status_code, 302)
        record = MailboxConfiguration.objects.get()
        self.assertEqual(record.mailbox, "Import / Direct")
        self.assertEqual(record.port, 1993)
        self.assertFalse(record.enabled)

    def test_invalid_scope_is_not_treated_as_a_legacy_submission(self):
        invalid = self.client.post("/postfach/", self.config(read_scope="all_folders"), secure=True)
        self.assertIn("read_scope", invalid.context["inputs"][0]["form"].errors)
        self.assertFalse(MailboxConfiguration.objects.exists())

    def test_saved_inbox_spelling_and_credentials_are_preserved(self):
        self.assertEqual(self.client.post("/postfach/", self.config(mailbox="inbox"), secure=True).status_code, 302)
        view = self.client.get("/postfach/", secure=True)
        self.assertEqual(view.context["inputs"][0]["form"]["read_scope"].value(), "inbox")
        saved = self.client.post(
            "/postfach/", self.config(read_scope="inbox", mailbox="", password=""), secure=True,
        )
        self.assertEqual(saved.status_code, 302)
        config = load_mailbox_settings()
        self.assertEqual(config.mailbox, "inbox")
        self.assertEqual(config.password, self.config()["password"])

    def test_switch_to_inbox_clears_previous_folder_approval_and_changes_revision(self):
        with override_settings(BMS_PRODUCTION=True):
            self.assertEqual(self.client.post("/postfach/", self.config(mailbox="Import"), secure=True).status_code, 302)
            previous = load_configuration()
            with override_settings(BMS_IMAP_TRUSTED_SOURCE_A=previous.source_id):
                self.assertTrue(previous.automatic_import_allowed)
                saved = self.client.post("/postfach/", self.config(read_scope="inbox", mailbox="Import"), secure=True)
                self.assertEqual(saved.status_code, 302)
                self.assertFalse(load_configuration().automatic_import_allowed)
                self.assertEqual(mailbox_policy(1).approved_source_id, "")
                self.assertNotEqual(mailbox_policy(1).revision, previous.policy_revision)

    def test_post_requires_csrf_token(self):
        response = self.authenticated_client(enforce_csrf_checks=True).post("/postfach/", self.config(), secure=True)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(MailboxConfiguration.objects.exists())

    def test_post_encrypts_and_never_displays_password(self):
        data = self.config()
        saved = self.client.post("/postfach/", data, secure=True)
        self.assertEqual(saved.status_code, 302)
        record = MailboxConfiguration.objects.get()
        self.assertNotIn(data["password"], record.encrypted_password)
        config = load_mailbox_settings()
        self.assertEqual(config.password, data["password"])
        self.assertNotIn(data["password"], repr(config))

        response = self.client.get(saved.url, secure=True)
        self.assertContains(response, "Postfachkonfiguration gespeichert.")
        self.assertNotContains(response, data["password"])
        self.assertNotContains(response, record.encrypted_password)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_blank_password_retains_only_for_original_destination(self):
        self.client.post("/postfach/", self.config(), secure=True)
        self.client.post("/postfach/", self.config(password="", enabled=""), secure=True)
        config = load_mailbox_settings()
        self.assertEqual(config.password, "")
        self.assertFalse(config.enabled)
        self.assertTrue(MailboxConfiguration.objects.get().encrypted_password)
        self.client.post("/postfach/", self.config(password=""), secure=True)
        self.assertEqual(load_mailbox_settings().password, self.config()["password"])

        invalid = self.client.post(
            "/postfach/", self.config(host="other.example.org", password=""), secure=True,
        )
        self.assertContains(invalid, "Bitte gib das Passwort")
        self.assertEqual(load_mailbox_settings().host, self.config()["host"])

        saved = self.client.post(
            "/postfach/", self.config(host="other.example.org", password="", enabled=""), secure=True,
        )
        self.assertEqual(saved.status_code, 302)
        self.assertEqual(load_mailbox_settings().password, "")

    def test_private_destination_is_rejected_without_preserving_password(self):
        data = self.config(host="127.0.0.1")
        response = self.client.post("/postfach/", data, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(MailboxConfiguration.objects.exists())
        self.assertNotContains(response, data["password"])

    def test_shows_only_sync_status_for_configured_mailbox(self):
        self.client.post("/postfach/", self.config(), secure=True)
        data = self.config()
        source_id = mailbox_source_id(data["host"], 993, data["username"], data["mailbox"])
        cursor = MailboxCursor.objects.create(source_id=source_id, last_sync_at=timezone.now(), last_sync_ok=True)
        response = self.client.get("/postfach/", secure=True)
        self.assertContains(response, "Letzter Abruf erfolgreich.")
        self.assertNotContains(response, source_id)

        cursor.last_sync_ok = False
        cursor.save(update_fields=["last_sync_ok"])
        response = self.client.get("/postfach/", secure=True)
        self.assertContains(response, "Letzter Abruf fehlgeschlagen.")
        self.client.post("/postfach/", self.config(host="other.example.org"), secure=True)
        response = self.client.get("/postfach/", secure=True)
        self.assertNotContains(response, "Letzter Abruf fehlgeschlagen.")
        self.assertContains(response, "Für dieses Postfach liegt noch kein Abrufstatus vor.")

    def test_shows_why_a_configured_mailbox_failed_in_both_views(self):
        self.client.post("/postfach/", self.config(), secure=True)
        mailbox = load_mailbox_settings()
        source_id = mailbox_source_id(mailbox.host, mailbox.port, mailbox.username, mailbox.mailbox)
        with patch("mailimport.imap_sync._open_mailbox", side_effect=OSError("interne Serverantwort")):
            with self.assertRaises(ImapSyncError):
                sync_mailbox(load_configuration())

        for path in ("/postfach/", "/mail-eingang/"):
            with self.subTest(path=path):
                response = self.client.get(path, secure=True)
                self.assertContains(response, "Die Netzwerkverbindung zum IMAP-Server ist fehlgeschlagen.")
                self.assertNotContains(response, "interne Serverantwort")
                self.assertNotContains(response, mailbox.password)
                self.assertNotContains(response, source_id)

    def test_server_configured_mailbox_shows_its_status_without_connection_details(self):
        env = self.server_configuration()
        source_id = mailbox_source_id(env["BMS_IMAP_HOST"], 993, env["BMS_IMAP_USERNAME"], env["BMS_IMAP_MAILBOX"])
        MailboxCursor.objects.create(source_id=source_id, last_sync_at=timezone.now(), last_sync_ok=True)

        with patch.dict("os.environ", env), patch("mailimport.imap_sync._open_mailbox") as open_mailbox:
            response = self.client.get("/postfach/", secure=True)

        open_mailbox.assert_not_called()
        self.assertContains(response, "Lesender Abruf über die Serverkonfiguration aktiviert.")
        self.assertContains(response, "Letzter Abruf erfolgreich.")
        self.assertNotContains(response, source_id)
        for key in ("BMS_IMAP_HOST", "BMS_IMAP_USERNAME", "BMS_IMAP_PASSWORD", "BMS_IMAP_MAILBOX"):
            self.assertNotContains(response, env[key])

    def test_invalid_server_configuration_is_reported(self):
        env = self.server_configuration(BMS_IMAP_PORT="invalid")
        with patch.dict("os.environ", env):
            response = self.client.get("/postfach/", secure=True)

        self.assertContains(response, "Die Importkonfiguration des Servers ist unvollständig oder konnte nicht geladen werden.")
        self.assertNotContains(response, env["BMS_IMAP_PASSWORD"])

    def test_browser_pause_still_overrides_server_configuration(self):
        with patch.dict("os.environ", self.server_configuration()):
            saved = self.client.post("/postfach/", self.config(enabled=""), secure=True)
            self.assertEqual(saved.status_code, 302)
            response = self.client.get(saved.url, secure=True)

        self.assertContains(response, "Abruf deaktiviert.")
        self.assertNotContains(response, "über die Serverkonfiguration aktiviert")
