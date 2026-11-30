from base64 import b32decode
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hmac import digest
from io import StringIO
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection, connections
from django.test import Client, SimpleTestCase, TestCase, TransactionTestCase, override_settings

from accounts.mfa import new_secret, verified_step


class AdminMFAFixture:
    password = "Synthetisches Testpasswort 459"
    login_url = "/anmelden/"
    challenge_url = "/anmelden/zweitfaktor/"
    setup_url = "/konto/zweitfaktor/"
    admin_url = "/benutzer/"
    now = datetime(2030, 6, 2, 8, tzinfo=UTC)

    def setUp(self):
        super().setUp()
        self.admin = get_user_model().objects.create_superuser(
            username="synthetic-admin", email="admin@example.invalid", password=self.password,
        )
        self.credentials = {"username": self.admin.username, "password": self.password}
        self.browser = Client(enforce_csrf_checks=True)

    def submit(self, browser, path, data):
        csrf_cookie = browser.cookies.get("csrftoken")
        if csrf_cookie is None:
            browser.get(path)
            csrf_cookie = browser.cookies["csrftoken"]
        return browser.post(path, data | {"csrfmiddlewaretoken": csrf_cookie.value})

    def authenticator_code(self, secret, time):
        key = b32decode(secret)
        counter = int(time.timestamp()) // 30
        message = digest(key, counter.to_bytes(8, "big"), "sha1")
        offset = message[-1] & 15
        number = int.from_bytes(message[offset:offset + 4], "big") & 0x7fffffff
        return f"{number % 1_000_000:06d}"

    def enroll(self):
        with patch("django.utils.timezone.now", return_value=self.now):
            self.assertEqual(self.submit(self.browser, self.login_url, self.credentials).status_code, 302)
            start = self.submit(self.browser, self.setup_url, {"action": "start", "password": self.password})
            self.assertEqual(start.status_code, 200)
            secret = start.context["secret"]
            self.assertIn("no-store", start.headers["Cache-Control"])
            result = self.submit(self.browser, self.setup_url, {
                "action": "confirm", "code": self.authenticator_code(secret, self.now),
            })
            self.assertRedirects(result, self.setup_url, fetch_redirect_response=False)
        return secret


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AdminMFATests(AdminMFAFixture, TestCase):
    def test_admin_login_needs_second_factor_and_rejects_reused_code(self):
        secret = self.enroll()
        time = self.now + timedelta(minutes=2)
        with patch("django.utils.timezone.now", return_value=time):
            self.assertEqual(self.browser.get(self.admin_url).status_code, 200)
            other_browser, third_browser = (Client(enforce_csrf_checks=True) for _ in range(2))
            for browser in (other_browser, third_browser):
                response = self.submit(browser, self.login_url, self.credentials | {"next": self.admin_url})
                self.assertRedirects(response, self.challenge_url, fetch_redirect_response=False)
                self.assertNotIn("_auth_user_id", browser.session)
                self.assertEqual(browser.get(self.admin_url).status_code, 302)

            code = self.authenticator_code(secret, time)
            self.assertEqual(other_browser.post(self.challenge_url, {"code": code}).status_code, 403)
            success = self.submit(other_browser, self.challenge_url, {"code": code})
            self.assertRedirects(success, self.admin_url, fetch_redirect_response=False)
            self.assertEqual(other_browser.get(self.admin_url).status_code, 200)

            denied = self.submit(third_browser, self.challenge_url, {"code": code})
            self.assertNotContains(denied, code, status_code=400)
            self.assertNotIn("_auth_user_id", third_browser.session)

    @override_settings(BMS_ADMIN_MFA_REQUIRED=True)
    def test_required_setup_limits_unenrolled_admin_and_revokes_other_sessions(self):
        other_browser = Client(enforce_csrf_checks=True)
        with patch("django.utils.timezone.now", return_value=self.now):
            for browser in (self.browser, other_browser):
                response = self.submit(browser, self.login_url, self.credentials)
                self.assertRedirects(response, self.setup_url, fetch_redirect_response=False)
                self.assertRedirects(browser.get(self.admin_url), self.setup_url, fetch_redirect_response=False)

            setup = self.submit(self.browser, self.setup_url, {"action": "start", "password": "incorrect"})
            self.assertEqual(setup.status_code, 400)
            self.assertIsNone(setup.context["secret"])

            self.enroll()
            self.assertEqual(self.browser.get(self.admin_url).status_code, 200)
            self.assertNotIn("_auth_user_id", self.submit(other_browser, self.login_url, self.credentials).wsgi_request.session)
            self.assertRedirects(other_browser.get(self.admin_url), "/anmelden/?next=/benutzer/", fetch_redirect_response=False)

    def test_challenge_expires_and_rejects_changed_password(self):
        secret = self.enroll()
        time = self.now + timedelta(minutes=2)
        timed_out, changed_password = (Client(enforce_csrf_checks=True) for _ in range(2))
        with patch("django.utils.timezone.now", return_value=time):
            for browser in (timed_out, changed_password):
                self.assertRedirects(
                    self.submit(browser, self.login_url, self.credentials),
                    self.challenge_url, fetch_redirect_response=False,
                )
        later = time + timedelta(minutes=6)
        with patch("django.utils.timezone.now", return_value=later):
            denied = self.submit(timed_out, self.challenge_url, {"code": self.authenticator_code(secret, later)})
            self.assertRedirects(denied, self.login_url, fetch_redirect_response=False)
            self.assertNotIn("_auth_user_id", timed_out.session)

        self.admin.set_password("Anderes synthetisches Passwort 459")
        self.admin.save(update_fields=["password"])
        with patch("django.utils.timezone.now", return_value=time):
            denied = self.submit(changed_password, self.challenge_url, {"code": self.authenticator_code(secret, time)})
            self.assertRedirects(denied, self.login_url, fetch_redirect_response=False)
            self.assertNotIn("_auth_user_id", changed_password.session)

    def test_local_recovery_revokes_sessions_and_requires_new_enrollment(self):
        self.enroll()
        recovery_time = self.now + timedelta(minutes=2)
        with patch("django.utils.timezone.now", return_value=recovery_time):
            call_command("reset_admin_mfa", self.admin.username, "--confirm", stdout=StringIO())
            self.assertRedirects(self.browser.get(self.admin_url), "/anmelden/?next=/benutzer/", fetch_redirect_response=False)
            result = self.submit(self.browser, self.login_url, self.credentials)
            self.assertRedirects(result, self.setup_url, fetch_redirect_response=False)


class TOTPTestVectorTests(SimpleTestCase):
    def test_rfc_6238_sha1_vector_matches_six_digit_form(self):
        # RFC 6238's SHA-1 result at Unix time 59 ends in the six digits below.
        with patch("accounts.mfa.token_bytes", return_value=b"12345678901234567890"):
            encrypted = new_secret()
        instant = datetime.fromtimestamp(59, tz=UTC)
        self.assertEqual(verified_step(encrypted, "287082", instant), 1)
        self.assertIsNone(verified_step(encrypted, "287082", instant, last_step=1))
        self.assertIsNone(verified_step(encrypted, "287082", instant + timedelta(seconds=31)))


@skipUnless(connection.vendor == "postgresql", "Parallel factor verification requires PostgreSQL.")
@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ConcurrentAdminMFATests(AdminMFAFixture, TransactionTestCase):
    def test_concurrent_challenges_only_authenticate_once_for_the_same_code(self):
        secret = self.enroll()
        time = self.now + timedelta(minutes=2)
        start = Barrier(2)
        browsers = [Client(enforce_csrf_checks=True), Client(enforce_csrf_checks=True)]
        with patch("django.utils.timezone.now", return_value=time):
            for browser in browsers:
                response = self.submit(browser, self.login_url, self.credentials)
                self.assertRedirects(response, self.challenge_url, fetch_redirect_response=False)

            code = self.authenticator_code(secret, time)

            def submit_code(browser):
                try:
                    start.wait(timeout=10)
                    return self.submit(browser, self.challenge_url, {"code": code}).status_code
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=2) as workers:
                self.assertCountEqual(list(workers.map(submit_code, browsers)), [302, 400])
            self.assertCountEqual([browser.get(self.admin_url).status_code for browser in browsers], [200, 302])
