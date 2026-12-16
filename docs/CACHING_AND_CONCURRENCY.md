# Caching and Concurrency

## Update-level evidence cache

Shared via `CollectorRun` rows keyed by `(source_key, query_key)`. TTL: `query_cache_ttl_minutes` (default 180). Helper: `update_evidence_cache_key(vendor, update_id, version, channel, platform)`.

Many devices assessing the same update reuse collector results.

## Device assessment cache

Assessments are per `device_update` (hardware + OS + target version). Helper: `device_assessment_cache_key(...)` includes hardware profile fingerprint, OS version, rule version, evidence snapshot. Personalized recommendations are never shared across incompatible profiles.

## Request deduplication

`JobManager.submit_assessment`: if a device already has a queued/running assess job, the existing job is returned (no duplicate pipeline). Process-wide `_run_lock` serializes pipeline runs to avoid stampede upserts and stay within source rate limits.

## Invalidation

- New evidence / force refresh → skip TTL short-circuit
- Scoring rule version change → new assessments; history records model migration
- Hardware/OS profile change → new matching_profile triggers reassessment
- Do not blanket-invalidate unrelated device assessments
