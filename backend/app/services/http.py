"""Shared outbound HTTP client: identifying User-Agent, per-host rate limiting, retries."""

from __future__ import annotations

import logging
import threading
import time
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings

log = logging.getLogger(__name__)


class SourceUnavailable(Exception):
    """The source cannot be used (missing credentials, network disabled, blocked)."""


class RateLimited(Exception):
    def __init__(self, host: str, retry_after: float | None):
        super().__init__(f"rate limited by {host}" + (f" (retry after {retry_after:.0f}s)" if retry_after else ""))
        self.retry_after = retry_after


class HttpClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.settings = settings
        self._client = httpx.Client(
            timeout=settings.http_timeout_seconds,
            headers={"User-Agent": settings.http_user_agent},
            follow_redirects=True,
            transport=transport,
        )
        self._lock = threading.Lock()
        self._next_allowed: dict[str, float] = {}
        self._blocked_until: dict[str, float] = {}
        self._host_intervals: dict[str, float] = {}
        self.min_interval = settings.min_request_interval_seconds if transport is None else 0.0

    def set_host_interval(self, host: str, seconds: float) -> None:
        """Stricter spacing for hosts with tight published limits (e.g. GitHub search)."""
        if self.min_interval:
            self._host_intervals[host] = seconds

    def _throttle(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            if self._blocked_until.get(host, 0) > now:
                raise RateLimited(host, self._blocked_until[host] - now)
            wait = max(0.0, self._next_allowed.get(host, 0) - now)
            interval = self._host_intervals.get(host, self.min_interval)
            self._next_allowed[host] = max(now, self._next_allowed.get(host, 0)) + interval
        if wait:
            time.sleep(wait)

    def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        if not self.settings.network_enabled:
            raise SourceUnavailable("outbound network access is disabled (UG_NETWORK_ENABLED=false)")
        host = urlsplit(url).netloc
        last_exc: Exception | None = None
        for attempt in range(2):
            self._throttle(host)
            try:
                resp = self._client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                last_exc = exc
                log.warning("%s %s failed: %s", method, url, exc)
                time.sleep(1.0 * (attempt + 1) if self.min_interval else 0)
                continue
            if resp.status_code == 429:
                retry = resp.headers.get("Retry-After")
                retry_s = float(retry) if retry and retry.isdigit() else 60.0
                with self._lock:
                    self._blocked_until[host] = time.monotonic() + retry_s
                raise RateLimited(host, retry_s)
            if resp.status_code in (401, 403):
                raise SourceUnavailable(f"{host} denied access (HTTP {resp.status_code})")
            if resp.status_code >= 500 and attempt == 0:
                time.sleep(1.0 if self.min_interval else 0)
                continue
            resp.raise_for_status()
            return resp
        raise last_exc or httpx.HTTPError(f"request to {url} failed")

    def get(self, url: str, **kwargs) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def get_json(self, url: str, **kwargs):
        kwargs.setdefault("headers", {}).setdefault("Accept", "application/json")
        return self.get(url, **kwargs).json()

    def close(self) -> None:
        self._client.close()
