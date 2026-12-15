"""Coloured shift dashboard, worst first (OW-8).

python -m outagewatch.dashboard [--targets PATH]   runs every probe now
python -m outagewatch.dashboard --report FILE      shows a saved --json report, marked FIXTURE

Exit code 1 means a probe broke or targets.json is invalid, as in python -m outagewatch.
"""
import argparse
import json
import sys

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from outagewatch.engine import run
from outagewatch.severity import CRITICAL, LABELS, OK, WARN
from outagewatch.targets import DEFAULT_PATH, TargetsError, load_targets

STYLES = {OK: "green", WARN: "yellow", CRITICAL: "bold red"}
COLUMNS = ("Status", "Target", "Probe", "Owner", "Detail")
TITLE = "Outage Watch: shift dashboard"


def sort_worst_first(results):
    """CRITICAL first, then WARN, then OK. Targets with the same severity keep their order."""
    return sorted(results, key=lambda item: item["severity"], reverse=True)


def make_row(item):
    """Return one target's cells and the colour of its severity."""
    severity = item["severity"]
    cells = (LABELS[severity], item["name"], item["title"], item["owner"], item["detail"])
    return cells, STYLES[severity]


def build_table(results, title):
    table = Table(*COLUMNS, title=title, title_style="bold")
    for item in sort_worst_first(results):
        cells, style = make_row(item)
        table.add_row(*cells, style=style)
    return table


def error_panel(errors):
    """A broken probe measured nothing, so it is listed apart: never OK, never an outage."""
    lines = "\n".join(f"{item['module']}: {item['error']}" for item in errors)
    return Panel(lines, title="Probe errors: no reading", style="red", expand=False)


def summary(report):
    severities = [item["severity"] for item in report["results"]]
    counts = [f"{severities.count(level)} {LABELS[level]}" for level in (CRITICAL, WARN, OK)]
    errors = len(report["errors"])
    return ", ".join(counts) + f", {errors} probe error" + ("" if errors == 1 else "s")


def render(report, console, fixture=False):
    title = f"{TITLE} (FIXTURE: saved report, not live)" if fixture else TITLE
    if report["results"]:
        console.print(build_table(report["results"], title))
    else:
        console.print(f"{title}\nNo readings: no working probe has a target.", style="bold")
    if report["errors"]:
        console.print(error_panel(report["errors"]))
    console.print(summary(report))


def make_console(**options):
    """Plain text in, plain text out: no markup in probe details, no extra highlighting."""
    return Console(markup=False, highlight=False, **options)


def load_report(args):
    if args.report:
        with open(args.report, encoding="utf-8") as file:
            return json.load(file)
    return run(load_targets(args.targets))


def main(argv=None, console=None):
    parser = argparse.ArgumentParser(prog="python -m outagewatch.dashboard")
    parser.add_argument("--targets", default=DEFAULT_PATH, help="path to targets.json")
    parser.add_argument("--report", help="show a saved --json report instead (marked FIXTURE)")
    args = parser.parse_args(argv)
    try:
        report = load_report(args)
    except TargetsError as err:
        print(err, file=sys.stderr)
        return 1
    render(report, console or make_console(), fixture=bool(args.report))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
