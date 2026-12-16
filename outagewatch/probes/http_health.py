"""HTTP health and latency probe (OW-7).

Sends one GET to each URL in the "http" section of targets.json and grades the answer:

    CRITICAL  the status is not 2xx or 3xx, or there is no answer (timeout, DNS, refused)
    WARN      the answer is healthy but slower than the target's warn_ms (default 1,500 ms)
    OK        a 2xx or 3xx answer within warn_ms

Redirects are not followed, so the probe measures the configured URL itself: a 301 or 302
means the server is up and answering.
"""
import requests

from outagewatch.severity import CRITICAL, OK, WARN

ID = "http"
TITLE = "HTTP health and latency"
OWNER = "Matthew"

TIMEOUT_S = 10  # seconds to wait for an answer before the target counts as down


def classify(status_code, elapsed_ms, warn_ms):
    """Map one answer to a severity. A bad status outranks slowness."""
    if not 200 <= status_code < 400:
        return CRITICAL
    if elapsed_ms > warn_ms:
        return WARN
    return OK


def check_one(target, timeout=TIMEOUT_S):
    """Return (severity, detail) for one target from targets.json."""
    try:
        response = requests.get(target["url"], timeout=timeout, allow_redirects=False)
    except requests.Timeout:
        return CRITICAL, f"no answer within {timeout} s (timeout)"
    except requests.ConnectionError:
        return CRITICAL, "unreachable (connection failed)"
    except requests.RequestException as err:
        return CRITICAL, f"request failed ({type(err).__name__})"

    # elapsed runs from sending the request until the response headers arrive
    elapsed_ms = round(response.elapsed.total_seconds() * 1000)
    severity = classify(response.status_code, elapsed_ms, target["warn_ms"])
    detail = f"HTTP {response.status_code} in {elapsed_ms} ms"
    if severity == WARN:
        detail += f" (slower than {target['warn_ms']} ms)"
    return severity, detail


def check(targets):
    """Engine entry point: one result per target, with the target's own name."""
    results = []
    for target in targets:
        severity, detail = check_one(target)
        results.append({"name": target["name"], "severity": severity, "detail": detail})
    return results
