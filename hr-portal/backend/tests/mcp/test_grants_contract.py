import pytest

from test_access_contract import ME, RESOURCE, browser, consent
from test_tools_contract import SEARCH, call, client, content, rpc, success

pytestmark = pytest.mark.asyncio(scope='session')
GRANTS = ME+'/grants'


async def issue(env, portal, name, user=1):
    form = await consent(env, portal, name=name, user=user)
    result = await portal.post('/oauth/token', data=form)
    assert result.status_code == 200
    tokens = result.json()
    refresh = dict(client_id=form['client_id'], resource=RESOURCE, grant_type='refresh_token',
                   refresh_token=tokens['refresh_token'])
    return tokens['access_token'], refresh


async def listing(portal):
    return {g['client_name']: g for g in (await portal.get(GRANTS)).json()['grants']}


async def test_independent_grants(probe):
    env, _, _ = probe
    async with browser(env) as portal, browser(env, 2) as other:
        first, old = await issue(env, portal, 'A1')
        second, current = await issue(env, portal, 'A2')
        items = await listing(portal)
        assert not items['A1']['last_used_at'] and not items['A2']['last_used_at']
        uri = GRANTS+'/'+items['A1']['grant_id']
        assert not {'A1', 'A2'} & (await listing(other)).keys()
        for path in (uri, GRANTS+'/unknown'):
            result = await other.delete(path)
            assert result.status_code == 204 and not result.content
        async with client(env.app, first) as a, client(env.app, second) as b:
            content(await a.post('/mcp', json=call(SEARCH, {})))
            items = await listing(portal)
            assert items['A1']['last_used_at'] and not items['A2']['last_used_at']
            for _ in range(2):
                assert (await portal.delete(uri)).status_code == 204
            assert (await a.post('/mcp', json=rpc('ping'))).status_code == 401
            assert (await portal.post('/oauth/token', data=old)).status_code == 400
            await env.guard.set_enabled(False, 'query_hr_records')
            tools = success(await b.post('/mcp', json=rpc('tools/list')))['tools']
            assert len(tools) == 2
            await env.guard.set_enabled(True, 'query_hr_records')
            assert len(success(await b.post('/mcp', json=rpc('tools/list')))['tools']) == 3
            await env.guard.set_enabled(False)
            assert (await b.post('/mcp', json=rpc('ping'))).status_code == 503
            assert (await portal.post('/oauth/token', data=current)).status_code == 503
            assert (await portal.delete(GRANTS+'/'+items['A2']['grant_id'])).status_code == 204
            await env.guard.set_enabled(True)
            assert (await b.post('/mcp', json=rpc('ping'))).status_code == 401
            assert (await portal.post('/oauth/token', data=current)).status_code == 400
            final = await listing(portal)
            assert final['A1']['status'] == final['A2']['status'] == 'revoked'


@pytest.mark.parametrize('cause', ['role', 'account'])
async def test_all_clients_lose_access(probe, cause):
    env, _, _ = probe
    async with browser(env) as portal:
        grants = [await issue(env, portal, cause+name) for name in ('1', '2')]
        if cause == 'role':
            await env.guard.set_access(1, False)
        else:
            await env.admin.execute('UPDATE users SET is_active=false WHERE id=1')
        try:
            for token, refresh in grants:
                async with client(env.app, token) as c:
                    assert (await c.post('/mcp', json=call())).status_code == 403
                assert (await portal.post('/oauth/token', data=refresh)).status_code == 403
            if cause == 'role':
                state = (await portal.get(GRANTS)).json()
                assert not state['eligible'] and not state['address']
                uri = GRANTS+'/'+(await listing(portal))['role1']['grant_id']
                assert (await portal.delete(uri)).status_code == 204
                assert (await listing(portal))['role2']['status'] == 'active'
        finally:
            await env.admin.execute('UPDATE users SET is_active=true WHERE id=1')
            await env.guard.set_access(1, True)
