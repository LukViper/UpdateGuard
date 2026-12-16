"""Normalized persistence model.

Traceability: every ``RiskAssessment`` links to the exact issues, reports, resolutions and
coverage records it used through ``AssessmentEvidence``. Assessments, history rows and
official resolutions are append-only.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


# --------------------------------------------------------------------------- devices


class User(Base):
    """Anonymous owner of one or more devices. No personal data is stored."""

    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    devices: Mapped[list[Device]] = relationship(back_populates="user")


class OperatingSystem(Base):
    __tablename__ = "operating_systems"
    __table_args__ = (UniqueConstraint("family", "distro_id", "version", "display_version", "architecture"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    family: Mapped[str] = mapped_column(String(20))
    name: Mapped[str | None] = mapped_column(String(200))
    distro_id: Mapped[str | None] = mapped_column(String(50))
    version: Mapped[str | None] = mapped_column(String(50))
    display_version: Mapped[str | None] = mapped_column(String(100))
    architecture: Mapped[str] = mapped_column(String(20))


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    platform: Mapped[str] = mapped_column(String(20))
    app_version: Mapped[str | None] = mapped_column(String(40))
    os_id: Mapped[int | None] = mapped_column(ForeignKey("operating_systems.id"))
    os_build: Mapped[str | None] = mapped_column(String(60))
    kernel_version: Mapped[str | None] = mapped_column(String(100))
    manufacturer: Mapped[str | None] = mapped_column(String(200))
    model: Mapped[str | None] = mapped_column(String(200))
    model_family: Mapped[str | None] = mapped_column(String(200))
    bios_version: Mapped[str | None] = mapped_column(String(100))
    cpu_model: Mapped[str | None] = mapped_column(String(200))
    matching_profile: Mapped[dict | None] = mapped_column(JSONType)
    profile_updated_at: Mapped[datetime | None] = mapped_column()
    last_assessed_at: Mapped[datetime | None] = mapped_column()
    # Source statuses and manual checks from the most recent assessment run.
    last_discovery: Mapped[dict | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    user: Mapped[User] = relationship(back_populates="devices")
    os: Mapped[OperatingSystem | None] = relationship()
    components: Mapped[list[HardwareComponent]] = relationship(back_populates="device", cascade="all, delete-orphan")
    installed: Mapped[list[InstalledDriver]] = relationship(back_populates="device", cascade="all, delete-orphan")
    updates: Mapped[list[DeviceUpdate]] = relationship(back_populates="device", cascade="all, delete-orphan")


class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    website: Mapped[str | None] = mapped_column(String(300))


class HardwareComponent(Base):
    __tablename__ = "hardware_components"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"))
    category: Mapped[str] = mapped_column(String(20))
    bus: Mapped[str] = mapped_column(String(20))
    vendor_name: Mapped[str | None] = mapped_column(String(200))
    product_name: Mapped[str | None] = mapped_column(String(300))
    pci_vendor_id: Mapped[str | None] = mapped_column(String(4))
    pci_device_id: Mapped[str | None] = mapped_column(String(4))
    subsystem_vendor_id: Mapped[str | None] = mapped_column(String(4))
    subsystem_device_id: Mapped[str | None] = mapped_column(String(4))
    # Derived from the hardware taxonomy, e.g. model "mt7921", family "mt792x".
    model_key: Mapped[str | None] = mapped_column(String(80))
    family_key: Mapped[str | None] = mapped_column(String(80))

    device: Mapped[Device] = relationship(back_populates="components")
    vendor: Mapped[Vendor | None] = relationship()
    drivers: Mapped[list[InstalledDriver]] = relationship(back_populates="component")


class InstalledDriver(Base):
    """Installed driver, package, DKMS module or firmware observed on a device."""

    __tablename__ = "installed_drivers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    component_id: Mapped[int | None] = mapped_column(ForeignKey("hardware_components.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(20))  # driver | package | dkms | firmware
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[str | None] = mapped_column(String(100))
    normalized_version: Mapped[str | None] = mapped_column(String(100))
    provider: Mapped[str | None] = mapped_column(String(200))
    driver_date: Mapped[str | None] = mapped_column(String(20))
    in_tree: Mapped[bool] = mapped_column(Boolean, default=False)
    observed_at: Mapped[datetime] = mapped_column(default=utcnow)

    device: Mapped[Device] = relationship(back_populates="installed")
    component: Mapped[HardwareComponent | None] = relationship(back_populates="drivers")


# --------------------------------------------------------------------------- updates


class UpdateRelease(Base):
    __tablename__ = "update_releases"
    __table_args__ = (UniqueConstraint("source_key", "product", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor_id: Mapped[int | None] = mapped_column(ForeignKey("vendors.id"))
    source_key: Mapped[str] = mapped_column(String(50))
    component_type: Mapped[str] = mapped_column(String(40), index=True)
    product: Mapped[str] = mapped_column(String(200))
    version: Mapped[str] = mapped_column(String(100))
    external_id: Mapped[str | None] = mapped_column(String(100))
    release_date: Mapped[datetime | None] = mapped_column()
    supported_hardware: Mapped[list | None] = mapped_column(JSONType)
    supported_os: Mapped[list | None] = mapped_column(JSONType)
    release_notes: Mapped[str | None] = mapped_column(Text)
    known_issues: Mapped[list | None] = mapped_column(JSONType)
    fixed_references: Mapped[list | None] = mapped_column(JSONType)
    official_url: Mapped[str | None] = mapped_column(String(500))
    install_url: Mapped[str | None] = mapped_column(String(500))
    verification: Mapped[str] = mapped_column(String(30), default="verified")  # verified | upstream | local_tool
    extra: Mapped[dict | None] = mapped_column(JSONType)
    last_verified_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    vendor: Mapped[Vendor | None] = relationship()


class DeviceUpdate(Base):
    __tablename__ = "device_updates"
    __table_args__ = (UniqueConstraint("device_id", "update_release_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    update_release_id: Mapped[int] = mapped_column(ForeignKey("update_releases.id", ondelete="CASCADE"))
    component_id: Mapped[int | None] = mapped_column(ForeignKey("hardware_components.id", ondelete="SET NULL"))
    component_label: Mapped[str] = mapped_column(String(200))
    current_version: Mapped[str | None] = mapped_column(String(100))
    target_version: Mapped[str] = mapped_column(String(100))
    # pending | installed | superseded
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # None | installed | issue_encountered | issue_resolved
    user_mark: Mapped[str | None] = mapped_column(String(30))
    user_note: Mapped[str | None] = mapped_column(Text)
    user_marked_at: Mapped[datetime | None] = mapped_column()
    discovered_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    device: Mapped[Device] = relationship(back_populates="updates")
    release: Mapped[UpdateRelease] = relationship()
    assessments: Mapped[list[RiskAssessment]] = relationship(back_populates="device_update", order_by="RiskAssessment.created_at")


# --------------------------------------------------------------------------- community


class ReportSource(Base):
    __tablename__ = "report_sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30))  # bug_tracker | vendor_forum | distro_forum | social | news | release_feedback | code_host
    base_url: Mapped[str] = mapped_column(String(300))
    reliability: Mapped[float] = mapped_column(Float)
    is_official: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_credentials: Mapped[bool] = mapped_column(Boolean, default=False)


class IssueClassification(Base):
    __tablename__ = "issue_classifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(40), unique=True)
    label: Mapped[str] = mapped_column(String(100))
    default_severity: Mapped[str] = mapped_column(String(10))
    description: Mapped[str | None] = mapped_column(Text)


class Issue(Base):
    """A cluster of reports describing the same underlying problem."""

    __tablename__ = "issues"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    classification_id: Mapped[int | None] = mapped_column(ForeignKey("issue_classifications.id"))
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str | None] = mapped_column(Text)
    component_scope: Mapped[str | None] = mapped_column(String(40))
    hardware_families: Mapped[list | None] = mapped_column(JSONType)
    hardware_models: Mapped[list | None] = mapped_column(JSONType)
    os_mentions: Mapped[list | None] = mapped_column(JSONType)
    version_mentions: Mapped[dict | None] = mapped_column(JSONType)
    laptop_mentions: Mapped[list | None] = mapped_column(JSONType)
    severity: Mapped[str] = mapped_column(String(10), default="medium")
    # unverified | single_report | multiple_independent | reproducible | vendor_confirmed
    evidence_level: Mapped[str] = mapped_column(String(30), default="single_report")
    # confirmed_fixed | partially_fixed | under_investigation | unresolved | unknown
    resolution_status: Mapped[str] = mapped_column(String(30), default="unknown")
    fixed_in_version: Mapped[str | None] = mapped_column(String(100))
    official_ack: Mapped[bool] = mapped_column(Boolean, default=False)
    report_count: Mapped[int] = mapped_column(Integer, default=0)
    independent_reporters: Mapped[int] = mapped_column(Integer, default=0)
    reproducible_reports: Mapped[int] = mapped_column(Integer, default=0)
    positive_reports: Mapped[int] = mapped_column(Integer, default=0)
    centroid: Mapped[list | None] = mapped_column(JSONType)
    first_seen: Mapped[datetime | None] = mapped_column()
    last_seen: Mapped[datetime | None] = mapped_column()
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    classification: Mapped[IssueClassification | None] = relationship()
    reports: Mapped[list[CommunityReport]] = relationship(back_populates="issue", foreign_keys="CommunityReport.issue_id")
    resolutions: Mapped[list[OfficialResolution]] = relationship(back_populates="issue", order_by="OfficialResolution.observed_at")


class CommunityReport(Base):
    __tablename__ = "community_reports"
    __table_args__ = (
        UniqueConstraint("source_id", "external_id"),
        Index("ix_reports_content_hash", "content_hash"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("report_sources.id"))
    external_id: Mapped[str] = mapped_column(String(200))
    thread_id: Mapped[str | None] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(800))
    title: Mapped[str] = mapped_column(String(500))
    body_excerpt: Mapped[str | None] = mapped_column(Text)
    author_hash: Mapped[str | None] = mapped_column(String(64))
    published_at: Mapped[datetime | None] = mapped_column()
    first_observed_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_observed_at: Mapped[datetime] = mapped_column(default=utcnow)
    content_hash: Mapped[str] = mapped_column(String(64))
    engagement: Mapped[dict | None] = mapped_column(JSONType)  # stored, never used as proof
    tracker_status: Mapped[str | None] = mapped_column(String(60))
    tracker_fixed_in: Mapped[str | None] = mapped_column(String(100))
    tracker_importance: Mapped[str | None] = mapped_column(String(30))
    labels: Mapped[list | None] = mapped_column(JSONType)
    crosspost_of: Mapped[str | None] = mapped_column(String(300))
    # Extracted attributes
    category: Mapped[str | None] = mapped_column(String(40))
    severity: Mapped[str | None] = mapped_column(String(10))
    sentiment: Mapped[str] = mapped_column(String(10), default="problem")  # problem | works | neutral
    # speculation | individual_complaint | reproducible | vendor_confirmed | resolved
    evidence_type: Mapped[str] = mapped_column(String(30), default="individual_complaint")
    reproducible: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    hardware_families: Mapped[list | None] = mapped_column(JSONType)
    hardware_models: Mapped[list | None] = mapped_column(JSONType)
    hardware_ids: Mapped[list | None] = mapped_column(JSONType)
    laptop_mentions: Mapped[list | None] = mapped_column(JSONType)
    os_mentions: Mapped[list | None] = mapped_column(JSONType)
    version_mentions: Mapped[dict | None] = mapped_column(JSONType)
    extraction_method: Mapped[str] = mapped_column(String(20), default="rules")
    embedding: Mapped[list | None] = mapped_column(JSONType)
    embedding_backend: Mapped[str | None] = mapped_column(String(40))
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("community_reports.id", ondelete="SET NULL"))
    duplicate_reason: Mapped[str | None] = mapped_column(String(40))
    issue_id: Mapped[int | None] = mapped_column(ForeignKey("issues.id", ondelete="SET NULL"), index=True)
    processed: Mapped[bool] = mapped_column(Boolean, default=False)

    source: Mapped[ReportSource] = relationship()
    issue: Mapped[Issue | None] = relationship(back_populates="reports", foreign_keys=[issue_id])


class ReportQueryLink(Base):
    """Which search query (scoped to an update context) surfaced which report."""

    __tablename__ = "report_query_links"
    __table_args__ = (UniqueConstraint("query_key", "report_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_key: Mapped[str] = mapped_column(String(300), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("community_reports.id", ondelete="CASCADE"))


class CollectorRun(Base):
    __tablename__ = "collector_runs"
    __table_args__ = (Index("ix_collector_runs_lookup", "source_key", "query_key", "finished_at"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_key: Mapped[str] = mapped_column(String(50))
    query_key: Mapped[str] = mapped_column(String(300))
    # ok | unavailable | error | rate_limited
    status: Mapped[str] = mapped_column(String(20))
    message: Mapped[str | None] = mapped_column(Text)
    items: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(default=utcnow)
    finished_at: Mapped[datetime] = mapped_column(default=utcnow)


# --------------------------------------------------------------------------- matching & risk


class HardwareCompatibilityRecord(Base):
    __tablename__ = "hardware_compatibility"
    __table_args__ = (UniqueConstraint("device_update_id", "issue_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    device_update_id: Mapped[int] = mapped_column(ForeignKey("device_updates.id", ondelete="CASCADE"))
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"))
    match_level: Mapped[str] = mapped_column(String(30))
    version_match: Mapped[str] = mapped_column(String(30))
    weight: Mapped[float] = mapped_column(Float)
    matched_attributes: Mapped[dict | None] = mapped_column(JSONType)
    explanation: Mapped[str] = mapped_column(Text)
    computed_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    issue: Mapped[Issue] = relationship()


class RiskAssessment(Base):
    __tablename__ = "risk_assessments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_update_id: Mapped[int] = mapped_column(ForeignKey("device_updates.id", ondelete="CASCADE"), index=True)
    risk_score: Mapped[float] = mapped_column(Float)
    confidence_score: Mapped[float] = mapped_column(Float)
    # Independent security-urgency axis (cost of delaying). Defaults keep older rows valid.
    security_urgency_score: Mapped[float] = mapped_column(Float, default=0.0)
    security_urgency_level: Mapped[str] = mapped_column(String(20), default="low")
    security_urgency_factors: Mapped[dict | None] = mapped_column(JSONType)
    evidence_state: Mapped[str | None] = mapped_column(String(60))
    risk_level: Mapped[str] = mapped_column(String(20))
    recommendation: Mapped[str] = mapped_column(String(30))
    risk_factors: Mapped[dict] = mapped_column(JSONType)
    confidence_factors: Mapped[dict] = mapped_column(JSONType)
    weights: Mapped[dict] = mapped_column(JSONType)
    explanation: Mapped[dict] = mapped_column(JSONType)
    coverage: Mapped[dict] = mapped_column(JSONType)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    device_update: Mapped[DeviceUpdate] = relationship(back_populates="assessments")
    evidence: Mapped[list[AssessmentEvidence]] = relationship(back_populates="assessment", cascade="all, delete-orphan")


class AssessmentEvidence(Base):
    __tablename__ = "assessment_evidence"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("risk_assessments.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))  # issue | report | resolution | release | positive
    issue_id: Mapped[int | None] = mapped_column(ForeignKey("issues.id", ondelete="SET NULL"))
    report_id: Mapped[int | None] = mapped_column(ForeignKey("community_reports.id", ondelete="SET NULL"))
    resolution_id: Mapped[int | None] = mapped_column(ForeignKey("official_resolutions.id", ondelete="SET NULL"))
    weight: Mapped[float] = mapped_column(Float, default=0.0)
    note: Mapped[str | None] = mapped_column(Text)

    assessment: Mapped[RiskAssessment] = relationship(back_populates="evidence")


class RiskHistory(Base):
    __tablename__ = "risk_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_update_id: Mapped[int] = mapped_column(ForeignKey("device_updates.id", ondelete="CASCADE"), index=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("risk_assessments.id", ondelete="CASCADE"))
    previous_assessment_id: Mapped[int | None] = mapped_column(ForeignKey("risk_assessments.id", ondelete="SET NULL"))
    risk_score: Mapped[float] = mapped_column(Float)
    confidence_score: Mapped[float] = mapped_column(Float)
    security_urgency_score: Mapped[float] = mapped_column(Float, default=0.0)
    risk_level: Mapped[str] = mapped_column(String(20))
    recommendation: Mapped[str] = mapped_column(String(30))
    previous_risk_score: Mapped[float | None] = mapped_column(Float)
    previous_recommendation: Mapped[str | None] = mapped_column(String(30))
    previous_security_urgency_score: Mapped[float | None] = mapped_column(Float)
    change_reasons: Mapped[list] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class OfficialResolution(Base):
    """Append-only log of official status for an issue."""

    __tablename__ = "official_resolutions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    issue_id: Mapped[int] = mapped_column(ForeignKey("issues.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(30))
    previous_status: Mapped[str | None] = mapped_column(String(30))
    fixed_in_version: Mapped[str | None] = mapped_column(String(100))
    method: Mapped[str] = mapped_column(String(40))  # tracker_status | release_fix_list | release_notes_match | manual
    source_name: Mapped[str] = mapped_column(String(200))
    source_url: Mapped[str | None] = mapped_column(String(800))
    note: Mapped[str | None] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(default=utcnow)

    issue: Mapped[Issue] = relationship(back_populates="resolutions")


# --------------------------------------------------------------------------- notifications


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), index=True)
    device_update_id: Mapped[int | None] = mapped_column(ForeignKey("device_updates.id", ondelete="CASCADE"))
    # critical_warning | new_regression | became_risky | issue_fixed | new_update
    kind: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column()


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True)
    critical_warning: Mapped[bool] = mapped_column(Boolean, default=True)
    new_regression: Mapped[bool] = mapped_column(Boolean, default=True)
    became_risky: Mapped[bool] = mapped_column(Boolean, default=True)
    issue_fixed: Mapped[bool] = mapped_column(Boolean, default=True)
    new_update: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
