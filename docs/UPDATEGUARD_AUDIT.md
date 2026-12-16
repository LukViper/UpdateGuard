# UpdateGuard Audit — Risk Engine Rebuild

**Date:** 2026-03-16  
**Scope:** Repository inspection prior to implementing independent technical risk, confidence, and security urgency; evidence provenance; source coverage; recommendation policy; dashboard; and tests.

## 1. Existing implementation

### Stack (source of truth)

| Layer | Technology |
|-------|------------|
| Desktop | Tauri 2, React 19, TypeScript, Tailwind |
| System probe | Rust crate `sysprobe` (read-only) |
| Backend | FastAPI, SQLAlchemy 2, Alembic, SQLite/PostgreSQL |
| Scoring | `app/services/risk/engine.py` (`SCORING_VERSION = 2026.11.3`) |

### Pipeline

```
profile → discovery → community collect (TTL cache) → NLP/dedup/cluster
       → compatibility → assess(risk, confidence) → history → notifications
```

### What already works

- Risk and confidence are computed as separate weighted factor sets.
- INSTALL is gated on confidence, observation window, and community source breadth — silence alone does not install.
- AVOID requires well-evidenced, unfixed, high/critical issues with strong hardware/version match.
- Dedup via canonical URL, content hash, crosspost, embeddings.
- Compatibility ladder: exact_device → exact_component → hardware_family → os/kernel → similar → unknown.
- Append-only `RiskAssessment` / `RiskHistory` / `OfficialResolution`.
- Coverage object tracks per-source `ok | unavailable | error | rate_limited`.
- Job manager deduplicates in-flight assessments per device.

### Key paths

| Area | Path |
|------|------|
| Scoring | `backend/app/services/risk/engine.py`, `config.py`, `history.py` |
| Orchestration | `backend/app/services/pipeline.py` |
| Compatibility | `backend/app/services/compatibility.py` |
| Collectors | `backend/app/services/community/` |
| Dedup | `backend/app/services/nlp/dedup.py` |
| Models | `backend/app/db/models.py` |
| API | `backend/app/api/v1/routes.py`, `schemas/api.py` |
| UI detail | `apps/desktop/src/pages/UpdateDetail.tsx` |
| Types | `apps/desktop/src/lib/types.ts` |
| Tests | `backend/tests/test_risk.py` (+ pipeline, compatibility, nlp) |

## 2. Identified defects

1. **Zero-risk presentation:** No applicable issues → `risk_score=0` and `risk_level=low`, which clients can show as “safe” even when recommendation is `INSUFFICIENT_DATA`.
2. **No security urgency axis:** Timing pressure is folded into recommendation / observation window only.
3. **Unavailable vs empty:** Collectors that never `applies_to` a query are omitted from coverage; news/RSS can inflate “community succeeded.”
4. **Weak matches inflate risk:** `os_specific` / `unknown` still contribute to technical risk as if device-specific.
5. **Recommendation vocabulary:** Product policy wants `CONDITIONAL`; code uses `INSUFFICIENT_DATA` for incomplete evidence.
6. **Coverage API thin:** No buckets for success-with-results vs success-no-results vs stale vs auth failures.
7. **Dashboard:** Risk and confidence shown; no co-equal urgency indicator; evidence coverage/breakdown not structured as required sections.
8. **False precision risk:** Scores are heuristic floats; docs must label the model heuristic (already partially true).
9. **Assessment significance:** History does not track urgency changes.
10. **Anonymous independence:** Headless trackers can inflate independent reporter counts (existing residual risk).

## 3. Missing features (vs acceptance criteria)

- Independent **security urgency** score and level.
- Explicit **evidence_state** (insufficient / no_known_problems / confirmed_problem / …).
- Canonical **source result statuses** (`SUCCESS_WITH_RESULTS`, `AUTHENTICATION_REQUIRED`, …).
- **CONDITIONAL** recommendation and structured recommendation payload (primary_reason, missing_information, reassessment_trigger, …).
- Match hierarchy labels aligned to product vocabulary (mapped from existing internal levels).
- Evidence lifecycle states beyond issue `resolution_status`.
- Separated update-evidence vs device-assessment cache documentation and invalidation hooks.
- ≥50 deterministic decision-engine scenarios.
- Full docs set under `docs/` for scoring, evidence, caching, migrations.

## 4. Database changes required

| Change | Purpose |
|--------|---------|
| `risk_assessments.security_urgency_score` (Float, default 0) | Persist urgency |
| `risk_assessments.security_urgency_level` (String) | Persist urgency band |
| `risk_assessments.security_urgency_factors` (JSON, nullable) | Explainability |
| `risk_assessments.evidence_state` (String, nullable) | Honest silence semantics |
| `risk_history.security_urgency_score` / `previous_security_urgency_score` | History |
| Optional indexes on `is_current`, `recommendation` | Query performance |

Existing columns (`risk_score`, `confidence_score`, `coverage`, `explanation`, `AssessmentEvidence`) are reused; richer provenance lives in explanation JSON and coverage buckets to avoid destructive reshaping of `community_reports`.

## 5. Implementation sequence

1. Audit (this document).
2. Central scoring: risk / confidence / urgency + evidence_state + CONDITIONAL policy.
3. Source coverage status model + pipeline wiring.
4. Safe Alembic migration + model/API schema updates (backward-compatible fields).
5. History significance includes urgency; cache/coverage helpers.
6. Frontend decision summary + coverage + explanation sections.
7. ≥50 scenario tests; run full suite.
8. Documentation matching shipped behavior.

## 6. Preserve

- Pipeline shape, collectors, discovery, NLP dedup, compatibility evaluate(), job lock, advisory-only posture.
- Existing weight names where defensible; bump `SCORING_VERSION`.
- API fields already consumed by the desktop app; add fields rather than rename/remove.
