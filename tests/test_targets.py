"""OW-17: targets.json loading and validation, offline."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

from outagewatch import targets
from outagewatch.targets import TargetsError

FIXTURES = Path(__file__).parent / "fixtures"
REPO_TARGETS = Path(__file__).parent.parent / "targets.json"

VALID = {
    "vendors": [{"name": "GitHub", "url": "https://www.githubstatus.com/api/v2/summary.json"}],
    "http": [{"name": "Course site", "url": "https://example.org", "warn_ms": 900}],
    "tls": [{"name": "GitHub TLS", "host": "github.com", "port": 8443}],
}


def valid():
    return copy.deepcopy(VALID)


class LoadTargetsTests(unittest.TestCase):
    def test_repo_targets_file_is_valid(self):
        data = targets.load_targets(REPO_TARGETS)
        self.assertEqual(set(data), {"vendors", "http", "tls"})
        self.assertTrue(data["vendors"], "targets.json should watch at least one vendor")

    def test_bad_entry_fixture_is_rejected_with_its_position_and_name(self):
        with self.assertRaises(TargetsError) as ctx:
            targets.load_targets(FIXTURES / "targets_bad_entry.json")
        message = str(ctx.exception)
        self.assertIn('http[0] "Course site"', message)
        self.assertIn("https://", message)

    def test_missing_file_gives_a_clear_message(self):
        with self.assertRaises(TargetsError) as ctx:
            targets.load_targets(FIXTURES / "no_such_targets.json")
        self.assertIn("not found", str(ctx.exception))

    def test_invalid_json_gives_a_clear_message(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "targets.json"
            path.write_text('{"vendors": [', encoding="utf-8")
            with self.assertRaises(TargetsError) as ctx:
                targets.load_targets(path)
        self.assertIn("not valid JSON", str(ctx.exception))

    def test_load_returns_validated_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "targets.json"
            path.write_text(json.dumps(VALID), encoding="utf-8")
            self.assertEqual(targets.load_targets(path), VALID)


class ValidateTests(unittest.TestCase):
    def assertRejected(self, data, *fragments):
        with self.assertRaises(TargetsError) as ctx:
            targets.validate(data)
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))

    def test_valid_data_is_returned_unchanged(self):
        self.assertEqual(targets.validate(valid()), VALID)

    def test_defaults_are_filled_in(self):
        data = valid()
        del data["http"][0]["warn_ms"]
        del data["tls"][0]["port"]
        result = targets.validate(data)
        self.assertEqual(result["http"][0]["warn_ms"], 1500)
        self.assertEqual(result["tls"][0]["port"], 443)

    def test_empty_lists_are_allowed(self):
        self.assertEqual(
            targets.validate({"vendors": [], "http": [], "tls": []}),
            {"vendors": [], "http": [], "tls": []},
        )

    def test_top_level_must_be_an_object(self):
        self.assertRejected([], "object")

    def test_missing_section_is_rejected(self):
        data = valid()
        del data["tls"]
        self.assertRejected(data, '"tls"', "missing")

    def test_unknown_section_is_rejected(self):
        data = valid()
        data["vendor"] = []
        self.assertRejected(data, '"vendor"', "unknown")

    def test_section_must_be_a_list(self):
        data = valid()
        data["http"] = {"name": "Course site"}
        self.assertRejected(data, '"http"', "list")

    def test_entry_must_be_an_object(self):
        data = valid()
        data["vendors"].append("GitHub")
        self.assertRejected(data, "vendors[1]", "object")

    def test_entry_needs_a_name(self):
        data = valid()
        data["vendors"][0]["name"] = "  "
        self.assertRejected(data, "vendors[0]", "name")

    def test_names_are_unique_across_sections(self):
        data = valid()
        data["tls"][0]["name"] = "GitHub"
        self.assertRejected(data, 'tls[0] "GitHub"', "duplicate")

    def test_vendor_url_must_be_https(self):
        data = valid()
        data["vendors"][0]["url"] = "ftp://status.example.com"
        self.assertRejected(data, 'vendors[0] "GitHub"', "https://")

    def test_unknown_field_in_entry_is_rejected(self):
        data = valid()
        data["http"][0]["timeout"] = 5
        self.assertRejected(data, 'http[0] "Course site"', '"timeout"')

    def test_warn_ms_must_be_a_positive_whole_number(self):
        for bad in (0, -5, 1.5, "1500", True):
            data = valid()
            data["http"][0]["warn_ms"] = bad
            with self.subTest(warn_ms=bad):
                self.assertRejected(data, 'http[0] "Course site"', "warn_ms")

    def test_tls_host_is_a_bare_hostname(self):
        for bad in ("https://github.com", "github.com/login", "", "git hub.com"):
            data = valid()
            data["tls"][0]["host"] = bad
            with self.subTest(host=bad):
                self.assertRejected(data, 'tls[0] "GitHub TLS"', "host")

    def test_tls_port_must_be_in_range(self):
        for bad in (0, 65536, "443", True):
            data = valid()
            data["tls"][0]["port"] = bad
            with self.subTest(port=bad):
                self.assertRejected(data, 'tls[0] "GitHub TLS"', "port")


if __name__ == "__main__":
    unittest.main()
