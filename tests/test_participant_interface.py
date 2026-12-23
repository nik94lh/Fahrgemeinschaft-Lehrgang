from types import SimpleNamespace

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from bookings.ride_participation import CONTACT_CHANNELS, _call_number


class ParticipantInterfaceTests(SimpleTestCase):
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
