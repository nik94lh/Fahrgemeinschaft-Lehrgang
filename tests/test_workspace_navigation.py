import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings

from config.version import BMS_VERSION
from tests.workspace_client import WorkspaceTestCase


class WorkspaceNavigationTests(WorkspaceTestCase):
    @override_settings(HTTPS=True)
    def test_primary_links_and_thematic_dropdowns(self):
        response = self.client.get("/konto/", secure=True)

        html = response.content.decode()
        navigation = html.split('aria-label="Hauptnavigation"', 1)[1].split("</nav>", 1)[0]
        self.assertIn('class="workspace-nav-categories"', navigation)
        primary, menus = navigation.split('class="workspace-nav-categories"', 1)
        self.assertEqual(primary.count('class="portal-icon"'), 7)
        primary = re.sub(r"<svg\b.*?</svg>\s*", "", primary, flags=re.S)
        self.assertEqual(re.findall(r"<a [^>]+>([^<]+)</a>", primary), [
            "Übersicht", "Buchungen", "Kalender", "Klärung", "Fahrgemeinschaften", "Mail-Eingang", "Statistik",
        ])
        dropdowns = re.findall(r"<details [^>]+>\s*<summary[^>]*>\s*([^<]+?)\s*</summary>(.*?)</details>", menus, re.S)
        self.assertEqual(
            [(label, re.findall(r"<a [^>]+>([^<]+)</a>", links)) for label, links in dropdowns],
            [
                ("Stammdaten", ["Personen", "Feuerwehren"]),
                ("Fahrten", ["Verlauf"]),
                ("E-Mail", ["Vorschau", "Postfach", "Versandkonto"]),
                ("Verwaltung", ["Benutzer", "Vermittlung", "Teilnahmetexte", "Sicherheit", "Rechtstexte"]),
            ],
        )
        self.assertNotIn("<details", primary)
        self.assertRegex(html, r">\s*Mein Konto</summary>")
        self.assertContains(response, 'href="/konto/passwort/"')

    @override_settings(HTTPS=True)
    def test_top_level_views_keep_semantic_headings_in_the_wide_layout(self):
        for path, heading in (
            ("/", "Übersicht"), ("/buchungen/", "Buchungen"), ("/personen/", "Personen"),
            ("/kalender/", "Lehrgangskalender"), ("/fahrgemeinschaften/", "Fahrgemeinschaftsvorschläge"),
            ("/klaerung/", "Klärungsfälle"), ("/statistik/", "Statistik"), ("/feuerwehren/", "Feuerwehren"),
            ("/vorschau/", "E-Mail-Vorschau"), ("/postfach/", "Postfach"),
            ("/mail-eingang/", "Mail-Eingang"), ("/benutzer/", "Benutzerverwaltung"),
            ("/einstellungen/", "Vermittlung"), ("/einstellungen/rechtliches/", "Rechtstexte"),
        ):
            with self.subTest(path=path):
                response = self.client.get(path, secure=True)
                self.assertContains(response, '<main id="main-content" class="workspace-main-wide"')
                self.assertRegex(response.content.decode(), rf'<h1(?: id="[^"]+")? class="visually-hidden">{heading}</h1>')

    @override_settings(HTTPS=True)
    def test_separate_pages_mark_their_own_current_link(self):
        for path, label in (
            ("/benutzer/", "Benutzer"), ("/fahrgemeinschaften/verlauf/", "Verlauf"),
            ("/postfach/versand/", "Versandkonto"), ("/einstellungen/sicherheit/", "Sicherheit"),
            ("/einstellungen/rechtliches/", "Rechtstexte"),
        ):
            with self.subTest(path=path):
                response = self.client.get(path, secure=True)
                self.assertContains(response, f'href="{path}" aria-current="page"', count=1)
                self.assertContains(response, f'<span class="visually-hidden">· aktuelle Seite {label}</span>', html=True)

    def test_create_form_and_historical_rides_keep_their_visible_headings(self):
        for path, heading in (("/benutzer/neu/", "Benutzer anlegen"), ("/fahrgemeinschaften/?archiv=1", "Frühere Einzelstrecken")):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertNotContains(response, '<main id="main-content" class="workspace-main-wide"')
                self.assertRegex(response.content.decode(), rf'<h1(?: id="[^"]+")?>{heading}</h1>')

    def test_current_primary_link_is_marked_once(self):
        response = self.client.get("/kalender/")

        self.assertContains(response, 'href="/kalender/" aria-current="page"', count=1)

    def test_header_tools_are_distinct_from_local_search_and_available_on_scriptless_pages(self):
        for path in ("/", "/buchungen/", "/personen/", "/konto/", "/vorschau/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(response, 'aria-label="Portalsuche"', count=1)
                self.assertContains(response, 'method="post" action="/suche/" autocomplete="off"', count=1)
                self.assertContains(response, 'href="/systemstatus/"', count=1)
                self.assertContains(response, 'id="portal-hits" hidden', count=1)
                self.assertContains(response, 'id="portal-status" hidden', count=1)
                self.assertNotContains(response, 'data-system-status="')

    def test_account_menu_contains_a_working_csrf_logout(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.workspace_admin)
        page = client.get("/konto/")

        self.assertContains(page, 'method="post" action="/abmelden/"')
        token = client.cookies["csrftoken"].value
        result = client.post("/abmelden/", {"csrfmiddlewaretoken": token})

        self.assertRedirects(result, "/anmelden/")

    def test_live_response_replaces_content_without_reintroducing_navigation(self):
        response = self.client.get("/kalender/", headers={"X-BMS-Live": "1"})

        self.assertContains(response, '<main id="main-content"')
        self.assertNotContains(response, 'aria-label="Hauptnavigation"')
        self.assertNotContains(response, 'id="live-update-status"')
        self.assertNotContains(response, 'src="/assets/workspace-chrome.js')

    def test_live_status_is_available_before_the_first_message(self):
        response = self.client.get("/kalender/")
        self.assertContains(
            response, '<p id="live-update-status" class="workspace-live-status" role="status" aria-atomic="true"></p>',
            html=True,
        )

    def test_workspace_menu_script_is_available_without_a_live_region(self):
        account = self.client.get("/konto/")

        self.assertContains(account, 'src="/assets/workspace-chrome.js')
        self.assertNotContains(account, 'src="/assets/live.js')
        script = Client().get("/assets/workspace-chrome.js")
        self.assertEqual(script.status_code, 200)
        self.assertIn("text/javascript", script.headers["Content-Type"])

    def test_mail_preview_uses_the_scriptless_navigation_fallback(self):
        for response in (self.client.get("/vorschau/"), self.client.post("/importieren/")):
            with self.subTest(path=response.wsgi_request.path):
                self.assertNotIn("script-src", response.headers["Content-Security-Policy"])
                self.assertNotContains(response, 'src="/assets/workspace-chrome.js', status_code=response.status_code)
                self.assertContains(response, 'class="workspace-static-chrome"', status_code=response.status_code)


class WorkspaceNavigationPermissionsTests(TestCase):
    def sign_in_with(self, *permissions):
        user = get_user_model().objects.create_user("navigation-test")
        user.user_permissions.add(*Permission.objects.filter(
            content_type__app_label="accounts", codename__in=permissions,
        ))
        self.client.force_login(user)

    def test_groups_without_allowed_links_are_absent(self):
        self.sign_in_with("view_calendar")

        response = self.client.get("/konto/")

        self.assertContains(response, 'href="/kalender/"')
        self.assertNotContains(response, 'class="workspace-nav-categories"')
        self.assertNotContains(response, 'href="/buchungen/"')
        self.assertNotContains(response, 'href="/benutzer/"')

    def test_statistics_has_its_own_read_only_workspace_grant(self):
        self.assertFalse(Permission.objects.filter(content_type__app_label="accounts", codename="edit_statistics").exists())
        self.sign_in_with("view_statistics")

        response = self.client.get("/statistik/")

        self.assertContains(response, 'href="/statistik/" aria-current="page"', count=1)
        self.assertNotContains(response, 'href="/buchungen/"')
        self.assertNotContains(response, 'action="/suche/"')
        self.assertNotContains(response, 'href="/systemstatus/"')

    def test_account_menu_and_version_without_search_or_status(self):
        self.sign_in_with()
        response = self.client.get("/konto/")
        self.assertContains(response, 'class="workspace-account-menu"')
        self.assertContains(response, f"Version {BMS_VERSION}", count=1)
        self.assertNotContains(response, 'action="/suche/"')
        self.assertNotContains(response, 'class="portal-health"')
        self.assertNotContains(response, 'id="portal-status"')
        self.assertNotContains(response, 'aria-label="Hauptnavigation"')

    def test_status_is_independent_of_search_and_section_navigation(self):
        self.sign_in_with("view_system_status")
        response = self.client.get("/konto/")
        self.assertContains(response, 'href="/systemstatus/"')
        self.assertContains(response, 'id="portal-status" hidden')
        self.assertNotContains(response, 'action="/suche/"')
        self.assertNotContains(response, 'aria-label="Hauptnavigation"')

    def test_booking_readers_need_a_separate_statistics_grant(self):
        self.sign_in_with("view_bookings")

        self.assertEqual(self.client.get("/statistik/").status_code, 403)
        self.assertNotContains(self.client.get("/konto/"), 'href="/statistik/"')

    @override_settings(HTTPS=True)
    def test_secure_secondary_links_are_shown_only_for_allowed_https_request(self):
        self.sign_in_with("view_calendar", "view_mailbox")

        insecure = self.client.get("/konto/")
        secure = self.client.get("/konto/", secure=True)

        self.assertNotContains(insecure, 'href="/postfach/"')
        self.assertContains(secure, 'href="/postfach/"', count=1)
        self.assertRegex(secure.content.decode(), r'(?s)<summary class="workspace-menu-trigger">\s*E-Mail\s*</summary>')
        self.assertNotContains(secure, 'href="/mail-eingang/"')

    @override_settings(HTTPS=False)
    def test_secure_secondary_links_require_https_to_be_enabled(self):
        self.sign_in_with("view_calendar", "view_mailbox", "view_mail_receipts")

        response = self.client.get("/konto/", secure=True)

        self.assertNotContains(response, 'href="/postfach/"')
        self.assertNotContains(response, 'href="/mail-eingang/"')

    @override_settings(HTTPS=True)
    def test_mailbox_edit_right_does_not_grant_admin_pages(self):
        self.sign_in_with("edit_mailbox", "view_mail_receipts")
        page = self.client.get("/postfach/", secure=True)
        for path in ("/postfach/versand/", "/einstellungen/sicherheit/", "/einstellungen/rechtliches/", "/benutzer/"):
            with self.subTest(path=path):
                self.assertNotContains(page, f'href="{path}"')
                self.assertEqual(self.client.get(path, secure=True).status_code, 403)

    def test_public_login_still_has_version_without_account_or_workspace_navigation(self):
        response = self.client.get("/anmelden/")

        self.assertNotContains(response, "Testbetrieb")
        self.assertContains(response, 'class="version"')
        self.assertNotContains(response, 'aria-label="Hauptnavigation"')
        self.assertNotContains(response, 'class="workspace-account-menu"')
        self.assertNotContains(response, 'action="/suche/"')
        self.assertNotContains(response, 'href="/systemstatus/"')
