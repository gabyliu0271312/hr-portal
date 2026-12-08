"""Add performance cycle-stage configuration.

Revision ID: 0334_performance_cycle_stages
Revises: 0333_people_avatar_cache
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0334_performance_cycle_stages"
down_revision = "0333_people_avatar_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("performance_cycles", sa.Column("semester_stages", JSONB(), nullable=False, server_default="[]"))
    op.add_column("performance_cycles", sa.Column("semester_stages_revision", sa.Integer(), nullable=False, server_default="0"))
    op.create_check_constraint("ck_pm_cycle_stages_array", "performance_cycles", "jsonb_typeof(semester_stages) = 'array'")
    op.create_check_constraint("ck_pm_cycle_stages_revision", "performance_cycles", "semester_stages_revision >= 0")


def downgrade() -> None:
    op.drop_constraint("ck_pm_cycle_stages_revision", "performance_cycles", type_="check")
    op.drop_constraint("ck_pm_cycle_stages_array", "performance_cycles", type_="check")
    op.drop_column("performance_cycles", "semester_stages_revision")
    op.drop_column("performance_cycles", "semester_stages")
