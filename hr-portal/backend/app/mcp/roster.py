from datetime import date

from fastapi import HTTPException
from sqlalchemy import select, text

from app.data.employee_roster_contract import EMPLOYEE_ROSTER_TABLE as TABLE
from app.data.models import DATA_TABLES, TableColumn
from app.data.router import scoped_source_query
from app.users.models import User
from .guard import Denied


OBJECT = {'object_ref': 'synthetic.roster', 'name': '合成花名册', 'source': '合成花名册快照',
          'purpose': '按本人权限核对合成在职记录', 'grain': '每名合成员工一条当前记录'}
SNAPSHOT = {'snapshot_id': 'S1', 'data_update_time': '2026-12-17T08:59:00+08:00',
            'order': '来源同步时间倒序，同一时间按来源内部顺序倒序'}
CODES = {'employee_ref': 'employee_no', 'position': 'position', 'hire_date': 'hire_date'}
FIELDS = {code: {'code': code, 'name': name, 'type': 'date' if code == 'hire_date' else 'string',
                 'unit': None, 'uses': ['view', 'filter'], 'operators': ['gte', 'lt'] if code == 'hire_date' else ['eq']}
          for code, name in zip(CODES, ('合成编号', '岗位', '入职日期'))}


def validate_object(args):
    if not isinstance(args.get('object_ref'), str):
        raise Denied('INVALID_PARAMS')
    if args['object_ref'] != OBJECT['object_ref']:
        raise Denied('NOT_AVAILABLE')


def validate_query(args):
    if not isinstance(args, dict) or args.keys() - {'object_ref', 'fields', 'filters', 'mode', 'page_size', 'cursor'}:
        raise Denied('INVALID_PARAMS')
    validate_object(args)
    fields, filters = args.get('fields'), args.get('filters', [])
    if (not isinstance(fields, list) or not fields or not all(isinstance(f, str) for f in fields)
            or len(set(fields)) != len(fields) or not isinstance(filters, list) or len(filters) > 3
            or type(args.get('page_size', 2)) is not int or not 1 <= args.get('page_size', 2) <= 2
            or args.get('mode', 'view') not in ('view', 'bulk')
            or ('cursor' in args and (not isinstance(args['cursor'], str) or not args['cursor']))):
        raise Denied('INVALID_PARAMS')
    if set(fields) - CODES.keys():
        raise Denied('NOT_AVAILABLE')
    conditions = {}
    for item in filters:
        if (not isinstance(item, dict) or item.keys() != {'field', 'op', 'value'}
                or not all(isinstance(v, str) for v in item.values())):
            raise Denied('INVALID_PARAMS')
        field, op, value = item['field'], item['op'], item['value']
        if field not in FIELDS:
            raise Denied('NOT_AVAILABLE')
        if (not value.strip() or len(value) > 64 or '\x00' in value or op not in FIELDS[field]['operators']
                or (field, op) in conditions):
            raise Denied('INVALID_PARAMS')
        if field == 'hire_date':
            try:
                parsed = date.fromisoformat(value)
            except ValueError:
                raise Denied('INVALID_PARAMS') from None
            if parsed.isoformat() != value:
                raise Denied('INVALID_PARAMS')
            value = parsed
        conditions[field, op] = value
    if (('hire_date', 'gte') in conditions and ('hire_date', 'lt') in conditions
            and conditions['hire_date', 'gte'] >= conditions['hire_date', 'lt']):
        raise Denied('INVALID_PARAMS')
    return conditions


async def source(db, subject, fields, conditions):
    if not subject.policy or not subject.policy[1]:
        raise Denied('NOT_AVAILABLE')
    synthetic = await db.scalar(text("SELECT shobj_description(oid,'pg_database') = '022:synthetic:S1:' || datname "
                                     "FROM pg_database WHERE datname=current_database()"))
    if not synthetic:
        raise Denied('SOURCE_UNAVAILABLE')
    types = dict((await db.execute(select(TableColumn.column_code, TableColumn.data_type)
                                   .where(TableColumn.table_name == TABLE))).all())
    if any(types.get(physical) != FIELDS[code]['type'] for code, physical in CODES.items()):
        raise Denied('NOT_AVAILABLE')
    user = await db.get(User, subject.user_id)
    if not user or not user.is_active:
        raise Denied('FORBIDDEN')
    try:
        stmt, *_ = await scoped_source_query(TABLE, user, db, projection=[CODES[f] for f in fields],
                                            filter_codes=[CODES[f] for f, _ in conditions])
    except HTTPException:
        raise Denied('NOT_AVAILABLE') from None
    return stmt


async def search(db, subject, args, now):
    if not isinstance(args, dict) or args.keys() - {'keyword'}:
        raise Denied('INVALID_PARAMS')
    keyword = args.get('keyword', '')
    if not isinstance(keyword, str) or len(keyword) > 64:
        raise Denied('INVALID_PARAMS')
    await source(db, subject, CODES, ())
    return {'items': [OBJECT.copy()] if keyword in OBJECT['name'] else []}


async def detail(db, subject, args, now):
    if not isinstance(args, dict) or args.keys() != {'object_ref'}:
        raise Denied('INVALID_PARAMS')
    validate_object(args)
    await source(db, subject, CODES, ())
    return {**OBJECT, **SNAPSHOT, 'fields': list(FIELDS.values()), 'synthetic': True,
            'limits': {'page_size': 2, 'max_filters': 3, 'hourly_rows': 3, 'mode': 'view'}}


async def query_page(db, subject, args, now, *, rows_enabled=True, bulk_enabled=False):
    from .pagination import page

    conditions = validate_query(args)
    if args.get('mode') == 'bulk':
        if not subject.policy or subject.policy[0] is not True:
            raise Denied('EXPORT_REQUIRED')
        if bulk_enabled is not True:
            raise Denied('UNSUPPORTED')
    fields = args['fields']
    stmt = await source(db, subject, fields, conditions)
    model = DATA_TABLES[TABLE]
    for (field, op), value in conditions.items():
        column = model.__table__.c[CODES[field]]
        cond = column == value if op == 'eq' else column >= value if op == 'gte' else column < value
        stmt = stmt.where(cond)
    records, size, cursor = await page(db, subject, args, now, stmt, model, SNAPSHOT, rows_enabled)
    rows = [{key: record[CODES[key]].isoformat() if isinstance(record[CODES[key]], date) else record[CODES[key]]
             for key in fields} for record in records]
    filters = args.get('filters', [])
    meta = {**OBJECT, **SNAPSHOT, 'synthetic': True, 'scope': '仅本人当前获准的组织范围', 'quality': '未知',
            'query_time': now.isoformat(), 'period': {f['op']: f['value'] for f in filters if f['field'] == 'hire_date'},
            'filters': [{'field': f['field'], 'op': f['op']} for f in filters], 'returned_rows': len(rows),
            'page_size': size, 'has_more': cursor is not None, 'next_cursor': cursor}
    return {'columns': [FIELDS[key] for key in fields], 'rows': rows, 'meta': meta}
