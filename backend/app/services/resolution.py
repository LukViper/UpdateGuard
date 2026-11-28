"""Official resolution tracking.

An issue's status changes only on official evidence: tracker status from the bug tracker
that owns the report, a release's own fixed-bug list (e.g. Bodhi update bugs), or a
vendor known-issue status. Community "it works now" posts never mark an issue fixed, and
absence of an issue from release notes is not treated as a fix. Every change is appended
to ``official_resolutions``; history is never overwritten.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CommunityReport, Issue, OfficialResolution, ReportSource, UpdateRelease, utcnow
from app.services.http import HttpClient, RateLimited, SourceUnavailable
from app.services.versioning import compare_versions

log = logging.getLogger(__name__)

STATUS_ORDER = ("unknown", "unresolved", "under_investigation", "partially_fixed", "confirmed_fixed")


@dataclass(frozen=True)
class TrackerState:
    status: str
    acknowledged: bool
    note: str


_BZ_FIXED = {"ERRATA", "CURRENTRELEASE", "NEXTRELEASE", "RAWHIDE"}
_BZ_UNRESOLVED_CLOSED = {"WONTFIX", "CANTFIX", "UPSTREAM", "DEFERRED"}


def bugzilla_state(raw: str) -> TrackerState:
    status, _, resolution = raw.upper().partition(" ")
    if status == "CLOSED":
        if resolution in _BZ_FIXED:
            return TrackerState("confirmed_fixed", True, f"Closed {resolution}")
        if resolution in _BZ_UNRESOLVED_CLOSED:
            return TrackerState("unresolved", True, f"Closed {resolution} without a Fedora fix")
        return TrackerState("unknown", False, f"Closed {resolution or 'without resolution'}")
    if status in ("VERIFIED", "RELEASE_PENDING"):
        return TrackerState("partially_fixed", True, f"{status}: fix verified but not yet in a stable release")
    if status in ("ASSIGNED", "POST", "MODIFIED", "ON_QA"):
        return TrackerState("under_investigation", True, status)
    return TrackerState("unresolved", False, status or "NEW")


def launchpad_state(raw: str) -> TrackerState:
    s = raw.strip().lower()
    if s == "fix released":
        return TrackerState("confirmed_fixed", True, "Fix Released")
    if s in ("fix committed", "in progress", "triaged"):
        return TrackerState("under_investigation", True, raw)
    if s == "confirmed":
        return TrackerState("unresolved", True, "Confirmed")
    if s == "won't fix":
        return TrackerState("unresolved", True, "Won't Fix")
    if s in ("new", "incomplete"):
        return TrackerState("unresolved", False, raw)
    return TrackerState("unknown", False, raw or "unknown")


_GH_ACK_LABELS = ("bug", "confirmed", "regression", "triaged", "accepted")


def github_state(raw: str, labels: list[str] | None) -> TrackerState:
    state, _, reason = raw.partition(":")
    acked = any(any(a in lab.lower() for a in _GH_ACK_LABELS) for lab in labels or [])
    if state == "closed" and reason == "completed":
        return TrackerState("confirmed_fixed", True, "Closed as completed upstream; the fix may not be in your installed version yet")
    if state == "closed":
        return TrackerState("unknown", acked, f"Closed ({reason or 'no reason'})")
    return TrackerState("under_investigation" if acked else "unresolved", acked, "Open" + (" (maintainer-labelled)" if acked else ""))


def tracker_state(source_key: str, raw: str | None, labels: list[str] | None = None) -> TrackerState | None:
    if not raw:
        return None
    if source_key == "rhbz":
        return bugzilla_state(raw)
    if source_key == "launchpad_bugs":
        return launchpad_state(raw)
    if source_key == "github_issues":
        return github_state(raw, labels)
    return None


def combine(states: list[TrackerState]) -> TrackerState | None:
    """Combines states of the official trackers in one issue cluster conservatively."""
    meaningful = [s for s in states if s.status != "unknown"]
    if not meaningful:
        return states[0] if states else None
    fixed = [s for s in meaningful if s.status == "confirmed_fixed"]
    acked = any(s.acknowledged for s in states)
    if fixed and len(fixed) == len(meaningful):
        return TrackerState("confirmed_fixed", acked, fixed[0].note)
    if fixed:
        return TrackerState("partially_fixed", acked, f"{len(fixed)} of {len(meaningful)} linked bug reports are fixed")
    best = max(meaningful, key=lambda s: STATUS_ORDER.index(s.status))
    return TrackerState(best.status, acked, best.note)


def apply_status(
    db: Session,
    issue: Issue,
    status: str,
    method: str,
    source_name: str,
    source_url: str | None = None,
    fixed_in: str | None = None,
    note: str | None = None,
) -> OfficialResolution | None:
    if status == issue.resolution_status and (fixed_in or None) == (issue.fixed_in_version or None):
        return None
    res = OfficialResolution(
        issue_id=issue.id,
        status=status,
        previous_status=issue.resolution_status,
        fixed_in_version=fixed_in,
        method=method,
        source_name=source_name,
        source_url=source_url,
        note=note,
    )
    db.add(res)
    issue.resolution_status = status
    issue.fixed_in_version = fixed_in
    log.info("issue %s: %s -> %s via %s", issue.id, res.previous_status, status, method)
    return res


def _official_reports(db: Session, issue: Issue) -> list[tuple[CommunityReport, ReportSource]]:
    rows = db.execute(
        select(CommunityReport, ReportSource)
        .join(ReportSource, CommunityReport.source_id == ReportSource.id)
        .where(CommunityReport.issue_id == issue.id, CommunityReport.duplicate_of_id.is_(None))
    ).all()
    return [(r, s) for r, s in rows if s.kind in ("bug_tracker", "code_host")]


def _fix_lists(db: Session, issue: Issue) -> tuple[str, UpdateRelease] | None:
    """Finds the oldest release whose own fixed-bug list contains a bug in this issue."""
    bug_ids = {
        r.external_id
        for r, s in _official_reports(db, issue)
        if s.key == "rhbz"
    }
    if not bug_ids:
        return None
    candidates: list[tuple[str, UpdateRelease]] = []
    for rel in db.scalars(select(UpdateRelease).where(UpdateRelease.fixed_references.is_not(None))):
        for ref in rel.fixed_references or []:
            if ref.get("tracker") == "rhbz" and str(ref.get("id")) in bug_ids:
                candidates.append((str(ref["id"]), rel))
    if not candidates:
        return None
    return min(candidates, key=lambda c: (c[1].component_type, _VersionKey(c[1].version)))


class _VersionKey:
    def __init__(self, v: str):
        self.v = v

    def __lt__(self, other: _VersionKey) -> bool:
        return compare_versions(self.v, other.v) < 0


def _fetch_tracker_status(source_key: str, report: CommunityReport, http: HttpClient) -> tuple[str | None, str | None] | None:
    """Returns (status, fixed_in) for a tracker report by id, or None if unsupported."""
    if source_key == "rhbz":
        data = http.get_json(f"https://bugzilla.redhat.com/rest/bug/{report.external_id}", params={"include_fields": "status,resolution,cf_fixed_in"})
        bug = (data.get("bugs") or [{}])[0]
        return f"{bug.get('status', '')} {bug.get('resolution', '')}".strip(), bug.get("cf_fixed_in") or None
    if source_key == "launchpad_bugs" and report.url.startswith("https://bugs.launchpad.net/"):
        task = http.get_json(report.url.replace("https://bugs.launchpad.net/", "https://api.launchpad.net/1.0/", 1))
        return task.get("status"), None
    if source_key == "github_issues" and report.url.startswith("https://github.com/"):
        api = report.url.replace("https://github.com/", "https://api.github.com/repos/", 1)
        it = http.get_json(api, headers={"Accept": "application/vnd.github+json"})
        return f"{it.get('state')}:{it.get('state_reason') or ''}".rstrip(":"), None
    return None


def refresh_tracker_statuses(db: Session, http: HttpClient, limit: int = 50) -> int:
    """Re-reads the status of tracker reports in issues that are not confirmed fixed.
    Uses read-only, per-id API endpoints; returns the number of changed reports."""
    rows = db.execute(
        select(CommunityReport, ReportSource)
        .join(ReportSource, CommunityReport.source_id == ReportSource.id)
        .join(Issue, CommunityReport.issue_id == Issue.id)
        .where(
            ReportSource.key.in_(("rhbz", "launchpad_bugs", "github_issues")),
            CommunityReport.duplicate_of_id.is_(None),
            Issue.resolution_status != "confirmed_fixed",
        )
        .order_by(CommunityReport.last_observed_at)
        .limit(limit)
    ).all()
    changed = 0
    for report, source in rows:
        try:
            fetched = _fetch_tracker_status(source.key, report, http)
        except RateLimited:
            break
        except (SourceUnavailable, ValueError, KeyError, IndexError) as exc:
            log.info("tracker refresh skipped for %s: %s", report.url, exc)
            continue
        except Exception as exc:  # network errors must not abort the batch
            log.warning("tracker refresh failed for %s: %s", report.url, exc)
            continue
        if fetched is None:
            continue
        status, fixed_in = fetched
        report.last_observed_at = utcnow()
        if status and (status != report.tracker_status or (fixed_in and fixed_in != report.tracker_fixed_in)):
            report.tracker_status = status
            report.tracker_fixed_in = fixed_in or report.tracker_fixed_in
            changed += 1
            issue = db.get(Issue, report.issue_id)
            if issue is not None:
                refresh_issue_resolution(db, issue)
    db.flush()
    return changed


def refresh_issue_resolution(db: Session, issue: Issue) -> OfficialResolution | None:
    """Recomputes an issue's official status from its tracker reports and release fix lists."""
    if issue.resolution_status and db.scalar(
        select(OfficialResolution.id).where(OfficialResolution.issue_id == issue.id, OfficialResolution.method.in_(("manual", "vendor_known_issue"))).limit(1)
    ):
        # Manual and vendor known-issue statuses are authoritative; trackers do not override them.
        return None

    fix = _fix_lists(db, issue)
    if fix:
        bug_id, rel = fix
        return apply_status(
            db, issue, "confirmed_fixed", "release_fix_list", f"{rel.product} {rel.version}", rel.official_url,
            fixed_in=rel.version, note=f"Bug {bug_id} is listed as fixed by this release.",
        )

    pairs = _official_reports(db, issue)
    states: list[tuple[TrackerState, CommunityReport, ReportSource]] = []
    for r, s in pairs:
        st = tracker_state(s.key, r.tracker_status, r.labels)
        if st:
            states.append((st, r, s))
    combined = combine([s for s, _, _ in states])
    if combined is None:
        return None
    issue.official_ack = issue.official_ack or combined.acknowledged
    lead = next(((r, s) for st, r, s in states if st.status == combined.status), (states[0][1], states[0][2]))
    fixed_in = next((r.tracker_fixed_in for _, r, _ in states if r.tracker_fixed_in), None) if combined.status == "confirmed_fixed" else None
    return apply_status(db, issue, combined.status, "tracker_status", lead[1].name, lead[0].url, fixed_in=fixed_in, note=combined.note)
