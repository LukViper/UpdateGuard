"""Deterministic technical risk, confidence, and security urgency scoring.

Three independent dimensions:
  - technical risk: potential damage from installing (from applicable failure evidence)
  - confidence: reliability/completeness of the evidence base
  - security urgency: cost of delaying (vulnerabilities, exploit status, exposure)

Missing evidence never implies zero *known* risk presented as "safe". When reports
are absent, risk_level becomes ``unknown`` unless coverage and observation window
are sufficient to claim ``no_known_problems`` (still not a guarantee of safety).

The scoring model is heuristic and configurable (see RiskConfig / docs/RISK_SCORING.md).
Scores are not calibrated failure probabilities.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from app.services.compatibility import STRONG_MATCHES
from app.services.nlp.taxonomy import SEVERITY_SCORE
from app.services.risk.config import (
    MATCH_HIERARCHY,
    RISK_MATCH_SCALE,
    RiskConfig,
    band_level,
)

SCORING_VERSION = "2026.3.16"
MODEL_KIND = "heuristic"
MIN_COMMUNITY_SOURCES = 2
EVIDENCE_FACTOR = {
    "unverified": 0.3,
    "single_report": 0.6,
    "multiple_independent": 0.85,
    "reproducible": 1.0,
    "vendor_confirmed": 1.0,
}
STATUS_LABEL = {
    "confirmed_fixed": "confirmed fixed",
    "partially_fixed": "partially fixed",
    "under_investigation": "under investigation",
    "unresolved": "unresolved",
    "unknown": "status unknown",
}
MATCH_LABEL = {
    "exact_device": "exact device match",
    "exact_component": "exact component match",
    "hardware_family": "same hardware family",
    "os_specific": "OS-specific",
    "kernel_specific": "kernel-specific",
    "similar_hardware": "similar hardware",
    "unknown": "compatibility unknown",
    "not_applicable": "not applicable",
}
EVIDENCE_STATES = (
    "confirmed_problem",
    "confirmed_compatibility",
    "no_known_problems",
    "no_problems_reported_by_available_sources",
    "insufficient_evidence",
    "sources_unavailable",
    "stale_evidence_only",
)
# Security exploit status → urgency factor 0–1
EXPLOIT_SCORE = {
    "none": 0.15,
    "unknown": 0.45,
    "poc": 0.75,
    "active": 1.0,
}
VULN_SEVERITY_SCORE = {
    "none": 0.0,
    "low": 0.25,
    "medium": 0.5,
    "high": 0.8,
    "critical": 1.0,
    "unknown": 0.4,
}


@dataclass
class IssueEvidence:
    issue_id: int
    title: str
    category: str
    severity: str
    evidence_level: str
    resolution_status: str
    official_ack: bool
    independent_reporters: int
    report_count: int
    reproducible_reports: int
    last_seen: datetime | None
    source_reliability: float
    match_level: str
    version_match: str
    match_weight: float
    version_factor: float
    compat_explanation: str
    fixed_in_version: str | None = None
    fixed_in_target: bool = False
    fixed_by_this_update: bool = False
    hardware: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    # Lifecycle: NEW | ACTIVE | UNDER_INVESTIGATION | FIX_AVAILABLE | …
    lifecycle: str = "ACTIVE"
    is_security: bool = False
    # Optional security metadata
    exploit_status: str | None = None  # none | poc | active | unknown

    @property
    def relevance(self) -> float:
        return self.match_weight * self.version_factor

    @property
    def risk_match_scale(self) -> float:
        return RISK_MATCH_SCALE.get(self.match_level, 0.1)

    @property
    def resolution_factor(self) -> float:
        if self.fixed_in_target or self.fixed_by_this_update:
            return 0.05
        if self.lifecycle in ("RESOLVED", "FIX_AVAILABLE") and self.resolution_status == "confirmed_fixed":
            return 0.5
        return {"confirmed_fixed": 0.5, "partially_fixed": 0.6}.get(self.resolution_status, 1.0)

    @property
    def hierarchy_label(self) -> str:
        return MATCH_HIERARCHY.get(self.match_level, "GENERIC_REPORT")


@dataclass
class PositiveEvidence:
    reliability: float
    match_weight: float
    published_at: datetime | None


@dataclass
class AssessmentInput:
    component_type: str
    target_version: str
    release_date: datetime | None
    release_verified: bool
    issues: list[IssueEvidence]
    positives: list[PositiveEvidence]
    sources_applicable: int
    sources_succeeded: int
    source_reliability_avg: float
    profile_quality: float
    versions_known: bool
    now: datetime
    last_collected_at: datetime | None = None
    # Community/tracker sources (excluding official release + news) searched successfully.
    community_sources_succeeded: int = 0
    # Richer coverage buckets (optional; defaults preserve older callers).
    sources_with_results: int = 0
    sources_no_results: int = 0
    sources_unavailable: int = 0
    sources_stale: int = 0
    # Security urgency inputs (optional; inferred from issues when omitted).
    is_security_update: bool = False
    vulnerability_severity: str | None = None  # none|low|medium|high|critical|unknown
    exploit_status: str | None = None  # none|poc|active|unknown
    update_fixes_vulnerability: bool = False
    feature_applicable: bool = True
    mandatory_update: bool = False


@dataclass
class AssessmentResult:
    risk_score: float
    confidence_score: float
    security_urgency_score: float
    risk_level: str
    confidence_level: str
    security_urgency_level: str
    recommendation: str
    evidence_state: str
    risk_factors: dict
    confidence_factors: dict
    urgency_factors: dict
    explanation: dict
    relevant: list[IssueEvidence]
    recommendation_detail: dict = field(default_factory=dict)


def _age_days(now: datetime, dt: datetime | None) -> float | None:
    return None if dt is None else max(0.0, (now - dt).total_seconds() / 86400)


def observation_factor(days: float | None) -> float:
    """Evidence accumulated since release. Unknown release date is treated conservatively."""
    if days is None:
        return 0.3
    points = [(0, 0.05), (1, 0.1), (3, 0.25), (7, 0.45), (14, 0.75), (21, 1.0)]
    for (d0, f0), (d1, f1) in zip(points, points[1:], strict=False):
        if days <= d1:
            return f0 + (f1 - f0) * (days - d0) / (d1 - d0)
    return 1.0


def recency_factor(days: float | None) -> float:
    if days is None:
        return 0.5
    if days <= 14:
        return 1.0
    if days <= 30:
        return 0.85
    if days <= 90:
        return 0.6
    if days <= 180:
        return 0.4
    return 0.25


WELL_EVIDENCED = ("multiple_independent", "reproducible", "vendor_confirmed")


def _avoid_qualifying(i: IssueEvidence) -> bool:
    """AVOID needs a serious, unfixed issue that demonstrably affects this hardware."""
    if i.severity not in ("high", "critical") or i.resolution_factor < 1.0 or i.evidence_level not in WELL_EVIDENCED:
        return False
    if i.match_level in ("exact_device", "exact_component"):
        return i.version_match in ("exact_target", "same_branch", "unknown")
    if i.match_level == "hardware_family":
        return i.version_match in ("exact_target", "same_branch")
    return False


def _evidence_freshness(days: float | None) -> float:
    if days is None:
        return 0.3
    return 1.0 if days <= 7 else 0.75 if days <= 30 else 0.5 if days <= 90 else 0.3


def _factor(score: float, weight: float, detail: str) -> dict:
    return {"score": round(score, 1), "weight": round(weight, 3), "contribution": round(score * weight, 1), "detail": detail}


def _security_issues(issues: list[IssueEvidence]) -> list[IssueEvidence]:
    return [i for i in issues if i.is_security or i.category in ("security", "privilege_escalation", "remote_code_execution", "vulnerability")]


def determine_evidence_state(inp: AssessmentInput, relevant: list[IssueEvidence]) -> str:
    if inp.sources_applicable > 0 and inp.sources_succeeded == 0:
        return "sources_unavailable"
    if inp.sources_stale > 0 and inp.sources_succeeded <= inp.sources_stale and not relevant:
        return "stale_evidence_only"
    if relevant:
        return "confirmed_problem"
    # No relevant failure reports — silence is only meaningful after enough observation
    # and community coverage. Fresh releases remain insufficient even with full source hits.
    release_age = _age_days(inp.now, inp.release_date)
    thin_observation = release_age is None or release_age < 7 or observation_factor(release_age) < 0.45
    if inp.community_sources_succeeded < MIN_COMMUNITY_SOURCES or inp.sources_succeeded < max(1, inp.sources_applicable // 2):
        if inp.sources_unavailable >= inp.sources_applicable and inp.sources_applicable > 0:
            return "sources_unavailable"
        return "insufficient_evidence"
    if thin_observation:
        return "insufficient_evidence"
    if inp.positives and any(p.match_weight >= 0.7 for p in inp.positives):
        return "confirmed_compatibility"
    if inp.sources_unavailable > 0:
        return "no_problems_reported_by_available_sources"
    return "no_known_problems"


def assess(inp: AssessmentInput, cfg: RiskConfig | None = None) -> AssessmentResult:
    cfg = cfg or RiskConfig()
    rw, cw, uw = cfg.risk_weights, cfg.confidence_weights, cfg.urgency_weights
    relevant = sorted(
        (i for i in inp.issues if i.relevance >= cfg.min_relevance),
        key=lambda i: -i.relevance * i.risk_match_scale * SEVERITY_SCORE.get(i.severity, 45),
    )
    coverage = inp.sources_succeeded / inp.sources_applicable if inp.sources_applicable else 0.0
    release_age = _age_days(inp.now, inp.release_date)
    evidence_state = determine_evidence_state(inp, relevant)

    # ------------------------------------------------------------------ technical risk
    # Observed risk from applicable failure evidence only. Weak matches are scaled down.
    n_eff = sum(
        i.independent_reporters * i.source_reliability * i.relevance * i.risk_match_scale * i.resolution_factor for i in relevant
    )
    community = 100 * (1 - math.exp(-n_eff / 3))
    severity = max(
        (
            SEVERITY_SCORE.get(i.severity, 45)
            * EVIDENCE_FACTOR.get(i.evidence_level, 0.6)
            * i.resolution_factor
            * i.risk_match_scale
            * min(1.0, 0.4 + i.relevance)
            for i in relevant
        ),
        default=0.0,
    )
    compat = 100 * max(
        (
            i.relevance * i.risk_match_scale * i.resolution_factor * (1.0 if i.severity in ("medium", "high", "critical") else 0.5)
            for i in relevant
        ),
        default=0.0,
    )
    fresh = 100 * max(
        (
            recency_factor(_age_days(inp.now, i.last_seen)) * i.resolution_factor * i.risk_match_scale * min(1.0, 0.4 + i.relevance)
            for i in relevant
        ),
        default=0.0,
    )
    total_reporters = sum(i.independent_reporters for i in relevant)
    risk_factors = {
        "community_impact": _factor(
            community,
            rw["community_impact"],
            f"{total_reporters} independent reporter(s) across {len(relevant)} relevant issue(s); effective weighted reports {n_eff:.2f}",
        ),
        "issue_severity": _factor(
            severity,
            rw["issue_severity"],
            f"Worst applicable issue: {relevant[0].severity} ({relevant[0].category})" if relevant else "No applicable failure evidence scored",
        ),
        "device_compatibility": _factor(
            compat,
            rw["device_compatibility"],
            f"Strongest match: {MATCH_LABEL[relevant[0].match_level]} ({relevant[0].hierarchy_label})" if relevant else "No reports match this device",
        ),
        "freshness_resolution": _factor(
            fresh,
            rw["freshness_resolution"],
            "Recent unresolved issues weigh most; confirmed fixes reduce this factor" if relevant else "No unresolved applicable issues",
        ),
    }
    risk = round(min(100.0, sum(f["contribution"] for f in risk_factors.values())), 1)
    risk_unknown = evidence_state in (
        "insufficient_evidence",
        "sources_unavailable",
        "stale_evidence_only",
        "no_problems_reported_by_available_sources",
    ) and not relevant
    # "no_known_problems" / "confirmed_compatibility" → low is honest for *observed* risk.
    risk_lvl = band_level(risk, unknown=risk_unknown)

    # ------------------------------------------------------------------ confidence
    obs = observation_factor(release_age)
    if relevant:
        top = relevant[0]
        total_rel = sum(i.relevance for i in relevant) or 1.0
        newest = min((d for d in (_age_days(inp.now, i.last_seen) for i in relevant) if d is not None), default=None)
        cf = {
            "independent_reports": (1 - math.exp(-sum(i.independent_reporters * i.relevance for i in relevant) / 4), "Independent reporters weighted by relevance"),
            "source_reliability": (sum(i.source_reliability * i.relevance for i in relevant) / total_rel, "Reliability of sources behind applicable issues"),
            "hardware_match": (top.match_weight, f"Top issue: {MATCH_LABEL[top.match_level]} ({top.hierarchy_label})"),
            "version_match": (
                {"exact_target": 1.0, "same_branch": 0.8, "fixed_before_target": 1.0, "newer_than_target": 0.5, "installed_or_older": 0.5}.get(top.version_match, 0.4),
                f"Top issue version match: {top.version_match.replace('_', ' ')}",
            ),
            "reproducibility": (
                max(
                    (
                        1.0
                        if i.evidence_level in ("reproducible", "vendor_confirmed")
                        else min(1.0, i.reproducible_reports / max(1, i.report_count) * 2)
                        for i in relevant
                    )
                ),
                "Reproducible or vendor-confirmed evidence",
            ),
            "official_confirmation": (
                1.0 if top.official_ack or top.resolution_status != "unknown" else 0.6 if inp.release_verified else 0.3,
                "Official tracker or vendor status known" if top.official_ack or top.resolution_status != "unknown" else "No official acknowledgement found",
            ),
            "evidence_freshness": (_evidence_freshness(newest), "Age of the most recent applicable report"),
        }
        coverage_mult = 0.4 + 0.6 * coverage
        cap = 100.0
    else:
        positive = sum(p.reliability * p.match_weight for p in inp.positives)
        obs_eff = min(1.0, obs + 0.1 * positive)
        cf = {
            "independent_reports": (
                obs_eff * coverage,
                f"No applicable problem reports; observation window {release_age:.0f} day(s)"
                if release_age is not None
                else "No applicable problem reports; release date unknown",
            ),
            "source_reliability": (inp.source_reliability_avg, "Average reliability of sources that were searched successfully"),
            "hardware_match": (inp.profile_quality, "Completeness of this device's hardware identification"),
            "version_match": (1.0 if inp.versions_known else 0.5, "Installed and target versions known" if inp.versions_known else "Installed version unknown"),
            "reproducibility": (0.5, "Not applicable without reported issues"),
            "official_confirmation": (
                0.6 if inp.release_verified else 0.3,
                "Release verified from an official source" if inp.release_verified else "Release not verified from an official source",
            ),
            "evidence_freshness": (obs_eff, f"{len(inp.positives)} positive report(s) considered" if inp.positives else "Time since release"),
        }
        coverage_mult = 1.0
        breadth = min(1.0, inp.community_sources_succeeded / MIN_COMMUNITY_SOURCES)
        # Incomplete / unavailable searches hard-cap confidence. Positive reports may lift
        # the score within the band, but INSTALL still requires a stronger evidence_state.
        positive_boost = min(10.0, 2.0 * positive)
        if evidence_state in ("sources_unavailable", "insufficient_evidence", "stale_evidence_only"):
            cap = min(20 + 50 * obs_eff * coverage * breadth + positive_boost, 49.0)
        else:
            cap = 20 + 70 * obs_eff * coverage * breadth + positive_boost
    confidence_factors = {k: _factor(100 * v, cw[k], d) for k, (v, d) in cf.items()}
    confidence = round(min(cap, coverage_mult * sum(f["contribution"] for f in confidence_factors.values())), 1)
    confidence_factors["_adjustments"] = {
        "source_coverage": round(coverage, 3),
        "coverage_multiplier": round(coverage_mult, 3),
        "cap": round(cap, 1),
        "evidence_state": evidence_state,
        "sources_unavailable": inp.sources_unavailable,
        "sources_stale": inp.sources_stale,
    }
    confidence_lvl = band_level(confidence)

    # ------------------------------------------------------------------ security urgency
    urgency_factors, urgency = _score_urgency(inp, relevant, uw)
    urgency_lvl = band_level(urgency)

    # ------------------------------------------------------------------ recommendation
    rec, detail = decide_recommendation(
        risk=risk,
        confidence=confidence,
        urgency=urgency,
        evidence_state=evidence_state,
        relevant=relevant,
        inp=inp,
        cfg=cfg,
    )

    explanation = _explain(
        inp,
        relevant,
        risk,
        confidence,
        urgency,
        risk_lvl,
        confidence_lvl,
        urgency_lvl,
        rec,
        risk_factors,
        urgency_factors,
        coverage,
        release_age,
        evidence_state,
        detail,
    )
    return AssessmentResult(
        risk_score=risk,
        confidence_score=confidence,
        security_urgency_score=urgency,
        risk_level=risk_lvl,
        confidence_level=confidence_lvl,
        security_urgency_level=urgency_lvl,
        recommendation=rec,
        evidence_state=evidence_state,
        risk_factors=risk_factors,
        confidence_factors=confidence_factors,
        urgency_factors=urgency_factors,
        explanation=explanation,
        relevant=relevant,
        recommendation_detail=detail,
    )


def _score_urgency(inp: AssessmentInput, relevant: list[IssueEvidence], uw: dict[str, float]) -> tuple[dict, float]:
    sec = _security_issues(relevant)
    # Infer vulnerability severity from input or security issues.
    vuln = inp.vulnerability_severity
    if vuln is None:
        if sec:
            worst = max(sec, key=lambda i: SEVERITY_SCORE.get(i.severity, 0))
            vuln = worst.severity
        elif inp.is_security_update:
            vuln = "unknown"
        else:
            vuln = "none"
    exploit = inp.exploit_status
    if exploit is None:
        statuses = [i.exploit_status for i in sec if i.exploit_status]
        if "active" in statuses:
            exploit = "active"
        elif "poc" in statuses:
            exploit = "poc"
        elif inp.is_security_update or sec:
            exploit = "unknown"
        else:
            exploit = "none"

    sev_score = 100 * VULN_SEVERITY_SCORE.get(vuln, 0.4)
    exploit_score = 100 * EXPLOIT_SCORE.get(exploit, 0.45)
    # Applicability: does the vuln/security issue affect this system?
    if not inp.feature_applicable:
        appl = 10.0
        appl_detail = "Vulnerable feature appears disabled or not present on this device"
    elif sec:
        appl = 100 * max(i.relevance * i.risk_match_scale for i in sec)
        appl_detail = f"Security-related issue match strength {appl:.0f}/100"
    elif inp.is_security_update:
        appl = 70.0 if inp.versions_known else 50.0
        appl_detail = "Security update for this platform; device-specific applicability uncertain"
    else:
        appl = 15.0
        appl_detail = "No security applicability identified for this update"

    exposure = 80.0 if inp.mandatory_update else (55.0 if inp.is_security_update or sec else 20.0)
    exposure_detail = "Mandatory/security exposure" if exposure >= 55 else "Routine non-security exposure"
    if inp.update_fixes_vulnerability or any(i.fixed_by_this_update or i.fixed_in_target for i in sec):
        relevance = 90.0
        rel_detail = "This update is documented to address the vulnerability/issue"
    elif inp.is_security_update or sec:
        relevance = 60.0
        rel_detail = "Update is security-related but fix linkage is incomplete"
    else:
        relevance = 20.0
        rel_detail = "Update is not identified as addressing a security vulnerability"

    factors = {
        "vulnerability_severity": _factor(sev_score, uw["vulnerability_severity"], f"Vulnerability severity: {vuln}"),
        "exploit_status": _factor(exploit_score, uw["exploit_status"], f"Exploit status: {exploit}"),
        "applicability": _factor(appl, uw["applicability"], appl_detail),
        "exposure": _factor(exposure, uw["exposure"], exposure_detail),
        "update_relevance": _factor(relevance, uw["update_relevance"], rel_detail),
    }
    # If feature not applicable, hard-cap urgency.
    raw = sum(f["contribution"] for f in factors.values())
    if not inp.feature_applicable:
        raw = min(raw, 25.0)
    return factors, round(min(100.0, raw), 1)


def decide_recommendation(
    *,
    risk: float,
    confidence: float,
    urgency: float,
    evidence_state: str,
    relevant: list[IssueEvidence],
    inp: AssessmentInput,
    cfg: RiskConfig,
) -> tuple[str, dict]:
    """Deterministic recommendation policy. Never invents evidence."""
    missing: list[str] = []
    if inp.sources_unavailable:
        missing.append(f"{inp.sources_unavailable} applicable source(s) unavailable")
    if inp.community_sources_succeeded < MIN_COMMUNITY_SOURCES:
        missing.append("fewer than two community/bug-tracker sources searched successfully")
    if not inp.versions_known:
        missing.append("installed version unknown")
    if inp.profile_quality < 0.6:
        missing.append("hardware identification incomplete")
    if inp.release_date is None:
        missing.append("release date unknown")

    supporting = []
    contradicting = []
    conditions: list[str] = []
    for i in relevant[:5]:
        entry = {
            "issue_id": i.issue_id,
            "title": i.title[:160],
            "severity": i.severity,
            "match": i.hierarchy_label,
            "resolution": i.resolution_status,
        }
        if i.resolution_factor < 1.0:
            contradicting.append({**entry, "why": "Issue is fixed or reduced in this version"})
        else:
            supporting.append({**entry, "why": f"{i.severity} issue with {MATCH_LABEL[i.match_level]}"})

    avoid_hit = any(_avoid_qualifying(i) for i in relevant)
    reassessment = "Reassess when new independent reports arrive, a vendor fix is published, or unavailable sources recover."

    # --- AVOID: severe confirmed applicable issue, no adequate mitigation.
    # avoid_hit already requires high/critical + well-evidenced + strong match.
    if confidence >= cfg.avoid_min_confidence and avoid_hit:
        return "AVOID", _rec_detail(
            "AVOID",
            primary="Severe, well-supported issue confirmed applicable to this device with no adequate fix in this version.",
            supporting=supporting,
            contradicting=contradicting,
            missing=missing,
            conditions=[],
            trigger=reassessment,
            evidence_state=evidence_state,
            device="Exact/strong hardware match with unfixed high/critical issue.",
        )

    # --- Incomplete evidence → CONDITIONAL (never AVOID solely for missing data)
    if evidence_state in ("insufficient_evidence", "sources_unavailable", "stale_evidence_only") or confidence < cfg.insufficient_below:
        reason = {
            "insufficient_evidence": "Evidence is incomplete; available searches are too thin to treat silence as safety.",
            "sources_unavailable": "Applicable sources could not be searched; recommendation is conditional on obtaining coverage.",
            "stale_evidence_only": "Only stale cached evidence is available; fresh collection is required.",
        }.get(evidence_state, "Confidence is below the threshold for a firm recommendation.")
        conditions = ["Wait for broader source coverage or a longer observation window before installing."]
        if urgency >= cfg.high_urgency_threshold and risk < cfg.urgency_overrides_risk_below:
            conditions.append("Security urgency is high — prefer official guidance and mitigate exposure while awaiting evidence.")
        return "CONDITIONAL", _rec_detail(
            "CONDITIONAL",
            primary=reason,
            supporting=supporting,
            contradicting=contradicting,
            missing=missing,
            conditions=conditions,
            trigger=reassessment,
            evidence_state=evidence_state,
            device="Applicability uncertain due to incomplete evidence." if not relevant else supporting[0]["why"] if supporting else "Partial match evidence only.",
        )

    # --- High urgency can prefer install path for moderate technical risk (still not AVOID-level)
    if (
        urgency >= cfg.high_urgency_threshold
        and risk < cfg.urgency_overrides_risk_below
        and confidence >= cfg.install_min_confidence
        and not avoid_hit
        and evidence_state in ("no_known_problems", "confirmed_compatibility", "no_problems_reported_by_available_sources", "confirmed_problem")
        and (not relevant or risk < cfg.postpone_min_risk)
    ):
        # If there are confirmed problems at moderate risk, stay POSTPONE/CONDITIONAL instead.
        if relevant and risk >= 25:
            conditions = ["Apply vendor mitigations; security urgency is elevated but technical risk is non-trivial."]
            return "CONDITIONAL", _rec_detail(
                "CONDITIONAL",
                primary="Security urgency is high while technical risk remains non-trivial; install only with mitigations.",
                supporting=supporting,
                contradicting=contradicting,
                missing=missing,
                conditions=conditions,
                trigger=reassessment,
                evidence_state=evidence_state,
                device=supporting[0]["why"] if supporting else "See evidence breakdown.",
            )
        return "INSTALL", _rec_detail(
            "INSTALL",
            primary="Security urgency outweighs moderate/low observed technical risk; no blocking applicable failures.",
            supporting=supporting or [{"why": "No applicable blocking failures; security update relevance high"}],
            contradicting=contradicting,
            missing=missing,
            conditions=[],
            trigger=reassessment,
            evidence_state=evidence_state,
            device="No exact-device blocking failures identified.",
        )

    # --- INSTALL: low observed risk, adequate confidence, enough community coverage
    if (
        risk < cfg.install_max_risk
        and confidence >= cfg.install_min_confidence
        and evidence_state in ("no_known_problems", "confirmed_compatibility")
        and (relevant or inp.community_sources_succeeded >= MIN_COMMUNITY_SOURCES)
        and not avoid_hit
    ):
        return "INSTALL", _rec_detail(
            "INSTALL",
            primary="No credible applicable blocking issues after sufficient observation and source coverage.",
            supporting=[{"why": "Clean observation across searched sources"}] + supporting,
            contradicting=contradicting,
            missing=missing,
            conditions=[],
            trigger=reassessment,
            evidence_state=evidence_state,
            device="No exact-device failure reports among relevant evidence.",
        )

    # --- POSTPONE: serious credible issues, plausible applicability, fix expected / verification pending
    if relevant and (risk >= cfg.postpone_min_risk or any(i.severity in ("high", "critical") for i in relevant)):
        primary = "Serious credible issues exist with plausible applicability; waiting for a fix or stronger verification is advisable."
        if any(i.resolution_status in ("partially_fixed", "under_investigation") for i in relevant):
            primary = "Issues are under investigation or only partially fixed; postpone until verification improves."
        return "POSTPONE", _rec_detail(
            "POSTPONE",
            primary=primary,
            supporting=supporting,
            contradicting=contradicting,
            missing=missing,
            conditions=["Revisit when a confirmed fix ships or independent verification improves."],
            trigger=reassessment,
            evidence_state=evidence_state,
            device=supporting[0]["why"] if supporting else "Plausible but not AVOID-qualified match.",
        )

    # --- CONDITIONAL: incomplete-but-not-thin evidence, non-conclusive compatibility concerns
    if relevant or evidence_state == "no_problems_reported_by_available_sources":
        conditions = []
        if evidence_state == "no_problems_reported_by_available_sources":
            conditions.append("Some applicable sources were unavailable; treat silence as incomplete.")
        if relevant:
            conditions.append("Compatibility concern exists but is not conclusive for AVOID.")
        return "CONDITIONAL", _rec_detail(
            "CONDITIONAL",
            primary="Evidence is mixed or incomplete; installation depends on user-specific risk tolerance and conditions below.",
            supporting=supporting,
            contradicting=contradicting,
            missing=missing,
            conditions=conditions or ["Confirm hardware relevance and official status before installing."],
            trigger=reassessment,
            evidence_state=evidence_state,
            device=supporting[0]["why"] if supporting else "No strong device match.",
        )

    # Default: CONDITIONAL rather than blanket POSTPONE
    return "CONDITIONAL", _rec_detail(
        "CONDITIONAL",
        primary="Insufficient certainty for INSTALL or POSTPONE under the documented policy.",
        supporting=supporting,
        contradicting=contradicting,
        missing=missing,
        conditions=["Improve source coverage or wait for a longer observation window."],
        trigger=reassessment,
        evidence_state=evidence_state,
        device="Undetermined.",
    )


def _rec_detail(
    decision: str,
    *,
    primary: str,
    supporting: list,
    contradicting: list,
    missing: list[str],
    conditions: list[str],
    trigger: str,
    evidence_state: str,
    device: str,
) -> dict:
    return {
        "decision": decision,
        "primary_reason": primary,
        "supporting_evidence": supporting,
        "contradicting_evidence": contradicting,
        "missing_information": missing,
        "required_conditions": conditions,
        "reassessment_trigger": trigger,
        "evidence_state": evidence_state,
        "device_applicability": device,
    }


def _explain(
    inp,
    relevant: list[IssueEvidence],
    risk,
    confidence,
    urgency,
    risk_lvl,
    confidence_lvl,
    urgency_lvl,
    rec,
    risk_factors,
    urgency_factors,
    coverage,
    release_age,
    evidence_state,
    detail: dict,
) -> dict:
    total_reporters = sum(i.independent_reporters for i in relevant)
    strong = [i for i in relevant if i.match_level in STRONG_MATCHES]
    fixes = [i for i in inp.issues if (i.fixed_by_this_update or i.fixed_in_target) and i.match_weight >= 0.4]
    acked = [i for i in relevant if i.official_ack]

    summary = detail.get("primary_reason") or {
        "INSTALL": "No applicable problems found across the searched sources after a sufficient observation period.",
        "AVOID": "Well-supported severe issue affects hardware matching this device.",
        "POSTPONE": "Emerging or serious issues; waiting for more evidence or a fix is advisable.",
        "CONDITIONAL": "Not enough evidence yet to call this update safe or unsafe, or installation depends on conditions.",
    }.get(rec, detail.get("primary_reason", ""))

    why = [
        f"{name.replace('_', ' ').capitalize()}: {f['score']:.0f}/100 × {f['weight']:.2f} = {f['contribution']:.1f}. {f['detail']}"
        for name, f in risk_factors.items()
    ]
    why_urgency = [
        f"{name.replace('_', ' ').capitalize()}: {f['score']:.0f}/100 × {f['weight']:.2f} = {f['contribution']:.1f}. {f['detail']}"
        for name, f in urgency_factors.items()
    ]
    problems = [
        {
            "issue_id": i.issue_id,
            "title": i.title,
            "category": i.category,
            "severity": i.severity,
            "reports": i.report_count,
            "independent_reporters": i.independent_reporters,
            "evidence_level": i.evidence_level,
            "match_level": i.match_level,
            "match_hierarchy": i.hierarchy_label,
            "version_match": i.version_match,
            "resolution_status": i.resolution_status,
            "lifecycle": i.lifecycle,
            "relevance": round(i.relevance, 3),
            "compatibility": i.compat_explanation,
            "hardware": i.hardware,
            "sources": i.sources,
            "affects_recommendation": _how_affects(i, rec),
        }
        for i in relevant[:10]
    ]
    affected = sorted({h for i in relevant for h in i.hardware})
    if strong:
        device_match = f"Yes — {strong[0].compat_explanation}"
    elif relevant:
        device_match = f"Partially — {relevant[0].compat_explanation}"
    else:
        device_match = "No reported problem matches this device's hardware or OS."
    if acked:
        official = f"{len(acked)} issue(s) acknowledged in an official tracker or by the vendor (e.g. “{acked[0].title[:90]}”: {STATUS_LABEL[acked[0].resolution_status]})."
    elif relevant:
        official = "None of the applicable issues has been officially acknowledged."
    else:
        official = "No applicable issues to acknowledge."
    if fixes:
        fix = f"{len(fixes)} issue(s) relevant to this device are officially fixed in this version" + (
            " (listed in its fixed-bug list)." if any(i.fixed_by_this_update for i in fixes) else "."
        )
        if relevant:
            fix += " Other applicable issues have no confirmed fix in this version."
    elif any(i.resolution_status in ("confirmed_fixed", "partially_fixed") for i in relevant):
        fix = "A fix exists for some issues, but it is not confirmed to be included in this version."
    elif relevant:
        fix = "No fix is confirmed for the applicable issues."
    else:
        fix = "Not applicable."

    caveats = []
    if coverage < 1:
        caveats.append(f"Only {inp.sources_succeeded} of {inp.sources_applicable} applicable sources could be searched.")
    if not relevant and inp.community_sources_succeeded < MIN_COMMUNITY_SOURCES:
        caveats.append(
            f"Only {inp.community_sources_succeeded} community or bug-tracker source(s) cover this update, which is too few to treat silence as evidence of safety."
        )
    if evidence_state == "insufficient_evidence":
        caveats.append("Evidence state is insufficient_evidence: absence of reports is not proof of safety.")
    if evidence_state == "sources_unavailable":
        caveats.append("All or most applicable sources were unavailable; do not interpret empty results as a clean bill of health.")
    if release_age is not None and release_age < 7:
        caveats.append(f"Released {release_age:.0f} day(s) ago; problem reports typically take 1–2 weeks to surface.")
    if release_age is None:
        caveats.append("Release date unknown; the observation window could not be measured.")
    if risk_lvl == "unknown":
        caveats.append("Technical risk level is UNKNOWN because evidence is incomplete — the numeric risk score reflects observed failure evidence only, not a safety rating.")
    caveats.append("Scores are heuristic (not calibrated failure probabilities). Absence of reports is not proof of safety.")

    return {
        "scoring_version": SCORING_VERSION,
        "model_kind": MODEL_KIND,
        "summary": summary,
        "recommendation": rec,
        "risk_level": risk_lvl,
        "confidence_level": confidence_lvl,
        "security_urgency_level": urgency_lvl,
        "security_urgency_score": urgency,
        "evidence_state": evidence_state,
        "why_score": why,
        "why_urgency": why_urgency,
        "reported_problems": problems,
        "independent_reporters_total": total_reporters,
        "affected_hardware": affected,
        "device_match": device_match,
        "official_acknowledgement": official,
        "fix_available": fix,
        "resolved_by_this_update": [
            {"issue_id": i.issue_id, "title": i.title, "fixed_in": i.fixed_in_version, "sources": i.sources} for i in fixes[:10]
        ],
        "positive_reports": len(inp.positives),
        "coverage": f"{inp.sources_succeeded} of {inp.sources_applicable} applicable sources searched successfully",
        "coverage_detail": {
            "applicable": inp.sources_applicable,
            "succeeded": inp.sources_succeeded,
            "with_results": inp.sources_with_results,
            "no_results": inp.sources_no_results,
            "unavailable": inp.sources_unavailable,
            "stale": inp.sources_stale,
            "community_succeeded": inp.community_sources_succeeded,
        },
        "verified_at": (inp.last_collected_at or inp.now).isoformat(),
        "release_age_days": None if release_age is None else round(release_age, 1),
        "caveats": caveats,
        "recommendation_detail": detail,
        "primary_reason": detail.get("primary_reason"),
        "required_conditions": detail.get("required_conditions", []),
        "reassessment_trigger": detail.get("reassessment_trigger"),
        "missing_information": detail.get("missing_information", []),
        "supporting_evidence": detail.get("supporting_evidence", []),
        "contradicting_evidence": detail.get("contradicting_evidence", []),
        "issue_snapshot": {
            str(i.issue_id): {
                "independent": i.independent_reporters,
                "status": i.resolution_status,
                "match": i.match_level,
                "severity": i.severity,
                "title": i.title[:120],
                "lifecycle": i.lifecycle,
            }
            for i in relevant
        },
    }


def _how_affects(i: IssueEvidence, rec: str) -> str:
    if i.resolution_factor < 0.2:
        return "Counted as largely mitigated (fix in target); does not drive AVOID."
    if _avoid_qualifying(i):
        return "Qualifies for AVOID under policy (severe, well-evidenced, strong match, unfixed)."
    if i.risk_match_scale < 0.3:
        return "Weak hardware match — contributes little to technical risk; mainly lowers confidence."
    if rec == "POSTPONE":
        return "Supports postponing: credible issue with plausible applicability."
    if rec == "CONDITIONAL":
        return "Contributes to conditional recommendation; not conclusive alone."
    return "Included in risk factors proportional to match strength and severity."
