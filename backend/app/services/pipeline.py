"""End-to-end assessment pipeline for one device.

discover updates → upsert releases / device updates → collect community reports
(TTL-cached per source+query) → dedup + cluster → official resolution → compatibility →
risk + confidence → history → notifications
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.urls import sanitize_release_url
from app.db.models import (
    AssessmentEvidence,
    CollectorRun,
    CommunityReport,
    Device,
    DeviceUpdate,
    HardwareCompatibilityRecord,
    Issue,
    IssueClassification,
    OfficialResolution,
    ReportQueryLink,
    ReportSource,
    RiskAssessment,
    RiskHistory,
    UpdateRelease,
    Vendor,
    utcnow,
)
from app.schemas.profile import MatchingProfile
from app.services.community.base import SearchQuery, SourceInfo, parse_iso
from app.services.community.collectors import STATIC_SOURCES, default_collectors, lookback_date
from app.services.community.queries import build_queries
from app.services.compatibility import (
    DeviceContext,
    IssueView,
    UpdateContext,
    build_device_context,
    evaluate,
)
from app.services.devices import at_least, installed_version
from app.services.discovery.base import UpdateCandidate
from app.services.discovery.registry import DiscoveryRegistry, DiscoveryResult
from app.services.discovery.windows import known_issue_status, windows_major
from app.services.http import HttpClient, RateLimited, SourceUnavailable
from app.services.nlp import taxonomy as tx
from app.services.nlp.extraction import RawReport
from app.services.nlp.llm import LlmRefiner
from app.services.nlp.similarity import Embedder, get_embedder
from app.services.notifications import emit, transitions
from app.services.processing import ReportProcessor
from app.services.resolution import apply_status
from app.services.risk.config import RiskConfig
from app.services.risk.engine import AssessmentInput, IssueEvidence, PositiveEvidence, assess
from app.services.risk.history import change_reasons, is_significant
from app.services.risk.source_status import (
    SourceCoverage,
    SourceSearchResult,
    classify_legacy,
    legacy_from_result,
    retry_eligible,
)
from app.services.versioning import aware, compare_versions

log = logging.getLogger(__name__)

# Source kinds used when recording coverage without a collector info object.
_SOURCE_KINDS: dict[str, str] = {
    "windows_release_health": "official",
    "bodhi_feedback": "release_feedback",
}


@dataclass
class UpdateCoverage:
    """Tracks per-source search outcomes for one update assessment.

    Distinguishes successful empty searches from unavailable/failed sources.
    """

    sources: dict[str, dict] = field(default_factory=dict)
    _rich: SourceCoverage = field(default_factory=SourceCoverage)

    def record(
        self,
        key: str,
        name: str,
        status: str,
        message: str | None = None,
        items: int = 0,
        cached: bool = False,
        *,
        kind: str | None = None,
        stale: bool = False,
        http_status: int | None = None,
        search_query: str | None = None,
        last_success_at=None,
    ) -> None:
        cur = self.sources.get(key)
        total_items = items + (cur or {}).get("items", 0)
        result_status = classify_legacy(status, items=total_items if status == "ok" else items, message=message, stale=stale)
        self._rich.record(
            SourceSearchResult(
                source_id=key,
                source_name=name,
                result_status=result_status,
                result_count=items,
                error_detail=message,
                cached=cached,
                stale=stale or result_status == "STALE_DATA",
                kind=kind or _SOURCE_KINDS.get(key),
                http_status=http_status,
                search_query=search_query,
                retry_eligible=retry_eligible(result_status),
                last_success_at=last_success_at,
                searched_at=utcnow(),
            )
        )
        # Keep legacy dict shape for API clients.
        rank = {"ok": 3, "rate_limited": 2, "error": 1, "unavailable": 0}
        if cur is None or rank.get(status, 0) > rank.get(cur["status"], 0):
            self.sources[key] = {
                "name": name,
                "status": status,
                "result_status": result_status,
                "message": message,
                "items": total_items,
                "cached": cached,
                "stale": stale or result_status == "STALE_DATA",
                "kind": kind or _SOURCE_KINDS.get(key),
                "retry_eligible": retry_eligible(result_status),
            }
        else:
            cur["items"] = total_items
            if status == "ok":
                cur["result_status"] = result_status

    def as_dict(self) -> dict:
        rich = self._rich.summary()
        # Merge legacy keys with rich buckets; expose one canonical source status shape.
        sources: dict[str, dict] = {}
        for k, legacy in self.sources.items():
            rich_src = rich["sources"].get(k, {})
            merged = {**legacy, **rich_src}
            result_status = merged.get("result_status") or classify_legacy(
                merged.get("status", "unavailable"),
                items=int(merged.get("items") or merged.get("result_count") or 0),
                message=merged.get("message") or merged.get("error_detail"),
                stale=bool(merged.get("stale")),
            )
            result_count = int(merged.get("result_count") if merged.get("result_count") is not None else merged.get("items") or 0)
            error_reason = None
            if result_status not in ("SUCCESS_WITH_RESULTS", "SUCCESS_NO_RESULTS", "PARTIAL_RESULTS", "STALE_DATA"):
                error_reason = merged.get("message") or merged.get("error_detail")
            elif result_status == "SUCCESS_NO_RESULTS":
                error_reason = None
            sources[k] = {
                **merged,
                "name": merged.get("name") or merged.get("source_name") or k,
                "source_name": merged.get("source_name") or merged.get("name") or k,
                "source_type": merged.get("kind")
                or ("official_release" if k.startswith("release:") else "community"),
                "kind": merged.get("kind") or ("official_release" if k.startswith("release:") else None),
                "applicable_status": "unsupported" if result_status == "UNSUPPORTED" else "applicable",
                "search_status": result_status,
                "result_status": result_status,
                "status": merged.get("status") or legacy_from_result(result_status),
                "result_count": result_count,
                "items": result_count,
                "last_successful_search": merged.get("last_success_at") or merged.get("last_successful_search"),
                "last_success_at": merged.get("last_success_at") or merged.get("last_successful_search"),
                "error_reason": error_reason,
                "message": merged.get("message") if merged.get("message") is not None else error_reason,
            }
        return {
            "applicable": rich["applicable"],
            "succeeded": rich["succeeded"],
            "with_results": rich["with_results"],
            "no_results": rich["no_results"],
            "unavailable": rich["unavailable"],
            "stale": rich["stale"],
            "unsupported": rich["unsupported"],
            "community_succeeded": rich["community_succeeded"],
            "coverage_ratio": rich["coverage_ratio"],
            "sources": sources,
        }


@dataclass
class AssessSummary:
    device_id: str
    discovery: list[dict]
    manual_checks: list[dict]
    assessed: int
    notifications: int
    newly_installed: list[int] = field(default_factory=list)


def seed_reference_data(db: Session, collectors: list) -> None:
    infos: list[SourceInfo] = [c.info for c in collectors] + list(STATIC_SOURCES)
    for info in infos:
        row = db.scalar(select(ReportSource).where(ReportSource.key == info.key))
        if row is None:
            row = ReportSource(key=info.key)
            db.add(row)
        row.name, row.kind, row.base_url = info.name, info.kind, info.base_url
        row.reliability, row.is_official, row.requires_credentials = info.reliability, info.is_official, info.requires_credentials
    for cat in tx.ISSUE_CATEGORIES:
        row = db.scalar(select(IssueClassification).where(IssueClassification.key == cat.key))
        if row is None:
            db.add(IssueClassification(key=cat.key, label=cat.label, default_severity=cat.default_severity))
    db.flush()


class Pipeline:
    def __init__(
        self,
        settings: Settings,
        http: HttpClient | None = None,
        registry: DiscoveryRegistry | None = None,
        collectors: list | None = None,
        embedder: Embedder | None = None,
        refiner: LlmRefiner | None = None,
    ):
        self.settings = settings
        self.http = http or HttpClient(settings)
        self.registry = registry or DiscoveryRegistry(settings)
        self.collectors = collectors if collectors is not None else default_collectors(settings)
        self.embedder = embedder or get_embedder(settings.embedding_backend, settings.embedding_model)
        self.processor = ReportProcessor(settings, self.embedder, refiner if refiner is not None else LlmRefiner(settings))
        self.risk_cfg = RiskConfig.from_overrides(settings.risk_weights)

    # ------------------------------------------------------------------ public

    def assess_device(self, db: Session, device: Device, force_refresh: bool = False) -> AssessSummary:
        if not device.matching_profile:
            raise ValueError("device has no profile; upload a scan first")
        seed_reference_data(db, self.collectors)
        profile = MatchingProfile.model_validate(device.matching_profile)
        ctx = build_device_context(profile)

        discovery = self.registry.discover(profile, self.http)
        pairs, new_ids = self._sync_updates(db, device, profile, discovery)
        status_by_source = {s.source_key: s for s in discovery.statuses}

        winrh_key = self._windows_known_issues(db, profile)

        work: list[tuple[DeviceUpdate, list[str], UpdateCoverage]] = []
        for du, cand in pairs:
            if du.status != "pending":
                continue
            cov = UpdateCoverage()
            src = status_by_source.get(cand.source_key)
            if src:
                cov.record(f"release:{src.source_key}", f"{src.name} (official release data)", src.status, src.message, src.items)
            keys = [self._release_key(du.release)]
            if cand.feedback:
                self.processor.ingest(db, cand.feedback, keys[0])
                cov.record(cand.feedback[0].source_key, "Fedora Bodhi tester feedback", "ok", None, len(cand.feedback))
            queries = build_queries(du.release.component_type, du.target_version, du.current_version, du.release.external_id, ctx, lookback_date(self.settings))
            for q in queries:
                keys.append(q.key)
                self._collect(db, q, cov, force_refresh)
            if winrh_key and du.release.component_type.startswith("windows-"):
                keys.append(winrh_key[0])
                cov.record("windows_release_health", "Windows release health (Microsoft Graph)", winrh_key[1], winrh_key[2])
            elif profile.os.family == "windows" and du.release.component_type.startswith("windows-"):
                ok, reason = self.registry.release_health.available()
                cov.record("windows_release_health", "Windows release health (Microsoft Graph)", "unavailable", reason)
            work.append((du, keys, cov))
            db.flush()

        self.processor.process_pending(db)
        if winrh_key:
            self._apply_known_issue_statuses(db)
        db.flush()

        notes = 0
        for du, keys, cov in work:
            notes += self._assess_update(db, du, keys, cov, ctx, profile, du.id in new_ids)
        device.last_assessed_at = utcnow()
        db.flush()
        return AssessSummary(
            device_id=device.id,
            discovery=[s.__dict__ for s in discovery.statuses],
            manual_checks=[m.__dict__ for m in discovery.manual_checks],
            assessed=len(work),
            notifications=notes,
        )

    # ------------------------------------------------------------------ updates

    @staticmethod
    def _release_key(rel: UpdateRelease) -> str:
        return f"release:{rel.id}"

    def _sync_updates(self, db: Session, device: Device, profile: MatchingProfile, discovery: DiscoveryResult):
        pairs: list[tuple[DeviceUpdate, UpdateCandidate]] = []
        new_ids: set[int] = set()
        seen: set[int] = set()
        for cand in discovery.candidates:
            vendor = db.scalar(select(Vendor).where(Vendor.slug == cand.vendor_slug))
            if vendor is None:
                vendor = Vendor(slug=cand.vendor_slug, name=cand.vendor_name)
                db.add(vendor)
                db.flush()
            rel = db.scalar(select(UpdateRelease).where(UpdateRelease.source_key == cand.source_key, UpdateRelease.product == cand.product[:200], UpdateRelease.version == cand.version[:100]))
            if rel is None:
                rel = UpdateRelease(source_key=cand.source_key, product=cand.product[:200], version=cand.version[:100], component_type=cand.component_type)
                db.add(rel)
            rel.vendor = vendor
            rel.external_id = cand.external_id
            rel.release_date = cand.release_date or rel.release_date
            rel.release_notes = cand.release_notes
            rel.known_issues = cand.known_issues or None
            rel.fixed_references = cand.fixed_references or None
            rel.supported_hardware = cand.supported_hardware or None
            rel.supported_os = cand.supported_os or None
            rel.official_url = sanitize_release_url(cand.official_url)
            rel.install_url = sanitize_release_url(cand.install_url)
            rel.verification = cand.verification
            rel.extra = cand.extra or None
            rel.last_verified_at = utcnow()
            db.flush()
            du = db.scalar(select(DeviceUpdate).where(DeviceUpdate.device_id == device.id, DeviceUpdate.update_release_id == rel.id))
            if du is None:
                du = DeviceUpdate(device_id=device.id, update_release_id=rel.id, component_label=cand.component_label[:200], target_version=cand.version[:100], status="pending")
                db.add(du)
                db.flush()
                new_ids.add(du.id)
            du.current_version = cand.current_version
            if du.status == "superseded":
                du.status = "pending"
            pairs.append((du, cand))
            seen.add(du.id)

        ok_sources = {s.source_key for s in discovery.statuses if s.status == "ok"}
        for du in db.scalars(select(DeviceUpdate).join(UpdateRelease).where(DeviceUpdate.device_id == device.id, DeviceUpdate.status == "pending")):
            if du.id in seen or du.release.source_key not in ok_sources:
                continue
            newer = any(
                c.component_type == du.release.component_type and c.component_label == du.component_label and _newer(c.version, du.target_version)
                for _, c in pairs
            )
            du.status = "superseded" if newer else "installed" if self._installed(profile, du) else "superseded"
        return pairs, new_ids

    @staticmethod
    def _installed(profile: MatchingProfile, du: DeviceUpdate) -> bool:
        v = installed_version(profile, du.release.component_type, du.component_label)
        return bool(v and at_least(du.release.component_type, v, du.target_version))

    # ------------------------------------------------------------------ collection

    def _collect(self, db: Session, q: SearchQuery, cov: UpdateCoverage, force: bool) -> None:
        ttl = timedelta(minutes=self.settings.query_cache_ttl_minutes)
        for col in self.collectors:
            if not col.applies_to(q):
                continue
            info = col.info
            ok, reason = col.available()
            if not ok:
                cov.record(info.key, info.name, "unavailable", reason, kind=info.kind)
                db.add(CollectorRun(source_key=info.key, query_key=q.key[:300], status="unavailable", message=(reason or "")[:500]))
                continue
            if not force:
                last = db.scalar(
                    select(CollectorRun)
                    .where(CollectorRun.source_key == info.key, CollectorRun.query_key == q.key)
                    .order_by(CollectorRun.finished_at.desc())
                    .limit(1)
                )
                if last and last.status == "ok" and aware(last.finished_at) > utcnow() - ttl:
                    cov.record(
                        info.key,
                        info.name,
                        "ok",
                        None,
                        last.items,
                        cached=True,
                        kind=info.kind,
                        search_query=q.terms,
                        last_success_at=aware(last.finished_at),
                    )
                    continue
            run = CollectorRun(source_key=info.key, query_key=q.key[:300], status="ok", started_at=utcnow())
            try:
                reports = col.collect(q, self.http, self.settings.max_results_per_query)
                self.processor.ingest(db, reports, q.key[:300])
                run.items = len(reports)
            except SourceUnavailable as exc:
                run.status, run.message = "unavailable", str(exc)[:500]
            except RateLimited as exc:
                run.status, run.message = "rate_limited", str(exc)[:500]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                log.warning("collector %s failed for %r: %s", info.key, q.terms, exc)
                run.status, run.message = "error", f"{exc.__class__.__name__}: {exc}"[:500]
            run.finished_at = utcnow()
            db.add(run)
            cov.record(
                info.key,
                info.name,
                run.status,
                run.message,
                run.items,
                kind=info.kind,
                search_query=q.terms,
                last_success_at=aware(run.finished_at) if run.status == "ok" else None,
            )

    def _windows_known_issues(self, db: Session, profile: MatchingProfile) -> tuple[str, str, str | None] | None:
        rh = self.registry.release_health
        if not rh.applies_to(profile):
            return None
        ok, reason = rh.available()
        if not ok:
            return None
        key = f"winrh|{windows_major(profile.os.build)}|{(profile.os.display_version or '').upper()}"
        try:
            items = rh.known_issues(profile, self.http)
        except (SourceUnavailable, RateLimited, httpx.HTTPError, ValueError, KeyError) as exc:
            return key, "unavailable" if isinstance(exc, SourceUnavailable) else "error", str(exc)[:300]
        reports = [
            RawReport(
                source_key="windows_release_health",
                external_id=str(ki["id"]),
                url=ki["url"],
                title=ki.get("title") or "Windows known issue",
                body=f"Windows {windows_major(profile.os.build)} {ki.get('description') or ''}",
                published_at=parse_iso(ki.get("start")),
                tracker_status=ki.get("status"),
            )
            for ki in items
            if ki.get("id")
        ]
        self.processor.ingest(db, reports, key)
        return key, "ok", None

    def _apply_known_issue_statuses(self, db: Session) -> None:
        src = db.scalar(select(ReportSource).where(ReportSource.key == "windows_release_health"))
        if src is None:
            return
        for r in db.scalars(select(CommunityReport).where(CommunityReport.source_id == src.id, CommunityReport.issue_id.is_not(None))):
            issue = db.get(Issue, r.issue_id)
            if issue is not None:
                issue.official_ack = True
                issue.evidence_level = "vendor_confirmed"
                apply_status(db, issue, known_issue_status(r.tracker_status), "vendor_known_issue", "Windows release health", r.url, note=f"Microsoft status: {r.tracker_status}")

    # ------------------------------------------------------------------ assessment

    def _assess_update(self, db: Session, du: DeviceUpdate, keys: list[str], cov: UpdateCoverage, ctx: DeviceContext, profile: MatchingProfile, is_new: bool) -> int:
        rel = du.release
        report_ids = select(ReportQueryLink.report_id).where(ReportQueryLink.query_key.in_(keys))
        rows = db.execute(
            select(CommunityReport, ReportSource)
            .join(ReportSource, CommunityReport.source_id == ReportSource.id)
            .where(CommunityReport.id.in_(report_ids))
        ).all()
        uctx = UpdateContext(rel.component_type, du.target_version, du.current_version, rel.external_id)
        fixed_bug_ids = {str(r.get("id")) for r in (rel.fixed_references or []) if r.get("tracker") == "rhbz"}

        issue_ids = sorted({r.issue_id for r, _ in rows if r.issue_id})
        evidences: list[IssueEvidence] = []
        for issue in db.scalars(select(Issue).where(Issue.id.in_(issue_ids))) if issue_ids else []:
            members = db.execute(
                select(CommunityReport, ReportSource).join(ReportSource, CommunityReport.source_id == ReportSource.id).where(CommunityReport.issue_id == issue.id, CommunityReport.duplicate_of_id.is_(None))
            ).all()
            if not members:
                continue
            view = _issue_view(issue, members)
            res = evaluate(ctx, view, uctx)
            rec = db.scalar(select(HardwareCompatibilityRecord).where(HardwareCompatibilityRecord.device_update_id == du.id, HardwareCompatibilityRecord.issue_id == issue.id))
            if rec is None:
                rec = HardwareCompatibilityRecord(device_id=du.device_id, device_update_id=du.id, issue_id=issue.id)
                db.add(rec)
            rec.match_level, rec.version_match, rec.weight = res.match_level, res.version_match, res.weight
            rec.matched_attributes, rec.explanation = res.matched_attributes, res.explanation
            rec.computed_at = utcnow()
            fixed_by_this = bool(fixed_bug_ids & {r.external_id for r, s in members if s.key == "rhbz"})
            evidences.append(
                IssueEvidence(
                    issue_id=issue.id,
                    title=issue.title,
                    category=issue.classification.key if issue.classification else "other",
                    severity=issue.severity,
                    evidence_level=issue.evidence_level,
                    resolution_status=issue.resolution_status,
                    official_ack=issue.official_ack,
                    independent_reporters=issue.independent_reporters,
                    report_count=issue.report_count,
                    reproducible_reports=issue.reproducible_reports,
                    last_seen=aware(issue.last_seen) if issue.last_seen else None,
                    source_reliability=sum(s.reliability for _, s in members) / len(members),
                    match_level=res.match_level,
                    version_match=res.version_match,
                    match_weight=res.match_weight,
                    version_factor=res.version_factor,
                    compat_explanation=res.explanation,
                    fixed_in_version=issue.fixed_in_version,
                    fixed_in_target=res.version_match == "fixed_before_target",
                    fixed_by_this_update=fixed_by_this,
                    hardware=sorted(set(issue.hardware_models or []) | set(issue.hardware_families or [])),
                    sources=[r.url for r, _ in sorted(members, key=lambda m: -m[1].reliability)[:5]],
                    lifecycle=_issue_lifecycle(issue.resolution_status, fixed_by_this or res.version_match == "fixed_before_target"),
                )
            )

        positives = []
        for r, s in rows:
            if r.sentiment != "works" or r.duplicate_of_id is not None:
                continue
            pv = evaluate(ctx, IssueView(r.hardware_models or [], r.hardware_families or [], r.hardware_ids or [], r.laptop_mentions or [], r.os_mentions or [], r.version_mentions or {}, f"{r.title} {r.body_excerpt or ''}"), uctx)
            if pv.match_level != "not_applicable":
                positives.append(PositiveEvidence(s.reliability, pv.match_weight, aware(r.published_at) if r.published_at else None))

        coverage = cov.as_dict()
        reliab = [db.scalar(select(ReportSource.reliability).where(ReportSource.key == k)) for k, v in cov.sources.items() if v["status"] == "ok"]
        reliab = [x for x in reliab if x is not None] or [0.8 if coverage["succeeded"] else 0.0]
        scope = tx.COMPONENT_SCOPES.get(rel.component_type, set())
        in_scope = ctx.in_scope(scope)
        quality = (sum(1 for c in in_scope if c.model_key) / len(in_scope)) if in_scope else 0.5
        last_runs = [aware(x) for x in db.scalars(select(CollectorRun.finished_at).where(CollectorRun.query_key.in_(keys), CollectorRun.status == "ok"))]
        product_l = (rel.product or "").lower()
        label_l = (getattr(du, "component_label", None) or rel.component_type or "").lower()
        is_dbx = "dbx" in product_l or "dbx" in label_l or ("uefi" in product_l and "revocation" in product_l)
        is_security = (
            rel.component_type in ("windows-cumulative", "windows-security", "system-firmware")
            or "security" in product_l
            or is_dbx
        )
        for ev in evidences:
            if ev.category in ("security", "privilege_escalation", "remote_code_execution", "vulnerability"):
                ev.is_security = True
        secure_boot = getattr(profile, "secure_boot_enabled", None)

        result = assess(
            AssessmentInput(
                component_type=rel.component_type,
                target_version=du.target_version,
                release_date=aware(rel.release_date) if rel.release_date else None,
                release_verified=rel.verification == "verified",
                issues=evidences,
                positives=positives,
                sources_applicable=coverage["applicable"],
                sources_succeeded=coverage["succeeded"],
                source_reliability_avg=sum(reliab) / len(reliab),
                profile_quality=0.5 + 0.5 * quality,
                versions_known=du.current_version is not None,
                now=utcnow(),
                last_collected_at=max(last_runs) if last_runs else None,
                community_sources_succeeded=coverage.get("community_succeeded")
                or sum(
                    1
                    for k, v in cov.sources.items()
                    if v["status"] == "ok" and not k.startswith("release:") and (v.get("kind") or "") != "news"
                ),
                sources_with_results=coverage.get("with_results", 0),
                sources_no_results=coverage.get("no_results", 0),
                sources_unavailable=coverage.get("unavailable", 0),
                sources_stale=coverage.get("stale", 0),
                is_security_update=is_security,
                secure_boot_enabled=secure_boot,
                product=rel.product or "",
                component_label=getattr(du, "component_label", None) or rel.component_type or "",
                installed_version=du.current_version,
            ),
            self.risk_cfg,
        )

        prev = db.scalar(select(RiskAssessment).where(RiskAssessment.device_update_id == du.id, RiskAssessment.is_current.is_(True)))
        new = RiskAssessment(
            device_update_id=du.id,
            risk_score=result.risk_score,
            confidence_score=result.confidence_score,
            security_urgency_score=result.security_urgency_score if result.security_urgency_score is not None else 0.0,
            security_urgency_level=result.security_urgency_level,
            security_urgency_factors=result.urgency_factors,
            evidence_state=result.evidence_state,
            risk_level=result.risk_level,
            recommendation=result.recommendation,
            risk_factors=result.risk_factors,
            confidence_factors=result.confidence_factors,
            weights={
                "risk": self.risk_cfg.risk_weights,
                "confidence": self.risk_cfg.confidence_weights,
                "urgency": self.risk_cfg.urgency_weights,
                "model_kind": "heuristic",
                "scoring_version": result.explanation.get("scoring_version"),
            },
            explanation=result.explanation,
            coverage=coverage,
        )
        db.add(new)
        if prev:
            prev.is_current = False
        db.flush()
        for ev in result.relevant[:25]:
            db.add(AssessmentEvidence(assessment_id=new.id, role="issue", issue_id=ev.issue_id, weight=round(ev.relevance, 4), note=ev.compat_explanation[:500]))
            res_id = db.scalar(select(OfficialResolution.id).where(OfficialResolution.issue_id == ev.issue_id).order_by(OfficialResolution.observed_at.desc()).limit(1))
            if res_id:
                db.add(AssessmentEvidence(assessment_id=new.id, role="resolution", issue_id=ev.issue_id, resolution_id=res_id))
        for r, _ in rows:
            if r.sentiment == "works" and r.duplicate_of_id is None:
                db.add(AssessmentEvidence(assessment_id=new.id, role="positive", report_id=r.id, weight=0.0))

        prev_d = _as_dict(prev) if prev else None
        new_d = _as_dict(new)
        created = 0
        if is_significant(prev_d, new_d):
            reasons = change_reasons(prev_d, new_d)
            new_d["reasons"] = reasons
            db.add(
                RiskHistory(
                    device_update_id=du.id,
                    assessment_id=new.id,
                    previous_assessment_id=prev.id if prev else None,
                    risk_score=new.risk_score,
                    confidence_score=new.confidence_score,
                    security_urgency_score=new.security_urgency_score,
                    risk_level=new.risk_level,
                    recommendation=new.recommendation,
                    previous_risk_score=prev.risk_score if prev else None,
                    previous_recommendation=prev.recommendation if prev else None,
                    previous_security_urgency_score=prev.security_urgency_score if prev else None,
                    change_reasons=reasons,
                )
            )
            created = len(emit(db, du, transitions(prev_d, new_d, du.component_label, du.target_version, is_new)))
        elif is_new:
            created = len(emit(db, du, transitions(None, new_d, du.component_label, du.target_version, True)))
        db.flush()
        return created


def _issue_lifecycle(resolution_status: str, fixed_in_target: bool) -> str:
    if fixed_in_target or resolution_status == "confirmed_fixed":
        return "RESOLVED"
    if resolution_status == "partially_fixed":
        return "FIX_PENDING_VERIFICATION"
    if resolution_status == "under_investigation":
        return "UNDER_INVESTIGATION"
    if resolution_status == "unresolved":
        return "ACTIVE"
    return "ACTIVE"


def _as_dict(a: RiskAssessment) -> dict:
    return {
        "risk_score": a.risk_score,
        "confidence_score": a.confidence_score,
        "security_urgency_score": getattr(a, "security_urgency_score", None) or 0.0,
        "risk_level": a.risk_level,
        "recommendation": a.recommendation,
        "evidence_state": getattr(a, "evidence_state", None),
        "explanation": a.explanation,
        "coverage": a.coverage,
    }


def _issue_view(issue: Issue, members: list) -> IssueView:
    os_mentions = list(issue.os_mentions or [])
    if any(s.key == "windows_release_health" for _, s in members) and not any(o.get("family") == "windows" for o in os_mentions):
        os_mentions.append({"os": "windows", "family": "windows", "version": None})
    hwids: list[str] = []
    for r, _ in members:
        for h in r.hardware_ids or []:
            if h not in hwids:
                hwids.append(h)
    text = " ".join(f"{r.title} {(r.body_excerpt or '')[:500]}" for r, _ in members[:30])
    return IssueView(
        hardware_models=list(issue.hardware_models or []),
        hardware_families=list(issue.hardware_families or []),
        hardware_ids=hwids,
        laptop_mentions=list(issue.laptop_mentions or []),
        os_mentions=os_mentions,
        version_mentions=dict(issue.version_mentions or {}),
        text=text,
        fixed_in_version=issue.fixed_in_version,
    )


def _newer(a: str, b: str) -> bool:
    try:
        return compare_versions(a, b) > 0
    except (ValueError, TypeError):
        return False

