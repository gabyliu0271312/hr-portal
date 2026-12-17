"""GET /trees/cost-center/directory 受控成本中心目录：fail-closed 健康、include_inactive、权限声明。"""
from datetime import datetime, timezone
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
async def test_cc_scope_reference_boundary(entity_api, monkeypatch):
    from sqlalchemy import update, text
    from app.data.models import CostCenterNode, DATA_TABLES, TableColumn
    from tests.test_trees_router_entity import make_roster_model
    from app.scopes import router as scopes
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.trees.service import CC_ROOT_CODE
    from app.users.models import Menu, RoleMenu
    from app.users.router import _scope_names_by_user, _visible_tag_ids

    client, engine, factory, actor = entity_api
    for router in (trees_router.router, scopes.router):
        client._transport.app.include_router(router, prefix='/api/v1')
    tree, tags = '/api/v1/trees/cost-center', '/api/v1/scopes'
    bind = tags + '/_user/8'
    assert (await client.get(tree)).status_code == 403
    async with engine.begin() as conn:
        for i, code in enumerate(['system.scopes', 'system.users', 'people.cost_center'], 4):
            await conn.execute(Menu.__table__.insert().values(id=i, code=code, label=code))
            await conn.execute(RoleMenu.__table__.insert().values(id=i, role_id=1, menu_id=i, can_view=True, can_create=True, can_update=True, can_delete=True))
        for i, code, name, parent, level, active, path in [
            (1, CC_ROOT_CODE, '根', None, 0, True, '/根/'), (2, 'A', '研发', 1, 1, True, '/研发/'),
            (3, 'A1', '子', 2, 2, True, '/研发/子/'), (4, 'B', '隐藏', 1, 1, True, '/隐藏/'),
            (5, 'OFF', '停用', 2, 2, False, '/研发/停用/')]:
            await conn.execute(CostCenterNode.__table__.insert().values(id=i, code=code, name=name, parent_id=parent, level=level, is_active=active, path=path, source_mode='local'))
        for tid, node, dimension in [(21, 2, 'cost_center'), (22, 4, 'cost_center'), (23, 2, 'org')]:
            await conn.execute(ScopeTag.__table__.insert().values(id=tid, name=f'scope{tid}', dimension=dimension))
            await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=tid, node_id=node))
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=23))
    payload = {'name':'中心范围', 'dimension':'cost_center', 'selections':[{'node_id':2,'include_descendants':True}]}
    assert (await client.get(tree)).status_code == 403
    assert (await client.post(tags, json=payload)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(UserScopeTag.__table__.delete().where(UserScopeTag.tag_id == 23))
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=21))
        await conn.execute(update(ScopeTag).where(ScopeTag.id == 21).values(person_scope_enabled=True))
    assert (await client.get(tree)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTag).where(ScopeTag.id == 21).values(person_scope_enabled=False))
    exact, = (await client.get(tree)).json()
    assert exact['id'] == 2 and exact['parent_id'] is None and exact['level'] == 0 and exact['is_leaf']
    assert exact['can_select'] and not exact['can_include_descendants'] and not exact['can_unlimited']
    assert (await client.post(tags, json=payload)).status_code == 403
    assert (await client.post(tags, json={**payload,'org_scope_unlimited':True,'selections':[]})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTagSelection).where(ScopeTagSelection.tag_id == 21).values(include_descendants=True))
    branch, = (await client.get(tree)).json()
    assert branch['can_include_descendants'] and [n['id'] for n in branch['children']] == [3]
    children = (await client.get(tree+'?include_inactive=true')).json()[0]['children']
    assert [n['id'] for n in children] == [3,5] and not children[1]['can_select']
    result = await client.post(tags, json=payload)
    assert result.status_code == 200, result.text
    tid = result.json()['id']
    saved = f'{tags}/{tid}'
    assert {t['id'] for t in (await client.get(tags)).json()} == {21,tid}
    async with factory() as db:
        user = SimpleNamespace(id=7, is_active=True, login_name='tester')
        visible = await _visible_tag_ids(db, user)
        assert 22 not in visible and 23 not in visible and tid in visible
        assert (await _scope_names_by_user(db, [7], visible))[7]['cost_center'] == ['scope21']
    roster = make_roster_model()
    monkeypatch.setitem(DATA_TABLES, 'emp_realtime_roster', roster)
    async with engine.begin() as conn:
        await conn.run_sync(roster.__table__.create)
        await conn.execute(roster.__table__.insert(), [dict(id=i, pk_hash=str(i), full_name=name, company_org='部门',
            employment_status='在职', employee_type='正式', company_name='主体') for i, name in enumerate(['员工甲', '员工乙'], 1)])
        await conn.execute(TableColumn.__table__.insert().values(id=21, table_name='emp_realtime_roster', column_code='full_name',
            column_label='姓名', source_field_id='name', scope_role='person'))
    for path in ('persons', 'employment-type', 'employment-entity'):
        assert (await client.get('/api/v1/trees/'+path)).status_code == 403
    mixed = {**payload, 'name':'混合标签', 'person_scope_enabled':True,
             'filters':[{'field_code':'person','operator':'eq','values':['员工甲']}]}
    assert (await client.post(tags, json=mixed)).status_code == 403
    from app.scopes.models import ScopeTagFilter
    async with engine.begin() as conn:
        await conn.execute(ScopeTag.__table__.insert().values(id=24, name='mixed', dimension='cost_center', person_scope_enabled=True))
        await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=24, node_id=2))
        await conn.execute(ScopeTagFilter.__table__.insert().values(tag_id=24, field_code='person', operator='eq', values=['员工甲'], order_index=0))
    assert '员工甲' not in (await client.get(tags)).text
    assert (await client.get(tags+'/24')).status_code == 403
    assert (await client.put(bind,json={'tag_ids':[24]})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(ScopeTag.__table__.insert().values(id=25, name='person', dimension='org', org_scope_enabled=False, person_scope_enabled=True))
        await conn.execute(ScopeTagFilter.__table__.insert().values(tag_id=25, field_code='person', operator='eq', values=['员工甲'], order_index=0))
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=25))
    assert [p['value'] for p in (await client.get('/api/v1/trees/persons')).json()] == ['员工甲']
    assert (await client.get('/api/v1/trees/employment-type')).json() == [{'value':'正式', 'active_count':1, 'total_count':1}]
    assert (await client.get(tags+'/24')).status_code == 200
    assert (await client.put(tags+'/24', json={**mixed,'filters':[{**mixed['filters'][0],'values':['员工乙']}]})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(UserScopeTag.__table__.delete().where(UserScopeTag.tag_id == 25))
        await conn.execute(ScopeTag.__table__.delete().where(ScopeTag.id == 25))
    assert (await client.get(tags+'/22')).status_code == 403
    assert (await client.put(tags+'/22', json=payload)).status_code == 403
    assert (await client.delete(tags+'/22')).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == 2).values(name='研发部'))
        await conn.execute(text("UPDATE cost_center_tree SET path=replace(path,'/研发/','/研发部/')"))
    assert (await client.get(tree)).json()[0]['name'] == '研发部'
    sel, = (await client.get(saved)).json()['selections']
    assert sel['node_id'] == 2 and sel['include_descendants']
    for node in (1,4,5,999):
        res = await client.put(saved, json={**payload,'selections':[{'node_id':node}]})
        assert res.status_code == 403 and '隐藏' not in res.text
    for change in ({'org_scope_unlimited':True}, {'selections':payload['selections']*2}, {'selections':[{'node_id':True}]}):
        assert (await client.put(saved, json={**payload, **change})).status_code == 422
    assert (await client.put(saved, json={**payload,'dimension':'org'})).status_code == 403
    assert (await client.get(saved)).json()['selections'] == [sel]
    assert (await client.put(bind,json={'tag_ids':[tid]})).status_code == 200
    assert (await client.put(bind,json={'tag_ids':[22]})).status_code == 403
    assert [t['id'] for t in (await client.get(bind)).json()] == [tid]
    assert (await client.put(saved,json={**payload,'selections':[{'node_id':3}]})).status_code == 200
    async with engine.begin() as conn:
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == 4).values(path='/研发部/'))
    assert (await client.put(saved,json=payload)).status_code == 409
    async with engine.begin() as conn:
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == 4).values(path='/隐藏/'))
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == 3).values(is_active=False))
    assert (await client.get(saved)).status_code == 403
    assert (await client.put(bind,json={'tag_ids':[]})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == 3).values(is_active=True))
        await conn.execute(ScopeTagSelection.__table__.delete().where(ScopeTagSelection.tag_id == 21))
        await conn.execute(update(ScopeTag).where(ScopeTag.id == 21).values(org_scope_unlimited=True))
    root, = (await client.get(tree)).json()
    assert root['can_unlimited'] and not root['can_select'] and not root['can_include_descendants']
    assert (await client.put(saved,json={**payload,'selections':[{'node_id':1}]})).status_code == 403
    assert (await client.delete(tree+'/3')).status_code == 409
    async with engine.begin() as conn:
        await conn.execute(update(RoleMenu).where(RoleMenu.id == 6).values(can_view=False))
    assert (await client.get(tree)).status_code == 403
    assert (await client.get(tags)).json() == []
    assert (await client.put(saved,json=payload)).status_code == 403


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_directory_real_scope_and_health(entity_api):
    from app.data.models import CostCenterNode
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.users.models import Menu, RoleMenu
    from app.warehouse.service.tree_health import analyze_tree
    from sqlalchemy import select, update

    client, engine, factory, actor = entity_api
    client._transport.app.include_router(trees_router.router, prefix='/api/v1')
    path = '/api/v1/trees/cost-center/directory'
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(Menu.__table__.insert().values(id=4, code='people.cost_center', label='Center'))
        await conn.execute(RoleMenu.__table__.insert().values(id=4, role_id=1, menu_id=4, can_view=True,
            can_create=True, can_update=True, can_delete=True))
        await conn.execute(CostCenterNode.__table__.insert(), [
            dict(id=1, code='hidden', name='上级', parent_id=None, level=1, path='/上级/'),
            dict(id=2, code='C', name='中心', parent_id=1, level=2, path='/上级/中心/'),
            dict(id=3, code='child', name='子', parent_id=2, level=3, path='/上级/中心/子/'),
            dict(id=4, code='sibling', name='同名', parent_id=1, level=2, path='/上级/中心/'),
        ])
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(ScopeTag.__table__.insert().values(id=15, name='limited', dimension='cost_center'))
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=15))
        await conn.execute(ScopeTagSelection.__table__.insert().values(id=16, tag_id=15, node_id=2))
    result = await client.get(path)
    assert result.status_code == 200, result.text
    item, = result.json()['tree']
    assert item['code'] == 'C' and item['parent_id'] is None and not item['children']
    assert not result.json()['local_maintenance'] and 'sibling' not in result.text and 'hidden' not in result.text
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTagSelection).values(include_descendants=True))
    result = await client.get(path + '?include_inactive=true')
    assert [child['code'] for child in result.json()['tree'][0]['children']] == ['child']
    assert 'sibling' not in result.text
    async with factory() as db:
        nodes = (await db.execute(select(CostCenterNode))).scalars().all()
        assert not analyze_tree('cost_center', nodes).eligible
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTag).values(org_scope_unlimited=True))
    result = await client.get(path)
    assert result.status_code == 200 and not result.json()['local_maintenance']
    assert any(w['code'] == 'duplicate_path' for w in result.json()['warnings'])
    assert (await client.post(path, json={'name':'N','code':'new'})).status_code == 403
    assert (await client.put('/api/v1/trees/cost-center/3', json={'name':'N'})).status_code == 403
    assert (await client.delete('/api/v1/trees/cost-center/3')).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == 1).values(parent_id=3))
    result = await client.get(path)
    assert result.status_code == 409 and 'hidden' not in result.text
    actor['id'] = 999
    assert (await client.get(path)).status_code == 403


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_local_create_concurrency_permissions_and_atomic_audit(entity_api):
    import asyncio
    from sqlalchemy import event, select, text, update
    from sqlalchemy.exc import IntegrityError
    from app.data.models import CostCenterNode
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.system.models import SystemLog
    from app.trees.service import ensure_cc_root, lock_cost_center_tree
    from app.users.models import Menu, RoleMenu

    client, engine, factory, actor = entity_api
    client._transport.app.include_router(trees_router.router, prefix='/api/v1')
    path = '/api/v1/trees/cost-center/directory'
    payload = {'name': '一级', 'code': 'LOCAL'}
    async with engine.begin() as conn:
        await conn.execute(Menu.__table__.insert().values(id=4, code='people.cost_center', label='Center'))
        await conn.execute(RoleMenu.__table__.insert().values(id=4, role_id=1, menu_id=4, can_view=True, can_create=True))
        await conn.execute(ScopeTag.__table__.insert().values(id=15, name='all centers', dimension='cost_center', org_scope_unlimited=True))
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=15))
    async with factory() as db:
        root_id = await ensure_cc_root(db)
        await db.commit()
    assert (await client.get(path)).json()['local_maintenance']
    assert (await client.post(path, json={**payload, 'source_mode': 'local'})).status_code == 422
    assert (await client.post(path, json={**payload, 'code': 'root costcenter'})).status_code == 409
    assert (await client.post(path, json={**payload, 'parent_id': 999})).status_code == 422
    results = await asyncio.gather(client.post(path, json=payload), client.post(path, json={**payload, 'name': '另一个'}))
    assert sorted(r.status_code for r in results) == [201, 409]
    parent = next(r.json() for r in results if r.status_code == 201)
    assert (parent['parent_id'], parent['level']) == (root_id, 1)
    child = {'name': '子中心', 'code': 'CHILD', 'parent_id': parent['id']}
    result = await client.post(path, json=child)
    assert result.status_code == 201 and result.json()['level'] == 2
    async with factory() as db:
        nodes = (await db.execute(select(CostCenterNode).order_by(CostCenterNode.id))).scalars().all()
        assert len(nodes) == 3 and not nodes[1].is_leaf and nodes[2].is_leaf
        assert nodes[2].path == f"/{parent['name']}/子中心/" and nodes[2].source_mode == 'local'
        logs = (await db.execute(select(SystemLog).where(SystemLog.action == 'cost_center_created').order_by(SystemLog.id))).scalars().all()
        assert [(log.user_id, log.metadata_json) for log in logs] == [
            (7, {'node_id': node.id, 'parent_id': node.parent_id, 'source_mode': 'local'}) for node in nodes[1:]]
    async with engine.begin() as conn:
        await conn.execute(text("ALTER TABLE system_logs ADD CONSTRAINT reject_cc_audit CHECK (action <> 'cost_center_created') NOT VALID"))
    with pytest.raises(IntegrityError):
        await client.post(path, json={'name':'回滚', 'code':'ROLLBACK', 'parent_id': result.json()['id']})
    async with factory() as db:
        assert await db.scalar(text('SELECT count(*) FROM cost_center_tree')) == 3
        assert (await db.get(CostCenterNode, result.json()['id'])).is_leaf
        await db.execute(text('ALTER TABLE system_logs DROP CONSTRAINT reject_cc_audit'))
        await db.commit()
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTag).where(ScopeTag.id == 15).values(org_scope_unlimited=False))
        await conn.execute(ScopeTagSelection.__table__.insert().values(id=16, tag_id=15, node_id=parent['id']))
    assert not (await client.get(path)).json()['local_maintenance']
    assert (await client.post(path, json={**child, 'code':'LIMITED'})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTag).where(ScopeTag.id == 15).values(org_scope_unlimited=True))
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == result.json()['id']).values(source_mode='external_sync'))
    assert not (await client.get(path)).json()['local_maintenance']
    assert (await client.post(path, json={**payload, 'code':'MIXED'})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == result.json()['id']).values(source_mode='local'))
    waiting = asyncio.Event()
    def observe(conn, cursor, statement, parameters, context, executemany):
        if 'pg_advisory_xact_lock' in statement:
            waiting.set()
    async with factory() as holder:
        await lock_cost_center_tree(holder)
        event.listen(engine.sync_engine, 'before_cursor_execute', observe)
        try:
            task = asyncio.create_task(client.post(path, json={'name':'过期', 'code':'STALE'}))
            await asyncio.wait_for(waiting.wait(), 10)
            await holder.execute(update(RoleMenu).where(RoleMenu.id == 4).values(can_create=False))
            await holder.commit()
            assert (await task).status_code == 403
        finally:
            event.remove(engine.sync_engine, 'before_cursor_execute', observe)
    async with engine.connect() as conn:
        assert await conn.scalar(text('SELECT count(*) FROM cost_center_tree')) == 3
        assert await conn.scalar(text("SELECT count(*) FROM system_logs WHERE action='cost_center_created'")) == 2


def _cc_node(id_, code, name, parent_id, level, is_active, path=None, synced_at=None, is_leaf=True):
    return SimpleNamespace(
        id=id_, code=code, name=name, parent_id=parent_id,
        level=level, is_leaf=is_leaf, is_active=is_active,
        path=path, source_mode='local',
        synced_at=synced_at or datetime(2026, 11, 11, 8, 0, tzinfo=timezone.utc),
    )


def _healthy_rows():
    return [
        _cc_node(1, "C1", "一级成本中心A", None, 1, True, path="/一级成本中心A/"),
        _cc_node(2, "C1-1", "二级成本中心A1", 1, 2, True, path="/一级成本中心A/二级成本中心A1/"),
        _cc_node(3, "C1-1x", "停用成本中心A1x", 2, 3, False, path="/一级成本中心A/二级成本中心A1/停用成本中心A1x/"),
        _cc_node(4, "C2", "一级成本中心B", None, 1, True, path="/一级成本中心B/"),
    ]


def _all_codes(nodes) -> set[str]:
    """递归收集树中所有节点 code（含子节点）。"""
    codes: set[str] = set()
    for node in nodes:
        codes.add(node.code)
        codes |= _all_codes(node.children)
    return codes


class FakeResult:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    def all(self):
        return list(self.rows)

    def scalars(self):
        return self

    def first(self):
        return self.rows[0] if self.rows else None

    def scalar_one_or_none(self):
        return self.rows[0] if len(self.rows) == 1 else (self.rows[0] if self.rows else None)


class FakeSession:
    def __init__(self, rows):
        self.rows = list(rows)
        self.executed = []

    async def scalar(self, statement):
        assert 'scope_tag_selections' in str(statement)
        return None

    async def execute(self, statement, params=None):
        self.executed.append((statement, params))
        if isinstance(self, WriteSession) and 'role_menus' in str(statement):
            return FakeResult([(1,)])
        if 'SELECT roles.name' in str(statement):
            return FakeResult([('超级管理员',)])
        return FakeResult(self.rows)


ACTOR = SimpleNamespace(id=7, login_name="tester", is_active=True)


@pytest.mark.asyncio
async def test_directory_checks_actual_depth_and_hidden_ancestry():
    rows = [_cc_node(i, str(i), 'N', i - 1 if i > 1 else None, 1, True) for i in range(1, 52)]
    with pytest.raises(HTTPException) as exc:
        await trees_router.get_cc_directory(False, ACTOR, FakeSession(rows))
    assert exc.value.status_code == 409 and 'depth_exceeded' in str(exc.value.detail)
    rows[0].is_active = False
    out = await trees_router.get_cc_directory(False, ACTOR, FakeSession(rows[:3]))
    assert not out.tree and all(issue.node_code is None for issue in out.warnings)
    rows[1].source_mode = 'external_sync'
    out = await trees_router.get_cc_directory(True, ACTOR, FakeSession(rows[:3]))
    assert not out.local_maintenance and len(out.tree) == 1


@pytest.mark.asyncio
async def test_cc_directory_returns_healthy_tree():
    db = FakeSession(_healthy_rows())
    out = await trees_router.get_cc_directory(
        include_inactive=False, _=ACTOR, db=db,
    )
    codes = {node.code for node in out.tree}
    assert codes == {"C1", "C2"}
    c1 = next(node for node in out.tree if node.code == "C1")
    assert [child.code for child in c1.children] == ["C1-1"]
    assert all(node.is_active for node in out.tree)
    assert out.warnings == []


@pytest.mark.asyncio
async def test_cc_directory_default_excludes_inactive():
    db = FakeSession(_healthy_rows())
    out = await trees_router.get_cc_directory(
        include_inactive=False, _=ACTOR, db=db,
    )
    text = repr(out.tree)
    assert "A1x" not in text


@pytest.mark.asyncio
async def test_cc_directory_include_inactive():
    db = FakeSession(_healthy_rows())
    out = await trees_router.get_cc_directory(
        include_inactive=True, _=ACTOR, db=db,
    )
    text = repr(out.tree)
    assert "A1x" in text


@pytest.mark.asyncio
async def test_cc_directory_exposes_synced_at():
    db = FakeSession(_healthy_rows())
    out = await trees_router.get_cc_directory(
        include_inactive=True, _=ACTOR, db=db,
    )
    assert out.tree[0].synced_at is not None
    assert out.tree[0].synced_at.endswith("+00:00") or out.tree[0].synced_at.endswith("Z")


@pytest.mark.asyncio
async def test_cc_directory_degrades_normative_issues_to_warnings():
    """规范性问题（启用挂停用下、同名路径）不阻断展示：树返回 + warnings 透出。"""
    rows = [
        _cc_node(1, "C1", "一级成本中心A", None, 1, True, path="/一级成本中心A/"),
        _cc_node(2, "C1-1", "二级成本中心A1", 1, 2, True, path="/一级成本中心A/二级成本中心A1/"),
        _cc_node(3, "C1-1y", "二级成本中心A2", 1, 2, False, path="/一级成本中心A/二级成本中心A1/"),
    ]
    db = FakeSession(rows)
    out = await trees_router.get_cc_directory(
        include_inactive=False, _=ACTOR, db=db,
    )
    codes = {issue.code for issue in out.warnings}
    assert "duplicate_path" in codes  # 同名路径 → 降级为 warning
    assert _all_codes(out.tree) == {"C1", "C1-1"}


@pytest.mark.asyncio
async def test_cc_directory_degrades_active_under_inactive_to_warning():
    """父停用子启用（本地维护状态与源层级冲突）→ 降级为 warning 不阻断。"""
    rows = [
        _cc_node(1, "C1", "一级成本中心A", None, 1, False, path="/一级成本中心A/"),
        _cc_node(2, "C1-1", "二级成本中心A1", 1, 2, True, path="/一级成本中心A/二级成本中心A1/"),
    ]
    db = FakeSession(rows)
    out = await trees_router.get_cc_directory(
        include_inactive=True, _=ACTOR, db=db,
    )
    codes = {issue.code for issue in out.warnings}
    assert "active_under_inactive" in codes
    assert _all_codes(out.tree) == {"C1", "C1-1"}


@pytest.mark.asyncio
async def test_cc_directory_fails_closed_on_cycle():
    rows = [
        _cc_node(1, "C1", "成本中心A", 2, 1, True),
        _cc_node(2, "C2", "成本中心B", 1, 1, True),
    ]
    db = FakeSession(rows)
    with pytest.raises(HTTPException) as exc_info:
        await trees_router.get_cc_directory(
            include_inactive=False, _=ACTOR, db=db,
        )
    assert exc_info.value.status_code == 409
    detail = exc_info.value.detail
    assert detail["code"] == "cost_center_tree_invalid"
    assert any(issue["code"] == "cycle" for issue in detail["issues"])


@pytest.mark.asyncio
async def test_cc_directory_fails_closed_on_missing_parent():
    rows = [
        _cc_node(1, "C1", "成本中心A", None, 1, True),
        _cc_node(2, "C1-1", "二级成本中心A1", 99, 2, True),
    ]
    db = FakeSession(rows)
    with pytest.raises(HTTPException) as exc_info:
        await trees_router.get_cc_directory(
            include_inactive=False, _=ACTOR, db=db,
        )
    assert exc_info.value.status_code == 409
    detail = exc_info.value.detail
    assert any(issue["code"] == "orphan_parent" for issue in detail["issues"])


@pytest.mark.asyncio
async def test_cc_directory_fails_closed_on_duplicate_code():
    """编码重复是权限锚点歧义，即使展示入口也必须阻断。"""
    rows = [
        _cc_node(1, "C1", "一级成本中心A", None, 1, True, path="/一级成本中心A/"),
        _cc_node(2, "C1", "一级成本中心B", None, 1, True, path="/一级成本中心B/"),
    ]
    db = FakeSession(rows)
    with pytest.raises(HTTPException) as exc_info:
        await trees_router.get_cc_directory(
            include_inactive=False, _=ACTOR, db=db,
        )
    assert exc_info.value.status_code == 409
    detail = exc_info.value.detail
    assert any(issue["code"] == "duplicate_code" for issue in detail["issues"])


def test_cc_directory_declares_people_cost_center_view_permission():
    """回归：目录端点必须通过 require_op('people.cost_center', 'V') 声明菜单查看权限。"""
    import inspect

    source = inspect.getsource(trees_router.get_cc_directory)
    assert "require_op(\"people.cost_center\", \"V\")" in source
    assert "analyze_tree" in source


class WriteSession(FakeSession):
    def __init__(self, rows, integrity_error=None):
        super().__init__(rows)
        self.added = []
        self.committed = False
        self.rolled_back = False
        self.integrity_error = integrity_error

    def add(self, node):
        self.added.append(node)

    async def delete(self, node):
        self.rows = [row for row in self.rows if row.id != node.id]

    async def flush(self):
        if self.integrity_error:
            raise self.integrity_error
        for node in self.added:
            node.id = max([row.id for row in self.rows] + [0]) + 1

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True


@pytest.mark.asyncio
async def test_empty_directory_does_not_infer_local_ownership():
    out = await trees_router.get_cc_directory(include_inactive=True, _=ACTOR, db=FakeSession([]))
    assert out.model_dump() == {'tree': [], 'warnings': [], 'local_maintenance': False}
    with pytest.raises(HTTPException) as exc:
        await trees_router.create_cc_directory(trees_router.CostCenterCreate(name='根中心', code='CC01'), _=ACTOR, db=WriteSession([]))
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_local_fixed_root_allows_first_business_center():
    db = WriteSession([_cc_node(1, 'root costcenter', '固定根', None, 0, True, path='/固定根/')])
    out = await trees_router.create_cc_directory(
        trees_router.CostCenterCreate(name=" 根中心 ", code=" CC01 "), _=ACTOR, db=db,
    )
    assert (out.code, out.name, out.parent_id, out.level, out.is_leaf) == ("CC01", "根中心", 1, 1, True)
    assert db.added[0].source_mode == "local"
    assert db.added[0].path == "/根中心/"
    assert db.committed and not db.rolled_back
    assert "pg_advisory_xact_lock" in str(db.executed[0][0])


def _fixed_root():
    return _cc_node(100, 'root costcenter', '固定根', None, 0, True, path='/固定根/')


@pytest.mark.asyncio
@pytest.mark.parametrize('defect', ['missing', 'disabled', 'wrong_level', 'second_root', 'stale_path'])
async def test_local_create_never_repairs_invalid_tree(defect):
    root = _fixed_root()
    rows = [root, _cc_node(1, 'P', '父', root.id, 1, True, path='/父/')]
    if defect == 'missing':
        rows = rows[1:]
        rows[0].parent_id = None
    elif defect == 'disabled':
        root.is_active = False
    elif defect == 'wrong_level':
        root.level = 1
    elif defect == 'second_root':
        rows[1].parent_id = None
    else:
        rows[1].path = '/错误/'
    db = WriteSession(rows)
    with pytest.raises(HTTPException) as exc:
        await trees_router.create_cc_directory(trees_router.CostCenterCreate(name='新', code='NEW'), _=ACTOR, db=db)
    assert exc.value.status_code == 409 and db.rolled_back and not db.added


@pytest.mark.asyncio
async def test_create_child_uses_real_parent_chain_and_updates_leaf():
    parent = _cc_node(1, 'P', '父', 100, 1, True, path='/父/')
    db = WriteSession([_fixed_root(), parent])
    out = await trees_router.create_cc_directory(
        trees_router.CostCenterCreate(name="子", code="C", parent_id=1), _=ACTOR, db=db,
    )
    assert out.level == 2 and out.parent_id == 1
    assert db.added[0].path == "/父/子/"
    assert parent.level == 1 and parent.path == "/父/" and not parent.is_leaf


@pytest.mark.asyncio
@pytest.mark.parametrize("rows,parent_id,code,status", [
    ([_fixed_root(), _cc_node(1, 'DUP', '停用', 100, 1, False, path='/停用/')], None, 'DUP', 409),
    ([_fixed_root()], 99, 'NEW', 422),
    ([_fixed_root(), _cc_node(1, 'P', '父', 100, 1, False, path='/父/')], 1, 'NEW', 409),
    ([_fixed_root(), _cc_node(1, 'P', '父', 99, 2, True)], None, 'NEW', 409),
    ([_fixed_root(), _cc_node(1, 'P', '父', 2, 1, True), _cc_node(2, 'Q', '祖', 1, 2, True)], None, 'NEW', 409),
    ([_fixed_root(), _cc_node(1, 'P', '祖', 100, 1, False, path='/祖/'), _cc_node(2, 'Q', '父', 1, 2, True, path='/祖/父/')], 2, 'NEW', 409),
    ([_fixed_root(), _cc_node(1, 'P', '新', 100, 1, True, path='/新/')], None, 'NEW', 409),
])
async def test_create_rejects_duplicate_or_invalid_parent(rows, parent_id, code, status):
    db = WriteSession(rows)
    with pytest.raises(HTTPException) as exc:
        await trees_router.create_cc_directory(
            trees_router.CostCenterCreate(name="新", code=code, parent_id=parent_id), _=ACTOR, db=db,
        )
    assert exc.value.status_code == status
    assert not db.added and db.rolled_back and not db.committed


@pytest.mark.parametrize("payload", [
    {"name": "  ", "code": "C"}, {"name": "N", "code": "  "},
    {"name": "N" * 256, "code": "C"}, {"name": "N", "code": "C" * 65},
    {"name": "N", "code": "C", "parent_id": 0},
    {"name": "N", "code": "C", "parent_id": True},
])
def test_create_validates_required_lengths_and_parent_id(payload):
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        trees_router.CostCenterCreate(**payload)


@pytest.mark.asyncio
@pytest.mark.parametrize("depth,name_length", [(49, 1), (4, 254)])
async def test_create_rejects_path_and_existing_depth_guard(depth, name_length):
    rows = [_fixed_root()]
    name = 'N' * name_length
    for i in range(1, depth + 1):
        rows.append(_cc_node(i, str(i), name, rows[-1].id, i, True, path='/' + (name + '/') * i))
    db = WriteSession(rows)
    with pytest.raises(HTTPException) as exc:
        await trees_router.create_cc_directory(
            trees_router.CostCenterCreate(name="NEW", code="NEW", parent_id=depth), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 422
    assert not db.added and db.rolled_back


@pytest.mark.asyncio
async def test_database_unique_conflict_rolls_back_as_409():
    from sqlalchemy.exc import IntegrityError

    db = WriteSession([_fixed_root()], IntegrityError("INSERT", {}, Exception('duplicate key violates "uq_cc_tree_code"')))
    with pytest.raises(HTTPException) as exc:
        await trees_router.create_cc_directory(
            trees_router.CostCenterCreate(name="新", code="DUP"), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 409 and exc.value.detail == '成本中心编码已存在'
    assert len(db.added) == 1 and db.rolled_back and not db.committed


@pytest.mark.asyncio
@pytest.mark.parametrize("denied_op", ["V", "C"])
async def test_create_http_rejects_missing_view_or_create_permission(denied_op):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.db import get_session
    from app.core.deps import current_user

    app = FastAPI()
    app.include_router(trees_router.router)
    db = FakeSession([])
    app.dependency_overrides[current_user] = lambda: ACTOR
    app.dependency_overrides[get_session] = lambda: db
    route = next(route for route in app.routes if getattr(route, "path", None) == "/trees/cost-center/directory"
                 and "POST" in route.methods)
    for dependency in route.dependant.dependencies:
        if not dependency.call.__closure__:
            continue
        closure = dict(zip(dependency.call.__code__.co_freevars,
                           [cell.cell_contents for cell in dependency.call.__closure__]))
        if closure["op"] != denied_op:
            app.dependency_overrides[dependency.call] = lambda: ACTOR
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/trees/cost-center/directory", json={"name": "N", "code": "C"})
    assert response.status_code == 403
    assert not any("pg_advisory" in str(statement) for statement, _ in db.executed)


# ===== 更新 / 删除 =====


class UpdateWriteSession(FakeSession):
    def __init__(self, rows):
        super().__init__(rows)
        self.committed = False
        self.rolled_back = False

    async def flush(self):
        pass

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True

    async def delete(self, node):
        self.rows = [row for row in self.rows if row.id != node.id]


def _child(rows, parent_id, code, name):
    return _cc_node(max(row.id for row in rows) + 1, code, name, parent_id, parent_id + 1, True, path=f"/{name}/")


@pytest.mark.asyncio
async def test_update_cc_renames_and_reparents():
    root = _cc_node(1, "R", "根", None, 1, True, path="/根/")
    child = _cc_node(2, "C", "子", 1, 2, True, path="/根/子/")
    db = UpdateWriteSession([root, child])
    out = await trees_router.update_cc_directory(
        2, trees_router.CostCenterUpdate(name="改名", parent_id=None), _=ACTOR, db=db,
    )
    assert (out.name, out.parent_id, out.level, out.code) == ("改名", None, 1, "C")
    assert db.committed and not db.rolled_back


@pytest.mark.asyncio
async def test_update_cc_rejects_missing_node():
    db = UpdateWriteSession([_cc_node(1, "R", "根", None, 1, True, path="/根/")])
    with pytest.raises(HTTPException) as exc:
        await trees_router.update_cc_directory(
            99, trees_router.CostCenterUpdate(name="新"), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 404
    assert not db.committed and db.rolled_back


@pytest.mark.asyncio
async def test_update_cc_rejects_self_parent():
    db = UpdateWriteSession([_cc_node(1, "R", "根", None, 1, True, path="/根/")])
    with pytest.raises(HTTPException) as exc:
        await trees_router.update_cc_directory(
            1, trees_router.CostCenterUpdate(name="新", parent_id=1), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_update_cc_rejects_descendant_parent():
    root = _cc_node(1, "R", "根", None, 1, True, path="/根/")
    child = _cc_node(2, "C", "子", 1, 2, True, path="/根/子/")
    db = UpdateWriteSession([root, child])
    with pytest.raises(HTTPException) as exc:
        await trees_router.update_cc_directory(
            1, trees_router.CostCenterUpdate(name="根改名", parent_id=2), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_update_cc_rejects_missing_parent():
    db = UpdateWriteSession([_cc_node(1, "R", "根", None, 1, True, path="/根/")])
    with pytest.raises(HTTPException) as exc:
        await trees_router.update_cc_directory(
            1, trees_router.CostCenterUpdate(name="新", parent_id=99), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_update_cc_rejects_inactive_ancestor():
    active = _cc_node(1, "R", "根", None, 1, True, path="/根/")
    inactive = _cc_node(2, "X", "停用父", 1, 2, False, path="/根/停用父/")
    child = _cc_node(3, "C", "子", 1, 2, True, path="/根/子/")
    db = UpdateWriteSession([active, inactive, child])
    with pytest.raises(HTTPException) as exc:
        await trees_router.update_cc_directory(
            3, trees_router.CostCenterUpdate(name="子", parent_id=2), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_update_cc_rejects_duplicate_path():
    a = _cc_node(1, "A", "同名", None, 1, True, path="/同名/")
    b = _cc_node(2, "B", "同名", None, 1, True, path="/同名/")
    db = UpdateWriteSession([a, b])
    with pytest.raises(HTTPException) as exc:
        await trees_router.update_cc_directory(
            1, trees_router.CostCenterUpdate(name="同名"), _=ACTOR, db=db,
        )
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_delete_cc_leaf_succeeds():
    root = _cc_node(1, "R", "根", None, 1, True, path="/根/")
    child = _cc_node(2, "C", "子", 1, 2, True, path="/根/子/")
    db = UpdateWriteSession([root, child])
    out = await trees_router.delete_cc_directory(2, _=ACTOR, db=db)
    assert out is None
    assert db.committed and not db.rolled_back
    # 重算后根重新成为叶子
    assert root.is_leaf


@pytest.mark.asyncio
async def test_delete_cc_rejects_when_has_children():
    root = _cc_node(1, "R", "根", None, 1, True, path="/根/")
    child = _cc_node(2, "C", "子", 1, 2, True, path="/根/子/")
    db = UpdateWriteSession([root, child])
    with pytest.raises(HTTPException) as exc:
        await trees_router.delete_cc_directory(1, _=ACTOR, db=db)
    assert exc.value.status_code == 409
    assert exc.value.detail == "该成本中心包含下级成本中心，不允许删除"
    assert not db.committed and db.rolled_back


@pytest.mark.asyncio
async def test_delete_cc_rejects_missing_node():
    db = UpdateWriteSession([_cc_node(1, "R", "根", None, 1, True, path="/根/")])
    with pytest.raises(HTTPException) as exc:
        await trees_router.delete_cc_directory(99, _=ACTOR, db=db)
    assert exc.value.status_code == 404


def test_update_and_delete_declare_people_cost_center_ops():
    """回归：编辑/删除端点必须通过 require_op 声明 U/D 操作权限。"""
    import inspect

    update_source = inspect.getsource(trees_router.update_cc_directory)
    delete_source = inspect.getsource(trees_router.delete_cc_directory)
    assert 'require_op("people.cost_center", "U")' in update_source
    assert 'require_op("people.cost_center", "D")' in delete_source
