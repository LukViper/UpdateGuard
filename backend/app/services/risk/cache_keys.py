"""Cache key helpers: update-level evidence vs device-specific assessments.

Update evidence (collector runs) is shared across devices requesting the same update.
Device assessments are never shared across incompatible hardware/OS profiles.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


SCORING_RULE_VERSION = "2026.3.16"


def update_evidence_cache_key(
    *,
    vendor: str | None,
    update_id: str | int,
    version: str,
    release_channel: str | None = None,
    platform: str | None = None,
) -> str:
    parts = [
        "ug:evidence",
        (vendor or "unknown").lower(),
        str(update_id),
        version,
        (release_channel or "default").lower(),
        (platform or "any").lower(),
    ]
    return "|".join(parts)


def device_assessment_cache_key(
    *,
    update_identity: str,
    hardware_profile_version: str,
    os_version: str | None,
    driver_versions: dict[str, str] | None = None,
    rule_version: str = SCORING_RULE_VERSION,
    evidence_snapshot: str | None = None,
) -> str:
    payload: dict[str, Any] = {
        "update": update_identity,
        "hw": hardware_profile_version,
        "os": os_version or "",
        "drivers": driver_versions or {},
        "rules": rule_version,
        "evidence": evidence_snapshot or "",
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]
    return f"ug:assess|{digest}"


def profile_fingerprint(matching_profile: dict | None) -> str:
    """Stable short fingerprint of a matching profile for cache keys (no PII beyond HW IDs)."""
    if not matching_profile:
        return "none"
    slim = {
        "os": matching_profile.get("os"),
        "machine": {
            "manufacturer": (matching_profile.get("machine") or {}).get("manufacturer"),
            "model": (matching_profile.get("machine") or {}).get("model"),
            "family": (matching_profile.get("machine") or {}).get("family"),
        },
        "components": [
            {
                "category": c.get("category"),
                "vendor_id": c.get("vendor_id"),
                "device_id": c.get("device_id"),
                "product_name": c.get("product_name"),
            }
            for c in (matching_profile.get("components") or [])
        ],
    }
    return hashlib.sha256(json.dumps(slim, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
