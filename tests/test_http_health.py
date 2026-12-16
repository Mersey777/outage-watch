"""OW-7: the HTTP health and latency probe, offline with requests mocked."""
import unittest
from datetime import timedelta
from unittest import mock

import requests

from outagewatch import engine
from outagewatch.probes import http_health
from outagewatch.severity import CRITICAL, OK, WARN

SITE = {"name": "Course site", "url": "https://course.example", "warn_ms": 1500}


def answer(status_code, elapsed_ms):
    """A fake requests.Response with only the fields the probe reads."""
    response = mock.Mock()
    response.status_code = status_code
    response.elapsed = timedelta(milliseconds=elapsed_ms)
    return response


class ClassifyTests(unittest.TestCase):
    def test_fast_2xx_is_ok(self):
        self.assertEqual(http_health.classify(200, 180, 1500), OK)

    def test_3xx_counts_as_up(self):
        self.assertEqual(http_health.classify(301, 180, 1500), OK)
        self.assertEqual(http_health.classify(399, 180, 1500), OK)

    def test_status_boundaries(self):
        self.assertEqual(http_health.classify(199, 180, 1500), CRITICAL)
        self.assertEqual(http_health.classify(400, 180, 1500), CRITICAL)
        self.assertEqual(http_health.classify(503, 180, 1500), CRITICAL)

    def test_exactly_at_threshold_is_ok_and_one_ms_over_is_warn(self):
        self.assertEqual(http_health.classify(200, 1500, 1500), OK)
        self.assertEqual(http_health.classify(200, 1501, 1500), WARN)

    def test_bad_status_outranks_slowness(self):
        self.assertEqual(http_health.classify(500, 9000, 1500), CRITICAL)


class CheckOneTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(http_health.requests, "get")
        self.get = patcher.start()
        self.addCleanup(patcher.stop)

    def test_healthy_site_reports_status_and_time(self):
        self.get.return_value = answer(200, 180)
        self.assertEqual(http_health.check_one(SITE), (OK, "HTTP 200 in 180 ms"))

    def test_request_goes_to_the_url_with_a_timeout_and_no_redirects(self):
        self.get.return_value = answer(200, 180)
        http_health.check_one(SITE)
        self.get.assert_called_once_with(
            "https://course.example", timeout=http_health.TIMEOUT_S, allow_redirects=False
        )

    def test_slow_site_is_warn_and_names_the_threshold(self):
        self.get.return_value = answer(200, 2100)
        severity, detail = http_health.check_one(SITE)
        self.assertEqual(severity, WARN)
        self.assertEqual(detail, "HTTP 200 in 2100 ms (slower than 1500 ms)")

    def test_threshold_is_configurable_per_target(self):
        self.get.return_value = answer(200, 400)
        strict = dict(SITE, warn_ms=300)
        self.assertEqual(http_health.check_one(strict)[0], WARN)
        self.assertEqual(http_health.check_one(SITE)[0], OK)

    def test_server_error_is_critical(self):
        self.get.return_value = answer(503, 90)
        self.assertEqual(http_health.check_one(SITE), (CRITICAL, "HTTP 503 in 90 ms"))

    def test_timeout_is_critical(self):
        self.get.side_effect = requests.Timeout("read timed out")
        severity, detail = http_health.check_one(SITE)
        self.assertEqual(severity, CRITICAL)
        self.assertIn("timeout", detail)

    def test_unreachable_host_is_critical(self):
        self.get.side_effect = requests.ConnectionError("Name or service not known")
        self.assertEqual(
            http_health.check_one(SITE), (CRITICAL, "unreachable (connection failed)")
        )

    def test_any_other_request_error_is_critical(self):
        self.get.side_effect = requests.TooManyRedirects()
        severity, detail = http_health.check_one(SITE)
        self.assertEqual(severity, CRITICAL)
        self.assertIn("TooManyRedirects", detail)


class CheckTests(unittest.TestCase):
    def test_one_result_per_target_in_order(self):
        targets = [
            {"name": "Fast", "url": "https://a.example", "warn_ms": 1500},
            {"name": "Down", "url": "https://b.example", "warn_ms": 1500},
        ]
        with mock.patch.object(http_health.requests, "get") as get:
            get.side_effect = [answer(204, 50), requests.ConnectionError()]
            results = http_health.check(targets)
        self.assertEqual(
            results,
            [
                {"name": "Fast", "severity": OK, "detail": "HTTP 204 in 50 ms"},
                {"name": "Down", "severity": CRITICAL, "detail": "unreachable (connection failed)"},
            ],
        )

    def test_engine_finds_the_probe_and_credits_matthew(self):
        targets = {"vendors": [], "http": [SITE], "tls": []}
        with mock.patch.object(http_health.requests, "get", return_value=answer(200, 180)):
            report = engine.run(targets)
        self.assertEqual(report["errors"], [])
        http_results = [item for item in report["results"] if item["probe"] == "http"]
        self.assertEqual(len(http_results), 1)
        self.assertEqual(http_results[0]["module"], "http_health")
        self.assertEqual(http_results[0]["owner"], "Matthew")
        self.assertEqual(http_results[0]["severity"], OK)


if __name__ == "__main__":
    unittest.main()
