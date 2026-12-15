"""Sanitize URLs before they are stored or returned to clients.

Client-supplied profile fields must never poison the shared UpdateRelease catalog
with phishing or javascript: links. Server-fetched vendor URLs are scheme-checked
only (https/http/ms-settings) so legitimate download CDNs keep working.
"""

from __future__ import annotations

from urllib.parse import urlparse

# Hosts permitted for client-reported fwupd details_url values.
FWUPD_HOSTS = frozenset({"fwupd.org", "www.fwupd.org", "cdn.fwupd.org"})

DEFAULT_FWUPD_DETAILS = "https://fwupd.org/lvfs/search"
DEFAULT_FWUPD_INSTALL = "https://fwupd.org/"

_MAX_LEN = 500


def _normalized_host(host: str | None) -> str | None:
    if not host:
        return None
    host = host.lower().rstrip(".")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return host or None


def sanitize_public_url(
    value: str | None,
    *,
    allowed_hosts: frozenset[str] | None = None,
    allow_http: bool = True,
    allow_ms_settings: bool = True,
    max_length: int = _MAX_LEN,
) -> str | None:
    """Return a safe absolute URL, or None if the value must not be stored/opened."""
    if not value or not isinstance(value, str):
        return None
    url = value.strip()
    if not url or len(url) > max_length:
        return None
    if allow_ms_settings and url == "ms-settings:windowsupdate":
        return url
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme == "https":
        pass
    elif scheme == "http" and allow_http:
        pass
    else:
        return None
    if parsed.username or parsed.password:
        return None
    host = _normalized_host(parsed.hostname)
    if host is None:
        return None
    if allowed_hosts is not None and host not in allowed_hosts:
        return None
    # Rebuild without fragment noise beyond what vendors send; keep path/query.
    return url


def trusted_fwupd_details_url(value: str | None) -> str:
    """Only fwupd.org hosts may come from the local scanner; otherwise use the LVFS search page."""
    return sanitize_public_url(value, allowed_hosts=FWUPD_HOSTS, allow_http=False) or DEFAULT_FWUPD_DETAILS


def sanitize_release_url(value: str | None) -> str | None:
    """Scheme/credential check for URLs written onto shared UpdateRelease rows."""
    return sanitize_public_url(value, allow_http=True, allow_ms_settings=True)
