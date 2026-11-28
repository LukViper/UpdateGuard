from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from app.schemas.profile import MatchingComponent, MatchingProfile
from app.services.http import HttpClient
from app.services.nlp.extraction import RawReport


@dataclass
class UpdateCandidate:
    source_key: str
    vendor_slug: str
    vendor_name: str
    component_type: str
    product: str
    version: str
    current_version: str | None
    component_label: str
    component_category: str | None = None
    component_vendor_id: str | None = None
    external_id: str | None = None
    release_date: datetime | None = None
    release_notes: str | None = None
    known_issues: list[dict] = field(default_factory=list)
    fixed_references: list[dict] = field(default_factory=list)
    supported_hardware: list[str] = field(default_factory=list)
    supported_os: list[str] = field(default_factory=list)
    official_url: str | None = None
    install_url: str | None = None
    verification: str = "verified"
    extra: dict = field(default_factory=dict)
    feedback: list[RawReport] = field(default_factory=list)


@dataclass
class ManualCheck:
    component_label: str
    vendor: str
    reason: str
    official_url: str


class UpdateSourceAdapter(Protocol):
    key: str
    name: str
    requires_credentials: bool

    def applies_to(self, profile: MatchingProfile) -> bool: ...

    def available(self) -> tuple[bool, str | None]: ...

    def discover(self, profile: MatchingProfile, http: HttpClient) -> list[UpdateCandidate]: ...


def strip_html(html: str | None, limit: int = 6000) -> str | None:
    if not html:
        return None
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", html, flags=re.I)
    text = re.sub(r"<li[^>]*>", "• ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    text = re.sub(r"&quot;", '"', text)
    text = re.sub(r"&lt;", "<", text)
    text = re.sub(r"&gt;", ">", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()[:limit] or None


def component_label(c: MatchingComponent) -> str:
    return c.product_name or c.vendor_name or c.category.upper()


def gpus_by_vendor(profile: MatchingProfile, pci_vendor: str) -> list[MatchingComponent]:
    return [c for c in profile.components_of("gpu") if c.vendor_id == pci_vendor]
