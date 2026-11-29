"""Allow durable asynchronous performance project startup."""
from alembic import op
import sqlalchemy as sa

revision = "0332_performance_project_starting"
down_revision = "0331_performance_role_bilingual"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("ck_performance_project_status", "performance_projects", type_="check")
    op.create_check_constraint("ck_performance_project_status", "performance_projects", "status IN ('DRAFT', 'STARTING', 'STARTED', 'ARCHIVED')")


def downgrade():
    if op.get_bind().execute(sa.text("SELECT EXISTS (SELECT 1 FROM performance_projects WHERE status = 'STARTING')")).scalar():
        raise RuntimeError("Cannot downgrade while projects are STARTING")
    op.drop_constraint("ck_performance_project_status", "performance_projects", type_="check")
    op.create_check_constraint("ck_performance_project_status", "performance_projects", "status IN ('DRAFT', 'STARTED', 'ARCHIVED')")
