from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.profile import MatchingProfile

# CONDITIONAL is the current incomplete/conditional decision. INSUFFICIENT_DATA remains
# accepted for filters and historical assessments created before scoring model 2026.3.16.
Recommendation = Literal["INSTALL", "CONDITIONAL", "POSTPONE", "AVOID", "INSUFFICIENT_DATA"]
ResolutionStatus = Literal["confirmed_fixed", "unresolved", "partially_fixed", "unknown", "under_investigation"]
RiskLevel = Literal["low", "moderate", "high", "critical", "unknown"]
EvidenceState = Literal[
    "confirmed_problem",
    "confirmed_compatibility",
    "no_known_problems",
    "no_problems_reported_by_available_sources",
    "insufficient_evidence",
    "sources_unavailable",
    "stale_evidence_only",
]


class RegisterRequest(BaseModel):
    platform: Literal["linux", "windows", "other"]
    app_version: str | None = Field(default=None, max_length=40)
    profile: MatchingProfile | None = None


class RegisterResponse(BaseModel):
    device_id: str
    token: str = Field(description="Device bearer token. Shown once; only its SHA-256 hash is stored.")


class ProfileStored(BaseModel):
    device_id: str
    stored_at: datetime
    newly_installed: list[int] = Field(description="Device update ids detected as installed by this scan")


class JobOut(BaseModel):
    id: str
    kind: str
    device_id: str | None
    status: Literal["queued", "running", "succeeded", "failed"]
    created_at: str
    started_at: str | None
    finished_at: str | None
    result: dict | None
    error: str | None


class AssessmentSummary(BaseModel):
    id: int
    risk_score: float
    confidence_score: float
    security_urgency_score: float = 0.0
    risk_level: str
    confidence_level: str | None = None
    security_urgency_level: str | None = None
    evidence_state: str | None = None
    recommendation: Recommendation
    summary: str
    created_at: datetime


class UpdateSummary(BaseModel):
    id: int
    component_type: str
    component_label: str
    product: str
    vendor: str | None
    current_version: str | None
    target_version: str
    release_date: datetime | None
    status: str
    user_mark: str | None
    verification: str
    official_url: str | None
    install_url: str | None
    source_key: str
    assessment: AssessmentSummary | None


class ManualCheckOut(BaseModel):
    component_label: str
    vendor: str
    reason: str
    official_url: str


class UpdatesResponse(BaseModel):
    items: list[UpdateSummary]
    total: int
    manual_checks: list[ManualCheckOut]
    discovery: list[dict]
    last_assessed_at: datetime | None


class MarkRequest(BaseModel):
    mark: Literal["installed", "issue_encountered", "issue_resolved"] | None
    note: str | None = Field(default=None, max_length=2000)


class NotificationPrefs(BaseModel):
    critical_warning: bool = True
    new_regression: bool = True
    became_risky: bool = True
    issue_fixed: bool = True
    new_update: bool = True


class NotificationOut(BaseModel):
    id: int
    kind: str
    title: str
    body: str
    device_update_id: int | None
    created_at: datetime
    delivered_at: datetime | None


class AckRequest(BaseModel):
    ids: list[int] = Field(max_length=500)


class ResolutionRequest(BaseModel):
    issue_id: int
    status: ResolutionStatus
    fixed_in_version: str | None = Field(default=None, max_length=100)
    source_name: str = Field(max_length=200)
    source_url: str | None = Field(default=None, max_length=800)
    note: str | None = Field(default=None, max_length=2000)


class Page(BaseModel):
    items: list[dict]
    total: int
    page: int
    page_size: int
