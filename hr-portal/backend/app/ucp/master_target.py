from fastapi import HTTPException
from sqlalchemy import UniqueConstraint, select

from app.core.deps import user_has_op
from app.data.models import FormFieldBinding
from app.datasources.policy import require_snapshot_evidence, snapshot_scope, validate_batch
from app.master_data import records
from app.master_data.access import ENTITY_MENU
from app.master_data.models import EntityDefinition, EntitySource
from app.ucp.models import UcpCredential, UcpResource, UcpResourceDataObject, UcpSystem
from app.users.models import User


SINK = 'MASTER_DATA_SINK'
FORM = 'people_roster'
MODES = ['incremental_upsert', 'current_snapshot']
DENIED = '来源、目标或字段未获授权，请核对接入配置'


def binding_key(resource, obj, credential):
    from app.ucp.pipeline_template import report_snapshot_scope
    return snapshot_scope(['ucp', FORM, report_snapshot_scope(resource, obj), obj.field_mapping,
                           obj.schema_version, credential.secrets_encrypted])


async def target_for(db, user, resource_id, object_id, *, lock=False, discovery=False):
    if not user or not user.is_active or not await user_has_op(user, db, ENTITY_MENU, 'U'):
        raise HTTPException(403, DENIED)
    person = await db.scalar(select(EntityDefinition).where(EntityDefinition.entity_code == 'person'))
    if not person:
        return None
    await records.require_record_acl(db, user, person.id)
    entity, fields = await records.published_entity(db, person.id, lock=lock)
    query = (select(UcpResource, UcpResourceDataObject, UcpCredential)
             .join(UcpResourceDataObject, UcpResourceDataObject.resource_id == UcpResource.id)
             .join(UcpCredential, UcpCredential.id == UcpResource.credential_id)
             .join(UcpSystem, UcpSystem.id == UcpResource.system_id)
             .where(UcpResource.id == resource_id, UcpResourceDataObject.id == object_id,
                    UcpResource.status == 1, UcpResourceDataObject.is_active == 1,
                    UcpSystem.is_active == 1, UcpSystem.is_catalog_test_instance == 0,
                    UcpCredential.is_active == 1, UcpResource.adapter_code == 'BEISEN_REPORT_PULL_ADAPTER'))
    row = (await db.execute((query.with_for_update(read=True) if lock else query)
                            .execution_options(populate_existing=True))).one_or_none()
    if not row:
        raise HTTPException(403, DENIED)
    resource, obj, credential = row
    binding = binding_key(resource, obj, credential)
    grants = select(EntitySource).where(EntitySource.entity_id == person.id, EntitySource.is_active.is_(True))
    sources = (await db.scalars((grants.with_for_update() if lock else grants)
                                .execution_options(populate_existing=True))).all()
    source = next((s for s in sources if s.adapter_code == 'ucp' and s.source_system == binding), None)
    if not (obj.object_config or {}).get('report_id') or (not discovery and not source):
        raise HTTPException(403, DENIED)
    if discovery and (person.owner_user_id != user.id or credential.system_id != resource.system_id
                      or not await user_has_op(user, db, 'ucp.resources', 'V')
                      or not await user_has_op(user, db, 'warehouse.standard_fields.catalog', 'V')
                      or not await user_has_op(user, db, 'ucp.pipelines', 'V')):
        raise HTTPException(403, DENIED)
    contested = {str(i) for s in sources if s != source for i in s.field_ids}
    bindings = select(FormFieldBinding.standard_field_id).where(FormFieldBinding.form_key == FORM)
    bound = set(await db.scalars(bindings.with_for_update(read=True) if lock else bindings))
    if not bound:
        return None
    rules = obj.field_mapping.get('rules') if isinstance(obj.field_mapping, dict) else None
    if discovery and (not rules or not source):
        rules = []
    if not isinstance(rules, list) or (not discovery and not rules):
        raise HTTPException(409, '来源字段映射未核准')
    approved = {}
    for rule in rules:
        if (not isinstance(rule, dict) or set(rule) != {'source', 'target'} or
                any(not isinstance(v, str) or not v.strip() for v in rule.values()) or
                rule['target'] in approved or rule['source'] in approved.values()):
            raise HTTPException(409, '来源字段映射无效')
        approved[rule['target']] = rule['source']
    if not discovery and 'source_record_id' not in approved:
        raise HTTPException(409, '缺少来源记录标识')
    visible = await records.visible_fields(db, user, fields)
    key = next((f for f in fields if f.field_code == 'employee_no' and f.data_type == 'string'), None)
    table = await records.physical_table(db, entity.id)
    if not key or not any(isinstance(c, UniqueConstraint) and list(c.columns.keys()) == [records.column_name(key.id)]
                          for c in table.constraints):
        raise HTTPException(409, '未登记唯一人员工号')
    options = []
    for f in fields:
        fid = str(f.id)
        required = f == key or (f.data_type != 'relation' and not table.c[records.column_name(f.id)].nullable)
        if (not source or f not in visible or f.id not in bound or fid not in source.field_ids or fid in contested
                or f.field_code not in approved or f.field_code == 'source_record_id'
                or f.data_type not in {'string', 'number', 'date', 'bool', 'enum', 'relation'}):
            if not required:
                continue
            if not discovery or f not in visible or f.id not in bound:
                raise HTTPException(403, DENIED)
            raw = ''
        else:
            raw = approved[f.field_code]
        options.append(dict(id=f.id, code=f.field_code, name=f.display_name, data_type=f.data_type,
                            source_field=raw, required=required))
    target = dict(entity_id=entity.id, form_key=FORM, revision=entity.revision, fields=options,
                  key_field_id=key.id, modes=MODES)
    result = (target, source, resource, approved.get('source_record_id'))
    return (*result, obj, credential, bound) if discovery else result


async def validate_target(db, nodes, edges, user, *, lock=False, draft=False, detail=False, prior=None):
    if not any(n['type'] == SINK for n in nodes):
        return
    by_type = {n['type']: n for n in nodes}
    if len(nodes) != 3 or set(by_type) != {'START_TRIGGER', 'CONNECTOR', SINK}:
        raise HTTPException(422, '人员目标只允许起点、直连来源和单一接入目标')
    start, pull, sink = (by_type[t] for t in ('START_TRIGGER', 'CONNECTOR', SINK))
    if (len(edges) != 2 or any(e.get('condition') for e in edges)
            or {(e['from'], e['to']) for e in edges} != {(start['id'], pull['id']), (pull['id'], sink['id'])}
            or any(n['id'] in {'execution', 'event', 'trigger'} or '.' in n['id'] for n in nodes)):
        raise HTTPException(422, '请将人员目标直接连接到核准来源')
    cfg, dest = pull['config'], sink['config']
    if (set(cfg) - {'system_id', 'resource_id', 'data_object_id', 'system_name', 'resource_name',
                    'resource_code', 'adapter_code', 'params', 'business_alias', '_snapshot_scope'}
            or cfg.get('params') or any(type(cfg.get(k)) is not int for k in ('system_id', 'resource_id', 'data_object_id'))
            or set(dest) - {'business_alias', 'match_state'} != {'input_key', 'entity_id', 'form_key', 'revision', 'write_mode', 'field_map'}
            or dest['input_key'] != f"${{{pull['id']}.result.data}}" or dest['write_mode'] not in MODES
            or type(dest['entity_id']) is not int or type(dest['revision']) is not int):
        raise HTTPException(422, '人员来源、目标或同步配置无效')
    if 'match_state' in dest:
        from app.ucp.master_match import preview
        result = await target_for(db, user, cfg['resource_id'], cfg['data_object_id'], lock=lock, discovery=True)
        if (not result or cfg['system_id'] != result[2].system_id or dest['form_key'] != FORM
                or cfg.get('adapter_code', result[2].adapter_code) != result[2].adapter_code):
            raise HTTPException(409, '来源或人员目标已变化')
        matched = await preview(db, user, cfg['resource_id'], cfg['data_object_id'], dest['entity_id'],
                                dest['revision'], dest['match_state'], result=result, verify=True, detail=detail)
        if detail:
            return
        if dest['field_map'] != matched['field_map']:
            raise HTTPException(403, DENIED)
        if draft:
            return
        if not matched['ready']:
            raise HTTPException(409, matched['reason'])
        result = result[:4]
    else:
        if draft and prior is not None:
            old = {n['type']: n['config'] for n in prior}
            if (SINK not in old or 'match_state' in old[SINK] or any(
                    cfg[k] != old.get('CONNECTOR', {}).get(k) for k in ('system_id', 'resource_id', 'data_object_id'))):
                raise HTTPException(422, '请先匹配来源字段')
        result = await target_for(db, user, cfg['resource_id'], cfg['data_object_id'], lock=lock)
    if not result:
        raise HTTPException(409, '人员目标已失效')
    target, source, resource, identity = result
    if (cfg['system_id'] != resource.system_id or cfg.get('adapter_code', resource.adapter_code) != resource.adapter_code
            or any(dest[k] != target[k] for k in ('entity_id', 'form_key', 'revision'))):
        raise HTTPException(409, '接入目标或来源已变化，请重新选择')
    mapping = dest['field_map']
    allowed = {str(f['id']): f['source_field'] for f in target['fields']}
    if (not isinstance(mapping, dict) or any(k not in allowed or allowed[k] != v for k, v in mapping.items())
            or any(f['required'] and str(f['id']) not in mapping for f in target['fields'])):
        raise HTTPException(403, DENIED)
    return source, identity, target['key_field_id']


async def write_target(db, template, actor_id, rows, evidence, binding, pipeline_code, version, run_id):
    from app.system.models import SystemLog
    from app.ucp.models import UcpPipelineTemplate
    async with db.begin_nested():
        current = await db.scalar(select(UcpPipelineTemplate).where(
            UcpPipelineTemplate.template_code == pipeline_code).with_for_update(read=True)
            .execution_options(populate_existing=True))
        if not current or current.version != version or (current.nodes_json, current.edges_json) != template:
            raise HTTPException(409, '流程已变更，请重新执行')
        actor = await db.get(User, actor_id, populate_existing=True)
        if not actor or not actor.is_active or not await user_has_op(actor, db, 'ucp.pipelines', 'U'):
            raise HTTPException(403, DENIED)
        nodes, edges = template
        source, identity, key_id = await validate_target(db, nodes, edges, actor, lock=True)
        if source.source_system != binding:
            raise HTTPException(409, DENIED)
        config = next(n['config'] for n in nodes if n['type'] == SINK)
        mode, mapping = config['write_mode'], config['field_map']
        require_snapshot_evidence(mode, rows, evidence)
        validate_batch(rows, [mapping[str(key_id)]], mode)
        for check in config.get('match_state', {}).get('data', {}).get('checks', []):
            from app.master_data import relations
            from app.data.models import StandardField
            link = await db.get(StandardField, check['link_id'])
            _, code, name, scope, _ = await relations.target_columns(db, actor, link)
            pairs = [(r.get(check['code']), r[check['name']]) for r in rows if check['name'] in r]
            if any(not isinstance(k, str) or not isinstance(v, str) for k, v in pairs):
                raise HTTPException(422, '组织名称缺少有效的对照编码或名称')
            names = dict((await db.execute(select(code, name).where(scope, code.in_({k for k, _ in pairs}))
                                           .with_for_update(read=True))).all())
            if any(names.get(k) != v for k, v in pairs):
                raise HTTPException(422, '组织编码与名称对照不一致')
        batch = [(r.get(identity), {k: r[v] for k, v in mapping.items() if v in r}) for r in rows]
        ids = await records.receive_ucp_batch(db, source, batch, user=actor, field_ids=set(mapping))
        db.add(SystemLog(category='master_data', action='ucp_batch_received', status='success', user_id=actor.id,
                         metadata_json={'pipeline_run_id': run_id, 'source_id': source.id, 'entity_id': source.entity_id,
                                        'template_version': version, 'row_count': len(ids)}))
        return dict(status='success', row_count=len(ids), success_count=len(ids), failed_count=0, data=[])
