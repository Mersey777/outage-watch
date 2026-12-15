"""Load and validate targets.json (OW-17).

targets.json holds one list per probe, so each probe reads only its own key:

    {
      "vendors": [{"name": "GitHub", "url": "https://.../api/v2/summary.json"}],
      "http":    [{"name": "Course site", "url": "https://example.org", "warn_ms": 1500}],
      "tls":     [{"name": "GitHub TLS", "host": "github.com", "port": 443}]
    }

load_targets() returns that dict with defaults filled in, or raises TargetsError with a
message that names the bad entry, e.g. 'http[0] "Course site": url must start with https://'.
"""
import json
import re
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "targets.json"
DEFAULT_WARN_MS = 1500  # briefing, Section 4: HTTP slower than 1,500 ms is WARN
DEFAULT_TLS_PORT = 443
HOSTNAME = re.compile(r"^[A-Za-z0-9.-]+$")


class TargetsError(Exception):
    """Raised when targets.json is missing or has a bad entry."""


def load_targets(path=DEFAULT_PATH):
    """Read targets.json and return the validated dict."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise TargetsError(f"{path.name} not found at {path}") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise TargetsError(f"{path.name} is not valid JSON: {err}") from None
    return validate(data)


def validate(data):
    """Check every section and entry; return a copy with defaults filled in."""
    if not isinstance(data, dict):
        raise TargetsError("targets.json must be a JSON object with vendors, http and tls")
    unknown = set(data) - set(SECTIONS)
    if unknown:
        raise TargetsError(f'unknown section "{sorted(unknown)[0]}" (expected vendors, http, tls)')

    result, seen_names = {}, set()
    for section, check_entry in SECTIONS.items():
        if section not in data:
            raise TargetsError(f'section "{section}" is missing (use [] if it is empty)')
        entries = data[section]
        if not isinstance(entries, list):
            raise TargetsError(f'section "{section}" must be a list')
        result[section] = []
        for index, entry in enumerate(entries):
            where = f"{section}[{index}]"
            name = _check_name(entry, where)
            where = f'{where} "{name}"'
            if name in seen_names:
                raise TargetsError(f"{where}: duplicate name; names label dashboard rows")
            seen_names.add(name)
            result[section].append(check_entry(entry, where))
    return result


def _check_name(entry, where):
    if not isinstance(entry, dict):
        raise TargetsError(f"{where}: each entry must be an object")
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip():
        raise TargetsError(f"{where}: needs a non-empty name")
    return name


def _check_fields(entry, where, allowed):
    extra = set(entry) - set(allowed)
    if extra:
        raise TargetsError(f'{where}: unknown field "{sorted(extra)[0]}"')


def _check_https(entry, where):
    url = entry.get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise TargetsError(f"{where}: url must start with https://")
    return url


def _positive_int(value):
    # bool is a subclass of int in Python, so rule it out explicitly
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _vendor(entry, where):
    _check_fields(entry, where, ("name", "url"))
    return {"name": entry["name"], "url": _check_https(entry, where)}


def _http(entry, where):
    _check_fields(entry, where, ("name", "url", "warn_ms"))
    warn_ms = entry.get("warn_ms", DEFAULT_WARN_MS)
    if not _positive_int(warn_ms):
        raise TargetsError(f"{where}: warn_ms must be a whole number of milliseconds above 0")
    return {"name": entry["name"], "url": _check_https(entry, where), "warn_ms": warn_ms}


def _tls(entry, where):
    _check_fields(entry, where, ("name", "host", "port"))
    host = entry.get("host")
    if not isinstance(host, str) or not HOSTNAME.match(host):
        raise TargetsError(f"{where}: host must be a bare hostname like github.com")
    port = entry.get("port", DEFAULT_TLS_PORT)
    if not _positive_int(port) or port > 65535:
        raise TargetsError(f"{where}: port must be a whole number from 1 to 65535")
    return {"name": entry["name"], "host": host, "port": port}


SECTIONS = {"vendors": _vendor, "http": _http, "tls": _tls}
