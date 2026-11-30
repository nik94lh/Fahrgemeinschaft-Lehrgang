from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings

from .test_admin_mfa import AdminMFAFixture


@override_settings(HTTPS=True, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AdminMFAPolicyTests(AdminMFAFixture, TestCase):
    path = "/einstellungen/sicherheit/"
    settings_path = "/einstellungen/"

    def submit(self, browser, path, data):
        csrf_token = browser.cookies.get("csrftoken")
        if csrf_token is None:
            browser.get(path, secure=True)
            csrf_token = browser.cookies["csrftoken"]
        return browser.post(
            path, data | {"csrfmiddlewaretoken": csrf_token.value},
            secure=True, headers={"Origin": "https://testserver"},
        )

    def set_policy(self, required, revision, *, password=None):
        return self.submit(self.browser, self.path, {
            "required": required, "revision": revision,
            "password": self.password if password is None else password,
        })

    def test_settings_link_appears_for_secure_admin(self):
        self.browser.force_login(self.admin)
        self.assertContains(self.browser.get(self.settings_path, secure=True), f'href="{self.path}"')
        self.assertNotContains(self.browser.get(self.settings_path), f'href="{self.path}"')
        self.assertEqual(self.browser.get(self.path).status_code, 404)

    def test_unenrolled_admin_and_member_cannot_change_policy(self):
        self.browser.force_login(self.admin)
        self.assertContains(self.browser.get(self.path, secure=True), f'href="{self.setup_url}"')
        self.assertEqual(self.set_policy("enabled", 0).status_code, 403)

        member = get_user_model().objects.create_user(username="synthetic-member", password=self.password)
        self.browser.force_login(member)
        self.assertEqual(self.browser.get(self.path, secure=True).status_code, 403)
        self.assertEqual(self.set_policy("enabled", 0).status_code, 403)

    def test_policy_change_rechecks_password_and_csrf(self):
        self.enroll()
        invalid = self.set_policy("enabled", 0, password="incorrect-password")
        self.assertNotContains(invalid, "incorrect-password", status_code=400)
        denied = self.browser.post(
            self.path, {"required": "enabled", "revision": 0, "password": self.password},
            secure=True, headers={"Origin": "https://testserver"},
        )
        self.assertEqual(denied.status_code, 403)
        page = self.browser.get(self.path, secure=True)
        self.assertFalse(page.context["required"])

    def test_policy_persists_across_sessions_and_rejects_stale_changes(self):
        other_browser = Client(enforce_csrf_checks=True)
        other_admin = get_user_model().objects.create_superuser(
            username="synthetic-other-admin", password=self.password,
        )
        self.enroll()
        other_browser.force_login(other_admin)
        self.assertEqual(other_browser.get(self.admin_url, secure=True).status_code, 200)

        self.assertRedirects(self.set_policy("enabled", 0), f"{self.path}?gespeichert=1", fetch_redirect_response=False)
        self.assertTrue(self.browser.get(self.path, secure=True).context["required"])
        self.assertRedirects(
            other_browser.get(self.admin_url, secure=True), self.setup_url, fetch_redirect_response=False,
        )

        self.assertEqual(self.set_policy("disabled", 0).status_code, 409)
        self.assertTrue(self.browser.get(self.path, secure=True).context["required"])
        self.assertRedirects(self.set_policy("disabled", 1), f"{self.path}?gespeichert=1", fetch_redirect_response=False)
        self.assertEqual(other_browser.get(self.admin_url, secure=True).status_code, 200)

    @override_settings(BMS_ADMIN_MFA_REQUIRED=True)
    def test_portal_cannot_disable_requirement_set_by_server(self):
        self.enroll()
        page = self.browser.get(self.path, secure=True)
        self.assertTrue(page.context["required"])
        self.assertTrue(page.context["server_required"])
        self.assertNotContains(page, 'name="password"')
        self.assertEqual(self.set_policy("disabled", 0).status_code, 403)
