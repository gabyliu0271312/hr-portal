"""Transactional delivery queue for performance lifecycle notices."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0339_perf_lifecycle_notices"
down_revision = "0338_perf_project_admin_nos"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "performance_lifecycle_notifications",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("kind", sa.String(48), nullable=False),
        sa.Column("event_key", sa.String(64), nullable=False),
        sa.Column("recipient", sa.String(64), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claim_run_id", sa.BigInteger()),
        sa.Column("claimed_at", sa.DateTime(timezone=True)),
        sa.Column("notification_log_id", sa.Integer()),
        sa.Column("outcome", sa.String(64)),
        sa.UniqueConstraint("event_key", name="uq_perf_notice_event"),
        sa.CheckConstraint("status IN ('pending','dispatching','sent','skipped','unknown')", name="ck_perf_notice_status"),
    )
    op.create_index("ix_perf_notice_due", "performance_lifecycle_notifications", ["status", "due_at"])


def downgrade():
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM performance_lifecycle_notifications) THEN
            RAISE EXCEPTION 'Performance notification delivery evidence must not be discarded';
        END IF;
    END $$""")
    op.drop_table("performance_lifecycle_notifications")
