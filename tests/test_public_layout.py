"""Lokale Darstellungsprüfungen ohne Netzwerkzugriff oder echte Einladungen."""

from contextlib import ExitStack
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from shutil import which
from unittest import skipUnless

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from bookings.ride_portal import AccessCodeForm, RequestAccessCodeForm, RideReplyForm
from bookings.ride_texts import DEFAULT_RIDE_TEXTS, PORTAL_TEXT_KEY


INFO = (Path(__file__).resolve().parents[1] / "ops/info_page.html").read_text(encoding="utf-8")
# Dieselbe Seite beim Wechsel von Browserleisten, Ausrichtung und Fenstergröße.
SCREENS = (
    (320, 480), (360, 540), (390, 660), (390, 844), (390, 660),
    (568, 260), (640, 300), (844, 320), (768, 1024), (1366, 720), (1280, 600),
)


def participant_page(**values):
    return render_to_string("ride_portal/page.html", {
        "csrf_token": "NOTPROVIDED",
        "legal_links_available": True,
        "portal_text": DEFAULT_RIDE_TEXTS[PORTAL_TEXT_KEY],
        "code_form": AccessCodeForm(),
        "code_request_form": RequestAccessCodeForm(),
        **values,
    })


class PublicPageTests(SimpleTestCase):
    def test_mobile_viewport_keeps_zoom_and_only_resizes_entry_for_keyboard(self):
        for html in (INFO, participant_page()):
            self.assertIn('name="viewport" content="width=device-width, initial-scale=1', html)
            self.assertNotRegex(html, r"user-scalable|maximum-scale")
        self.assertIn("interactive-widget=resizes-content", participant_page())
        self.assertNotIn("interactive-widget", participant_page(participation={"answer": "yes"}))
        self.assertNotIn("<script", INFO)


@skipUnless(find_spec("playwright") and which("chromium"), "Lokales Playwright und Chromium erforderlich.")
class PublicLayoutTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from playwright.sync_api import sync_playwright

        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        playwright = stack.enter_context(sync_playwright())
        cls.browser = stack.enter_context(playwright.chromium.launch(executable_path=which("chromium")))

    def setUp(self):
        self.page = self.browser.new_page(locale="de-DE")
        self.addCleanup(self.page.close)
        self.page.route("**/*", lambda route: route.abort())

    def assert_visible(self, selector):
        box = self.page.locator(selector).bounding_box()
        self.assertIsNotNone(box, selector)
        self.assertGreaterEqual(box["y"], 0, selector)
        self.assertLessEqual(box["y"] + box["height"], self.page.viewport_size["height"] + 0.5, selector)

    def assert_fixed_entry(self):
        sizes = self.page.evaluate("""() => [document.documentElement, document.body].map(e => {
            e.scrollTo(10000, 10000);
            return [e.scrollWidth - e.clientWidth, e.scrollHeight - e.clientHeight,
                    e.scrollLeft, e.scrollTop, getComputedStyle(e).overscrollBehaviorY];
        })""")
        self.assertEqual(sizes, [[0, 0, 0, 0, "none"]] * 2)

    def test_info_and_code_entry_fit_common_screens(self):
        for html, selectors in (
            (INFO, (".brand", "h1", ".journey", ".copy p:last-child")),
            (participant_page(), ("#id_code", ".portal-access-form button", ".portal-access-link", ".legal-footer")),
            (participant_page(access_step="anfordern"), ("#id_email", ".portal-access-form button", ".legal-footer")),
            (participant_page(access_error="Dieser Zugang ist nicht mehr gültig. Verwende einen neuen Zugangscode."),
             (".portal-alert", "#id_code", ".portal-access-form button", ".legal-footer")),
        ):
            self.page.set_content(html)
            for width, height in SCREENS:
                with self.subTest(width=width, height=height, view=selectors[0]):
                    self.page.set_viewport_size({"width": width, "height": height})
                    self.assert_fixed_entry()
                    for selector in selectors:
                        self.assert_visible(selector)

    def test_mobile_browser_bar_and_keyboard_preserve_the_code(self):
        mobile = self.browser.new_page(is_mobile=True, has_touch=True, viewport={"width": 390, "height": 660})
        self.addCleanup(mobile.close)
        mobile.route("**/*", lambda route: route.abort())
        mobile.set_content(participant_page())
        mobile.fill("#id_code", "BEISPIEL")
        for width, height in ((390, 320), (390, 660), (844, 320), (390, 844)):
            mobile.set_viewport_size({"width": width, "height": height})
            field = mobile.locator("#id_code")
            self.assertEqual(field.input_value(), "BEISPIEL")
            self.assertTrue(field.evaluate("e => e === document.activeElement"))
            box = field.bounding_box()
            self.assertGreaterEqual(box["y"], 0)
            self.assertLessEqual(box["y"] + box["height"], height)
            if height > 320 or width > 390:
                self.assertEqual(mobile.evaluate("document.body.scrollHeight"), height)

    def test_reply_and_contacts_are_reachable(self):
        participation = {
            "answer": "pending", "participant": {"name": "Alex Muster"}, "email": "alex@example.org",
            "case": {"travel_date": date(2027, 3, 1), "return_date": date(2027, 3, 5),
                     "get_school_display": "SFS Würzburg"},
            "seat": {"session": {"course": {"name": "Gruppenführer"}}},
        }
        html = participant_page(participation=participation, calendar_available=True,
                                possible_peer_count=2, reply_form=RideReplyForm(is_test=False))
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.set_content(html)
        self.page.check('[name="answer"][value="yes"]')
        for channel in ("email", "call", "whatsapp"):
            self.page.check(f'[name="channels"][value="{channel}"]')
        for width, height in ((390, 844), (1280, 720)):
            self.page.set_viewport_size({"width": width, "height": height})
            self.assert_visible(".portal-reply button")

        contacts = [{"name": f"Person {n}", "email": f"person{n}@example.org"} for n in range(10)]
        self.page.set_viewport_size({"width": 360, "height": 640})
        self.page.set_content(participant_page(participation={**participation, "answer": "yes"}, contacts=contacts))
        self.assert_visible(".portal-records li:first-child a")
        self.page.locator(".portal-records li:last-child a").focus()
        self.assert_visible(".portal-records li:last-child a")
        self.assertGreater(self.page.evaluate("window.scrollY"), 0)

    def test_enlarged_text_scrolls_without_clipping(self):
        self.page.set_viewport_size({"width": 360, "height": 640})
        for html, selector in ((INFO, ".copy p:last-child"), (participant_page(), ".portal-access-link")):
            self.page.set_content(html)
            self.page.add_style_tag(content=":root { font-size: 200% }")
            self.assertEqual(self.page.evaluate("document.body.scrollWidth"), 360)
            self.page.evaluate("document.body.scrollTo(0, document.body.scrollHeight)")
            self.assertGreater(self.page.evaluate("document.body.scrollTop"), 0)
            self.assertEqual(self.page.evaluate("window.scrollY"), 0)
            self.assert_visible(selector)
