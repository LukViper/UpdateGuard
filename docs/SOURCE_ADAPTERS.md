# Source Adapters

Collectors implement `CommunityCollector` (`community/base.py`): `applies_to`, `available`, `collect`.

## Result statuses

Every search is classified (`risk/source_status.py`):

| Status | Meaning |
|--------|---------|
| SUCCESS_WITH_RESULTS | OK with items &gt; 0 |
| SUCCESS_NO_RESULTS | OK with empty result (true silence) |
| PARTIAL_RESULTS | Incomplete page of results |
| AUTHENTICATION_REQUIRED | Missing/invalid credentials |
| RATE_LIMITED | Rate limited |
| ACCESS_DENIED | Forbidden |
| TIMEOUT | Timed out |
| NETWORK_ERROR | Transport/unavailable |
| PARSE_ERROR | Response parse failure |
| UNSUPPORTED | Not applicable / not configured |
| STALE_DATA | Cached data past freshness policy |

**Errors are never converted to empty success.** Reddit auth failure → `AUTHENTICATION_REQUIRED`, not `reports=0`.

Legacy `CollectorRun.status` remains `ok|unavailable|error|rate_limited` for DB compatibility; `result_status` is stored on assessment coverage JSON.

## Coverage

Computed over applicable sources only (UNSUPPORTED excluded from success). Buckets: succeeded, with_results, no_results, unavailable, stale, community_succeeded (excludes news).

## Degradation

- Continue other collectors on failure
- TTL cache reuses prior OK runs (`query_cache_ttl_minutes`)
- Lower confidence; surface failures in UI
- Retries: HTTP client backoff; `retry_eligible` flagged on transient statuses
