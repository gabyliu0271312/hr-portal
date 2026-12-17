"""Resolve historical project administrators only inside their own cycle."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0338_perf_project_admin_nos"
down_revision = "0337_perf_feishu_state"
branch_labels = None
depends_on = None


def upgrade():
    for key in ("administrator_employee_nos", "unresolved_administrators"):
        op.add_column("performance_projects", sa.Column(key, JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM performance_projects p,
              LATERAL jsonb_array_elements(p.administrators) a(value)
              WHERE jsonb_typeof(a.value) <> 'string') THEN
            RAISE EXCEPTION 'Invalid legacy administrator list; manual confirmation required';
          END IF;
        END $$
    """)
    op.execute("""
        WITH legacy AS (
          SELECT p.id, p.cycle_ref, a.name, min(a.ord) AS ord
          FROM performance_projects p,
               LATERAL jsonb_array_elements_text(p.administrators) WITH ORDINALITY a(name,ord)
          GROUP BY p.id, p.cycle_ref, a.name
        ), matched AS (
          SELECT l.id, l.name, l.ord,
                 CASE WHEN count(s.employee_no) = 1 THEN min(s.employee_no) END AS no
          FROM legacy l LEFT JOIN performance_authorization_snapshots h ON h.cycle_ref = l.cycle_ref
          LEFT JOIN performance_authorization_snapshot_people s ON s.snapshot_id = h.id AND s.display_name = l.name AND l.name <> ''
          GROUP BY l.id, l.name, l.ord
        ), grouped AS (
          SELECT id, jsonb_agg(no ORDER BY ord) FILTER (WHERE no IS NOT NULL) AS nos,
                 jsonb_agg(name ORDER BY ord) FILTER (WHERE no IS NOT NULL) AS names,
                 jsonb_agg(name ORDER BY ord) FILTER (WHERE no IS NULL) AS pending
          FROM matched GROUP BY id
        ) UPDATE performance_projects p SET administrator_employee_nos = coalesce(g.nos,'[]'),
             administrators = coalesce(g.names,'[]'), unresolved_administrators = coalesce(g.pending,'[]')
          FROM grouped g WHERE p.id = g.id
    """)


def downgrade():
    op.execute("""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM performance_projects WHERE administrator_employee_nos <> '[]' OR unresolved_administrators <> '[]') THEN
            RAISE EXCEPTION 'Unsafe downgrade: project administrator identities or unresolved history would be lost';
          END IF;
        END $$
    """)
    op.drop_column("performance_projects", "unresolved_administrators")
    op.drop_column("performance_projects", "administrator_employee_nos")
