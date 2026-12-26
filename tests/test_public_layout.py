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
SCREENS = ((360, 640), (390, 844), (568, 320), (640, 360), (768, 1024), (1366, 720))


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
    def test_mobile_viewport_allows_zoom_and_natural_scrolling(self):
        for html in (INFO, participant_page()):
            self.assertIn('name="viewport" content="width=device-width, initial-scale=1"', html)
        self.assertNotRegex(INFO, r"overflow(?:-[xy])?\s*:\s*(?:clip|hidden)\b")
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
        self.assertLessEqual(box["y"] + box["height"], self.page.viewport_size["height"], selector)

    def test_info_and_code_entry_fit_common_screens(self):
        for html, selectors in (
            (INFO, (".brand", "h1", ".journey", ".copy p:last-child")),
            (participant_page(), ("#id_code", ".portal-access-form button", ".portal-access-link")),
            (participant_page(access_step="anfordern"), ("#id_email", ".portal-access-form button")),
        ):
            self.page.set_content(html)
            for width, height in SCREENS:
                with self.subTest(width=width, height=height, view=selectors[0]):
                    self.page.set_viewport_size({"width": width, "height": height})
                    self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"), width)
                    self.assertEqual(self.page.evaluate("document.documentElement.scrollHeight"), height)
                    for selector in selectors:
                        self.assert_visible(selector)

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
            self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"), 360)
            self.page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            self.assertGreater(self.page.evaluate("window.scrollY"), 0)
            self.assert_visible(selector)
