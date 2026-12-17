"""TLS certificate expiry probe (OW-9).

Connects to each host/port in the "tls" section of targets.json over TLS and
grades the server certificate's expiration date:

    CRITICAL  the certificate is expired, fails verification, or cannot connect
    WARN      the certificate expires within warn_days (default 14 days)
    OK        the certificate is valid with more than warn_days remaining
"""
from datetime import datetime, timezone
import socket
import ssl

from outagewatch.severity import CRITICAL, OK, WARN

ID = "tls"
TITLE = "TLS certificate expiry"
OWNER = "Shane"

TIMEOUT_S = 10
DEFAULT_WARN_DAYS = 14
CERT_DATE_FMT = "%b %d %H:%M:%S %Y %Z"


def parse_not_after(not_after):
    """Parse an OpenSSL notAfter timestamp string into a UTC datetime."""
    dt = datetime.strptime(not_after, CERT_DATE_FMT)
    return dt.replace(tzinfo=timezone.utc)


def classify(days_left, warn_days=DEFAULT_WARN_DAYS):
    """Map remaining certificate validity in days to a severity."""
    if days_left <= 0:
        return CRITICAL
    if days_left <= warn_days:
        return WARN
    return OK


def fetch_not_after(host, port=443, timeout=TIMEOUT_S):
    """Perform a TLS handshake and return the peer certificate notAfter string."""
    context = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with context.wrap_socket(sock, server_hostname=host) as tls_sock:
            cert = tls_sock.getpeercert()
    if not cert or "notAfter" not in cert:
        raise ssl.SSLError("Peer certificate missing notAfter field")
    return cert["notAfter"]


def check_one(target, timeout=TIMEOUT_S, now=None):
    """Return (severity, detail) for one target from targets.json."""
    host = target["host"]
    port = target.get("port", 443)
    warn_days = target.get("warn_days", DEFAULT_WARN_DAYS)

    try:
        not_after_str = fetch_not_after(host, port=port, timeout=timeout)
    except socket.timeout:
        return CRITICAL, f"no answer within {timeout} s (timeout)"
    except ssl.SSLCertVerificationError as err:
        return CRITICAL, f"certificate invalid ({err.verify_message})"
    except ssl.SSLError as err:
        return CRITICAL, f"TLS error ({err.reason or type(err).__name__})"
    except OSError:
        return CRITICAL, "unreachable (connection failed)"

    try:
        expires_at = parse_not_after(not_after_str)
    except ValueError:
        return CRITICAL, f"unparseable notAfter timestamp ({not_after_str})"

    current_time = now or datetime.now(timezone.utc)
    days_left = (expires_at - current_time).days
    severity = classify(days_left, warn_days=warn_days)

    if days_left <= 0:
        return severity, f"certificate expired {abs(days_left)} d ago ({expires_at.date()})"
    detail = f"valid for {days_left} d (expires {expires_at.date()})"
    if severity == WARN:
        detail += f" (within {warn_days} d threshold)"
    return severity, detail


def check(targets):
    """Engine entry point: one result per target, with the target's own name."""
    results = []
    for target in targets:
        severity, detail = check_one(target)
        results.append({"name": target["name"], "severity": severity, "detail": detail})
    return results
