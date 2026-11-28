"""Explains why an assessment changed relative to the previous one."""

from __future__ import annotations

SIGNIFICANT_SCORE_DELTA = 5.0


def change_reasons(prev: dict | None, new: dict) -> list[str]:
    """`prev`/`new` contain risk_score, confidence_score, risk_level, recommendation,
    explanation (with issue_snapshot) and coverage."""
    if prev is None:
        return ["Initial assessment."]
    reasons: list[str] = []
    old_model, new_model = prev["explanation"].get("scoring_version"), new["explanation"].get("scoring_version")
    if old_model != new_model:
        reasons.append(f"Scoring model updated ({old_model or 'unversioned'} → {new_model}).")
    old_issues = prev["explanation"].get("issue_snapshot", {})
    new_issues = new["explanation"].get("issue_snapshot", {})
    for iid, snap in new_issues.items():
        if iid not in old_issues:
            reasons.append(f"New applicable issue: “{snap['title']}” ({snap['severity']}, {snap['match'].replace('_', ' ')}).")
            continue
        old = old_issues[iid]
        if snap["status"] != old["status"]:
            reasons.append(f"Official status of “{snap['title']}” changed from {old['status'].replace('_', ' ')} to {snap['status'].replace('_', ' ')}.")
        if snap["independent"] > old["independent"]:
            reasons.append(f"Independent reporters for “{snap['title']}” increased from {old['independent']} to {snap['independent']}.")
        if snap["match"] != old["match"]:
            reasons.append(f"Compatibility of “{snap['title']}” changed from {old['match'].replace('_', ' ')} to {snap['match'].replace('_', ' ')}.")
        if snap["severity"] != old["severity"]:
            reasons.append(f"Severity of “{snap['title']}” changed from {old['severity']} to {snap['severity']}.")
    for iid, snap in old_issues.items():
        if iid not in new_issues:
            reasons.append(f"Issue no longer applicable or resolved for this version: “{snap['title']}”.")
    old_cov, new_cov = prev.get("coverage", {}), new.get("coverage", {})
    if old_cov.get("succeeded") != new_cov.get("succeeded"):
        reasons.append(f"Sources searched successfully changed from {old_cov.get('succeeded')} to {new_cov.get('succeeded')} of {new_cov.get('applicable')}.")
    if not reasons:
        old_age = prev["explanation"].get("release_age_days")
        new_age = new["explanation"].get("release_age_days")
        if old_age is not None and new_age is not None and new_age > old_age:
            reasons.append(f"Longer observation window ({old_age:.0f} → {new_age:.0f} days since release) without new applicable reports.")
        else:
            reasons.append("Evidence aged or was re-weighted.")
    return reasons


def is_significant(prev: dict | None, new: dict) -> bool:
    if prev is None:
        return True
    return (
        prev["recommendation"] != new["recommendation"]
        or prev["risk_level"] != new["risk_level"]
        or abs(prev["risk_score"] - new["risk_score"]) >= SIGNIFICANT_SCORE_DELTA
        or abs(prev["confidence_score"] - new["confidence_score"]) >= 2 * SIGNIFICANT_SCORE_DELTA
    )
