"""OW-6: the vendor status probe, offline with fixtures and mocks."""
import json
import unittest
from pathlib import Path
from unittest import mock

import requests

from outagewatch import engine
from outagewatch.probes import vendor_status
from outagewatch.severity import CRITICAL, OK, WARN

FIXTURES = Path(__file__).parent / "fixtures"
VENDORS = [
    {"name": "GitHub", "url": "https://a.example/summary.json"},
    {"name": "Zoom", "url": "https://b.example/summary.json"},
]


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def summary(indicator="none", *components):
    return {
        "status": {"indicator": indicator, "description": "Page description"},
        "components": [{"name": name, "status": status} for name, status in components],
    }


def reply(data, status_code=200):
    return mock.Mock(status_code=status_code, json=mock.Mock(return_value=data))


class AssessTests(unittest.TestCase):
    def test_all_green_fixture_is_ok(self):
        self.assertEqual(
            vendor_status.assess(load("all_green.json")), (OK, "All Systems Operational"))

    def test_degraded_fixture_is_warn(self):
        severity, detail = vendor_status.assess(load("degraded.json"))
        self.assertEqual(severity, WARN)
        self.assertIn("Actions: degraded_performance", detail)

    def test_outage_fixture_is_critical(self):
        severity, detail = vendor_status.assess(load("outage.json"))
        self.assertEqual(severity, CRITICAL)
        self.assertIn("Git Operations: major_outage", detail)
        self.assertIn("Webhooks: partial_outage", detail)

    def test_every_indicator_is_mapped(self):
        expected = {"none": OK, "minor": WARN, "maintenance": WARN,
                    "major": CRITICAL, "critical": CRITICAL, "something_new": WARN}
        for indicator, severity in expected.items():
            with self.subTest(indicator):
                self.assertEqual(vendor_status.assess(summary(indicator))[0], severity)

    def test_every_component_status_is_mapped(self):
        expected = {"operational": OK, "degraded_performance": WARN,
                    "under_maintenance": WARN, "partial_outage": CRITICAL,
                    "major_outage": CRITICAL, "something_new": WARN}
        for status, severity in expected.items():
            with self.subTest(status):
                data = summary("none", ("API", status))
                self.assertEqual(vendor_status.assess(data)[0], severity)

    def test_the_worst_part_wins(self):
        self.assertEqual(
            vendor_status.assess(summary("minor", ("API", "major_outage")))[0], CRITICAL)
        self.assertEqual(
            vendor_status.assess(summary("critical", ("API", "operational")))[0], CRITICAL)

    def test_group_is_not_listed_twice(self):
        data = summary("minor", ("Group", "partial_outage"), ("API", "degraded_performance"))
        data["components"][0]["group"] = True
        self.assertEqual(
            vendor_status.assess(data), (WARN, "Page description; API: degraded_performance"))

    def test_long_list_is_cut_with_the_worst_first(self):
        parts = [(f"Part {n}", "degraded_performance") for n in range(6)]
        detail = vendor_status.assess(summary("minor", *parts, ("Core", "major_outage")))[1]
        self.assertTrue(detail.startswith("Page description; Core: major_outage; "))
        self.assertTrue(detail.endswith("; and 2 more"))

    def test_unexpected_data_is_rejected(self):
        bad = ([], None, {}, {"status": None, "components": []}, {"status": {}},
               {**summary(), "components": None}, {**summary(), "components": ["API"]},
               summary(["none"]))
        for data in bad:
            with self.subTest(data=data), self.assertRaises(vendor_status.StatusPageError):
                vendor_status.assess(data)


class CheckTests(unittest.TestCase):
    def check(self, *replies):
        with mock.patch.object(vendor_status.requests, "get", side_effect=replies) as get:
            return vendor_status.check(VENDORS), get

    def test_each_vendor_url_is_read_with_a_timeout(self):
        results, get = self.check(reply(load("all_green.json")), reply(load("outage.json")))
        self.assertEqual(
            [(item["name"], item["severity"]) for item in results],
            [("GitHub", OK), ("Zoom", CRITICAL)],
        )
        self.assertEqual(get.call_args_list, [
            mock.call("https://a.example/summary.json", timeout=5),
            mock.call("https://b.example/summary.json", timeout=5),
        ])

    def test_unreadable_page_is_an_unknown_warning_and_the_rest_still_run(self):
        not_json = mock.Mock(status_code=200, json=mock.Mock(side_effect=ValueError))
        failures = {
            "timed out": requests.Timeout(),
            "unreachable (ConnectionError)": requests.ConnectionError("private detail"),
            "HTTP 503": reply({}, status_code=503),
            "did not return JSON": not_json,
            "not in Statuspage format": reply([]),
        }
        for message, failure in failures.items():
            with self.subTest(message):
                results, _ = self.check(failure, reply(load("all_green.json")))
                self.assertEqual(results[0]["severity"], WARN)
                self.assertIn("Status unknown", results[0]["detail"])
                self.assertIn(message, results[0]["detail"])
                self.assertNotIn("private detail", results[0]["detail"])
                self.assertEqual(results[1]["severity"], OK)

    def test_engine_finds_the_probe_and_accepts_its_results(self):
        replies = [reply(load("degraded.json")), reply(load("all_green.json"))]
        targets = {"vendors": VENDORS, "http": [], "tls": []}
        with mock.patch.object(vendor_status.requests, "get", side_effect=replies):
            report = engine.run(targets)
        self.assertEqual(report["errors"], [])
        readings = [item for item in report["results"] if item["module"] == "vendor_status"]
        self.assertEqual([item["severity"] for item in readings], [WARN, OK])


if __name__ == "__main__":
    unittest.main()
