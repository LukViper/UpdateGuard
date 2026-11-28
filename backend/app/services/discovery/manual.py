"""Vendors without machine-readable release data.

AMD, Intel and MediaTek do not offer public APIs for Windows driver releases, and their
download pages are not intended for automated scraping. Instead of inventing versions,
these components get an explicit "manual verification" entry with the official page.
On Linux these vendors' drivers ship in the kernel and linux-firmware, which are covered
by the distribution adapters.
"""

from __future__ import annotations

from app.schemas.profile import MatchingProfile
from app.services.discovery.base import ManualCheck, component_label

OEM_SUPPORT = {
    "asus": "https://www.asus.com/support/download-center/",
    "lenovo": "https://pcsupport.lenovo.com/",
    "dell": "https://www.dell.com/support/home/",
    "hp": "https://support.hp.com/drivers",
    "acer": "https://www.acer.com/support",
    "msi": "https://www.msi.com/support/download",
}


def oem_support_url(profile: MatchingProfile) -> str | None:
    manu = (profile.machine_manufacturer or "").lower()
    return next((url for key, url in OEM_SUPPORT.items() if key in manu), None)


def manual_checks(profile: MatchingProfile) -> list[ManualCheck]:
    if profile.os.family != "windows":
        return []
    out: list[ManualCheck] = []
    oem = oem_support_url(profile)
    for c in profile.components:
        label = component_label(c)
        vid = c.vendor_id
        if c.category == "gpu" and vid == "1002":
            out.append(ManualCheck(label, "AMD", "AMD publishes Adrenalin releases only as web pages; no machine-readable feed is available.", "https://www.amd.com/en/support/download/drivers.html"))
        elif c.category == "gpu" and vid == "8086":
            out.append(ManualCheck(label, "Intel", "Intel has no public API for graphics driver releases. Laptop OEM drivers may be required.", "https://www.intel.com/content/www/us/en/download-center/home.html"))
        elif c.category in ("wifi", "bluetooth") and vid in ("8086", "8087"):
            out.append(ManualCheck(label, "Intel", "Intel wireless driver releases are published as web pages only.", "https://www.intel.com/content/www/us/en/support/articles/000017246/wireless.html"))
        elif c.category in ("wifi", "bluetooth") and (vid in ("14c3", "0e8d") or "mediatek" in (c.vendor_name or "").lower()):
            out.append(ManualCheck(label, "MediaTek", "MediaTek distributes Windows drivers through laptop manufacturers and Windows Update, not a public feed.", oem or "https://www.mediatek.com/products/connectivity-and-networking"))
        elif c.category in ("wifi", "bluetooth", "ethernet") and vid in ("10ec", "0bda"):
            out.append(ManualCheck(label, "Realtek", "Realtek does not publish a machine-readable driver feed.", oem or "https://www.realtek.com/Download/List?cate_id=584"))
        elif c.category == "chipset" and vid == "8086" and "management engine" in label.lower():
            out.append(ManualCheck(label, "Intel", "Intel ME/chipset drivers are distributed by OEMs.", oem or "https://www.intel.com/content/www/us/en/download-center/home.html"))
    if profile.bios_version and oem:
        out.append(ManualCheck(f"BIOS {profile.bios_version}", profile.machine_manufacturer or "OEM", "BIOS updates are published on the manufacturer's support site; never applied automatically.", oem))
    return out
