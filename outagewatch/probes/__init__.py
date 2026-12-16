"""Probes live here, one module each. The engine finds them, so nothing is listed here.

A probe module defines:

    ID = "http"                 # its key in targets.json
    TITLE = "HTTP health and latency"
    OWNER = "Matthew"

    def check(targets):
        return [{"name": "GitHub API", "severity": 0, "detail": "HTTP 200 in 180 ms"}]

check() gets this probe's list from targets.json and returns one result per target, using
the same names. Severities are in outagewatch/severity.py.
"""
