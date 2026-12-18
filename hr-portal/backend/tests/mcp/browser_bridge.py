import asyncio
import json
import os
import re
import secrets
import ssl
import sys
from contextlib import AsyncExitStack
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit

import httpx
import sandbox
from test_access_contract import CALLBACK, RESOURCE, register, request_params


async def inspector(cert, token, tool=None, arguments=None):
    from app.mcp.guard import TOOLS
    cli = '/opt/verification/client/inspector-linux/node_modules/@modelcontextprotocol/inspector/clients/cli/build/index.js'
    command = ['--method', 'tools/list'] if tool is None else [
        '--method', 'tools/call', '--tool-name', tool, '--tool-args-json', json.dumps(arguments), '--format', 'json', '--quiet']
    with NamedTemporaryFile('w', suffix='.json', dir=cert.parent) as config:
        json.dump({'mcpServers': {'synthetic': {'type': 'http', 'url': RESOURCE,
                   'headers': {'Authorization': 'Bearer '+token}}}}, config)
        config.flush()
        command += ['--config', config.name, '--server', 'synthetic', '--connect-timeout', '5000']
        runner = ("import {readFileSync} from 'node:fs'; const path=process.argv.pop();"
                  "const {runCli}=await import(path);"
                  "await runCli([process.execPath,path,...JSON.parse(readFileSync(0,'utf8'))]); process.exit(0)")
        proc = await asyncio.create_subprocess_exec('node', '--input-type=module', '-e', runner, cli,
            env={**os.environ, 'NODE_EXTRA_CA_CERTS': str(cert)}, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(json.dumps(command).encode()), 15)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode:
            hints = [s for s in ('401', '403', '400', '503', 'timeout', 'config', 'transport', 'protocol', 'UsageError')
                     if s.encode() in out + err]
            print('Inspector failed:', proc.returncode, hints, file=sys.stderr)
            raise RuntimeError('Inspector failed')
        if tool is None:
            return all(name.encode() in out for name in TOOLS)
        value = json.loads(out)
        result = value.get('result', value)
        if 'structuredContent' not in result or result.get('isError'):
            print('Inspector: missing structured result', file=sys.stderr)
            raise RuntimeError('Invalid tool response')
        return result


async def exchange(tab, data, cert):
    params = tab.pop('params')
    verifier = tab.pop('verifier')
    if data.get('state') != params['state']:
        return 403, None
    if data == {'state': params['state'], 'error': 'access_denied'}:
        return 200, {'result': '已取消，未兑换授权码'}
    if set(data) != {'code', 'state'} or not re.fullmatch('[a-zA-Z0-9_-]{32,128}', data['code']):
        return 400, None
    form = dict(grant_type='authorization_code', code=data['code'], client_id=params['client_id'],
                resource=RESOURCE, redirect_uri=CALLBACK, code_verifier=verifier)
    result = await tab['client'].post('/oauth/token', data=form)
    if result.status_code != 200:
        return 403, None
    token = result.json()['access_token']
    tab.update(token=token, offset=0, cursor=None)
    if 'endpoint' in tab:
        tab['refresh'] = dict(client_id=params['client_id'], resource=RESOURCE, grant_type='refresh_token',
                              refresh_token=result.json()['refresh_token'])
    if not await inspector(cert, token):
        return 502, None
    response = await probe(tab)
    if response.status_code != 200 or 'error' in response.json():
        return 502, None
    value = response.json()['result']
    if value.get('isError') or [x['object_ref'] for x in value['structuredContent']['items']] != ['synthetic.roster']:
        return 502, None
    return 200, {'result': '连接成功 · Inspector 已发现 3 个工具，已核对合成花名册目录，未读取明细'}


async def probe(tab):
    return await tab['client'].post('/mcp', headers={'Authorization': 'Bearer '+tab['token'],
        'MCP-Protocol-Version': '2025-06-18', 'Accept': 'application/json, text/event-stream'},
        json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
              'params': {'name': 'search_hr_data_objects', 'arguments': {}}})


async def read_s1(app, cert, tab):
    from test_roster_parity import EXPECTED, FIELDS, YEAR
    offset = tab.get('offset', 0)
    expected = EXPECTED[tab['user']]
    if offset >= len(expected) or 'token' not in tab:
        return 403, None
    args = dict(object_ref='synthetic.roster', fields=FIELDS, filters=YEAR, page_size=2)
    if offset:
        args['cursor'] = tab['cursor']
    result = await inspector(cert, tab['token'], 'query_hr_records', args)
    page = result['structuredContent']
    rows, meta = page['rows'], page['meta']
    count = len(rows)
    more = offset+count < len(expected)
    trace = meta['trace_id']
    events = await app.state.auditor.fetch('SELECT action, metadata_json FROM system_logs WHERE trace_id=$1 ORDER BY id', trace)
    if (rows != [dict(zip(FIELDS, r)) for r in expected[offset:offset+2]] or meta['snapshot_id'] != 'S1'
            or meta['synthetic'] is not True or meta['returned_rows'] != count
            or meta['has_more'] is not more or bool(meta['next_cursor']) != more
            or [e['action'] for e in events] != ['request', 'prepared', 'sent']
            or json.loads(events[1]['metadata_json'])['charged'] != count
            or json.loads(events[2]['metadata_json'])['sent'] != count):
        await app.state.guard.shutdown()
        raise RuntimeError('S1 mismatch')
    tab.update(offset=offset+count, cursor=meta['next_cursor'])
    print(f'S1 browser user={tab["user"]} received={count} trace={trace}', file=sys.stderr)
    return 200, dict(rows=rows, more=more, trace=trace)


async def us2_step(state, tab):
    from test_multi_client import YEAR_PAGE, received, refusal, renew, post
    from test_grants_contract import listing
    from test_quota import one
    from test_roster_parity import EXPECTED
    from test_tools_contract import QUERY, DETAIL, REF

    env, client = state.env, tab['client']
    endpoint = tab.get('endpoint')
    if env.guard.audit_failed or not __debug__:
        raise RuntimeError()
    if tab['user'] == 3 and state.step == 0:
        for role in (1, 2):
            res = await client.put(f'/api/v1/roles/{role}', json={'mcp_access': True})
            assert res.status_code == 200 and res.json()['mcp_access'] is True
        state.manager = client
        state.step = 1
        return 200, {'result': '已准备 S1 固定场景 · 仅 09:32 至 10:00 给甲对应 E'}
    if not endpoint or 'token' not in tab or state.step not in range(1, 7):
        return 403, None
    if endpoint != ('A1', 'B', 'A2', 'A2', 'A2', 'A2')[state.step-1]:
        return 403, None

    async def read(args, expected, total):
        result = await inspector(env.cert, tab['token'], QUERY, args)
        page = result['structuredContent']
        await received(env, page, expected, total, tab['user'])
        return {'rows': page['rows'], 'trace': page['meta']['trace_id']}

    async def export(enabled):
        uri = '/api/v1/roles/1'
        role = (await state.manager.get(uri)).json()
        menu = next(m for m in role['menus'] if m['menu_id'] == 2)
        assert menu['can_export'] is not enabled
        menu['can_export'] = enabled
        saved = await state.manager.put(uri, json={'menus': role['menus'],
                                        'identity_switch_generation': role['identity_switch_generation']})
        assert saved.status_code == 200 and saved.json()['menus'] == role['menus']

    async def reject(code, used):
        await refusal(env, await post(client, tab['token'], one('T03')), code, used)

    if state.step == 1:
        result = await read(YEAR_PAGE, EXPECTED[1][:2], 2)
        result['result'] = '09:00 · A1 实收 2，甲累计 2'
        env.advance(minutes=30)
        tab['token'] = await renew(client, tab['refresh'])
        state.first = tab
    elif state.step == 2:
        result = await read(YEAR_PAGE, EXPECTED[2], 2)
        result['result'] = '09:30 · B 实收 2，乙独立累计 2'
    elif state.step == 3:
        result = await read(one()['params']['arguments'], EXPECTED[1][:1], 3)
        env.advance(minutes=1)
        await reject('QUOTA_EXCEEDED', 3)
        result['result'] = '09:30 · A2 重读 1，甲累计 3；09:31 超额拒绝'
    elif state.step == 4:
        env.advance(minutes=1)
        await export(True)
        result = await read(dict(YEAR_PAGE, mode='bulk'), EXPECTED[1][:2], 5)
        env.advance(minutes=1)
        await reject('QUOTA_EXCEEDED', 5)
        result['result'] = '09:32 · A2 批量实收 2，甲累计 5；09:33 超额拒绝'
    elif state.step == 5:
        grants = await listing(client)
        if grants['A1']['status'] != 'revoked' or grants['A2']['status'] != 'active':
            return 409, None
        first = state.first
        await refusal(env, await post(first['client'], first['token'], one()), 401, 5)
        assert (await first['client'].post('/oauth/token', data=first['refresh'])).status_code == 400
        env.advance(minutes=27)
        await export(False)
        tab['token'] = await renew(client, tab['refresh'])
        result = await read(one('T03')['params']['arguments'], EXPECTED[1][2:], 1)
        result['result'] = 'A1 读取 401、续期失败；10:00 · A2 新窗实收 1'
    else:
        await env.guard.set_enabled(False, QUERY)
        await reject('NOT_AVAILABLE', 1)
        assert await inspector(env.cert, tab['token'], DETAIL, REF)
        await env.guard.set_enabled(True, QUERY)
        await env.guard.set_enabled(False)
        await reject(503, 1)
        await env.guard.set_enabled(True)
        assert (await listing(client))['A1']['status'] == 'revoked'
        assert await inspector(env.cert, tab['token'])
        result = {'result': '单工具停止、全停均零交付；恢复后 A1 仍已撤销，A2 可用'}
    state.step += 1
    return 200, result


async def dispatch(app, cert, stack, tabs, message):
    from app.core.jwt import create_access_token
    op, data = message['op'], message.get('data')
    if op == 'login':
        if data not in ('甲', '乙', '合成管理') or len(tabs) >= 24:
            return 403, None
        user = ('甲', '乙', '合成管理').index(data)+1
        client = await stack.enter_async_context(httpx.AsyncClient(base_url=sandbox.ORIGIN,
            verify=ssl.create_default_context(cafile=str(cert)), trust_env=False,
            headers={'Origin': sandbox.ORIGIN, 'Authorization': 'Bearer '+create_access_token(user)}))
        key = secrets.token_urlsafe(32)
        tabs[key] = dict(user=user, client=client, label=data)
        return 200, {'key': key}
    tab = tabs.get(message.get('key'))
    if not tab:
        return 403, None
    client = tab['client']
    us2 = app.state.delivery.bulk_limit == 5
    if op == 'session':
        return 200, {'id': tab['user'], 'display_name': tab['label'], 's1': app.state.mcp.rows_enabled,
                     'us2': us2, 'endpoint': tab.get('endpoint')}
    if us2 and op == 'scenario':
        from contextlib import redirect_stdout
        with redirect_stdout(sys.stderr):
            return await us2_step(app.state, tab)
    if app.state.mcp.rows_enabled and op == 'finish' and tab['user'] == 3:
        return 200, {'result': '结束 S1 隔离验收'}
    if op == 'page' and not us2 and app.state.mcp.rows_enabled and tab['user'] in (1, 2) and 'token' in tab:
        return await read_s1(app, cert, tab)
    if op == 'start' and tab['user'] in (1, 2):
        if us2:
            endpoint = {(1, 1): 'A1', (2, 2): 'B', (3, 1): 'A2'}.get((app.state.step, tab['user']))
            if not endpoint or any(t.get('endpoint') == endpoint and 'token' in t for t in tabs.values()):
                return 403, None
            tab['endpoint'] = endpoint
        verifier, params = request_params(await register(client, tab.get('endpoint', 'S1 Inspector')))
        result = await client.get('/oauth/authorize', params=params)
        if result.status_code != 303:
            return 403, None
        location = urlsplit(result.headers['location'])
        if location.path != '/' or location.netloc or location.scheme:
            return 403, None
        ref = parse_qs(location.query)['mcp_request'][0]
        tab.update(verifier=verifier, params=params, ref=ref, verify=True)
        return 200, {}
    if op == 'verify' and tab.pop('verify', False):
        app.state.mock_feishu(client, 'synthetic-'+str(tab['user']))
        return 200, {'ref': tab['ref']}
    if op == 'callback' and 'params' in tab:
        return await exchange(tab, data, cert)
    if op == 'check' and 'token' in tab:
        result = await probe(tab)
        if result.status_code == 401:
            if app.state.mcp.rows_enabled:
                trace = result.headers['x-trace-id']
                denied = await app.state.auditor.fetchval(
                    "SELECT count(*) FROM system_logs WHERE trace_id=$1 AND action='denied' AND metadata_json->>'sent'='0'", trace)
                if denied != 1:
                    raise RuntimeError('拒绝回执不符')
                print(f'S1 browser user={tab["user"]} denied=401 received=0 trace={trace}', file=sys.stderr)
            return 200, {'result': '原凭据已被拒绝（401）'}
        if result.status_code == 200 and not result.json().get('result', {}).get('isError') and 'result' in result.json():
            return 200, {'result': '原凭据仍可访问目录'}
        return 403, None
    if op != 'api':
        return 403, None
    method, path = message['method'], message['path']
    if method == 'get' and path in ('/roles', '/roles/1', '/roles/2', '/me/mcp/grants'):
        result = await client.get('/api/v1'+path)
    elif method == 'put' and path in ('/roles/1', '/roles/2'):
        uri = '/api/v1'+path
        before = await client.get(uri)
        if before.status_code != 200 or type(data.get('mcp_access')) is not bool:
            return 403, None
        detail = before.json()
        if any(data.get(k) != detail[k] for k in ('menus', 'name', 'is_active', 'ai_capability_ids', 'identity_switch_generation')) or data.get('description'):
            return 403, None
        result = await client.put(uri, json=data)
    elif method == 'delete' and re.fullmatch('/me/mcp/grants/[a-zA-Z0-9_-]{32}', path):
        result = await client.delete('/api/v1'+path)
    elif path == '/me/mcp/requests/'+tab.get('ref', '') and 'ref' in tab and method in ('get', 'post'):
        result = await client.request(method, '/api/v1'+path, json=data)
        if method == 'post' and result.is_success and not result.json()['redirect_uri'].startswith(CALLBACK+'?'):
            return 403, None
    else:
        return 403, None
    if not result.is_success or result.status_code == 204:
        return result.status_code, None
    return result.status_code, result.json()


async def main():
    async with sandbox.application() as (app, box, password, cert, key):
        async with sandbox.listening(app, cert, key), AsyncExitStack() as stack:
            if app.state.mcp.rows_enabled:
                import asyncpg
                app.state.auditor = await asyncpg.connect(host=sandbox.HOST, port=sandbox.PORT, database=box.database,
                                                          user='mcp_auditor', password=password, ssl=False)
                stack.push_async_callback(app.state.auditor.close)
            tabs = {}
            us2 = app.state.delivery.bulk_limit == 5
            if us2:
                from conftest import Environment
                app.state.env = Environment(app, None, app.state.auditor, cert, key)
                app.state.step = 0
            print('READY-US2' if us2 else 'READY-S1' if app.state.mcp.rows_enabled else 'READY')
            while line := await asyncio.to_thread(sys.stdin.buffer.readline, 32768):
                if not line.endswith(b'\n'):
                    break
                message = {}
                try:
                    message = json.loads(line)
                    status, value = await dispatch(app, cert, stack, tabs, message)
                except Exception as error:
                    print('bridge failure:', type(error).__name__, file=sys.stderr)
                    if app.state.mcp.rows_enabled:
                        break
                    status, value = 500, None
                print(json.dumps([status, value]))
                if status == 200 and message.get('op') == 'finish':
                    break
            if app.state.mcp.rows_enabled:
                from sqlalchemy import select, func
                from app.mcp.models import Grant
                await app.state.guard.shutdown()
                async with app.state.guard.sessions() as db:
                    remaining = await db.scalar(select(func.count()).select_from(Grant).where(Grant.revoked_at.is_(None)))
                revoked = await app.state.auditor.fetchval("SELECT count(*) FROM system_logs WHERE action='revoke'")
                assert not remaining and not app.state.guard.inflight
                mode = 'US2' if us2 else 'S1'
                print(f'{mode} shutdown outstanding={remaining} revocations={revoked}', file=sys.stderr)
    if box.data.parent.exists() or len(asyncio.all_tasks()) != 1:
        raise RuntimeError('隔离资源未清理')
    print('CLOSED')


if __name__ == '__main__':
    asyncio.run(main())
