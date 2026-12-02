"""Add shared people avatar cache.

Revision ID: 0333_people_avatar_cache
Revises: 0332_performance_project_starting
"""
from alembic import op
import sqlalchemy as sa


revision = "0333_people_avatar_cache"
down_revision = "0332_performance_project_starting"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "people_avatar_cache",
        sa.Column("app_id", sa.String(128), primary_key=True),
        sa.Column("subject_kind", sa.String(16), primary_key=True),
        sa.Column("subject_ref", sa.String(64), primary_key=True),
        sa.Column("binding_key", sa.String(72), nullable=True),
        sa.Column("open_id", sa.String(128), nullable=True),
        sa.Column("avatar_url", sa.Text(), nullable=True),
        sa.Column("next_refresh_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_people_avatar_cache_due", "people_avatar_cache", ["app_id", "next_refresh_at"])


def downgrade() -> None:
    op.drop_index("ix_people_avatar_cache_due", table_name="people_avatar_cache")
    op.drop_table("people_avatar_cache")
