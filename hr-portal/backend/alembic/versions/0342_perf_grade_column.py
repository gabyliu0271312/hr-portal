from alembic import op

revision = "0342_perf_grade_column"
down_revision = "0341_perf_okr_sessions"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE performance_column_preferences
        SET column_keys = jsonb_insert(column_keys - 'position_level', '{3}', '"position_level"'::jsonb)
        WHERE scene IN ('management', 'evaluation')
          AND column_keys ? 'position_level'
          AND column_keys ->> LEAST(3, jsonb_array_length(column_keys) - 1) IS DISTINCT FROM 'position_level'
    """)


def downgrade():
    """Keep user-defined order: the previous positions cannot be recovered safely."""
    pass
