"""OW-5: probe discovery, the check() rules and the command line, offline."""
import contextlib
import importlib
import io
import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from outagewatch import __main__ as cli
from outagewatch import engine

FIXTURES = Path(__file__).parent / "fixtures"
TARGETS = {
    "vendors": [{"name": "GitHub", "url": "https://a.example"}],
    "http": [
        {"name": "Site A", "url": "https://b.example", "warn_ms": 1500},
        {"name": "Site B", "url": "https://c.example", "warn_ms": 1500},
    ],
    "tls": [],
}
HEADER = 'ID = "{id}"\nTITLE = "Title of {id}"\nOWNER = "Asher"\n'
GOOD_CHECK = (
    "def check(targets):\n"
    '    return [{"name": t["name"], "severity": 0, "detail": "fine"} for t in targets]\n'
)
_package_numbers = itertools.count()


def probe(probe_id, check=GOOD_CHECK):
    return HEADER.format(id=probe_id) + check


def returning(value):
    return f"def check(targets):\n    return {value!r}\n"


class EngineTests(unittest.TestCase):
    def make_package(self, **modules):
        """Write the modules to a temporary package (each one is a fixture probe)."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        name = f"fixture_probes_{next(_package_numbers)}"
        package = Path(folder.name) / name
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        for module, source in modules.items():
            (package / f"{module}.py").write_text(source, encoding="utf-8")
        sys.path.insert(0, folder.name)
        self.addCleanup(sys.path.remove, folder.name)
        importlib.invalidate_caches()
        return importlib.import_module(name)

    def run_probes(self, **modules):
        return engine.run(TARGETS, self.make_package(**modules))

    def assertProbeFails(self, source, *fragments):
        """The probe is an error with no results, and the healthy probe still runs."""
        report = self.run_probes(broken=source, healthy=probe("vendors"))
        self.assertEqual([item["module"] for item in report["errors"]], ["broken"])
        for fragment in fragments:
            self.assertIn(fragment, report["errors"][0]["error"])
        self.assertEqual([item["name"] for item in report["results"]], ["GitHub"])

    def test_every_probe_is_found_without_being_listed(self):
        report = self.run_probes(one=probe("vendors"), two=probe("http"))
        self.assertEqual(report["errors"], [])
        self.assertEqual(
            [(item["module"], item["name"]) for item in report["results"]],
            [("one", "GitHub"), ("two", "Site A"), ("two", "Site B")],
        )

    def test_result_has_the_probe_details_and_the_reading(self):
        report = self.run_probes(one=probe("vendors"))
        self.assertEqual(report["results"], [{
            "probe": "vendors", "module": "one", "title": "Title of vendors",
            "owner": "Asher", "name": "GitHub", "severity": 0, "detail": "fine",
        }])

    def test_each_severity_is_kept_and_results_follow_targets_order(self):
        readings = [
            {"name": "Site B", "severity": 2, "detail": "down"},
            {"name": "Site A", "severity": 1, "detail": "slow"},
        ]
        report = self.run_probes(one=probe("http", returning(readings)))
        self.assertEqual(
            [(item["name"], item["severity"]) for item in report["results"]],
            [("Site A", 1), ("Site B", 2)],
        )

    def test_helper_module_is_skipped(self):
        report = self.run_probes(helper="LIMIT = 5\n", one=probe("vendors"))
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["results"]), 1)

    def test_empty_section_is_not_checked(self):
        report = self.run_probes(one=probe("tls", "def check(targets):\n    1 / 0\n"))
        self.assertEqual(report, {"results": [], "errors": []})

    def test_probe_cannot_change_the_shared_targets(self):
        check = 'def check(targets):\n    targets[0]["name"] = "changed"\n    return []\n'
        self.assertProbeFails(probe("http", check), "no result for Site A, Site B")
        self.assertEqual(TARGETS["http"][0]["name"], "Site A")

    def test_half_written_probe_is_an_error_not_skipped(self):
        self.assertProbeFails('ID = "http"\n' + GOOD_CHECK, "missing TITLE, OWNER")

    def test_probe_fields_must_be_text_and_check_must_be_a_function(self):
        self.assertProbeFails(probe("http") + "ID = []\n", "ID must be")
        self.assertProbeFails(probe("http") + 'OWNER = " "\n', "OWNER must be")
        self.assertProbeFails(probe("http") + "check = 5\n", "check must be a function")

    def test_probe_that_cannot_be_imported(self):
        self.assertProbeFails("import no_such_module_for_this_test\n", "ModuleNotFoundError")
        self.assertProbeFails("def check(:\n", "SyntaxError")

    def test_probe_that_crashes(self):
        self.assertProbeFails(
            probe("http", 'def check(targets):\n    raise ValueError("boom")\n'),
            "ValueError: boom",
        )

    def test_unknown_id(self):
        self.assertProbeFails(probe("dns"), '"dns"', "targets.json")

    def test_duplicate_id_keeps_the_first_probe(self):
        report = self.run_probes(a_first=probe("vendors"), b_second=probe("vendors"))
        self.assertEqual([item["module"] for item in report["results"]], ["a_first"])
        self.assertEqual(report["errors"][0]["module"], "b_second")
        self.assertIn("already used by a_first", report["errors"][0]["error"])

    def test_bad_results_are_rejected(self):
        site_a = {"name": "Site A", "severity": 0, "detail": "fine"}
        site_b = {"name": "Site B", "severity": 0, "detail": "fine"}
        cases = {
            "must return a list": None,
            "must be a dict": ["Site A"],
            "unknown target": [site_a, site_b, {**site_a, "name": "Other"}],
            "more than one result": [site_a, site_a],
            "no result for Site B": [site_a],
            "not 3": [{**site_a, "severity": 3}, site_b],
            "not True": [{**site_a, "severity": True}, site_b],
            "not '0'": [{**site_a, "severity": "0"}, site_b],
            "detail must be": [{**site_a, "detail": " "}, site_b],
        }
        for message, readings in cases.items():
            with self.subTest(message):
                self.assertProbeFails(probe("http", returning(readings)), message)

    def test_every_probe_in_the_repo_follows_the_rules(self):
        self.assertEqual(engine.discover()[1], [])


class CommandLineTests(unittest.TestCase):
    RESULT = {
        "probe": "vendors", "module": "one", "title": "Vendor status", "owner": "Asher",
        "name": "GitHub", "severity": 2, "detail": "Major outage",
    }

    def call(self, report, *args):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "run", return_value=report), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_an_outage_is_a_successful_run(self):
        code, out, err = self.call({"results": [self.RESULT], "errors": []})
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "CRITICAL GitHub: Major outage\n")

    def test_no_probes_is_a_successful_run(self):
        code, out, _ = self.call({"results": [], "errors": []})
        self.assertEqual(code, 0)
        self.assertIn("No readings", out)

    def test_a_broken_probe_returns_1_and_keeps_the_json_valid(self):
        report = {"results": [self.RESULT], "errors": [{"module": "two", "error": "boom"}]}
        code, out, err = self.call(report, "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), report)
        self.assertIn("Probe two failed: boom", err)

    def test_a_bad_targets_file_returns_1(self):
        bad = str(FIXTURES / "targets_bad_entry.json")
        code, out, err = self.call({}, "--targets", bad)
        self.assertEqual((code, out), (1, ""))
        self.assertIn('http[0] "Course site"', err)


if __name__ == "__main__":
    unittest.main()
