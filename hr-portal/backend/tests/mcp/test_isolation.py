import asyncio
import os
import socket
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import asyncpg
import pytest

import sandbox


@pytest.mark.parametrize('case,reason', [
    ('marker', '合成验收标记'), ('env', '禁止继承'), ('network', '回环接口'),
    ('dns', '测试域'), ('host', '本地目标'), ('batch', '合成批次'),
])
def test_reject_before_start(monkeypatch, case, reason):
    if case == 'marker':
        monkeypatch.delenv('MCP_TEST_SANDBOX')
    elif case == 'env':
        monkeypatch.setenv('DB_NAME', 'not-sandbox')
    elif case == 'network':
        monkeypatch.setattr(socket, 'if_nameindex', lambda: [(1, 'lo'), (2, 'eth0')])
    elif case == 'dns':
        monkeypatch.setattr(socket, 'getaddrinfo', lambda *_: [(0, 0, 0, '', ('192.0.2.1', 443))])
    elif case == 'host':
        monkeypatch.setattr(sandbox, 'HOST', '192.0.2.1')
    else:
        monkeypatch.setattr(sandbox, 'BATCH', 'not-synthetic')
    spawn = Mock(side_effect=AssertionError('unexpected process'))
    connect = AsyncMock(side_effect=AssertionError('unexpected connection'))
    monkeypatch.setattr(subprocess, 'run', spawn)
    monkeypatch.setattr(asyncpg, 'connect', connect)
    monkeypatch.setattr(socket, 'create_connection', Mock(side_effect=AssertionError))

    async def start():
        async with sandbox.isolated_postgres():
            pytest.fail('unexpected startup')

    with pytest.raises(RuntimeError, match=reason):
        asyncio.run(start())
    spawn.assert_not_called()
    connect.assert_not_called()
    socket.create_connection.assert_not_called()
    assert 'app' not in sys.modules


def test_regular_entry_has_no_mcp():
    source = Path('app/main.py').read_text().lower()
    assert 'app.mcp' not in source and '/mcp' not in source and 'tests.mcp' not in source
    assert not any(name.startswith(('app.main', 'app.scheduler', 'app.integrations', 'app.datasources'))
                   for name in sys.modules)


@pytest.mark.skipif(os.getenv('MCP_STAGE') != 'tools', reason='需要角色和原花名册路由')
@pytest.mark.asyncio(scope='session')
async def test_ordinary_routes_without_mcp_tables(env):
    import httpx
    from fastapi import FastAPI
    from sqlalchemy import event, text
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.core.db import Base, engine, get_session
    from app.core.jwt import create_access_token
    from app.data.router import router as data
    from app.roles.router import router as roles
    from app.users.models import Role

    assert not any(name.startswith('mcp_') for name in Base.metadata.tables)
    assert 'mcp_access' not in Role.__table__.columns
    ordinary = FastAPI()
    ordinary.include_router(roles, prefix='/api/v1')
    ordinary.include_router(data, prefix='/api/v1')

    async def regular_session():
        async with AsyncSession(engine, expire_on_commit=False) as db:
            await db.execute(text('SET TRANSACTION READ ONLY'))
            yield db

    ordinary.dependency_overrides[get_session] = regular_session
    touches = []

    def observe(conn, cursor, statement, parameters, context, executemany):
        if 'mcp_' in statement.lower():
            touches.append(True)

    event.listen(engine.sync_engine, 'before_cursor_execute', observe)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=ordinary), base_url=sandbox.ORIGIN,
                                     trust_env=False) as client:
            for path in ('/mcp', '/oauth/authorize', '/api/v1/me/mcp/grants', '/.well-known/oauth-authorization-server'):
                assert (await client.get(path)).status_code == 404
            client.headers['Authorization'] = 'Bearer '+create_access_token(3)
            role = await client.get('/api/v1/roles/1')
            assert role.status_code == 200 and 'mcp_access' not in role.json()
            if os.getenv('MCP_TEST_ROWS') == '022-S1-approved':
                for user, expected in ((1, ['T01', 'T02', 'T03', 'T05']), (2, ['T02', 'T04'])):
                    client.headers['Authorization'] = 'Bearer '+create_access_token(user)
                    result = await client.get('/api/v1/data/emp_realtime_roster')
                    assert result.status_code == 200 and result.json()['total'] == len(expected)
                    assert [row['employee_no'] for row in result.json()['items']] == expected
                    assert 'HIDDEN-' not in result.text and 'SENSITIVE-' not in result.text
        assert not touches
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', observe)


@pytest.mark.skipif(os.getenv('MCP_TEST_ROWS') != '022-S1-approved', reason='仅获批 S1 明细回归')
@pytest.mark.asyncio(scope='session')
async def test_s1_connections_writes_and_diagnostics(probe, monkeypatch, caplog, capsys):
    from sqlalchemy import event
    from app.core.db import engine
    from test_access_contract import browser, consent
    from test_tools_contract import BASE, QUERY, call, client, content, denied

    env, _, _ = probe
    forbidden = []
    connect = socket.socket.connect

    def check_connection(sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6) and address not in ((sandbox.HOST, sandbox.PORT), (sandbox.HOST, 443)):
            forbidden.append('connection')
            raise AssertionError('连接越界')
        return connect(sock, address)

    def check_write(conn, cursor, statement, parameters, context, executemany):
        sql = statement.lower().strip()
        if not sql.startswith(('select ', 'insert into system_logs ', 'insert into mcp_', 'update mcp_')):
            forbidden.append('write')
            raise AssertionError('非预期 SQL')

    monkeypatch.setattr(socket.socket, 'connect', check_connection)
    caplog.set_level('INFO', logger='app.mcp')
    event.listen(engine.sync_engine, 'before_cursor_execute', check_write)
    try:
        async with browser(env) as portal:
            form = await consent(env, portal)
            tokens = (await portal.post('/oauth/token', data=form)).json()
            secret = tokens['access_token']
            async with client(env.app, secret) as c:
                page = content(await c.post('/mcp', json=call()))
                cursor = page['meta']['next_cursor']
                assert cursor and len(page['rows']) == 2
                async with env.fail_commit('prepared'):
                    result = await c.post('/mcp', json=call(QUERY, dict(BASE, cursor=cursor, page_size=1)))
                await denied(env, result, 503, used=2)
                assert env.guard.audit_failed and not forbidden
                output = capsys.readouterr()
                diagnostic = caplog.text + output.out + output.err
                assert result.headers['x-trace-id'] in diagnostic
                values = [secret, tokens['refresh_token'], form['code'], form['code_verifier'], cursor,
                          portal.headers['Authorization'].split()[1], os.environ['DB_PASSWORD'], os.environ['JWT_SECRET'],
                          'HIDDEN-', 'SENSITIVE-', '测试岗', 'T01', 'T02', 'mcp_request=', 'code_challenge=']
                if any(v in diagnostic for v in values):
                    pytest.fail('诊断输出包含禁止内容')
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', check_write)
