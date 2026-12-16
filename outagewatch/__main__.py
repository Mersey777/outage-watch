"""Run every probe once: python -m outagewatch [--json] [--targets PATH]

Exit code 0 means the checks ran, even if they found an outage. Exit code 1 means a probe
broke or targets.json is invalid.
"""
import argparse
import json
import sys

from outagewatch.engine import run
from outagewatch.severity import LABELS
from outagewatch.targets import DEFAULT_PATH, TargetsError, load_targets


def format_report(report):
    """Return one line per target."""
    if not report["results"]:
        return "No readings: no working probe has a target."
    return "\n".join(
        f"{LABELS[item['severity']]:<8} {item['name']}: {item['detail']}"
        for item in report["results"]
    )


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m outagewatch")
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    parser.add_argument("--targets", default=DEFAULT_PATH, help="path to targets.json")
    args = parser.parse_args(argv)
    try:
        report = run(load_targets(args.targets))
    except TargetsError as err:
        print(err, file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2) if args.json else format_report(report))
    for item in report["errors"]:
        print(f"Probe {item['module']} failed: {item['error']}", file=sys.stderr)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
