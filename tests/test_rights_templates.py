from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings

from accounts.access import SECTIONS, SPECIAL_PERMISSIONS, can_action


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RightsTemplateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser("rights-admin")
        cls.member = get_user_model().objects.create_user("rights-member")

    def setUp(self):
        self.client.force_login(self.admin)
        self.url = f"/benutzer/{self.member.pk}/"

    def rights(self, **overrides):
        return {
            "role_template": "custom", "actions_present": "1", "is_active": "on",
            **{f"access_{section}": "none" for section in SECTIONS},
            **overrides,
        }

    def grants(self, user=None):
        return set((user or self.member).user_permissions.values_list("codename", flat=True))

    def test_create_operator_without_script_does_not_inherit_extra_actions(self):
        password = "only-for-local-testing-274"
        response = self.client.post("/benutzer/neu/", {
            "username": "rights-new", "password1": password, "password2": password,
            "role_template": "operator", "is_superuser": "on", "action_delete_bookings": "on",
            "access_mailbox": "edit", "action_send_ride_mail": "on", "action_inspect_rides": "on",
        })
        self.assertRedirects(response, "/benutzer/?gespeichert=1")
        user = get_user_model().objects.get(username="rights-new")
        self.assertFalse(user.is_superuser)
        self.assertEqual(self.grants(user), {
            "view_overview", "view_calendar", "view_people", "view_statistics", "view_brigades",
            "view_review", "edit_review", "view_mail_receipts", "view_preview", "view_rides",
            "edit_rides", "view_bookings", "edit_bookings",
        })
        self.assertContains(self.client.get("/benutzer/"), "Sachbearbeiter")
        form = self.client.get(f"/benutzer/{user.pk}/").context["form"]
        self.assertEqual(form["role_template"].value(), "operator")

    @override_settings(HTTPS=True)
    def test_inspection_requires_an_explicit_extra_grant_and_only_read_access(self):
        response = self.client.get(self.url, secure=True)
        self.assertContains(response, "Teilnehmeransicht einsehen")
        self.assertTrue(response.context["workspace_actions"]["inspect_rides"])
        self.assertTrue(response.context["workspace_secure"])
        self.assertFalse(response.context["form"]["action_inspect_rides"].value())
        browser = Client()
        browser.force_login(self.member)
        rights = self.rights(access_rides="view", action_inspect_rides="on")
        self.assertRedirects(self.client.post(self.url, rights), "/benutzer/?gespeichert=1")
        self.assertEqual(self.grants(), {"view_rides", "inspect_rides"})
        for secure in (True, False):
            context = browser.get("/fahrgemeinschaften/", secure=secure).context
            self.assertEqual(context["workspace_secure"], secure)
            self.assertTrue(context["workspace_actions"]["inspect_rides"])
            self.assertFalse(context["workspace_edit"]["rides"])
        self.assertEqual(self.client.get(self.url).context["form"]["role_template"].value(), "custom")
        self.assertRedirects(self.client.post(self.url, self.rights(access_rides="edit")), "/benutzer/?gespeichert=1")
        self.assertFalse(browser.get("/fahrgemeinschaften/", secure=True).context["workspace_actions"]["inspect_rides"])

    def test_inspection_grant_alone_does_not_allow_access(self):
        self.member.user_permissions.add(Permission.objects.get(
            content_type__app_label="accounts", codename="inspect_rides",
        ))
        self.assertFalse(can_action(self.member, "inspect_rides"))

    def test_admin_template_requires_separate_confirmation_and_preserves_fallback(self):
        self.client.post(self.url, {"role_template": "viewer", "is_active": "on"})
        fallback = {"view_overview", "view_calendar", "view_rides", "view_statistics"}
        self.assertEqual(self.grants(), fallback)
        response = self.client.post(self.url, {
            "role_template": "admin", "is_active": "on", "is_superuser": "on", "access_bookings": "edit",
        })
        self.assertRedirects(response, self.url + "admin-recht/")
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_superuser)
        self.assertEqual(self.grants(), fallback)
        confirm = self.client.get(response.url).context["form"].initial
        self.client.post(response.url, confirm)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_superuser)
        self.assertEqual(self.grants(), fallback)

    def test_new_admin_is_unprivileged_until_confirmation(self):
        password = "only-for-local-testing-692"
        response = self.client.post("/benutzer/neu/", {
            "username": "rights-candidate", "password1": password, "password2": password,
            "role_template": "admin", "access_bookings": "edit", "is_staff": "on", "is_superuser": "on",
        })
        user = get_user_model().objects.get(username="rights-candidate")
        self.assertRedirects(response, f"/benutzer/{user.pk}/admin-recht/")
        self.assertFalse(user.is_superuser or user.is_staff or self.grants(user))

    def test_revoke_with_open_session_and_keep_edit(self):
        browser = Client()
        browser.force_login(self.member)
        edit = self.rights(access_bookings="edit", access_rides="edit")
        extras = {f"action_{name}": "on" for name in SPECIAL_PERMISSIONS}
        self.assertRedirects(self.client.post(self.url, edit | extras), "/benutzer/?gespeichert=1")
        self.assertLessEqual(set(SPECIAL_PERMISSIONS), self.grants())
        self.assertEqual(browser.get("/systemstatus/").status_code, 200)
        # A page left open before the migration must not silently remove all actions.
        legacy = {key: value for key, value in edit.items() if key.startswith("access_") or key == "is_active"}
        self.client.post(self.url, legacy)
        self.assertLessEqual(set(SPECIAL_PERMISSIONS), self.grants())
        self.assertRedirects(self.client.post(self.url, edit), "/benutzer/?gespeichert=1")
        self.assertEqual(self.grants(), {"view_bookings", "edit_bookings", "view_rides", "edit_rides"})
        self.assertEqual(browser.get("/systemstatus/").status_code, 403)
        self.assertEqual(browser.get("/buchungen/neu/").status_code, 200)
        self.assertEqual(browser.get("/buchungen/1/loeschen/").status_code, 403)

    @override_settings(BMS_PRODUCTION=True)
    def test_view_only_choices_and_legacy_preview_on_live_site(self):
        self.member.user_permissions.add(Permission.objects.get(
            content_type__app_label="accounts", codename="edit_preview",
        ))
        response = self.client.get(self.url)
        form = response.context["form"]
        for section in ("overview", "people", "calendar", "statistics", "preview"):
            self.assertEqual([key for key, _ in form.fields["access_" + section].choices], ["none", "view"])
        self.assertEqual(form["access_preview"].value(), "view")
        self.assertNotIn("preview", form.rights_config()["bookingDependents"])
        groups = list(form.access_groups())
        self.assertEqual([label for label, _ in groups], ["Hauptmenü", "Stammdaten", "E-Mail", "Verwaltung"])
        self.assertCountEqual([field.name for _, fields in groups for field in fields], [
            "access_" + section for section in SECTIONS
        ])
        self.assertContains(response, "Inklusive Verlauf")
        self.assertContains(response, 'src="/assets/rights.js')
        self.assertRedirects(self.client.post(self.url, self.rights(access_preview="view")), "/benutzer/?gespeichert=1")
        self.assertEqual(self.grants(), {"view_preview"})

    @override_settings(BMS_PRODUCTION=True)
    def test_invalid_combinations_are_rejected_on_server(self):
        for changes in (
            {"access_overview": "edit"}, {"access_calendar": "edit"}, {"access_preview": "edit"},
            {"access_review": "edit"}, {"access_mail_receipts": "edit"},
            {"access_bookings": "view", "action_delete_bookings": "on"},
            {"access_rides": "view", "action_delete_rides": "on"},
            {"action_inspect_rides": "on"},
            {"access_rides": "edit", "action_start_ride_inquiry": "on"},
            {"action_send_ride_mail": "on"}, {"role_template": "unknown"},
            {"role_template": "admin", "is_active": ""},
        ):
            with self.subTest(changes=changes):
                response = self.client.post(self.url, self.rights(**changes))
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.context["form"].errors)
                self.assertFalse(self.grants())
        self.assertRedirects(self.client.post(self.url, self.rights(
            access_rides="edit", action_send_ride_mail="on",
        )), "/benutzer/?gespeichert=1")
        self.assertEqual(self.grants(), {"view_rides", "edit_rides", "send_ride_mail"})

    @override_settings(BMS_PRODUCTION=False)
    def test_simulation_can_be_granted_without_real_mail(self):
        self.assertRedirects(self.client.post(self.url, self.rights(
            access_rides="edit", action_start_ride_inquiry="on",
        )), "/benutzer/?gespeichert=1")
        self.assertEqual(self.grants(), {"view_rides", "edit_rides", "start_ride_inquiry"})
        self.assertEqual(self.client.post(self.url, self.rights(access_preview="edit")).status_code, 400)
