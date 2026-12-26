from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.test import Client, TestCase, override_settings

from accounts.models import LoginAttemptBucket


PORTAL_HOST = "mitfahren.example.test"
WORKSPACE_HOST = "verwaltung.example.test"
CODE = "ZZZZ-ZZZZ-ZZZZ-ZZZZ"


@override_settings(HTTPS=True, RIDE_PORTAL_HOST=PORTAL_HOST, ALLOWED_HOSTS=[PORTAL_HOST, WORKSPACE_HOST])
class RidePortalThrottleTests(TestCase):
    instant = datetime(2030, 5, 25, 10, 30, 24, tzinfo=UTC)

    def post_code(self, data=None, *, address="192.0.2.10", **kwargs):
        return self.client.post(
            "/teilnahme/", {"code": CODE} if data is None else data,
            secure=True, HTTP_HOST=PORTAL_HOST, REMOTE_ADDR=address, **kwargs,
        )

    def test_counts_malformed_codes_and_limits_attempts_without_echoing_secrets(self):
        with patch("django.utils.timezone.now", return_value=self.instant):
            for _ in range(10):
                self.assertEqual(self.post_code({"code": ""}).status_code, 400)
            with patch("bookings.ride_portal.redeem_ride_code") as lookup:
                blocked = self.post_code()
            lookup.assert_not_called()
            self.assertEqual(self.post_code(address="192.0.2.11").status_code, 400)

        self.assertNotContains(blocked, CODE, status_code=429)
        self.assertContains(blocked, 'name="code"', status_code=429)
        self.assertEqual(blocked.headers["Retry-After"], "36")
        self.assertIn("no-store", blocked.headers["Cache-Control"])
        self.assertEqual(blocked.headers["Referrer-Policy"], "no-referrer")
        bucket = LoginAttemptBucket.objects.get(attempts=10)
        self.assertRegex(bucket.key, r"^[a-f0-9]{64}$")

    def test_portal_bucket_is_separate_from_workspace_login_and_logout(self):
        with patch("django.utils.timezone.now", return_value=self.instant):
            for _ in range(10):
                self.assertEqual(self.post_code().status_code, 400)
            self.assertEqual(self.post_code().status_code, 429)
            logout = self.post_code({"action": "logout"})
            self.assertRedirects(logout, "/teilnahme/", fetch_redirect_response=False)
            self.assertEqual(self.client.get("/teilnahme/", secure=True, HTTP_HOST=PORTAL_HOST).status_code, 200)
            login = self.client.post(
                "/anmelden/", {"username": "synthetic", "password": "invalid"},
                secure=True, HTTP_HOST=WORKSPACE_HOST, REMOTE_ADDR="192.0.2.10",
            )
            self.assertEqual(login.status_code, 200)

        self.assertCountEqual(LoginAttemptBucket.objects.values_list("attempts", flat=True), [1, 1, 10])
        with patch("django.utils.timezone.now", return_value=self.instant + timedelta(seconds=36)):
            self.assertEqual(self.post_code().status_code, 400)

    def test_access_requests_limit_normalized_email_across_client_addresses(self):
        with (
            patch("django.utils.timezone.now", return_value=self.instant),
            patch("bookings.ride_portal.queue_ride_access_request") as queue,
        ):
            for index in range(11):
                result = self.post_code(
                    {"action": "request-code", "email": "Testperson@EXAMPLE.com"},
                    address=f"192.0.2.{index + 10}",
                )
                self.assertRedirects(result, "/teilnahme/?zugang=angefordert", fetch_redirect_response=False)
            self.assertEqual(queue.call_count, 10)
            queue.assert_called_with("testperson@example.com")
            self.assertEqual(self.post_code().status_code, 400)

    def test_uses_caddy_client_address_and_keeps_csrf_protection(self):
        strict = Client(enforce_csrf_checks=True)
        denied = strict.post("/teilnahme/", {"code": CODE}, secure=True, HTTP_HOST=PORTAL_HOST)
        self.assertEqual(denied.status_code, 403)
        self.assertFalse(LoginAttemptBucket.objects.exists())

        with patch("django.utils.timezone.now", return_value=self.instant):
            for index in range(10):
                headers = {"X-Forwarded-For": f"198.51.100.{index + 1}, 2001:0db8:0:0:0:0:0:27"}
                self.assertEqual(self.post_code(headers=headers).status_code, 400)
            self.assertEqual(self.post_code(headers={"X-Forwarded-For": "2001:db8::27"}).status_code, 429)

    def test_replacement_budget_is_shared_across_networks_and_resets_each_minute(self):
        target = "/teilnahme/?zugang=angefordert"
        with (
            patch("django.utils.timezone.now", return_value=self.instant) as now,
            patch("bookings.ride_portal.ACCESS_REQUESTS_PER_MINUTE", 3),
            patch("bookings.ride_portal.queue_ride_access_request") as queue,
        ):
            for index in range(5):
                result = self.post_code(
                    {"action": "request-code", "email": f"person-{index}@example.org"},
                    address=f"198.51.100.{index + 1}",
                )
                self.assertRedirects(result, target, fetch_redirect_response=False)
            self.assertEqual(queue.call_count, 3)
            # A request for another code cannot disable entry of an existing code.
            with patch("bookings.ride_portal.redeem_ride_code", return_value=None) as redeem:
                self.post_code()
                redeem.assert_called_once_with(CODE)
            now.return_value = self.instant + timedelta(minutes=1)
            self.post_code({"action": "request-code", "email": "next@example.org"})
            self.assertEqual(queue.call_count, 4)

    def test_one_ipv6_network_cannot_spend_the_whole_replacement_budget(self):
        with (
            patch("django.utils.timezone.now", return_value=self.instant),
            patch("bookings.ride_portal.ACCESS_REQUESTS_PER_MINUTE", 11),
            patch("bookings.ride_portal.queue_ride_access_request") as queue,
        ):
            for index in range(12):
                self.post_code(
                    {"action": "request-code", "email": f"person-{index}@example.org"},
                    address=f"2001:db8:feed:1::{index + 1}",
                )
            self.assertEqual(queue.call_count, 10)
            self.post_code({"action": "request-code", "email": "other@example.org"}, address="2001:db8:feed:2::1")
            queue.assert_called_with("other@example.org")
