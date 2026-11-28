from django.test import override_settings
from django.urls import reverse

from tests.workspace_client import WorkspaceTestCase


@override_settings(BMS_PRODUCTION=True)
class ProductionModeTests(WorkspaceTestCase):
    def test_test_actions_are_unavailable_even_to_admins(self):
        actions = (
            ("sample_eml", (), "get"),
            ("manual_import", (), "post"),
            ("ride_simulation", (), "get"),
            ("ride_simulation_open", (), "post"),
            ("ride_simulation_response", (1,), "post"),
            ("ride_simulation_script", (), "get"),
            ("ride_inquiry_start", (1,), "post"),
        )
        for name, args, method in actions:
            with self.subTest(route=name):
                response = getattr(self.client, method)(reverse(name, args=args))
                self.assertEqual(response.status_code, 404)

    def test_read_only_mail_preview_stays_available_without_test_import(self):
        page = self.client.get(reverse("preview"))
        self.assertContains(page, "Prüfen")
        self.assertNotContains(page, "Testmail importieren")
        self.assertNotContains(page, "Beispiel-EML herunterladen")
        self.assertNotContains(page, "Testbetrieb")
        self.assertNotContains(self.client.get(reverse("bookings"), {"importiert": "1"}), "Die E-Mail wurde ausgewertet.")
