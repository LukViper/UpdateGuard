# Recommendation Policy

Deterministic policy in `decide_recommendation()` (`engine.py`). LLMs never set the decision.

## Decisions

| Decision | When |
|----------|------|
| **AVOID** | Confidence ≥ 60 and an avoid-qualifying issue exists (high/critical, well-evidenced, unfixed, exact device/component or strong family+version) |
| **CONDITIONAL** | Insufficient/unavailable/stale evidence; confidence &lt; 35; mixed/incomplete cases; high urgency with non-trivial residual risk |
| **INSTALL** | Risk &lt; 25, confidence ≥ 55, evidence_state ∈ {no_known_problems, confirmed_compatibility}, community breadth ≥ 2 (or relevant issues none), no avoid-hit — **or** high security urgency outweighs low/moderate risk under the same gates |
| **POSTPONE** | Credible serious issues with plausible applicability that do not meet AVOID |

`INSUFFICIENT_DATA` is retained in API filters for historical rows; new assessments emit **CONDITIONAL**.

## Hard rules

- Missing evidence → never AVOID solely for that reason.
- No reports → never INSTALL without adequate coverage + observation.
- POSTPONE is not the default for every uncertain case (CONDITIONAL covers incomplete evidence).
- Every recommendation includes: primary_reason, supporting/contradicting evidence, missing_information, required_conditions, reassessment_trigger, device_applicability, source coverage (via explanation).

## Thresholds (heuristic)

```
insufficient_below = 35
install_max_risk = 25
install_min_confidence = 55
avoid_min_confidence = 60
postpone_min_risk = 40
high_urgency_threshold = 70
```
