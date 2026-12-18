from time import monotonic

from . import roster
from .guard import Denied, TOOLS


SEARCH, DETAIL, QUERY = TOOLS
REF = {'type': 'string', 'const': roster.OBJECT['object_ref']}
FIELD = {'type': 'string', 'enum': list(roster.FIELDS)}


def schema(properties, *required):
    return dict(type='object', properties=properties, required=list(required), additionalProperties=False)


SCHEMAS = {
    SEARCH: schema({'keyword': {'type': 'string', 'maxLength': 64}}),
    DETAIL: schema({'object_ref': REF}, 'object_ref'),
    QUERY: schema({
        'object_ref': REF,
        'fields': dict(type='array', minItems=1, maxItems=3, uniqueItems=True, items=FIELD),
        'filters': dict(type='array', maxItems=3, items=schema({
            'field': FIELD, 'op': {'enum': ['gte', 'lt', 'eq']},
            'value': dict(type='string', minLength=1, maxLength=64)}, 'field', 'op', 'value')),
        'page_size': dict(type='integer', minimum=1, maximum=2),
        'cursor': dict(type='string', minLength=1), 'mode': {'const': 'view'}}, 'object_ref', 'fields'),
}
DESCRIPTIONS = {SEARCH: '查找本人可见的合成数据对象', DETAIL: '查看可用字段和限制', QUERY: '按本人当前权限分页查询合成记录'}


def describe(available, bulk_enabled=False):
    schemas = SCHEMAS.copy()
    if bulk_enabled:
        properties = SCHEMAS[QUERY]['properties'] | {'mode': {'enum': ['view', 'bulk']}}
        schemas[QUERY] = SCHEMAS[QUERY] | {'properties': properties}
    return [{'name': name, 'description': DESCRIPTIONS[name], 'inputSchema': schemas[name]}
            for name in TOOLS if name in available]


async def probe_count():
    return 0


async def execute(guard, subject, name, args, audit, *, rows_enabled, delivery=None):
    start = monotonic()
    async with guard.sessions.begin() as db:
        now = guard.clock()
        if name == QUERY:
            data = await roster.query_page(db, subject, args, now, rows_enabled=rows_enabled,
                                           bulk_enabled=delivery is not None and delivery.bulk_limit is not None)
            data['meta'].update(request_id=audit['request_id'], trace_id=audit['trace_id'])
            hits = len(data['rows']) if rows_enabled else await probe_count()
            summary = f"本页返回 {len(data['rows'])} 条合成记录。"
        else:
            handler = {SEARCH: roster.search, DETAIL: roster.detail}[name]
            data = await handler(db, subject, args, now)
            if name == DETAIL and delivery is not None and delivery.bulk_limit is not None:
                data['limits'].update(hourly_rows=delivery.ceiling(subject),
                                      mode='bulk' if subject.policy[0] is True else 'view')
            hits = 0
            summary = f"找到 {len(data['items'])} 个可用对象。" if name == SEARCH else '已列出可用字段和限制。'
        if monotonic()-start > 5:
            raise Denied('TIMEOUT')
    return dict(isError=False, content=[{'type': 'text', 'text': summary}], structuredContent=data), hits
