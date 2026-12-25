from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings


PORTAL = "mitfahren.example.test"
LEGAL = '{"impressum": "Beispielbetreiber", "datenschutz": "Beispielhinweis"}'


@override_settings(
    HTTPS=True, RIDE_PORTAL_HOST=PORTAL, ALLOWED_HOSTS=["testserver", PORTAL], BMS_LEGAL_NOTICE_JSON="",
)
class WorkspaceSitesTests(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_user("seiten-test"))

    @override_settings(RIDE_PORTAL_HOST="mitfahren.bms-ab.de", BMS_LEGAL_NOTICE_JSON=LEGAL)
    def test_public_sites_open_separately_and_without_referrer(self):
        page = self.client.get("/konto/", secure=True)
        self.assertContains(page, 'aria-label="Seiten"', count=1)
        for path, label in (
            ("https://mitfahren.bms-ab.de/teilnahme/", "Mitfahren"),
            ("https://bms-ab.de/", "Startseite"),
            ("/impressum/", "Impressum"),
            ("/datenschutz/", "Datenschutz"),
        ):
            with self.subTest(path=path):
                self.assertContains(page, f'<a href="{path}" target="_blank" rel="noopener noreferrer">{label}', count=1)

    def test_custom_host_only_links_to_its_code_free_entrance(self):
        page = self.client.get("/konto/?next=https://example.invalid/", secure=True)
        self.assertContains(page, f'href="https://{PORTAL}/teilnahme/"', count=1)
        self.assertNotContains(page, "https://bms-ab.de/")
        self.assertNotContains(page, 'href="/impressum/"')
        self.assertNotContains(page, 'href="/datenschutz/"')

    def test_no_empty_menu_when_portal_unavailable(self):
        for config in ({"HTTPS": False}, {"RIDE_PORTAL_HOST": ""}):
            with self.subTest(config=config), self.settings(**config):
                self.assertNotContains(self.client.get("/konto/", secure=True), 'aria-label="Seiten"')

    @override_settings(RIDE_PORTAL_HOST="", BMS_LEGAL_NOTICE_JSON=LEGAL)
    def test_legal_links_do_not_require_a_participation_portal(self):
        page = self.client.get("/konto/", secure=True)
        self.assertContains(page, 'aria-label="Seiten"')
        self.assertContains(page, 'href="/datenschutz/" target="_blank"')
        self.assertNotContains(page, "/teilnahme/")

    @override_settings(BMS_LEGAL_NOTICE_JSON=LEGAL)
    def test_no_workspace_menu_on_public_pages_or_live_fragments(self):
        for response in (
            Client().get("/anmelden/", secure=True),
            Client().get("/teilnahme/", secure=True, HTTP_HOST=PORTAL),
            self.client.get("/impressum/", secure=True),
            self.client.get("/konto/", secure=True, headers={"X-BMS-Live": "1"}),
        ):
            with self.subTest(path=response.wsgi_request.path):
                self.assertNotContains(response, 'aria-label="Seiten"')
