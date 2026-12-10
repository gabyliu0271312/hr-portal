"""Persist per-cycle aggregate dimension settings."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0335_cycle_aggregate_dims"
down_revision = "0334_performance_cycle_stages"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("performance_cycles", sa.Column("aggregate_dimension_settings", JSONB(), nullable=False, server_default="{}"))
    op.create_check_constraint("ck_pm_cycle_aggregate_dims_object", "performance_cycles", "jsonb_typeof(aggregate_dimension_settings) = 'object'")


def downgrade() -> None:
    op.drop_constraint("ck_pm_cycle_aggregate_dims_object", "performance_cycles", type_="check")
    op.drop_column("performance_cycles", "aggregate_dimension_settings")
