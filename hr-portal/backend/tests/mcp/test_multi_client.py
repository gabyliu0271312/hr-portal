import asyncio
import ssl

import httpx
import pytest

import sandbox
from browser_bridge import inspector
from test_grants_contract import GRANTS, issue, listing
from test_quota import EXPORT, one
from test_roster_parity import EXPECTED
from test_tools_contract import BASE, DETAIL, FIELDS, QUERY, REF, VERSION, YEAR, call, clean, content, denied, rpc, success

pytestmark = pytest.mark.asyncio(scope='session')
YEAR_PAGE = dict(BASE, filters=YEAR, page_size=2)


def portal(env, user=1):
    from app.core.jwt import create_access_token
    return httpx.AsyncClient(base_url=sandbox.ORIGIN, verify=ssl.create_default_context(cafile=str(env.cert)),
                             trust_env=False, headers={'Origin': sandbox.ORIGIN,
                             'Authorization': 'Bearer '+create_access_token(user)})


async def post(c, token, request):
    return await c.post('/mcp', json=request, headers={'Authorization': 'Bearer '+token,
                        'MCP-Protocol-Version': VERSION, 'Accept': 'application/json, text/event-stream'})


async def renew(c, refresh):
    result = await c.post('/oauth/token', data=refresh)
    assert result.status_code == 200
    tokens = result.json()
    assert tokens['refresh_token'] != refresh['refresh_token']
    refresh['refresh_token'] = tokens['refresh_token']
    return tokens['access_token']


async def received(env, page, expected, used, user=1):
    clean(page)
    meta = page['meta']
    assert meta['synthetic'] and meta['snapshot_id'] == 'S1'
    assert page['rows'] == [dict(zip(FIELDS, row)) for row in expected]
    count = len(page['rows'])
    trace = meta['trace_id']
    async with asyncio.timeout(3):
        while True:
            audit = await env.events(trace)
            if audit and audit[-1]['action'] in ('sent', 'unknown', 'denied'):
                break
            await asyncio.sleep(.02)
    clean(audit)
    assert [e['action'] for e in audit] == ['request', 'prepared', 'sent']
    assert all(e['request_id'] == meta['request_id'] for e in audit)
    assert audit[1]['hits'] == audit[1]['charged'] == audit[2]['sent'] == meta['returned_rows'] == count
    assert await env.used(user) == used
    print(f'US2 {env.guard.clock():%H:%M} user={user} received={count} used={used} trace={trace}')
    return meta['next_cursor']


async def refusal(env, response, code, used):
    await denied(env, response, code, used=used)
    print(f'US2 {env.guard.clock():%H:%M} denied={code} received=0 used={used} trace={response.headers["x-trace-id"]}')


async def test_shanghai_window(env):
    from fixtures import START
    assert env.guard.clock() == START and not await env.admin.fetchval('SELECT count(*) FROM mcp_usage')
    for user in (1, 2):
        await env.guard.set_access(user, True)
    async with sandbox.listening(env.app, env.cert, env.key), portal(env) as a, portal(env) as b, portal(env, 2) as other:
        first, r1 = await issue(env, a, 'A1')
        second, r2 = await issue(env, b, 'A2')
        third, r3 = await issue(env, other, 'B', 2)
        assert len({r['client_id'] for r in (r1, r2, r3)}) == 3
        tools = success(await post(a, first, rpc('tools/list')))['tools']
        schema = next(t['inputSchema'] for t in tools if t['name'] == QUERY)
        assert schema['properties']['mode']['enum'] == ['view', 'bulk']
        assert content(await post(a, first, call(DETAIL, REF)))['limits']['hourly_rows'] == 3
        await refusal(env, await post(a, first, one(mode='bulk')), 'EXPORT_REQUIRED', 0)
        result = await inspector(env.cert, first, QUERY, YEAR_PAGE)
        cursor = await received(env, result['structuredContent'], EXPECTED[1][:2], 2)
        resume = call(QUERY, dict(YEAR_PAGE, cursor=cursor, page_size=1))
        for c, token in ((b, second), (other, third)):
            await refusal(env, await post(c, token, resume), 'REQUERY_REQUIRED', 2)
        env.advance(minutes=30)
        await refusal(env, await post(a, first, one()), 401, 2)
        first, second, third = await renew(a, r1), await renew(b, r2), await renew(other, r3)
        result = await inspector(env.cert, second, QUERY, one()['params']['arguments'])
        await received(env, result['structuredContent'], EXPECTED[1][:1], 3)
        result = await inspector(env.cert, third, QUERY, YEAR_PAGE)
        await received(env, result['structuredContent'], EXPECTED[2], 2, 2)
        env.advance(minutes=1)
        await refusal(env, await post(a, first, one('T03')), 'QUOTA_EXCEEDED', 3)
        env.advance(minutes=1)
        await env.admin.execute(EXPORT, True)
        try:
            limits = content(await post(b, second, call(DETAIL, REF)))['limits']
            assert limits['mode'] == 'bulk' and limits['hourly_rows'] == 5 and limits['page_size'] == 2
            result = await inspector(env.cert, first, QUERY, dict(YEAR_PAGE, mode='bulk'))
            assert await received(env, result['structuredContent'], EXPECTED[1][:2], 5)
            env.advance(minutes=1)
            async with portal(env) as reconnect:
                await refusal(env, await post(reconnect, second, one('T02')), 'QUOTA_EXCEEDED', 5)
            assert await env.used(2) == 2
            env.advance(minutes=27)
        finally:
            await env.admin.execute(EXPORT, False)
        second = await renew(b, r2)
        await refusal(env, await post(b, second, one(mode='bulk')), 'EXPORT_REQUIRED', 0)
        result = await inspector(env.cert, second, QUERY, one('T03')['params']['arguments'])
        await received(env, result['structuredContent'], EXPECTED[1][2:], 1)
        assert await env.admin.fetchval('SELECT used FROM mcp_usage WHERE window_start=$1 AND user_id=1', START) == 5
        assert await env.admin.fetchval('SELECT used FROM mcp_usage WHERE window_start=$1 AND user_id=2', START) == 2


async def test_revoke_reauthorize_and_race(env, monkeypatch):
    from app.mcp import tools
    env.advance(hours=1)
    await env.guard.set_access(1, True)
    async with sandbox.listening(env.app, env.cert, env.key), portal(env) as a, portal(env) as b:
        first, r1 = await issue(env, a, 'race-1')
        second, r2 = await issue(env, b, 'race-2')
        cursor = await received(env, content(await post(a, first, call())), EXPECTED[1][:2], 2)
        uri = GRANTS+'/'+(await listing(a))['race-1']['grant_id']
        assert (await a.delete(uri)).status_code == 204
        await refusal(env, await post(a, first, call(QUERY, dict(BASE, cursor=cursor))), 401, 2)
        assert (await a.post('/oauth/token', data=r1)).status_code == 400
        first, r1 = await issue(env, a, 'race-new')
        await refusal(env, await post(a, first, call()), 'QUOTA_EXCEEDED', 2)
        execute = tools.execute
        barrier = asyncio.Barrier(2)

        async def overlap(*args, **kwargs):
            result = await execute(*args, **kwargs)
            await asyncio.wait_for(barrier.wait(), 3)
            return result

        with monkeypatch.context() as patch:
            patch.setattr(tools, 'execute', overlap)
            results = await asyncio.gather(post(a, first, one()), post(b, second, one()))
        ok, refused = sorted(results, key=lambda r: r.json()['result']['isError'])
        await received(env, content(ok), EXPECTED[1][:1], 3)
        await refusal(env, refused, 'QUOTA_EXCEEDED', 3)
        for cause in ('role', 'account'):
            if cause == 'role':
                await env.guard.set_access(1, False)
            else:
                await env.admin.execute('UPDATE users SET is_active=false WHERE id=1')
            try:
                for c, token, refresh in ((a, first, r1), (b, second, r2)):
                    await refusal(env, await post(c, token, one()), 403, 3)
                    assert (await c.post('/oauth/token', data=refresh)).status_code == 403
            finally:
                await env.admin.execute('UPDATE users SET is_active=true WHERE id=1')
                await env.guard.set_access(1, True)
        env.advance(hours=1)
        second = await renew(b, r2)
        await received(env, content(await post(b, second, call())), EXPECTED[1][:2], 2)
        await refusal(env, await post(b, second, call()), 'QUOTA_EXCEEDED', 2)
        await env.guard.set_enabled(False, QUERY)
        await refusal(env, await post(b, second, one()), 'NOT_AVAILABLE', 2)
        assert await inspector(env.cert, second, DETAIL, REF)
        await env.guard.set_enabled(True, QUERY)
        await env.guard.set_enabled(False)
        await refusal(env, await post(b, second, one()), 503, 2)
        await env.guard.set_enabled(True)
        await refusal(env, await post(a, first, one()), 401, 2)
        await received(env, content(await post(b, second, one())), EXPECTED[1][:1], 3)
