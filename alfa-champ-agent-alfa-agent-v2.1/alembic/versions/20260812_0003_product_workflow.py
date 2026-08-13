"""Add actionable experiments, stories and collaboration responses.

Revision ID: 20260812_0003
Revises: 20260811_0002
Create Date: 2026-08-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20260812_0003"
down_revision: str | None = "20260811_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_VALUE = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("experiments") as batch:
        batch.add_column(
            sa.Column(
                "product_actions",
                JSON_VALUE,
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch.add_column(
            sa.Column(
                "protocol",
                JSON_VALUE,
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch.add_column(
            sa.Column(
                "outcome_schema",
                JSON_VALUE,
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch.add_column(sa.Column("launched_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "stories",
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column(
            "owner_business_id",
            sa.String(64),
            sa.ForeignKey("businesses.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "related_experiment_id",
            sa.String(64),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"),
            nullable=True,
            unique=True,
        ),
        sa.Column("business_kind", sa.String(64), nullable=False),
        sa.Column("audience", sa.String(32), nullable=False),
        sa.Column("story_type", sa.String(32), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("eyebrow", sa.String(120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("author_name", sa.String(255), nullable=False),
        sa.Column("emoji", sa.String(16), nullable=False),
        sa.Column("palette", sa.String(64), nullable=False),
        sa.Column("cta_label", sa.String(120), nullable=True),
        sa.Column("cta_action", sa.String(64), nullable=True),
        sa.Column("payload", JSON_VALUE, nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_stories_owner_business_id", "stories", ["owner_business_id"])
    op.create_index("ix_stories_business_kind", "stories", ["business_kind"])
    op.create_index("ix_stories_story_type", "stories", ["story_type"])

    op.create_table(
        "story_views",
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column(
            "story_id",
            sa.String(96),
            sa.ForeignKey("stories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "business_id",
            sa.String(64),
            sa.ForeignKey("businesses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("viewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("story_id", "business_id"),
    )
    op.create_index("ix_story_views_story_id", "story_views", ["story_id"])
    op.create_index("ix_story_views_business_id", "story_views", ["business_id"])

    op.create_table(
        "collaboration_responses",
        sa.Column("id", sa.String(96), primary_key=True),
        sa.Column(
            "story_id",
            sa.String(96),
            sa.ForeignKey("stories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "responder_business_id",
            sa.String(64),
            sa.ForeignKey("businesses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("story_id", "responder_business_id"),
    )
    op.create_index(
        "ix_collaboration_responses_story_id",
        "collaboration_responses",
        ["story_id"],
    )
    op.create_index(
        "ix_collaboration_responses_responder_business_id",
        "collaboration_responses",
        ["responder_business_id"],
    )


def downgrade() -> None:
    op.drop_table("collaboration_responses")
    op.drop_table("story_views")
    op.drop_table("stories")
    with op.batch_alter_table("experiments") as batch:
        batch.drop_column("launched_at")
        batch.drop_column("outcome_schema")
        batch.drop_column("protocol")
        batch.drop_column("product_actions")
