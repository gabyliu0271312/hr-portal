"""Allow direct performance employee role assignments without changing existing grants."""
from alembic import op
import sqlalchemy as sa

revision = "0340_perf_employee_grants"
down_revision = "0339_perf_lifecycle_notices"
branch_labels = None
depends_on = None

TABLE = "performance_role_assignments"
SUBJECT_CHECK = "ck_performance_role_assignment_subject_type"
EMPLOYEE_CHECK = "ck_performance_role_assignment_employee"


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("subject_employee_no", sa.String(128), nullable=True))
    op.drop_constraint(SUBJECT_CHECK, TABLE, type_="check")
    op.create_check_constraint(SUBJECT_CHECK, TABLE, "subject_type IN ('PORTAL_USER', 'SYSTEM_ACCOUNT', 'EMPLOYEE')")
    op.create_check_constraint(EMPLOYEE_CHECK, TABLE,
        "subject_type <> 'EMPLOYEE' OR (subject_employee_no IS NOT NULL AND subject_employee_no <> '' AND scope_type = 'GLOBAL' AND scope_ref = 'GLOBAL')")


def downgrade() -> None:
    op.drop_constraint(EMPLOYEE_CHECK, TABLE, type_="check")
    op.drop_constraint(SUBJECT_CHECK, TABLE, type_="check")
    op.create_check_constraint(SUBJECT_CHECK, TABLE, "subject_type IN ('PORTAL_USER', 'SYSTEM_ACCOUNT')")
    op.drop_column(TABLE, "subject_employee_no")
