"""Add security urgency and evidence_state to assessments.

Revision ID: 0002
Revises: 0001
Create Date: 2026-03-16

Safe / reversible: new columns are nullable or have defaults so existing rows remain valid.
Historical assessments without urgency keep score 0 / level low; clients should treat
missing explanation.security_urgency_* as unknown for pre-migration rows.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("risk_assessments") as batch:
        batch.add_column(sa.Column("security_urgency_score", sa.Float(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("security_urgency_level", sa.String(length=20), nullable=False, server_default="low"))
        batch.add_column(sa.Column("security_urgency_factors", JSONType, nullable=True))
        batch.add_column(sa.Column("evidence_state", sa.String(length=60), nullable=True))
        batch.create_index("ix_risk_assessments_is_current", ["is_current"], unique=False)
        batch.create_index("ix_risk_assessments_recommendation", ["recommendation"], unique=False)

    with op.batch_alter_table("risk_history") as batch:
        batch.add_column(sa.Column("security_urgency_score", sa.Float(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("previous_security_urgency_score", sa.Float(), nullable=True))

    # Expand collector_runs.status length is unnecessary (legacy statuses fit);
    # result_status lives in assessment coverage JSON.


def downgrade() -> None:
    with op.batch_alter_table("risk_history") as batch:
        batch.drop_column("previous_security_urgency_score")
        batch.drop_column("security_urgency_score")

    with op.batch_alter_table("risk_assessments") as batch:
        batch.drop_index("ix_risk_assessments_recommendation")
        batch.drop_index("ix_risk_assessments_is_current")
        batch.drop_column("evidence_state")
        batch.drop_column("security_urgency_factors")
        batch.drop_column("security_urgency_level")
        batch.drop_column("security_urgency_score")
