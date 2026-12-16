"""Heuristic, configurable weights and thresholds for UpdateGuard scoring.

The model is labeled heuristic: weights are not calibrated against a labeled
failure corpus. Override via settings.risk_weights (risk factors only) or by
constructing RiskConfig explicitly in tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_RISK_WEIGHTS = {
    "community_impact": 0.25,
    "issue_severity": 0.30,
    "device_compatibility": 0.30,
    "freshness_resolution": 0.15,
}
DEFAULT_CONFIDENCE_WEIGHTS = {
    "independent_reports": 0.20,
    "source_reliability": 0.15,
    "hardware_match": 0.15,
    "version_match": 0.15,
    "reproducibility": 0.10,
    "official_confirmation": 0.10,
    "evidence_freshness": 0.15,
}
# Security urgency is independent of technical risk.
DEFAULT_URGENCY_WEIGHTS = {
    "vulnerability_severity": 0.35,
    "exploit_status": 0.25,
    "applicability": 0.20,
    "exposure": 0.10,
    "update_relevance": 0.10,
}

# Match levels that may contribute to technical risk. Weaker matches feed confidence
# and explanation but are down-weighted heavily in risk (see RISK_MATCH_SCALE).
RISK_MATCH_SCALE = {
    "exact_device": 1.0,
    "exact_component": 0.95,
    "hardware_family": 0.75,
    "similar_hardware": 0.35,
    "os_specific": 0.20,
    "kernel_specific": 0.20,
    "unknown": 0.10,
    "not_applicable": 0.0,
}

# Product-facing match hierarchy labels (mapped from internal compatibility levels).
MATCH_HIERARCHY = {
    "exact_device": "EXACT_DEVICE",
    "exact_component": "SAME_MODEL_AND_COMPONENT",
    "hardware_family": "SAME_HARDWARE_FAMILY",
    "similar_hardware": "SAME_MANUFACTURER",
    "os_specific": "SAME_OS_OR_PLATFORM",
    "kernel_specific": "SAME_OS_OR_PLATFORM",
    "unknown": "GENERIC_REPORT",
    "not_applicable": "NO_MATCH",
}


@dataclass(frozen=True)
class RiskConfig:
    risk_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_RISK_WEIGHTS))
    confidence_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_CONFIDENCE_WEIGHTS))
    urgency_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_URGENCY_WEIGHTS))
    # Recommendation thresholds (heuristic).
    insufficient_below: float = 35.0
    install_max_risk: float = 25.0
    install_min_confidence: float = 55.0
    avoid_min_risk: float = 75.0
    avoid_min_confidence: float = 60.0
    postpone_min_risk: float = 40.0
    min_relevance: float = 0.1
    # Urgency: security updates with active exploitation can outweigh moderate risk.
    urgency_overrides_risk_below: float = 55.0
    high_urgency_threshold: float = 70.0

    @classmethod
    def from_overrides(cls, risk_weights: dict[str, float] | None) -> RiskConfig:
        weights = dict(DEFAULT_RISK_WEIGHTS)
        if risk_weights:
            unknown = set(risk_weights) - set(weights)
            if unknown:
                raise ValueError(f"unknown risk weight(s): {', '.join(sorted(unknown))}")
            weights.update(risk_weights)
        total = sum(weights.values())
        if total <= 0:
            raise ValueError("risk weights must sum to a positive value")
        return cls(risk_weights={k: v / total for k, v in weights.items()})


def band_level(score: float | None, *, unknown: bool = False) -> str:
    """Map a 0–100 score to LOW/MODERATE/HIGH/CRITICAL/UNKNOWN (API uses lowercase)."""
    if unknown or score is None:
        return "unknown"
    if score < 25:
        return "low"
    if score < 50:
        return "moderate"
    if score < 75:
        return "high"
    return "critical"


def risk_level(score: float) -> str:
    """Backward-compatible helper used by older tests; prefers numeric bands only."""
    return band_level(score, unknown=False)
