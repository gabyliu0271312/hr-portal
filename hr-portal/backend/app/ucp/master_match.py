from collections import defaultdict
from datetime import UTC, datetime
import hmac
import unicodedata

from fastapi import HTTPException
from sqlalchemy import select

from app.core.config import settings
from app.core.deps import user_has_op
from app.data.models import StandardField
from app.datasources.policy import snapshot_scope
from app.master_data import records, relations
from app.master_data.models import EntityDefinition
from app.ucp import field_catalog_service
from app.ucp.master_target import DENIED, FORM, binding_key, target_for


CHANGED = '来源、目标或匹配依据已变化，请重新匹配'


def _sign(data):
    return hmac.digest(settings.JWT_SECRET.encode(), ('master-match:' + snapshot_scope(data)).encode(), 'sha256').hex()


def _verify(state):
    if not isinstance(state, dict) or set(state) != {'data', 'proof'} or not isinstance(state['data'], dict):
        raise HTTPException(422, '缺少有效的匹配依据')
    if not hmac.compare_digest(_sign(state['data']).encode(), str(state['proof']).encode()):
        raise HTTPException(403, DENIED)
    return state['data']


def _norm(value):
    return ' '.join(unicodedata.normalize('NFC', ''.join(
        chr(ord(c) - 65248) if '！' <= c <= '～' else c for c in value or '')).split())


async def available_entities(db, user):
    entities = {e.id: e for e in await db.scalars(select(EntityDefinition).where(
        EntityDefinition.owner_user_id == user.id, EntityDefinition.is_active.is_(True)))}
    org = next((e for e in entities.values() if e.entity_code == 'org_unit'), None)
    if org and (not await user_has_op(user, db, 'people.organization', 'V')
                or not await records.has_record_acl(db, user, org.id)):
        entities.pop(org.id)
    return entities


async def _directory(db, user, target, bound):
    entities = await available_entities(db, user)
    fields = list(await db.scalars(select(StandardField).order_by(StandardField.id).execution_options(populate_existing=True)))
    allowed = await records.visible_fields(db, user, [f for f in fields if f.is_active and f.entity_id in entities])
    ids = {f.id for f in allowed}
    directory = {}
    for f in allowed:
        if f.relation and (f.target_entity_id not in entities or not {f.match_field_id, f.display_field_id} <= ids):
            continue
        entity = entities[f.entity_id]
        if f.entity_id != target['entity_id']:
            role = '对照校验' if f.field_code == 'org_unit_name' and entity.entity_code == 'org_unit' else '派生只读'
        elif f.id == target['key_field_id']:
            role = '业务主键'
        else:
            role = '关系字段' if f.relation else '自有属性'
        directory[f.id] = dict(id=f.id, code=f.field_code, name=f.display_name, data_type=f.data_type,
                               definition=f.business_definition, entity=entity.name, role=role, applied=f.id in bound)
    return Directory(fields, directory, entities, target)


class Directory:
    def __init__(self, fields, catalog, entities, target):
        self.catalog = catalog
        self.fields = {f.id: f for f in fields}
        self.entities = entities
        self.names = defaultdict(set)
        self.codes = {}
        self.links = defaultdict(list)
        self.approved = {f['id']: f for f in target['fields'] if f['source_field']}
        self.required = {f['id'] for f in target['fields'] if f['required']}
        for f in fields:
            self.names[_norm(f.display_name)].add(f.id)
            self.codes[f.field_code] = f.id
            if f.id in catalog and f.relation and f.entity_id == target['entity_id']:
                self.links[f.match_field_id].append(f.id)

    def signature(self, fid):
        f = self.fields[fid]
        return snapshot_scope([f.id, f.entity_id, f.field_code, f.display_name, f.business_definition,
                               f.data_type, f.value_domain, f.relation, self.entities[f.entity_id].entity_code])

    def compatible(self, src, fid):
        f = self.fields[fid]
        if src.get('entity_code') and src['entity_code'] != self.entities[f.entity_id].entity_code:
            return False
        if src.get('role') and src['role'] not in (f.field_code, f.display_name, self.catalog[fid]['role']):
            return False
        if f.data_type == 'enum':
            return src.get('value_domain') is not None and src['value_domain'] == f.value_domain
        return src['data_type'] == ('string' if f.relation else f.data_type)

    def suggested_ids(self, src):
        name = _norm(src['name'])
        names = self.names.get(name, set())
        codes = {self.codes[k] for k in (src.get('field_code'), src['code']) if k in self.codes}
        alias = {'部门编码': 'org_unit_code', '部门名称': 'org_unit_name'}.get(name)
        hints = {self.codes[alias]} if alias in self.codes else set()
        return names | codes | hints

    def suggest(self, src):
        name = _norm(src['name'])
        names = self.names.get(name, set())
        matches = self.suggested_ids(src)
        if src.get('is_sensitive') or any(i not in self.catalog and self.fields[i].entity_id is not None
                                          and self.fields[i].is_active for i in matches):
            return None
        candidates = sorted(matches & self.catalog.keys())
        if not matches:
            return None, [], 'missing', '没有对应的标准定义，待创建或手动选择'
        if len(names) > 1 or len(matches) > 1:
            return None, candidates, 'pending', '同名多义或名称与编码冲突，请确认'
        if not candidates:
            return None, [], 'pending', '归属或定义待核实，不可直接创建'
        fid = candidates[0]
        f = self.fields[fid]
        if self.links.get(fid) and self.catalog[fid]['role'] == '派生只读':
            candidates += self.links[fid]
            links = [i for i in self.links[fid] if self.approved.get(i, {}).get('source_field') == src['code']]
            if names and len(links) == 1 and self.compatible(src, links[0]) and not src.get('description'):
                return links[0], candidates, 'auto', '权威编码与核准的关系角色一致'
            return None, candidates, 'pending', '可按权威编码建立关系，请确认关系角色'
        if not names or not any('一' <= c <= '鿿' for c in name):
            return None, candidates, 'pending', '仅编码或别名相符，请确认业务含义'
        if src.get('description') and _norm(src['description']) not in (name, _norm(f.business_definition)):
            return None, candidates, 'pending', '业务定义不同，请确认'
        if not self.compatible(src, fid):
            return None, candidates, 'pending', '类型、归属、关系角色或值域不一致，需核实转换'
        return fid, candidates, 'auto', '中文名称唯一，归属与类型兼容'


def _resolve(directory, sources, previous, actor, decision, legacy):
    rows, entries, mapping = [], {}, {}
    now = datetime.now(UTC).isoformat()
    present = {s['source_id'] for s in sources}
    stale = {i: e for i, e in previous.items() if i not in present and e['target_id']}
    reserved = {e['target_id'] for e in stale.values()}
    removed_names = {e['source']['name'] for e in stale.values()}
    if decision and (set(decision) - {'action', 'source_id', 'target_id'} or not isinstance(decision.get('source_id'), str)
                     or decision.get('action') not in ('skip', 'reset', 'confirm', 'include', 'exclude')):
        raise HTTPException(422, '请核对字段操作')
    handled = False
    for src in sources + [e['source'] for e in stale.values()]:
        sid = src['source_id']
        old = previous.get(sid)
        suggestion = directory.suggest(src)
        if suggestion is None:
            if old and old['target_id']:
                raise HTTPException(403, DENIED)
            continue
        fid, candidates, status, reason = suggestion
        action = decision['action'] if decision and decision['source_id'] == sid else None
        handled |= bool(action)
        if sid in stale:
            if action in ('skip', 'reset'):
                continue
            fid, status, reason = None, 'invalid', '来源字段已删除或更换标识，请核实后移除'
        elif action == 'skip' or (old and old['status'] == 'skipped' and not action and old['source'] == src):
            fid, status, reason = None, 'skipped', '暂不接入，保留已有值'
        elif action == 'confirm':
            fid = decision.get('target_id')
            if type(fid) is not int or fid not in directory.catalog:
                raise HTTPException(403, DENIED)
            if not directory.compatible(src, fid):
                raise HTTPException(422, '类型、归属或值域不兼容，不可直接确认')
            status, reason = 'confirmed', '人工确认业务含义'
        elif old and old['target_id'] and action != 'reset':
            prior = old['target_id']
            if (old['source'] != src or prior not in directory.catalog or old['signature'] != directory.signature(prior)
                    or old['status'] == 'invalid' or (old['status'] == 'auto' and prior != fid)):
                fid, status, reason = None, 'invalid', '来源或标准定义已变化，请重新确认'
            else:
                fid, status, reason = prior, old['status'], old['reason']
        elif fid in reserved or src['name'] in removed_names:
            fid, status, reason = None, 'pending', '疑似更换来源标识，请重新确认'
        approved = directory.approved.get(fid)
        required = fid in directory.required
        writable = bool(approved and approved['source_field'] == src['code'])
        included = writable and (legacy is None or legacy.get(str(fid)) == src['code'])
        if old and action not in ('confirm', 'reset'):
            included = writable and (required or old['included'])
        if action in ('include', 'exclude'):
            if not writable or (required and action == 'exclude'):
                raise HTTPException(403, DENIED)
            included = action == 'include'
        if included:
            if str(fid) in mapping:
                raise HTTPException(409, '同一字段不能重复纳入同步')
            mapping[str(fid)] = src['code']
        if status == 'invalid':
            entry = {**old, 'status': status, 'included': False}
        else:
            entry = dict(source=src, target_id=fid, signature=directory.signature(fid) if fid else None,
                         entity_id=directory.fields[fid].entity_id if fid else None, included=included,
                         status=status, reason=reason)
            if fid:
                keep = old and old['target_id'] == fid and action not in ('confirm', 'reset')
                entry.update(confirmed_by=old['confirmed_by'] if keep else actor,
                             confirmed_at=old['confirmed_at'] if keep else now)
        entries[sid] = entry
        if fid and not writable:
            field = directory.catalog[fid]
            if field['role'] in ('派生只读', '对照校验'):
                reason += '；仅供引用或校验'
            else:
                reason += '；来源未获该字段维护权' if field['applied'] else '；未应用到目标表单'
        rows.append(dict(source_id=sid, code=src.get('field_code') or src['code'], name=src['name'],
                         data_type=src['data_type'], target_id=fid, status=status, reason=reason, writable=writable,
                         included=included, required=required, candidate_ids=candidates))
    if decision and not handled:
        raise HTTPException(403, DENIED)
    return rows, entries, mapping


def creation_origin(scope, source_id):
    return snapshot_scope(['ucp', scope['system_id'], scope['resource_id'], scope['data_object_id'], source_id])


async def _created_candidates(db, scope, directory, rows, entries):
    from app.system.models import SystemLog
    missing = {creation_origin(scope, r['source_id']): r for r in rows if r['status'] == 'missing'}
    if not missing:
        return
    created = await db.execute(select(SystemLog.input_hash, SystemLog.metadata_json).where(
        SystemLog.category == 'scope_governance', SystemLog.action == 'standard_field_created',
        SystemLog.input_hash.in_(missing)))
    for origin, metadata in created:
        row = missing[origin]
        fid = metadata['field_id']
        reason = '已有创建记录，请核对标准定义，不能重复创建'
        row.update(status='pending', reason=reason, candidate_ids=[fid] if fid in directory.catalog else [])
        entries[row['source_id']].update(status='pending', reason=reason)


async def preview(db, user, resource_id, data_object_id, entity_id, revision, match_state=None,
                  legacy_map=None, decision=None, *, result=None, verify=False, detail=False):
    from app.ucp.pipeline_template import report_snapshot_scope
    result = result or await target_for(db, user, resource_id, data_object_id, discovery=True)
    if not result or (entity_id, revision) != (result[0]['entity_id'], result[0]['revision']):
        raise HTTPException(409, CHANGED)
    target, grant, resource, identity, obj, credential, bound = result
    scope = dict(system_id=resource.system_id, resource_id=resource.id, data_object_id=obj.id,
                 entity_id=entity_id, form_key=FORM, schema_version=obj.schema_version,
                 fingerprint=_sign([report_snapshot_scope(resource, obj), credential.secrets_encrypted, obj.object_code]))
    last = _verify(match_state) if match_state is not None else {}
    if legacy_map is not None and (last or any(legacy_map.get(str(f['id'])) != f['source_field']
            for f in target['fields'] if f['required']) or not legacy_map.items() <= {
                str(f['id']): f['source_field'] for f in target['fields']}.items()):
        raise HTTPException(403, DENIED)
    if last and last['scope'] != scope:
        raise HTTPException(409, CHANGED)
    if decision is not None and not decision:
        raise HTTPException(422, '请核对字段操作')
    if decision and (not last or not (await user_has_op(user, db, 'ucp.pipelines', 'U')
                                     or await user_has_op(user, db, 'ucp.pipelines', 'C'))):
        raise HTTPException(403, DENIED)
    directory = await _directory(db, user, target, bound)
    previous = last.get('entries', {})
    if detail:
        if (not last or any((e['target_id'] and e['target_id'] not in directory.catalog)
                            or directory.suggest(e['source']) is None
                            or (e['included'] and directory.approved.get(e['target_id'], {}).get('source_field') != e['source']['code'])
                            for e in previous.values())):
            raise HTTPException(403, DENIED)
        return
    if decision:
        fields = [e.get('observed', e['source']) for e in previous.values() if not e.get('removed')]
        if last.get('identity'):
            fields.append(last['identity'])
    else:
        fields = await field_catalog_service.master_report_fields(db, resource, obj, credential)
    if len({f['source_id'] for f in fields}) != len(fields) or len({f['code'] for f in fields}) != len(fields):
        raise HTTPException(409, '来源字段标识重复')
    record = next((f for f in fields if f['code'] == identity and not f.get('is_sensitive')), None)
    inputs = [f for f in fields if f['code'] != identity]
    if not inputs:
        if verify:
            raise HTTPException(409, '来源字段目录为空，无法匹配')
        return dict(rows=[], catalog=[], match_state={}, field_map={}, ready=False, reason='来源字段目录为空，无法匹配')
    rows, entries, mapping = _resolve(directory, inputs, previous, user.id, decision, legacy_map)
    await _created_candidates(db, scope, directory, rows, entries)
    present = {f['source_id'] for f in inputs}
    for src in inputs:
        entry = entries.get(src['source_id'])
        if entry and entry['status'] == 'invalid':
            entry.pop('removed', None)
            entry['observed'] = src
    for sid in entries.keys() - present:
        entries[sid]['removed'] = True
    reason = ''
    if not rows:
        raise HTTPException(403, DENIED)
    if not grant or not record:
        reason = '来源或记录标识尚未核准，仅保存配置，不能执行'
    elif not directory.required <= {int(i) for i in mapping}:
        reason = '缺少工号或必需字段的有效授权映射，不能执行'
    elif any(r['status'] == 'invalid' for r in rows):
        reason = '存在失效确认，请核实后再执行'
    checks = []
    for fid in mapping:
        link = directory.fields[int(fid)]
        if not link.relation or directory.entities[link.target_entity_id].entity_code != 'org_unit':
            continue
        await relations.target_columns(db, user, link)
        for src in inputs:
            if link.display_field_id in directory.suggested_ids(src):
                entry = entries.get(src['source_id'])
                if not entry or entry['target_id'] != link.display_field_id or entry['status'] not in ('confirmed', 'auto'):
                    reason = '所属组织名称需要对照校验，请先确认'
                else:
                    checks.append(dict(link_id=link.id, code=mapping[fid], name=src['code']))
    data = dict(scope=scope, entries=entries, identity=record, binding=_sign(binding_key(resource, obj, credential)))
    if checks:
        data['checks'] = checks
    if verify and last != data:
        raise HTTPException(409, CHANGED)
    return dict(rows=rows, catalog=list(directory.catalog.values()), match_state=dict(data=data, proof=_sign(data)),
                field_map=mapping, ready=not reason, reason=reason)
