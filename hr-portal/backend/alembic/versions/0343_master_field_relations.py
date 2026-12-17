from alembic import op
import sqlalchemy as sa

revision = '0343_master_field_relations'
down_revision = '0342_perf_grade_column'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint('ck_standard_direct_type', 'standard_fields', type_='check')
    op.create_check_constraint('ck_standard_direct_type', 'standard_fields',
        "data_type IN ('string','number','date','datetime','bool','enum','relation')")
    for column, target in [('target_entity_id', 'master_entity_definitions'),
                           ('match_field_id', 'standard_fields'), ('display_field_id', 'standard_fields')]:
        op.add_column('standard_fields', sa.Column(column, sa.BigInteger(), sa.ForeignKey(target + '.id', ondelete='RESTRICT')))
    op.add_column('standard_fields', sa.Column('multiple', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_check_constraint('ck_standard_relation', 'standard_fields', """
        (data_type = 'relation' AND entity_id IS NOT NULL AND target_entity_id IS NOT NULL
         AND match_field_id IS NOT NULL AND display_field_id IS NOT NULL
         AND (value_domain IS NULL OR value_domain::text = 'null'))
        OR (data_type <> 'relation' AND target_entity_id IS NULL AND match_field_id IS NULL
            AND display_field_id IS NULL AND NOT multiple)
    """)
    op.create_index('uq_master_org_relation_path', 'standard_fields', ['entity_id', 'target_entity_id'],
        unique=True, postgresql_where=sa.text('entity_id <> target_entity_id'))


def downgrade():
    raise RuntimeError('关联身份与引用须通过前向迁移保护')
