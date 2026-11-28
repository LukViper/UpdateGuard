"""Structured extraction from community report text.

The rule-based extractor always runs and is deterministic. When an OpenAI-compatible
LLM endpoint is configured (see `llm.py`) its output can refine category, severity and
flags; identifiers and versions always come from the rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from app.services.nlp import taxonomy as tx


@dataclass
class RawReport:
    """Normalized collector output before persistence."""

    source_key: str
    external_id: str
    url: str
    title: str
    body: str = ""
    author: str | None = None
    published_at: datetime | None = None
    thread_id: str | None = None
    engagement: dict = field(default_factory=dict)
    tracker_status: str | None = None
    tracker_fixed_in: str | None = None
    tracker_importance: str | None = None
    # +1 / -1 / 0 for release feedback systems such as Bodhi
    karma: int | None = None
    accepted_answer: bool = False
    labels: list[str] = field(default_factory=list)
    crosspost_of: str | None = None


@dataclass
class Extraction:
    category: str
    severity: str
    sentiment: str
    evidence_type: str
    reproducible: bool
    resolution_confirmed: bool
    speculation: bool
    hardware_models: list[str]
    hardware_families: list[str]
    hardware_ids: list[str]
    laptop_mentions: list[str]
    os_mentions: list[dict]
    version_mentions: dict[str, list[str]]
    method: str = "rules"


_CAT_COMPILED = [(c, [re.compile(p, re.I) for p in c.patterns]) for c in tx.ISSUE_CATEGORIES]

_PROBLEM = re.compile(
    r"\b(issue|problem|broken|breaks?|regression|bug|not working|doesn'?t work|stopped working|error|fail(?:s|ed|ure)?|crash|cannot|can'?t|unable)\b",
    re.I,
)
_WORKS = re.compile(r"\b(works?(?:ing)? (?:fine|well|great|perfectly|ok)|no (?:issues|problems|regressions)|looks good|all good|everything works|working as expected|\bok\b\s*:)", re.I)
_REPRO = re.compile(
    r"(reproduc(?:ible|ed|e it|es)|every ?time|consistently|100%|always happens|\bbisect|can confirm|confirmed on|same (?:issue|problem) here|also (?:affected|happening|seeing)|\bme too\b)",
    re.I,
)
_RESOLVED = re.compile(r"(\[solved\]|\bsolved\b|\bresolved\b|fixed (?:in|by|with|after)|has been fixed|fix (?:released|committed|landed)|issue is gone|works again|working again)", re.I)
_SPECULATION = re.compile(r"\b(maybe|might be|i think|i guess|not sure|could it be|possibly|wondering if|rumou?r)\b", re.I)
_MILDER = re.compile(r"\b(minor|cosmetic|occasionally|sometimes|rarely|intermittent(?:ly)?)\b", re.I)
_HWID = re.compile(r"\b([0-9a-f]{4}):([0-9a-f]{4})\b", re.I)

_KERNEL = [
    re.compile(r"\b(?:kernel|linux|linux-image-|kernel-(?:core-)?)\s*v?([3-9]\.\d{1,2}(?:\.\d{1,3})?(?:-[\w.]+)?)", re.I),
    re.compile(r"\b([3-9]\.\d{1,2}\.\d{1,3}-\d{3}\.fc\d{2})"),
    re.compile(r"\b([3-9]\.\d{1,2}\.\d{1,3}-\d+-(?:generic|lowlatency))"),
]
_NVIDIA_CTX = re.compile(r"nvidia|geforce|game ready|studio driver|\bdriver\b", re.I)
_NVIDIA_VER = re.compile(r"(?<![\d.])([3-9]\d{2}\.\d{2,3}(?:\.\d{2})?)(?![\d.])")
_MESA = re.compile(r"\bmesa[\s-]*(\d{2}\.\d\.\d+)", re.I)
_FIRMWARE = re.compile(r"(?:linux-firmware|firmware)[\s-]*(20\d{6})", re.I)
_KB = re.compile(r"\bKB\s?(\d{7})\b", re.I)
_WINBUILD = re.compile(r"\b(?:10\.0\.)?(2[2-9]\d{3}\.\d{3,5})\b")
_WINVER = re.compile(r"\b(2[0-9]H[12])\b", re.I)

SEVERITY_FROM_TRACKER = {
    # Launchpad importance / Bugzilla severity
    "critical": "critical",
    "urgent": "critical",
    "high": "high",
    "medium": "medium",
    "low": "low",
    "wishlist": "low",
}


def _dedupe(seq: list[str]) -> list[str]:
    out: list[str] = []
    for s in seq:
        if s not in out:
            out.append(s)
    return out


def version_mentions(text: str) -> dict[str, list[str]]:
    v: dict[str, list[str]] = {}
    kernel = [m.group(1).rstrip(".") for p in _KERNEL for m in p.finditer(text)]
    if kernel:
        v["kernel"] = _dedupe(kernel)
    if _NVIDIA_CTX.search(text):
        nv = [m.group(1) for m in _NVIDIA_VER.finditer(text)]
        if nv:
            v["nvidia"] = _dedupe(nv)
    for key, pat in (("mesa", _MESA), ("firmware", _FIRMWARE), ("windows_build", _WINBUILD)):
        found = _dedupe([m.group(1) for m in pat.finditer(text)])
        if found:
            v[key] = found
    kb = _dedupe([f"KB{m.group(1)}" for m in _KB.finditer(text)])
    if kb:
        v["kb"] = kb
    wv = _dedupe([m.group(1).upper() for m in _WINVER.finditer(text)])
    if wv:
        v["windows_version"] = wv
    return v


def classify_category(text: str) -> str:
    best, best_hits = "other", 0
    for cat, pats in _CAT_COMPILED:
        hits = sum(1 for p in pats if p.search(text))
        # Earlier categories are more severe and win ties.
        if hits > best_hits:
            best, best_hits = cat.key, hits
    return best


def _bump(severity: str, delta: int) -> str:
    i = tx.SEVERITY_ORDER.index(severity)
    return tx.SEVERITY_ORDER[max(0, min(len(tx.SEVERITY_ORDER) - 1, i + delta))]


def extract(report: RawReport) -> Extraction:
    text = f"{report.title}\n{report.body}"
    category = classify_category(text)
    severity = tx.CATEGORY_BY_KEY[category].default_severity
    if category not in ("boot_failure", "data_loss") and any(p.search(text) for p in _CAT_COMPILED[0][1] + _CAT_COMPILED[1][1]):
        severity = "critical"
    elif _MILDER.search(text):
        severity = _bump(severity, -1)
    tracker_sev = SEVERITY_FROM_TRACKER.get((report.tracker_importance or "").lower())
    if tracker_sev and tx.SEVERITY_ORDER.index(tracker_sev) > tx.SEVERITY_ORDER.index(severity):
        severity = tracker_sev

    if report.karma is not None and report.karma > 0:
        sentiment = "works"
    elif report.karma is not None and report.karma < 0:
        sentiment = "problem"
    elif _WORKS.search(text) and not _PROBLEM.search(text):
        sentiment = "works"
    elif category != "other" or _PROBLEM.search(text):
        sentiment = "problem"
    else:
        sentiment = "neutral"

    reproducible = bool(_REPRO.search(text))
    resolved = bool(_RESOLVED.search(text)) or report.accepted_answer
    speculation = bool(_SPECULATION.search(text)) and category == "other"

    models, families = tx.hardware_mentions(text)
    hwids = _dedupe([f"{a.lower()}:{b.lower()}" for a, b in _HWID.findall(text)])

    if resolved:
        evidence = "resolved"
    elif speculation:
        evidence = "speculation"
    elif reproducible:
        evidence = "reproducible"
    else:
        evidence = "individual_complaint"

    return Extraction(
        category=category,
        severity=severity,
        sentiment=sentiment,
        evidence_type=evidence,
        reproducible=reproducible,
        resolution_confirmed=resolved,
        speculation=speculation,
        hardware_models=sorted(models),
        hardware_families=sorted(families),
        hardware_ids=hwids,
        laptop_mentions=tx.laptop_mentions(text),
        os_mentions=tx.os_mentions(text),
        version_mentions=version_mentions(text),
    )
