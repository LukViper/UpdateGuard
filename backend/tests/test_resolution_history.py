from __future__ import annotations

from sqlalchemy import select

from app.db.models import CommunityReport, Issue, OfficialResolution, ReportSource, UpdateRelease
from app.services.notifications import transitions
from app.services.resolution import (
    apply_status,
    bugzilla_state,
    combine,
    github_state,
    launchpad_state,
    refresh_issue_resolution,
)
from app.services.risk.history import change_reasons, is_significant


def test_bugzilla_mapping():
    assert bugzilla_state("NEW").status == "unresolved"
    assert bugzilla_state("ASSIGNED").status == "under_investigation"
    assert bugzilla_state("CLOSED ERRATA").status == "confirmed_fixed"
    assert bugzilla_state("CLOSED WONTFIX").status == "unresolved"
    assert bugzilla_state("CLOSED EOL").status == "unknown"
    assert bugzilla_state("VERIFIED").status == "partially_fixed"


def test_launchpad_mapping():
    assert launchpad_state("Fix Released").status == "confirmed_fixed"
    assert launchpad_state("Triaged").acknowledged
    assert launchpad_state("New").status == "unresolved" and not launchpad_state("New").acknowledged
    assert launchpad_state("Invalid").status == "unknown"


def test_github_mapping():
    assert github_state("open", []).status == "unresolved"
    assert github_state("open", ["bug"]).status == "under_investigation"
    st = github_state("closed:completed", [])
    assert st.status == "confirmed_fixed" and "may not be in your installed version" in st.note
    assert github_state("closed:not_planned", []).status == "unknown"


def test_combine_is_conservative():
    fixed, open_ = bugzilla_state("CLOSED ERRATA"), bugzilla_state("NEW")
    assert combine([fixed, open_]).status == "partially_fixed"
    assert combine([fixed, fixed]).status == "confirmed_fixed"
    assert combine([bugzilla_state("CLOSED EOL")]).status == "unknown"


def _setup_issue(db, status="NEW"):
    src = ReportSource(key="rhbz", name="Red Hat Bugzilla", kind="bug_tracker", base_url="https://bugzilla.redhat.com", reliability=0.85, is_official=True)
    db.add(src)
    db.flush()
    issue = Issue(title="mt7921e wifi drops", severity="high")
    db.add(issue)
    db.flush()
    db.add(CommunityReport(source_id=src.id, external_id="2449176", url="https://bugzilla.redhat.com/show_bug.cgi?id=2449176", title="mt7921e wifi drops", content_hash="h", issue_id=issue.id, tracker_status=status))
    db.flush()
    return issue


def test_status_history_is_append_only(db):
    issue = _setup_issue(db)
    assert apply_status(db, issue, "under_investigation", "tracker_status", "Bugzilla") is not None
    assert apply_status(db, issue, "under_investigation", "tracker_status", "Bugzilla") is None  # no-op
    apply_status(db, issue, "confirmed_fixed", "tracker_status", "Bugzilla", fixed_in="7.3.5")
    rows = db.scalars(select(OfficialResolution).order_by(OfficialResolution.id)).all()
    assert [(r.previous_status, r.status) for r in rows] == [("unknown", "under_investigation"), ("under_investigation", "confirmed_fixed")]
    assert issue.fixed_in_version == "7.3.5"


def test_tracker_status_drives_issue_status(db):
    issue = _setup_issue(db, "ASSIGNED")
    refresh_issue_resolution(db, issue)
    assert issue.resolution_status == "under_investigation"
    assert issue.official_ack


def test_release_fix_list_marks_fixed_in_that_release(db):
    issue = _setup_issue(db)
    db.add(UpdateRelease(source_key="fedora_bodhi", component_type="kernel", product="kernel (Fedora 44)", version="7.3.5-200.fc44", fixed_references=[{"tracker": "rhbz", "id": "2449176", "title": "x"}]))
    db.flush()
    res = refresh_issue_resolution(db, issue)
    assert res.method == "release_fix_list"
    assert issue.resolution_status == "confirmed_fixed"
    assert issue.fixed_in_version == "7.3.5-200.fc44"


def test_manual_status_is_not_overridden_by_trackers(db):
    issue = _setup_issue(db, "NEW")
    apply_status(db, issue, "confirmed_fixed", "manual", "Vendor advisory", fixed_in="7.3.6")
    assert refresh_issue_resolution(db, issue) is None
    assert issue.resolution_status == "confirmed_fixed"


def _snap(rec, risk, issues=None, model="v1", resolved=None):
    return {
        "recommendation": rec,
        "risk_level": "critical" if risk >= 75 else "high" if risk >= 50 else "moderate" if risk >= 25 else "low",
        "risk_score": risk,
        "confidence_score": 70,
        "coverage": {"applicable": 5, "succeeded": 5},
        "explanation": {"scoring_version": model, "issue_snapshot": issues or {}, "resolved_by_this_update": resolved or [], "summary": "s"},
    }


ISSUE = {"title": "mt7921 wifi gone", "severity": "high", "match": "exact_component", "status": "unresolved", "independent": 3}


def test_change_reasons_explain_transitions():
    prev = _snap("INSTALL", 10)
    new = _snap("POSTPONE", 55, {"7": ISSUE})
    assert is_significant(prev, new)
    reasons = change_reasons(prev, new)
    assert any("New applicable issue" in r for r in reasons)
    grown = _snap("AVOID", 80, {"7": {**ISSUE, "independent": 9}})
    assert any("increased from 3 to 9" in r for r in change_reasons(new, grown))
    fixed = _snap("POSTPONE", 40, {"7": {**ISSUE, "status": "confirmed_fixed"}})
    assert any("changed from unresolved to confirmed fixed" in r for r in change_reasons(grown, fixed))
    assert change_reasons(None, new) == ["Initial assessment."]


def test_small_changes_are_not_significant():
    assert not is_significant(_snap("POSTPONE", 40), _snap("POSTPONE", 42))


def test_notifications_for_transitions():
    prev = _snap("INSTALL", 10)
    new = _snap("AVOID", 80, {"7": ISSUE})
    new["reasons"] = ["New applicable issue"]
    kinds = {n.kind for n in transitions(prev, new, "Linux kernel", "7.3.5", is_new_update=False)}
    assert kinds == {"critical_warning", "became_risky", "new_regression"}
    fixed = _snap("INSTALL", 5, {}, resolved=[{"issue_id": 7, "title": "mt7921 wifi gone"}])
    assert {n.kind for n in transitions(new, fixed, "Linux kernel", "7.3.5", False)} == {"issue_fixed"}
    assert [n.kind for n in transitions(None, prev, "Linux kernel", "7.3.5", True)] == ["new_update"]
