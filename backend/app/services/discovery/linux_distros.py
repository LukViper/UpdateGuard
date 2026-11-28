"""Linux kernel and firmware updates from distribution repositories.

* Fedora: Bodhi (`bodhi.fedoraproject.org`), the official update system. Stable updates
  include tester feedback (karma comments) and the bugs they fix.
* Ubuntu: Launchpad API `getPublishedSources` for the primary archive.
* Other distributions: kernel.org `releases.json` (upstream; packaging may lag).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from functools import cmp_to_key

from app.schemas.profile import MatchingProfile
from app.services.discovery.base import UpdateCandidate
from app.services.http import HttpClient
from app.services.nlp.extraction import RawReport
from app.services.versioning import branch, compare_versions, is_newer, kernel_upstream, max_version

BODHI = "https://bodhi.fedoraproject.org"
LAUNCHPAD = "https://api.launchpad.net/1.0"

IN_TREE_HINT = "Includes in-tree drivers for: "


def _parse_dt(s: str | None) -> datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def in_tree_hardware(profile: MatchingProfile) -> list[str]:
    return [
        f"{c.product_name or c.category} ({c.driver_name})"
        for c in profile.components
        if c.driver_in_tree and c.driver_name and c.category in ("gpu", "wifi", "bluetooth", "ethernet")
    ]


class FedoraBodhiAdapter:
    key = "fedora_bodhi"
    name = "Fedora Bodhi update system"
    requires_credentials = False
    PACKAGES = (("kernel", ("kernel-core", "kernel"), "kernel"), ("linux-firmware", ("linux-firmware",), "linux-firmware"))

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.distro_id == "fedora" and bool(profile.os.version)

    def available(self):
        return True, None

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]:
        release = f"F{profile.os.version}"
        out = []
        for source_pkg, installed_names, ctype in self.PACKAGES:
            installed = [v for n in installed_names for v in profile.package_versions(n)]
            current = max_version(installed)
            if current is None:
                continue
            data = http.get_json(f"{BODHI}/updates/", params={"packages": source_pkg, "releases": release, "status": "stable", "rows_per_page": 5})
            best = None
            for upd in data.get("updates", []):
                for b in upd.get("builds", []):
                    nvr = b.get("nvr", "")
                    if not nvr.startswith(source_pkg + "-"):
                        continue
                    ver = nvr[len(source_pkg) + 1 :]
                    if best is None or compare_versions(ver, best[0]) > 0:
                        best = (ver, upd)
            if not best or not is_newer(best[0], current):
                continue
            version, upd = best
            out.append(self._candidate(profile, source_pkg, ctype, version, current, upd))
        return out

    def _candidate(self, profile, pkg, ctype, version, current, upd) -> UpdateCandidate:
        feedback = []
        for c in upd.get("comments", []):
            user = (c.get("user") or {}).get("name")
            text = (c.get("text") or "").strip()
            if not text or user == "bodhi" or text.startswith("This update"):
                continue
            feedback.append(
                RawReport(
                    source_key="fedora_bodhi_feedback",
                    external_id=f"{upd['alias']}#{c.get('id')}",
                    thread_id=upd["alias"],
                    url=f"{upd['url']}#comment-{c.get('id')}",
                    title=f"Feedback on {pkg}-{version}",
                    body=text,
                    author=user,
                    published_at=_parse_dt(c.get("timestamp")),
                    karma=c.get("karma"),
                )
            )
        bugs = [{"tracker": "rhbz", "id": str(b.get("bug_id")), "title": b.get("title")} for b in upd.get("bugs", [])]
        hw = in_tree_hardware(profile) if ctype == "kernel" else [
            f"{c.product_name} (firmware)" for c in profile.components if c.category in ("wifi", "bluetooth", "gpu") and c.product_name
        ]
        return UpdateCandidate(
            source_key=self.key,
            vendor_slug="fedora",
            vendor_name="Fedora Project",
            component_type=ctype,
            product=f"{pkg} (Fedora {profile.os.version})",
            version=version,
            current_version=current,
            component_label="Linux kernel" if ctype == "kernel" else "Linux firmware",
            external_id=upd.get("alias"),
            release_date=_parse_dt(upd.get("date_stable") or upd.get("date_pushed")),
            release_notes=(upd.get("notes") or "")[:6000] or None,
            fixed_references=bugs,
            supported_hardware=hw,
            supported_os=[f"Fedora {profile.os.version}"],
            official_url=upd.get("url"),
            install_url=upd.get("url"),
            extra={
                "karma": upd.get("karma"),
                "update_type": upd.get("type"),
                "severity": upd.get("severity"),
                "running_kernel": profile.os.kernel_version if ctype == "kernel" else None,
            },
            feedback=feedback,
        )


UBUNTU_SERIES = {"22.04": "jammy", "24.04": "noble", "24.10": "oracular", "25.04": "plucky", "25.10": "questing"}


class UbuntuLaunchpadAdapter:
    key = "ubuntu_launchpad"
    name = "Ubuntu archive (Launchpad API)"
    requires_credentials = False

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.distro_id == "ubuntu" and bool(profile.os.version_codename or UBUNTU_SERIES.get(profile.os.version or ""))

    def available(self):
        return True, None

    def _latest(self, http: HttpClient, series: str, source: str) -> dict | None:
        data = http.get_json(
            f"{LAUNCHPAD}/ubuntu/+archive/primary",
            params={
                "ws.op": "getPublishedSources", "source_name": source, "exact_match": "true",
                "distro_series": f"{LAUNCHPAD}/ubuntu/{series}", "status": "Published", "ws.size": "20",
            },
        )
        entries = [e for e in data.get("entries", []) if e.get("pocket") in ("Updates", "Security", "Release")]
        if not entries:
            return None
        return max(entries, key=cmp_to_key(lambda a, b: compare_versions(a["source_package_version"], b["source_package_version"])))

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]:
        series = profile.os.version_codename or UBUNTU_SERIES[profile.os.version or ""]
        out = []
        kernels = [p.version for p in profile.packages if re.match(r"linux-image-\d", p.name)]
        current_kernel = max_version(kernels)
        if current_kernel:
            sources = ["linux"]
            running = profile.os.kernel_version or current_kernel
            sources.append(f"linux-hwe-{branch(kernel_upstream(running))}")
            for src in sources:
                e = self._latest(http, series, src)
                if not e:
                    continue
                if branch(e["source_package_version"]) != branch(current_kernel):
                    continue
                if is_newer(e["source_package_version"], current_kernel):
                    out.append(self._candidate(profile, src, "kernel", e, current_kernel))
                break
        fw = max_version(profile.package_versions("linux-firmware"))
        if fw:
            e = self._latest(http, series, "linux-firmware")
            if e and is_newer(e["source_package_version"], fw):
                out.append(self._candidate(profile, "linux-firmware", "linux-firmware", e, fw))
        return out

    def _candidate(self, profile, src, ctype, e, current) -> UpdateCandidate:
        version = e["source_package_version"]
        return UpdateCandidate(
            source_key=self.key,
            vendor_slug="ubuntu",
            vendor_name="Canonical / Ubuntu",
            component_type=ctype,
            product=f"{src} (Ubuntu {profile.os.version})",
            version=version,
            current_version=current,
            component_label="Linux kernel" if ctype == "kernel" else "Linux firmware",
            external_id=e.get("self_link"),
            release_date=_parse_dt(e.get("date_published")),
            release_notes=f"Published to the {e.get('pocket')} pocket. Changelog: https://launchpad.net/ubuntu/+source/{src}/{version}",
            supported_hardware=in_tree_hardware(profile) if ctype == "kernel" else [],
            supported_os=[f"Ubuntu {profile.os.version}"],
            official_url=f"https://launchpad.net/ubuntu/+source/{src}/{version}",
            install_url=f"https://launchpad.net/ubuntu/+source/{src}/{version}",
            extra={"pocket": e.get("pocket")},
        )


class KernelOrgAdapter:
    key = "kernel_org"
    name = "kernel.org releases"
    requires_credentials = False

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.family == "linux" and profile.os.distro_id not in ("fedora", "ubuntu") and bool(profile.os.kernel_version)

    def available(self):
        return True, None

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]:
        running = kernel_upstream(profile.os.kernel_version or "")
        data = http.get_json("https://www.kernel.org/releases.json")
        same_branch = [
            r for r in data.get("releases", [])
            if r.get("moniker") in ("stable", "longterm") and branch(r["version"]) == branch(running)
        ]
        if not same_branch:
            return []
        r = same_branch[0]
        if not is_newer(r["version"], running):
            return []
        return [
            UpdateCandidate(
                source_key=self.key,
                vendor_slug="kernel-org",
                vendor_name="kernel.org",
                component_type="kernel",
                product=f"Linux {r['moniker']} {branch(running)}",
                version=r["version"],
                current_version=running,
                component_label="Linux kernel",
                release_date=_parse_dt(r.get("released", {}).get("isodate", "") + "T00:00:00Z"),
                release_notes=f"Upstream {r['moniker']} release. Your distribution ({profile.os.distro_id}) may package it later.",
                supported_hardware=in_tree_hardware(profile),
                supported_os=["Linux"],
                official_url=r.get("changelog") or "https://www.kernel.org/",
                install_url="https://www.kernel.org/",
                verification="upstream",
                extra={"eol": r.get("iseol")},
            )
        ]
