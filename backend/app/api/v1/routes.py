from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.deps import current_device, jobs, owned_device, rate_limit_assess, rate_limit_register, require_admin
from app.db.models import (
    CollectorRun,
    CommunityReport,
    Device,
    DeviceUpdate,
    HardwareCompatibilityRecord,
    Issue,
    Notification,
    OfficialResolution,
    ReportSource,
    RiskAssessment,
    RiskHistory,
    UpdateRelease,
    User,
    utcnow,
)
from app.db.session import get_db
from app.schemas.api import (
    AckRequest,
    JobOut,
    MarkRequest,
    NotificationOut,
    NotificationPrefs,
    Page,
    ProfileStored,
    RegisterRequest,
    RegisterResponse,
    ResolutionRequest,
    UpdatesResponse,
)
from app.schemas.profile import MatchingProfile
from app.services.devices import register_device, store_profile
from app.services.discovery.manual import manual_checks
from app.services.jobs import JobCapacityError, JobManager
from app.services.notifications import preferences
from app.services.resolution import apply_status

router = APIRouter(prefix="/api/v1")

# --------------------------------------------------------------------------- serializers


def _assessment_summary(a: RiskAssessment | None) -> dict | None:
    if a is None:
        return None
    expl = a.explanation or {}
    return {
        "id": a.id,
        "risk_score": a.risk_score,
        "confidence_score": a.confidence_score,
        "security_urgency_score": getattr(a, "security_urgency_score", None) or expl.get("security_urgency_score") or 0.0,
        "risk_level": a.risk_level,
        "confidence_level": expl.get("confidence_level"),
        "security_urgency_level": getattr(a, "security_urgency_level", None) or expl.get("security_urgency_level"),
        "evidence_state": getattr(a, "evidence_state", None) or expl.get("evidence_state"),
        "recommendation": a.recommendation,
        "summary": expl.get("summary", ""),
        "created_at": a.created_at,
    }


def _update_summary(du: DeviceUpdate, a: RiskAssessment | None) -> dict:
    rel = du.release
    return {
        "id": du.id,
        "component_type": rel.component_type,
        "component_label": du.component_label,
        "product": rel.product,
        "vendor": rel.vendor.name if rel.vendor else None,
        "current_version": du.current_version,
        "target_version": du.target_version,
        "release_date": rel.release_date,
        "status": du.status,
        "user_mark": du.user_mark,
        "verification": rel.verification,
        "official_url": rel.official_url,
        "install_url": rel.install_url,
        "source_key": rel.source_key,
        "assessment": _assessment_summary(a),
    }


def _current(db: Session, du_ids: list[int]) -> dict[int, RiskAssessment]:
    if not du_ids:
        return {}
    rows = db.scalars(select(RiskAssessment).where(RiskAssessment.device_update_id.in_(du_ids), RiskAssessment.is_current.is_(True)))
    return {a.device_update_id: a for a in rows}


def _device_update(db: Session, device: Device, du_id: int) -> DeviceUpdate:
    du = db.get(DeviceUpdate, du_id)
    if du is None or du.device_id != device.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "update not found")
    return du


def _issue_dict(issue: Issue) -> dict:
    return {
        "id": issue.id,
        "title": issue.title,
        "summary": issue.summary,
        "category": issue.classification.key if issue.classification else "other",
        "category_label": issue.classification.label if issue.classification else "Other",
        "severity": issue.severity,
        "evidence_level": issue.evidence_level,
        "resolution_status": issue.resolution_status,
        "fixed_in_version": issue.fixed_in_version,
        "official_ack": issue.official_ack,
        "report_count": issue.report_count,
        "independent_reporters": issue.independent_reporters,
        "reproducible_reports": issue.reproducible_reports,
        "positive_reports": issue.positive_reports,
        "hardware_models": issue.hardware_models or [],
        "hardware_families": issue.hardware_families or [],
        "os_mentions": issue.os_mentions or [],
        "version_mentions": issue.version_mentions or {},
        "laptop_mentions": issue.laptop_mentions or [],
        "first_seen": issue.first_seen,
        "last_seen": issue.last_seen,
    }


def _report_dict(r: CommunityReport, s: ReportSource) -> dict:
    return {
        "id": r.id,
        "source": s.key,
        "source_name": s.name,
        "source_kind": s.kind,
        "source_reliability": s.reliability,
        "url": r.url,
        "title": r.title,
        "excerpt": (r.body_excerpt or "")[:400],
        "published_at": r.published_at,
        "sentiment": r.sentiment,
        "category": r.category,
        "severity": r.severity,
        "evidence_type": r.evidence_type,
        "tracker_status": r.tracker_status,
        "duplicate_of_id": r.duplicate_of_id,
        "duplicate_reason": r.duplicate_reason,
        "extraction_method": r.extraction_method,
        "engagement": r.engagement,
    }


# --------------------------------------------------------------------------- devices


@router.post("/devices", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED, tags=["devices"])
def create_device(
    body: RegisterRequest,
    db: Session = Depends(get_db),
    _: None = Depends(rate_limit_register),
):
    device, token = register_device(db, body.platform, body.app_version)
    if body.profile is not None:
        store_profile(db, device, body.profile)
    db.commit()
    return RegisterResponse(device_id=device.id, token=token)


@router.get("/devices/{device_id}", tags=["devices"])
def get_device(device: Device = Depends(owned_device)):
    """Everything the backend stores about this device (for transparency)."""
    return {
        "id": device.id,
        "platform": device.platform,
        "app_version": device.app_version,
        "created_at": device.created_at,
        "profile_updated_at": device.profile_updated_at,
        "last_assessed_at": device.last_assessed_at,
        "matching_profile": device.matching_profile,
        "last_discovery": device.last_discovery,
    }


@router.put("/devices/{device_id}/profile", response_model=ProfileStored, tags=["devices"])
def put_profile(profile: MatchingProfile, device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    device = db.merge(device)
    installed = store_profile(db, device, profile)
    db.commit()
    return ProfileStored(device_id=device.id, stored_at=device.profile_updated_at, newly_installed=[d.id for d in installed])


@router.delete("/devices/{device_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["devices"])
def delete_device(device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    device = db.merge(device)
    user = db.get(User, device.user_id)
    db.delete(device)
    if user is not None and len(user.devices) <= 1:
        db.delete(user)
    db.commit()


@router.post("/devices/{device_id}/assess", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED, tags=["assessment"])
def start_assessment(
    force: bool = False,
    device: Device = Depends(rate_limit_assess),
    jm: JobManager = Depends(jobs),
):
    if not device.matching_profile:
        raise HTTPException(status.HTTP_409_CONFLICT, "upload a profile before requesting an assessment")
    try:
        return jm.submit_assessment(device.id, force=force).public()
    except JobCapacityError as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc


@router.get("/jobs/{job_id}", response_model=JobOut, tags=["assessment"])
def get_job(job_id: str, device: Device = Depends(current_device), jm: JobManager = Depends(jobs)):
    job = jm.get(job_id)
    if job is None or job.device_id != device.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    return job.public()


# --------------------------------------------------------------------------- updates


@router.get("/devices/{device_id}/updates", response_model=UpdatesResponse, tags=["updates"])
def list_updates(
    status_filter: str = Query("pending", alias="status", pattern="^(pending|installed|superseded|all)$"),
    q: str | None = Query(None, max_length=100),
    recommendation: str | None = Query(None, pattern="^(INSTALL|CONDITIONAL|POSTPONE|AVOID|INSUFFICIENT_DATA)$"),
    device: Device = Depends(owned_device),
    db: Session = Depends(get_db),
):
    stmt = select(DeviceUpdate).join(UpdateRelease).where(DeviceUpdate.device_id == device.id)
    if status_filter != "all":
        stmt = stmt.where(DeviceUpdate.status == status_filter)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(DeviceUpdate.component_label).like(like), func.lower(UpdateRelease.product).like(like), func.lower(DeviceUpdate.target_version).like(like)))
    dus = list(db.scalars(stmt.order_by(DeviceUpdate.discovered_at.desc())))
    current = _current(db, [d.id for d in dus])
    items = [_update_summary(d, current.get(d.id)) for d in dus]
    if recommendation:
        items = [i for i in items if i["assessment"] and i["assessment"]["recommendation"] == recommendation]
    checks = []
    if device.matching_profile:
        checks = [c.__dict__ for c in manual_checks(MatchingProfile.model_validate(device.matching_profile))]
    return {
        "items": items,
        "total": len(items),
        "manual_checks": checks,
        "discovery": (device.last_discovery or {}).get("discovery", []),
        "last_assessed_at": device.last_assessed_at,
    }


@router.get("/devices/{device_id}/updates/{du_id}", tags=["updates"])
def get_update(du_id: int, device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    du = _device_update(db, device, du_id)
    rel = du.release
    current = _current(db, [du.id]).get(du.id)
    compat = db.scalars(select(HardwareCompatibilityRecord).where(HardwareCompatibilityRecord.device_update_id == du.id).order_by(HardwareCompatibilityRecord.weight.desc())).all()
    compat_out = []
    for c in compat:
        d = _issue_dict(c.issue)
        d.update(match_level=c.match_level, version_match=c.version_match, weight=c.weight, compatibility=c.explanation, matched_attributes=c.matched_attributes)
        compat_out.append(d)
    history = db.scalars(select(RiskHistory).where(RiskHistory.device_update_id == du.id).order_by(RiskHistory.created_at)).all()
    issue_ids = [c.issue_id for c in compat if c.weight >= 0.1][:10]
    reports = []
    if issue_ids:
        rows = db.execute(
            select(CommunityReport, ReportSource)
            .join(ReportSource, CommunityReport.source_id == ReportSource.id)
            .where(CommunityReport.issue_id.in_(issue_ids), CommunityReport.duplicate_of_id.is_(None))
            .order_by(ReportSource.reliability.desc(), CommunityReport.published_at.desc())
            .limit(40)
        ).all()
        reports = [{**_report_dict(r, s), "issue_id": r.issue_id} for r, s in rows]
    return {
        "update": {
            **_update_summary(du, current),
            "release_notes": rel.release_notes,
            "known_issues": rel.known_issues or [],
            "fixed_references": rel.fixed_references or [],
            "supported_os": rel.supported_os or [],
            "supported_hardware": rel.supported_hardware or [],
            "external_id": rel.external_id,
            "extra": rel.extra or {},
            "last_verified_at": rel.last_verified_at,
            "user_note": du.user_note,
            "user_marked_at": du.user_marked_at,
        },
        "assessment": None
        if current is None
        else {
            **_assessment_summary(current),
            "risk_factors": current.risk_factors,
            "confidence_factors": current.confidence_factors,
            "security_urgency_factors": getattr(current, "security_urgency_factors", None) or (current.explanation or {}).get("why_urgency"),
            "weights": current.weights,
            "explanation": current.explanation,
            "coverage": current.coverage,
            "recommendation_detail": (current.explanation or {}).get("recommendation_detail"),
        },
        "compatibility": compat_out,
        "history": [
            {
                "id": h.id,
                "created_at": h.created_at,
                "risk_score": h.risk_score,
                "confidence_score": h.confidence_score,
                "security_urgency_score": getattr(h, "security_urgency_score", None) or 0.0,
                "risk_level": h.risk_level,
                "recommendation": h.recommendation,
                "previous_risk_score": h.previous_risk_score,
                "previous_recommendation": h.previous_recommendation,
                "previous_security_urgency_score": getattr(h, "previous_security_urgency_score", None),
                "reasons": h.change_reasons,
            }
            for h in history
        ],
        "reports": reports,
    }


@router.post("/devices/{device_id}/updates/{du_id}/mark", tags=["updates"])
def mark_update(du_id: int, body: MarkRequest, device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    du = _device_update(db, device, du_id)
    du.user_mark = body.mark
    du.user_note = body.note
    du.user_marked_at = utcnow()
    if body.mark == "installed":
        du.status = "installed"
    db.commit()
    return {"id": du.id, "user_mark": du.user_mark, "status": du.status, "user_marked_at": du.user_marked_at}


# --------------------------------------------------------------------------- community intelligence


@router.get("/devices/{device_id}/issues", response_model=Page, tags=["community"])
def list_issues(
    q: str | None = Query(None, max_length=100),
    severity: str | None = Query(None, pattern="^(low|medium|high|critical)$"),
    match: str | None = Query(None, max_length=30),
    resolution: str | None = Query(None, max_length=30),
    include_not_applicable: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=100),
    device: Device = Depends(owned_device),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(HardwareCompatibilityRecord, DeviceUpdate)
        .join(DeviceUpdate, HardwareCompatibilityRecord.device_update_id == DeviceUpdate.id)
        .where(HardwareCompatibilityRecord.device_id == device.id)
    ).all()
    best: dict[int, tuple[HardwareCompatibilityRecord, DeviceUpdate]] = {}
    for rec, du in rows:
        if rec.issue_id not in best or rec.weight > best[rec.issue_id][0].weight:
            best[rec.issue_id] = (rec, du)
    items = []
    for rec, du in best.values():
        if rec.match_level == "not_applicable" and not include_not_applicable:
            continue
        d = _issue_dict(rec.issue)
        d.update(match_level=rec.match_level, version_match=rec.version_match, weight=rec.weight, compatibility=rec.explanation, update_id=du.id, update_label=f"{du.component_label} {du.target_version}")
        items.append(d)
    if q:
        items = [i for i in items if q.lower() in i["title"].lower()]
    if severity:
        items = [i for i in items if i["severity"] == severity]
    if match:
        items = [i for i in items if i["match_level"] == match]
    if resolution:
        items = [i for i in items if i["resolution_status"] == resolution]
    items.sort(key=lambda i: (-i["weight"], -i["independent_reporters"]))
    start = (page - 1) * page_size
    return {"items": items[start : start + page_size], "total": len(items), "page": page, "page_size": page_size}


@router.get("/issues/{issue_id}", tags=["community"])
def get_issue(issue_id: int, device: Device = Depends(current_device), db: Session = Depends(get_db)):
    issue = db.get(Issue, issue_id)
    if issue is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "issue not found")
    rows = db.execute(
        select(CommunityReport, ReportSource).join(ReportSource, CommunityReport.source_id == ReportSource.id).where(CommunityReport.issue_id == issue.id).order_by(CommunityReport.published_at.desc())
    ).all()
    resolutions = db.scalars(select(OfficialResolution).where(OfficialResolution.issue_id == issue.id).order_by(OfficialResolution.observed_at)).all()
    compat = db.scalars(select(HardwareCompatibilityRecord).where(HardwareCompatibilityRecord.issue_id == issue.id, HardwareCompatibilityRecord.device_id == device.id)).all()
    return {
        **_issue_dict(issue),
        "reports": [_report_dict(r, s) for r, s in rows],
        "resolutions": [
            {
                "status": r.status,
                "previous_status": r.previous_status,
                "fixed_in_version": r.fixed_in_version,
                "method": r.method,
                "source_name": r.source_name,
                "source_url": r.source_url,
                "note": r.note,
                "observed_at": r.observed_at,
            }
            for r in resolutions
        ],
        "compatibility": [{"device_update_id": c.device_update_id, "match_level": c.match_level, "version_match": c.version_match, "weight": c.weight, "explanation": c.explanation, "matched_attributes": c.matched_attributes} for c in compat],
    }


# --------------------------------------------------------------------------- history


@router.get("/devices/{device_id}/history", tags=["history"])
def device_history(device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    dus = {d.id: d for d in db.scalars(select(DeviceUpdate).where(DeviceUpdate.device_id == device.id))}
    series = []
    if dus:
        points: dict[int, list[dict]] = {}
        for a in db.scalars(select(RiskAssessment).where(RiskAssessment.device_update_id.in_(dus)).order_by(RiskAssessment.created_at)):
            points.setdefault(a.device_update_id, []).append(
                {"t": a.created_at, "risk": a.risk_score, "confidence": a.confidence_score, "recommendation": a.recommendation, "level": a.risk_level}
            )
        series = [{"device_update_id": i, "label": f"{dus[i].component_label} {dus[i].target_version}", "status": dus[i].status, "points": p} for i, p in points.items()]
    changes = []
    if dus:
        for h in db.scalars(select(RiskHistory).where(RiskHistory.device_update_id.in_(dus)).order_by(RiskHistory.created_at.desc()).limit(200)):
            du = dus[h.device_update_id]
            changes.append(
                {
                    "id": h.id,
                    "device_update_id": du.id,
                    "label": f"{du.component_label} {du.target_version}",
                    "created_at": h.created_at,
                    "risk_score": h.risk_score,
                    "confidence_score": h.confidence_score,
                    "risk_level": h.risk_level,
                    "recommendation": h.recommendation,
                    "previous_risk_score": h.previous_risk_score,
                    "previous_recommendation": h.previous_recommendation,
                    "reasons": h.change_reasons,
                }
            )
    return {"series": series, "changes": changes}


# --------------------------------------------------------------------------- notifications


@router.get("/devices/{device_id}/notification-preferences", response_model=NotificationPrefs, tags=["notifications"])
def get_prefs(device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    p = preferences(db, device.id)
    db.commit()
    return NotificationPrefs(**{k: getattr(p, k) for k in NotificationPrefs.model_fields})


@router.put("/devices/{device_id}/notification-preferences", response_model=NotificationPrefs, tags=["notifications"])
def put_prefs(body: NotificationPrefs, device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    p = preferences(db, device.id)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return body


@router.get("/devices/{device_id}/notifications", response_model=list[NotificationOut], tags=["notifications"])
def list_notifications(undelivered: bool = False, limit: int = Query(50, ge=1, le=200), device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    stmt = select(Notification).where(Notification.device_id == device.id)
    if undelivered:
        stmt = stmt.where(Notification.delivered_at.is_(None))
    return list(db.scalars(stmt.order_by(Notification.created_at.desc()).limit(limit)))


@router.post("/devices/{device_id}/notifications/ack", tags=["notifications"])
def ack_notifications(body: AckRequest, device: Device = Depends(owned_device), db: Session = Depends(get_db)):
    now = utcnow()
    n = 0
    for note in db.scalars(select(Notification).where(Notification.device_id == device.id, Notification.id.in_(body.ids), Notification.delivered_at.is_(None))):
        note.delivered_at = now
        n += 1
    db.commit()
    return {"acknowledged": n}


# --------------------------------------------------------------------------- sources & catalog


@router.get("/sources", tags=["system"])
def list_sources(device: Device = Depends(current_device), db: Session = Depends(get_db)):
    out = []
    for s in db.scalars(select(ReportSource).order_by(ReportSource.reliability.desc())):
        last = db.scalar(select(CollectorRun).where(CollectorRun.source_key == s.key).order_by(CollectorRun.finished_at.desc()).limit(1))
        last_ok = db.scalar(select(func.max(CollectorRun.finished_at)).where(CollectorRun.source_key == s.key, CollectorRun.status == "ok"))
        reports = db.scalar(select(func.count(CommunityReport.id)).where(CommunityReport.source_id == s.id))
        out.append(
            {
                "key": s.key,
                "name": s.name,
                "kind": s.kind,
                "base_url": s.base_url,
                "reliability": s.reliability,
                "is_official": s.is_official,
                "requires_credentials": s.requires_credentials,
                "last_status": last.status if last else None,
                "last_message": last.message if last else None,
                "last_run_at": last.finished_at if last else None,
                "last_success_at": last_ok,
                "reports": reports,
            }
        )
    return {"community": out, "discovery": (device.last_discovery or {}).get("discovery", [])}


@router.get("/updates", tags=["updates"])
def search_releases(
    q: str | None = Query(None, max_length=100),
    component_type: str | None = Query(None, max_length=40),
    limit: int = Query(50, ge=1, le=200),
    _: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    stmt = select(UpdateRelease)
    if component_type:
        stmt = stmt.where(UpdateRelease.component_type == component_type)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(UpdateRelease.product).like(like), func.lower(UpdateRelease.version).like(like)))
    return [
        {
            "id": r.id,
            "component_type": r.component_type,
            "product": r.product,
            "version": r.version,
            "release_date": r.release_date,
            "verification": r.verification,
            "official_url": r.official_url,
            "source_key": r.source_key,
            "last_verified_at": r.last_verified_at,
        }
        for r in db.scalars(stmt.order_by(UpdateRelease.last_verified_at.desc()).limit(limit))
    ]


@router.post("/admin/resolutions", tags=["system"], dependencies=[Depends(require_admin)])
def manual_resolution(body: ResolutionRequest, db: Session = Depends(get_db)):
    issue = db.get(Issue, body.issue_id)
    if issue is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "issue not found")
    res = apply_status(db, issue, body.status, "manual", body.source_name, body.source_url, body.fixed_in_version, body.note)
    db.commit()
    return {"changed": res is not None, "status": issue.resolution_status, "fixed_in_version": issue.fixed_in_version}
