"""Find the probes, give each one its targets and collect the results (OW-5).

run() returns {"results": [...], "errors": [...]}. A probe that breaks goes in errors: it is
never reported as OK, and never as an outage, because nothing was measured.
"""
import copy
import importlib
import pkgutil

from outagewatch import probes
from outagewatch.severity import LABELS

TEXT_FIELDS = ("ID", "TITLE", "OWNER")


class ProbeError(Exception):
    """Raised when a probe doesn't follow the rules in outagewatch/probes/__init__.py."""


def discover(package=probes):
    """Import every module in the package. Return (probe modules, errors)."""
    found, errors = [], []
    for info in sorted(pkgutil.iter_modules(package.__path__), key=lambda item: item.name):
        try:
            module = importlib.import_module(f"{package.__name__}.{info.name}")
            if _is_probe(module):
                found.append(module)
        except Exception as err:  # one broken probe must not stop the others
            errors.append(_error(info.name, err))
    return found, errors


def run(targets, package=probes):
    """Run every probe on its own targets. Return {"results": [...], "errors": [...]}."""
    found, errors = discover(package)
    results, owners = [], {}
    for probe in found:
        module = _module_name(probe)
        try:
            if probe.ID in owners:
                raise ProbeError(f'ID "{probe.ID}" is already used by {owners[probe.ID]}')
            if probe.ID not in targets:
                raise ProbeError(f'ID "{probe.ID}" is not a section in targets.json')
            owners[probe.ID] = module
            expected = targets[probe.ID]
            if not expected:
                continue
            # a copy, so a probe can't change the names its results are checked against
            readings = _checked(probe.check(copy.deepcopy(expected)), expected)
        except Exception as err:  # one broken probe must not stop the others
            errors.append(_error(module, err))
            continue
        for reading in readings:
            results.append({
                "probe": probe.ID,
                "module": module,
                "title": probe.TITLE,
                "owner": probe.OWNER,
                **reading,
            })
    return {"results": results, "errors": errors}


def _is_probe(module):
    """True for a probe, False for a helper; ProbeError if a probe is half-written."""
    present = [name for name in (*TEXT_FIELDS, "check") if hasattr(module, name)]
    if not present:
        return False
    missing = [name for name in (*TEXT_FIELDS, "check") if name not in present]
    if missing:
        raise ProbeError(f"missing {', '.join(missing)}")
    for name in TEXT_FIELDS:
        value = getattr(module, name)
        if not isinstance(value, str) or not value.strip():
            raise ProbeError(f"{name} must be non-empty text")
    if not callable(module.check):
        raise ProbeError("check must be a function")
    return True


def _checked(readings, expected):
    """Return one clean reading per target, in targets.json order, or raise ProbeError."""
    if not isinstance(readings, list):
        raise ProbeError("check() must return a list")
    names = [target["name"] for target in expected]
    by_name = {}
    for reading in readings:
        if not isinstance(reading, dict):
            raise ProbeError("each result must be a dict")
        name, severity, detail = (reading.get(key) for key in ("name", "severity", "detail"))
        if name not in names:
            raise ProbeError(f"result for unknown target {name!r}")
        if name in by_name:
            raise ProbeError(f'more than one result for "{name}"')
        # type() rather than isinstance(): True and False also count as ints in Python
        if type(severity) is not int or severity not in LABELS:
            raise ProbeError(f'"{name}": severity must be 0, 1 or 2, not {severity!r}')
        if not isinstance(detail, str) or not detail.strip():
            raise ProbeError(f'"{name}": detail must be non-empty text')
        by_name[name] = {"name": name, "severity": severity, "detail": detail}
    missing = [name for name in names if name not in by_name]
    if missing:
        raise ProbeError(f"no result for {', '.join(missing)}")
    return [by_name[name] for name in names]


def _module_name(module):
    return module.__name__.rpartition(".")[2]


def _error(module, err):
    return {"module": module, "error": f"{type(err).__name__}: {err}"}
