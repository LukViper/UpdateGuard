"""Report ingestion, duplicate detection, clustering into issues and issue aggregation."""

from __future__ import annotations

import logging
import math
import re
from collections import Counter

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.security import hash_author
from app.db.models import CommunityReport, Issue, IssueClassification, ReportQueryLink, ReportSource, utcnow
from app.services.nlp import taxonomy as tx
from app.services.nlp.dedup import (
    ClusterState,
    DedupItem,
    IndependenceInput,
    assign_cluster,
    canonical_url,
    content_hash,
    count_independent,
    find_duplicate,
)
from app.services.nlp.extraction import RawReport, extract
from app.services.nlp.llm import LlmRefiner
from app.services.nlp.similarity import Embedder
from app.services.resolution import refresh_issue_resolution, tracker_state
from app.services.versioning import aware

log = logging.getLogger(__name__)

EXCERPT_CHARS = 2000
TRACKER_KINDS = ("bug_tracker", "code_host", "official")


_TEMPLATE = re.compile(
    r"please confirm[^.]*\.(?:[^.]*\b(?:tracker|kernels?|driver)\b[^.]*\.)?"
    r"|nvidia open gpu kernel modules version|operating system and version|kernel release|hardware: gpu|bug incidence|more info"
    r"|nvidia-bug-report\.log(?:\.gz)?|steps to reproduce|to reproduce|expected behaviou?r|actual behaviou?r|describe the bug"
    r"|additional context|system information|#{1,6}|[-*]\s*\[[ x]\]|```",
    re.I,
)


def _embed_text(title: str, body: str | None) -> str:
    """Title-weighted text with issue-template boilerplate removed, so reports that merely
    share a tracker's template do not look similar."""
    cleaned = re.sub(r"\s+", " ", _TEMPLATE.sub(" ", body or "")).strip()
    return f"{title}\n{title}\n{cleaned[:1000]}"


class ReportProcessor:
    def __init__(self, settings: Settings, embedder: Embedder, refiner: LlmRefiner | None = None):
        self.settings = settings
        self.embedder = embedder
        self.refiner = refiner

    # ------------------------------------------------------------------ ingest

    def ingest(self, db: Session, reports: list[RawReport], query_key: str | None) -> list[int]:
        """Upserts reports and links them to the query that found them. Returns report ids."""
        if not reports:
            return []
        sources = {s.key: s for s in db.scalars(select(ReportSource))}
        new: list[tuple[CommunityReport, RawReport]] = []
        ids: list[int] = []
        for raw in reports:
            source = sources.get(raw.source_key)
            if source is None:
                log.warning("unknown report source %s; skipping", raw.source_key)
                continue
            row = db.scalar(select(CommunityReport).where(CommunityReport.source_id == source.id, CommunityReport.external_id == raw.external_id[:200]))
            if row is None:
                row = CommunityReport(
                    source_id=source.id,
                    external_id=raw.external_id[:200],
                    thread_id=(raw.thread_id or "")[:200] or None,
                    url=raw.url[:800],
                    title=(raw.title or "(untitled)")[:500],
                    body_excerpt=(raw.body or "")[:EXCERPT_CHARS],
                    author_hash=hash_author(self.settings.author_hash_salt, raw.source_key, raw.author) if raw.author else None,
                    published_at=raw.published_at,
                    content_hash=content_hash(raw.title, raw.body),
                )
                self._apply_extraction(row, raw)
                db.add(row)
                new.append((row, raw))
            else:
                row.last_observed_at = utcnow()
                if raw.engagement:
                    row.engagement = raw.engagement
                if raw.labels:
                    row.labels = raw.labels
                if (raw.tracker_status or None) != row.tracker_status or (raw.tracker_fixed_in or None) != row.tracker_fixed_in:
                    row.tracker_status = raw.tracker_status
                    row.tracker_fixed_in = raw.tracker_fixed_in
                    if row.issue_id:
                        # Re-evaluate the issue's official status on the next processing pass.
                        row.processed = False
            db.flush()
            ids.append(row.id)
            if query_key and not db.scalar(select(ReportQueryLink.id).where(ReportQueryLink.query_key == query_key, ReportQueryLink.report_id == row.id)):
                db.add(ReportQueryLink(query_key=query_key, report_id=row.id))
        if new:
            vectors = self.embedder.encode([_embed_text(r.title, r.body_excerpt) for r, _ in new])
            for (row, _), vec in zip(new, vectors, strict=True):
                row.embedding = [round(x, 5) for x in vec]
                row.embedding_backend = self.embedder.name
        db.flush()
        return ids

    def _apply_extraction(self, row: CommunityReport, raw: RawReport) -> None:
        ex = extract(raw)
        if self.refiner is not None and self.refiner.enabled and ex.sentiment != "works":
            ex = self.refiner.refine(raw, ex)
        row.category = ex.category
        row.severity = ex.severity
        row.sentiment = ex.sentiment
        row.evidence_type = ex.evidence_type
        row.reproducible = ex.reproducible
        row.resolution_confirmed = ex.resolution_confirmed
        row.hardware_models = ex.hardware_models
        row.hardware_families = ex.hardware_families
        row.hardware_ids = ex.hardware_ids
        row.laptop_mentions = ex.laptop_mentions
        row.os_mentions = ex.os_mentions
        row.version_mentions = ex.version_mentions
        row.extraction_method = ex.method
        row.engagement = raw.engagement or None
        row.tracker_status = raw.tracker_status
        row.tracker_fixed_in = raw.tracker_fixed_in
        row.tracker_importance = raw.tracker_importance
        row.labels = raw.labels or None
        row.crosspost_of = raw.crosspost_of

    # ------------------------------------------------------------------ dedup + cluster

    def process_pending(self, db: Session) -> set[int]:
        """Deduplicates and clusters unprocessed reports. Returns ids of issues that changed."""
        pending = list(db.scalars(select(CommunityReport).where(CommunityReport.processed.is_(False)).order_by(CommunityReport.published_at.is_(None), CommunityReport.published_at, CommunityReport.id)))
        touched: set[int] = set()
        sources = {s.id: s for s in db.scalars(select(ReportSource))}
        for report in pending:
            if report.issue_id is not None:
                # Already clustered; only tracker state changed.
                touched.add(report.issue_id)
                report.processed = True
                continue
            pool = self._candidate_pool(db, report)
            item = self._dedup_item(report, sources)
            dup = find_duplicate(item, [self._dedup_item(r, sources) for r in pool], self.embedder.duplicate_threshold)
            if dup:
                original = db.get(CommunityReport, dup[0])
                report.duplicate_of_id = original.duplicate_of_id or original.id if original else dup[0]
                report.duplicate_reason = dup[1]
                if original and original.issue_id:
                    report.issue_id = original.issue_id
                    touched.add(original.issue_id)
                report.processed = True
                continue
            if report.sentiment != "problem" or report.evidence_type == "speculation" and report.category == "other":
                # Positive feedback and non-problem posts are kept as evidence but form no issue.
                report.processed = True
                continue
            issue = self._cluster(db, report, pool, sources)
            report.issue_id = issue.id
            report.processed = True
            touched.add(issue.id)
        db.flush()
        for issue_id in touched:
            issue = db.get(Issue, issue_id)
            if issue is not None:
                self.recompute_issue(db, issue)
        db.flush()
        return touched

    def _candidate_pool(self, db: Session, report: CommunityReport) -> list[CommunityReport]:
        """Reports that could be duplicates or cluster-mates: surfaced by the same queries,
        or sharing URL/content hash anywhere."""
        keys = select(ReportQueryLink.query_key).where(ReportQueryLink.report_id == report.id)
        linked = select(ReportQueryLink.report_id).where(ReportQueryLink.query_key.in_(keys))
        rows = db.scalars(
            select(CommunityReport).where(
                CommunityReport.id != report.id,
                CommunityReport.processed.is_(True),
                or_(CommunityReport.id.in_(linked), CommunityReport.content_hash == report.content_hash, CommunityReport.url == report.url),
            )
        ).all()
        canon = canonical_url(report.url)
        return [r for r in rows if r.duplicate_of_id is None or canonical_url(r.url) == canon]

    def _dedup_item(self, r: CommunityReport, sources: dict[int, ReportSource]) -> DedupItem:
        return DedupItem(
            id=r.id,
            source_key=sources[r.source_id].key,
            url=r.url,
            content_hash=r.content_hash,
            embedding=r.embedding if r.embedding_backend == self.embedder.name and r.embedding else [],
            author_hash=r.author_hash,
            external_id=r.external_id,
            crosspost_of=r.crosspost_of,
        )

    def _cluster(self, db: Session, report: CommunityReport, pool: list[CommunityReport], sources: dict[int, ReportSource]) -> Issue:
        # Posts in the same forum thread / comments on the same bug belong to that thread's issue.
        if report.thread_id:
            same_thread = next((r for r in pool if r.issue_id and r.source_id == report.source_id and r.thread_id == report.thread_id), None)
            if same_thread is not None:
                issue = db.get(Issue, same_thread.issue_id)
                if issue is not None:
                    return issue
        tracker = sources[report.source_id].kind in TRACKER_KINDS
        # A different bug in the same tracker is a different problem unless the tracker
        # itself marks it as a duplicate; such issues are never merged by similarity.
        issue_ids = {r.issue_id for r in pool if r.issue_id}
        if tracker and issue_ids:
            blocked = db.scalars(
                select(CommunityReport.issue_id).where(
                    CommunityReport.issue_id.in_(issue_ids),
                    CommunityReport.source_id == report.source_id,
                    or_(CommunityReport.thread_id.is_(None), CommunityReport.thread_id != (report.thread_id or "")),
                )
            ).all()
            issue_ids -= set(blocked)
        clusters: list[ClusterState] = []
        issues: dict[int, Issue] = {}
        for issue in db.scalars(select(Issue).where(Issue.id.in_(issue_ids))) if issue_ids else []:
            if issue.centroid and issue.classification is not None:
                clusters.append(ClusterState(issue.id, list(issue.centroid), issue.classification.key, set(issue.hardware_families or []), max(1, issue.report_count)))
                issues[issue.id] = issue
        emb = report.embedding or []
        match = assign_cluster(emb, report.category or "other", set(report.hardware_families or []), clusters, self.embedder.cluster_threshold) if emb else None
        if match:
            issue = issues[match.id]
            match.add(emb)
            issue.centroid = [round(x, 5) for x in match.centroid]
            return issue
        classification = db.scalar(select(IssueClassification).where(IssueClassification.key == (report.category or "other")))
        issue = Issue(
            classification_id=classification.id if classification else None,
            title=report.title,
            severity=report.severity or "medium",
            centroid=emb or None,
            report_count=0,
        )
        db.add(issue)
        db.flush()
        return issue

    # ------------------------------------------------------------------ aggregation

    def recompute_issue(self, db: Session, issue: Issue) -> None:
        rows = db.execute(
            select(CommunityReport, ReportSource).join(ReportSource, CommunityReport.source_id == ReportSource.id).where(CommunityReport.issue_id == issue.id)
        ).all()
        originals = [(r, s) for r, s in rows if r.duplicate_of_id is None]
        problems = [(r, s) for r, s in originals if r.sentiment == "problem"]
        issue.report_count = len(originals)
        issue.positive_reports = sum(1 for r, _ in originals if r.sentiment == "works")
        issue.reproducible_reports = sum(1 for r, _ in problems if r.reproducible)
        issue.independent_reporters = count_independent(
            [IndependenceInput(r.author_hash, s.kind, r.duplicate_of_id is not None, r.sentiment, r.reproducible) for r, s in rows]
        )
        if not problems:
            return

        cats = Counter(r.category or "other" for r, _ in problems)
        top_cat = next((c for c, _ in cats.most_common() if c != "other"), "other")
        classification = db.scalar(select(IssueClassification).where(IssueClassification.key == top_cat))
        if classification:
            issue.classification_id = classification.id
        issue.severity = _consensus_severity([r.severity or "medium" for r, _ in problems])

        lead = max(problems, key=lambda p: (p[1].reliability, -(aware(p[0].published_at).timestamp() if p[0].published_at else 0)))
        issue.title = lead[0].title[:500]
        issue.summary = (lead[0].body_excerpt or "")[:600] or None

        def union(attr: str) -> list:
            out: list = []
            for r, _ in problems:
                for v in getattr(r, attr) or []:
                    if v not in out:
                        out.append(v)
            return out

        issue.hardware_families = union("hardware_families")
        issue.hardware_models = union("hardware_models")
        issue.laptop_mentions = union("laptop_mentions")[:10]
        issue.os_mentions = union("os_mentions")
        versions: dict[str, list[str]] = {}
        for r, _ in problems:
            for k, vs in (r.version_mentions or {}).items():
                versions.setdefault(k, [])
                versions[k].extend(v for v in vs if v not in versions[k])
        issue.version_mentions = versions
        dates = [aware(r.published_at) for r, _ in problems if r.published_at]
        issue.first_seen = min(dates) if dates else None
        issue.last_seen = max(dates) if dates else None

        official = [(r, s) for r, s in originals if s.is_official or s.kind in ("bug_tracker", "official")]
        acked = any((st := tracker_state(s.key, r.tracker_status, r.labels)) and st.acknowledged for r, s in originals)
        issue.official_ack = acked or any(s.kind == "official" for _, s in official)

        if issue.official_ack:
            issue.evidence_level = "vendor_confirmed"
        elif issue.reproducible_reports >= 2 or (issue.reproducible_reports >= 1 and issue.independent_reporters >= 2):
            issue.evidence_level = "reproducible"
        elif issue.independent_reporters >= 2:
            issue.evidence_level = "multiple_independent"
        elif issue.independent_reporters == 1:
            issue.evidence_level = "single_report"
        else:
            issue.evidence_level = "unverified"
        refresh_issue_resolution(db, issue)


def _consensus_severity(severities: list[str]) -> str:
    """Highest severity reported by at least 30% of reports (at least one), so a single
    outlier cannot escalate a large cluster but a lone report keeps its own severity."""
    need = max(1, math.ceil(0.3 * len(severities)))
    for level in reversed(tx.SEVERITY_ORDER):
        idx = tx.SEVERITY_ORDER.index(level)
        if sum(1 for s in severities if tx.SEVERITY_ORDER.index(s) >= idx) >= need:
            return level
    return "medium"
