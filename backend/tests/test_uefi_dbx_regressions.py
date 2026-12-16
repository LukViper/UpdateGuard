"""Regression tests for assessment logic / evidence reporting defects (UEFI dbx class).

Deterministic — no network. Does not hardcode expected recommendation scores for the
scenario fixture beyond structural invariants.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.services.pipeline import UpdateCoverage
from app.services.risk.engine import (
    AssessmentInput,
    PositiveEvidence,
    assess,
)
from app.services.risk.source_status import SourceCoverage, SourceSearchResult, classify_legacy

NOW = datetime(2026, 12, 16, tzinfo=UTC)
RELEASE = datetime(2026, 7, 7, tzinfo=UTC)


def _dbx_inp(**kw) -> AssessmentInput:
    d = dict(
        component_type="system-firmware",
        target_version="20260707",
        release_date=RELEASE,
        release_verified=True,
        issues=[],
        positives=[],
        sources_applicable=3,
        sources_succeeded=2,
        source_reliability_avg=0.85,
        profile_quality=0.9,
        versions_known=True,
        now=NOW,
        last_collected_at=NOW,
        community_sources_succeeded=1,
        sources_with_results=1,
        sources_no_results=1,
        sources_unavailable=1,
        sources_stale=0,
        is_security_update=True,
        product="UEFI dbx",
        component_label="UEFI dbx",
        installed_version="20260402",
        secure_boot_enabled=False,
    )
    d.update(kw)
    return AssessmentInput(**d)


def test_01_zero_reports_complete_coverage():
    r = assess(
        _dbx_inp(
            sources_applicable=3,
            sources_succeeded=3,
            community_sources_succeeded=2,
            sources_unavailable=0,
            sources_no_results=3,
            sources_with_results=0,
            release_date=NOW - timedelta(days=40),
            secure_boot_enabled=True,
            vulnerability_applicability="applicable",
            vulnerability_severity="high",
        )
    )
    assert r.risk_score == 0
    assert r.technical_risk_state in ("OBSERVED_LOW_RISK", "CONFIRMED_LOW_RISK", "UNKNOWN")
    if r.evidence_state in ("insufficient_evidence", "sources_unavailable", "stale_evidence_only", "no_problems_reported_by_available_sources"):
        assert r.risk_level == "unknown"
        assert r.technical_risk_state == "UNKNOWN"
    assert r.confidence_factors["independent_reports"]["score"] < 30
    assert r.recommendation_detail["policy_id"]


def test_02_zero_reports_incomplete_coverage():
    r = assess(_dbx_inp())
    assert r.evidence_state == "insufficient_evidence"
    assert r.technical_risk_state == "UNKNOWN"
    assert r.risk_level == "unknown"
    assert r.risk_score == 0
    assert r.recommendation == "CONDITIONAL"
    assert any("incomplete" in m.lower() or "unavailable" in m.lower() or "fewer than two" in m.lower() for m in r.recommendation_detail["missing_information"])


def test_03_official_release_metadata_not_compatibility_confirmation():
    r = assess(_dbx_inp())
    oc = r.confidence_factors["official_confirmation"]
    assert oc["status"] == "RELEASE_METADATA_ONLY"
    assert "not an official compatibility confirmation" in oc["detail"].lower() or "not an official compatibility" in oc["detail"].lower()
    assert any("compatibility confirmation" in m.lower() for m in r.recommendation_detail["missing_information"])


def test_04_fresh_collection_of_old_evidence():
    # Release is old; collection is today → freshness high from retrieval age.
    r = assess(_dbx_inp(last_collected_at=NOW, release_date=RELEASE))
    fresh = r.confidence_factors["evidence_freshness"]
    adj = r.confidence_factors["_adjustments"]
    assert adj["collection_age_days"] == 0.0 or adj["collection_age_days"] < 1
    assert adj["release_age_days"] and adj["release_age_days"] > 100
    assert fresh["score"] >= 90
    assert "release age" in fresh["detail"].lower()


def test_05_old_collection_of_recent_evidence():
    # Collection is stale even if release is recent.
    old_collection = NOW - timedelta(days=120)
    recent_release = NOW - timedelta(days=5)
    r = assess(_dbx_inp(last_collected_at=old_collection, release_date=recent_release, sources_succeeded=3, community_sources_succeeded=2, sources_unavailable=0))
    fresh = r.confidence_factors["evidence_freshness"]
    adj = r.confidence_factors["_adjustments"]
    assert adj["collection_age_days"] >= 100
    assert adj["release_age_days"] is not None and adj["release_age_days"] < 10
    assert fresh["score"] <= 40


def test_06_secure_boot_disabled_dbx():
    r = assess(_dbx_inp(secure_boot_enabled=False))
    appl = r.urgency_factors["applicability"]
    assert appl["status"] == "REDUCED"
    assert r.security_urgency_score is not None
    assert r.security_urgency_score > 0
    assert r.security_urgency_score <= 45
    assert "disabled" in appl["detail"].lower()
    assert r.urgency_factors["_applicability_assessment"]["postponement_implications"]


def test_07_secure_boot_enabled_dbx():
    r = assess(
        _dbx_inp(
            secure_boot_enabled=True,
            vulnerability_applicability="applicable",
            vulnerability_severity="high",
        )
    )
    appl = r.urgency_factors["applicability"]
    assert appl["status"] == "APPLICABLE" or "enabled" in appl["detail"].lower()
    assert r.security_urgency_score is not None
    assert r.security_urgency_score > 40
    assert r.security_urgency_level != "unknown"


def test_08_unknown_vulnerability_applicability():
    r = assess(_dbx_inp(secure_boot_enabled=None, vulnerability_applicability=None, vulnerability_severity=None))
    assert r.security_urgency_level == "unknown"
    assert r.security_urgency_score is None
    assert r.explanation["security_urgency_known"] is False
    assert r.urgency_factors["applicability"]["status"] == "UNKNOWN"


def test_09_reproducibility_not_applicable_without_issue():
    r = assess(_dbx_inp())
    repro = r.confidence_factors["reproducibility"]
    assert repro["status"] == "NOT_APPLICABLE"
    assert repro["contribution"] == 0
    assert repro.get("applicable") is False


def test_10_reddit_authentication_failure():
    cov = UpdateCoverage()
    cov.record("fedora_discussion", "Fedora Discussion", "ok", items=0, kind="distro_forum")
    cov.record("reddit", "Reddit", "unavailable", message="OAuth credentials unavailable", items=0, kind="social")
    cov.record("release:lvfs", "LVFS", "ok", items=1, kind="official")
    summary = cov.as_dict()
    reddit = summary["sources"]["reddit"]
    assert reddit["search_status"] == "AUTHENTICATION_REQUIRED" or reddit["result_status"] == "AUTHENTICATION_REQUIRED"
    assert reddit["error_reason"]
    assert summary["unavailable"] >= 1
    assert summary["succeeded"] == 2
    assert summary["community_succeeded"] == 1


def test_11_successful_community_search_zero_results():
    cov = UpdateCoverage()
    cov.record("fedora_discussion", "Fedora Discussion", "ok", items=0, kind="distro_forum")
    summary = cov.as_dict()
    fedora = summary["sources"]["fedora_discussion"]
    assert fedora["search_status"] == "SUCCESS_NO_RESULTS"
    assert fedora["result_count"] == 0
    assert fedora["applicable_status"] == "applicable"
    assert summary["no_results"] == 1
    assert summary["succeeded"] == 1
    assert summary["community_succeeded"] == 1


def test_12_source_coverage_dashboard_status_consistency():
    cov = UpdateCoverage()
    cov.record("fedora_discussion", "Fedora Discussion", "ok", items=0, kind="distro_forum")
    cov.record("reddit", "Reddit", "unavailable", message="OAuth token missing", items=0, kind="social")
    cov.record("release:lvfs", "LVFS", "ok", items=1, kind="official")
    summary = cov.as_dict()
    assert summary["applicable"] == 3
    assert summary["succeeded"] == 2
    assert summary["with_results"] == 1
    assert summary["no_results"] == 1
    assert summary["unavailable"] == 1
    assert summary["community_succeeded"] == 1
    for key, src in summary["sources"].items():
        assert src["source_name"]
        assert src["search_status"] == src["result_status"]
        assert src["result_count"] == src["items"]
        assert "applicable_status" in src
        # Dashboard must not drop SUCCESS_NO_RESULTS into a blank status.
        if key == "fedora_discussion":
            assert src["search_status"] == "SUCCESS_NO_RESULTS"
        if key == "reddit":
            assert src["status"] != "ok"
            assert src["error_reason"]


def test_13_missing_evidence_in_recommendation_explanation():
    r = assess(_dbx_inp())
    missing = r.recommendation_detail["missing_information"]
    assert missing
    assert "No critical gaps" not in " ".join(missing)
    assert r.explanation["missing_information"] == missing
    assert any("UNKNOWN" in m or "insufficient" in m.lower() or "unavailable" in m.lower() or "fewer than" in m.lower() for m in missing)


def test_14_recommendation_auditable_policy_identifier():
    r = assess(_dbx_inp())
    assert r.recommendation_detail["policy_id"].startswith("policy.")
    assert r.explanation["policy_id"] == r.recommendation_detail["policy_id"]
    assert r.recommendation_detail["decision"] == r.recommendation


def test_15_contradictory_evidence():
    r = assess(
        _dbx_inp(
            positives=[PositiveEvidence(0.9, 0.9, NOW)],
            release_verified=True,
        )
    )
    assert r.recommendation_detail["contradicting_evidence"]
    assert any("release" in (c.get("why") or "").lower() or "positive" in (c.get("why") or "").lower() for c in r.recommendation_detail["contradicting_evidence"])


def test_uefi_dbx_scenario_end_to_end_invariants():
    """Supplied UEFI dbx example — structural invariants only (no hardcoded scores)."""
    cov = UpdateCoverage()
    cov.record("fedora_discussion", "Fedora Discussion", "ok", items=0, kind="distro_forum")
    cov.record("reddit", "Reddit", "unavailable", message="Reddit OAuth unavailable", items=0, kind="social")
    cov.record("release:lvfs", "LVFS", "ok", items=1, kind="official")
    coverage = cov.as_dict()

    r = assess(
        _dbx_inp(
            sources_applicable=coverage["applicable"],
            sources_succeeded=coverage["succeeded"],
            community_sources_succeeded=coverage["community_succeeded"],
            sources_with_results=coverage["with_results"],
            sources_no_results=coverage["no_results"],
            sources_unavailable=coverage["unavailable"],
            secure_boot_enabled=False,
            last_collected_at=NOW,
        )
    )

    # Missing vs negative evidence
    assert r.technical_risk_state == "UNKNOWN"
    assert r.risk_level == "unknown"
    assert r.evidence_state == "insufficient_evidence"
    assert r.evidence_presentation in ("no_matching_evidence", "no_evidence")

    # Incomplete coverage explained
    assert coverage["succeeded"] == 2 and coverage["applicable"] == 3
    assert any("source" in m.lower() for m in r.recommendation_detail["missing_information"])

    # Zero reports ≠ proof of safety
    assert r.confidence_factors["independent_reports"]["score"] < 40
    assert r.recommendation != "INSTALL"

    # Release metadata ≠ compatibility confirmation
    assert r.confidence_factors["official_confirmation"]["status"] == "RELEASE_METADATA_ONLY"

    # Security urgency from applicability (Secure Boot disabled → reduced, not zero/high invent)
    assert r.security_urgency_score is not None
    assert 0 < r.security_urgency_score <= 45

    # Defensible recommendation with policy id
    assert r.recommendation == "CONDITIONAL"
    assert r.recommendation_detail["policy_id"]
    assert r.recommendation_detail["primary_reason"]
    assert r.recommendation_detail["missing_information"]


def test_classify_legacy_oauth_message():
    assert classify_legacy("unavailable", message="Reddit OAuth unavailable") == "AUTHENTICATION_REQUIRED"


def test_source_coverage_rich_parity():
    rich = SourceCoverage()
    rich.record(
        SourceSearchResult(
            source_id="fedora_discussion",
            source_name="Fedora Discussion",
            result_status="SUCCESS_NO_RESULTS",
            result_count=0,
            kind="distro_forum",
            searched_at=NOW,
        )
    )
    rich.record(
        SourceSearchResult(
            source_id="reddit",
            source_name="Reddit",
            result_status="AUTHENTICATION_REQUIRED",
            error_detail="OAuth unavailable",
            kind="social",
            searched_at=NOW,
        )
    )
    s = rich.summary()
    assert s["no_results"] == 1
    assert s["unavailable"] == 1
    assert s["community_succeeded"] == 1
