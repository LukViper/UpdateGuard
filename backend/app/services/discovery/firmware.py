"""Device firmware updates reported by the local fwupd daemon from LVFS metadata.

The desktop scanner runs `fwupdmgr get-updates --json` (read-only) and includes the
result in the matching profile; this adapter turns those hints into update candidates.
"""

from __future__ import annotations

from datetime import datetime

from app.schemas.profile import MatchingProfile
from app.services.discovery.base import UpdateCandidate
from app.services.http import HttpClient


class LvfsFwupdAdapter:
    key = "lvfs_fwupd"
    name = "LVFS via local fwupd"
    requires_credentials = False

    def applies_to(self, profile: MatchingProfile) -> bool:
        return profile.os.family == "linux" and bool(profile.firmware_updates)

    def available(self):
        return True, None

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]:
        out = []
        for hint in profile.firmware_updates:
            try:
                released = datetime.fromisoformat(hint.release_date) if hint.release_date else None
            except ValueError:
                released = None
            name = hint.device_name
            out.append(
                UpdateCandidate(
                    source_key=self.key,
                    vendor_slug=(hint.vendor or "lvfs").lower().split()[0].strip(",."),
                    vendor_name=hint.vendor or "LVFS",
                    component_type="system-firmware",
                    product=f"{name} firmware",
                    version=hint.available_version,
                    current_version=hint.current_version,
                    component_label=name,
                    release_date=released,
                    release_notes=hint.summary,
                    supported_hardware=[name],
                    supported_os=["Linux (fwupd)"],
                    official_url=hint.details_url or "https://fwupd.org/lvfs/search",
                    install_url="https://fwupd.org/",
                    verification="local_tool",
                    extra={"reported_by": hint.source},
                )
            )
        return out
