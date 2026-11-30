"""Vendor status probe: reads each vendor's Statuspage summary.json (OW-6)."""
import requests

from outagewatch.severity import CRITICAL, OK, WARN

ID = "vendors"
TITLE = "Vendor status"
OWNER = "Asher"

TIMEOUT = 5  # seconds
MAX_LISTED = 5  # big vendors have hundreds of components; keep the Webex post short

INDICATORS = {
    "none": OK,
    "minor": WARN,
    "maintenance": WARN,
    "major": CRITICAL,
    "critical": CRITICAL,
}
COMPONENT_STATUSES = {
    "operational": OK,
    "degraded_performance": WARN,
    "under_maintenance": WARN,
    "partial_outage": CRITICAL,
    "major_outage": CRITICAL,
}


class StatusPageError(Exception):
    """Raised when a status page can't be read."""


def check(targets):
    """Return one result per vendor. One unreadable page doesn't stop the others."""
    return [_check_vendor(target) for target in targets]


def _check_vendor(target):
    try:
        severity, detail = assess(fetch(target["url"]))
    except StatusPageError as err:
        # WARN, not CRITICAL: failing to read the page doesn't prove the vendor is down
        severity, detail = WARN, f"Status unknown: {err}"
    return {"name": target["name"], "severity": severity, "detail": detail}


def fetch(url):
    """Return the parsed summary.json, or raise StatusPageError with a clear message."""
    try:
        response = requests.get(url, timeout=TIMEOUT)
    except requests.Timeout:
        raise StatusPageError(f"status page timed out after {TIMEOUT} s") from None
    except requests.RequestException as err:
        raise StatusPageError(f"status page unreachable ({type(err).__name__})") from None
    if response.status_code != 200:
        raise StatusPageError(f"status page returned HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise StatusPageError("status page did not return JSON") from None


def assess(data):
    """Return (severity, detail) for a summary.json dict: the worst of its parts."""
    try:
        indicator = data["status"]["indicator"]
        description = data["status"]["description"]
        # A group repeats the status of the components inside it, so skip it.
        components = [
            (item["name"], item["status"])
            for item in data["components"]
            if not item.get("group")
        ]
        # An unknown value is WARN: never report something we don't recognise as OK.
        severity = INDICATORS.get(indicator, WARN)
        affected = []
        for name, status in components:
            level = COMPONENT_STATUSES.get(status, WARN)
            severity = max(severity, level)
            if level != OK:
                affected.append((level, f"{name}: {status}"))
    except (KeyError, TypeError, AttributeError):
        raise StatusPageError("status page is not in Statuspage format") from None

    affected.sort(key=lambda item: item[0], reverse=True)
    parts = [str(description or f"indicator {indicator}")]
    parts += [text for _, text in affected[:MAX_LISTED]]
    if len(affected) > MAX_LISTED:
        parts.append(f"and {len(affected) - MAX_LISTED} more")
    return severity, "; ".join(parts)
