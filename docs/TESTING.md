# Testing

## Suites

| File | Focus |
|------|-------|
| `tests/test_risk.py` | Core scoring contracts |
| `tests/test_decision_engine.py` | ≥50 scenarios (categories A–G) |
| `tests/test_compatibility.py` | Hardware/version matching |
| `tests/test_nlp.py` | Extraction, dedup, independence |
| `tests/test_collectors.py` | Source adapters |
| `tests/test_api_pipeline.py` | HTTP end-to-end (mocked network) |
| `tests/test_resolution_history.py` | Resolution + history |
| `tests/test_security.py` | URL sanitization, rate limits |

Decision-engine scenarios use deterministic fixtures only — **no external API calls**.

## Run

```bash
cd backend
.venv/bin/python -m pytest tests/ -q
```

## Assertions policy

Tests assert recommendation, evidence_state, level semantics, provenance fields, and relative score ordering. Absolute numeric scores are only asserted where the policy explicitly defines them (e.g. risk_score == 0 with no failures).
