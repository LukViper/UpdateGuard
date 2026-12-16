"""Explicit source search result statuses and coverage aggregation.

Unavailable or failed sources are never treated as successful empty searches.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

# Canonical result statuses (product vocabulary).
SourceResultStatus = Literal[
    "SUCCESS_WITH_RESULTS",
    "SUCCESS_NO_RESULTS",
    "PARTIAL_RESULTS",
    "AUTHENTICATION_REQUIRED",
    "RATE_LIMITED",
    "ACCESS_DENIED",
    "TIMEOUT",
    "NETWORK_ERROR",
    "PARSE_ERROR",
    "UNSUPPORTED",
    "STALE_DATA",
]

# Legacy pipeline statuses kept for CollectorRun rows and older clients.
LegacyStatus = Literal["ok", "unavailable", "error", "rate_limited"]

SUCCESS_STATUSES = frozenset({"SUCCESS_WITH_RESULTS", "SUCCESS_NO_RESULTS", "PARTIAL_RESULTS", "STALE_DATA"})
UNAVAILABLE_STATUSES = frozenset(
    {
        "AUTHENTICATION_REQUIRED",
        "RATE_LIMITED",
        "ACCESS_DENIED",
        "TIMEOUT",
        "NETWORK_ERROR",
        "PARSE_ERROR",
        "UNSUPPORTED",
    }
)


def classify_legacy(status: str, items: int = 0, message: str | None = None, stale: bool = False) -> str:
    """Map a collector legacy status (+ hints) to a canonical result status."""
    msg = (message or "").lower()
    if status == "ok":
        if stale:
            return "STALE_DATA"
        if items > 0:
            return "SUCCESS_WITH_RESULTS"
        return "SUCCESS_NO_RESULTS"
    if status == "rate_limited":
        return "RATE_LIMITED"
    if status == "unavailable":
        if any(k in msg for k in ("auth", "credential", "token", "login", "oauth", "api key")):
            return "AUTHENTICATION_REQUIRED"
        if any(k in msg for k in ("forbidden", "403", "access denied", "permission")):
            return "ACCESS_DENIED"
        if any(k in msg for k in ("timeout", "timed out")):
            return "TIMEOUT"
        if "unsupported" in msg or "not configured" in msg:
            return "UNSUPPORTED"
        return "NETWORK_ERROR"
    # error
    if any(k in msg for k in ("timeout", "timed out")):
        return "TIMEOUT"
    if any(k in msg for k in ("parse", "json", "xml", "decode", "keyerror", "typeerror", "valueerror")):
        return "PARSE_ERROR"
    if any(k in msg for k in ("auth", "401", "403", "credential")):
        return "AUTHENTICATION_REQUIRED" if "401" in msg or "auth" in msg else "ACCESS_DENIED"
    return "NETWORK_ERROR"


def legacy_from_result(result_status: str) -> str:
    if result_status in ("SUCCESS_WITH_RESULTS", "SUCCESS_NO_RESULTS", "PARTIAL_RESULTS", "STALE_DATA"):
        return "ok"
    if result_status == "RATE_LIMITED":
        return "rate_limited"
    if result_status in ("AUTHENTICATION_REQUIRED", "ACCESS_DENIED", "UNSUPPORTED", "TIMEOUT", "NETWORK_ERROR"):
        return "unavailable"
    return "error"


@dataclass
class SourceSearchResult:
    source_id: str
    source_name: str
    result_status: str
    searched_at: datetime | None = None
    last_success_at: datetime | None = None
    http_status: int | None = None
    result_count: int = 0
    search_query: str | None = None
    error_detail: str | None = None
    retry_eligible: bool = False
    stale: bool = False
    cached: bool = False
    kind: str | None = None  # bug_tracker | forum | social | news | …

    @property
    def succeeded(self) -> bool:
        return self.result_status in SUCCESS_STATUSES

    @property
    def is_empty_success(self) -> bool:
        return self.result_status == "SUCCESS_NO_RESULTS"

    def as_dict(self) -> dict:
        return {
            "name": self.source_name,
            "status": legacy_from_result(self.result_status),
            "result_status": self.result_status,
            "message": self.error_detail,
            "items": self.result_count,
            "cached": self.cached,
            "stale": self.stale,
            "http_status": self.http_status,
            "search_query": self.search_query,
            "retry_eligible": self.retry_eligible,
            "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
            "searched_at": self.searched_at.isoformat() if self.searched_at else None,
            "kind": self.kind,
        }


@dataclass
class SourceCoverage:
    """Coverage over *applicable* sources only. Unsupported sources are recorded but not successes."""

    sources: dict[str, SourceSearchResult] = field(default_factory=dict)

    def record(self, result: SourceSearchResult) -> None:
        cur = self.sources.get(result.source_id)
        rank = {
            "SUCCESS_WITH_RESULTS": 5,
            "PARTIAL_RESULTS": 4,
            "SUCCESS_NO_RESULTS": 3,
            "STALE_DATA": 2,
            "RATE_LIMITED": 1,
            "AUTHENTICATION_REQUIRED": 1,
            "ACCESS_DENIED": 1,
            "TIMEOUT": 1,
            "NETWORK_ERROR": 1,
            "PARSE_ERROR": 1,
            "UNSUPPORTED": 0,
        }
        if cur is None or rank.get(result.result_status, 0) > rank.get(cur.result_status, 0):
            if cur is not None and result.result_count == 0:
                result.result_count = cur.result_count
            self.sources[result.source_id] = result
        else:
            cur.result_count += result.result_count

    def summary(self) -> dict:
        applicable = [s for s in self.sources.values() if s.result_status != "UNSUPPORTED"]
        succeeded = [s for s in applicable if s.succeeded]
        with_results = [s for s in succeeded if s.result_status in ("SUCCESS_WITH_RESULTS", "PARTIAL_RESULTS")]
        no_results = [s for s in succeeded if s.result_status == "SUCCESS_NO_RESULTS"]
        unavailable = [s for s in applicable if s.result_status in UNAVAILABLE_STATUSES]
        stale = [s for s in applicable if s.result_status == "STALE_DATA" or s.stale]
        unsupported = [s for s in self.sources.values() if s.result_status == "UNSUPPORTED"]
        # Prefer bug trackers / forums for "community breadth" used by INSTALL gates.
        community_ok = [
            s
            for s in succeeded
            if (s.kind or "") in ("bug_tracker", "vendor_forum", "distro_forum", "code_host", "social", "release_feedback")
            or (s.kind is None and not s.source_id.startswith("release:"))
        ]
        # Exclude pure news from community breadth when kind is known.
        community_ok = [s for s in community_ok if (s.kind or "") != "news"]
        return {
            "applicable": len(applicable),
            "succeeded": len(succeeded),
            "with_results": len(with_results),
            "no_results": len(no_results),
            "unavailable": len(unavailable),
            "stale": len(stale),
            "unsupported": len(unsupported),
            "community_succeeded": len(community_ok),
            "coverage_ratio": (len(succeeded) / len(applicable)) if applicable else 0.0,
            "sources": {k: v.as_dict() for k, v in self.sources.items()},
        }


def retry_eligible(result_status: str) -> bool:
    return result_status in ("RATE_LIMITED", "TIMEOUT", "NETWORK_ERROR", "STALE_DATA", "PARTIAL_RESULTS")
