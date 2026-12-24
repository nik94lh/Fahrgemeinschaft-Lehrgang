from types import SimpleNamespace

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from bookings.ride_participation import CONTACT_CHANNELS, _call_number
from bookings.ride_portal import AccessCodeForm, RequestAccessCodeForm, RideReplyForm


class ParticipantInterfaceTests(SimpleTestCase):
    def page(self, **context):
        return render_to_string("ride_portal/page.html", {
            "csrf_token": "NOTPROVIDED",
            "code_form": AccessCodeForm(),
            "code_request_form": RequestAccessCodeForm(),
            "portal_text": {"access_hint": "Einmalcode aus der Einladung eingeben."},
            **context,
        })

    def test_code_entry_has_visible_label_and_announced_instructions(self):
        html = self.page()
        self.assertInHTML('<label for="id_code">Zugangscode</label>', html, count=1)
        self.assertInHTML(
            '<p id="portal-code-instructions" class="portal-note" role="status">'
            'Einmalcode aus der Einladung eingeben.</p>', html, count=1,
        )
        self.assertRegex(
            html, r'<input (?=[^>]*id="id_code")(?=[^>]*name="code")[^>]*aria-describedby="portal-code-instructions"',
        )
        self.assertNotIn('value="logout"', html)

    def test_request_code_uses_its_own_heading_and_email_label(self):
        html = self.page(access_step="anfordern")
        self.assertInHTML('<h1 id="portal-title">Neuen Code <span>anfordern</span></h1>', html)
        self.assertRegex(html, r'<form [^>]*aria-labelledby="portal-title"')
        self.assertInHTML('<label for="id_email">E-Mail-Adresse:</label>', html)
        self.assertRegex(html, r'<input (?=[^>]*id="id_email")[^>]*type="email"')
        self.assertNotIn('id="portal-code-instructions"', html)

    def test_corner_is_decorative_on_public_and_signed_in_pages(self):
        signed = self.page(participation={"answer": "pending"}, reply_form=RideReplyForm(is_test=False))
        for html in (self.page(), self.page(access_step="anfordern"), self.page(access_step="angefordert"), signed):
            self.assertRegex(
                html, r'<svg (?=[^>]*class="portal-corner")(?=[^>]*aria-hidden="true")[^>]*focusable="false"',
            )

    def test_signed_in_header_offers_logout_without_manual_code_entry(self):
        signed = self.page(participation={"answer": "pending"}, reply_form=RideReplyForm(is_test=False))
        self.assertIn('value="logout"', signed.partition("</header>")[0])
        self.assertNotIn('id="id_code"', signed)

    def overview(self, *channels, is_test=False):
        labels = dict(CONTACT_CHANNELS)
        entry = SimpleNamespace(
            case=SimpleNamespace(is_test=is_test), phone="+49 0000 / 000000", channels=channels,
        )
        return render_to_string("ride_portal/overview.html", {
            "participation": {"case": {"is_test": is_test}},
            "contacts": [{
                "name": "Beispiel",
                "phone": entry.phone,
                "call_number": _call_number(entry),
                "phone_channels": [labels[channel] for channel in channels],
            }],
        })

    def test_phone_action_only_for_permitted_calls(self):
        for channels in [("call",), ("whatsapp", "call")]:
            with self.subTest(channels=channels):
                html = self.overview(*channels)
                self.assertIn('href="tel:+490000000000"', html)
                self.assertIn("+49 0000 / 000000", html)

    def test_messaging_only_and_test_numbers_remain_plain_text(self):
        for html in (self.overview("whatsapp"), self.overview("call", is_test=True)):
            self.assertIn("+49 0000 / 000000", html)
            self.assertNotIn("tel:", html)
            self.assertNotIn("https:", html)
