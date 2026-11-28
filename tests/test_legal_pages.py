import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from tests.workspace_client import WorkspaceTestCase


WORKSPACE_HOST = "verwaltung.example.test"
PORTAL_HOST = "mitfahren.example.test"
LEGAL_NOTICE = "Synthetische Betreiberangabe\n\n<em>Diese Markierung bleibt Text.</em>"
PRIVACY_NOTICE = "Synthetischer Hinweis zur Datenverarbeitung"
LEGAL_JSON = json.dumps({"impressum": LEGAL_NOTICE, "datenschutz": PRIVACY_NOTICE})
DRAFT_URL = "/einstellungen/impressum-entwurf/"


@override_settings(HTTPS=True, RIDE_PORTAL_HOST=PORTAL_HOST, ALLOWED_HOSTS=[WORKSPACE_HOST, PORTAL_HOST])
class LegalPagesTests(TestCase):
    @override_settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON)
    def test_legal_pages_are_public_on_both_hosts_and_render_plain_text(self):
        for host in (WORKSPACE_HOST, PORTAL_HOST):
            with self.subTest(host=host):
                notice = self.client.get("/impressum/", HTTP_HOST=host, secure=True)
                self.assertContains(notice, "<h1>Impressum</h1>", html=True)
                self.assertContains(notice, "Synthetische Betreiberangabe")
                self.assertContains(notice, "&lt;em&gt;Diese Markierung bleibt Text.&lt;/em&gt;")
                self.assertNotContains(notice, "<em>Diese Markierung bleibt Text.</em>")

                privacy = self.client.get("/datenschutz/", HTTP_HOST=host, secure=True)
                self.assertContains(privacy, "<h1>Datenschutzhinweise</h1>", html=True)
                self.assertContains(privacy, PRIVACY_NOTICE)

    @override_settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON)
    def test_login_and_portal_link_to_configured_notices(self):
        for host, path in ((WORKSPACE_HOST, "/anmelden/"), (PORTAL_HOST, "/teilnahme/")):
            with self.subTest(host=host):
                response = self.client.get(path, HTTP_HOST=host, secure=True)
                self.assertContains(response, '<a href="/impressum/">Impressum</a>', html=True)
                self.assertContains(response, '<a href="/datenschutz/">Datenschutzhinweise</a>', html=True)

    def test_missing_or_incomplete_configuration_hides_pages_and_links(self):
        for config in ("", "invalid JSON", json.dumps({"impressum": LEGAL_NOTICE}), '{"impressum":" ","datenschutz":"Text"}'):
            with self.subTest(config=config), self.settings(BMS_LEGAL_NOTICE_JSON=config):
                for host, entry in ((WORKSPACE_HOST, "/anmelden/"), (PORTAL_HOST, "/teilnahme/")):
                    response = self.client.get(entry, HTTP_HOST=host, secure=True)
                    self.assertNotContains(response, 'href="/impressum/"')
                    self.assertNotContains(response, 'href="/datenschutz/"')
                    for path in ("/impressum/", "/datenschutz/"):
                        self.assertEqual(self.client.get(path, HTTP_HOST=host, secure=True).status_code, 404)


@override_settings(
    HTTPS=True, RIDE_PORTAL_HOST=PORTAL_HOST, ALLOWED_HOSTS=[WORKSPACE_HOST, PORTAL_HOST], BMS_LEGAL_NOTICE_JSON="",
)
class LegalDraftTests(WorkspaceTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = get_user_model().objects.create_user("legal-settings-editor", is_staff=True)
        cls.editor.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="edit_rides"))

    def test_administrator_can_read_draft_without_publishing_placeholders(self):
        response = self.client.get(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST, secure=True)

        self.assertContains(response, "<h1>Impressum-Entwurf</h1>", html=True)
        self.assertRegex(response.content.decode(), r'class="legal-placeholder"[^>]*>\s*\[[^\]]+\]\s*</')
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(reverse("legal_draft"), DRAFT_URL)
        for host in (WORKSPACE_HOST, PORTAL_HOST):
            for path in ("/impressum/", "/datenschutz/"):
                with self.subTest(host=host, path=path):
                    self.assertEqual(self.client.get(path, HTTP_HOST=host, secure=True).status_code, 404)
        with self.settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON):
            self.assertContains(self.client.get(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST, secure=True), "Impressum-Entwurf")

    def test_only_administrator_gets_the_settings_link_and_direct_access(self):
        settings_page = self.client.get("/einstellungen/", HTTP_HOST=WORKSPACE_HOST, secure=True)
        self.assertContains(settings_page, f'href="{DRAFT_URL}"')

        self.client.force_login(self.editor)
        editor_settings = self.client.get("/einstellungen/", HTTP_HOST=WORKSPACE_HOST, secure=True)
        self.assertNotContains(editor_settings, f'href="{DRAFT_URL}"')
        denied = self.client.get(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST, secure=True)
        self.assertNotContains(denied, "Impressum-Entwurf", status_code=403)

        anonymous = Client().get(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST, secure=True)
        self.assertRedirects(anonymous, f"/anmelden/?next={DRAFT_URL}", fetch_redirect_response=False)

    def test_draft_is_workspace_only_and_accepts_get_and_head(self):
        head = self.client.head(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST, secure=True)
        self.assertEqual(head.status_code, 200)
        self.assertEqual(head.content, b"")
        self.assertIn("no-store", head.headers["Cache-Control"])

        method_denied = self.client.post(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST, secure=True)
        self.assertEqual(method_denied.status_code, 405)
        self.assertEqual({method.strip() for method in method_denied.headers["Allow"].split(",")}, {"GET", "HEAD"})

        portal = self.client.get(DRAFT_URL, HTTP_HOST=PORTAL_HOST, secure=True)
        self.assertNotContains(portal, "Impressum-Entwurf", status_code=404)
        with self.settings(SECURE_SSL_REDIRECT=False):
            insecure = self.client.get(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST)
        self.assertNotContains(insecure, "Impressum-Entwurf", status_code=404)
