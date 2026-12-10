"""Persist optional business project details for cycle review relations."""
from alembic import op
import sqlalchemy as sa

revision = "0336_cycle_review_relations"
down_revision = "0335_cycle_aggregate_dims"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "performance_cycle_review_relation_details",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("mapping_id", sa.BigInteger(), sa.ForeignKey("performance_cycle_project_managers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_name_zh", sa.String(256), nullable=False),
        sa.Column("project_name_en", sa.String(256), nullable=False),
        sa.Column("member_role", sa.String(128)),
        sa.Column("manager_role", sa.String(128)),
        sa.UniqueConstraint("mapping_id", "project_name_zh", "project_name_en", name="uq_pm_review_relation_project"),
        sa.CheckConstraint("project_name_zh <> '' OR project_name_en <> ''", name="ck_pm_review_relation_project_name"),
    )


def downgrade() -> None:
    op.drop_table("performance_cycle_review_relation_details")
