"""Offline unit tests for the TLS certificate expiry probe (OW-9)."""
from datetime import datetime, timezone
import socket
import ssl
import unittest
from unittest.mock import patch

from outagewatch.probes import tls_expiry
from outagewatch.severity import CRITICAL, OK, WARN

FIXED_NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
SITE = {"name": "GitHub TLS", "host": "github.com", "port": 443}


class TestTlsExpiryProbe(unittest.TestCase):
    def setUp(self):
        patcher = patch("outagewatch.probes.tls_expiry.fetch_not_after")
        self.fetch = patcher.start()
        self.addCleanup(patcher.stop)

    def test_metadata_matches_engine_contract(self):
        self.assertEqual(tls_expiry.ID, "tls")
        self.assertEqual(tls_expiry.OWNER, "Shane")
        self.assertTrue(callable(tls_expiry.check))

    def test_healthy_cert_reports_days_remaining(self):
        self.fetch.return_value = "Feb 14 12:00:00 2027 GMT"
        severity, detail = tls_expiry.check_one(SITE, now=FIXED_NOW)
        self.assertEqual(severity, OK)
        self.assertEqual(detail, "valid for 60 d (expires 2027-02-14)")

    def test_expiring_soon_cert_is_warn(self):
        self.fetch.return_value = "Dec 21 12:00:00 2026 GMT"
        severity, detail = tls_expiry.check_one(SITE, now=FIXED_NOW)
        self.assertEqual(severity, WARN)
        self.assertIn("valid for 5 d", detail)
        self.assertIn("within 14 d threshold", detail)

    def test_custom_warn_days_per_target(self):
        self.fetch.return_value = "Jan 10 12:00:00 2027 GMT"
        strict = dict(SITE, warn_days=30)
        self.assertEqual(tls_expiry.check_one(strict, now=FIXED_NOW)[0], WARN)
        self.assertEqual(tls_expiry.check_one(SITE, now=FIXED_NOW)[0], OK)

    def test_expired_cert_is_critical(self):
        self.fetch.return_value = "Dec 10 12:00:00 2026 GMT"
        severity, detail = tls_expiry.check_one(SITE, now=FIXED_NOW)
        self.assertEqual(severity, CRITICAL)
        self.assertIn("certificate expired 6 d ago", detail)

    def test_verification_error_is_critical(self):
        err = ssl.SSLCertVerificationError("certificate has expired")
        err.verify_message = "certificate has expired"
        self.fetch.side_effect = err
        severity, detail = tls_expiry.check_one(SITE, now=FIXED_NOW)
        self.assertEqual(severity, CRITICAL)
        self.assertIn("certificate invalid", detail)

    def test_timeout_is_critical(self):
        self.fetch.side_effect = socket.timeout()
        severity, detail = tls_expiry.check_one(SITE, now=FIXED_NOW)
        self.assertEqual(severity, CRITICAL)
        self.assertIn("timeout", detail)

    def test_connection_failure_is_critical(self):
        self.fetch.side_effect = OSError("Name or service not known")
        severity, detail = tls_expiry.check_one(SITE, now=FIXED_NOW)
        self.assertEqual(severity, CRITICAL)
        self.assertIn("unreachable", detail)

    def test_check_maps_targets_to_result_dicts(self):
        self.fetch.return_value = "Mar 01 12:00:00 2027 GMT"
        results = tls_expiry.check([SITE])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "GitHub TLS")
        self.assertEqual(results[0]["severity"], OK)


if __name__ == "__main__":
    unittest.main()
