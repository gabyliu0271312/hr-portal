"""GET /trees/org/directory 受控组织目录：fail-closed 健康、include_inactive、权限声明。"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.trees import router as trees_router
from tests.test_master_entity_definitions import entity_api
from tests.test_standard_field_direct_identity import direct_catalog
from tests.test_standard_field_catalog import postgres_standard_catalog
from tests.test_scope_classification import postgres_classification_schema


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_org_scope_reference_roundtrip_and_grant_boundary(entity_api):
    from sqlalchemy import update, text
    from app.scopes import router as scopes
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.users.models import Menu, RoleMenu
    from app.data.models import OrgNode

    client, engine, factory, actor = entity_api
    for router in (trees_router.router, scopes.router):
        client._transport.app.include_router(router, prefix='/api/v1')
    tree, tags = '/api/v1/trees/org', '/api/v1/scopes'
    assert (await client.get(tree)).status_code == 403
    async with engine.begin() as conn:
        for i, code in enumerate(['system.scopes', 'system.users', 'people.organization'], 4):
            await conn.execute(Menu.__table__.insert().values(id=i, code=code, label=code))
            await conn.execute(RoleMenu.__table__.insert().values(id=i, role_id=1, menu_id=i, can_view=True, can_create=True, can_update=True, can_delete=True))
        for i, code, name, parent, level, active, path in [
            (1, 'RootOrg', '根', None, 0, True, '/根/'), (2, 'A', '研发', 1, 1, True, '/根/研发/'),
            (3, 'A1', '一组', 2, 2, True, '/根/研发/一组/'), (4, 'B', '不可见', 1, 1, True, '/根/不可见/'),
            (5, 'OFF', '停用', 2, 2, False, '/根/研发/停用/')]:
            await conn.execute(OrgNode.__table__.insert().values(id=i, code=code, name=name, parent_id=parent, level=level, is_active=active, path=path))
        for tag_id, node in [(21, 2), (22, 4)]:
            await conn.execute(ScopeTag.__table__.insert().values(id=tag_id, name=f'scope{tag_id}', dimension='org'))
            await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=tag_id, node_id=node))
    payload = {'name':'研发范围', 'dimension':'org', 'selections':[{'node_id':2,'include_descendants':True}]}
    assert (await client.get(tree)).status_code == 403
    assert (await client.post(tags, json=payload)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=21))
    exact, = (await client.get(tree)).json()
    assert exact['id'] == 2 and exact['parent_id'] is None and not exact['children'] and not exact['can_include_descendants']
    assert (await client.post(tags, json=payload)).status_code == 403
    assert (await client.post(tags, json={**payload, 'org_scope_unlimited':True,'selections':[]})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTagSelection).where(ScopeTagSelection.tag_id == 21).values(include_descendants=True))
    branch, = (await client.get(tree)).json()
    assert branch['can_include_descendants'] and [n['id'] for n in branch['children']] == [3]
    assert [n['id'] for n in (await client.get(tree+'?include_inactive=true')).json()[0]['children']] == [3,5]
    result = await client.post(tags, json=payload)
    assert result.status_code == 200, result.text
    tid = result.json()['id']
    saved = f'{tags}/{tid}'
    assert 'scope22' not in (await client.get(tags)).text
    from app.users.router import _scope_names_by_user, _visible_tag_ids
    async with factory() as db:
        visible = await _visible_tag_ids(db, ACTOR)
        assert 22 not in visible and tid in visible
        assert (await _scope_names_by_user(db, [7], visible))[7]['org'] == ['scope21']
    assert (await client.get(tags+'/22')).status_code == 403
    assert (await client.put(tags+'/22', json=payload)).status_code == 403
    assert (await client.delete(tags+'/22')).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(OrgNode).where(OrgNode.id == 2).values(name='研发部'))
        await conn.execute(text("UPDATE org_tree SET path=replace(path,'/研发/','/研发部/')"))
    assert (await client.get(tree)).json()[0]['name'] == '研发部'
    sel, = (await client.get(saved)).json()['selections']
    assert sel['node_id'] == 2 and sel['include_descendants']
    for node in (4,5,999):
        response = await client.put(saved, json={**payload,'selections':[{'node_id':node}]})
        assert response.status_code == 403 and '不可见' not in response.text
    assert (await client.put(saved, json={**payload,'selections':payload['selections']*2})).status_code == 422
    assert (await client.get(saved)).json()['selections'] == [sel]
    bind = tags+'/_user/8'
    assert (await client.put(bind,json={'tag_ids':[tid]})).status_code == 200
    assert (await client.put(bind,json={'tag_ids':[22]})).status_code == 403
    assert [t['id'] for t in (await client.get(bind)).json()] == [tid]
    assert (await client.put(saved,json={**payload,'selections':[{'node_id':3}]})).status_code == 200
    async with engine.begin() as conn:
        await conn.execute(update(OrgNode).where(OrgNode.id == 4).values(path='/根/研发部/'))
    assert (await client.put(saved,json=payload)).status_code in (403,409)
    async with engine.begin() as conn:
        await conn.execute(update(OrgNode).where(OrgNode.id == 4).values(path='/根/不可见/'))
        await conn.execute(update(OrgNode).where(OrgNode.id == 3).values(is_active=False))
    assert (await client.get(saved)).status_code == 403
    assert (await client.put(bind,json={'tag_ids':[]})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(RoleMenu).where(RoleMenu.id == 6).values(can_view=False))
    assert (await client.get(tree)).status_code == 403
    assert (await client.get(tags)).json() == []
    assert (await client.put(saved,json=payload)).status_code == 403


def _org_node(id_, code, name, parent_id, level, is_active, is_leaf=True):
    return SimpleNamespace(
        id=id_, code=code, name=name, parent_id=parent_id,
        level=level, is_leaf=is_leaf, is_active=is_active,
    )


def _healthy_rows():
    return [
        _org_node(1, "RootOrg", "创梦天地", None, 0, True),
        _org_node(2, "A", "一级组织A", 1, 1, True),
        _org_node(3, "A1", "二级组织A1", 2, 2, True),
        _org_node(4, "A1x", "停用组织A1x", 3, 3, False),
        _org_node(5, "B", "一级组织B", 1, 1, True),
    ]


class FakeResult:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def all(self):
        return list(self.rows)

    def scalars(self):
        return self


class FakeSession:
    def __init__(self, rows):
        self.rows = list(rows)
        self.executed = []

    async def scalar(self, statement):
        return None

    async def execute(self, statement, params=None):
        self.executed.append((statement, params))
        return FakeResult(self.rows)


ACTOR = SimpleNamespace(id=7, login_name="tester", is_active=True)


@pytest.mark.asyncio
async def test_org_directory_returns_healthy_tree():
    db = FakeSession(_healthy_rows())
    out = await trees_router.get_org_directory(
        include_inactive=False, _=ACTOR, db=db,
    )
    codes = {node.code for node in out}
    # 根组织（RootOrg）作为 level-0 顶层返回，业务一级挂其下
    assert codes == {"RootOrg"}
    root = out[0]
    assert root.parent_id is None
    assert {child.code for child in root.children} == {"A", "B"}
    a = next(child for child in root.children if child.code == "A")
    assert [child.code for child in a.children] == ["A1"]
    assert a.children[0].is_active is True
    assert all(node.is_active for node in a.children)


@pytest.mark.asyncio
async def test_org_directory_default_excludes_inactive():
    db = FakeSession(_healthy_rows())
    out = await trees_router.get_org_directory(
        include_inactive=False, _=ACTOR, db=db,
    )
    text = repr(out)
    assert "A1x" not in text


@pytest.mark.asyncio
async def test_org_directory_include_inactive():
    db = FakeSession(_healthy_rows())
    out = await trees_router.get_org_directory(
        include_inactive=True, _=ACTOR, db=db,
    )
    text = repr(out)
    assert "A1x" in text


@pytest.mark.asyncio
async def test_org_directory_fails_closed_on_cycle():
    rows = [
        _org_node(1, "RootOrg", "创梦天地", None, 0, True),
        _org_node(2, "A", "一级组织A", 3, 1, True),
        _org_node(3, "B", "一级组织B", 2, 1, True),
    ]
    db = FakeSession(rows)
    with pytest.raises(HTTPException) as exc_info:
        await trees_router.get_org_directory(
            include_inactive=False, _=ACTOR, db=db,
        )
    assert exc_info.value.status_code == 409
    detail = exc_info.value.detail
    assert detail["code"] == "org_hierarchy_invalid"
    assert any(issue["code"] == "org_tree_cycle" for issue in detail["issues"])


@pytest.mark.asyncio
async def test_org_directory_fails_closed_on_missing_parent():
    rows = [
        _org_node(1, "RootOrg", "创梦天地", None, 0, True),
        _org_node(2, "A", "一级组织A", 99, 1, True),
    ]
    db = FakeSession(rows)
    with pytest.raises(HTTPException) as exc_info:
        await trees_router.get_org_directory(
            include_inactive=False, _=ACTOR, db=db,
        )
    assert exc_info.value.status_code == 409
    detail = exc_info.value.detail
    assert any(issue["code"] == "org_tree_parent_missing" for issue in detail["issues"])


@pytest.mark.asyncio
async def test_org_directory_does_not_silently_attach_orphan():
    """孤儿节点（父是业务节点但父不在投影）不得被 _build_tree 提升为根。"""
    rows = [
        _org_node(1, "RootOrg", "创梦天地", None, 0, True),
        _org_node(2, "A", "一级组织A", 1, 1, True),
        _org_node(3, "A1", "二级组织A1", 2, 2, True),
        _org_node(4, "Ghost", "孤儿组织", 999, 1, True),
    ]
    db = FakeSession(rows)
    with pytest.raises(HTTPException) as exc_info:
        await trees_router.get_org_directory(
            include_inactive=False, _=ACTOR, db=db,
        )
    assert exc_info.value.status_code == 409
    detail = exc_info.value.detail
    assert any(issue["code"] == "org_tree_parent_missing" for issue in detail["issues"])


@pytest.mark.asyncio
@pytest.mark.parametrize('index,field,value', [
    (0, 'code', 'not-root'), (0, 'parent_id', 2), (0, 'level', 1),
    (1, 'parent_id', None), (1, 'level', 2), (1, 'code', ' '),
    (4, 'code', 'A'), (4, 'id', 2), (3, 'level', 4),
])
async def test_org_directory_rejects_invalid_storage(index, field, value):
    rows = _healthy_rows()
    setattr(rows[index], field, value)
    with pytest.raises(HTTPException) as exc:
        await trees_router.get_org_directory(False, ACTOR, FakeSession(rows))
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_org_directory_rejects_overflow_without_disclosing_codes():
    rows = _healthy_rows()
    parent = 3
    for level in range(3, 12):
        rows.append(_org_node(level + 10, f'private-{level}', '内部名称', parent, level, True))
        parent = level + 10
    with pytest.raises(HTTPException) as exc:
        await trees_router.get_org_directory(True, ACTOR, FakeSession(rows))
    assert exc.value.status_code == 409
    assert 'org_tree_depth_exceeded' in str(exc.value.detail)
    assert 'private-' not in str(exc.value.detail)


@pytest.mark.asyncio
async def test_org_directory_preserves_zero_root_id():
    rows = _healthy_rows()
    rows[0].id = rows[1].parent_id = rows[4].parent_id = 0
    root, = await trees_router.get_org_directory(False, ACTOR, FakeSession(rows))
    assert root.id == 0 and [node.code for node in root.children] == ['A', 'B']


@pytest.mark.asyncio
async def test_org_directory_never_promotes_children_of_filtered_parents():
    rows = _healthy_rows()
    rows[1].is_active = False
    root, = await trees_router.get_org_directory(False, ACTOR, FakeSession(rows))
    assert [node.code for node in root.children] == ['B']
    root, = await trees_router.get_org_directory(True, ACTOR, FakeSession(rows))
    assert root.children[0].children[0].code == 'A1'
    assert await trees_router.get_org_directory(False, ACTOR, FakeSession([])) == []


def test_org_directory_declares_people_organization_view_permission():
    """回归：目录端点必须通过 require_op('people.organization', 'V') 声明菜单查看权限。"""
    import inspect

    source = inspect.getsource(trees_router.get_org_directory)
    assert "require_op(\"people.organization\", \"V\")" in source
    assert "resolve_org_hierarchy" in source
