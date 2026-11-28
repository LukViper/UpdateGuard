from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol

from app.services.http import HttpClient
from app.services.nlp.extraction import RawReport


@dataclass(frozen=True)
class SearchQuery:
    """A search scoped to one update context. `key` links results back to the update."""

    key: str
    terms: str
    context: str  # update component type, e.g. kernel | nvidia-driver | windows-cumulative
    os_family: str
    distro: str | None = None
    hardware_families: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()
    news_terms: tuple[str, ...] = ()
    since: date | None = None


@dataclass(frozen=True)
class SourceInfo:
    key: str
    name: str
    kind: str  # bug_tracker | vendor_forum | distro_forum | social | news | release_feedback | code_host | official
    base_url: str
    reliability: float
    is_official: bool = False
    requires_credentials: bool = False


class CommunityCollector(Protocol):
    info: SourceInfo

    def applies_to(self, query: SearchQuery) -> bool: ...

    def available(self) -> tuple[bool, str | None]: ...

    def collect(self, query: SearchQuery, http: HttpClient, limit: int) -> list[RawReport]: ...


def clean_text(s: str | None, limit: int = 3000) -> str:
    if not s:
        return ""
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s).strip()[:limit]


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass
class CollectOutcome:
    source_key: str
    status: str
    reports: list[RawReport] = field(default_factory=list)
    message: str | None = None
