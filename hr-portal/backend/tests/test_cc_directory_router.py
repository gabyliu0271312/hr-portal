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


async def _candidate_setup(entity_api):
    from sqlalchemy import text
    from app.data.models import CostCenterNode as Node, RegisteredTable, TableColumn
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.ucp import pipeline_engine as pipeline
    from app.ucp.models import UcpResource, UcpResourceDataObject, UcpPipelineTemplate, UcpSystem
    from app.ucp.pipeline_template import report_snapshot_scope
    from app.users.models import Menu, RoleMenu

    client, engine, factory, actor = entity_api
    client._transport.app.include_router(trees_router.router, prefix='/api/v1')
    path = '/api/v1/trees/cost-center/comparison/candidate'
    assert (await client.post(path)).status_code == 403
    roles = {'tree_code': 'code', 'tree_name': 'name', 'tree_parent': 'parent_code', 'tree_active': 'is_active'}
    resource = UcpResource(id=10, system_id=11, resource_code='cc', resource_name='CC',
        adapter_code='BEISEN_REPORT_PULL_ADAPTER', status=1)
    obj = UcpResourceDataObject(id=12, resource_id=10, object_name='CC', object_code='cc', connector_type='beisen',
        object_config={'report_id': 'cc'}, field_mapping={}, is_active=1)
    scope = report_snapshot_scope(resource, obj)
    nodes = [dict(id='src', type='CONNECTOR', config=dict(system_id=11, resource_id=10, data_object_id=12, _snapshot_scope=scope)),
             dict(id='sink', type='WAREHOUSE_ASSET_SINK', config=dict(input_key='${src.result.data}', target_asset='cost_center_tree',
                  write_mode='current_snapshot', field_whitelist=list(roles.values()),
                  mapping=[{'source': '上级' if key == 'parent_code' else key, 'target': key} for key in roles.values()]))]
    nodes.insert(0, dict(id='start', type='START_TRIGGER', config={}))
    edges = [{'from': 'start', 'to': 'src'}, {'from': 'src', 'to': 'sink'}]
    async with engine.begin() as conn:
        for i, code in enumerate(['system.scopes', 'system.users', 'people.cost_center', 'ucp.pipelines'], 4):
            await conn.execute(Menu.__table__.insert().values(id=i, code=code, label=code))
            await conn.execute(RoleMenu.__table__.insert().values(id=i, role_id=1, menu_id=i, can_view=True, can_update=i == 7))
        for tid in (21, 22, 23):
            await conn.execute(ScopeTag.__table__.insert().values(id=tid, name='private'+str(tid), dimension='cost_center',
                org_scope_unlimited=tid == 21, person_scope_enabled=tid == 23))
            await conn.execute(UserScopeTag.__table__.insert().values(user_id=7 if tid == 21 else 8, tag_id=tid))
        await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=22, node_id=2, include_descendants=True))
        await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=23, node_id=3))
        for i, code, name, parent, level, stored in [(1, 'root costcenter', '根', None, 0, '/根/'),
            (2, 'A', '甲', 1, 1, '/甲/'), (3, 'B', '乙', 2, 2, '/甲/乙/'), (4, 'L', '本地', 1, 1, '/本地/'),
            (5, 'D', '缺行', 1, 1, '/缺行/'), (6, 'E', '待停', 1, 1, '/待停/')]:
            await conn.execute(Node.__table__.insert().values(id=i, code=code, name=name, parent_id=parent, level=level,
                path=stored, is_active=True, source_mode='local' if i in (1, 4) else 'external_sync'))
        await conn.execute(RegisteredTable.__table__.insert().values(table_name='cost_center_tree', table_label='CC', asset_status='published'))
        for role, field in roles.items():
            await conn.execute(TableColumn.__table__.insert().values(table_name='cost_center_tree', column_code=field,
                column_label=field, source_field_id=field, tree_role=role, is_pk_part=field == 'code'))
        for model in (UcpSystem, UcpResource, UcpResourceDataObject, UcpPipelineTemplate, pipeline.UcpPipelineConfig):
            table = model.__tablename__
            await conn.execute(text(f'CREATE TABLE {table} AS SELECT * FROM public.{table} WITH NO DATA'))
    async with factory() as db:
        db.add(UcpSystem(id=11, system_code='cc', system_name='CC'))
        db.add_all([resource, obj, UcpPipelineTemplate(id=1, template_code='CC', name='CC', version='1.0.0',
            nodes_json=nodes, edges_json=edges, created_by='7')])
        await db.commit()
    return path, roles, nodes, edges, scope


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_cc_candidate_actual_fields(entity_api, monkeypatch):
    from sqlalchemy import event, select, update
    from app.core.config import settings
    from app.data.models import CostCenterNode as Node
    from app.datasources.policy import SnapshotEvidence, snapshot_scope
    from app.mapping.dto import FieldRule, MappingDocumentV1, MappingRuleSetV1
    from app.ucp import beisen_report_adapter as report, pipeline_engine as pipeline
    from app.ucp.models import UcpPipelineTemplate as Template, UcpResourceDataObject as Object

    client, engine, _, _ = entity_api
    path, roles, nodes, edges, connection = await _candidate_setup(entity_api)
    src, cfg = nodes[1]['config'], nodes[2]['config']
    del src['_snapshot_scope'], cfg['input_key'], cfg['write_mode']
    cfg.update(storageMode='component_v1', mapping=[], event_fields=[], validations=[])
    scope = snapshot_scope({**report.DEFAULTS, 'BEISEN_REPORT_ID':'cc'})
    monkeypatch.setattr(settings, 'CC_COMPARISON_PIPELINE', 'CC')
    rows = [dict(key='B', title='新乙', parent_code='MISSING', is_active=True), dict(key='A', title='新甲'),
            dict(key='007', title='新中心')]
    calls = []
    async def grid(self, **kwargs):
        calls.append(1)
        self.snapshot_evidence = SnapshotEvidence(len(rows), len(rows), True, snapshot_scope(self.settings))
        return rows
    monkeypatch.setattr(report.BeisenReportClient, 'get_grid_data', grid)
    monkeypatch.setattr(pipeline, 'get_adapter', lambda code: report.beisen_report_pull_adapter)
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.code == 'B').values(is_active=False))
        await conn.execute(update(Node).where(Node.code == 'L').values(parent_id=2, level=2, path='/甲/本地/'))

    async def approve(*extra):
        pairs = [('key','code'),('title','name'), *extra]
        src['output_field_catalog'] = [{'code': k} for k, _ in pairs]
        cfg['mapping_source_catalog'] = [{'field_id': k} for k, _ in pairs]
        cfg['mapping_component'] = MappingDocumentV1(ruleSet=MappingRuleSetV1(code='cc', name='CC', sourceAsset='report',
            targetAsset='cost_center_tree', rules=[FieldRule(id=v, sourceFields=[k], targetFields=[v]) for k,v in pairs])).to_dict()
        async with engine.begin() as conn:
            await conn.execute(update(Template).values(nodes_json=nodes))
        monkeypatch.setattr(settings, 'CC_COMPARISON_PIN', snapshot_scope(['CC','1.0.0',nodes,edges,{},roles,connection])+':'+scope)

    async def read(fields):
        result = await client.post(path)
        assert result.status_code == 200, result.text
        data = result.json()
        assert data['source_fields'] == fields and data['source_count'] == len(rows)
        assert 'MISSING' not in result.text and 'mapping_source_catalog' not in result.text
        return {n['code']: n for n in data['candidate']['nodes']}

    await approve()
    sql = []
    def capture(conn, cursor, statement, *args):
        sql.append(statement.strip().lower())
    event.listen(engine.sync_engine, 'before_cursor_execute', capture)
    try:
        result = await read(['code','name'])
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', capture)
    assert len(calls) == 1 and sql and all(stmt.startswith('select') for stmt in sql)
    assert set(result) == {'root costcenter','A','B','L','007'}
    assert result['B']['id'] == '3' and result['B']['parent_id'] == '2' and not result['B']['active']
    assert result['B']['path'] == '/新甲/新乙/' and result['L']['path'] == '/新甲/本地/'
    assert result['L']['id'] == '4' and result['L']['source_mode'] == 'local'
    assert result['007']['id'] == 'new:007' and result['007']['parent_id'] == '1' and result['007']['active']
    for patch in [dict(key='L'), dict(key='A'), dict(title=None), dict(key=None)]:
        original = rows[0]
        rows[0] = {**original, **patch}
        assert (await client.post(path)).status_code == 409
        rows[0] = original
    parent = rows.pop(1)
    assert (await client.post(path)).status_code == 409
    rows.insert(1, parent)
    before = len(calls)
    async with engine.begin() as conn:
        await conn.execute(update(Object).values(object_config={'report_id':'different'}))
    assert (await client.post(path)).status_code == 409 and len(calls) == before
    async with engine.begin() as conn:
        await conn.execute(update(Object).values(object_config={'report_id':'cc'}))
    for key, value in [('input_key',None), ('input_key','${event.records}'), ('write_mode','incremental_upsert')]:
        cfg[key] = value
        await approve()
        assert (await client.post(path)).status_code == 409 and len(calls) == before
        del cfg[key]
    for row in rows:
        row.update(enabled=True, parent='L' if row['key']=='B' else None)
    await approve(('enabled','is_active'))
    result = await read(['code','name','is_active'])
    assert result['B']['active'] and result['B']['parent_id'] == '2'
    del rows[0]['enabled']
    assert (await client.post(path)).status_code == 409
    await approve(('parent','parent_code'))
    result = await read(['code','name','parent_code'])
    assert not result['B']['active'] and result['B']['parent_id'] == '4'
    rows[0]['parent'] = 'D'
    assert (await client.post(path)).status_code == 409
    rows[0]['parent'] = None
    assert (await read(['code','name','parent_code']))['B']['parent_id'] == '1'
    cfg.update(storageMode='legacy_v1', field_whitelist=['code','name'],
               mapping=[{'source':'key','target':'code'}, {'source':'title','target':'name'}])
    await approve(('parent','parent_code'))
    assert (await read(['code','name']))['B']['parent_id'] == '2'
    async with engine.begin() as conn:
        assert await conn.scalar(select(Node.name).where(Node.id == 2)) == '甲'
        assert not await conn.scalar(select(Node.id).where(Node.code == '007'))
        await conn.execute(Template.__table__.insert().values(id=2, template_code='OTHER', name='dup', nodes_json=nodes))
    before = len(calls)
    assert (await client.post(path)).status_code == 409 and len(calls) == before


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_cc_independent_candidate(entity_api, monkeypatch):
    from sqlalchemy import event, select, update
    from app.core.config import settings
    from app.data.models import CostCenterNode as Node
    from app.datasources.policy import SnapshotEvidence, snapshot_scope
    from app.scopes.models import ScopeTag
    from app.ucp import pipeline_engine as pipeline
    from app.ucp.models import UcpResource, UcpResourceDataObject, UcpPipelineTemplate
    from app.ucp.types import AdapterResult
    from app.users.models import RoleMenu

    client, engine, _, _ = entity_api
    path, roles, nodes, edges, _ = await _candidate_setup(entity_api)
    rows = [{'code': 'C', 'name': '新', '上级': 'A', 'is_active': True}, {'code': 'A', 'name': '改名', '上级': None, 'is_active': True},
            {'code': 'B', 'name': '乙', '上级': 'L', 'is_active': True}, {'code': 'E', 'name': '待停', '上级': '', 'is_active': False}]
    calls = []
    evidence = SnapshotEvidence(4, 4, True, 'f' * 64)
    during_read = None
    async def pull(params, secrets, db):
        calls.append(params['object_config']['report_id'])
        if during_read is not None:
            async with engine.begin() as conn:
                await conn.execute(during_read)
        return AdapterResult(status='success', data=rows, row_count=len(rows), success_count=len(rows), snapshot_evidence=evidence)
    monkeypatch.setattr(pipeline, 'get_adapter', lambda code: pull)
    monkeypatch.setattr(settings, 'CC_COMPARISON_PIPELINE', 'CC')
    monkeypatch.setattr(settings, 'CC_COMPARISON_PIN', '')
    assert (await client.post(path)).status_code == 409 and not calls
    pin = snapshot_scope(['CC', '1.0.0', nodes, edges, {}, roles]) + ':' + evidence.scope
    monkeypatch.setattr(settings, 'CC_COMPARISON_PIN', pin)
    assert (await client.post(path, json={'rows': rows})).status_code == 422 and not calls
    assert (await client.post(path + '?pipeline=CC')).status_code == 422 and not calls
    statements = []
    def capture(conn, cursor, statement, *args):
        statements.append(statement.lower().strip())
    event.listen(engine.sync_engine, 'before_cursor_execute', capture)
    try:
        result = await client.post(path)
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', capture)
    assert result.status_code == 200, result.text
    assert calls == ['cc'] and statements and all(s.startswith('select') for s in statements)
    assert not any(t in ' '.join(statements) for t in ('org_tree', 'scope_tag_filters', 'employee', 'ucp_execution_log'))
    data = result.json()
    assert data['source_count'] == 4 and data['batch'] and result.headers['cache-control'] == 'no-store'
    assert 'private' not in result.text and 'user_id' not in result.text and len(calls) == 1
    current = {n['code']: n for n in data['baseline']['nodes']}
    projected = {n['code']: n for n in data['candidate']['nodes']}
    assert current['B']['parent_id'] == '2' and projected['B']['parent_id'] == '4'
    assert projected['A']['id'] == current['A']['id'] == '2' and projected['A']['name'] == '改名'
    assert 'D' in current and 'D' not in projected and projected['C']['path'] == '/改名/新/'
    assert not projected['E']['active'] and projected['L']['source_mode'] == 'local'
    assert data['candidate']['changed_users'] == 1
    tag = next(t for t in data['candidate']['tags'] if t['id'] == '22')
    assert tag['legacy'] == ['A', 'B'] and tag['projected'] == ['A', 'C']
    for bad in [dict(上级='missing'), dict(上级='C'), dict(code='L'), dict(code='A'), dict(is_active=None)]:
        original = rows[0]
        rows[0] = {**original, **bad}
        rejected = await client.post(path)
        assert rejected.status_code == 409 and '改名' not in rejected.text
        rows[0] = original
    for evidence in (SnapshotEvidence(5, 4, True, 'f'*64), SnapshotEvidence(4, 4, False, 'f'*64), SnapshotEvidence(4, 4, True, 'd'*64)):
        assert (await client.post(path)).status_code == 409
    evidence = SnapshotEvidence(4, 4, True, 'f'*64)
    original_rows, rows = rows, []
    assert (await client.post(path)).status_code == 409
    rows = original_rows
    rows[1]['上级'] = 'C'
    assert (await client.post(path)).status_code == 409
    rows[1]['上级'] = None
    for stmt, changed, restored, status in [
        (update(UcpPipelineTemplate), dict(created_by='8'), dict(created_by='7'), 403),
        (update(UcpResourceDataObject), dict(field_mapping={'other': 'name'}), dict(field_mapping={}), 409),
        (update(UcpResource), dict(status=0), dict(status=1), 409),
        (update(RoleMenu).where(RoleMenu.menu_id == 7), dict(can_view=False), dict(can_view=True), 403),
        (update(ScopeTag).where(ScopeTag.id == 21), dict(org_scope_unlimited=False), dict(org_scope_unlimited=True), 403),
    ]:
        during_read = stmt.values(**changed)
        rejected = await client.post(path)
        assert rejected.status_code == status and '改名' not in rejected.text
        during_read = None
        before = len(calls)
        assert (await client.post(path)).status_code == status and len(calls) == before
        async with engine.begin() as conn:
            await conn.execute(stmt.values(**restored))
    from app.mapping.dto import FieldRule, MappingDocumentV1, MappingRuleSetV1
    from app.ucp import beisen_report_adapter as report
    config = nodes[-1]['config']
    mapping = config.pop('mapping')
    fields = [r['source'] for r in mapping]
    document = MappingDocumentV1(ruleSet=MappingRuleSetV1(code='cc', name='CC', sourceAsset='cc_report',
        targetAsset='cost_center_tree', rules=[FieldRule(id=r['target'], sourceFields=[r['source']],
        targetFields=[r['target']]) for r in mapping]))
    config.update(storageMode='component_v1', mapping_component=document.to_dict(), source_asset='cc_report',
                  mapping_source_catalog=[{'field_id': key} for key in fields])
    async with engine.begin() as conn:
        await conn.execute(update(UcpPipelineTemplate).values(nodes_json=nodes))
    before = len(calls)
    assert (await client.post(path)).status_code == 409 and len(calls) == before
    async def grid(self, **kwargs):
        self.snapshot_evidence = SnapshotEvidence(4, 4, True, snapshot_scope(self.settings))
        return rows
    monkeypatch.setattr(report.BeisenReportClient, 'get_grid_data', grid)
    monkeypatch.setattr(pipeline, 'get_adapter', lambda code: report.beisen_report_pull_adapter)
    scope = snapshot_scope({**report.DEFAULTS, 'BEISEN_REPORT_ID': 'cc'})
    monkeypatch.setattr(settings, 'CC_COMPARISON_PIN', snapshot_scope(['CC', '1.0.0', nodes, edges, {}, roles]) + ':' + scope)
    result = await client.post(path)
    assert result.status_code == 200 and result.json()['candidate'] == data['candidate'], result.text
    del rows[0]['上级']
    assert (await client.post(path)).status_code == 409
    rows[0]['上级'] = 'A'
    config['mapping_source_catalog'] = [{'field_id': 'unrelated'}]
    async with engine.begin() as conn:
        await conn.execute(update(UcpPipelineTemplate).values(nodes_json=nodes))
    monkeypatch.setattr(settings, 'CC_COMPARISON_PIN', snapshot_scope(['CC', '1.0.0', nodes, edges, {}, roles]) + ':' + scope)
    rejected = await client.post(path)
    assert rejected.status_code == 409 and 'unrelated' not in rejected.text
    async with engine.begin() as conn:
        assert (await conn.scalar(select(Node.name).where(Node.id == 2))) == '甲'
        assert not await conn.scalar(select(Node.id).where(Node.code == 'C'))
        await conn.execute(update(RoleMenu).where(RoleMenu.menu_id == 7).values(can_update=False))
    before = len(calls)
    assert (await client.post(path)).status_code == 403 and len(calls) == before


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_cc_field_ownership(entity_api):
    from sqlalchemy import select, text, update
    from sqlalchemy.exc import IntegrityError
    from app.data.models import CostCenterNode as Node, RegisteredTable, TableColumn
    from app.mapping.dto import FieldRule, MappingDocumentV1, MappingRuleSetV1
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.ucp.models import UcpPipelineTemplate as Template, UcpPipelineConfig, UcpResource, UcpSystem, UcpResourceDataObject
    from app.ucp.pipeline_engine import PipelineContext, _execute_warehouse_asset_sink_step
    from app.users.models import Menu, RoleMenu

    client, engine, factory, _ = entity_api
    client._transport.app.include_router(trees_router.router, prefix='/api/v1')
    base = '/api/v1/trees/cost-center/'
    table = 'cost_center_tree'
    fields = ['code', 'name', 'parent_code', 'is_active']
    async with engine.begin() as conn:
        for model in (UcpSystem, UcpResource, UcpResourceDataObject, Template, UcpPipelineConfig):
            await conn.execute(text(f'CREATE TABLE {model.__tablename__} AS SELECT * FROM public.{model.__tablename__} WITH NO DATA'))
        await conn.execute(Menu.__table__.insert().values(id=4, code='people.cost_center', label='CC'))
        await conn.execute(RoleMenu.__table__.insert().values(id=4, role_id=1, menu_id=4, can_view=True, can_update=True))
        await conn.execute(ScopeTag.__table__.insert().values(id=15, name='all', dimension='cost_center', org_scope_unlimited=True))
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=15))
        await conn.execute(RegisteredTable.__table__.insert().values(table_name=table, table_label='CC', asset_status='published'))
        for field, role in zip(fields, ['tree_code', 'tree_name', 'tree_parent', 'tree_active']):
            await conn.execute(TableColumn.__table__.insert().values(table_name=table, column_code=field,
                column_label=field, source_field_id=field, tree_role=role, is_pk_part=field == 'code'))
        for i, code in enumerate(['root costcenter', 'EXT', 'LOCAL'], 1):
            await conn.execute(Node.__table__.insert().values(id=i, code=code, name=code, parent_id=None if i == 1 else 1,
                level=int(i != 1), path=f'/{code}/', is_active=True, source_mode='external_sync' if i == 2 else 'local'))
    cfg = dict(target_asset=table, field_whitelist=fields, storageMode='component_v1', mapping=[],
               mapping_source_catalog=[{'field_id': 'src_' + key} for key in fields])
    nodes = [dict(id='start', type='START_TRIGGER', config={}),
             dict(id='src', type='CONNECTOR', config=dict(resource_id=10, system_id=11, data_object_id=12)),
             dict(id='sink', type='WAREHOUSE_ASSET_SINK', config=cfg)]
    async with factory() as db:
        db.add_all([UcpSystem(id=11, system_code='cc', system_name='CC'),
            UcpResource(id=10, system_id=11, resource_code='cc', resource_name='CC', adapter_code='TEST', status=1),
            UcpResourceDataObject(id=12, resource_id=10, object_name='CC', object_code='cc', connector_type='test', is_active=1),
            Template(id=1, template_code='CC_TEST', name='CC', nodes_json=nodes,
                     edges_json=[{'from':'start','to':'src'}, {'from':'src','to':'sink'}])])
        await db.commit()

    async def configure(*mapped):
        cfg['mapping_component'] = MappingDocumentV1(ruleSet=MappingRuleSetV1(code='cc', name='CC', sourceAsset='report',
            targetAsset=table, rules=[FieldRule(id=k, sourceFields=['src_'+k], targetFields=[k], enabled=k in mapped)
                                      for k in fields])).to_dict()
        async with engine.begin() as conn:
            await conn.execute(update(Template).values(nodes_json=nodes))
    async def permissions():
        result = await client.get(base+'directory?include_inactive=true')
        assert result.status_code == 200 and 'src_' not in result.text
        root = result.json()['tree'][0]
        assert not root.get('editable_fields')
        return {n['code']: set(n['editable_fields']) for n in root['children']}
    async def put(i, status, **body):
        result = await client.put(base+str(i), json=body)
        assert result.status_code == status, result.text
        return result.json()

    await configure('code', 'name')
    assert await permissions() == {'EXT': {'parent_id','is_active'}, 'LOCAL': {'name','parent_id','is_active'}}
    for body in [{}, {'source_mode':'local'}, {'code':'X'}, {'editable_fields':['name']}, {'name':None},
                 {'parent_id':True}, {'is_active':None}, {'is_active':0}]:
        await put(2, 422, **body)
    await put(2, 403, name='EXT', is_active=False)
    await put(1, 403, is_active=False)
    await configure(*fields)
    assert not (await permissions())['EXT']
    await put(2, 403, parent_id=3)
    await configure('code','name','parent_code')
    assert (await permissions())['EXT'] == {'is_active'}
    await configure('code','name','is_active')
    assert (await permissions())['EXT'] == {'parent_id'}
    await put(2, 403, is_active=False)
    await configure('code','name')
    async with engine.begin() as conn:
        await conn.execute(update(UcpResource).values(status=0))
    assert not (await permissions())['EXT']
    async with engine.begin() as conn:
        await conn.execute(update(UcpResource).values(status=1))
        await conn.execute(ScopeTag.__table__.insert().values(id=16, name='sub', dimension='cost_center'))
        await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=16, node_id=3, include_descendants=True))
    await put(2, 409, parent_id=3)
    await put(3, 409, is_active=False)
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTag).where(ScopeTag.id==16).values(dimension='org'))
    assert (await put(2, 200, parent_id=3))['level'] == 2
    await put(3, 409, is_active=False)
    assert (await put(2, 200, is_active=False))['parent_id'] == 3
    await put(3, 200, name='本地')
    ctx = PipelineContext('cc', 'cc')
    async def sync(code):
        ctx.set('src', {'result': {'data':[dict(src_code=code, src_name='新名', parent_code=None, is_active=True)]}})
        async with factory() as db:
            await _execute_warehouse_asset_sink_step(dict(cfg, input_key='${src.result.data}', primary_key=['code'],
                write_mode='incremental_upsert'), ctx, db, 'cc')
            await db.commit()
    await sync('EXT')
    with pytest.raises(ValueError, match='本地'):
        await sync('LOCAL')
    async with factory() as db:
        ext = await db.get(Node, 2)
        assert (ext.parent_id, ext.parent_code, ext.is_active, ext.path) == (3, 'LOCAL', False, '/本地/新名/')
        assert (await db.get(Node, 3)).name == '本地'
        assert await db.scalar(text("SELECT count(*) FROM system_logs WHERE action='cost_center_updated'")) == 3
        await db.execute(text("ALTER TABLE system_logs ADD CONSTRAINT reject_update CHECK (action <> 'cost_center_updated') NOT VALID"))
        await db.commit()
    with pytest.raises(IntegrityError):
        await client.put(base+'2', json={'parent_id':None, 'is_active':True})
    async with engine.begin() as conn:
        assert not await conn.scalar(select(Node.is_active).where(Node.id == 2))
        assert await conn.scalar(select(Node.parent_id).where(Node.id == 2)) == 3
        await conn.execute(text('ALTER TABLE system_logs DROP CONSTRAINT reject_update'))
    assert (await put(2, 200, parent_id=None, is_active=True))['parent_id'] == 1
    cfg.update(storageMode='legacy_v1', mapping=[{'source':k, 'target':k} for k in fields[:3]])
    await configure(*fields)
    assert (await permissions())['EXT'] == {'is_active'}
    async with engine.begin() as conn:
        await conn.execute(Template.__table__.insert().values(id=2, template_code='OTHER', name='dup', nodes_json=nodes))
    assert not (await permissions())['EXT']
    await put(2, 403, is_active=False)


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_cc_ucp_parent_before_writes(entity_api):
    from sqlalchemy import event, select
    from app.data.models import CostCenterNode, RegisteredTable, TableColumn
    from app.ucp.pipeline_engine import PipelineContext, _execute_warehouse_asset_sink_step

    _, engine, factory, _ = entity_api
    table = 'cost_center_tree'
    async with engine.begin() as conn:
        await conn.execute(RegisteredTable.__table__.insert().values(table_name=table, table_label='中心', asset_status='published'))
        for field, role in [('code', 'tree_code'), ('name', 'tree_name'), ('parent_code', 'tree_parent')]:
            await conn.execute(TableColumn.__table__.insert().values(table_name=table, column_code=field,
                column_label=field, source_field_id=field, tree_role=role))
    config = dict(target_asset=table, input_key='${source.result.data}', write_mode='incremental_upsert',
                  primary_key=['code'], field_whitelist=['code', 'name', 'parent_code'],
                  mapping=[{'source': '上级', 'target': 'parent_code'}])
    ctx = PipelineContext('cc', 'cc')
    async def run(rows):
        ctx.set('source', {'result': {'data': rows}})
        async with factory() as db:
            await _execute_warehouse_asset_sink_step(config, ctx, db, 'cc')
            await db.commit()
    await run([{'code': 'B', 'name': '子', '上级': 'A'}, {'code': 'A', 'name': '父'}])
    await run([{'code': 'B', 'name': '同码'}, {'code': 'C', 'name': '其他', '上级': 'A'}])
    statements = []
    def observe(conn, cursor, statement, *args):
        statements.append(statement.strip().split()[0].upper())
    event.listen(engine.sync_engine, 'before_cursor_execute', observe)
    try:
        with pytest.raises(ValueError, match='上级编码'):
            await run([{'code': 'A', 'name': '不能改'}, {'code': 'D', '上级': '不存在'}])
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', observe)
    assert statements and not {'INSERT', 'UPDATE', 'DELETE'}.intersection(statements)
    async with factory() as db:
        nodes = {n.code: n for n in await db.scalars(select(CostCenterNode))}
    assert len(nodes) == 4 and nodes['A'].name == '父' and nodes['B'].name == '同码'
    assert nodes['B'].parent_id == nodes['C'].parent_id == nodes['A'].id
    assert nodes['B'].path == '/父/同码/'


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_cc_comparison_read_only(entity_api):
    from sqlalchemy import event, select, update
    from app.data.models import CostCenterNode as Node, OrgNode
    from app.permissions.scope_filter import _build_org_clause
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag
    from app.trees.service import CC_ROOT_CODE
    from app.users.models import Menu, RoleMenu

    client, engine, factory, actor = entity_api
    client._transport.app.include_router(trees_router.router, prefix='/api/v1')
    path = '/api/v1/trees/cost-center/comparison'
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        for i, code in enumerate(['system.scopes', 'system.users', 'people.cost_center'], 4):
            await conn.execute(Menu.__table__.insert().values(id=i, code=code, label=code))
            await conn.execute(RoleMenu.__table__.insert().values(id=i, role_id=1, menu_id=i, can_view=True))
        for tid in range(20, 30):
            await conn.execute(ScopeTag.__table__.insert().values(id=tid, name=f'private{tid}',
                dimension='org' if tid == 20 else 'cost_center', org_scope_unlimited=tid in (20, 21, 22),
                person_scope_enabled=tid in (22, 29)))
        for tid, nid in [(23, 2), (24, 4), (25, 1), (26, 5), (27, None), (28, 999), (29, 4)]:
            await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=tid, node_id=nid,
                include_descendants=tid == 23, value_text='private' if nid is None else None))
        for uid, tid in [(7, 20), (7, 22), (7, 24), (8, 23), (8, 29)]:
            await conn.execute(UserScopeTag.__table__.insert().values(user_id=uid, tag_id=tid))
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=7, tag_id=21))
    empty = await client.get(path)
    assert empty.status_code == 200 and not empty.json()['nodes']
    async with engine.begin() as conn:
        await conn.execute(OrgNode.__table__.insert().values(id=2, code='private', name='private', level=0, path='/private/'))
        for i, code, name, parent, level, stored in [
            (1, CC_ROOT_CODE, '根', None, 0, '/根/'), (2, 'A', '研%_', 1, 1, '/研%_/'),
            (3, 'A1', '分支', 2, 2, '/错误/分支/'), (4, 'B', '研%_', 1, 1, '/研%_/'),
            (5, 'OFF', '停用', 2, 2, '/研%_/停用/'), (6, 'C', '研12', 1, 1, '/研12/')]:
            await conn.execute(Node.__table__.insert().values(id=i, code=code, name=name, parent_id=parent,
                level=level, is_active=i != 5, path=stored, source_mode='local' if i == 1 else 'external_sync'))
    statements = []
    def observe(conn, cursor, statement, *args):
        statements.append(statement.strip().lower())
    event.listen(engine.sync_engine, 'before_cursor_execute', observe)
    try:
        result = await client.get(path)
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', observe)
    assert statements and all(s.startswith(('select', 'with', 'set', 'show')) for s in statements)
    assert not any(table in s for table in ('scope_tag_filters', 'org_tree', 'emp_realtime_roster') for s in statements)
    assert result.status_code == 200 and result.headers['cache-control'] == 'no-store'
    assert 'private' not in result.text and 'user_id' not in result.text
    data = result.json()
    nodes = {n['code']: n for n in data['nodes']}
    assert nodes[CC_ROOT_CODE]['level'] == 0 and nodes[CC_ROOT_CODE]['source_mode'] == 'local'
    assert nodes[CC_ROOT_CODE]['legacy'] == nodes[CC_ROOT_CODE]['projected'] == []
    assert nodes['A']['level'] == 1 and nodes['A']['ambiguous'] and nodes['B']['ambiguous']
    assert nodes['A1']['source_mode'] == 'external_sync' and nodes['A1']['expected_path'] == '/研%_/分支/'
    assert nodes['A']['legacy'] == ['A', 'B'] and nodes['A']['projected'] == ['A', 'A1']
    tags = {t['id']: t for t in data['tags']}
    assert '20' not in tags and tags['29']['mixed'] and tags['21']['unlimited']
    assert all(tags[str(i)]['invalid'] for i in range(25, 29)) and not tags['25']['projected']
    assert tags['24']['legacy'] == tags['24']['projected'] == ['B']
    assert tags['23']['projected'] == ['A', 'A1'] and data['changed_users'] == 1
    async with factory() as db:
        picks = (await db.scalars(select(ScopeTagSelection).where(ScopeTagSelection.tag_id == 23))).all()
        clause = await _build_org_clause(await db.get(ScopeTag, 23), picks, Node, {'cc_code': 'code'}, db)
        assert sorted(await db.scalars(select(Node.code).where(clause))) == tags['23']['legacy']
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.id == 3).values(path='/研%_/分支/'))
    assert (await client.get(path)).json()['changed_users'] == 1
    async with engine.begin() as conn:
        await conn.execute(UserScopeTag.__table__.insert().values(user_id=8, tag_id=24))
    assert (await client.get(path)).json()['changed_users'] == 0
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.id == 2).values(is_active=False))
    inactive = (await client.get(path)).json()
    child = next(n for n in inactive['nodes'] if n['code'] == 'A1')
    assert child['legacy'] == ['A1'] and not child['projected']
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.id == 3).values(name='改名', parent_id=6, path='/研12/改名/', is_active=False))
    moved = next(n for n in (await client.get(path)).json()['nodes'] if n['code'] == 'A1')
    assert moved['id'] == child['id'] and moved['name'] == '改名' and not moved['active']
    assert moved['parent_id'] == '6' and moved['path'] == moved['expected_path'] == '/研12/改名/'
    assert moved['source_mode'] == child['source_mode']
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.id == 2).values(parent_code='private-missing'))
    orphan = await client.get(path)
    assert orphan.status_code == 409 and orphan.json()['detail']['code'] == 'cc_parent_conflict'
    assert '上级编码' in orphan.text and 'private' not in orphan.text
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.id == 2).values(parent_code='C'))
    assert (await client.get(path)).status_code == 409
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.id == 2).values(parent_code=CC_ROOT_CODE))
    assert (await client.get(path)).status_code == 200
    async with engine.begin() as conn:
        await conn.execute(update(Node).where(Node.id == 1).values(is_active=False))
    conflict = await client.get(path)
    assert conflict.status_code == 409 and '研%_' not in conflict.text
    async with engine.begin() as conn:
        await conn.execute(update(RoleMenu).where(RoleMenu.menu_id == 5).values(can_view=False))
    assert (await client.get(path)).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(RoleMenu).where(RoleMenu.menu_id == 5).values(can_view=True))
        await conn.execute(ScopeTagSelection.__table__.insert().values(tag_id=21, node_id=2))
    assert (await client.get(path)).status_code == 403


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
    external_id = result.json()['id']
    async with engine.begin() as conn:
        await conn.execute(update(CostCenterNode).where(CostCenterNode.id == external_id).values(source_mode='external_sync'))
    limited = (await client.get(path)).json()
    assert not limited['local_maintenance'] and not limited.get('can_create_local')
    assert (await client.post(path, json={**child, 'code':'LIMITED'})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(update(ScopeTag).where(ScopeTag.id == 15).values(org_scope_unlimited=True))
    assert not (await client.get(path)).json()['can_create_local']
    assert (await client.post(path, json={'name':'冲突', 'code':'CONFLICT'})).status_code == 403
    async with engine.begin() as conn:
        await conn.execute(text('CREATE TABLE ucp_pipeline_template AS SELECT * FROM public.ucp_pipeline_template WITH NO DATA'))
        await conn.execute(ScopeTagSelection.__table__.delete().where(ScopeTagSelection.id == 16))
        await conn.execute(update(RoleMenu).where(RoleMenu.id == 4).values(can_update=True, can_delete=True))
    mixed = (await client.get(path)).json()
    assert not mixed['local_maintenance']
    top = await client.post(path, json={'name': '本地一级', 'code': 'MIXED'})
    assert top.status_code == 201 and top.json()['parent_id'] == root_id
    assert mixed['can_create_local']
    assert (await client.post(path, json={**payload, 'code': 'CHILD'})).status_code == 409
    assert (await client.post(path, json={**payload, 'source_mode': 'external_sync'})).status_code == 422
    for node_id in (external_id, top.json()['id']):
        url = f'/api/v1/trees/cost-center/{node_id}'
        assert (await client.put(url, json={'name': '改名'})).status_code == (403 if node_id == external_id else 200)
        assert (await client.delete(url)).status_code == 403
    for pid, code in [(external_id, 'UNDER_EXT'), (parent['id'], 'UNDER_LOCAL')]:
        created = await client.post(path, json={'name': code, 'code': code, 'parent_id': pid})
        assert created.status_code == 201 and created.json()['parent_id'] == pid
        async with factory() as db:
            stored = await db.get(CostCenterNode, created.json()['id'])
            owner = await db.get(CostCenterNode, pid)
            assert stored.source_mode == 'local' and stored.path == owner.path + code + '/'
            assert not owner.is_leaf and owner.source_mode == ('external_sync' if pid == external_id else 'local')
            assert owner.code == ('CHILD' if pid == external_id else 'LOCAL')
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
    assert not (await client.get(path)).json()['can_create_local']
    waiting.clear()
    async with factory() as holder:
        await lock_cost_center_tree(holder)
        event.listen(engine.sync_engine, 'before_cursor_execute', observe)
        try:
            task = asyncio.create_task(client.put(f"/api/v1/trees/cost-center/{parent['id']}", json={'name':'过期'}))
            await asyncio.wait_for(waiting.wait(), 10)
            await holder.execute(update(RoleMenu).where(RoleMenu.id == 4).values(can_update=False))
            await holder.commit()
            assert (await task).status_code == 403
        finally:
            event.remove(engine.sync_engine, 'before_cursor_execute', observe)
    assert not (await client.get(path)).json()['tree'][0]['children'][0]['editable_fields']
    async with engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM system_logs WHERE action='cost_center_updated'")) == 1
        assert await conn.scalar(text('SELECT count(*) FROM cost_center_tree')) == 6
        assert await conn.scalar(text("SELECT count(*) FROM system_logs WHERE action='cost_center_created'")) == 5


def _cc_node(id_, code, name, parent_id, level, is_active, path=None, synced_at=None, is_leaf=True):
    return SimpleNamespace(
        id=id_, code=code, name=name, parent_id=parent_id,
        level=level, is_leaf=is_leaf, is_active=is_active,
        path=path, source_mode='local', parent_code=None,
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
    assert out.model_dump() == {'tree': [], 'warnings': [], 'local_maintenance': False, 'can_create_local': False}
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
@pytest.mark.parametrize('defect', ['unknown_source', 'parent_conflict', 'inactive'])
async def test_mixed_create_rejects_unsafe_parent(defect):
    parent = _cc_node(1, 'EXT', '外部', 100, 1, defect != 'inactive', path='/外部/')
    parent.source_mode = 'unknown' if defect == 'unknown_source' else 'external_sync'
    parent.parent_code = 'MISSING' if defect == 'parent_conflict' else None
    db = WriteSession([_fixed_root(), parent])
    if defect != 'inactive':
        assert not (await trees_router.get_cc_directory(True, ACTOR, db)).can_create_local
    with pytest.raises(HTTPException) as exc:
        await trees_router.create_cc_directory(trees_router.CostCenterCreate(name='子', code='C', parent_id=1), _=ACTOR, db=db)
    assert exc.value.status_code == (403 if defect == 'unknown_source' else 409)
    assert db.rolled_back and not db.added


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
        self.added = []
        if self.rows and all(row.code != 'root costcenter' for row in self.rows):
            for row in self.rows:
                if row.parent_id is None:
                    row.parent_id = 100
            self.rows.append(_cc_node(100, 'root costcenter', '中心', None, 0, True, path='/中心/'))

    def add(self, row):
        self.added.append(row)

    async def execute(self, statement, params=None):
        if 'role_menus' in str(statement):
            return FakeResult([(1,)])
        return await super().execute(statement, params)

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
    assert (out.name, out.parent_id, out.level, out.code) == ("改名", 100, 1, "C")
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
