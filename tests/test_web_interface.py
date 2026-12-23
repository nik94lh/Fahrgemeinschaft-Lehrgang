import re
from zoneinfo import ZoneInfo

from django.test import override_settings
from django.utils import timezone

from tests.workspace_client import WorkspaceTestCase


@override_settings(HTTPS=True)
class WebInterfaceTests(WorkspaceTestCase):
    def test_dashboard_links_refer_to_unique_counts_after_live_refresh(self):
        for headers in ({}, {"X-BMS-Live": "1"}):
            with self.subTest(headers=headers):
                html = self.client.get("/", secure=True, headers=headers).content.decode()
                counts = re.findall(r'aria-describedby="(dashboard-count-[^"]+)"', html)
                self.assertIn("dashboard-count-ready", counts)
                self.assertIn("dashboard-count-standby", counts)
                self.assertEqual(len(counts), len(set(counts)))
                for count in counts:
                    self.assertEqual(html.count(f'id="{count}"'), 1)

    def test_mailbox_validation_expands_affected_account_only(self):
        response = self.client.post("/postfach/", {
            "slot": "3", "host": "imap.example.invalid", "port": "993",
            "username": "post@example.invalid", "read_scope": "folder", "mailbox": "",
        }, secure=True)
        self.assertIn("mailbox", response.context["inputs"][2]["form"].errors)
        cards = response.content.decode().split('<section class="panel" aria-labelledby="mailbox-')[1:]
        self.assertEqual(len(cards), 4)
        self.assertEqual(["<details open>" in card for card in cards], [False, False, True, False])

    def test_statistics_table_tracks_the_selected_month_in_live_content(self):
        year = timezone.localdate(timezone=ZoneInfo("Europe/Berlin")).year
        response = self.client.get("/statistik/", {"year": year, "month": 3},
                                   headers={"X-BMS-Live": "1"}, secure=True)
        self.assertContains(response, 'id="statistics-month-details" data-live-preserve')
        self.assertContains(response, f'aria-label="Monatszahlen {year}"')
        self.assertContains(response, '<th scope="row" aria-current="true">März</th>', html=True)
