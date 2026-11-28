"""Optional LLM refinement through any OpenAI-compatible chat completions endpoint.

Disabled unless UG_LLM_BASE_URL and UG_LLM_MODEL are set. Works with local servers
such as Ollama (`http://localhost:11434/v1`) without an API key. Any failure falls back
to the rule-based extraction.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.services.nlp import taxonomy as tx
from app.services.nlp.extraction import Extraction, RawReport

log = logging.getLogger(__name__)

_PROMPT = """You classify a user report about a driver, kernel, firmware or OS update.
Respond with JSON only, matching this schema:
{"category": one of %s,
 "severity": "low"|"medium"|"high"|"critical",
 "sentiment": "problem"|"works"|"neutral",
 "reproducible": bool, "resolved": bool, "speculation": bool}
Rules: "works" means the author reports the update working. "speculation" means no concrete
failure is described. Do not infer facts that are not in the text."""


class LlmClassification(BaseModel):
    category: str
    severity: Literal["low", "medium", "high", "critical"]
    sentiment: Literal["problem", "works", "neutral"]
    reproducible: bool
    resolved: bool
    speculation: bool


class LlmRefiner:
    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.enabled = bool(settings.llm_base_url and settings.llm_model)
        self.settings = settings
        self.client = client or httpx.Client(timeout=30)

    def refine(self, report: RawReport, base: Extraction) -> Extraction:
        if not self.enabled:
            return base
        try:
            headers = {"Authorization": f"Bearer {self.settings.llm_api_key}"} if self.settings.llm_api_key else {}
            resp = self.client.post(
                f"{self.settings.llm_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json={
                    "model": self.settings.llm_model,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": _PROMPT % json.dumps([c.key for c in tx.ISSUE_CATEGORIES])},
                        {"role": "user", "content": f"Title: {report.title}\n\n{report.body[:4000]}"},
                    ],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
            parsed = LlmClassification.model_validate_json(content)
        except (httpx.HTTPError, KeyError, IndexError, ValidationError, ValueError) as exc:
            log.warning("LLM refinement failed, using rules: %s", exc)
            return base
        if parsed.category not in tx.CATEGORY_BY_KEY:
            return base
        evidence = base.evidence_type
        if parsed.resolved:
            evidence = "resolved"
        elif parsed.speculation:
            evidence = "speculation"
        elif parsed.reproducible:
            evidence = "reproducible"
        return replace(
            base,
            category=parsed.category,
            severity=parsed.severity,
            sentiment=parsed.sentiment,
            reproducible=parsed.reproducible,
            resolution_confirmed=parsed.resolved or base.resolution_confirmed,
            speculation=parsed.speculation,
            evidence_type=evidence,
            method="llm",
        )
