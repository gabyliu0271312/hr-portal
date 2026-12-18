import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.data.ddl import create_source_table
from app.data.dynamic_loader import register_source_table_model
from app.data.models import OrgNode, RegisteredTable, TableColumn
from app.field_category.models import FieldCategory, FieldCategoryAssignment
from app.permissions.scope_filter import build_scope_filter, is_unrestricted
from app.scopes.models import ScopeTag, ScopeTagFilter, ScopeTagSelection, UserScopeTag
from app.users.models import Menu, Role, RoleMenu, User, UserRole


TABLE = 'emp_realtime_roster'
START = datetime(2026, 12, 17, 9, tzinfo=ZoneInfo('Asia/Shanghai'))
IDENTITIES = {f'synthetic-{i}': i for i in range(1, 5)}
SAMPLES = (
    ('T01', 1, '测试岗一', '2026-01-01'), ('T02', 3, '测试岗二', '2026-03-02'),
    ('T03', 1, '测试岗三', '2026-06-03'), ('T04', 2, '测试岗四', '2026-08-04'),
    ('T05', 1, '测试岗五', '2025-12-31'), ('T06', 4, '测试岗六', '2026-01-08'),
)
COLUMNS = {'employee_no': '员工编号', 'position': '岗位', 'hire_date': '入职日期',
           'org_code': '组织编码', 'hidden_probe': '隐藏哨兵', 'sensitive_probe': '敏感哨兵'}
PORTAL_TABLES = (User, Role, UserRole, Menu, RoleMenu, OrgNode, ScopeTag, ScopeTagFilter,
                 ScopeTagSelection, UserScopeTag, TableColumn, RegisteredTable,
                 FieldCategory, FieldCategoryAssignment)

if os.getenv('MCP_STAGE') in ('parity', 'tools'):
    from app.data.models import FieldGroup, FormFieldBinding, StandardField, StandardFieldBinding, StandardFieldCategory
    from app.datasets.models import DataSet, DataSetTable, DatasetOutputField
    from app.field_category.models import FieldCategoryToolWhitelist, RoleVisibleCategory, UserVisibleCategory
    from app.master_data.models import EntityDefinition

    PORTAL_TABLES += (RoleVisibleCategory, UserVisibleCategory, FieldCategoryToolWhitelist, EntityDefinition,
                      FieldGroup, StandardField, StandardFieldBinding, StandardFieldCategory, FormFieldBinding,
                      DataSet, DataSetTable, DatasetOutputField)


async def seed(db):
    for external, i in IDENTITIES.items():
        label = ('甲', '乙', '合成管理', '合成审计')[i-1]
        db.add(User(id=i, login_name=external, display_name=label, password_hash='!', feishu_user_id=external))
        db.add(Role(id=i, name=f'S1-{label}'))
    for i, name in enumerate(('甲组', '乙组', '公共组', '两人均无权组'), 1):
        db.add(OrgNode(id=i, code=f'G{i}', name=name, is_leaf=True))
    for i, code in enumerate(('people.app', 'data.view', 'system.roles'), 1):
        db.add(Menu(id=i, code=code, label=code))
    db.add(FieldCategory(id=1, name='验收不可见', is_sensitive=True))
    await db.flush()
    for i in IDENTITIES.values():
        db.add(UserRole(user_id=i, role_id=i))
    db.add(RoleMenu(role_id=3, menu_id=3, can_create=True, can_update=True))
    for i in (1, 2):
        db.add(RoleMenu(role_id=i, menu_id=1, scope_dimension='org', can_view=True))
        db.add(RoleMenu(role_id=i, menu_id=2, can_view=False, can_export=False))
        db.add(ScopeTag(id=i, name=f'S1-{i}', dimension='org'))
        await db.flush()
        db.add(UserScopeTag(user_id=i, tag_id=i))
        db.add_all(ScopeTagSelection(tag_id=i, node_id=n) for n in (i, 3))
    db.add(RegisteredTable(table_name=TABLE, table_label='合成花名册', scope_strategy='person_first'))
    columns = []
    for index, (code, label) in enumerate(COLUMNS.items()):
        columns.append(TableColumn(table_name=TABLE, column_code=code, column_label=label,
                                   data_type='date' if code == 'hire_date' else 'string', display_order=index,
                                   is_pk_part=code == 'employee_no', is_sensitive=code.endswith('_probe'),
                                   scope_role='org_node_code' if code == 'org_code' else None))
        if code.endswith('_probe'):
            db.add(FieldCategoryAssignment(category_id=1, table_name=TABLE, column_name=code))
    db.add_all(columns)
    await create_source_table(db, TABLE, columns)
    roster = await register_source_table_model(db, TABLE)
    for index, (ref, group, position, hired) in enumerate(SAMPLES):
        db.add(roster(pk_hash=f'S1-{ref}', employee_no=ref, org_code=f'G{group}', position=position,
                      hire_date=date.fromisoformat(hired), synced_at=START-timedelta(minutes=index+1),
                      hidden_probe=f'HIDDEN-{ref}', sensitive_probe=f'SENSITIVE-{ref}'))
    await db.flush()
    for i, expected in ((1, ['T01', 'T02', 'T03', 'T05']), (2, ['T02', 'T04'])):
        clause = await build_scope_filter(await db.get(User, i), TABLE, db, strategy='person_first')
        refs = await db.scalars(select(roster.employee_no).where(clause).order_by(roster.synced_at.desc()))
        if is_unrestricted(clause) or refs.all() != expected:
            raise RuntimeError('S1 人员范围不匹配')


async def policy(db, user_id, roles):
    permissions = (await db.execute(select(Menu.code, RoleMenu.can_view, RoleMenu.can_export)
                                    .join(RoleMenu).where(RoleMenu.role_id.in_(roles)))).all()
    view = any(code == 'people.app' and v for code, v, _ in permissions)
    export = any(code == 'data.view' and e for code, _, e in permissions)
    scope = (await db.execute(select(ScopeTag.id, ScopeTagSelection.node_id).select_from(ScopeTag)
                              .join(UserScopeTag).join(ScopeTagSelection).join(OrgNode, OrgNode.id == ScopeTagSelection.node_id)
                              .where(UserScopeTag.user_id == user_id, ScopeTag.dimension == 'org', OrgNode.is_active,
                                     ScopeTag.org_scope_enabled, ~ScopeTag.org_scope_unlimited,
                                     ~ScopeTag.person_scope_enabled, ~ScopeTagSelection.include_descendants)
                              .order_by(ScopeTag.id, ScopeTagSelection.node_id))).all()
    fields = set(await db.scalars(select(TableColumn.column_code).where(
        TableColumn.table_name == TABLE, ~TableColumn.is_sensitive)))
    if not view or not scope or not {'employee_no', 'position', 'hire_date'} <= fields:
        return None
    return export, tuple(scope)
