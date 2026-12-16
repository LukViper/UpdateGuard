# Security Urgency Scoring

**Model kind:** heuristic  
**Independent of** technical risk and confidence.

Measures the cost of *delaying* an update (vulnerability pressure), not the risk of installing it.

## Factors

| Factor | Weight | Inputs |
|--------|--------|--------|
| vulnerability_severity | 0.35 | none/low/medium/high/critical/unknown → 0–1 |
| exploit_status | 0.25 | none=0.15, unknown=0.45, poc=0.75, active=1.0 |
| applicability | 0.20 | Match strength of security issues, or platform default for security updates |
| exposure | 0.10 | Higher for mandatory/security updates |
| update_relevance | 0.10 | Whether this update is documented to fix the vuln |

Hard cap at 25 when `feature_applicable=False`.

## Inference

If explicit vulnerability fields are omitted, urgency is inferred from:

- Issue categories in `{security, privilege_escalation, remote_code_execution, vulnerability}`
- `is_security_update` on the assessment input (Windows cumulative/security, or product name containing “security”)

## Policy interaction

High urgency (≥70) with low/moderate technical risk and adequate confidence may prefer **INSTALL** when evidence_state allows. High urgency never alone produces **AVOID**.
