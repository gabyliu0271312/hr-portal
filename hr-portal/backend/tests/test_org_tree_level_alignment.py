"""组织层级口径统一验收：org_tree.level 存储列与 org_level_N 投影一致。"""
import pytest
from sqlalchemy import select

from app.data.models import OrgNode
from app.datasources.sync_service import _sync_org_tree
from app.trees.router import router
from app.users.models import Menu, RoleMenu
from app.warehouse.service.org_hierarchy import resolve_org_hierarchy
from tests.test_master_entity_definitions import entity_api
from tests.test_standard_field_direct_identity import direct_catalog
from tests.test_standard_field_catalog import postgres_standard_catalog
from tests.test_scope_classification import postgres_classification_schema


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_org_comparison_read_only(entity_api):
    from sqlalchemy import event, update
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.permissions.scope_filter import _build_org_clause

    client, engine, factory, actor = entity_api
    client._transport.app.include_router(router, prefix='/api/v1')
    path = '/api/v1/trees/org/comparison'
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        for i, code in enumerate(['system.scopes', 'system.users', 'people.organization'], 4):
            await conn.execute(Menu.__table__.insert().values(id=i, code=code, label=code))
            await conn.execute(RoleMenu.__table__.insert().values(id=i, role_id=1, menu_id=i, can_view=True))
        for tid in range(21, 28):
            await conn.execute(ScopeTag.__table__.insert().values(id=tid, name=f'private{tid}',
                dimension='cost_center' if tid == 27 else 'org', org_scope_unlimited=tid in (21, 26), person_scope_enabled=tid == 26))
        for tid, node in [(22, 2), (23, 4), (24, None), (25, 5), (27, 2)]:
            await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=tid, node_id=node,
                include_descendants=tid == 22, value_text='private' if not node else None))
        for uid, tid in [(7, 26), (7, 23), (8, 22)]:
            await conn.execute(UserScopeTag.__table__.insert().values(user_id=uid, tag_id=tid))
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=21))
    empty = await client.get(path)
    assert empty.status_code == 200 and not empty.json()['nodes']
    async with engine.begin() as conn:
        for i, code, name, parent, level, path_value in [
            (1, 'RootOrg', '根', None, 0, '/根/'), (2, 'A', '研%_', 1, 1, '/根/研%_/'),
            (3, 'A1', '分支', 2, 2, '/根/错误/分支/'), (4, 'B', '研%_', 1, 1, '/根/研%_/'),
            (5, 'OFF', '停用', 2, 2, '/根/研%_/停用/')]:
            await conn.execute(OrgNode.__table__.insert().values(id=i, code=code, name=name, parent_id=parent,
                level=level, is_active=i != 5, path=path_value))
    statements = []
    def observe(conn, cursor, statement, *args):
        statements.append(statement.strip().split()[0].upper())
    event.listen(engine.sync_engine, 'before_cursor_execute', observe)
    try:
        result = await client.get(path)
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', observe)
    assert statements and set(statements) <= {'SELECT', 'WITH', 'SHOW', 'SET'}
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert 'private' not in result.text and 'user_id' not in result.text
    data = result.json()
    nodes = {n['code']: n for n in data['nodes']}
    assert nodes['RootOrg']['level'] == 0 and nodes['A']['level'] == 1
    assert nodes['A1']['expected_path'] == '/根/研%_/分支/'
    assert nodes['A']['legacy'] == ['A', 'B'] and nodes['A']['projected'] == ['A', 'A1']
    tags = {t['id']: t for t in data['tags']}
    assert set(tags) == {'21', '22', '23', '24', '25', '26'}
    assert tags['24']['invalid'] and tags['25']['invalid'] and tags['26']['mixed']
    assert tags['23']['legacy'] == tags['23']['projected'] == ['B']
    assert tags['22']['projected'] == ['A', 'A1'] and data['changed_users'] == 1
    async with factory() as db:
        clause = await _build_org_clause(await db.get(ScopeTag, 22), (await db.scalars(select(ScopeTagSelection).where(
            ScopeTagSelection.tag_id == 22))).all(), OrgNode, {'org_node_code': 'code'}, db)
        assert sorted(await db.scalars(select(OrgNode.code).where(clause))) == tags['22']['legacy']
    async with engine.begin() as conn:
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=8, tag_id=21))
    assert (await client.get(path)).json()['changed_users'] == 0
    async with engine.begin() as conn:
        await conn.execute(update(RoleMenu).where(RoleMenu.menu_id == 5).values(can_view=False))
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(RoleMenu).where(RoleMenu.menu_id == 5).values(can_view=True))
        await conn.execute(update(OrgNode).where(OrgNode.id == 2).values(is_active=False))
    inactive = (await client.get(path)).json()
    child = next(n for n in inactive['nodes'] if n['code'] == 'A1')
    assert child['legacy'] == ['A1'] and not child['projected']
    async with engine.begin() as conn:
        await conn.execute(update(OrgNode).where(OrgNode.id == 3).values(parent_id=3))
    conflict = await client.get(path)
    assert conflict.status_code == 409 and '研%_' not in conflict.text
    actor['id'] = 999
    assert (await client.get(path)).status_code == 403


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_org_comparison_across_sync(entity_api):
    from app.scopes.models import ScopeTag, UserScopeTag

    client, engine, factory, _ = entity_api
    client._transport.app.include_router(router, prefix='/api/v1')
    path = '/api/v1/trees/org/comparison'
    async with engine.begin() as conn:
        for i, code in enumerate(['system.scopes', 'system.users', 'people.organization'], 4):
            await conn.execute(Menu.__table__.insert().values(id=i, code=code, label=code))
            await conn.execute(RoleMenu.__table__.insert().values(id=i, role_id=1, menu_id=i, can_view=True))
        await conn.execute(ScopeTag.__table__.insert().values(id=21, name='all', dimension='org', org_scope_unlimited=True))
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=21))
    rows = [{'org_code': f'L{i}', 'org_name': f'组织{i}', 'parent_org_code': f'L{i-1}' if i > 1 else 'RootOrg',
             'org_status': '启用'} for i in range(1, 12)]
    async def sync_and_read():
        async with factory() as db:
            await _sync_org_tree(rows, db)
            await db.commit()
        return await client.get(path)
    assert (await sync_and_read()).status_code == 409
    last = rows.pop()
    with pytest.raises(ValueError, match='组织树存在未核准缺行'):
        await sync_and_read()
    assert (await client.get(path)).status_code == 409
    last['parent_org_code'] = 'L9'
    rows.append(last)
    first = {n['code']: n for n in (await sync_and_read()).json()['nodes']}
    assert first['L11']['parent_id'] == first['L9']['id']
    assert first['L10']['level'] == 10 and first['L10']['path'] == first['L10']['expected_path']
    assert all(n['legacy'] == n['projected'] for n in first.values())
    rows[-2].update(org_name='改名', parent_org_code='L1', org_status='停用')
    second = {n['code']: n for n in (await sync_and_read()).json()['nodes']}
    assert second['L10']['id'] == first['L10']['id'] and not second['L10']['active']
    assert second['L10']['parent_id'] == first['L1']['id'] and second['L10']['level'] == 2
    assert 'L10' in first['L9']['projected'] and 'L10' not in second['L9']['projected']


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_synced_org_level_matches_projection(entity_api):
    client, engine, factory, actor = entity_api
    client._transport.app.include_router(router, prefix='/api/v1')
    path = '/api/v1/trees/org/directory'
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(Menu.__table__.insert().values(id=4, code='people.organization', label='Organization'))
        await conn.execute(RoleMenu.__table__.insert().values(id=4, role_id=1, menu_id=4, can_view=True))
    rows = [
        {"org_code": "RootOrg", "org_name": "根", "parent_org_code": "", "org_status": "启用"},
        {"org_code": "A", "org_name": "一级A", "parent_org_code": "RootOrg", "org_status": "启用"},
        {"org_code": "A1", "org_name": "二级A1", "parent_org_code": "A", "org_status": "启用"},
        {"org_code": "A1x", "org_name": "三级A1x", "parent_org_code": "A1", "org_status": "停用"},
        {"org_code": "B", "org_name": "一级B", "parent_org_code": "", "org_status": "启用"},
    ]
    async with factory() as db:
        await _sync_org_tree(rows, db)
        await db.commit()

    async with factory() as db:
        stored = (await db.execute(select(OrgNode))).scalars().all()
        projections, issues = resolve_org_hierarchy(stored)
    assert issues == []
    by_code = {p['node_code']: p for p in projections}
    for node in stored:
        if node.code == 'RootOrg':
            assert node.level == 0
            continue
        proj = by_code[node.code]
        assert node.level == proj['depth']
        assert proj[f'org_level_{node.level}_code'] == node.code
    assert by_code['A']['depth'] == 1 and by_code['A1']['depth'] == 2

    response = await client.get(path)
    assert response.status_code == 200, response.text
    root, = response.json()
    first = root['children'][0]
    assert root['level'] == 0 and first['level'] == 1 and first['name'] == '一级A'
    assert not first['children'][0]['children'] and first['synced_at']
    rows[1]['org_name'] = '新名称'
    async with factory() as db:
        await _sync_org_tree(rows, db)
        await db.commit()
    updated = (await client.get(path, params={'include_inactive': True})).json()[0]['children'][0]
    assert updated['id'] == first['id'] and updated['name'] == '新名称'
    assert updated['children'][0]['children'][0]['is_active'] is False
    async with factory() as db:
        (await db.get(OrgNode, first['id'])).level = 2
        await db.commit()
    conflict = await client.get(path)
    assert conflict.status_code == 409 and '新名称' not in conflict.text
    actor['id'] = 999
    assert (await client.get(path)).status_code == 403
