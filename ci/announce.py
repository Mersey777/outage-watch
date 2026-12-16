"""Post the Jenkins build result to Webex. Standard library only.

A DEPLOYED post names the author, the PR, the test count and the first reading of each probe
the commit changed. A BUILD FAILED post names the failing tests (OW-4, OW-10).

Authors come from team.json, which is keyed by the SHA-256 of the lowercase git email so that
this public repo doesn't list anyone's address. To get the key for your own email:

    python -c "import hashlib; print(hashlib.sha256(input().strip().lower().encode()).hexdigest())"
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

WEBEX_URL = "https://webexapis.com/v1/messages"
ROOT = Path(__file__).resolve().parent.parent
PR_NUMBER = re.compile(r"\s*\(#(\d+)\)$")  # GitHub ends a squash title with "(#32)"
PROBE_FILE = re.compile(r"^([AM])\toutagewatch/probes/(?!__init__\.py$)(\w+)\.py$")
SEVERITIES = {0: "OK", 1: "WARN", 2: "CRITICAL"}
MAX_LISTED = 5
MAX_TEXT = 200


def build_message(status, build_number, commit, branch="main", details=None):
    """Return the markdown posted to the Webex space. details comes from gather()."""
    short = (commit or "unknown")[:7]
    where = f"Outage Watch build #{build_number} · {branch} @ {short}"
    if status == "SUCCESS":
        head = f"**DEPLOYED** · {where}"
        body = _success_body(details) if details else (
            "All unit tests passed. The new version is live.")
    else:
        head = f"**BUILD FAILED** · {where}"
        body = _failure_body(details) if details else (
            "Tests or deploy failed. Nothing was deployed. Check Jenkins.")
    parts = [head, _credit(details) if details else "", body]
    return "\n\n".join(part for part in parts if part)


def _credit(details):
    author = f"**{clean(details['author'])}**" if details["author"] else ""
    if author and details["role"]:
        author += f" ({clean(details['role'])})"
    change = clean(details["title"])
    if details["pr"]:
        change = f"PR #{details['pr']}: {change}"
    return " · ".join(part for part in (author, change) if part)


def _success_body(details):
    tests = details["tests"]
    passed = f"{_count(tests['total'])} passed." if tests else "All unit tests passed."
    lines = [f"{passed} The new version is live."]
    readings = details["readings"]
    if readings:
        lines.append("")
    for item in readings[:MAX_LISTED]:
        label = "First reading" if item["new"] else "Updated reading"
        severity = SEVERITIES.get(item["severity"], "UNKNOWN")
        lines.append(f"- **{label}** · {clean(item['title'])} · {clean(item['name'])}: "
                     f"**{severity}**, {clean(item['detail'])}")
    lines += _more(readings)
    return "\n".join(lines)


def _failure_body(details):
    tests = details["tests"]
    lines = []
    if tests and tests["failed"]:
        failed = tests["failed"]
        lines.append(f"{_count(len(failed))} failed:")
        lines.append("")
        lines += [f"- `{_code(name)}`" for name in failed[:MAX_LISTED]]
        lines += _more(failed)
        lines.append("")
    elif tests and tests["total"]:
        lines.append(f"{_count(tests['total'])} passed, but another step failed.")
    else:
        lines.append("The build stopped before any test finished.")
    if details["deploy_started"]:
        lines.append("The deploy had already started, so check what is live. Check Jenkins.")
    else:
        lines.append("Nothing was deployed. Check Jenkins.")
    return "\n".join(lines)


def _count(number):
    return "1 test" if number == 1 else f"{number} tests"


def _more(items):
    return [f"- and {len(items) - MAX_LISTED} more"] if len(items) > MAX_LISTED else []


def clean(text):
    """Make outside text (PR titles, vendor pages) safe: no mentions, links or formatting."""
    text = re.sub(r"[<>`]", "", " ".join(str(text).split()))
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT - 3] + "..."
    return re.sub(r"([\\*_\[\]])", r"\\\1", text)


def _code(text):
    """Like clean(), for text inside backticks, where backslashes would be shown."""
    return re.sub(r"[<>`]", "", " ".join(str(text).split()))[:MAX_TEXT]


def gather(commit, root=ROOT):
    """Collect what the post needs. Anything missing is left out of the post."""
    commit = commit or "HEAD"
    reports = root / "reports"
    email, name, title = (_git(root, "show", "-s", "--format=%ae%n%an%n%s", commit)
                          .splitlines() + ["", "", ""])[:3]
    member = find_member(email, _read_json(root / "team.json"))
    pr = PR_NUMBER.search(title)
    return {
        "author": member.get("name", name),
        "role": member.get("role", ""),
        "pr": pr.group(1) if pr else "",
        "title": PR_NUMBER.sub("", title),
        "tests": read_tests(reports / "junit.xml"),
        "readings": read_readings(reports / "readings.json", changed_probes(commit, root)),
        "deploy_started": (reports / "deploy-started").exists(),
    }


def find_member(email, team):
    """Return the team.json entry for a git email, or {} for someone not listed."""
    key = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    return (team or {}).get(key, {})


def changed_probes(commit, root=ROOT):
    """Return {module name: True if the commit added it, False if it edited it}."""
    listing = _git(root, "diff-tree", "--no-commit-id", "--name-status", "-r", commit)
    matches = (PROBE_FILE.match(line) for line in listing.splitlines())
    return {match.group(2): match.group(1) == "A" for match in matches if match}


def read_tests(path):
    """Return {"total": n, "failed": [names]} from junit.xml, or None if it can't be read.

    This counts test cases. The file's own "tests" number also counts subtests, so it
    doesn't match the total Jenkins shows.
    """
    try:
        cases = list(ET.parse(path).getroot().iter("testcase"))
    except (OSError, ET.ParseError):
        return None
    failed = [
        ".".join(part for part in (case.get("classname"), case.get("name")) if part)
        for case in cases
        if case.find("failure") is not None or case.find("error") is not None
    ]
    return {"total": len(cases), "failed": failed}


def read_readings(path, changed):
    """Return the readings of the changed probes from the smoke run's JSON report."""
    report = _read_json(path) or {}
    return [
        {**item, "new": changed[item["module"]]}
        for item in report.get("results", [])
        if item["module"] in changed
    ]


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _git(root, *args):
    try:
        result = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.decode("utf-8", errors="replace")


def post(token, room_id, markdown, opener=urllib.request.urlopen):
    """Send one markdown message to a Webex room. Returns the HTTP status."""
    payload = json.dumps({"roomId": room_id, "markdown": markdown}).encode()
    request = urllib.request.Request(
        WEBEX_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with opener(request, timeout=10) as response:
        return response.status


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--status", choices=["SUCCESS", "FAILURE"], required=True)
    args = parser.parse_args(argv)
    commit = os.environ.get("GIT_COMMIT", "")
    try:
        details = gather(commit)
    except Exception as err:  # a missing detail must never stop the announcement
        print(f"Posting without details: {type(err).__name__}: {err}")
        details = None
    message = build_message(
        args.status,
        os.environ.get("BUILD_NUMBER", "?"),
        commit,
        os.environ.get("BRANCH_NAME", "main"),
        details,
    )
    token = os.environ.get("WEBEX_TOKEN")
    room_id = os.environ.get("WEBEX_ROOM_ID")
    if not token or not room_id:
        print("WEBEX_TOKEN or WEBEX_ROOM_ID not set; message not sent:")
        print(message)
        return 0
    post(token, room_id, message)
    print("Posted to Webex.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
