"""OW-10: the author, PR, test count, readings and failing tests in the Webex post."""
import contextlib
import hashlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ci import announce

REPO = Path(__file__).parent.parent
EMAIL = "Dev@Example.com"
TEAM = {
    hashlib.sha256(b"dev@example.com").hexdigest(): {
        "name": "Sample Member", "role": "QA/Testing Engineer"},
}
JUNIT_PASS = (
    '<testsuites><testsuite tests="9">'
    '<testcase classname="tests.test_a.A" name="test_one"/>'
    '<testcase classname="tests.test_a.A" name="test_two"/>'
    "</testsuite></testsuites>"
)
JUNIT_FAIL = (
    '<testsuites><testsuite tests="9">'
    '<testcase classname="tests.test_a.A" name="test_ok"/>'
    '<testcase classname="tests.test_a.A" name="test_bad"><failure/><failure/></testcase>'
    '<testcase classname="" name="tests.test_b"><error/></testcase>'
    "</testsuite></testsuites>"
)


def details(**changes):
    return {
        "author": "Shane Cruz", "role": "QA/Testing Engineer", "pr": "40",
        "title": "Add the TLS probe (OW-9)", "tests": {"total": 70, "failed": []},
        "readings": [], "deploy_started": False, **changes,
    }


def reading(**changes):
    return {
        "module": "tls_expiry", "title": "TLS certificate expiry",
        "name": "expired.badssl.com", "severity": 2, "detail": "certificate expired",
        "new": True, **changes,
    }


def message(status, **changes):
    return announce.build_message(status, "9", "4f9c2e1abc", details=details(**changes))


class MessageTests(unittest.TestCase):
    def test_deployed_post_has_author_pr_count_and_first_reading(self):
        self.assertEqual(
            message("SUCCESS", readings=[reading()]),
            "**DEPLOYED** · Outage Watch build #9 · main @ 4f9c2e1\n\n"
            "**Shane Cruz** (QA/Testing Engineer) · PR #40: Add the TLS probe (OW-9)\n\n"
            "70 tests passed. The new version is live.\n\n"
            "- **First reading** · TLS certificate expiry · expired.badssl.com: "
            "**CRITICAL**, certificate expired",
        )

    def test_an_edited_probe_is_not_called_a_first_reading(self):
        text = message("SUCCESS", readings=[reading(new=False)])
        self.assertIn("Updated reading", text)
        self.assertNotIn("First reading", text)

    def test_failed_post_names_each_failing_test(self):
        tests = {"total": 70, "failed": ["tests.test_a.A.test_bad"]}
        text = message("FAILURE", tests=tests, readings=[reading()])
        self.assertIn("1 test failed:", text)
        self.assertIn("- `tests.test_a.A.test_bad`", text)
        self.assertIn("**Shane Cruz**", text)
        self.assertIn("Nothing was deployed", text)
        self.assertNotIn("reading", text.lower())

    def test_failed_post_without_a_failing_test_says_what_is_known(self):
        self.assertIn("before any test finished", message("FAILURE", tests=None))
        self.assertIn("70 tests passed, but another step failed", message("FAILURE"))

    def test_failure_after_the_deploy_started_does_not_claim_nothing_changed(self):
        text = message("FAILURE", deploy_started=True)
        self.assertNotIn("Nothing was deployed", text)
        self.assertIn("check what is live", text)

    def test_missing_details_are_left_out(self):
        text = message("SUCCESS", author="", role="", pr="", title="Direct change", tests=None)
        self.assertIn("\n\nDirect change\n\nAll unit tests passed.", text)
        self.assertNotIn("PR #", text)

    def test_long_lists_are_cut(self):
        many = [f"tests.test_a.A.test_{n}" for n in range(7)]
        text = message("FAILURE", tests={"total": 7, "failed": many})
        self.assertIn("7 tests failed:", text)
        self.assertNotIn("test_5", text)
        self.assertIn("- and 2 more", text)
        self.assertIn("- and 1 more", message("SUCCESS", readings=[reading()] * 6))

    def test_outside_text_cannot_mention_people_or_add_formatting(self):
        text = message(
            "SUCCESS",
            title="Hi <@all> **bold** [link](https://x.example)\n# heading",
            readings=[reading(detail="`x` <@personEmail:a@b.example> partial_outage")],
        )
        self.assertNotIn("<", text)
        self.assertNotIn("`", text)
        self.assertNotIn("\n#", text)
        self.assertIn(r"\*\*bold\*\* \[link\]", text)
        self.assertIn(r"partial\_outage", text)
        failed = {"total": 1, "failed": ["test[`<@all>`]"]}
        self.assertIn("- `test[@all]`", message("FAILURE", tests=failed))

    def test_long_text_is_cut(self):
        self.assertEqual(len(announce.clean("a" * 500)), announce.MAX_TEXT)


class GatherTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(
            ["git", "-c", "user.name=Git Name", "-c", f"user.email={EMAIL}",
             "-c", "commit.gpgsign=false", *args],
            cwd=self.root, check=True, capture_output=True)

    def write(self, path, text):
        path = self.root / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, title, **files):
        for module, text in files.items():
            self.write(f"outagewatch/probes/{module}.py", text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", title)

    def test_everything_is_collected_for_a_squash_commit(self):
        self.commit("First", http_health="old", unchanged="same", removed="x")
        (self.root / "outagewatch/probes/removed.py").unlink()
        self.commit("Add TLS probe (OW-9) (#40)",
                    tls_expiry="new", http_health="edited", __init__="docs")
        items = [reading(module=name, new=None)
                 for name in ("tls_expiry", "http_health", "unchanged")]
        self.write("reports/readings.json", json.dumps({"results": items, "errors": []}))
        self.write("reports/junit.xml", JUNIT_PASS)
        self.write("reports/deploy-started", "")
        self.write("team.json", json.dumps(TEAM))

        result = announce.gather("", self.root)
        self.assertEqual(result["author"], "Sample Member")
        self.assertEqual(result["role"], "QA/Testing Engineer")
        self.assertEqual(result["pr"], "40")
        self.assertEqual(result["title"], "Add TLS probe (OW-9)")
        self.assertEqual(result["tests"], {"total": 2, "failed": []})
        self.assertTrue(result["deploy_started"])
        self.assertEqual(
            [(item["module"], item["new"]) for item in result["readings"]],
            [("tls_expiry", True), ("http_health", False)],
        )

    def test_unknown_author_keeps_the_git_name_and_nothing_else_is_needed(self):
        self.commit("Mention (#12) in the middle")
        result = announce.gather("", self.root)
        self.assertEqual(result["author"], "Git Name")
        self.assertEqual((result["role"], result["pr"]), ("", ""))
        self.assertEqual(result["title"], "Mention (#12) in the middle")
        self.assertIsNone(result["tests"])
        self.assertEqual(result["readings"], [])
        self.assertFalse(result["deploy_started"])

    def test_unknown_commit_and_broken_reports_do_not_crash(self):
        for name in ("reports/junit.xml", "reports/readings.json", "team.json"):
            self.write(name, "{broken")
        result = announce.gather("0" * 40, self.root)
        self.assertEqual((result["author"], result["title"]), ("", ""))
        self.assertIsNone(result["tests"])

    def test_test_cases_are_counted_once_and_failures_are_named(self):
        self.write("junit.xml", JUNIT_FAIL)
        self.assertEqual(announce.read_tests(self.root / "junit.xml"), {
            "total": 3, "failed": ["tests.test_a.A.test_bad", "tests.test_b"]})

    def test_post_is_still_sent_when_the_details_fail(self):
        env = {"WEBEX_TOKEN": "t", "WEBEX_ROOM_ID": "r", "BUILD_NUMBER": "7"}
        with mock.patch.dict("os.environ", env, clear=True), \
                mock.patch.object(announce, "gather", side_effect=KeyError("module")), \
                mock.patch.object(announce, "post") as post, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(announce.main(["--status", "SUCCESS"]), 0)
        self.assertIn("**DEPLOYED**", post.call_args[0][2])

    def test_team_file_lists_all_four_members_without_emails(self):
        text = (REPO / "team.json").read_text(encoding="utf-8")
        self.assertNotIn("@", text)
        team = json.loads(text)
        self.assertEqual(
            {member["name"] for member in team.values()},
            {"Asher Sta. Ana", "Chylle Frias", "Matthew Magtoto", "Shane Cruz"},
        )
        for key, member in team.items():
            self.assertRegex(key, r"^[0-9a-f]{64}$")
            self.assertTrue(member["role"])


if __name__ == "__main__":
    unittest.main()
