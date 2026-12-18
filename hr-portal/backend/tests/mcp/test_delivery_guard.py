import asyncio
import socket
import ssl
import sys
from unittest.mock import AsyncMock

import httpx
import sandbox

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.asyncio(scope='session')
QUERY = 'query_hr_records'


async def test_sandbox(env):
    assert not env.app.routes
    assert not any(name.startswith(('app.main', 'app.scheduler', 'app.integrations', 'app.datasources'))
                   for name in sys.modules)
    async with env.sessions() as db:
        assert await db.scalar(text('SELECT count(*) FROM emp_realtime_roster')) == 6
        assert await db.scalar(text('SELECT count(*) FROM mcp_role_access WHERE mcp_access')) == 0
        assert await db.scalar(text("SELECT count(*) FROM information_schema.columns WHERE table_name='roles' AND column_name='mcp_access'")) == 0
        for sql in ('SELECT * FROM system_logs', 'UPDATE system_logs SET status=\'ok\' WHERE false',
                    'DELETE FROM system_logs WHERE false', 'TRUNCATE system_logs'):
            with pytest.raises(DBAPIError) as err:
                await db.execute(text(sql))
            assert err.value.orig.sqlstate == '42501'
            await db.rollback()


@pytest.mark.parametrize('case,reason', [
    ('access', 'FORBIDDEN'), ('inactive', 'FORBIDDEN'), ('switched', 'FORBIDDEN'),
    ('expired', 'INVALID_TOKEN'), ('forged', 'INVALID_TOKEN'), ('revoked', 'INVALID_TOKEN'),
    ('bulk', 'EXPORT_REQUIRED'), ('disabled', 'NOT_AVAILABLE'), ('stop', 'STOPPED'),
    ('policy', 'UNAVAILABLE'), ('quota', 'QUOTA_EXCEEDED'), ('range', 'NOT_AVAILABLE'),
])
async def test_no_delivery(probe, case, reason, monkeypatch):
    env, token, grant = probe
    guard = env.guard
    kwargs = {}
    before = 0
    if case == 'access':
        await guard.set_access(1, False)
    if case == 'inactive':
        await env.admin.execute('UPDATE roles SET is_active=false WHERE id=1')
    if case == 'range':
        await env.admin.execute('UPDATE scope_tags SET org_scope_enabled=false WHERE id=1')
    if case == 'switched':
        kwargs['switched'] = True
    if case == 'expired':
        env.advance(minutes=5)
    if case == 'forged':
        token = 'not-a-delegated-token'
    if case == 'revoked':
        await guard.revoke(1, grant)
    if case == 'bulk':
        kwargs['mode'] = 'bulk'
    if case == 'disabled':
        await guard.set_enabled(False, QUERY)
        assert QUERY not in await guard.tools(token)
        assert len(await guard.tools(token)) == 2
    if case == 'stop':
        await guard.set_enabled(False)
    if case == 'policy':
        monkeypatch.setattr(env.delivery, 'limit', None)
    if case == 'quota':
        await env.delivery.deliver(token, QUERY, AsyncMock(return_value=2), AsyncMock())
        before = 2
    query, send = AsyncMock(return_value=2), AsyncMock()
    result = await env.delivery.deliver(token, QUERY, query, send, **kwargs)
    assert result.status == reason
    send.assert_not_awaited()
    if case != 'quota':
        query.assert_not_awaited()
    assert await env.used() == before
    event = (await env.events(result.trace_id))[-1]
    assert event['action'] == 'denied' and event['reason'] == reason
    assert (event['hits'], event['charged'], event['sent']) == (before, 0, 0)
    assert token not in str(event)


async def test_loopback_https(env):
    trust = ssl.create_default_context(cafile=str(env.cert))
    async with sandbox.listening(env.app, env.cert, env.key):
        async with httpx.AsyncClient(verify=trust, trust_env=False) as client:
            for path in ('/mcp', '/oauth/authorize', '/api/v1/me/mcp/grants'):
                assert (await client.get(sandbox.ORIGIN + path)).status_code == 404
        with pytest.raises(OSError):
            async with sandbox.listening(env.app, env.cert, env.key):
                pytest.fail('duplicate listener')
        for host, context in [('wrong.test', trust), ('portal.test', ssl.create_default_context())]:
            with pytest.raises(ssl.SSLCertVerificationError):
                await asyncio.open_connection(sandbox.HOST, 443, ssl=context, server_hostname=host)
    with socket.socket() as sock:
        assert sock.connect_ex((sandbox.HOST, 443)) != 0


async def test_commit_before_send(probe):
    env, token, _ = probe

    async def send(trace):
        assert await env.used() == 2
        assert (await env.events(trace))[-1]['action'] == 'prepared'

    result = await env.delivery.deliver(token, QUERY, AsyncMock(return_value=2), send)
    events = await env.events(result.trace_id)
    assert [e['action'] for e in events] == ['request', 'prepared', 'sent']
    assert events[1]['charged'] == 2 and events[2]['sent'] == 2
    assert token not in str(events) and 'HIDDEN-' not in str(events)


async def test_revoked_after_query(probe):
    env, token, grant = probe

    async def query(subject):
        await env.guard.revoke(1, grant)
        return 2

    send = AsyncMock()
    result = await env.delivery.deliver(token, QUERY, query, send)
    assert result.status == 'INVALID_TOKEN'
    assert (await env.events(result.trace_id))[-1]['hits'] == 2
    send.assert_not_awaited()
    assert await env.used() == 0


async def test_revoke_after_prepare(probe):
    env, token, grant = probe

    async def send(trace):
        await env.guard.revoke(1, grant)
        assert await env.used() == 2

    result = await env.delivery.deliver(token, QUERY, AsyncMock(return_value=2), send)
    assert result.status == 'sent'
    assert (await env.events(result.trace_id))[-1]['sent'] == 2
    again = AsyncMock()
    assert (await env.delivery.deliver(token, QUERY, AsyncMock(return_value=1), again)).status == 'INVALID_TOKEN'
    again.assert_not_awaited()
    assert await env.used() == 2


async def test_concurrent_prepare(probe):
    env, token, _ = probe
    barrier = asyncio.Barrier(2)

    async def query(subject):
        await asyncio.wait_for(barrier.wait(), 3)
        return 2

    send = AsyncMock()
    results = await asyncio.gather(*(env.delivery.deliver(token, QUERY, query, send) for _ in range(2)))
    assert {r.status for r in results} == {'sent', 'QUOTA_EXCEEDED'}
    send.assert_awaited_once()
    assert await env.used() == 2


async def test_permission_change_discards_page(probe):
    env, token, _ = probe

    async def query(subject):
        await env.guard.set_access(1, False)
        await env.guard.set_access(1, True)
        return 2

    send = AsyncMock()
    result = await env.delivery.deliver(token, QUERY, query, send)
    assert result.status == 'REQUERY_REQUIRED'
    send.assert_not_awaited()
    assert await env.used() == 0


async def test_stop_revoke_resume(probe):
    env, token, grant = probe
    from app.mcp.guard import Denied
    await env.guard.set_enabled(False)
    with pytest.raises(Denied, match='STOPPED'):
        async with env.guard.authorizing(1):
            pytest.fail('authorization during stop')
    with pytest.raises(Denied, match='STOPPED'):
        async with env.guard.renewing('not-a-token', 'test-client'):
            pytest.fail('renewal during stop')
    await env.guard.set_access(1, False)
    await env.guard.revoke(1, grant)
    await env.guard.set_enabled(True)
    await env.guard.set_access(1, True)
    with pytest.raises(Denied, match='INVALID_TOKEN'):
        await env.guard.tools(token)


@pytest.mark.parametrize('stage', ['prepared', 'sent'])
async def test_audit_commit_failure(probe, stage):
    env, token, _ = probe
    send = AsyncMock()
    async with env.fail_commit(stage):
        result = await env.delivery.deliver(token, QUERY, AsyncMock(return_value=2), send)
    events = await env.events(result.trace_id)
    if stage == 'prepared':
        assert result.status == 'UNAVAILABLE'
        assert events[-1]['action'] == 'denied' and events[-1]['sent'] == 0
        assert await env.used() == 0
        send.assert_not_awaited()
    else:
        assert result.status == 'unknown'
        assert 'sent' not in [e['action'] for e in events]
        assert events[-1]['sent'] is None and await env.used() == 2
        send.assert_awaited_once()
    again = AsyncMock()
    assert (await env.delivery.deliver(token, QUERY, AsyncMock(return_value=1), again)).status == 'UNAVAILABLE'
    again.assert_not_awaited()


async def test_invalid_delegations_and_account(probe):
    env, token, grant = probe
    from app.mcp.guard import Denied
    await env.guard.revoke(2, grant)
    assert QUERY in await env.guard.tools(token)
    async with env.admin.transaction():
        await env.admin.execute('UPDATE users SET is_active=false WHERE id=1')
    try:
        with pytest.raises(Denied, match='FORBIDDEN'):
            await env.guard.tools(token)
    finally:
        await env.admin.execute('UPDATE users SET is_active=true WHERE id=1')
    await env.admin.execute("UPDATE mcp_grants SET resource='https://portal.test/other' WHERE id=$1", grant)
    with pytest.raises(Denied, match='INVALID_TOKEN'):
        await env.guard.tools(token)


async def test_shutdown(probe):
    env, token, grant = probe
    await env.guard.shutdown()
    assert not await env.admin.fetchval('SELECT count(*) FROM mcp_grants WHERE revoked_at IS NULL')
    assert not await env.admin.fetchval("SELECT enabled FROM mcp_control WHERE name='platform'")
    assert await env.auditor.fetchval("SELECT count(*) FROM system_logs WHERE action='revoke' AND metadata_json->>'grant_id'=$1", grant) == 1


@pytest.mark.parametrize('stop', [False, True])
async def test_interrupted(probe, stop):
    env, token, _ = probe
    started = asyncio.Event()

    async def send(trace):
        started.set()
        if stop:
            await asyncio.Event().wait()
        raise ConnectionResetError('SENSITIVE-not-for-audit')

    task = asyncio.create_task(env.delivery.deliver(token, QUERY, AsyncMock(return_value=2), send))
    await asyncio.wait_for(started.wait(), 3)
    if stop:
        await env.guard.set_enabled(False)
    result = await asyncio.wait_for(task, 3)
    assert result.status == 'unknown' and await env.used() == 2
    events = await env.events(result.trace_id)
    assert events[-1]['action'] == 'unknown' and events[-1]['sent'] is None
    assert 'SENSITIVE-' not in str(events) and len(events) == 3
