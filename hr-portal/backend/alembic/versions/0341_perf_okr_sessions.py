"""Session-bound performance Feishu grants."""
from alembic import op
import sqlalchemy as sa

revision = '0341_perf_okr_sessions'
down_revision = '0340_perf_employee_grants'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('performance_okr_sessions',
        sa.Column('digest', sa.String(64), primary_key=True),
        sa.Column('encrypted', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False))
    op.create_index('ix_perf_okr_session_expiry', 'performance_okr_sessions', ['expires_at'])


def downgrade():
    op.drop_table('performance_okr_sessions')
