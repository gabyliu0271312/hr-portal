"""Browser-bound, single-use challenges for the performance application."""
from alembic import op
import sqlalchemy as sa

revision = "0337_perf_feishu_state"
down_revision = "0336_cycle_review_relations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "performance_feishu_states",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_perf_feishu_state_expiry", "performance_feishu_states", ["expires_at"])
    op.create_table(
        "performance_feishu_directory",
        sa.Column("app_id", sa.String(128), primary_key=True),
        sa.Column("roster_id", sa.BigInteger(), primary_key=True),
        sa.Column("open_id_hash", sa.String(64), nullable=False),
        sa.Column("roster_binding", sa.String(64), nullable=False),
        sa.Column("verified_until", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("app_id", "open_id_hash", name="uq_perf_directory_open_id"),
    )
    op.create_table(
        "performance_feishu_directory_refresh",
        sa.Column("app_id", sa.String(128), primary_key=True),
        sa.Column("lease", sa.String(32), nullable=False),
        sa.Column("retry_after", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("performance_feishu_directory_refresh")
    op.drop_table("performance_feishu_directory")
    op.drop_table("performance_feishu_states")
