import json

from django.test import TestCase, override_settings


WORKSPACE_HOST = "verwaltung.example.test"
PORTAL_HOST = "mitfahren.example.test"
LEGAL_NOTICE = "Synthetische Betreiberangabe\n\n<em>Diese Markierung bleibt Text.</em>"
PRIVACY_NOTICE = "Synthetischer Hinweis zur Datenverarbeitung"
LEGAL_JSON = json.dumps({"impressum": LEGAL_NOTICE, "datenschutz": PRIVACY_NOTICE})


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
