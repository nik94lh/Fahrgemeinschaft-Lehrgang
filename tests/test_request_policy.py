from ipaddress import ip_network

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings

from accounts.models import LoginAttemptBucket


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RequestPolicyTests(TestCase):
    def test_large_declared_request_is_rejected_before_login_processing(self):
        response = self.client.post(
            "/anmelden/", "username=" + "x" * (2 * 1024 * 1024),
            content_type="application/x-www-form-urlencoded",
        )
        self.assertEqual(response.status_code, 413)
        self.assertFalse(LoginAttemptBucket.objects.exists())

    def test_file_parts_are_rejected_at_an_ordinary_form_before_login_processing(self):
        client = Client(enforce_csrf_checks=True)
        client.get("/anmelden/")
        response = client.post("/anmelden/", {
            "csrfmiddlewaretoken": client.cookies["csrftoken"].value,
            "username": "beispiel",
            "datei": SimpleUploadedFile("beispiel.txt", b"synthetic fixture"),
        })
        self.assertEqual(response.status_code, 400)
        self.assertFalse(LoginAttemptBucket.objects.exists())

    @override_settings(
        SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
        SECURE_SSL_REDIRECT=True,
        BMS_TRUSTED_PROXY_NETWORKS=(ip_network("192.0.2.2/32"),),
    )
    def test_only_configured_caddy_source_can_assert_https(self):
        forwarded = {"X-Forwarded-Proto": "https"}
        trusted = self.client.get("/health/", REMOTE_ADDR="192.0.2.2", headers=forwarded)
        self.assertEqual(trusted.status_code, 200)
        untrusted = self.client.get("/health/", REMOTE_ADDR="192.0.2.3", headers=forwarded)
        self.assertEqual(untrusted.status_code, 301)

    @override_settings(HTTPS=True, BMS_TRUSTED_PROXY_NETWORKS=(ip_network("192.0.2.2/32"),))
    def test_untrusted_forwarded_addresses_do_not_create_additional_login_buckets(self):
        for index in range(10):
            response = self.client.post(
                "/anmelden/", {"username": f"beispiel-{index}", "password": "fixture"},
                secure=True, REMOTE_ADDR="192.0.2.3", headers={"X-Forwarded-For": f"198.51.100.{index + 1}"},
            )
            self.assertEqual(response.status_code, 200)
        response = self.client.post(
            "/anmelden/", {"username": "beispiel-10", "password": "fixture"},
            secure=True, REMOTE_ADDR="192.0.2.3", headers={"X-Forwarded-For": "198.51.100.11"},
        )
        self.assertEqual(response.status_code, 429)
