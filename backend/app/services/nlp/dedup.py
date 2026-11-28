"""Duplicate detection, issue clustering and independence counting (pure functions).

Duplicates are never counted as independent incidents:
* same canonical URL (re-fetches, tracking parameters)
* identical normalized content (reposts, copy/paste across platforms)
* explicit cross-post markers from the source API
* semantically near-identical text (same author, or different platforms)

Independent reporters = distinct pseudonymous authors over non-duplicate *problem*
reports, excluding news articles. Several comments from one author count once.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from app.services.nlp.similarity import cosine, normalize_text

_TRACKING_PARAMS = ("utm_", "ref", "source", "share_id", "context")


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.").removeprefix("old.").removeprefix("new.")
    path = parts.path.rstrip("/") or "/"
    query = "&".join(
        q for q in parts.query.split("&") if q and not any(q.lower().startswith(t) for t in _TRACKING_PARAMS)
    )
    return urlunsplit(("https", host, path, query, ""))


def content_hash(title: str, body: str) -> str:
    norm = normalize_text(f"{title} {body}")[:800]
    return hashlib.sha256(norm.encode()).hexdigest()


@dataclass
class DedupItem:
    id: int
    source_key: str
    url: str
    content_hash: str
    embedding: list[float]
    author_hash: str | None = None
    external_id: str | None = None
    crosspost_of: str | None = None


def find_duplicate(item: DedupItem, existing: list[DedupItem], duplicate_threshold: float) -> tuple[int, str] | None:
    url = canonical_url(item.url)
    best: tuple[float, int, str] | None = None
    for other in existing:
        if other.id == item.id:
            continue
        if canonical_url(other.url) == url:
            return other.id, "same_url"
        if item.crosspost_of and item.crosspost_of in (other.external_id, other.url):
            return other.id, "cross_post"
        if other.content_hash == item.content_hash:
            return other.id, "repost" if other.source_key == item.source_key else "cross_post"
        sim = cosine(item.embedding, other.embedding)
        if sim >= duplicate_threshold:
            if item.author_hash and item.author_hash == other.author_hash:
                reason = "same_author_repost"
            elif other.source_key != item.source_key:
                reason = "cross_post"
            else:
                reason = "near_duplicate"
            if best is None or sim > best[0]:
                best = (sim, other.id, reason)
    return (best[1], best[2]) if best else None


@dataclass
class ClusterState:
    id: int
    centroid: list[float]
    category: str
    families: set[str] = field(default_factory=set)
    size: int = 1

    def add(self, embedding: list[float]) -> None:
        n = self.size
        self.centroid = [(c * n + e) / (n + 1) for c, e in zip(self.centroid, embedding, strict=True)]
        self.size = n + 1


def _compatible(category: str, families: set[str], cluster: ClusterState) -> bool:
    if category != cluster.category and "other" not in (category, cluster.category):
        return False
    return not (families and cluster.families and not families & cluster.families)


def assign_cluster(embedding: list[float], category: str, families: set[str], clusters: list[ClusterState], threshold: float) -> ClusterState | None:
    best: tuple[float, ClusterState] | None = None
    for c in clusters:
        if not _compatible(category, families, c) or len(c.centroid) != len(embedding):
            continue
        sim = cosine(embedding, c.centroid)
        if sim >= threshold and (best is None or sim > best[0]):
            best = (sim, c)
    return best[1] if best else None


@dataclass
class IndependenceInput:
    author_hash: str | None
    source_kind: str
    is_duplicate: bool
    sentiment: str
    reproducible: bool = False


def count_independent(reports: list[IndependenceInput]) -> int:
    authors: set[str] = set()
    anonymous = 0
    for r in reports:
        if r.is_duplicate or r.sentiment != "problem" or r.source_kind == "news":
            continue
        if r.author_hash:
            authors.add(r.author_hash)
        else:
            anonymous += 1
    return len(authors) + anonymous
