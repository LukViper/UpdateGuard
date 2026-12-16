"""Explains why an assessment changed relative to the previous one."""

from __future__ import annotations

SIGNIFICANT_SCORE_DELTA = 5.0


def change_reasons(prev: dict | None, new: dict) -> list[str]:
    """`prev`/`new` contain risk_score, confidence_score, security_urgency_score,
    risk_level, recommendation, explanation (with issue_snapshot) and coverage."""
    if prev is None:
        return ["Initial assessment."]
    reasons: list[str] = []
    old_model, new_model = prev["explanation"].get("scoring_version"), new["explanation"].get("scoring_version")
    if old_model != new_model:
        reasons.append(f"Scoring model updated ({old_model or 'unversioned'} → {new_model}).")
    if prev.get("evidence_state") and new.get("evidence_state") and prev["evidence_state"] != new["evidence_state"]:
        reasons.append(f"Evidence state changed from {prev['evidence_state']} to {new['evidence_state']}.")
    old_u = prev.get("security_urgency_score")
    new_u = new.get("security_urgency_score")
    if old_u is not None and new_u is not None and abs(old_u - new_u) >= SIGNIFICANT_SCORE_DELTA:
        reasons.append(f"Security urgency changed from {old_u:.0f} to {new_u:.0f}.")
    old_issues = prev["explanation"].get("issue_snapshot", {})
    new_issues = new["explanation"].get("issue_snapshot", {})
    for iid, snap in new_issues.items():
        if iid not in old_issues:
            reasons.append(f"New applicable issue: “{snap['title']}” ({snap['severity']}, {snap['match'].replace('_', ' ')}).")
            continue
        old = old_issues[iid]
        if snap["status"] != old["status"]:
            reasons.append(
                f"Official status of “{snap['title']}” changed from {old['status'].replace('_', ' ')} to {snap['status'].replace('_', ' ')}."
            )
        if snap.get("lifecycle") and old.get("lifecycle") and snap["lifecycle"] != old["lifecycle"]:
            reasons.append(f"Lifecycle of “{snap['title']}” changed from {old['lifecycle']} to {snap['lifecycle']}.")
        if snap["independent"] > old["independent"]:
            reasons.append(
                f"Independent reporters for “{snap['title']}” increased from {old['independent']} to {snap['independent']}."
            )
        if snap["match"] != old["match"]:
            reasons.append(
                f"Compatibility of “{snap['title']}” changed from {old['match'].replace('_', ' ')} to {snap['match'].replace('_', ' ')}."
            )
        if snap["severity"] != old["severity"]:
            reasons.append(f"Severity of “{snap['title']}” changed from {old['severity']} to {snap['severity']}.")
    for iid, snap in old_issues.items():
        if iid not in new_issues:
            reasons.append(f"Issue no longer applicable or resolved for this version: “{snap['title']}”.")
    old_cov, new_cov = prev.get("coverage", {}), new.get("coverage", {})
    if old_cov.get("succeeded") != new_cov.get("succeeded"):
        reasons.append(
            f"Sources searched successfully changed from {old_cov.get('succeeded')} to {new_cov.get('succeeded')} of {new_cov.get('applicable')}."
        )
    if old_cov.get("unavailable") != new_cov.get("unavailable") and new_cov.get("unavailable") is not None:
        reasons.append(f"Unavailable sources changed from {old_cov.get('unavailable', 0)} to {new_cov.get('unavailable')}.")
    if not reasons:
        old_age = prev["explanation"].get("release_age_days")
        new_age = new["explanation"].get("release_age_days")
        if old_age is not None and new_age is not None and new_age > old_age:
            reasons.append(
                f"Longer observation window ({old_age:.0f} → {new_age:.0f} days since release) without new applicable reports."
            )
        else:
            reasons.append("Evidence aged or was re-weighted.")
    return reasons


def is_significant(prev: dict | None, new: dict) -> bool:
    if prev is None:
        return True
    urg_delta = abs((prev.get("security_urgency_score") or 0) - (new.get("security_urgency_score") or 0))
    return (
        prev["recommendation"] != new["recommendation"]
        or prev["risk_level"] != new["risk_level"]
        or abs(prev["risk_score"] - new["risk_score"]) >= SIGNIFICANT_SCORE_DELTA
        or abs(prev["confidence_score"] - new["confidence_score"]) >= 2 * SIGNIFICANT_SCORE_DELTA
        or urg_delta >= SIGNIFICANT_SCORE_DELTA
        or (prev.get("evidence_state") or "") != (new.get("evidence_state") or "")
    )
