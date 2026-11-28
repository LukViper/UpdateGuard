from __future__ import annotations

import logging
from dataclasses import dataclass, field

import httpx

from app.core.config import Settings
from app.schemas.profile import MatchingProfile
from app.services.discovery.base import ManualCheck, UpdateCandidate, UpdateSourceAdapter
from app.services.discovery.firmware import LvfsFwupdAdapter
from app.services.discovery.linux_distros import FedoraBodhiAdapter, KernelOrgAdapter, UbuntuLaunchpadAdapter
from app.services.discovery.manual import manual_checks
from app.services.discovery.nvidia import NvidiaLinuxAdapter, NvidiaWindowsAdapter
from app.services.discovery.windows import MsGraphReleaseHealthAdapter, MsrcCvrfAdapter
from app.services.http import HttpClient, RateLimited, SourceUnavailable

log = logging.getLogger(__name__)


@dataclass
class SourceStatus:
    source_key: str
    name: str
    status: str  # ok | unavailable | error | rate_limited
    message: str | None = None
    items: int = 0


@dataclass
class DiscoveryResult:
    candidates: list[UpdateCandidate] = field(default_factory=list)
    manual_checks: list[ManualCheck] = field(default_factory=list)
    statuses: list[SourceStatus] = field(default_factory=list)


class DiscoveryRegistry:
    def __init__(self, settings: Settings, adapters: list[UpdateSourceAdapter] | None = None):
        self.settings = settings
        self.release_health = MsGraphReleaseHealthAdapter(settings)
        self.adapters: list[UpdateSourceAdapter] = adapters or [
            NvidiaLinuxAdapter(),
            NvidiaWindowsAdapter(),
            FedoraBodhiAdapter(),
            UbuntuLaunchpadAdapter(),
            KernelOrgAdapter(),
            MsrcCvrfAdapter(),
            LvfsFwupdAdapter(),
        ]

    def discover(self, profile: MatchingProfile, http: HttpClient) -> DiscoveryResult:
        result = DiscoveryResult(manual_checks=manual_checks(profile))
        for adapter in self.adapters:
            if not adapter.applies_to(profile):
                continue
            ok, reason = adapter.available()
            if not ok:
                result.statuses.append(SourceStatus(adapter.key, adapter.name, "unavailable", reason))
                continue
            try:
                found = adapter.discover(profile, http)
                result.candidates.extend(found)
                result.statuses.append(SourceStatus(adapter.key, adapter.name, "ok", None, len(found)))
            except SourceUnavailable as exc:
                result.statuses.append(SourceStatus(adapter.key, adapter.name, "unavailable", str(exc)))
            except RateLimited as exc:
                result.statuses.append(SourceStatus(adapter.key, adapter.name, "rate_limited", str(exc)))
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                log.warning("discovery adapter %s failed: %s", adapter.key, exc)
                result.statuses.append(SourceStatus(adapter.key, adapter.name, "error", f"{exc.__class__.__name__}: {exc}"[:300]))
        return result
