"""OW-8: the coloured shift dashboard, worst first, offline."""
import contextlib
import io
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from outagewatch import dashboard
from outagewatch.targets import TargetsError

FIXTURE = Path(__file__).parent / "fixtures" / "dashboard_report.json"


def reading(name, severity, detail="fine"):
    return {
        "probe": "http", "module": "http_health", "title": "HTTP health", "owner": "Matthew",
        "name": name, "severity": severity, "detail": detail,
    }


def show(report, fixture=False):
    """Render the report into plain text, the way it would look on screen without colour."""
    console = dashboard.make_console(file=io.StringIO(), width=120)
    dashboard.render(report, console, fixture=fixture)
    return console.file.getvalue()


class SortingAndColourTests(unittest.TestCase):
    def test_worst_first_and_ties_keep_the_engine_order(self):
        results = [reading("A", 0), reading("B", 2), reading("C", 1), reading("D", 2)]
        names = [item["name"] for item in dashboard.sort_worst_first(results)]
        self.assertEqual(names, ["B", "D", "C", "A"])

    def test_each_severity_has_its_label_and_colour(self):
        expected = {0: ("OK", "green"), 1: ("WARN", "yellow"), 2: ("CRITICAL", "bold red")}
        for severity, (label, colour) in expected.items():
            with self.subTest(severity=severity):
                cells, style = dashboard.make_row(reading("Site", severity))
                self.assertEqual((cells[0], style), (label, colour))


class RenderTests(unittest.TestCase):
    def test_one_row_per_target_worst_first(self):
        report = {"results": [reading("A", 0), reading("B", 2), reading("C", 1)], "errors": []}
        rows = [line for line in show(report).splitlines() if "fine" in line]
        self.assertEqual(len(rows), 3)
        self.assertEqual([row.split()[1] for row in rows], ["CRITICAL", "WARN", "OK"])
        self.assertEqual([row.split()[3] for row in rows], ["B", "C", "A"])

    def test_probe_errors_show_in_their_own_box_never_as_ok(self):
        report = {"results": [], "errors": [{"module": "tls_expiry", "error": "OSError: down"}]}
        out = show(report)
        self.assertIn("Probe errors: no reading", out)
        self.assertIn("tls_expiry: OSError: down", out)
        self.assertNotIn(" OK ", out)
        self.assertIn("0 CRITICAL, 0 WARN, 0 OK, 1 probe error", out)

    def test_no_readings_says_so(self):
        out = show({"results": [], "errors": []})
        self.assertIn("No readings: no working probe has a target.", out)

    def test_square_brackets_in_a_detail_are_shown_as_text(self):
        out = show({"results": [reading("A", 1, "[degraded] slow")], "errors": []})
        self.assertIn("[degraded] slow", out)

    def test_only_a_saved_report_is_marked_fixture(self):
        report = {"results": [reading("A", 0)], "errors": []}
        self.assertIn("FIXTURE", show(report, fixture=True))
        self.assertNotIn("FIXTURE", show(report))

    def test_a_live_title_says_when_it_was_checked_in_manila_time(self):
        when = datetime(2026, 12, 16, 19, 42, 5, tzinfo=dashboard.MANILA)
        self.assertEqual(
            dashboard.make_title(checked_at=when),
            "Outage Watch: shift dashboard, checked 2026-12-16 19:42:05 Manila time",
        )

    def test_a_short_table_keeps_its_title_on_one_line(self):
        when = datetime(2026, 12, 16, 19, 42, 5, tzinfo=dashboard.MANILA)
        console = dashboard.make_console(file=io.StringIO(), width=120)
        dashboard.render({"results": [reading("A", 0)], "errors": []}, console, checked_at=when)
        self.assertIn(dashboard.make_title(checked_at=when), console.file.getvalue())

    def test_a_fixture_title_never_shows_a_time(self):
        when = datetime(2026, 12, 16, 19, 42, 5, tzinfo=dashboard.MANILA)
        title = dashboard.make_title(fixture=True, checked_at=when)
        self.assertIn("FIXTURE", title)
        self.assertNotIn("checked", title)


class CommandLineTests(unittest.TestCase):
    def call(self, *args, report=None, targets_error=None):
        console = dashboard.make_console(file=io.StringIO(), width=120)
        err = io.StringIO()
        with mock.patch.object(dashboard, "run", return_value=report) as run, \
                mock.patch.object(dashboard, "load_targets", side_effect=targets_error), \
                contextlib.redirect_stderr(err):
            code = dashboard.main(list(args), console)
        return code, console.file.getvalue(), err.getvalue(), run

    def test_a_live_run_with_an_outage_exits_0(self):
        code, out, _, run = self.call(report={"results": [reading("A", 2)], "errors": []})
        self.assertEqual(code, 0)
        self.assertTrue(run.called)
        self.assertIn("CRITICAL", out)
        self.assertNotIn("FIXTURE", out)
        self.assertIn("Manila time", out)

    def test_a_broken_probe_exits_1(self):
        report = {"results": [], "errors": [{"module": "x", "error": "ValueError: bad"}]}
        code, out, _, _ = self.call(report=report)
        self.assertEqual(code, 1)
        self.assertIn("x: ValueError: bad", out)

    def test_invalid_targets_exits_1_with_the_reason(self):
        problem = TargetsError('http[0] "Site": url must start with https://')
        code, _, err, run = self.call(targets_error=problem)
        self.assertEqual(code, 1)
        self.assertIn("url must start with https://", err)
        self.assertFalse(run.called)

    def test_a_saved_report_is_shown_as_a_fixture_without_running_probes(self):
        code, out, _, run = self.call("--report", str(FIXTURE))
        self.assertFalse(run.called)
        self.assertIn("FIXTURE", out)
        self.assertNotIn("Manila time", out)
        critical, warn, ok = (out.index(text) for text in ("Major", "2140 ms", "74 more"))
        self.assertTrue(critical < warn < ok)
        self.assertIn("dns_lookup", out)
        self.assertEqual(code, 1)
