from base64 import b64encode
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import LegalNoticeSettings
from tests.workspace_client import WorkspaceTestCase


WORKSPACE_HOST = "verwaltung.example.test"
PORTAL_HOST = "mitfahren.example.test"
LEGAL_NOTICE = "Synthetische Betreiberangabe\n\n<em>Diese Markierung bleibt Text.</em>"
PRIVACY_NOTICE = "Synthetischer Hinweis zur Datenverarbeitung"
LEGAL_JSON = json.dumps({"impressum": LEGAL_NOTICE, "datenschutz": PRIVACY_NOTICE})
DRAFT_URL = "/einstellungen/impressum-entwurf/"
SAVE_URL = "/einstellungen/rechtliches/"
SETTINGS_URL = f"{SAVE_URL}#rechtliche-angaben"
WORKSPACE_REQUEST = {"HTTP_HOST": WORKSPACE_HOST, "secure": True}
PUBLISHED_TEXT = {
    "impressum": "Synthetischer Betreiber <b>als Text</b>",
    "datenschutz": "Synthetischer Datenschutz mit einer Referenz auf Art. 6 [Abs. 1 DSGVO]",
}


@override_settings(HTTPS=True, RIDE_PORTAL_HOST=PORTAL_HOST, ALLOWED_HOSTS=[WORKSPACE_HOST, PORTAL_HOST])
class LegalPagesTests(TestCase):
    @override_settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON)
    def test_logo_uses_the_home_of_the_current_host_and_account(self):
        for path in ("/impressum/", "/datenschutz/"):
            page = self.client.get(path, **WORKSPACE_REQUEST)
            self.assertContains(page, '<a class="portal-brand" href="/anmelden/"', count=1)
        self.client.force_login(get_user_model().objects.create_superuser("logo-admin"))
        for path in ("/impressum/", "/datenschutz/"):
            page = self.client.get(path, **WORKSPACE_REQUEST)
            self.assertContains(page, '<a class="portal-brand" href="/"', count=1)
        for path in ("/teilnahme/", "/teilnahme/?zugang=anfordern", "/impressum/", "/datenschutz/"):
            with self.subTest(path=path):
                page = self.client.get(path, HTTP_HOST=PORTAL_HOST, secure=True)
                self.assertContains(page, '<a class="portal-brand" href="/teilnahme/"', count=1)
                self.assertNotContains(page, 'href="/anmelden/"')

    @override_settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON)
    def test_participant_and_legal_pages_embed_the_workspace_icon(self):
        icon = self.client.get("/favicon.png", **WORKSPACE_REQUEST)
        encoded = b64encode(b"".join(icon.streaming_content)).decode("ascii")
        self.assertEqual(self.client.get("/favicon.png", HTTP_HOST=PORTAL_HOST, secure=True).status_code, 404)
        for host, paths in (
            (PORTAL_HOST, ("/teilnahme/", "/teilnahme/?zugang=anfordern", "/impressum/", "/datenschutz/")),
            (WORKSPACE_HOST, ("/impressum/", "/datenschutz/")),
        ):
            for path in paths:
                with self.subTest(host=host, path=path):
                    page = self.client.get(path, secure=True, HTTP_HOST=host)
                    self.assertContains(page, f'href="data:image/png;base64,{encoded}"', count=1)
                    self.assertNotContains(page, 'href="/favicon.png')
                    policy = page.headers["Content-Security-Policy"]
                    self.assertIn("img-src data:;", policy)
                    self.assertNotIn("data:", policy.replace("img-src data:;", ""))
                    self.assertIn("default-src 'none'", policy)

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
class LegalEditorTests(WorkspaceTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = get_user_model().objects.create_user("legal-settings-editor", is_staff=True)
        cls.editor.user_permissions.add(Permission.objects.get(content_type__app_label="accounts", codename="edit_rides"))

    def test_legacy_draft_redirects_to_the_private_editor(self):
        response = self.client.get(DRAFT_URL, **WORKSPACE_REQUEST)

        self.assertRedirects(response, SETTINGS_URL, fetch_redirect_response=False)
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(reverse("legal_draft"), DRAFT_URL)
        self.assertEqual(reverse("legal_settings_save"), SAVE_URL)

    def test_only_administrator_gets_the_form_and_can_access_the_editor(self):
        settings_page = self.client.get("/einstellungen/", **WORKSPACE_REQUEST)
        self.assertContains(settings_page, f'href="{SAVE_URL}"', count=1)
        self.assertNotContains(settings_page, f'action="{SETTINGS_URL}"')
        editor = self.client.get(SAVE_URL, **WORKSPACE_REQUEST)
        self.assertContains(editor, f'action="{SETTINGS_URL}"')

        self.client.force_login(self.editor)
        self.assertEqual(self.client.get(SAVE_URL, **WORKSPACE_REQUEST).status_code, 403)
        self.assertEqual(self.client.get(DRAFT_URL, **WORKSPACE_REQUEST).status_code, 403)
        denied = self.client.post(SAVE_URL, PUBLISHED_TEXT | {"action": "publish"}, **WORKSPACE_REQUEST)
        self.assertEqual(denied.status_code, 403)

        anonymous = Client().get(DRAFT_URL, **WORKSPACE_REQUEST)
        self.assertRedirects(anonymous, f"/anmelden/?next={DRAFT_URL}", fetch_redirect_response=False)

    def test_draft_is_workspace_only_and_accepts_get_and_head(self):
        head = self.client.head(DRAFT_URL, **WORKSPACE_REQUEST)
        self.assertRedirects(head, SETTINGS_URL, fetch_redirect_response=False)
        self.assertEqual(head.content, b"")
        self.assertIn("no-store", head.headers["Cache-Control"])

        method_denied = self.client.post(DRAFT_URL, **WORKSPACE_REQUEST)
        self.assertEqual(method_denied.status_code, 405)
        self.assertEqual({method.strip() for method in method_denied.headers["Allow"].split(",")}, {"GET", "HEAD"})

        portal = self.client.get(DRAFT_URL, HTTP_HOST=PORTAL_HOST, secure=True)
        self.assertNotContains(portal, "Impressum-Entwurf", status_code=404)
        with self.settings(SECURE_SSL_REDIRECT=False):
            insecure = self.client.get(DRAFT_URL, HTTP_HOST=WORKSPACE_HOST)
        self.assertNotContains(insecure, "Impressum-Entwurf", status_code=404)

    def test_changes_require_post_csrf_and_workspace_https(self):
        self.assertEqual(self.client.get(SAVE_URL, **WORKSPACE_REQUEST).status_code, 200)
        self.assertFalse(LegalNoticeSettings.objects.exists())
        protected = self.authenticated_client(enforce_csrf_checks=True)
        self.assertEqual(protected.post(SAVE_URL, PUBLISHED_TEXT | {"action": "save"}, **WORKSPACE_REQUEST).status_code, 403)
        portal = self.client.post(SAVE_URL, PUBLISHED_TEXT | {"action": "save"}, secure=True, HTTP_HOST=PORTAL_HOST)
        self.assertEqual(portal.status_code, 404)
        with self.settings(SECURE_SSL_REDIRECT=False):
            insecure = self.client.post(SAVE_URL, PUBLISHED_TEXT | {"action": "save"}, HTTP_HOST=WORKSPACE_HOST)
        self.assertEqual(insecure.status_code, 404)

    def test_private_draft_keeps_public_env_fallback(self):
        with self.settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON):
            response = self.client.post(SAVE_URL, {"action": "save", "impressum": "Text nur im Entwurf"}, **WORKSPACE_REQUEST)
            self.assertRedirects(response, f"{SAVE_URL}?rechtliches=gespeichert#rechtliche-angaben", fetch_redirect_response=False)
            editor = self.client.get(SAVE_URL, **WORKSPACE_REQUEST)
            self.assertEqual(editor.context["legal_form"]["impressum"].value(), "Text nur im Entwurf")
            self.assertTrue(editor.context["legal_draft_changed"])
            public = Client().get("/impressum/", **WORKSPACE_REQUEST)
            self.assertContains(public, "Synthetische Betreiberangabe")
            self.assertNotContains(public, "Text nur im Entwurf")

        self.assertEqual(Client().get("/impressum/", **WORKSPACE_REQUEST).status_code, 404)

    @override_settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON)
    def test_publishing_replaces_both_public_texts_and_later_drafts_stay_private(self):
        published = self.client.post(SAVE_URL, PUBLISHED_TEXT | {"action": "publish"}, **WORKSPACE_REQUEST)
        self.assertRedirects(published, f"{SAVE_URL}?rechtliches=veroeffentlicht#rechtliche-angaben", fetch_redirect_response=False)
        revision = self.client.get(SAVE_URL, **WORKSPACE_REQUEST).context["legal_form"]["revision"].value()
        saved = self.client.post(
            SAVE_URL, {"action": "save", "impressum": "Unveröffentlichte Änderung", "revision": revision}, **WORKSPACE_REQUEST,
        )
        self.assertEqual(saved.status_code, 302)

        for host in (WORKSPACE_HOST, PORTAL_HOST):
            with self.subTest(host=host):
                public = Client()
                notice = public.get("/impressum/", secure=True, HTTP_HOST=host)
                self.assertContains(notice, "Synthetischer Betreiber &lt;b&gt;als Text&lt;/b&gt;")
                self.assertNotContains(notice, "Synthetische Betreiberangabe")
                self.assertNotContains(notice, "Unveröffentlichte Änderung")
                self.assertContains(public.get("/datenschutz/", secure=True, HTTP_HOST=host), PUBLISHED_TEXT["datenschutz"])

    def test_stale_forms_keep_the_submitted_text_and_cannot_overwrite_newer_changes(self):
        initial = self.client.post(SAVE_URL, PUBLISHED_TEXT | {"action": "publish"}, **WORKSPACE_REQUEST)
        self.assertEqual(initial.status_code, 302)

        for update in ("save", "publish"):
            with self.subTest(update=update):
                revision = self.client.get(SAVE_URL, **WORKSPACE_REQUEST).context["legal_form"]["revision"].value()
                newer_texts = {"impressum": f"Neuer Text bei Aktion {update}", "datenschutz": "Neuer Datenschutz"}
                newer = self.client.post(SAVE_URL, newer_texts | {"action": update, "revision": revision}, **WORKSPACE_REQUEST)
                self.assertEqual(newer.status_code, 302)

                for stale_action in ("save", "publish"):
                    stale = self.client.post(SAVE_URL, PUBLISHED_TEXT | {"action": stale_action, "revision": revision}, **WORKSPACE_REQUEST)
                    self.assertContains(stale, "Die Rechtstexte wurden inzwischen geändert.", status_code=409)
                    self.assertEqual(stale.context["legal_form"]["impressum"].value(), PUBLISHED_TEXT["impressum"])
                    self.assertEqual(stale.context["legal_form"]["revision"].value(), revision)

                editor = self.client.get(SAVE_URL, **WORKSPACE_REQUEST)
                self.assertEqual(editor.context["legal_form"]["impressum"].value(), newer_texts["impressum"])
                expected = "Synthetischer Betreiber" if update == "save" else newer_texts["impressum"]
                self.assertContains(Client().get("/impressum/", **WORKSPACE_REQUEST), expected)

    @override_settings(BMS_LEGAL_NOTICE_JSON=LEGAL_JSON)
    def test_publish_requires_both_texts_without_marked_placeholders(self):
        invalid_texts = (
            {"impressum": "Vollständiges Impressum"},
            PUBLISHED_TEXT | {"datenschutz": "[Datenschutz ergänzen]"},
            PUBLISHED_TEXT | {"datenschutz": "[Verantwortliche Stelle und Datenschutzkontakt]"},
        )
        for data in invalid_texts:
            with self.subTest(data=data):
                invalid = self.client.post(SAVE_URL, data | {"action": "publish"}, **WORKSPACE_REQUEST)
                self.assertEqual(invalid.status_code, 400)
                self.assertIn("datenschutz", invalid.context["legal_form"].errors)
                self.assertContains(invalid, 'href="#id_datenschutz"', status_code=400)
                self.assertContains(Client().get("/datenschutz/", **WORKSPACE_REQUEST), PRIVACY_NOTICE)
