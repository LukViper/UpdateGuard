# Database Migrations

Alembic scripts live in `backend/app/migrations/versions/`.

## Revisions

| ID | Change |
|----|--------|
| `0001` | Initial schema |
| `0002` | Security urgency + evidence_state on assessments/history; indexes |

### `0002_risk_urgency_evidence` (reversible)

Adds to `risk_assessments`:

- `security_urgency_score` FLOAT NOT NULL DEFAULT 0
- `security_urgency_level` VARCHAR(20) NOT NULL DEFAULT `'low'`
- `security_urgency_factors` JSON NULL
- `evidence_state` VARCHAR(60) NULL
- indexes on `is_current`, `recommendation`

Adds to `risk_history`:

- `security_urgency_score` FLOAT NOT NULL DEFAULT 0
- `previous_security_urgency_score` FLOAT NULL

Existing rows remain valid. Pre-migration assessments without urgency should be treated as unknown urgency in clients if explanation lacks the new fields.

## Apply

```bash
# On startup (default): run_migrations_on_startup
# Or CLI:
cd backend
.venv/bin/python -c "from app.db.migrate import upgrade; from app.core.config import get_settings; upgrade(get_settings().database_url)"
```

SQLite tests use `Base.metadata.create_all` (includes new columns without Alembic).
