from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.test import Client, override_settings
from django.urls import reverse

from bookings.models import Course, CourseSession, Participant, RideCase, RideConfiguration, RideNotice, RideParticipation, School
from bookings.ride_participation import notice_preview
from tests.workspace_client import WorkspaceTestCase


WORKSPACE_HOST = "verwaltung.example.test"
PORTAL_HOST = "mitfahren.example.test"
WORKSPACE = {"secure": True, "HTTP_HOST": WORKSPACE_HOST}
PORTAL = {"secure": True, "HTTP_HOST": PORTAL_HOST}
MAIL_EDIT = {"subject": "Gemeinsam zur Übung", "body": "Bitte antworte über das Teilnahmeportal. <b>Mustertext</b>"}
PORTAL_EDIT = {
    "access_hint": "Bitte gib deinen <Zugangscode> ein.",
    "reply_question": "Möchtest du gemeinsam zur Schule fahren?",
    "waiting_hint": "Sobald jemand zusagt, siehst du die Kontakte.",
    "contacts_heading": "Mitfahrkontakte",
}


@override_settings(HTTPS=True, RIDE_PORTAL_HOST=PORTAL_HOST, ALLOWED_HOSTS=[WORKSPACE_HOST, PORTAL_HOST], SECURE_SSL_REDIRECT=False)
class RideTextEditorTests(WorkspaceTestCase):
    def editor_url(self, kind=RideNotice.Kind.INVITATION):
        return reverse("ride_text_editor", query={"vorlage": kind})

    def get_form(self, kind=RideNotice.Kind.INVITATION):
        response = self.client.get(self.editor_url(kind), **WORKSPACE)
        self.assertEqual(response.status_code, 200)
        return response

    def save(self, data, kind=RideNotice.Kind.INVITATION):
        revision = self.get_form(kind).context["form"]["revision"].value()
        return self.client.post(self.editor_url(kind), data | {"action": "save", "revision": revision}, **WORKSPACE)

    def test_editor_access_requires_an_administrator_and_csrf(self):
        url = reverse("ride_text_editor")
        page = self.client.get(url, **WORKSPACE)
        self.assertContains(page, f'href="{url}" aria-current="page"')
        self.assertContains(page, "E-Mail mit Beispieldaten")
        self.assertIn("no-store", page.headers["Cache-Control"])
        self.assertEqual(self.client.get(url, **PORTAL).status_code, 404)
        self.assertEqual(self.client.get(url, HTTP_HOST=WORKSPACE_HOST).status_code, 404)
        anonymous = Client().get(url, **WORKSPACE)
        self.assertRedirects(anonymous, f"/anmelden/?next={url}", fetch_redirect_response=False)
        no_csrf = self.authenticated_client(enforce_csrf_checks=True)
        self.assertEqual(no_csrf.post(url, MAIL_EDIT | {"action": "save"}, **WORKSPACE).status_code, 403)

        user = get_user_model().objects.create_user("test-vermittlung", is_staff=True)
        user.user_permissions.add(*Permission.objects.filter(codename__in=("edit_rides", "edit_workspace_settings")))
        self.client.force_login(user)
        self.assertEqual(self.client.get(url, **WORKSPACE).status_code, 403)
        self.assertEqual(self.client.post(url, MAIL_EDIT | {"action": "save"}, **WORKSPACE).status_code, 403)
        self.assertFalse(RideConfiguration.objects.exists())

    def test_preview_keeps_changes_private_and_saved_text_is_used_for_delivery(self):
        revision = self.get_form().context["form"]["revision"].value()
        preview = self.client.post(self.editor_url(), MAIL_EDIT | {"action": "preview", "revision": revision}, **WORKSPACE)
        self.assertContains(preview, "Gemeinsam zur Übung · SFS Würzburg")
        self.assertContains(preview, "&lt;b&gt;Mustertext&lt;/b&gt;")
        self.assertContains(preview, "https://mitfahren.example.invalid/teilnahme/#BEISPIEL-CODE")
        self.assertFalse(RideConfiguration.objects.exists())
        self.assertContains(self.get_form(), "Mögliche Fahrgemeinschaft")

        config = RideConfiguration.objects.create(lead_days=32, automatic_inquiries=True)
        self.assertEqual(self.save(MAIL_EDIT).status_code, 302)
        config.refresh_from_db()
        self.assertEqual(config.text_overrides, {"invitation": MAIL_EDIT})
        self.assertEqual((config.lead_days, config.automatic_inquiries), (32, True))
        self.assertContains(self.get_form(RideNotice.Kind.CONTACTS), "Kontakte freigegeben")

        sample_day = date(2027, 5, 10)
        entry = RideParticipation(
            participant=Participant(name="Testperson", email="testperson@example.invalid"),
            email="testperson@example.invalid",
            case=RideCase(travel_date=sample_day, return_date=sample_day, school=School.WUERZBURG),
            session=CourseSession(course=Course(name="Synthetischer Lehrgang")),
        )
        notice = RideNotice(participation=entry, kind=RideNotice.Kind.INVITATION)
        message = notice_preview(notice, access_code="ABCD2345EFGH6789")
        self.assertEqual(message["subject"], "Gemeinsam zur Übung · SFS Würzburg · 10.05.2027")
        self.assertIn(MAIL_EDIT["body"], message["body"])
        self.assertIn("https://mitfahren.example.test/teilnahme/#ABCD-2345-EFGH-6789", message["body"])
        self.assertEqual(mail.outbox, [])

    def test_invalid_and_stale_edits_do_not_replace_saved_text(self):
        original_revision = self.get_form().context["form"]["revision"].value()
        invalid = self.client.post(
            self.editor_url(), MAIL_EDIT | {"subject": "Erste Zeile\nZweite Zeile", "revision": original_revision, "action": "save"},
            **WORKSPACE,
        )
        self.assertContains(invalid, "Der Betreff muss einzeilig sein.", status_code=400)
        self.assertFalse(RideConfiguration.objects.exists())

        self.assertEqual(self.save(MAIL_EDIT).status_code, 302)
        stale = self.client.post(
            self.editor_url(), MAIL_EDIT | {"body": "Älterer Entwurf", "revision": original_revision, "action": "save"},
            **WORKSPACE,
        )
        self.assertContains(stale, "Dieser Text wurde inzwischen geändert.", status_code=409)
        self.assertEqual(RideConfiguration.objects.get().text_overrides["invitation"], MAIL_EDIT)

        standard = self.client.get(reverse("ride_text_editor", query={"vorlage": "invitation", "standard": "1"}), **WORKSPACE)
        self.assertContains(standard, "Mögliche Fahrgemeinschaft")
        self.assertEqual(standard.context["form"]["subject"].value(), "Mögliche Fahrgemeinschaft")
        self.assertContains(self.get_form(), MAIL_EDIT["subject"])

    def test_saved_portal_text_is_displayed_as_plain_text(self):
        self.assertEqual(self.save(PORTAL_EDIT, "portal").status_code, 302)
        self.assertContains(self.get_form("portal"), "Mitfahrkontakte")
        public = Client().get(reverse("ride_portal"), **PORTAL)
        self.assertContains(public, "Bitte gib deinen &lt;Zugangscode&gt; ein.")
        self.assertNotContains(public, "<Zugangscode>")
        self.assertEqual(mail.outbox, [])
