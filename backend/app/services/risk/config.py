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


@dataclass(frozen=True)
class RiskConfig:
    risk_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_RISK_WEIGHTS))
    confidence_weights: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_CONFIDENCE_WEIGHTS))
    insufficient_below: float = 35.0
    install_max_risk: float = 25.0
    install_min_confidence: float = 55.0
    avoid_min_risk: float = 75.0
    avoid_min_confidence: float = 60.0
    min_relevance: float = 0.1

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


def risk_level(score: float) -> str:
    if score < 25:
        return "low"
    if score < 50:
        return "moderate"
    if score < 75:
        return "high"
    return "critical"
