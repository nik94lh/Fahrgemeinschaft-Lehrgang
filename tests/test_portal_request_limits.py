from concurrent.futures import ThreadPoolExecutor
from ipaddress import ip_network
from unittest.mock import patch

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from config.middleware import ContentPolicyMiddleware, RequestSecurityMiddleware
from config.portal_limits import PORTAL_BODY_LIMIT, PortalLimits


PORTAL = "mitfahren.example.test"
WORKSPACE = "portal.example.test"
PROXY = "192.0.2.2"


@override_settings(
    HTTPS=True, RIDE_PORTAL_HOST=PORTAL, ALLOWED_HOSTS=[PORTAL, WORKSPACE],
    BMS_TRUSTED_PROXY_NETWORKS=(ip_network(PROXY),),
)
class PortalRequestLimitsTests(SimpleTestCase):
    def setUp(self):
        self.clock = self.enterContext(patch("config.portal_limits.monotonic", return_value=100.0))
        self.factory = RequestFactory()
        self.dispatch = RequestSecurityMiddleware(ContentPolicyMiddleware(lambda r: HttpResponse(status=204)))

    def request(self, method="POST", path="/teilnahme/", *, addr="192.0.2.5", host=PORTAL, **extra):
        if method == "POST" and "data" not in extra:
            extra.setdefault("CONTENT_LENGTH", "0")
        return self.factory.generic(method, path, secure=True, HTTP_HOST=host, REMOTE_ADDR=addr, **extra)

    def test_denial_before_parsing_and_independent_read_reply_and_workspace_budgets(self):
        for _ in range(30):
            self.assertEqual(self.dispatch(self.request()).status_code, 204)
        request = self.request(data="action=request-code&email=alex@example.org",
                               content_type="application/x-www-form-urlencoded")
        denied = self.dispatch(request)
        self.assertFalse(request._read_started)
        self.assertEqual(denied.status_code, 429)
        self.assertEqual(denied["Retry-After"], "1")
        self.assertEqual(denied["Referrer-Policy"], "no-referrer")
        self.assertIn("no-store", denied["Cache-Control"])
        self.assertNotIn(b"alex", denied.content)
        self.assertEqual(self.dispatch(self.request(host=WORKSPACE)).status_code, 204)
        self.assertEqual(self.dispatch(self.request(path="/teilnahme/antwort/")).status_code, 204)
        self.assertEqual(self.dispatch(self.request("GET")).status_code, 204)
        self.clock.return_value += 1
        self.assertEqual(self.dispatch(self.request()).status_code, 204)
        self.assertEqual(self.dispatch(self.request()).status_code, 429)

    def test_trusts_only_sanitized_last_hop_and_groups_an_ipv6_prefix(self):
        for i in range(30):
            header = f"198.51.100.{i}, 2001:db8:0:1::{i}"
            self.assertEqual(self.dispatch(self.request(addr=PROXY, HTTP_X_FORWARDED_FOR=header)).status_code, 204)
        blocked = self.request(addr=PROXY, HTTP_X_FORWARDED_FOR="2001:db8:0:1::ff")
        self.assertEqual(self.dispatch(blocked).status_code, 429)
        separate = self.request(addr=PROXY, HTTP_X_FORWARDED_FOR="2001:db8:0:2::ff")
        self.assertEqual(self.dispatch(separate).status_code, 204)
        for i in range(30):
            request = self.request(HTTP_X_FORWARDED_FOR=f"198.51.100.{i}")
            self.assertEqual(self.dispatch(request).status_code, 204)
        self.assertEqual(self.dispatch(self.request(addr="::ffff:192.0.2.5")).status_code, 429)

    def test_worker_budget_is_shared_across_sources_and_refills(self):
        for i in range(64):
            self.assertEqual(self.dispatch(self.request(addr=f"192.0.2.{i}")).status_code, 204)
        self.assertEqual(self.dispatch(self.request(addr="192.0.2.250")).status_code, 429)
        self.clock.return_value += 0.125
        self.assertEqual(self.dispatch(self.request(addr="192.0.2.250")).status_code, 204)
        self.assertEqual(self.dispatch(self.request(addr="192.0.2.251")).status_code, 429)

    def test_reads_have_a_separate_budget_shared_with_head(self):
        for _ in range(60):
            self.assertEqual(self.dispatch(self.request("GET")).status_code, 204)
        self.assertEqual(self.dispatch(self.request("HEAD")).status_code, 429)
        self.assertEqual(self.dispatch(self.request()).status_code, 204)
        self.clock.return_value += 0.125
        self.assertEqual(self.dispatch(self.request("GET")).status_code, 204)

    def test_budget_is_atomic_in_threads_and_memory_bounded(self):
        limits = PortalLimits()
        requests = [self.request() for _ in range(50)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(limits.accept, requests)), 30)
        with patch("config.portal_limits.MAX_SOURCES", 5):
            for i in range(12):
                self.assertTrue(limits.accept(self.request(addr=f"198.51.100.{i}")))
            self.assertEqual(len(limits.posts.sources), 5)

    def test_portal_body_limit_runs_before_form_or_csrf_processing(self):
        oversize = "x" * (PORTAL_BODY_LIMIT + 1)
        response = self.client.post("/teilnahme/", oversize, content_type="text/plain",
                                    secure=True, HTTP_HOST=PORTAL)
        self.assertEqual(response.status_code, 413)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.dispatch(self.request(data=oversize, host=WORKSPACE)).status_code, 204)
        self.assertEqual(self.dispatch(self.request(data="x" * PORTAL_BODY_LIMIT)).status_code, 204)

    def test_unknown_or_malformed_form_size_is_rejected_without_reading(self):
        for headers, status in (
            ({"CONTENT_LENGTH": ""}, 411), ({"HTTP_TRANSFER_ENCODING": "chunked"}, 411),
            ({"CONTENT_LENGTH": "-1"}, 400), ({"CONTENT_LENGTH": "invalid"}, 400),
        ):
            request = self.request(**headers)
            self.assertEqual(self.dispatch(request).status_code, status)
            self.assertFalse(request._read_started)
