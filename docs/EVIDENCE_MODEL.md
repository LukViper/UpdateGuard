# Evidence Model

## Provenance

Community reports (`community_reports`) store source, URL, content hash, author hash, extraction fields, and `duplicate_of_id`. Issues cluster reports; `AssessmentEvidence` links each assessment to the issues/reports/resolutions used.

Assessment explanation includes per-problem provenance: match level, hierarchy label, lifecycle, sources, and `affects_recommendation`.

## Evidence states

| State | Meaning |
|-------|---------|
| confirmed_problem | Applicable failure evidence exists |
| confirmed_compatibility | Strong positive reports, no failures |
| no_known_problems | Adequate coverage + observation; no failures |
| no_problems_reported_by_available_sources | Searched sources quiet, but some unavailable |
| insufficient_evidence | Too few sources and/or thin observation window |
| sources_unavailable | No successful applicable searches |
| stale_evidence_only | Only stale cached evidence |

These states are **not** interchangeable with “risk = 0.”

## Lifecycle

Mapped from resolution into assessment issue snapshots:

| Lifecycle | When |
|-----------|------|
| ACTIVE | Unresolved / unknown |
| UNDER_INVESTIGATION | Tracker under investigation |
| FIX_PENDING_VERIFICATION | Partially fixed |
| RESOLVED | Confirmed fixed or fixed in target |
| REOPENED | Previously fixed, now unresolved again |

Historical assessments remain append-only; resolving an issue reduces active risk contribution but does not delete evidence.

## Deduplication

Implemented in `nlp/dedup.py`: canonical URL, content hash, crosspost, embedding similarity. Independence counts distinct reporters and excludes duplicates — copied posts do not inflate independent confirmation.
