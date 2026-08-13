"""Add persistent RAG corpus and Bayesian posteriors.

Revision ID: 20260811_0002
Revises: 20260809_0001
Create Date: 2026-08-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260811_0002"
down_revision: str | None = "20260809_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_VALUE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "knowledge_documents",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("business_kind", sa.String(64), nullable=False),
        sa.Column("sprint_id", sa.String(64), nullable=True),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("keywords", JSON_VALUE, nullable=False),
        sa.Column("source_name", sa.String(255), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("embedding", JSON_VALUE, nullable=False),
        sa.Column("embedding_model", sa.String(128), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_knowledge_documents_business_kind", "knowledge_documents", ["business_kind"]
    )
    op.create_index("ix_knowledge_documents_sprint_id", "knowledge_documents", ["sprint_id"])

    op.create_table(
        "bayesian_posteriors",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("business_kind", sa.String(64), nullable=False),
        sa.Column("sprint_id", sa.String(64), nullable=False),
        sa.Column("metric", sa.String(128), nullable=False),
        sa.Column("prior_mean", sa.Float(), nullable=False),
        sa.Column("prior_variance", sa.Float(), nullable=False),
        sa.Column("posterior_mean", sa.Float(), nullable=False),
        sa.Column("posterior_variance", sa.Float(), nullable=False),
        sa.Column("prior_strength", sa.Float(), nullable=False),
        sa.Column("observation_count", sa.Integer(), nullable=False),
        sa.Column("source_outcome_ids", JSON_VALUE, nullable=False),
        sa.Column("model_version", sa.String(128), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_bayesian_posteriors_business_kind", "bayesian_posteriors", ["business_kind"]
    )
    op.create_index("ix_bayesian_posteriors_sprint_id", "bayesian_posteriors", ["sprint_id"])
    op.create_index("ix_bayesian_posteriors_metric", "bayesian_posteriors", ["metric"])


def downgrade() -> None:
    op.drop_table("bayesian_posteriors")
    op.drop_table("knowledge_documents")
