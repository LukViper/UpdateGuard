"""Windows cumulative and feature updates.

* `MsrcCvrfAdapter` uses the public Microsoft Security Response Center CVRF API
  (`api.msrc.microsoft.com/cvrf/v3.0`). Each monthly document lists, per Windows product,
  the KB article and the build it brings the system to (`FixedBuild`). Comparing the
  newest FixedBuild with the device's build (incl. UBR) yields the pending cumulative
  update; newer "Windows 11 Version XXHY" products indicate a feature update.
* `MsGraphReleaseHealthAdapter` reads Windows release health known issues through
  Microsoft Graph. It requires an Entra ID app registration
  (UG_MSGRAPH_TENANT_ID / CLIENT_ID / CLIENT_SECRET with WindowsUpdates.ReadWrite.All).
  Without credentials it reports `unavailable`.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import UTC, datetime

from app.core.config import Settings
from app.schemas.profile import MatchingProfile
from app.services.discovery.base import UpdateCandidate, strip_html
from app.services.http import HttpClient, SourceUnavailable
from app.services.versioning import windows_build_tuple

log = logging.getLogger(__name__)

MSRC = "https://api.msrc.microsoft.com/cvrf/v3.0"
_CACHE_TTL = 12 * 3600
_MONTH_ID = re.compile(r"^\d{4}-[A-Z][a-z]{2}$")
_PRODUCT = re.compile(r"^Windows (10|11) Version (\w+) for (x64|ARM64)-based Systems$")


def windows_major(build: str | None) -> str:
    parts = windows_build_tuple(build or "")
    return "11" if len(parts) >= 3 and parts[2] >= 22000 else "10"


def _feature_key(v: str) -> tuple[int, int]:
    m = re.match(r"(\d{2})H(\d)", v.upper())
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def summarize_cvrf(doc: dict) -> dict:
    """Reduces a CVRF document to {product name: {kb, fixed_build, url, supersedes}}."""
    names = {p["ProductID"]: p["Value"] for p in doc.get("ProductTree", {}).get("FullProductName", []) if _PRODUCT.match(p.get("Value", ""))}
    best: dict[str, dict] = {name: {} for name in names.values()}
    for vuln in doc.get("Vulnerability", []):
        for rem in vuln.get("Remediations", []):
            if rem.get("SubType") != "Security Update" or not rem.get("FixedBuild"):
                continue
            kb = (rem.get("Description") or {}).get("Value")
            for pid in rem.get("ProductID", []):
                name = names.get(pid)
                if not name or not kb or not kb.isdigit():
                    continue
                cur = best[name]
                if not cur or windows_build_tuple(rem["FixedBuild"]) > windows_build_tuple(cur["fixed_build"]):
                    best[name] = {"kb": f"KB{kb}", "fixed_build": rem["FixedBuild"], "url": rem.get("URL"), "supersedes": rem.get("Supercedence")}
    tracking = doc.get("DocumentTracking", {})
    return {
        "id": (tracking.get("Identification", {}).get("ID") or {}).get("Value"),
        "released": tracking.get("InitialReleaseDate") or tracking.get("CurrentReleaseDate"),
        "title": (doc.get("DocumentTitle") or {}).get("Value") if isinstance(doc.get("DocumentTitle"), dict) else doc.get("DocumentTitle"),
        "products": best,
    }


class MsrcCvrfAdapter:
    key = "msrc_cvrf"
    name = "Microsoft Security Response Center CVRF API"
    requires_credentials = False

    def __init__(self):
        self._lock = threading.Lock()
        self._cache: tuple[float, dict] | None = None

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.family == "windows" and bool(profile.os.build) and bool(profile.os.display_version)

    def available(self):
        return True, None

    def latest_summary(self, http: HttpClient) -> dict:
        with self._lock:
            if self._cache and time.time() - self._cache[0] < _CACHE_TTL:
                return self._cache[1]
        updates = http.get_json(f"{MSRC}/updates").get("value", [])
        monthly = [u for u in updates if _MONTH_ID.match(u.get("ID", "")) and "Security Update" in (u.get("DocumentTitle") or "")]
        if not monthly:
            raise ValueError("MSRC returned no monthly security update documents")
        latest = max(monthly, key=lambda u: u.get("InitialReleaseDate", ""))
        summary = summarize_cvrf(http.get_json(latest["CvrfUrl"]))
        summary["id"] = summary.get("id") or latest["ID"]
        summary["released"] = latest.get("InitialReleaseDate") or summary.get("released")
        with self._lock:
            self._cache = (time.time(), summary)
        return summary

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]:
        summary = self.latest_summary(http)
        return candidates_from_summary(summary, profile)


def candidates_from_summary(summary: dict, profile: MatchingProfile) -> list[UpdateCandidate]:
    major = windows_major(profile.os.build)
    arch = "ARM64" if profile.os.architecture == "aarch64" else "x64"
    display = (profile.os.display_version or "").upper()
    product = f"Windows {major} Version {display} for {arch}-based Systems"
    released = datetime.fromisoformat(summary["released"].replace("Z", "+00:00")) if summary.get("released") else None
    out: list[UpdateCandidate] = []

    entry = summary["products"].get(product)
    if entry and windows_build_tuple(entry["fixed_build"]) > windows_build_tuple(profile.os.build or ""):
        kb = entry["kb"]
        out.append(
            UpdateCandidate(
                source_key="msrc_cvrf",
                vendor_slug="microsoft",
                vendor_name="Microsoft",
                component_type="windows-cumulative",
                product=f"Windows {major} {display} cumulative update {kb}",
                version=entry["fixed_build"],
                current_version=profile.os.build,
                component_label=f"Windows {major} {display}",
                external_id=kb,
                release_date=released,
                release_notes=(
                    f"{summary.get('title') or 'Monthly security update'} ({summary.get('id')}). "
                    f"{kb} updates {product} to build {entry['fixed_build']}"
                    + (f", superseding KB{entry['supersedes']}." if entry.get("supersedes") else ".")
                    + " Known issues are listed in the KB article and Windows release health."
                ),
                supported_os=[product],
                official_url=f"https://support.microsoft.com/help/{kb.removeprefix('KB')}",
                install_url=entry.get("url") or "ms-settings:windowsupdate",
                extra={"msrc_document": summary.get("id")},
            )
        )

    versions = sorted(
        {m.group(2) for name in summary["products"] if (m := _PRODUCT.match(name)) and m.group(1) == major and m.group(3) == arch},
        key=_feature_key,
    )
    if versions and display and _feature_key(versions[-1]) > _feature_key(display):
        target = versions[-1]
        out.append(
            UpdateCandidate(
                source_key="msrc_cvrf",
                vendor_slug="microsoft",
                vendor_name="Microsoft",
                component_type="windows-feature",
                product=f"Windows {major} feature update to version {target}",
                version=target,
                current_version=display,
                component_label=f"Windows {major}",
                release_date=None,
                release_notes=(
                    f"Windows {major} version {target} is a serviced product in the {summary.get('id')} security release. "
                    "Availability through Windows Update depends on device eligibility and Microsoft's staged rollout."
                ),
                supported_os=[f"Windows {major} Version {target} for {arch}-based Systems"],
                official_url=f"https://learn.microsoft.com/windows/release-health/windows{major}-release-information",
                install_url="ms-settings:windowsupdate",
                extra={"msrc_document": summary.get("id")},
            )
        )
    return out


class MsGraphReleaseHealthAdapter:
    """Attaches official Windows known issues to Windows update candidates."""

    key = "msgraph_release_health"
    name = "Windows release health (Microsoft Graph)"
    requires_credentials = True

    def __init__(self, settings: Settings):
        self.settings = settings
        self._token: tuple[float, str] | None = None

    def available(self):
        s = self.settings
        if s.msgraph_tenant_id and s.msgraph_client_id and s.msgraph_client_secret:
            return True, None
        return False, "requires UG_MSGRAPH_TENANT_ID, UG_MSGRAPH_CLIENT_ID and UG_MSGRAPH_CLIENT_SECRET"

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.family == "windows"

    def _bearer(self, http: HttpClient) -> str:
        if self._token and self._token[0] > time.time() + 60:
            return self._token[1]
        s = self.settings
        resp = http.request(
            "POST",
            f"https://login.microsoftonline.com/{s.msgraph_tenant_id}/oauth2/v2.0/token",
            data={"grant_type": "client_credentials", "client_id": s.msgraph_client_id, "client_secret": s.msgraph_client_secret, "scope": "https://graph.microsoft.com/.default"},
        ).json()
        self._token = (time.time() + float(resp.get("expires_in", 3000)), resp["access_token"])
        return self._token[1]

    def known_issues(self, profile: MatchingProfile, http: HttpClient) -> list[dict]:
        ok, reason = self.available()
        if not ok:
            raise SourceUnavailable(reason)
        token = self._bearer(http)
        major = windows_major(profile.os.build)
        display = (profile.os.display_version or "").upper()
        data = http.get_json(
            "https://graph.microsoft.com/beta/admin/windows/updates/products",
            params={"$expand": "knownIssues"},
            headers={"Authorization": f"Bearer {token}"},
        )
        issues = []
        for product in data.get("value", []):
            if f"Windows {major}" not in (product.get("name") or "") or display not in (product.get("name") or "") + " ".join(product.get("groupName") or []):
                continue
            for ki in product.get("knownIssues", []):
                issues.append(
                    {
                        "id": ki.get("id"),
                        "title": ki.get("title"),
                        "status": ki.get("status"),
                        "description": strip_html(ki.get("description"), 1500),
                        "start": ki.get("startDateTime"),
                        "resolved": ki.get("resolvedDateTime"),
                        "url": ki.get("webViewUrl") or "https://learn.microsoft.com/windows/release-health/",
                    }
                )
        return issues


def known_issue_status(status: str | None) -> str:
    s = (status or "").lower()
    if s in ("resolved", "resolvedexternal"):
        return "confirmed_fixed"
    if s in ("mitigated", "mitigatedexternal"):
        return "partially_fixed"
    if s in ("investigating", "confirmed", "reported"):
        return "under_investigation"
    return "unknown"


def now() -> datetime:
    return datetime.now(UTC)
