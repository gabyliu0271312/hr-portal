import base64
import hashlib
import secrets
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from sandbox import ORIGIN

pytestmark = pytest.mark.asyncio(scope='session')
ME = '/api/v1/me/mcp'
ROLES = '/api/v1/roles'
CALLBACK = 'http://127.0.0.1:32109/callback'
RESOURCE = ORIGIN + '/mcp'


def browser(env, user=1):
    from app.core.jwt import create_access_token
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=env.app), base_url=ORIGIN, trust_env=False,
                               headers={'Origin': ORIGIN, 'Authorization': 'Bearer '+create_access_token(user)})
    return client


async def register(client, name='S1 Inspector'):
    response = await client.post('/oauth/register', json={'client_name': name, 'redirect_uris': [CALLBACK],
                                                          'token_endpoint_auth_method': 'none'})
    assert response.status_code == 201
    return response.json()['client_id']


def request_params(client_id):
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    return verifier, dict(client_id=client_id, redirect_uri=CALLBACK, response_type='code', scope='hr.read',
                          resource=RESOURCE, state=secrets.token_urlsafe(16), code_challenge=challenge,
                          code_challenge_method='S256')


async def pending(env, client, external='synthetic-1', name='S1 Inspector'):
    verifier, params = request_params(await register(client, name))
    response = await client.get('/oauth/authorize', params=params)
    assert response.status_code == 303
    location = urlsplit(response.headers['location'])
    assert location.netloc in ('', 'portal.test') and location.path == '/'
    path = ME+'/requests/'+parse_qs(location.query)['mcp_request'][0]
    env.app.state.mock_feishu(client, external)
    return path, params, verifier


async def consent(env, client, approve=True, name='S1 Inspector', user=1):
    path, params, verifier = await pending(env, client, f'synthetic-{user}', name)
    detail = await client.get(path)
    assert detail.status_code == 200 and detail.json()['display_name'] == {1: '甲', 2: '乙'}[user]
    action = {'approve': approve, 'csrf': detail.json()['csrf']}
    confirmed = await client.post(path, json=action)
    assert confirmed.status_code == 200
    assert (await client.post(path, json=action)).status_code >= 400
    target = confirmed.json()['redirect_uri']
    assert target.startswith(CALLBACK+'?')
    result = parse_qs(urlsplit(target).query)
    assert result['state'] == [params['state']]
    if not approve:
        assert result['error'] == ['access_denied'] and 'code' not in result
        return
    return dict(grant_type='authorization_code', code=result['code'][0], client_id=params['client_id'],
                resource=RESOURCE, redirect_uri=CALLBACK, code_verifier=verifier)


async def test_role_access(env):
    async with browser(env, 3) as admin, browser(env) as ordinary:
        assert (await ordinary.post(ROLES, json={'name': 'denied'})).status_code == 403
        assert (await ordinary.put(ROLES+'/1', json={'mcp_access': True})).status_code == 403
        created = await admin.post(ROLES, json={'name': 'S1-access'})
        assert created.status_code == 201 and created.json()['mcp_access'] is False
        uri = ROLES+'/'+str(created.json()['id'])
        assert (await admin.put(uri, json={'mcp_access': True})).json()['mcp_access'] is True
        assert (await admin.put(uri, json={'description': 'update'})).json()['mcp_access'] is True
        detail = (await admin.get(uri)).json()
        assert detail['mcp_access'] and not detail['menus']
        assert (await admin.put(uri, json={'mcp_access': 'true'})).status_code == 422
        assert not (await ordinary.get(ME+'/grants')).json()['eligible']
        path, _, _ = await pending(env, ordinary)
        assert (await ordinary.get(path)).status_code == 403
        original = (await admin.get(ROLES+'/1')).json()
        payload = {k: original[k] for k in ('name', 'menus', 'identity_switch_generation', 'ai_capability_ids', 'is_active')}
        saved = await admin.put(ROLES+'/1', json=payload | {'mcp_access': True})
        assert saved.status_code == 200 and saved.json()['menus'] == original['menus']
        assert (await ordinary.get(ME+'/grants')).json()['eligible']
        invalid = await admin.put(ROLES+'/1', json={'menus': [{'menu_id': 999}], 'mcp_access': False})
        assert invalid.status_code == 400 and (await ordinary.get(ME+'/grants')).json()['eligible']


async def test_discovery_and_callback(probe):
    env, _, _ = probe
    async with browser(env) as client:
        resource = (await client.get('/.well-known/oauth-protected-resource')).json()
        assert resource['resource'] == RESOURCE and resource['authorization_servers'] == [ORIGIN]
        metadata = (await client.get('/.well-known/oauth-authorization-server')).json()
        assert metadata['issuer'] == ORIGIN and metadata['code_challenge_methods_supported'] == ['S256']
        for callback in ('http://host.test', CALLBACK+'#fragment', 'https://*.test/cb', 'https://user@portal.test/cb'):
            assert (await client.post('/oauth/register', json={'redirect_uris': [callback]})).status_code == 400
        _, params = request_params(await register(client))
        for change in ({'redirect_uri': CALLBACK+'/'}, {'resource': ORIGIN}, {'scope': 'write'},
                       {'code_challenge_method': 'plain'}, {'user_id': '1'}):
            response = await client.get('/oauth/authorize', params=params | change)
            assert response.status_code == 400 and 'location' not in response.headers


async def test_binding_and_csrf(probe):
    env, _, _ = probe
    async with browser(env) as client, browser(env) as other:
        for external in ('unbound', 'synthetic-2'):
            path, _, _ = await pending(env, client, external)
            assert (await client.get(path)).status_code == 403
        path, _, _ = await pending(env, client)
        assert (await other.get(path)).status_code == 403
        assert (await client.get(path, headers={'X-App-Switch-Session': 'deny'})).status_code == 403
        result = await client.get(path)
        assert result.status_code == 200
        assert (await client.post(path, json={'approve': True, 'csrf': 'wrong'})).status_code == 403
        assert (await client.post(path, headers={'Origin': 'https://other.test'},
                                  json={'approve': True, 'csrf': result.json()['csrf']})).status_code == 403
        await consent(env, client, False)


@pytest.mark.parametrize('change', ['client_id', 'redirect_uri', 'resource', 'code_verifier', 'expired'])
async def test_invalid_exchange(probe, change):
    env, _, _ = probe
    async with browser(env) as client:
        form = await consent(env, client)
        if change == 'expired':
            env.advance(seconds=60)
        else:
            form[change] = await register(client) if change == 'client_id' else secrets.token_urlsafe(48)
        response = await client.post('/oauth/token', data=form)
        assert response.status_code == 400 and 'access_token' not in response.json()


async def test_issue_refresh_revoke(probe):
    env, _, _ = probe
    async with browser(env) as client, browser(env, 2) as other:
        form = await consent(env, client)
        response = await client.post('/oauth/token', data=form)
        assert response.status_code == 200 and 'no-store' in response.headers['cache-control']
        tokens = response.json()
        assert tokens['scope'] == 'hr.read' and tokens['expires_in'] == 300
        assert (await client.post('/oauth/token', data=form)).status_code == 400
        refresh = dict(client_id=form['client_id'], resource=RESOURCE, grant_type='refresh_token',
                       refresh_token=tokens['refresh_token'])
        assert (await client.post('/oauth/token', data=refresh | {'client_id': await register(client)})).status_code == 400
        rotated = (await client.post('/oauth/token', data=refresh)).json()
        assert rotated['refresh_token'] != tokens['refresh_token']
        assert (await client.post('/oauth/token', data=refresh)).status_code == 400
        assert (await client.post('/oauth/token', data=refresh | {'refresh_token': rotated['refresh_token']})).status_code == 400
        form = await consent(env, client)
        tokens = (await client.post('/oauth/token', data=form)).json()
        grants = (await client.get(ME+'/grants')).json()['grants']
        grant = next(g for g in grants if g['client_name'] == 'S1 Inspector' and g['status'] == 'active')
        uri = ME+'/grants/'+grant['grant_id']
        assert (await other.delete(uri)).status_code == (await other.delete(ME+'/grants/nonexistent')).status_code
        assert await env.guard.tools(tokens['access_token'])
        await env.guard.set_access(1, False)
        assert (await client.delete(uri)).status_code == 204
        await env.guard.set_access(1, True)
        assert (await client.post('/oauth/token', data=refresh | {'client_id': form['client_id'],
                           'refresh_token': tokens['refresh_token']})).status_code == 400


async def test_concurrent_code_and_denied_refresh(probe):
    import asyncio
    env, _, _ = probe
    async with browser(env) as client:
        form = await consent(env, client)
        results = await asyncio.gather(*(client.post('/oauth/token', data=form) for _ in range(2)))
        assert sorted(r.status_code for r in results) == [200, 400]
        token = next(r.json()['refresh_token'] for r in results if r.status_code == 200)
        refresh = dict(grant_type='refresh_token', refresh_token=token, resource=RESOURCE, client_id=form['client_id'])
        await env.guard.set_access(1, False)
        assert (await client.post('/oauth/token', data=refresh)).status_code == 403
        await env.guard.set_access(1, True)
        await env.guard.set_enabled(False)
        assert (await client.post('/oauth/token', data=refresh)).status_code == 503
        await env.guard.set_enabled(True)


async def test_client_revocation(probe):
    env, _, _ = probe
    from app.mcp.guard import Denied
    async with browser(env) as client:
        form = await consent(env, client)
        tokens = (await client.post('/oauth/token', data=form)).json()
        body = {'token': tokens['access_token'], 'client_id': form['client_id']}
        assert (await client.post('/oauth/revoke', data=body | {'client_id': await register(client)})).status_code == 200
        assert await env.guard.tools(tokens['access_token'])
        assert (await client.post('/oauth/revoke', data=body)).status_code == 200
        with pytest.raises(Denied):
            await env.guard.tools(tokens['access_token'])
