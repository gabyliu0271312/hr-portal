import asyncio

import pytest

from test_tools_contract import BASE, QUERY, call, client, content, denied, no_business_sql

pytestmark = pytest.mark.asyncio(scope='session')
EXPORT = 'UPDATE role_menus SET can_export=$1 WHERE role_id=1 AND menu_id=2'


def one(ref='T01', mode='view'):
    return call(QUERY, dict(BASE, mode=mode, filters=[dict(field='employee_ref', op='eq', value=ref)]))


@pytest.mark.parametrize('unknown', [False, True])
async def test_bulk_requires_e_before_query(probe, unknown, monkeypatch, no_business_sql):
    env, token, _ = probe
    if unknown:
        policy = env.guard.policy

        async def missing(*args):
            return None, (await policy(*args))[1]
        monkeypatch.setattr(env.guard, 'policy', missing)
    async with client(env.app, token) as c:
        await denied(env, await c.post('/mcp', json=one(mode='bulk')), 'EXPORT_REQUIRED')


@pytest.mark.parametrize('initial,size', [(0, 2), (2, 1)])
async def test_window_race(probe, initial, size, monkeypatch):
    from app.mcp import tools
    env, token, _ = probe
    async with client(env.app, token) as a, client(env.app, token) as b:
        if initial:
            assert len(content(await a.post('/mcp', json=call()))['rows']) == 2
        original = tools.execute
        barrier = asyncio.Barrier(2)

        async def overlap(*args, **kwargs):
            result = await original(*args, **kwargs)
            await barrier.wait()
            return result
        monkeypatch.setattr(tools, 'execute', overlap)
        request = call(QUERY, dict(BASE, page_size=size))
        results = await asyncio.gather(*(c.post('/mcp', json=request) for c in (a, b)))
        ok, refused = sorted(results, key=lambda r: r.json()['result']['isError'])
        assert len(content(ok)['rows']) == size
        await denied(env, refused, 'QUOTA_EXCEEDED', used=initial+size)
        assert await env.admin.fetchval('SELECT count(*) FROM mcp_usage WHERE user_id=1 AND window_start=$1',
                                       env.guard.clock().replace(minute=0, second=0, microsecond=0)) == 1


async def test_reconnect_across_hour(probe):
    from test_access_contract import browser
    from test_grants_contract import issue
    env, first, _ = probe
    window = env.guard.clock().replace(minute=0, second=0, microsecond=0)
    async with client(env.app, first) as a, browser(env) as portal:
        assert len(content(await a.post('/mcp', json=call()))['rows']) == 2
        second, refresh = await issue(env, portal, 'quota-2')
        async with client(env.app, second) as b:
            assert len(content(await b.post('/mcp', json=one()))['rows']) == 1
        async with client(env.app, second) as reconnect:
            await denied(env, await reconnect.post('/mcp', json=one('T03')), 'QUOTA_EXCEEDED', used=3)
        env.advance(hours=1)
        renewed = (await portal.post('/oauth/token', data=refresh)).json()['access_token']
        async with client(env.app, renewed) as c:
            assert len(content(await c.post('/mcp', json=one('T03')))['rows']) == 1
        assert await env.used() == 1
        assert await env.admin.fetchval('SELECT used FROM mcp_usage WHERE user_id=1 AND window_start=$1', window) == 3


async def test_bulk_cursor_and_permissions(probe):
    env, token, _ = probe
    async with client(env.app, token) as c:
        await env.admin.execute(EXPORT, True)
        try:
            args = dict(BASE, mode='bulk', page_size=1)
            page = content(await c.post('/mcp', json=call(QUERY, args)))
            assert len(page['rows']) == 1 and page['meta']['has_more']
            args['cursor'] = page['meta']['next_cursor']
            await denied(env, await c.post('/mcp', json=call(QUERY, dict(args, mode='view'))), 'REQUERY_REQUIRED', used=1)
            second = content(await c.post('/mcp', json=call(QUERY, args)))
            assert second['rows'][0]['employee_ref'] == 'T02'
            events = await env.events(second['meta']['trace_id'])
            assert all(e['page'] == 2 for e in events)
            args['cursor'] = second['meta']['next_cursor']
        finally:
            await env.admin.execute(EXPORT, False)
        await denied(env, await c.post('/mcp', json=call(QUERY, args)), 'EXPORT_REQUIRED', used=2)
        await env.admin.execute(EXPORT, True)
        try:
            await denied(env, await c.post('/mcp', json=call(QUERY, args)), 'REQUERY_REQUIRED', used=2)
        finally:
            await env.admin.execute(EXPORT, False)


@pytest.mark.parametrize('mode', ['view', 'bulk'])
async def test_total_not_additive(probe, mode):
    env, token, _ = probe
    async with client(env.app, token) as c:
        content(await c.post('/mcp', json=call()))
        await denied(env, await c.post('/mcp', json=call()), 'QUOTA_EXCEEDED', used=2)
        content(await c.post('/mcp', json=one()))
        await denied(env, await c.post('/mcp', json=one('T03')), 'QUOTA_EXCEEDED', used=3)
        await env.admin.execute(EXPORT, True)
        try:
            for n in (4, 5):
                result = content(await c.post('/mcp', json=one(mode=mode)))
                assert [r['employee_ref'] for r in result['rows']] == ['T01'] and await env.used() == n
                if n == 4:
                    await denied(env, await c.post('/mcp', json=call()), 'QUOTA_EXCEEDED', used=4)
            await denied(env, await c.post('/mcp', json=one('T03', mode)), 'QUOTA_EXCEEDED', used=5)
            assert content(await c.post('/mcp', json=one('T06', mode)))['rows'] == []
            assert await env.used() == 5
        finally:
            await env.admin.execute(EXPORT, False)
        await denied(env, await c.post('/mcp', json=one(mode='bulk')), 'EXPORT_REQUIRED', used=5)
