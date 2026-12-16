# Technical Risk Scoring

**Model kind:** heuristic (not a calibrated failure probability)  
**Scoring version:** `2026.12.16`  
**Module:** `backend/app/services/risk/engine.py`

Technical risk measures potential damage from installing an update, derived from **applicable failure evidence only**. It is independent of confidence and security urgency.

**Technical risk states:** `CONFIRMED_LOW_RISK` | `OBSERVED_LOW_RISK` | `ELEVATED_RISK` | `HIGH_RISK` | `UNKNOWN`.  
A numeric score of 0 with incomplete coverage is **UNKNOWN**, never presented as proven LOW risk.  
Evidence freshness uses **collection/verification age**, not update release age. Zero reports do not inflate independent-report confidence. Official release metadata is not compatibility confirmation.

## Formula

For each issue with `relevance = match_weight × version_factor ≥ min_relevance` (default 0.1):

| Factor | Weight | Score (0–100) |
|--------|--------|----------------|
| `community_impact` | 0.25 | `100 × (1 − exp(−n_eff/3))` where `n_eff = Σ independent_reporters × source_reliability × relevance × risk_match_scale × resolution_factor` |
| `issue_severity` | 0.30 | max of `SEVERITY × EVIDENCE_FACTOR × resolution_factor × risk_match_scale × min(1, 0.4+relevance)` |
| `device_compatibility` | 0.30 | `100 × max(relevance × risk_match_scale × resolution_factor × sev_scale)` |
| `freshness_resolution` | 0.15 | max of recency × resolution × risk_match_scale × relevance clamp |

`risk_score = min(100, Σ contribution)`.

Severity map: low=20, medium=45, high=75, critical=100.  
Evidence factors: unverified=0.3, single_report=0.6, multiple_independent=0.85, reproducible/vendor_confirmed=1.0.

## Match scaling (`RISK_MATCH_SCALE`)

Weak matches must not dominate technical risk:

| Internal level | Scale |
|----------------|-------|
| exact_device | 1.0 |
| exact_component | 0.95 |
| hardware_family | 0.75 |
| similar_hardware | 0.35 |
| os_specific / kernel_specific | 0.20 |
| unknown | 0.10 |
| not_applicable | 0.0 |

## Missing data

- No applicable issues → factor scores are 0 (**observed** failure evidence is empty).
- `risk_level` is `unknown` when `evidence_state` is `insufficient_evidence`, `sources_unavailable`, `stale_evidence_only`, or `no_problems_reported_by_available_sources`.
- `risk_level` is `low` for `no_known_problems` / `confirmed_compatibility` with score &lt; 25 — this means “no scored failures,” **not** “proven safe.”
- Resolution: fixed in target → factor 0.05; confirmed_fixed elsewhere → 0.5; partially_fixed → 0.6.

## Levels

| Score | Level |
|-------|-------|
| &lt; 25 | low |
| &lt; 50 | moderate |
| &lt; 75 | high |
| ≥ 75 | critical |
| (incomplete evidence, no failures) | unknown |

Weights are overridable via `UG_RISK_WEIGHTS` / `RiskConfig.from_overrides`.
