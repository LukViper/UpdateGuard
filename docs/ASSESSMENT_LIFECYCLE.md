# Assessment Lifecycle

Assessments are **append-only**. Each run creates a new `RiskAssessment` with `is_current=True` and marks the previous current row false.

## Preserved fields

- Assessment id, device_update_id, timestamps
- risk / confidence / security_urgency scores and levels
- evidence_state, recommendation, factors, weights, explanation, coverage
- `AssessmentEvidence` links (issues, reports, resolutions)
- `RiskHistory` with previous ids, score deltas, change_reasons

## Reassessment

Triggered by scheduler (stale `last_assessed_at`) or `POST .../assess`. Pipeline recalculates affected device updates after shared evidence collection.

`change_reasons()` records: scoring model updates, evidence_state changes, urgency deltas, new/resolved issues, reporter growth, coverage/unavailable shifts.

Significance (`is_significant`): recommendation or risk_level change, risk ±5, confidence ±10, urgency ±5, or evidence_state change.
