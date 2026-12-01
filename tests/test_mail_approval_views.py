from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import override_settings
from django.urls import reverse

from bookings.models import CourseSeat
from mailimport.imap_sync import ImapConfig, load_configuration
from mailimport.models import MailApproval, MailboxConfiguration, MailReceipt
from tests.test_imap_sync import additional_mailbox_setting
from tests.workspace_client import WorkspaceTestCase


@override_settings(BMS_PRODUCTION=True, HTTPS=True, BMS_ADMIN_MFA_REQUIRED=False)
class MailApprovalViewTests(WorkspaceTestCase):
    config = ImapConfig("imap.example.invalid", 993, "fixture", "fixture")

    @classmethod
    def setUpTestData(cls):
        cls.first = MailReceipt.objects.create(
            source_id=cls.config.source_id, uid_validity=11, uid=1, outcome=MailReceipt.Outcome.UNVERIFIED,
            fields={"participant_name": "Alex Beispiel"},
        )
        cls.second = MailReceipt.objects.create(
            source_id=cls.config.source_id, uid_validity=11, uid=2, outcome=MailReceipt.Outcome.UNVERIFIED,
            fields={"participant_name": "Robin Beispiel"},
        )

    def listing(self, **filters):
        return reverse("mail_receipts", query={"herkunft": "ungeprueft", **filters})

    def action(self, **filters):
        return reverse("mail_receipt_approve_batch", query={"herkunft": "ungeprueft", **filters})

    def redirected_page(self, response, *, client=None):
        self.assertEqual(response.status_code, 302)
        return (client or self.client).get(response.url, secure=True)

    def test_selected_receipts_require_csrf_and_confirmation_and_only_queue_selected(self):
        client = self.authenticated_client(enforce_csrf_checks=True)
        filters = {"q": "Beispiel", "postfach": "1", "page": 1}
        page = client.get(self.listing(**filters), secure=True)
        self.assertContains(page, 'name="receipt_ids"', count=2)
        self.assertContains(page, 'name="confirm_origin"')
        self.assertNotContains(page, 'data-live-region="main"')
        self.assertContains(client.get(reverse("mail_receipts"), secure=True), 'data-live-region="main"')
        action = self.action(**filters)
        self.assertEqual(client.get(action, secure=True).status_code, 405)
        self.assertEqual(client.post(action, {"receipt_ids": [self.second.pk]}, secure=True).status_code, 403)

        with patch("mailimport.mail_approval.configuration_for_source", return_value=self.config):
            referer = f"https://testserver{self.listing(**filters)}"
            request_data = {"receipt_ids": [self.second.pk], "csrfmiddlewaretoken": client.cookies["csrftoken"].value}
            response = client.post(action, request_data, secure=True, HTTP_REFERER=referer)
            self.assertContains(self.redirected_page(response, client=client), "Bestätige die unabhängige Herkunftsprüfung")
            self.assertFalse(MailApproval.objects.exists())

            response = client.post(
                action, request_data | {"confirm_origin": "1"}, secure=True, HTTP_REFERER=referer,
            )

        self.assertRedirects(response, self.listing(**filters), fetch_redirect_response=False)
        result = self.redirected_page(response, client=client)
        self.assertContains(result, "1 Mail zum Import vorgemerkt.")
        self.assertContains(result, 'name="receipt_ids"', count=1)
        approval = MailApproval.objects.get()
        self.assertEqual(approval.receipt, self.second)
        self.assertEqual(approval.requested_by, self.workspace_admin)
        self.assertEqual(approval.status, MailApproval.Status.QUEUED)
        self.assertFalse(CourseSeat.objects.exists())

        repeated = client.post(action, request_data | {"confirm_origin": "1"}, secure=True, HTTP_REFERER=referer)
        self.assertContains(self.redirected_page(repeated, client=client), "Die Auswahl ist ungültig oder veraltet")
        self.assertEqual(MailApproval.objects.count(), 1)

    def test_invalid_or_filtered_out_selection_does_not_queue_any_mail(self):
        for selected in ([self.first.pk, self.second.pk], [self.first.pk] * 2, ["ungültig"], [], [self.first.pk] * 26):
            with self.subTest(selected=selected):
                response = self.client.post(
                    self.action(q="Alex"),
                    {"receipt_ids": selected, "confirm_origin": "1"},
                    secure=True,
                )
                self.assertContains(self.redirected_page(response), 'role="alert"')
                self.assertFalse(MailApproval.objects.exists())

    def test_fourth_input_filter_and_approval_stay_on_the_selected_source(self):
        slot = MailboxConfiguration.Slot.FOURTH
        additional_mailbox_setting(slot)
        receipt = MailReceipt.objects.create(
            source_id=load_configuration(slot).source_id, mailbox_slot=slot,
            uid_validity=11, uid=1, outcome=MailReceipt.Outcome.UNVERIFIED,
        )
        filters = {"postfach": "4"}
        page = self.client.get(self.listing(**filters), secure=True)
        self.assertContains(page, '<option value="4" selected>IMAP-Eingang D</option>', html=True)
        self.assertEqual(list(page.context["page_obj"]), [receipt])

        excluded = self.client.post(
            self.action(**filters), {"receipt_ids": [self.first.pk], "confirm_origin": "1"}, secure=True,
        )
        self.assertContains(self.redirected_page(excluded), "Die Auswahl ist ungültig oder veraltet")
        self.assertFalse(MailApproval.objects.exists())

        selected = self.client.post(
            self.action(**filters), {"receipt_ids": [receipt.pk], "confirm_origin": "1"}, secure=True,
        )
        self.assertRedirects(selected, self.listing(**filters, page=1), fetch_redirect_response=False)
        self.assertEqual(MailApproval.objects.get().receipt_id, receipt.pk)

    def test_receipt_outside_displayed_page_cannot_be_approved(self):
        MailReceipt.objects.bulk_create([
            MailReceipt(source_id=self.config.source_id, uid_validity=11, uid=uid, outcome=MailReceipt.Outcome.UNVERIFIED)
            for uid in range(3, 27)
        ])
        page = self.client.get(self.listing(page=1), secure=True)
        self.assertContains(page, 'name="receipt_ids"', count=25)
        response = self.client.post(
            self.action(page=1), {"receipt_ids": self.first.pk, "confirm_origin": "1"}, secure=True,
        )
        self.assertContains(self.redirected_page(response), "Die Auswahl ist ungültig oder veraltet")
        self.assertFalse(MailApproval.objects.exists())

    def test_mail_entrance_and_booking_edit_permissions_are_required(self):
        for own_edit in ("edit_bookings", "edit_mail_receipts"):
            with self.subTest(own_edit=own_edit):
                operator = get_user_model().objects.create_user(own_edit)
                operator.user_permissions.add(*Permission.objects.filter(
                    content_type__app_label="accounts", codename__in=("view_mail_receipts", own_edit),
                ))
                self.client.force_login(operator)
                self.assertNotContains(self.client.get(self.listing(), secure=True), 'name="receipt_ids"')
                response = self.client.post(
                    self.action(), {"receipt_ids": self.first.pk, "confirm_origin": "1"}, secure=True,
                )
                self.assertEqual(response.status_code, 403)
        self.assertFalse(MailApproval.objects.exists())

    def test_approval_is_rejected_without_production_https(self):
        with override_settings(BMS_PRODUCTION=False):
            self.assertEqual(self.client.post(self.action(), secure=True).status_code, 404)
        self.assertEqual(self.client.post(self.action(), secure=False).status_code, 404)
        with override_settings(HTTPS=False):
            self.assertEqual(self.client.post(self.action(), secure=True).status_code, 404)
        self.assertFalse(MailApproval.objects.exists())

    def test_disabled_source_and_worker_failure_are_visible_to_the_operator(self):
        with patch("mailimport.mail_approval.configuration_for_source", return_value=None):
            response = self.client.post(
                self.action(), {"receipt_ids": self.first.pk, "confirm_origin": "1"}, secure=True,
            )
        page = self.redirected_page(response)
        self.assertIn("Prüfe den ursprünglichen Eingang unter Postfach.", page.context["approval_feedback"]["error"])
        self.assertFalse(MailApproval.objects.exists())

        approval = MailApproval.objects.create(
            receipt=self.first, requested_by=self.workspace_admin, status=MailApproval.Status.FAILED,
            error_message="Die Nachricht war beim Abruf nicht mehr im ausgewählten Ordner.",
        )
        self.assertContains(self.client.get(self.listing(), secure=True), approval.error_message)
        detail = self.client.get(reverse("mail_receipt", args=[self.first.pk]), secure=True)
        self.assertContains(detail, approval.error_message)
        self.assertContains(detail, "Zur Freigabe im Mail-Eingang")

    def test_completed_approval_shows_status_in_ordinary_journal(self):
        self.first.outcome = MailReceipt.Outcome.APPLIED
        self.first.save(update_fields=["outcome"])
        MailApproval.objects.create(
            receipt=self.first, requested_by=self.workspace_admin, status=MailApproval.Status.COMPLETED,
        )

        response = self.client.get(reverse("mail_receipts"), secure=True)
        self.assertContains(response, "Manuelle Freigabe · Ausgewertet")
        pending = self.client.get(self.listing(), secure=True)
        self.assertContains(pending, 'name="receipt_ids"', count=1)
