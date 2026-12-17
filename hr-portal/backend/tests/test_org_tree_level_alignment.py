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
