"""Deterministic risk and confidence scoring with structured explanations.

Risk and confidence are computed independently. Missing evidence never lowers risk into
an INSTALL recommendation by itself: when no relevant issues exist, confidence is driven
by the observation window (time since release) and source coverage, and is capped so a
fresh release yields INSUFFICIENT_DATA.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime

from app.services.compatibility import STRONG_MATCHES
from app.services.nlp.taxonomy import SEVERITY_SCORE
from app.services.risk.config import RiskConfig, risk_level

SCORING_VERSION = "2026.11.3"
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

    @property
    def relevance(self) -> float:
        return self.match_weight * self.version_factor

    @property
    def resolution_factor(self) -> float:
        if self.fixed_in_target or self.fixed_by_this_update:
            return 0.05
        return {"confirmed_fixed": 0.5, "partially_fixed": 0.6}.get(self.resolution_status, 1.0)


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
    # Community/tracker sources (excluding the official release source) searched successfully.
    community_sources_succeeded: int = 0


@dataclass
class AssessmentResult:
    risk_score: float
    confidence_score: float
    risk_level: str
    recommendation: str
    risk_factors: dict
    confidence_factors: dict
    explanation: dict
    relevant: list[IssueEvidence]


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
    """AVOID needs a serious, unfixed issue that demonstrably affects this hardware: named
    exactly, or a well-evidenced problem on the target version across the same family."""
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


def assess(inp: AssessmentInput, cfg: RiskConfig | None = None) -> AssessmentResult:
    cfg = cfg or RiskConfig()
    rw, cw = cfg.risk_weights, cfg.confidence_weights
    relevant = sorted((i for i in inp.issues if i.relevance >= cfg.min_relevance), key=lambda i: -i.relevance * SEVERITY_SCORE.get(i.severity, 45))
    coverage = inp.sources_succeeded / inp.sources_applicable if inp.sources_applicable else 0.0
    release_age = _age_days(inp.now, inp.release_date)

    # ------------------------------------------------------------------ risk
    n_eff = sum(i.independent_reporters * i.source_reliability * i.relevance * i.resolution_factor for i in relevant)
    community = 100 * (1 - math.exp(-n_eff / 3))
    severity = max(
        (SEVERITY_SCORE.get(i.severity, 45) * EVIDENCE_FACTOR.get(i.evidence_level, 0.6) * i.resolution_factor * min(1.0, 0.4 + i.relevance) for i in relevant),
        default=0.0,
    )
    compat = 100 * max((i.relevance * i.resolution_factor * (1.0 if i.severity in ("medium", "high", "critical") else 0.5) for i in relevant), default=0.0)
    fresh = 100 * max(
        (recency_factor(_age_days(inp.now, i.last_seen)) * i.resolution_factor * min(1.0, 0.4 + i.relevance) for i in relevant), default=0.0
    )
    total_reporters = sum(i.independent_reporters for i in relevant)
    risk_factors = {
        "community_impact": _factor(community, rw["community_impact"], f"{total_reporters} independent reporter(s) across {len(relevant)} relevant issue(s); effective weighted reports {n_eff:.2f}"),
        "issue_severity": _factor(severity, rw["issue_severity"], f"Worst applicable issue: {relevant[0].severity} ({relevant[0].category})" if relevant else "No applicable issues found"),
        "device_compatibility": _factor(compat, rw["device_compatibility"], f"Strongest match: {MATCH_LABEL[relevant[0].match_level]}" if relevant else "No reports match this device"),
        "freshness_resolution": _factor(fresh, rw["freshness_resolution"], "Recent unresolved issues weigh most; confirmed fixes reduce this factor" if relevant else "No unresolved applicable issues"),
    }
    risk = round(min(100.0, sum(f["contribution"] for f in risk_factors.values())), 1)

    # ------------------------------------------------------------------ confidence
    obs = observation_factor(release_age)
    if relevant:
        top = relevant[0]
        total_rel = sum(i.relevance for i in relevant) or 1.0
        newest = min((d for d in (_age_days(inp.now, i.last_seen) for i in relevant) if d is not None), default=None)
        cf = {
            "independent_reports": (1 - math.exp(-sum(i.independent_reporters * i.relevance for i in relevant) / 4), "Independent reporters weighted by relevance"),
            "source_reliability": (sum(i.source_reliability * i.relevance for i in relevant) / total_rel, "Reliability of sources behind applicable issues"),
            "hardware_match": (top.match_weight, f"Top issue: {MATCH_LABEL[top.match_level]}"),
            "version_match": ({"exact_target": 1.0, "same_branch": 0.8, "fixed_before_target": 1.0, "newer_than_target": 0.5, "installed_or_older": 0.5}.get(top.version_match, 0.4), f"Top issue version match: {top.version_match.replace('_', ' ')}"),
            "reproducibility": (max((1.0 if i.evidence_level in ("reproducible", "vendor_confirmed") else min(1.0, i.reproducible_reports / max(1, i.report_count) * 2)) for i in relevant), "Reproducible or vendor-confirmed evidence"),
            "official_confirmation": (1.0 if top.official_ack or top.resolution_status != "unknown" else 0.6 if inp.release_verified else 0.3, "Official tracker or vendor status known" if top.official_ack or top.resolution_status != "unknown" else "No official acknowledgement found"),
            "evidence_freshness": (_evidence_freshness(newest), "Age of the most recent applicable report"),
        }
        coverage_mult = 0.4 + 0.6 * coverage
        cap = 100.0
    else:
        positive = sum(p.reliability * p.match_weight for p in inp.positives)
        obs_eff = min(1.0, obs + 0.1 * positive)
        cf = {
            "independent_reports": (obs_eff * coverage, f"No applicable problem reports; observation window {release_age:.0f} day(s)" if release_age is not None else "No applicable problem reports; release date unknown"),
            "source_reliability": (inp.source_reliability_avg, "Average reliability of sources that were searched successfully"),
            "hardware_match": (inp.profile_quality, "Completeness of this device's hardware identification"),
            "version_match": (1.0 if inp.versions_known else 0.5, "Installed and target versions known" if inp.versions_known else "Installed version unknown"),
            "reproducibility": (0.5, "Not applicable without reported issues"),
            "official_confirmation": (0.6 if inp.release_verified else 0.3, "Release verified from an official source" if inp.release_verified else "Release not verified from an official source"),
            "evidence_freshness": (obs_eff, f"{len(inp.positives)} positive report(s) considered" if inp.positives else "Time since release"),
        }
        coverage_mult = 1.0
        # "Nothing found" is only meaningful if several independent places were searched.
        breadth = min(1.0, inp.community_sources_succeeded / MIN_COMMUNITY_SOURCES)
        cap = 20 + 70 * obs_eff * coverage * breadth
    confidence_factors = {k: _factor(100 * v, cw[k], d) for k, (v, d) in cf.items()}
    confidence = round(min(cap, coverage_mult * sum(f["contribution"] for f in confidence_factors.values())), 1)
    confidence_factors["_adjustments"] = {
        "source_coverage": round(coverage, 3),
        "coverage_multiplier": round(coverage_mult, 3),
        "cap": round(cap, 1),
    }

    # ------------------------------------------------------------------ recommendation
    level = risk_level(risk)
    if confidence < cfg.insufficient_below:
        rec = "INSUFFICIENT_DATA"
    elif risk >= cfg.avoid_min_risk and confidence >= cfg.avoid_min_confidence and any(_avoid_qualifying(i) for i in relevant):
        rec = "AVOID"
    elif risk < cfg.install_max_risk and confidence >= cfg.install_min_confidence and (relevant or inp.community_sources_succeeded >= MIN_COMMUNITY_SOURCES):
        rec = "INSTALL"
    else:
        rec = "POSTPONE"

    explanation = _explain(inp, relevant, risk, confidence, level, rec, risk_factors, coverage, release_age)
    return AssessmentResult(risk, confidence, level, rec, risk_factors, confidence_factors, explanation, relevant)


def _explain(inp, relevant: list[IssueEvidence], risk, confidence, level, rec, risk_factors, coverage, release_age) -> dict:
    total_reporters = sum(i.independent_reporters for i in relevant)
    strong = [i for i in relevant if i.match_level in STRONG_MATCHES]
    fixes = [i for i in inp.issues if (i.fixed_by_this_update or i.fixed_in_target) and i.match_weight >= 0.4]
    acked = [i for i in relevant if i.official_ack]

    if rec == "INSUFFICIENT_DATA":
        summary = "Not enough evidence yet to call this update safe or unsafe."
    elif rec == "AVOID":
        q = next(i for i in relevant if _avoid_qualifying(i))
        summary = f"Well-supported {q.severity} issue affects hardware matching this device ({MATCH_LABEL[q.match_level]}): {q.title[:120]}"
    elif rec == "INSTALL":
        summary = "No applicable problems found across the searched sources after a sufficient observation period."
    elif relevant and risk >= 50:
        summary = (
            f"{len(relevant)} applicable problem report(s), including {relevant[0].severity}-severity issues on related hardware, "
            "but none is confirmed strongly enough on this exact hardware and version to say AVOID. Waiting for a fix or more evidence is advisable."
        )
    else:
        summary = "Emerging or uncertain issues; waiting for more evidence or a fix is advisable." if relevant else "Some evidence is missing; postponing until confidence improves is advisable."

    why = [f"{name.replace('_', ' ').capitalize()}: {f['score']:.0f}/100 × {f['weight']:.2f} = {f['contribution']:.1f}. {f['detail']}" for name, f in risk_factors.items()]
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
            "version_match": i.version_match,
            "resolution_status": i.resolution_status,
            "relevance": round(i.relevance, 3),
            "compatibility": i.compat_explanation,
            "hardware": i.hardware,
            "sources": i.sources,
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
        fix = f"{len(fixes)} issue(s) relevant to this device are officially fixed in this version" + (" (listed in its fixed-bug list)." if any(i.fixed_by_this_update for i in fixes) else ".")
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
        caveats.append(f"Only {inp.community_sources_succeeded} community or bug-tracker source(s) cover this update, which is too few to treat silence as evidence of safety.")
    if release_age is not None and release_age < 7:
        caveats.append(f"Released {release_age:.0f} day(s) ago; problem reports typically take 1–2 weeks to surface.")
    if release_age is None:
        caveats.append("Release date unknown; the observation window could not be measured.")
    caveats.append("Absence of reports is not proof of safety, and fixes are only counted when officially documented.")
    return {
        "scoring_version": SCORING_VERSION,
        "summary": summary,
        "recommendation": rec,
        "risk_level": level,
        "why_score": why,
        "reported_problems": problems,
        "independent_reporters_total": total_reporters,
        "affected_hardware": affected,
        "device_match": device_match,
        "official_acknowledgement": official,
        "fix_available": fix,
        "resolved_by_this_update": [{"issue_id": i.issue_id, "title": i.title, "fixed_in": i.fixed_in_version, "sources": i.sources} for i in fixes[:10]],
        "positive_reports": len(inp.positives),
        "coverage": f"{inp.sources_succeeded} of {inp.sources_applicable} applicable sources searched successfully",
        "verified_at": (inp.last_collected_at or inp.now).isoformat(),
        "release_age_days": None if release_age is None else round(release_age, 1),
        "caveats": caveats,
        "issue_snapshot": {
            str(i.issue_id): {"independent": i.independent_reporters, "status": i.resolution_status, "match": i.match_level, "severity": i.severity, "title": i.title[:120]}
            for i in relevant
        },
    }
