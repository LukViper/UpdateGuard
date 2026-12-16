# Confidence Scoring

**Model kind:** heuristic  
**Module:** `backend/app/services/risk/engine.py`

Confidence measures how reliable and complete the evidence base is. It does **not** measure how risky the update is.

## Factors (with relevant issues)

| Factor | Weight | Meaning |
|--------|--------|---------|
| independent_reports | 0.20 | `1 − exp(−Σ reporters×relevance / 4)` |
| source_reliability | 0.15 | Relevance-weighted average reliability |
| hardware_match | 0.15 | Top issue match weight |
| version_match | 0.15 | Top issue version match quality |
| reproducibility | 0.10 | Reproducible / vendor-confirmed evidence |
| official_confirmation | 0.10 | Tracker/vendor status known |
| evidence_freshness | 0.15 | Age of newest applicable report |

Multiplied by `coverage_mult = 0.4 + 0.6 × (succeeded/applicable)`.

## Factors (no relevant issues)

Observation window + positive feedback drive scores. Confidence is capped so silence is not treated as strong proof:

- Breadth: `min(1, community_sources_succeeded / 2)`
- Base cap: `20 + 70 × obs_eff × coverage × breadth` (+ positive boost)
- If evidence_state ∈ {insufficient_evidence, sources_unavailable, stale_evidence_only}: cap ≤ 49

Observation curve: day 0→0.05 … day 21→1.0; unknown release date → 0.3.

## Missing data

| Situation | Effect |
|-----------|--------|
| Sources unavailable | Low coverage ratio; hard cap; evidence_state=`sources_unavailable` |
| Thin community coverage (&lt;2) | Breadth &lt; 1; INSTALL blocked |
| Incomplete hardware profile | Lower `hardware_match` / missing_information |
| Unknown installed version | version_match factor 0.5 |

Confidence level uses the same numeric bands as risk (`low`/`moderate`/`high`/`critical`).
