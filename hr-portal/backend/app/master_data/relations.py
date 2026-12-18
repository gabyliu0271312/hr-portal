from fastapi import HTTPException
from sqlalchemy import BigInteger, Integer, column, select, table, text

from app.core.deps import user_has_op
from app.data.ddl import quote_ident
from app.data.employee_roster_contract import EMPLOYEE_ROSTER_TABLE
from app.data.models import OrgNode, StandardField, StandardFieldBinding, TableColumn
from app.master_data import records
from app.master_data.models import EntityDefinition, EntitySource
from app.system.models import SystemLog
from app.warehouse.service.standard_fields import _error


TARGET_KEYS = {'org_unit': ('org_unit_code', 'org_unit_name'), 'person': ('employee_no', 'full_name')}


async def validate_path(db, owner, target, link):
    if (not owner or not target or not target.is_active or owner.entity_code not in TARGET_KEYS
            or target.entity_code not in TARGET_KEYS or (owner.entity_code == 'org_unit' and target.entity_code != 'person')
            or (owner.entity_code == 'person' and link.multiple)):
        _error(422, 'relation_path_invalid', '不支持该关联路径或基数')
    fields = (await db.scalars(select(StandardField).where(StandardField.entity_id == target.id,
        StandardField.id.in_([link.match_field_id, link.display_field_id]), StandardField.is_active.is_(True),
        StandardField.data_type == 'string'))).all()
    codes = {f.id:f.field_code for f in fields}
    if (codes.get(link.match_field_id), codes.get(link.display_field_id)) != TARGET_KEYS[target.entity_code]:
        _error(422, 'relation_identity_invalid', '请使用目标实体的唯一编码和对应名称字段')


def edge_table(field):
    return table(f'master_records_rel_{field.id}', column('owner_id', BigInteger),
                 column('target_id', BigInteger), column('position', Integer))


def storage(entity):
    return quote_ident('org_tree' if entity.entity_code == 'org_unit' else records.table_name(entity.id), kind='table')


async def publish_link(db, owner, field):
    target = owner
    if owner.id != field.target_entity_id:
        target, _ = await records.published_entity(db, field.target_entity_id)
    await validate_path(db, owner, target, field)
    name = quote_ident(edge_table(field).name, kind='table')
    constraint = 'position >= 0' if field.multiple else 'position = 0'
    await db.execute(text(f'CREATE TABLE {name} ('
        f'owner_id BIGINT NOT NULL REFERENCES {storage(owner)}(id) ON DELETE RESTRICT, '
        f'target_id BIGINT NOT NULL REFERENCES {storage(target)}(id) ON DELETE RESTRICT, '
        f'position INTEGER NOT NULL CHECK ({constraint}), '
        'PRIMARY KEY(owner_id,target_id), UNIQUE(owner_id,position))'))


async def accessible(db, user, entity_id):
    await records.require_record_acl(db, user, entity_id)
    entity, fields = await records.published_entity(db, entity_id)
    if entity.entity_code == 'org_unit' and not await user_has_op(user, db, 'people.organization', 'V'):
        _error(403, 'organization_denied', '无组织访问权限')
    return entity, await records.visible_fields(db, user, fields)


async def target_columns(db, user, link):
    target, fields = await accessible(db, user, link.target_entity_id)
    if not {link.match_field_id, link.display_field_id} <= {f.id for f in fields}:
        _error(403, 'relation_field_denied', '无关联目标字段权限')
    if target.entity_code == 'org_unit':
        return OrgNode.__table__.c.id, OrgNode.code, OrgNode.name, (OrgNode.is_active.is_(True) & (OrgNode.code != 'RootOrg')), fields
    source = await records.physical_table(db, target.id)
    scope = await records.person_predicate(db, user, target.id, source.c.id)
    return source.c.id, source.c[records.column_name(link.match_field_id)], source.c[records.column_name(link.display_field_id)], scope, fields


def keys_for(field, value):
    keys = value if isinstance(value, list) else ([] if value is None else [value])
    if (not field.multiple and len(keys) > 1) or any(type(k) is not str or not k.strip() for k in keys):
        _error(422, 'relation_value_invalid', '关联编码或单选数量不合法')
    return list(dict.fromkeys(k.strip() for k in keys))


async def resolve(db, user, field, values):
    groups = [keys_for(field, value) for value in values]
    keys = {key for group in groups for key in group}
    identity, match, _, scope, _ = await target_columns(db, user, field)
    pairs = (await db.execute(select(match, identity).where(scope, match.in_(keys)).with_for_update(read=True))).all()
    found = dict(pairs)
    if set(found) != keys or len(pairs) != len(keys):
        _error(422, 'relation_target_unavailable', '关联目标不存在、不唯一或不可用')
    return [[found[key] for key in group] for group in groups]


async def save_edges(db, field, rows):
    edges = [dict(owner_id=owner, target_id=target, position=index)
             for owner, targets in rows for index, target in enumerate(targets)]
    if edges:
        await db.execute(edge_table(field).insert(), edges)


async def replace(db, context, user, record_id, field_id, value, *, expected_ids):
    async with db.begin_nested():
        owner, fields, source = await records.authorized_source(db, context)
        await accessible(db, user, owner.id)
        field = next((f for f in fields if f.id == field_id and f.data_type == 'relation'), None)
        if not field or str(field_id) not in source.field_ids or not await records.visible_fields(db, user, [field]):
            _error(403, 'relation_write_denied', '来源或字段未获授权')
        if owner.entity_code == 'org_unit':
            other_sources = await db.scalars(select(EntitySource.field_ids).where(EntitySource.entity_id == owner.id,
                EntitySource.id != source.id, EntitySource.is_active.is_(True)))
            if any(str(field_id) in ids for ids in other_sources):
                _error(409, 'relation_source_conflict', '关联字段存在多个维护来源')
            query = select(OrgNode.id).where(OrgNode.id == record_id, OrgNode.is_active.is_(True), OrgNode.code != 'RootOrg')
        else:
            person = await records.physical_table(db, owner.id)
            scope = await records.person_predicate(db, user, owner.id, person.c.id)
            query = select(person.c.id).where(scope, person.c.id == record_id, person.c.source_id == source.id)
        if not await db.scalar(query.with_for_update()):
            _error(404, 'record_not_found', '记录不存在或无权访问')
        targets, = await resolve(db, user, field, [value])
        if not await replace_targets(db, user, field, record_id, targets, expected_ids=expected_ids):
            return
        if owner.entity_code == 'person':
            await db.execute(person.update().where(person.c.id == record_id).values(revision=person.c.revision+1))
        db.add(SystemLog(category='master_data', action='entity_relation_changed', status='success', user_id=user.id,
            metadata_json={'entity_id':owner.id, 'field_id':field_id, 'record_id':record_id, 'source_id':source.id}))


async def replace_targets(db, user, field, record_id, targets, *, expected_ids=...):
    edges = edge_table(field)
    previous = list(await db.scalars(select(edges.c.target_id).where(edges.c.owner_id == record_id).order_by(edges.c.position)))
    if previous:
        identity, _, _, scope, _ = await target_columns(db, user, field)
        if set(previous) != set(await db.scalars(select(identity).where(scope, identity.in_(previous)))):
            _error(403, 'relation_write_denied', '无原关联目标权限')
    if expected_ids is not ... and previous != expected_ids:
        _error(409, 'relation_changed', '关联已更新，请重新加载')
    if previous == targets:
        return False
    await db.execute(edges.delete().where(edges.c.owner_id == record_id))
    await save_edges(db, field, [(record_id, targets)])
    return True


async def expand(db, user, link, items, owners):
    try:
        identity, _, display, scope, fields = await target_columns(db, user, link)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return []
    edges = edge_table(link)
    rows = (await db.execute(select(edges.c.owner_id, identity, display)
        .select_from(edges).join(identity.table, identity == edges.c.target_id)
        .where(scope, edges.c.owner_id.in_(owners.values())).order_by(edges.c.position))).all()
    by_owner = {}
    for owner_id, target_id, label in rows:
        by_owner.setdefault(owner_id, []).append((target_id, label))
    direct = {}
    for item in items:
        targets = by_owner.get(owners.get(item['id']), [])
        if targets:
            direct[item['id']] = targets[0][0]
        item['values'][str(link.id)] = [v for _, v in targets] if link.multiple else (targets[0][1] if targets else None)
    result = [link]
    if link.target_entity_id != link.entity_id and not link.multiple:
        for child in fields:
            if child.data_type == 'relation' and child.target_entity_id == link.entity_id and child.entity_id != link.entity_id:
                target = await db.get(EntityDefinition, child.entity_id)
                if target.entity_code == 'org_unit':
                    result.extend(await expand(db, user, child, items, direct))
    return result


async def directory_links(db, user, code):
    entity_id = await db.scalar(select(EntityDefinition.id).where(EntityDefinition.entity_code == code,
        EntityDefinition.is_active.is_(True), EntityDefinition.published_at.is_not(None)))
    if not entity_id:
        return []
    try:
        _, fields = await accessible(db, user, entity_id)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        return []
    return fields


async def organization_hrbps(db, user, nodes):
    fields = await directory_links(db, user, 'org_unit')
    link = next((f for f in fields if f.data_type == 'relation'), None)
    if not link:
        return {}
    items = [{'id':node.id,'values':{}} for node in nodes]
    await expand(db, user, link, items, {node.id:node.id for node in nodes})
    names = {}
    for item in items:
        value = item['values'].get(str(link.id))
        if value:
            names[item['id']] = '、'.join(value) if isinstance(value, list) else value
    return names


async def add_people_relations(db, user, items, blocked):
    from app.warehouse.service.standard_fields import list_form_fields, _physical_source_identity
    for item in items:
        item.pop('_relation_values', None)
    if not await user_has_op(user, db, 'people.app', 'V'):
        return
    selected = {str(f.id) for f in await list_form_fields(db, 'people_roster', user=user)
                if f.data_type == 'relation' and f.field_code not in blocked}
    if not selected:
        return
    fields = await directory_links(db, user, 'person')
    key = next((f for f in fields if f.field_code == 'employee_no'), None)
    if not key:
        return
    bindings = (await db.execute(select(TableColumn, StandardFieldBinding).join(StandardFieldBinding,
        StandardFieldBinding.table_column_id == TableColumn.id).where(TableColumn.table_name == EMPLOYEE_ROSTER_TABLE,
        StandardFieldBinding.standard_field_id == key.id, StandardFieldBinding.status == 'confirmed'))).all()
    if len(bindings) != 1:
        return
    column_info, binding = bindings[0]
    code = column_info.column_code
    if (code in blocked or column_info.data_type != 'string' or binding.observed_data_type != column_info.data_type
            or binding.observed_source_field_id != (column_info.source_field_id or _physical_source_identity(EMPLOYEE_ROSTER_TABLE, code))):
        return
    source = await records.physical_table(db, key.entity_id)
    scope = await records.person_predicate(db, user, key.entity_id, source.c.id)
    match = source.c[records.column_name(key.id)]
    keys = {item[code] for item in items if isinstance(item.get(code), str) and item[code].strip()}
    pairs = (await db.execute(select(match, source.c.id).where(scope, match.in_(keys)))).all()
    if len(dict(pairs)) != len(pairs):
        _error(409, 'relation_person_ambiguous', '人员身份不唯一')
    values = {no:{'id':i,'values':{}} for no,i in pairs}
    for link in fields:
        if link.data_type == 'relation':
            await expand(db, user, link, list(values.values()), {i:i for _,i in pairs})
    for item in items:
        if item.get(code) in values:
            item['_relation_values'] = {k:v for k,v in values[item[code]]['values'].items() if k in selected}
