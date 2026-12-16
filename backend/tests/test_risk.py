from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.services.risk.config import RiskConfig, risk_level
from app.services.risk.engine import AssessmentInput, IssueEvidence, PositiveEvidence, assess, observation_factor

NOW = datetime(2026, 11, 27, tzinfo=UTC)


def issue(**kw) -> IssueEvidence:
    base = dict(
        issue_id=1,
        title="mt7921e Wi-Fi disappears after resume",
        category="wifi_connectivity",
        severity="high",
        evidence_level="multiple_independent",
        resolution_status="unresolved",
        official_ack=False,
        independent_reporters=6,
        report_count=8,
        reproducible_reports=2,
        last_seen=NOW - timedelta(days=2),
        source_reliability=0.75,
        match_level="exact_component",
        version_match="exact_target",
        match_weight=0.9,
        version_factor=1.0,
        compat_explanation="Reports name your exact hardware: MT7921.",
        hardware=["mt7921"],
    )
    base.update(kw)
    return IssueEvidence(**base)


def inp(issues=(), released_days=30, applicable=5, succeeded=5, community=4, positives=(), **kw) -> AssessmentInput:
    base = dict(
        component_type="kernel",
        target_version="7.3.5-200.fc44",
        release_date=None if released_days is None else NOW - timedelta(days=released_days),
        release_verified=True,
        issues=list(issues),
        positives=list(positives),
        sources_applicable=applicable,
        sources_succeeded=succeeded,
        source_reliability_avg=0.75,
        profile_quality=1.0,
        versions_known=True,
        now=NOW,
        community_sources_succeeded=community,
        sources_with_results=0,
        sources_no_results=succeeded,
        sources_unavailable=max(0, applicable - succeeded),
        sources_stale=0,
    )
    base.update(kw)
    return AssessmentInput(**base)


def test_risk_bands():
    assert [risk_level(x) for x in (0, 24.9, 25, 49.9, 50, 74.9, 75, 100)] == ["low", "low", "moderate", "moderate", "high", "high", "critical", "critical"]


def test_fresh_release_without_reports_is_conditional():
    r = assess(inp(released_days=0))
    assert r.risk_score == 0
    assert r.recommendation == "CONDITIONAL"
    assert r.risk_level == "unknown"
    assert r.evidence_state == "insufficient_evidence"
    assert r.confidence_score < 35
    assert r.security_urgency_score >= 0


def test_missing_evidence_never_yields_install_when_sources_failed():
    r = assess(inp(released_days=60, applicable=5, succeeded=0, community=0, sources_unavailable=5))
    assert r.recommendation == "CONDITIONAL"
    assert r.evidence_state == "sources_unavailable"
    assert r.risk_level == "unknown"


def test_single_community_source_is_too_thin_for_install():
    r = assess(inp(released_days=60, applicable=2, succeeded=2, community=1))
    assert r.recommendation != "INSTALL"
    assert any("too few" in c for c in r.explanation["caveats"])


def test_well_observed_clean_release_is_install():
    r = assess(inp(released_days=30))
    assert r.recommendation == "INSTALL"
    assert r.risk_score == 0 and r.confidence_score >= 55
    assert r.risk_level == "low"
    assert r.evidence_state == "no_known_problems"


def test_unknown_release_date_is_conservative():
    r = assess(inp(released_days=None))
    assert r.recommendation in ("CONDITIONAL", "POSTPONE")
    assert any("Release date unknown" in c for c in r.explanation["caveats"])


def test_observation_window_monotonic():
    values = [observation_factor(d) for d in (0, 1, 3, 7, 14, 21, 60)]
    assert values == sorted(values) and values[-1] == 1.0


def test_severe_exact_issue_on_target_is_avoid():
    r = assess(inp(issues=[issue(severity="critical", category="boot_failure", evidence_level="reproducible")]))
    assert r.recommendation == "AVOID"
    assert r.risk_level == "critical"
    assert r.explanation["device_match"].startswith("Yes")


def test_single_unverified_report_does_not_justify_avoid():
    r = assess(inp(issues=[issue(severity="critical", evidence_level="single_report", independent_reporters=1, report_count=1)]))
    assert r.recommendation != "AVOID"


def test_family_match_needs_strong_evidence_on_target_for_avoid():
    fam = dict(match_level="hardware_family", match_weight=0.7, compat_explanation="Same driver family (mt792x); not your exact model.")
    weak = assess(inp(issues=[issue(**fam, severity="critical", evidence_level="single_report", independent_reporters=1)]))
    assert weak.recommendation == "POSTPONE"
    strong = assess(inp(issues=[issue(**fam, severity="critical", evidence_level="reproducible", independent_reporters=12)]))
    assert strong.recommendation == "AVOID"


def test_family_match_reduces_risk_versus_exact():
    exact = assess(inp(issues=[issue()]))
    family = assess(inp(issues=[issue(match_level="hardware_family", match_weight=0.7)]))
    unknown = assess(inp(issues=[issue(match_level="unknown", match_weight=0.25)]))
    assert exact.risk_score > family.risk_score > unknown.risk_score


def test_issue_fixed_in_target_barely_counts_and_is_reported_as_fixed():
    fixed = issue(resolution_status="confirmed_fixed", fixed_in_version="7.3.5-200.fc44", fixed_in_target=True, version_match="fixed_before_target", version_factor=0.05)
    r = assess(inp(issues=[fixed]))
    assert r.risk_score < 10
    assert r.explanation["resolved_by_this_update"][0]["issue_id"] == 1
    assert "officially fixed in this version" in r.explanation["fix_available"]


def test_fix_elsewhere_is_not_assumed_in_target():
    r = assess(inp(issues=[issue(resolution_status="confirmed_fixed")]))
    assert "not confirmed to be included" in r.explanation["fix_available"]
    assert r.risk_score > 0


def test_confidence_depends_on_coverage():
    full = assess(inp(issues=[issue()], applicable=5, succeeded=5))
    partial = assess(inp(issues=[issue()], applicable=5, succeeded=2, sources_unavailable=3))
    assert full.risk_score == partial.risk_score
    assert full.confidence_score > partial.confidence_score


def test_more_independent_reporters_raise_risk_and_confidence():
    few = assess(inp(issues=[issue(independent_reporters=1, evidence_level="single_report")]))
    many = assess(inp(issues=[issue(independent_reporters=15)]))
    assert many.risk_score > few.risk_score
    assert many.confidence_score > few.confidence_score


def test_explanation_answers_required_questions():
    r = assess(inp(issues=[issue(official_ack=True)]))
    e = r.explanation
    for key in ("why_score", "reported_problems", "independent_reporters_total", "affected_hardware", "device_match", "official_acknowledgement", "fix_available", "verified_at", "evidence_state", "security_urgency_level"):
        assert e[key] not in (None, "", []), key
    assert len(e["why_score"]) == 4
    assert e["independent_reporters_total"] == 6
    assert r.recommendation_detail["decision"] == r.recommendation


def test_factor_contributions_sum_to_score():
    r = assess(inp(issues=[issue()]))
    assert sum(f["contribution"] for f in r.risk_factors.values()) == pytest.approx(r.risk_score, abs=0.3)


def test_positive_feedback_raises_confidence_not_risk():
    without = assess(inp(released_days=5))
    with_pos = assess(inp(released_days=5, positives=[PositiveEvidence(0.8, 0.25, NOW)] * 10))
    assert with_pos.risk_score == without.risk_score == 0
    assert with_pos.confidence_score > without.confidence_score


def test_custom_weights_are_normalised_and_validated():
    cfg = RiskConfig.from_overrides({"issue_severity": 0.6})
    assert sum(cfg.risk_weights.values()) == pytest.approx(1.0)
    with pytest.raises(ValueError):
        RiskConfig.from_overrides({"upvotes": 1.0})
    a = assess(inp(issues=[issue()]), cfg)
    b = assess(inp(issues=[issue()]))
    assert a.risk_score != b.risk_score


def test_resolution_reduces_risk():
    base = issue()
    assert assess(inp(issues=[replace(base, resolution_status="partially_fixed")])).risk_score < assess(inp(issues=[base])).risk_score


def test_three_dimensions_are_independent():
    r = assess(
        inp(
            issues=[issue(severity="high", is_security=True, exploit_status="active")],
            is_security_update=True,
            exploit_status="active",
            vulnerability_severity="critical",
            update_fixes_vulnerability=True,
        )
    )
    assert r.risk_score > 0
    assert r.confidence_score > 0
    assert r.security_urgency_score > 50
    # Dimensions must not be forced equal
    assert len({round(r.risk_score), round(r.confidence_score), round(r.security_urgency_score)}) >= 2


def test_zero_reports_does_not_claim_low_risk_when_coverage_thin():
    r = assess(inp(released_days=10, applicable=5, succeeded=1, community=1, sources_unavailable=4))
    assert r.risk_level == "unknown"
    assert r.recommendation != "INSTALL"
    assert r.evidence_state in ("insufficient_evidence", "sources_unavailable", "no_problems_reported_by_available_sources")
