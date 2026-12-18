import secrets
from datetime import timedelta
from uuid import uuid4

import pytest

pytestmark = pytest.mark.asyncio(scope='session')
FIELDS = ['employee_ref', 'position', 'hire_date']
YEAR = [{'field': 'hire_date', 'op': 'gte', 'value': '2026-01-01'},
        {'field': 'hire_date', 'op': 'lt', 'value': '2027-01-01'}]
EXPECTED = {
    1: [('T01', '测试岗一', '2026-01-01'), ('T02', '测试岗二', '2026-03-02'), ('T03', '测试岗三', '2026-06-03')],
    2: [('T02', '测试岗二', '2026-03-02'), ('T04', '测试岗四', '2026-08-04')],
}


async def portal_rows(env, user_id):
    from app.data.router import query_table
    from app.users.models import User
    from fixtures import TABLE

    async with env.sessions() as db:
        user = await db.get(User, user_id)
        page = await query_table(TABLE, page=1, page_size=20, user=user, db=db)
    assert len(page.items) == page.total
    assert all('hidden_probe' not in item and 'sensitive_probe' not in item for item in page.items)
    return [(r['employee_no'], r['position'], r['hire_date']) for r in page.items]


@pytest.mark.parametrize('user_id', [1, 2])
async def test_original_source(env, user_id):
    rows = await portal_rows(env, user_id)
    assert rows == EXPECTED[user_id] + ([('T05', '测试岗五', '2025-12-31')] if user_id == 1 else [])


async def second_reader(env):
    from app.mcp.guard import digest
    from app.mcp.models import Credential, Grant
    from sandbox import ORIGIN

    await env.guard.set_access(2, True)
    token, grant_id = secrets.token_urlsafe(32), uuid4().hex
    now = env.guard.clock()
    async with env.guard.authorizing(2) as db:
        db.add(Grant(id=grant_id, user_id=2, client_id='test-client', issuer=ORIGIN, resource=ORIGIN+'/mcp',
                     scope='hr.read', confirmed_at=now, expires_at=now+timedelta(hours=2)))
        await db.flush()
        db.add(Credential(digest=digest(token), grant_id=grant_id, family=uuid4().hex, kind='access',
                          expires_at=now+timedelta(minutes=5)))
    return token, grant_id


async def read_page(env, token, **options):
    from app.mcp.roster import query_page

    args = {'object_ref': 'synthetic.roster', 'fields': FIELDS, 'filters': YEAR, 'page_size': 2, **options}
    async with env.sessions.begin() as db:
        subject = await env.guard.inspect(db, token, 'query_hr_records')
        return await query_page(db, subject, args, env.guard.clock())


async def test_cursor_binding_and_page_size(probe):
    from app.mcp.guard import Denied, digest

    env, token, _ = probe
    first = await read_page(env, token, filters=[])
    cursor = first['meta']['next_cursor']
    assert cursor and await env.admin.fetchval('SELECT count(*) FROM mcp_cursors WHERE digest=$1', digest(cursor)) == 1
    for change in ({'fields': ['position']}, {'filters': YEAR}):
        with pytest.raises(Denied, match='^REQUERY_REQUIRED$'):
            await read_page(env, token, **({'cursor': cursor, 'filters': []} | change))
    shrunk = await read_page(env, token, cursor=cursor, filters=[], page_size=1)
    assert [r['employee_ref'] for r in shrunk['rows']] == ['T03']
    following = shrunk['meta']['next_cursor']
    assert following and following != cursor
    with pytest.raises(Denied, match='^INVALID_PARAMS$'):
        await read_page(env, token, cursor=following, filters=[], page_size=2)
    retry = await read_page(env, token, cursor=cursor, filters=[])
    assert [r['employee_ref'] for r in retry['rows']] == ['T03', 'T05']
    await env.admin.execute("UPDATE mcp_cursors SET batch='S2' WHERE digest=$1", digest(cursor))
    with pytest.raises(Denied, match='^REQUERY_REQUIRED$'):
        await read_page(env, token, cursor=cursor, filters=[])


async def test_field_access_shared_by_discovery_and_query(probe):
    from app.mcp.guard import Denied
    from app.mcp.roster import detail, query_page, search

    env, token, _ = probe
    ref = {'object_ref': 'synthetic.roster'}
    await env.admin.execute("INSERT INTO field_category_assignments(category_id,table_name,column_name) "
                            "VALUES(1,'emp_realtime_roster','position')")
    try:
        for func, args, tool in ((search, {}, 'search_hr_data_objects'), (detail, ref, 'get_hr_data_object_detail'),
                                 (query_page, dict(ref, fields=FIELDS), 'query_hr_records')):
            async with env.sessions.begin() as db:
                with pytest.raises(Denied, match='^NOT_AVAILABLE$'):
                    subject = await env.guard.inspect(db, token, tool)
                    await func(db, subject, args, env.guard.clock())
    finally:
        await env.admin.execute("DELETE FROM field_category_assignments WHERE category_id=1 "
                                "AND table_name='emp_realtime_roster' AND column_name='position'")


async def test_same_batch_and_source_order(probe):
    env, first, _ = probe
    second, grant_id = await second_reader(env)
    try:
        for user_id, token in ((1, first), (2, second)):
            source = await portal_rows(env, user_id)
            expected = [row for row in source if '2026-01-01' <= row[2] < '2027-01-01']
            assert expected == EXPECTED[user_id]
            page = await read_page(env, token)
            assert len(page['rows']) == 2
            assert page['meta']['has_more'] is (user_id == 1)
            rows = list(page['rows'])
            if user_id == 1:
                cursor = page['meta']['next_cursor']
                assert cursor
                page = await read_page(env, token, cursor=cursor)
                assert len(page['rows']) == 1
                rows.extend(page['rows'])
            assert page['meta']['has_more'] is False and page['meta']['next_cursor'] is None
            assert rows == [dict(zip(FIELDS, row)) for row in expected]
            denied_group = await read_page(env, token, filters=[{'field': 'employee_ref', 'op': 'eq', 'value': 'T06'}])
            assert denied_group['rows'] == []
    finally:
        await env.guard.revoke(2, grant_id)
        await env.guard.set_access(2, False)


@pytest.mark.parametrize('remove,restore', [
    ('DELETE FROM user_scope_tags WHERE user_id=1 AND tag_id=1',
     'INSERT INTO user_scope_tags(user_id, tag_id) VALUES(1, 1)'),
    ("UPDATE scope_tags SET dimension='cost_center' WHERE id=1", "UPDATE scope_tags SET dimension='org' WHERE id=1"),
    ('UPDATE role_menus SET can_view=false, can_export=(menu_id=2) WHERE role_id=1 AND menu_id IN (1,2)',
     'UPDATE role_menus SET can_view=(menu_id=1), can_export=false WHERE role_id=1 AND menu_id IN (1,2)'),
], ids=['no-tag', 'cost-center-only', 'export-without-view'])
async def test_loss_of_rights_invalidates_read_and_continuation(probe, remove, restore):
    from app.mcp.guard import Denied

    env, token, _ = probe
    cursor = (await read_page(env, token))['meta']['next_cursor']
    assert cursor
    await env.admin.execute(remove)
    try:
        assert await env.guard.tools(token) == []
        for options in ({}, {'cursor': cursor}):
            with pytest.raises(Denied, match='^NOT_AVAILABLE$'):
                await read_page(env, token, **options)
    finally:
        await env.admin.execute(restore)


@pytest.mark.parametrize('field,op,value', [
    ('missing', 'eq', 'test'), ('hidden_probe', 'eq', 'test'), ('sensitive_probe', 'eq', 'test'),
    ('hire_date', 'eq', '2026-01-01'), ('position', 'eq', ''), ('hire_date', 'lt', '2026-02-30'),
])
async def test_invalid_filter_never_broadens_query(probe, field, op, value):
    from app.mcp.guard import Denied

    env, token, _ = probe
    with pytest.raises(Denied):
        await read_page(env, token, filters=[YEAR[0], {'field': field, 'op': op, 'value': value}])
