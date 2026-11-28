"""NVIDIA GPU driver releases.

Linux: `download.nvidia.com/XFree86/<arch>/latest.txt` is NVIDIA's official plain-text
pointer to the newest Unix driver; the release date is the `Last-Modified` header of the
installer on the same server.

Windows: the JSON service behind nvidia.com's manual driver search
(`AjaxDriverService.php?func=DriverManualLookup`) and the product lookup table
(`lookupValueSearch.aspx?TypeID=3`). These are public but undocumented endpoints; the
adapter reports an error status rather than guessing if their format changes.
"""

from __future__ import annotations

import re
import urllib.parse
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from app.schemas.profile import MatchingProfile
from app.services.discovery.base import UpdateCandidate, component_label, gpus_by_vendor, strip_html
from app.services.http import HttpClient
from app.services.versioning import is_newer

LINUX_BASE = "https://download.nvidia.com/XFree86"
LOOKUP_URL = "https://www.nvidia.com/Download/API/lookupValueSearch.aspx?TypeID=3"
DRIVER_LOOKUP_URL = "https://gfwsl.geforce.com/services_toolkit/services/com/nvidia/services/AjaxDriverService.php"
WINDOWS_OS_IDS = {"11": "135", "10": "57"}

INSTALL_GUIDES = {
    "fedora": "https://rpmfusion.org/Howto/NVIDIA",
    "ubuntu": "https://ubuntu.com/server/docs/nvidia-drivers-installation",
    "debian": "https://wiki.debian.org/NvidiaGraphicsDrivers",
}


def _nvidia_driver_in_use(c) -> bool:
    return (c.driver_name or "").startswith("nvidia") or "nvidia" in (c.driver_provider or "").lower()


class NvidiaLinuxAdapter:
    key = "nvidia_linux"
    name = "NVIDIA Unix driver releases (download.nvidia.com)"
    requires_credentials = False

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.family == "linux" and any(_nvidia_driver_in_use(c) for c in gpus_by_vendor(profile, "10de"))

    def available(self):
        return True, None

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]:
        arch_dir = "Linux-aarch64" if profile.os.architecture == "aarch64" else "Linux-x86_64"
        text = http.get(f"{LINUX_BASE}/{arch_dir}/latest.txt").text.strip()
        m = re.match(r"^(\d+\.\d+(?:\.\d+)?)\s+(\S+)", text)
        if not m:
            raise ValueError(f"unexpected latest.txt format: {text[:80]!r}")
        version, rel_path = m.group(1), m.group(2)
        release_date = None
        try:
            head = http.request("HEAD", f"{LINUX_BASE}/{arch_dir}/{rel_path}")
            if lm := head.headers.get("Last-Modified"):
                release_date = parsedate_to_datetime(lm).astimezone(UTC)
        except Exception:  # date is optional
            pass
        out = []
        for gpu in gpus_by_vendor(profile, "10de"):
            if not _nvidia_driver_in_use(gpu):
                continue
            current = gpu.driver_normalized_version or gpu.driver_version
            if not is_newer(version, current):
                continue
            out.append(
                UpdateCandidate(
                    source_key=self.key,
                    vendor_slug="nvidia",
                    vendor_name="NVIDIA",
                    component_type="nvidia-driver",
                    product=f"NVIDIA Linux driver ({arch_dir})",
                    version=version,
                    current_version=current,
                    component_label=component_label(gpu),
                    component_category="gpu",
                    component_vendor_id="10de",
                    release_date=release_date,
                    release_notes=(
                        "Official release notes and the per-version README are published by NVIDIA at the URL below. "
                        "Distribution packages (e.g. RPM Fusion, Ubuntu restricted drivers) may ship this version later."
                    ),
                    supported_hardware=["NVIDIA GPUs supported by this branch (see README 'Supported NVIDIA GPU Products')"],
                    supported_os=[f"Linux {profile.os.architecture}"],
                    official_url=f"{LINUX_BASE}/{arch_dir}/{version}/",
                    install_url=INSTALL_GUIDES.get(profile.os.distro_id or "", "https://www.nvidia.com/en-us/drivers/unix/"),
                    extra={"branch": version.split(".")[0], "driver_provider": gpu.driver_provider},
                )
            )
        return out


def _norm_gpu_name(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"^nvidia\s+", "", name.strip(), flags=re.I)).lower()


def parse_lookup_table(xml: str) -> dict[str, tuple[str, str]]:
    """name -> (series id psid, product id pfid)."""
    out: dict[str, tuple[str, str]] = {}
    for parent, name, value in re.findall(r'<LookupValue ParentID="(\d+)"[^>]*>\s*<Name>(.*?)</Name>\s*<Value>(\d+)</Value>', xml, re.S):
        out[_norm_gpu_name(name)] = (parent, value)
    return out


class NvidiaWindowsAdapter:
    key = "nvidia_windows"
    name = "NVIDIA driver search service (nvidia.com)"
    requires_credentials = False

    def __init__(self):
        self._table: dict[str, tuple[str, str]] | None = None

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.family == "windows" and bool(gpus_by_vendor(profile, "10de"))

    def available(self):
        return True, None

    def _lookup(self, http: HttpClient) -> dict[str, tuple[str, str]]:
        if self._table is None:
            self._table = parse_lookup_table(http.get(LOOKUP_URL).text)
        return self._table

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]:
        build = profile.os.build or profile.os.version or ""
        parts = [int(x) for x in re.findall(r"\d+", build)]
        win = "11" if len(parts) >= 3 and parts[2] >= 22000 else "10"
        out = []
        table = self._lookup(http)
        for gpu in gpus_by_vendor(profile, "10de"):
            name = _norm_gpu_name(gpu.product_name or "")
            ids = table.get(name) or next((v for k, v in table.items() if k == name.replace(" laptop gpu", "")), None)
            if not ids:
                continue
            psid, pfid = ids
            data = http.get_json(
                DRIVER_LOOKUP_URL,
                params={
                    "func": "DriverManualLookup", "psid": psid, "pfid": pfid, "osID": WINDOWS_OS_IDS[win],
                    "languageCode": "1033", "isWHQL": "1", "dch": "1", "sort1": "0", "numberOfResults": "1",
                },
            )
            entries = data.get("IDS") or []
            if not entries:
                continue
            info = entries[0]["downloadInfo"]
            version = info.get("Version")
            current = gpu.driver_normalized_version
            if not version or not is_newer(version, current):
                continue
            try:
                released = datetime.strptime(info.get("ReleaseDateTime", ""), "%a %b %d, %Y").replace(tzinfo=UTC)
            except ValueError:
                released = None
            notes = strip_html(urllib.parse.unquote(info.get("ReleaseNotes", "")))
            out.append(
                UpdateCandidate(
                    source_key=self.key,
                    vendor_slug="nvidia",
                    vendor_name="NVIDIA",
                    component_type="nvidia-driver",
                    product=urllib.parse.unquote(info.get("Name", "NVIDIA driver")),
                    version=version,
                    current_version=current,
                    component_label=component_label(gpu),
                    component_category="gpu",
                    component_vendor_id="10de",
                    external_id=info.get("ID"),
                    release_date=released,
                    release_notes=notes,
                    supported_hardware=[gpu.product_name or "NVIDIA GPU"],
                    supported_os=[f"Windows {win} 64-bit"],
                    official_url=info.get("DetailsURL"),
                    install_url=info.get("DownloadURL"),
                    extra={"whql": info.get("IsWHQL") == "1", "beta": info.get("IsBeta") == "1"},
                )
            )
        return out
