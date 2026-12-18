import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select

from app.codegen.rules import normalize_code
from app.core.deps import user_has_op
from app.data.models import FieldGroup
from app.field_category.models import FieldCategory
from app.master_data import records
from app.master_data.access import ENTITY_MENU, require_entity
from app.permissions.masker import _is_super_admin, _user_allowed_categories
from app.system.models import SystemLog
from app.ucp.master_match import CHANGED, _verify, available_entities, creation_origin, preview
from app.ucp.master_target import DENIED, target_for
from app.warehouse.schemas import StandardFieldCreateIn
from app.warehouse.service import standard_fields as standard


class CreateOptions(BaseModel, extra='forbid', strict=True):
    match_state: dict


class CreateItem(BaseModel, extra='forbid', strict=True):
    source_id: str
    field_name: str
    field_code: str
    business_definition: str
    data_type: Literal['string', 'number', 'date', 'datetime', 'bool']


class CreateBatch(CreateOptions):
    entity_id: int = Field(gt=0)
    expected_revision: int = Field(ge=0)
    group_id: int = Field(gt=0)
    category_ids: list[int] = Field(max_length=100)
    items: list[CreateItem] = Field(min_length=1, max_length=200)


async def _permissions(db, user):
    for menu, op in [('warehouse.standard_fields.catalog', 'C'), (ENTITY_MENU, 'C'), ('system.field_categories', 'V')]:
        if not await user_has_op(user, db, menu, op):
            raise HTTPException(403, DENIED)
    if not (await user_has_op(user, db, 'ucp.pipelines', 'C') or await user_has_op(user, db, 'ucp.pipelines', 'U')):
        raise HTTPException(403, DENIED)


async def _categories(db, user, ids=None):
    query = select(FieldCategory).order_by(FieldCategory.id)
    if ids is not None:
        query = query.where(FieldCategory.id.in_(ids)).with_for_update(read=True)
    if not await _is_super_admin(user, db):
        allowed = await _user_allowed_categories(user, db)
        query = query.where(~FieldCategory.is_sensitive | FieldCategory.id.in_(allowed))
    return list(await db.scalars(query))


async def _missing(db, user, payload):
    await _permissions(db, user)
    state = _verify(payload.match_state)
    scope = state['scope']
    args = (db, user, scope['resource_id'], scope['data_object_id'])
    result = await target_for(*args, discovery=True)
    if not result:
        raise HTTPException(409, CHANGED)
    match = await preview(*args, scope['entity_id'], result[0]['revision'], payload.match_state, result=result, verify=True)
    return scope, {sid: e['source'] for sid, e in match['match_state']['data']['entries'].items()
                   if e['status'] == 'missing'}


def _suggest(source):
    name = source['name']
    code = normalize_code(name)
    if 'to_rename' in code or code == 'unnamed':
        code = ''
    kind = source['data_type']
    return dict(source_id=source['source_id'], field_name=name, field_code=code,
                business_definition=source.get('description') or name,
                data_type=kind if kind in ('string', 'number', 'bool', 'date', 'datetime') else '')


async def options(db, user, payload):
    _, missing = await _missing(db, user, payload)
    entities = (await available_entities(db, user)).values()
    groups = await db.scalars(select(FieldGroup).where(FieldGroup.is_active.is_(True)).order_by(FieldGroup.display_order, FieldGroup.id))
    categories = await _categories(db, user)
    return dict(entities=[dict(id=e.id, name=e.name, revision=e.revision) for e in entities],
                groups=[dict(id=g.id, name=g.name) for g in groups],
                categories=[dict(id=c.id, name=c.name, is_sensitive=c.is_sensitive) for c in categories],
                items=[_suggest(s) for s in missing.values()])


def _definitions(payload, scope, missing, entity, categories, existing):
    names, codes = existing
    definitions = []
    seen = set()
    for n, item in enumerate(payload.items, 1):
        src = missing.get(item.source_id)
        if not src or item.source_id in seen:
            raise HTTPException(409, f'第 {n} 项不再是唯一待创建字段，请重新匹配')
        seen.add(item.source_id)
        try:
            field = StandardFieldCreateIn(**item.model_dump(exclude={'source_id'}), entity_id=entity.id,
                                          group_id=payload.group_id, category_ids=payload.category_ids)
            standard._validate_type(field, field.field_code)
            standard._validate_owner(field.field_code, entity)
        except ValidationError:
            raise HTTPException(422, f'第 {n} 项请核对名称、英文编码、业务定义及分类') from None
        except HTTPException as exc:
            raise HTTPException(exc.status_code, f"第 {n} 项：{exc.detail['message']}") from exc
        name, code = standard._name_key(field.field_name), field.field_code
        raw = standard._name_key(src['name'])
        if ({name, raw} & names or {code, src['code'].casefold(), src.get('field_code', '').casefold()} & codes
                or code == 'unnamed' or 'to_rename' in code):
            raise HTTPException(409, f'第 {n} 项名称或编码冲突，请核对本批及已有定义')
        if (src.get('entity_code') and src['entity_code'] != entity.entity_code
                or src.get('role') not in (None, '', '自有属性', 'attribute')
                or src['data_type'] in ('enum', 'relation') or code == 'source_record_id'):
            raise HTTPException(422, f'第 {n} 项归属或用途不符，请在字段设置核实')
        terms = ' '.join((raw, name, code, src.get('field_code', ''), field.business_definition))
        if re.search('证件|身份证|银行卡|银行账号|支付|手机|电话|联系方式|邮箱|薪资|薪酬|工资|salary|bank_card|mobile_phone|id_number', terms, re.I):
            if not any(c.is_sensitive for c in categories):
                raise HTTPException(422, f'第 {n} 项须先选择获准的敏感分类')
        if re.search('工号|手机号|银行卡号|证件号|身份证号|银行账号', terms) and field.data_type != 'string':
            raise HTTPException(422, f'第 {n} 项为字符串标识，不可转为其他类型')
        names.update((name, raw))
        codes.add(code)
        definitions.append((field, creation_origin(scope, item.source_id)))
    return definitions


async def create(db, user, payload):
    async with standard._transaction(db):
        scope, missing = await _missing(db, user, payload)
        await _permissions(db, user)
        current = await target_for(db, user, scope['resource_id'], scope['data_object_id'], lock=True, discovery=True)
        if not current:
            raise HTTPException(409, CHANGED)
        await preview(db, user, scope['resource_id'], scope['data_object_id'], scope['entity_id'],
                      current[0]['revision'], payload.match_state, result=current, detail=True)
        entity = await require_entity(db, payload.entity_id, user, 'C', active=True, lock=True)
        if entity.id not in await available_entities(db, user):
            raise HTTPException(403, DENIED)
        if entity.revision != payload.expected_revision:
            raise HTTPException(409, '实体已更新，请重新核对')
        if entity.published_at:
            await records.published_entity(db, entity.id)
        if not await db.scalar(select(FieldGroup.id).where(FieldGroup.id == payload.group_id,
                               FieldGroup.is_active.is_(True)).with_for_update(read=True)):
            raise HTTPException(409, '分组不存在或已停用')
        categories = await _categories(db, user, payload.category_ids)
        if len(categories) != len(payload.category_ids):
            raise HTTPException(403, '字段分类不可用')
        existing = await standard._creation_keys(db)
        definitions = _definitions(payload, scope, missing, entity, categories, existing)
        if await db.scalar(select(SystemLog.id).where(SystemLog.action == 'standard_field_created',
                           SystemLog.input_hash.in_([origin for _, origin in definitions])).limit(1)):
            raise HTTPException(409, '已有创建记录，请重新匹配')
        fields = await standard._insert_definitions(db, definitions, user)
        return dict(items=[dict(source_id=item.source_id, id=f.id, field_code=f.field_code, field_name=f.display_name)
                           for item, f in zip(payload.items, fields)])
