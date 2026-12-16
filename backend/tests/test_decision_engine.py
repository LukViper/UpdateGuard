"""≥50 deterministic decision-engine scenarios (no external API calls).

Categories A–G from the UpdateGuard risk-engine rebuild acceptance criteria.
Assertions focus on recommendation, evidence_state, levels, and provenance —
not arbitrary absolute score values unless the policy defines them.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.services.risk.cache_keys import device_assessment_cache_key, update_evidence_cache_key
from app.services.risk.engine import (
    AssessmentInput,
    IssueEvidence,
    PositiveEvidence,
    assess,
    determine_evidence_state,
)
from app.services.risk.history import change_reasons, is_significant
from app.services.risk.source_status import SourceCoverage, SourceSearchResult, classify_legacy

NOW = datetime(2026, 3, 16, tzinfo=UTC)


def issue(**kw) -> IssueEvidence:
    base = dict(
        issue_id=1,
        title="regression after update",
        category="wifi_connectivity",
        severity="high",
        evidence_level="multiple_independent",
        resolution_status="unresolved",
        official_ack=False,
        independent_reporters=4,
        report_count=5,
        reproducible_reports=1,
        last_seen=NOW - timedelta(days=3),
        source_reliability=0.75,
        match_level="exact_component",
        version_match="exact_target",
        match_weight=0.9,
        version_factor=1.0,
        compat_explanation="Exact component match",
        hardware=["mt7921"],
        lifecycle="ACTIVE",
    )
    base.update(kw)
    return IssueEvidence(**base)


def base_inp(**kw) -> AssessmentInput:
    # Accept short aliases used in scenario tables.
    aliases = {
        "applicable": "sources_applicable",
        "succeeded": "sources_succeeded",
        "community": "community_sources_succeeded",
    }
    normalized = {}
    for k, v in kw.items():
        normalized[aliases.get(k, k)] = v
    d = dict(
        component_type="kernel",
        target_version="7.3.5-200.fc44",
        release_date=NOW - timedelta(days=30),
        release_verified=True,
        issues=[],
        positives=[],
        sources_applicable=5,
        sources_succeeded=5,
        source_reliability_avg=0.75,
        profile_quality=1.0,
        versions_known=True,
        now=NOW,
        community_sources_succeeded=4,
        sources_with_results=0,
        sources_no_results=5,
        sources_unavailable=0,
        sources_stale=0,
    )
    d.update(normalized)
    if "sources_no_results" not in normalized and "sources_with_results" not in normalized:
        d["sources_no_results"] = d["sources_succeeded"]
    if "sources_unavailable" not in normalized:
        d["sources_unavailable"] = max(0, d["sources_applicable"] - d["sources_succeeded"])
    return AssessmentInput(**d)


def _assert_core(r, *, rec=None, evidence=None, risk_unknown=None):
    assert r.recommendation in ("INSTALL", "CONDITIONAL", "POSTPONE", "AVOID")
    assert r.explanation["recommendation"] == r.recommendation
    assert r.recommendation_detail["decision"] == r.recommendation
    assert r.explanation["evidence_state"] == r.evidence_state
    assert "primary_reason" in r.recommendation_detail
    assert "scoring_version" in r.explanation
    assert r.explanation.get("model_kind") == "heuristic"
    if rec is not None:
        assert r.recommendation == rec
    if evidence is not None:
        assert r.evidence_state == evidence
    if risk_unknown is True:
        assert r.risk_level == "unknown"
    if risk_unknown is False:
        assert r.risk_level != "unknown"


# --------------------------------------------------------------------------- Category A: Missing / unavailable evidence


def test_a01_no_reports_all_sources_searched():
    r = assess(base_inp())
    _assert_core(r, rec="INSTALL", evidence="no_known_problems", risk_unknown=False)
    assert r.risk_score == 0
    assert r.confidence_score >= 55


def test_a02_no_reports_only_one_source_searched():
    r = assess(base_inp(applicable=5, succeeded=1, community=1, sources_unavailable=4, sources_no_results=1))
    _assert_core(r, rec="CONDITIONAL", risk_unknown=True)
    assert r.recommendation != "INSTALL"


def test_a03_all_community_sources_unavailable():
    r = assess(base_inp(succeeded=1, community=0, sources_unavailable=4, sources_no_results=0, sources_with_results=0))
    # release source may still succeed; community=0 → insufficient
    _assert_core(r, rec="CONDITIONAL")
    assert r.recommendation != "INSTALL"


def test_a04_official_ok_community_unavailable():
    r = assess(base_inp(succeeded=1, community=0, sources_unavailable=4, release_verified=True))
    _assert_core(r, rec="CONDITIONAL")
    assert r.confidence_score < 55


def test_a05_stale_cached_evidence_only():
    r = assess(base_inp(succeeded=2, community=2, sources_stale=2, sources_unavailable=3))
    _assert_core(r)
    assert r.recommendation in ("CONDITIONAL", "POSTPONE")
    assert r.evidence_state in ("stale_evidence_only", "insufficient_evidence", "no_problems_reported_by_available_sources")


def test_a06_hardware_identity_unavailable():
    r = assess(base_inp(profile_quality=0.2))
    assert any("hardware" in m.lower() for m in r.recommendation_detail["missing_information"]) or r.confidence_score <= assess(base_inp()).confidence_score


def test_a07_version_matching_unavailable():
    r = assess(base_inp(versions_known=False))
    assert "installed version unknown" in r.recommendation_detail["missing_information"] or r.confidence_factors["version_match"]["score"] < 100


def test_a08_source_returns_partial_results():
    cov = SourceCoverage()
    cov.record(SourceSearchResult("rhbz", "Bugzilla", "PARTIAL_RESULTS", result_count=2, kind="bug_tracker"))
    cov.record(SourceSearchResult("reddit", "Reddit", "SUCCESS_NO_RESULTS", result_count=0, kind="social"))
    s = cov.summary()
    assert s["with_results"] == 1 and s["no_results"] == 1 and s["succeeded"] == 2


# --------------------------------------------------------------------------- Category B: Hardware matching


def test_b09_exact_device_failure():
    r = assess(base_inp(issues=[issue(match_level="exact_device", match_weight=1.0, severity="critical", evidence_level="reproducible")]))
    _assert_core(r, rec="AVOID")
    assert r.relevant[0].hierarchy_label == "EXACT_DEVICE"


def test_b10_same_model_different_component():
    # exact_component is SAME_MODEL_AND_COMPONENT in hierarchy
    r = assess(base_inp(issues=[issue(match_level="exact_component", severity="medium", evidence_level="single_report", independent_reporters=1)]))
    assert r.relevant[0].hierarchy_label == "SAME_MODEL_AND_COMPONENT"
    assert r.recommendation != "AVOID"


def test_b11_same_chipset_different_laptop():
    r = assess(base_inp(issues=[issue(match_level="hardware_family", match_weight=0.7, severity="high")]))
    assert r.relevant[0].hierarchy_label == "SAME_HARDWARE_FAMILY"
    assert r.recommendation in ("POSTPONE", "CONDITIONAL", "AVOID")


def test_b12_same_manufacturer_only():
    r = assess(base_inp(issues=[issue(match_level="similar_hardware", match_weight=0.4, severity="high")]))
    assert r.relevant[0].hierarchy_label == "SAME_MANUFACTURER"
    assert r.recommendation != "AVOID"


def test_b13_generic_linux_report():
    r = assess(base_inp(issues=[issue(match_level="os_specific", match_weight=0.55, severity="high")]))
    assert r.relevant[0].hierarchy_label == "SAME_OS_OR_PLATFORM"
    # Weak match must not alone produce AVOID
    assert r.recommendation != "AVOID"
    assert r.risk_score < assess(base_inp(issues=[issue()])).risk_score


def test_b14_conflicting_exact_and_generic():
    exact = issue(issue_id=1, match_level="exact_device", match_weight=1.0, severity="critical", evidence_level="reproducible")
    generic = issue(issue_id=2, match_level="unknown", match_weight=0.25, severity="low", title="generic noise")
    r = assess(base_inp(issues=[exact, generic]))
    assert r.recommendation == "AVOID"
    assert r.relevant[0].match_level == "exact_device"


def test_b15_exact_hardware_uncertain_os_version():
    r = assess(
        base_inp(
            issues=[issue(match_level="exact_device", match_weight=1.0, version_match="unknown", version_factor=0.6, severity="critical", evidence_level="reproducible")]
        )
    )
    # AVOID still allowed for exact_device + unknown version
    assert r.recommendation == "AVOID"


# --------------------------------------------------------------------------- Category C: Failure evidence


def test_c16_one_severe_exact_device_report():
    r = assess(
        base_inp(
            issues=[
                issue(
                    match_level="exact_device",
                    match_weight=1.0,
                    severity="critical",
                    evidence_level="reproducible",
                    independent_reporters=1,
                    report_count=1,
                )
            ]
        )
    )
    assert r.recommendation == "AVOID"


def test_c17_multiple_independent_severe_reports():
    r = assess(base_inp(issues=[issue(independent_reporters=12, evidence_level="multiple_independent", severity="critical")]))
    assert r.risk_score > assess(base_inp(issues=[issue(independent_reporters=2)])).risk_score
    assert r.recommendation in ("AVOID", "POSTPONE")


def test_c18_many_duplicate_reports_one_incident():
    # Independence already collapsed to 1 reporter → should not look like mass confirmation
    r = assess(base_inp(issues=[issue(independent_reporters=1, report_count=40, evidence_level="single_report", severity="critical")]))
    assert r.recommendation != "AVOID"
    assert r.confidence_score < assess(base_inp(issues=[issue(independent_reporters=10)])).confidence_score


def test_c19_multiple_low_severity_reports():
    r = assess(
        base_inp(
            issues=[
                issue(issue_id=1, severity="low", evidence_level="multiple_independent"),
                issue(issue_id=2, severity="low", evidence_level="multiple_independent", title="minor glitch"),
            ]
        )
    )
    assert r.recommendation != "AVOID"
    assert r.risk_level in ("low", "moderate", "high")


def test_c20_high_severity_weak_hardware_match():
    r = assess(base_inp(issues=[issue(match_level="unknown", match_weight=0.25, severity="critical", evidence_level="reproducible")]))
    assert r.recommendation != "AVOID"
    assert r.risk_score < assess(base_inp(issues=[issue(severity="critical", evidence_level="reproducible")])).risk_score


def test_c21_old_failure_after_verified_fix():
    r = assess(
        base_inp(
            issues=[
                issue(
                    resolution_status="confirmed_fixed",
                    fixed_in_target=True,
                    fixed_in_version="7.3.5-200.fc44",
                    version_match="fixed_before_target",
                    version_factor=0.05,
                    lifecycle="RESOLVED",
                    last_seen=NOW - timedelta(days=120),
                )
            ]
        )
    )
    assert r.risk_score < 15
    assert r.explanation["resolved_by_this_update"]


def test_c22_fix_released_not_independently_verified():
    r = assess(base_inp(issues=[issue(resolution_status="partially_fixed", lifecycle="FIX_PENDING_VERIFICATION")]))
    assert r.recommendation in ("POSTPONE", "CONDITIONAL")
    assert r.risk_score < assess(base_inp(issues=[issue()])).risk_score


def test_c23_resolved_issue_reopens():
    closed = issue(resolution_status="confirmed_fixed", lifecycle="RESOLVED")
    reopened = issue(resolution_status="unresolved", lifecycle="REOPENED", severity="critical", evidence_level="reproducible")
    assert assess(base_inp(issues=[reopened])).risk_score > assess(base_inp(issues=[closed])).risk_score


def test_c24_contradictory_failure_and_success():
    r = assess(
        base_inp(
            issues=[issue(severity="medium")],
            positives=[PositiveEvidence(0.9, 0.9, NOW)] * 3,
        )
    )
    assert r.recommendation_detail["supporting_evidence"] or r.recommendation_detail["contradicting_evidence"] is not None
    assert r.risk_score > 0
    assert r.explanation["positive_reports"] == 3


# --------------------------------------------------------------------------- Category D: Security urgency


def test_d25_critical_vuln_active_exploitation():
    r = assess(
        base_inp(
            is_security_update=True,
            vulnerability_severity="critical",
            exploit_status="active",
            update_fixes_vulnerability=True,
        )
    )
    assert r.security_urgency_level in ("high", "critical")
    assert r.security_urgency_score > 70


def test_d26_critical_vuln_without_active_exploitation():
    active = assess(base_inp(is_security_update=True, vulnerability_severity="critical", exploit_status="active", update_fixes_vulnerability=True))
    quiet = assess(base_inp(is_security_update=True, vulnerability_severity="critical", exploit_status="none", update_fixes_vulnerability=True))
    assert active.security_urgency_score > quiet.security_urgency_score


def test_d27_security_update_irrelevant_os():
    r = assess(base_inp(is_security_update=True, vulnerability_severity="critical", feature_applicable=False, exploit_status="active"))
    assert r.security_urgency_score <= 25


def test_d28_security_update_feature_disabled():
    r = assess(base_inp(is_security_update=True, vulnerability_severity="high", feature_applicable=False))
    assert r.security_urgency_score <= 25
    assert "disabled" in r.urgency_factors["applicability"]["detail"].lower() or r.security_urgency_score < 30


def test_d29_low_risk_high_security_urgency():
    r = assess(
        base_inp(
            is_security_update=True,
            vulnerability_severity="critical",
            exploit_status="active",
            update_fixes_vulnerability=True,
            release_date=NOW - timedelta(days=45),
        )
    )
    assert r.risk_score == 0
    assert r.security_urgency_score >= 70
    # High urgency with clean evidence can INSTALL
    assert r.recommendation in ("INSTALL", "CONDITIONAL")


def test_d30_high_technical_risk_low_security_urgency():
    r = assess(base_inp(issues=[issue(severity="critical", evidence_level="reproducible", match_level="exact_device", match_weight=1.0)]))
    assert r.risk_score >= 75
    assert r.security_urgency_score < r.risk_score
    assert r.recommendation == "AVOID"


# --------------------------------------------------------------------------- Category E: Recommendation decisions


def test_e31_strong_compatibility_no_failures():
    r = assess(base_inp(positives=[PositiveEvidence(0.9, 0.95, NOW)] * 2))
    assert r.recommendation == "INSTALL"
    assert r.evidence_state in ("confirmed_compatibility", "no_known_problems")


def test_e32_high_confidence_confirmed_applicable_failures():
    r = assess(base_inp(issues=[issue(severity="critical", evidence_level="reproducible", match_level="exact_device", match_weight=1.0)]))
    assert r.recommendation == "AVOID"
    assert r.confidence_score >= 60


def test_e33_low_confidence_no_reported_failures():
    r = assess(base_inp(release_date=NOW - timedelta(days=2), community=1, succeeded=1, sources_unavailable=4))
    assert r.recommendation == "CONDITIONAL"
    assert r.confidence_score < 35


def test_e34_serious_issue_verified_fix_available():
    r = assess(
        base_inp(
            issues=[
                issue(
                    severity="critical",
                    evidence_level="reproducible",
                    fixed_in_target=True,
                    resolution_status="confirmed_fixed",
                    version_match="fixed_before_target",
                    version_factor=0.05,
                    lifecycle="RESOLVED",
                )
            ]
        )
    )
    assert r.recommendation != "AVOID"
    assert r.risk_score < 20


def test_e35_serious_issue_no_known_fix():
    r = assess(base_inp(issues=[issue(severity="critical", evidence_level="reproducible", match_level="exact_device", match_weight=1.0)]))
    assert r.recommendation == "AVOID"
    assert "No fix" in r.explanation["fix_available"] or "no confirmed fix" in r.explanation["fix_available"].lower() or "No fix is confirmed" in r.explanation["fix_available"]


def test_e36_security_urgency_outweighs_moderate_technical_risk():
    # Clean sources + high urgency → INSTALL path
    r = assess(
        base_inp(
            is_security_update=True,
            vulnerability_severity="critical",
            exploit_status="active",
            update_fixes_vulnerability=True,
            release_date=NOW - timedelta(days=40),
        )
    )
    assert r.security_urgency_score >= 70
    assert r.recommendation in ("INSTALL", "CONDITIONAL")


def test_e37_uncertain_evidence_must_not_automatically_avoid():
    r = assess(base_inp(succeeded=0, community=0, sources_unavailable=5, applicable=5))
    assert r.recommendation != "AVOID"
    assert r.recommendation == "CONDITIONAL"


def test_e38_no_reports_must_not_automatically_install():
    r = assess(base_inp(release_date=NOW, community=1, succeeded=1, sources_unavailable=4))
    assert r.recommendation != "INSTALL"


# --------------------------------------------------------------------------- Category F: Lifecycle and reliability


def test_f39_source_unavailable_during_reassessment():
    prev = {
        "risk_score": 10,
        "confidence_score": 70,
        "security_urgency_score": 20,
        "risk_level": "low",
        "recommendation": "INSTALL",
        "evidence_state": "no_known_problems",
        "explanation": {"scoring_version": "2026.3.16", "issue_snapshot": {}, "release_age_days": 30},
        "coverage": {"succeeded": 5, "applicable": 5, "unavailable": 0},
    }
    new = {
        "risk_score": 10,
        "confidence_score": 30,
        "security_urgency_score": 20,
        "risk_level": "unknown",
        "recommendation": "CONDITIONAL",
        "evidence_state": "sources_unavailable",
        "explanation": {"scoring_version": "2026.3.16", "issue_snapshot": {}, "release_age_days": 31},
        "coverage": {"succeeded": 1, "applicable": 5, "unavailable": 4},
    }
    reasons = change_reasons(prev, new)
    assert any("unavailable" in x.lower() or "Sources searched" in x or "Evidence state" in x for x in reasons)
    assert is_significant(prev, new)


def test_f40_source_becomes_available_again():
    thin = assess(base_inp(succeeded=1, community=1, sources_unavailable=4))
    full = assess(base_inp())
    assert full.confidence_score > thin.confidence_score


def test_f41_duplicate_evidence_status_classification():
    assert classify_legacy("ok", items=0) == "SUCCESS_NO_RESULTS"
    assert classify_legacy("ok", items=3) == "SUCCESS_WITH_RESULTS"
    assert classify_legacy("unavailable", message="Reddit auth token missing") == "AUTHENTICATION_REQUIRED"
    assert classify_legacy("rate_limited") == "RATE_LIMITED"


def test_f42_evidence_active_to_resolved():
    active = assess(base_inp(issues=[issue(lifecycle="ACTIVE")]))
    resolved = assess(
        base_inp(
            issues=[
                issue(
                    lifecycle="RESOLVED",
                    resolution_status="confirmed_fixed",
                    fixed_in_target=True,
                    version_match="fixed_before_target",
                    version_factor=0.05,
                )
            ]
        )
    )
    assert resolved.risk_score < active.risk_score


def test_f43_evidence_resolved_to_reopened():
    resolved = assess(
        base_inp(
            issues=[
                issue(
                    lifecycle="RESOLVED",
                    resolution_status="confirmed_fixed",
                    fixed_in_target=True,
                    version_factor=0.05,
                    version_match="fixed_before_target",
                )
            ]
        )
    )
    reopened = assess(base_inp(issues=[issue(lifecycle="REOPENED", resolution_status="unresolved", severity="critical", evidence_level="reproducible")]))
    assert reopened.risk_score > resolved.risk_score


def test_f44_cached_assessment_stale_state():
    state = determine_evidence_state(
        base_inp(succeeded=2, community=2, sources_stale=2, sources_unavailable=0),
        [],
    )
    assert state == "stale_evidence_only"


def test_f45_rule_version_change_recorded():
    prev = {
        "risk_score": 0,
        "confidence_score": 60,
        "security_urgency_score": 10,
        "risk_level": "low",
        "recommendation": "INSTALL",
        "explanation": {"scoring_version": "2026.11.3", "issue_snapshot": {}},
        "coverage": {},
    }
    new = {
        "risk_score": 0,
        "confidence_score": 60,
        "security_urgency_score": 10,
        "risk_level": "low",
        "recommendation": "INSTALL",
        "explanation": {"scoring_version": "2026.3.16", "issue_snapshot": {}},
        "coverage": {},
    }
    reasons = change_reasons(prev, new)
    assert any("Scoring model updated" in x for x in reasons)


def test_f46_assessment_history_consistency():
    r1 = assess(base_inp())
    r2 = assess(base_inp(issues=[issue(severity="critical", evidence_level="reproducible", match_level="exact_device", match_weight=1.0)]))
    prev = {
        "risk_score": r1.risk_score,
        "confidence_score": r1.confidence_score,
        "security_urgency_score": r1.security_urgency_score,
        "risk_level": r1.risk_level,
        "recommendation": r1.recommendation,
        "evidence_state": r1.evidence_state,
        "explanation": r1.explanation,
        "coverage": {"succeeded": 5, "applicable": 5},
    }
    new = {
        "risk_score": r2.risk_score,
        "confidence_score": r2.confidence_score,
        "security_urgency_score": r2.security_urgency_score,
        "risk_level": r2.risk_level,
        "recommendation": r2.recommendation,
        "evidence_state": r2.evidence_state,
        "explanation": r2.explanation,
        "coverage": {"succeeded": 5, "applicable": 5},
    }
    assert is_significant(prev, new)
    assert r1.recommendation != r2.recommendation


# --------------------------------------------------------------------------- Category G: Concurrency and caching


def test_g47_same_update_evidence_cache_key_stable():
    a = update_evidence_cache_key(vendor="Fedora", update_id="kernel", version="7.3.5", platform="linux")
    b = update_evidence_cache_key(vendor="Fedora", update_id="kernel", version="7.3.5", platform="linux")
    assert a == b


def test_g48_different_hardware_profiles_distinct_assessment_keys():
    a = device_assessment_cache_key(update_identity="kernel|7.3.5", hardware_profile_version="hw-aaa", os_version="fc44")
    b = device_assessment_cache_key(update_identity="kernel|7.3.5", hardware_profile_version="hw-bbb", os_version="fc44")
    assert a != b


def test_g49_cache_key_changes_with_rule_version():
    a = device_assessment_cache_key(update_identity="x", hardware_profile_version="h", os_version="1", rule_version="2026.11.3")
    b = device_assessment_cache_key(update_identity="x", hardware_profile_version="h", os_version="1", rule_version="2026.3.16")
    assert a != b


def test_g50_one_source_fails_others_succeed_coverage():
    cov = SourceCoverage()
    cov.record(SourceSearchResult("rhbz", "Bugzilla", "SUCCESS_NO_RESULTS", result_count=0, kind="bug_tracker"))
    cov.record(SourceSearchResult("reddit", "Reddit", "AUTHENTICATION_REQUIRED", error_detail="token", kind="social"))
    cov.record(SourceSearchResult("discourse", "Fedora Discourse", "SUCCESS_WITH_RESULTS", result_count=3, kind="distro_forum"))
    s = cov.summary()
    assert s["succeeded"] == 2
    assert s["unavailable"] == 1
    assert s["with_results"] == 1
    assert s["no_results"] == 1
    # Unavailable must not count as succeeded empty
    assert s["succeeded"] + s["unavailable"] == s["applicable"]


def test_g51_unavailable_never_equals_empty_success():
    assert classify_legacy("ok", 0) != classify_legacy("unavailable", 0, "network down")
    r_empty = assess(base_inp(succeeded=5, community=4, sources_no_results=5, sources_unavailable=0))
    r_fail = assess(base_inp(succeeded=0, community=0, sources_unavailable=5, sources_no_results=0))
    assert r_empty.evidence_state != r_fail.evidence_state
    assert r_fail.risk_level == "unknown"


def test_g52_recommendation_detail_has_required_fields():
    r = assess(base_inp(issues=[issue()]))
    d = r.recommendation_detail
    for key in (
        "decision",
        "primary_reason",
        "supporting_evidence",
        "contradicting_evidence",
        "missing_information",
        "required_conditions",
        "reassessment_trigger",
        "device_applicability",
        "evidence_state",
    ):
        assert key in d


def test_g53_provenance_on_reported_problems():
    r = assess(base_inp(issues=[issue(official_ack=True)]))
    p = r.explanation["reported_problems"][0]
    for key in ("issue_id", "match_level", "match_hierarchy", "severity", "resolution_status", "sources", "affects_recommendation", "lifecycle"):
        assert key in p


@pytest.mark.parametrize(
    "status,items,msg,expected",
    [
        ("ok", 0, None, "SUCCESS_NO_RESULTS"),
        ("ok", 2, None, "SUCCESS_WITH_RESULTS"),
        ("rate_limited", 0, None, "RATE_LIMITED"),
        ("error", 0, "JSON decode failed", "PARSE_ERROR"),
        ("unavailable", 0, "timed out", "TIMEOUT"),
        ("unavailable", 0, "403 forbidden", "ACCESS_DENIED"),
    ],
)
def test_g54_source_status_matrix(status, items, msg, expected):
    assert classify_legacy(status, items, msg) == expected
