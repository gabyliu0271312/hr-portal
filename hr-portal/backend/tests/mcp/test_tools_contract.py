import asyncio
import json
import os
import secrets
from datetime import timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event

import sandbox


pytestmark = pytest.mark.asyncio(scope='session')
VERSION = '2025-06-18'
SEARCH, DETAIL, QUERY = 'search_hr_data_objects', 'get_hr_data_object_detail', 'query_hr_records'
REF = {'object_ref': 'synthetic.roster'}
FIELDS = ['employee_ref', 'position', 'hire_date']
BASE = {**REF, 'fields': FIELDS}
YEAR = [{'field': 'hire_date', 'op': 'gte', 'value': '2026-01-01'},
        {'field': 'hire_date', 'op': 'lt', 'value': '2027-01-01'}]
PRIVATE = ('HIDDEN-', 'SENSITIVE-', 'hidden_probe', 'sensitive_probe', 'emp_realtime_roster', 'probe-private')
ROWS = os.environ.get('MCP_TEST_ROWS') == '022-S1-approved'
fixed = pytest.mark.skipif(ROWS, reason='独立固定响应门禁')
roster = pytest.mark.skipif(not ROWS, reason='未单独批准 S1 明细验收')


def rpc(method, params=None):
    return {'jsonrpc': '2.0', 'id': 7, 'method': method, 'params': params or {}}


def call(name=QUERY, args=None):
    return rpc('tools/call', {'name': name, 'arguments': BASE if args is None else args})


def clean(value):
    text = json.dumps(value, ensure_ascii=False)
    assert not any(secret in text for secret in PRIVATE)
    if not ROWS:
        assert all(f'"T0{i}"' not in text for i in range(1, 7)) and '测试岗' not in text


def client(app, token):
    return httpx.AsyncClient(base_url=sandbox.ORIGIN, transport=httpx.ASGITransport(app=app), trust_env=False,
                             headers={'Authorization': f'Bearer {token}', 'MCP-Protocol-Version': VERSION,
                                      'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'})


@pytest.fixture
def channel(probe):
    env, token, _ = probe
    assert env.app.state.mcp.rows_enabled is ROWS
    return client(env.app, token)


@pytest.fixture
def no_business_sql():
    from app.core.db import engine
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        sql = statement.lower()
        if 'emp_realtime_roster' in sql or any(table in sql for table in ('scheduled_jobs', 'feishu_notification_logs')):
            statements.append(sql.split()[0])

    event.listen(engine.sync_engine, 'before_cursor_execute', capture)
    try:
        yield
        assert not statements
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', capture)


def success(response):
    assert response.status_code == 200
    assert 'no-store' in response.headers['cache-control']
    data = response.json()
    clean(data)
    assert data['jsonrpc'] == '2.0' and data['id'] == 7 and 'error' not in data
    return data['result']


def content(response):
    result = success(response)
    assert result['isError'] is False and result['content'][0]['type'] == 'text'
    data = result['structuredContent']
    if not ROWS:
        assert not data.get('rows')
    return data


async def denied(env, response, code, *, used=0, audit=True):
    data = response.json()
    clean(data)
    text = json.dumps(data, ensure_ascii=False)
    assert not any(key in text for key in ('"rows"', 'next_cursor', '"columns"', '"items"', '"T01"', '测试岗'))
    if isinstance(code, str):
        assert response.status_code == 200 and data['result']['isError'] is True
        assert code in json.dumps(data['result'])
    elif code < 0:
        assert response.status_code == 200 and data['error']['code'] == code and 'result' not in data
    else:
        assert response.status_code == code
    assert await env.used() == used
    if audit:
        trace = response.headers['x-trace-id']
        events = await env.events(trace)
        clean(events)
        assert events[-1]['action'] == 'denied' and events[-1]['sent'] == 0
        assert all(e.get('charged', 0) == 0 for e in events)


@fixed
async def test_inspector_over_https(probe, no_business_sql):
    import ssl
    from tempfile import NamedTemporaryFile
    from app.core.jwt import create_access_token
    from test_access_contract import consent

    env, _, _ = probe
    cli = '/opt/verification/client/inspector-linux/node_modules/@modelcontextprotocol/inspector/clients/launcher/build/index.js'
    async with sandbox.listening(env.app, env.cert, env.key):
        async with httpx.AsyncClient(base_url=sandbox.ORIGIN, verify=ssl.create_default_context(cafile=str(env.cert)),
                                     trust_env=False, headers={'Origin': sandbox.ORIGIN,
                                     'Authorization': 'Bearer '+create_access_token(1)}) as portal:
            form = await consent(env, portal)
            token = (await portal.post('/oauth/token', data=form)).json()['access_token']
        with NamedTemporaryFile('w', suffix='.json', dir=env.cert.parent) as config:
            json.dump({'mcpServers': {'synthetic': {'type': 'http', 'url': sandbox.ORIGIN+'/mcp',
                       'headers': {'Authorization': 'Bearer '+token}}}}, config)
            config.flush()
            proc = await asyncio.create_subprocess_exec('node', cli, '--cli', '--config', config.name,
                '--server', 'synthetic', '--method', 'tools/list', '--connect-timeout', '5000',
                env={**os.environ, 'NODE_EXTRA_CA_CERTS': str(env.cert)},
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            try:
                out, err = await asyncio.wait_for(proc.communicate(), 15)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode or not all(name.encode() in out for name in (SEARCH, DETAIL, QUERY)):
                statuses = [s for s in ('401', '403', '400', '503', 'timeout', 'config', 'transport', 'protocol')
                            if s.encode() in out + err]
                pytest.fail(f'Inspector exit {proc.returncode}: {statuses}')
            clean(out.decode())


async def test_handshake_discovery_and_schema(channel):
    async with channel as c:
        init = rpc('initialize', {'protocolVersion': VERSION, 'capabilities': {},
                                  'clientInfo': {'name': 'synthetic', 'version': '1'}})
        del c.headers['MCP-Protocol-Version']
        response = await c.post('/mcp', json=init)
        result = success(response)
        assert result['protocolVersion'] == VERSION and 'tools' in result['capabilities']
        assert 'mcp-session-id' not in response.headers
        c.headers['MCP-Protocol-Version'] = VERSION
        notification = await c.post('/mcp', json={'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        assert notification.status_code == 202 and not notification.content
        assert success(await c.post('/mcp', json=rpc('ping'))) == {}
        tools = success(await c.post('/mcp', json=rpc('tools/list')))['tools']
        assert len(tools) == 3 and {t['name'] for t in tools} == {SEARCH, DETAIL, QUERY}
        for tool in tools:
            schema = tool['inputSchema']
            assert schema['type'] == 'object' and schema['additionalProperties'] is False
            assert set(schema['properties']) == {SEARCH: {'keyword'}, DETAIL: {'object_ref'},
                QUERY: {'object_ref', 'fields', 'filters', 'page_size', 'cursor', 'mode'}}[tool['name']]
        assert (await c.get('/mcp')).status_code == 405


async def test_discovery_and_detail(channel, env):
    async with channel as c:
        items = content(await c.post('/mcp', json=call(SEARCH, {})))['items']
        assert len(items) == 1 and items[0]['object_ref'] == REF['object_ref']
        assert {'name', 'source', 'purpose', 'grain'} <= items[0].keys()
        assert content(await c.post('/mcp', json=call(SEARCH, {'keyword': '不存在的对象'})))['items'] == []
        detail = content(await c.post('/mcp', json=call(DETAIL, REF)))
        assert {'fields', 'order', 'grain', 'data_update_time', 'snapshot_id', 'limits'} <= detail.keys()
        assert {f['code'] for f in detail['fields']} == set(FIELDS)
        for field in detail['fields']:
            assert field['type'] and field['uses']
            assert set(field['operators']) == ({'gte', 'lt'} if field['code'] == 'hire_date' else {'eq'})
        assert await env.used() == 0


@pytest.mark.parametrize('headers,status', [
    ({'Authorization': ''}, 401), ({'Authorization': 'Bearer probe-private'}, 401),
    ({'Host': 'outside.invalid'}, 403), ({'Origin': 'https://outside.invalid'}, 403),
    ({'X-App-Switch-Session': 'probe-private'}, 403), ({'MCP-Protocol-Version': 'unknown'}, 400),
])
async def test_transport_rejects(channel, env, headers, status, no_business_sql):
    async with channel as c:
        response = await c.post('/mcp', json=call(), headers=headers)
        await denied(env, response, status)
        if status == 401:
            challenge = response.headers['www-authenticate']
            assert 'Bearer' in challenge and f'resource_metadata="{sandbox.ORIGIN}/.well-known/oauth-protected-resource"' in challenge


@pytest.mark.parametrize('case', ['view', 'range'])
async def test_empty_tools_not_empty_result(channel, env, case, no_business_sql):
    sql = ('UPDATE role_menus SET can_view=$1 WHERE role_id=1 AND menu_id=1' if case == 'view'
           else 'UPDATE scope_tags SET org_scope_enabled=$1 WHERE id=1')
    await env.admin.execute(sql, False)
    try:
        async with channel as c:
            result = success(await c.post('/mcp', json=rpc('tools/list')))
            assert result == {'tools': []}
            for ref in ('synthetic.roster', 'probe-private'):
                await denied(env, await c.post('/mcp', json=call(QUERY, {**BASE, 'object_ref': ref})), 'NOT_AVAILABLE')
    finally:
        await env.admin.execute(sql, True)


@pytest.mark.parametrize('request_body,error', [
    (rpc('resources/read', {'uri': 'probe-private'}), -32601),
    (rpc('tools/list') | {'user': 'probe-private'}, -32602),
    (call('get_hr_metric', {}), -32602),
    *[(call(QUERY, {**BASE, key: 'probe-private'}), -32602) for key in
      ('temporary_metric', 'aggregate', 'join', 'table', 'expression', 'user_id', 'role', 'scope', 'policy', 'sort')],
    *[(call(name, {'value': 'probe-private'}), -32602) for name in ('write_hr_records', 'notify', 'publish')],
    (call(SEARCH, {'keyword': 'x' * 65}), -32602), (call(DETAIL, {}), -32602),
    (call(DETAIL, {'object_ref': 'probe-private'}), 'NOT_AVAILABLE'),
    (call(QUERY, {**BASE, 'mode': 'bulk'}), 'EXPORT_REQUIRED'),
])
async def test_prohibited(channel, env, request_body, error, no_business_sql):
    async with channel as c:
        await denied(env, await c.post('/mcp', json=request_body), error)


@pytest.mark.parametrize('changes', [
    {'fields': []}, {'fields': ['position', 'position']}, {'page_size': 0}, {'page_size': True},
    {'page_size': 3}, {'page_size': '1'}, {'mode': 'probe-private'},
    {'filters': [YEAR[0], YEAR[0]]}, {'filters': [YEAR[0] | {'value': '2027-02-01'}, YEAR[1]]},
    {'filters': [YEAR[0] | {'value': '2026-02-30'}]}, {'filters': [YEAR[0] | {'op': 'eq'}]},
    {'filters': [YEAR[0] | {'extra': 'probe-private'}]},
    {'filters': [{'field': 'position', 'op': 'eq', 'value': ''}]},
    {'filters': [{'field': 'position', 'op': 'eq', 'value': '合' * 65}]},
    {'filters': YEAR + [{'field': field, 'op': 'eq', 'value': 'probe-private'} for field in FIELDS[:2]]},
])
async def test_invalid_filter_never_widens(channel, env, changes, no_business_sql):
    async with channel as c:
        await denied(env, await c.post('/mcp', json=call(QUERY, BASE | changes)), -32602)


@pytest.mark.parametrize('field', ['hidden_probe', 'sensitive_probe', 'employee_no', 'probe-private'])
async def test_unavailable_field(channel, env, field, no_business_sql):
    async with channel as c:
        for update in ({'fields': [field]}, {'filters': [{'field': field, 'op': 'eq', 'value': 'probe-private'}]}):
            response = await c.post('/mcp', json=call(QUERY, BASE | update))
            await denied(env, response, 'NOT_AVAILABLE')


async def test_bulk_disabled_even_with_export(channel, env, no_business_sql):
    update = 'UPDATE role_menus SET can_export=$1 WHERE role_id=1 AND menu_id=2'
    await env.admin.execute(update, True)
    try:
        async with channel as c:
            await denied(env, await c.post('/mcp', json=call(QUERY, {**BASE, 'mode': 'bulk'})), 'UNSUPPORTED')
    finally:
        await env.admin.execute(update, False)


async def test_batch_rejected(channel, env, no_business_sql):
    async with channel as c:
        await denied(env, await c.post('/mcp', json=[call(), call()]), -32600)


@pytest.mark.parametrize('size', [16383, 16384, 16385])
async def test_request_bytes(channel, env, size, no_business_sql):
    raw = json.dumps(call(SEARCH, {'keyword': '合成'}), ensure_ascii=False).encode().ljust(size)
    async with channel as c:
        response = await c.post('/mcp', content=raw)
        if size > 16384:
            await denied(env, response, 413)
        else:
            content(response)


@fixed
@pytest.mark.parametrize('size', [65535, 65536, 65537])
async def test_response_bytes(channel, env, size, monkeypatch, no_business_sql):
    from app.mcp import transport
    encode = transport.encode

    def pad(message):
        body = encode(message)
        if message.get('result', {}).get('isError') is False:
            return body.ljust(size)
        return body

    monkeypatch.setattr(transport, 'encode', pad)
    async with channel as c:
        response = await c.post('/mcp', json=call())
        if size > 65536:
            await denied(env, response, 'RESPONSE_TOO_LARGE')
        else:
            content(response)
            assert len(response.content) == size


@fixed
@pytest.mark.parametrize('duration', [4.9, 5.0, 5.1])
async def test_elapsed(channel, env, duration, monkeypatch, no_business_sql):
    from app.mcp import tools
    monkeypatch.setattr(tools, 'monotonic', iter([0, duration]).__next__)
    async with channel as c:
        response = await c.post('/mcp', json=call())
        if duration > 5:
            await denied(env, response, 'TIMEOUT')
        else:
            content(response)


@fixed
async def test_concurrency(channel, env, monkeypatch, no_business_sql):
    from app.mcp import tools
    started = asyncio.Queue()
    release = asyncio.Event()

    async def hold(*args):
        started.put_nowait(True)
        await release.wait()
        return 0

    monkeypatch.setattr(tools, 'probe_count', hold)
    async with channel as c:
        running = []
        try:
            for _ in range(2):
                running.append(asyncio.create_task(c.post('/mcp', json=call())))
                await asyncio.wait_for(started.get(), 3)
            response = await asyncio.wait_for(c.post('/mcp', json=call()), 3)
            await denied(env, response, 429)
        finally:
            release.set()
            for response in await asyncio.gather(*running):
                content(response)
        content(await c.post('/mcp', json=call()))


@fixed
@pytest.mark.parametrize('grant_limit', [False, True])
async def test_rate_boundaries(channel, env, grant_limit, no_business_sql):
    async with channel as c:
        for i in range(60 if grant_limit else 30):
            payload = call(SEARCH, {}) if i < 30 else call(DETAIL, REF)
            content(await c.post('/mcp', json=payload))
        extra = call() if grant_limit else call(SEARCH, {})
        await denied(env, await c.post('/mcp', json=extra), 429)
        env.advance(minutes=1)
        content(await c.post('/mcp', json=extra))


@fixed
@pytest.mark.parametrize('case,code', [('role', 403), ('revoke', 401), ('all', 503), ('tool', 'NOT_AVAILABLE'),
                                      ('audit', 503), ('missing_limit', 503)])
async def test_first_delivery_interlocks(channel, env, probe, case, code, monkeypatch, no_business_sql):
    _, _, grant = probe
    if case == 'role':
        await env.guard.set_access(1, False)
    elif case == 'revoke':
        await env.guard.revoke(1, grant)
    elif case == 'all':
        await env.guard.set_enabled(False)
    elif case == 'tool':
        await env.guard.set_enabled(False, QUERY)
    elif case == 'missing_limit':
        monkeypatch.setattr(env.delivery, 'limit', None)
    async with channel as c:
        if case == 'tool':
            found = success(await c.post('/mcp', json=rpc('tools/list')))['tools']
            assert {t['name'] for t in found} == {SEARCH, DETAIL}
        if case == 'audit':
            async with env.fail_commit('prepared'):
                response = await c.post('/mcp', json=call())
        else:
            response = await c.post('/mcp', json=call())
        await denied(env, response, code)


@fixed
async def test_probe_quota_and_receipt(channel, env, monkeypatch, no_business_sql):
    from app.mcp import tools
    monkeypatch.setattr(tools, 'probe_count', AsyncMock(side_effect=[2, 1, 1]))
    async with channel as c:
        for hits, used in [(2, 2), (1, 3)]:
            response = await c.post('/mcp', json=call())
            assert content(response)['rows'] == []
            events = await env.events(response.headers['x-trace-id'])
            assert events[-2]['action'] == 'prepared' and events[-2]['charged'] == hits
            assert events[-1]['action'] == 'sent' and events[-1]['sent'] == hits
            assert await env.used() == used
        await denied(env, await c.post('/mcp', json=call()), 'QUOTA_EXCEEDED', used=3)


@fixed
async def test_asgi_interruption(probe, monkeypatch, no_business_sql):
    from app.mcp import tools
    env, token, _ = probe
    monkeypatch.setattr(tools, 'probe_count', AsyncMock(return_value=1))
    observed = []

    async def broken(scope, receive, send):
        async def interrupt(message):
            if message['type'] == 'http.response.start':
                trace = httpx.Headers(message['headers'])['x-trace-id']
                observed.append(trace)
                assert (await env.events(trace))[-1]['action'] == 'prepared'
                assert await env.used() == 1
            elif message['type'] == 'http.response.body':
                raise ConnectionResetError('probe-private')
            await send(message)
        try:
            await env.app(scope, receive, interrupt)
        except ConnectionResetError:
            pass
        await send({'type': 'http.response.body', 'body': b''})

    async with client(broken, token) as c:
        assert not (await c.post('/mcp', json=call())).content
    assert len(observed) == 1 and await env.used() == 1
    events = await env.events(observed[0])
    clean(events)
    assert events[-1]['action'] == 'unknown' and events[-1]['sent'] is None


@pytest.mark.parametrize('size,length', [(1, 63), (2, 64)])
async def test_empty_is_not_denial(channel, env, size, length):
    filters = YEAR + [{'field': 'position', 'op': 'eq', 'value': '合' * length}]
    async with channel as c:
        result = content(await c.post('/mcp', json=call(QUERY, dict(BASE, filters=filters, page_size=size))))
        assert result['rows'] == [] and result['meta']['next_cursor'] is None
        assert result['meta']['page_size'] == size and result['meta']['returned_rows'] == 0
        assert not result['meta']['has_more'] and await env.used() == 0


@roster
async def test_projection_and_shrink(channel, env):
    args = {**REF, 'fields': ['employee_ref']}
    async with channel as c:
        first = content(await c.post('/mcp', json=call(QUERY, args)))
        assert first['rows'] == [{'employee_ref': 'T01'}, {'employee_ref': 'T02'}]
        assert [col['code'] for col in first['columns']] == ['employee_ref']
        meta = first['meta']
        assert {'object_ref', 'scope', 'grain', 'period', 'filters', 'order', 'source', 'query_time',
                'data_update_time', 'quality', 'request_id', 'trace_id'} <= meta.keys()
        assert meta['synthetic'] is True and meta['snapshot_id'] == 'S1' and meta['has_more']
        assert not {'total', 'total_count', 'hidden_count'} & meta.keys()
        cursor = meta['next_cursor']
        assert cursor
        resume = dict(args, cursor=cursor)
        for extra, code in [({}, 'QUOTA_EXCEEDED'), ({'filters': YEAR, 'page_size': 1}, 'REQUERY_REQUIRED')]:
            denied_page = await c.post('/mcp', json=call(QUERY, resume | extra))
            await denied(env, denied_page, code, used=2)
            assert cursor not in denied_page.text
        page = content(await c.post('/mcp', json=call(QUERY, dict(resume, page_size=1))))
        assert page['rows'] == [{'employee_ref': 'T03'}] and await env.used() == 3
        next_cursor = page['meta']['next_cursor']
        assert next_cursor and next_cursor != cursor
        expanded = call(QUERY, dict(args, cursor=next_cursor, page_size=2))
        await denied(env, await c.post('/mcp', json=expanded), -32602, used=3)
        await denied(env, await c.post('/mcp', json=call(QUERY, dict(resume, page_size=1))), 'QUOTA_EXCEEDED', used=3)


@roster
async def test_inspector_s1(probe):
    import ssl
    from app.core.jwt import create_access_token
    from browser_bridge import inspector
    from test_access_contract import pending
    from test_roster_parity import EXPECTED, portal_rows
    from urllib.parse import parse_qs, urlsplit

    env, _, _ = probe
    await env.guard.set_access(2, True)
    trust = ssl.create_default_context(cafile=str(env.cert))
    async with sandbox.listening(env.app, env.cert, env.key):
        for user in (1, 2):
            async with httpx.AsyncClient(base_url=sandbox.ORIGIN, verify=trust, trust_env=False,
                    headers={'Origin': sandbox.ORIGIN, 'Authorization': 'Bearer '+create_access_token(user)}) as portal:
                path, params, verifier = await pending(env, portal, 'synthetic-'+str(user))
                detail = (await portal.get(path)).json()
                assert detail['display_name'] == ('甲', '乙')[user-1]
                confirmed = await portal.post(path, json=dict(approve=True, csrf=detail['csrf']))
                target = confirmed.json()['redirect_uri']
                assert target.startswith(params['redirect_uri']+'?')
                result = parse_qs(urlsplit(target).query)
                assert result['state'] == [params['state']]
                form = dict(grant_type='authorization_code', code=result['code'][0], code_verifier=verifier,
                            client_id=params['client_id'], resource=params['resource'], redirect_uri=params['redirect_uri'])
                token = (await portal.post('/oauth/token', data=form)).json()['access_token']
            assert await inspector(env.cert, token)
            found = await inspector(env.cert, token, SEARCH, {})
            assert [item['object_ref'] for item in found['structuredContent']['items']] == [REF['object_ref']]
            desc = await inspector(env.cert, token, DETAIL, REF)
            assert [f['code'] for f in desc['structuredContent']['fields']] == FIELDS
            clean([found, desc])
            expected = [r for r in await portal_rows(env, user) if '2026-01-01' <= r[2] < '2027-01-01']
            assert expected == EXPECTED[user]
            args = dict(BASE, filters=YEAR, page_size=2)
            for offset in range(0, len(expected), 2):
                answer = await inspector(env.cert, token, QUERY, args)
                clean(answer)
                page = answer['structuredContent']
                meta = page['meta']
                count = len(page['rows'])
                assert page['rows'] == [dict(zip(FIELDS, row)) for row in expected[offset:offset+2]]
                assert meta['snapshot_id'] == 'S1' and meta['synthetic'] is True and meta['returned_rows'] == count
                assert meta['has_more'] == bool(meta['next_cursor']) == (offset+count < len(expected))
                trace = meta['trace_id']
                audit = await env.events(trace)
                clean(audit)
                assert [e['action'] for e in audit] == ['request', 'prepared', 'sent']
                assert audit[1]['charged'] == audit[1]['hits'] == audit[2]['sent'] == count
                assert all(e['request_id'] == meta['request_id'] for e in audit)
                assert await env.used(user) == offset+count
                print(f'S1 Inspector user={user} received={count} used={offset+count} trace={trace}')
                args['cursor'] = meta['next_cursor']
        assert (await env.used(1), await env.used(2)) == (3, 2)
        async with httpx.AsyncClient(base_url=sandbox.ORIGIN, verify=trust, trust_env=False,
                headers={'Authorization': 'Bearer '+token, 'MCP-Protocol-Version': VERSION,
                         'Accept': 'application/json, text/event-stream'}) as c:
            await env.guard.set_enabled(False, QUERY)
            listing = success(await c.post('/mcp', json=rpc('tools/list')))
            assert {item['name'] for item in listing['tools']} == {SEARCH, DETAIL}
            assert (await inspector(env.cert, token, DETAIL, REF))['structuredContent']['snapshot_id'] == 'S1'
            for stage, code in [('tool', 'NOT_AVAILABLE'), ('platform', 503)]:
                if stage == 'platform':
                    await env.guard.set_enabled(True, QUERY)
                    await env.guard.set_enabled(False)
                response = await c.post('/mcp', json=call(QUERY, dict(BASE, filters=YEAR, page_size=1)))
                trace = response.headers['x-trace-id']
                await denied(env, response, code, used=3)
                assert await env.used(2) == 2
                print(f'S1 stop={stage} received=0 used=2 trace={trace}')
            await env.guard.set_enabled(True)
            assert await inspector(env.cert, token)


@roster
async def test_revoke_view_between_pages(channel, env):
    update = 'UPDATE role_menus SET can_view=$1 WHERE role_id=1 AND menu_id=1'
    async with channel as c:
        hidden = dict(BASE, filters=[dict(field='employee_ref', op='eq', value='T06')])
        assert content(await c.post('/mcp', json=call(QUERY, hidden)))['rows'] == []
        assert await env.used() == 0
        page = content(await c.post('/mcp', json=call()))
        resume = call(QUERY, dict(BASE, cursor=page['meta']['next_cursor'], page_size=1))
        await env.admin.execute(update, False)
        try:
            await denied(env, await c.post('/mcp', json=resume), 'NOT_AVAILABLE', used=2)
        finally:
            await env.admin.execute(update, True)
        await denied(env, await c.post('/mcp', json=resume), 'REQUERY_REQUIRED', used=2)


@roster
async def test_cursor_owner_and_batch(channel, env):
    from app.mcp.guard import digest
    from app.mcp.models import Credential, Grant
    await env.guard.set_access(2, True)
    token, grant = secrets.token_urlsafe(32), uuid4().hex
    now = env.guard.clock()
    try:
        async with env.guard.authorizing(2) as db:
            db.add(Grant(id=grant, user_id=2, client_id='test-client', issuer=sandbox.ORIGIN,
                         resource=sandbox.ORIGIN+'/mcp', scope='hr.read', confirmed_at=now,
                         expires_at=now+timedelta(hours=2)))
            await db.flush()
            db.add(Credential(digest=digest(token), grant_id=grant, family=uuid4().hex, kind='access',
                              expires_at=now+timedelta(minutes=5)))
        async with channel as c, client(env.app, token) as other:
            start = content(await c.post('/mcp', json=call()))
            cursor = start['meta']['next_cursor']
            request = call(QUERY, dict(BASE, cursor=cursor, page_size=1))
            await denied(env, await other.post('/mcp', json=request), 'REQUERY_REQUIRED', used=2)
            changed = await env.admin.execute("UPDATE mcp_cursors SET batch='S2' WHERE digest=$1", digest(cursor))
            assert changed == 'UPDATE 1'
            await denied(env, await c.post('/mcp', json=request), 'REQUERY_REQUIRED', used=2)
    finally:
        await env.guard.revoke(2, grant)
        await env.guard.set_access(2, False)
