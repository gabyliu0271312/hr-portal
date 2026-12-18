import asyncio
import json

import httpx
import pytest

from test_tools_contract import call, client, content, denied

pytestmark = pytest.mark.asyncio(scope='session')


@pytest.mark.parametrize('stage', ['query', 'before_commit', 'after_commit', 'sent'])
async def test_revoke_order(probe, monkeypatch, stage):
    from app.mcp import tools
    env, token, grant = probe
    execute = tools.execute
    if stage in ('query', 'before_commit'):
        async def overlap(*args, **kwargs):
            if stage == 'query':
                await env.guard.revoke(1, grant)
            page = await execute(*args, **kwargs)
            if stage == 'before_commit':
                await env.guard.revoke(1, grant)
            return page
        monkeypatch.setattr(tools, 'execute', overlap)

    async def wrapped(scope, receive, send):
        async def write(message):
            if stage == 'after_commit' and message['type'] == 'http.response.start':
                assert await env.used() == 2
                await env.guard.revoke(1, grant)
            await send(message)
        await env.app(scope, receive, write)

    async with client(wrapped, token) as c:
        response = await c.post('/mcp', json=call())
        events = await env.events(response.headers['x-trace-id'])
        if stage in ('query', 'before_commit'):
            await denied(env, response, 401)
            assert events[-1]['hits'] == 2
        else:
            if stage == 'sent':
                await env.guard.revoke(1, grant)
            assert len(content(response)['rows']) == events[-2]['charged'] == events[-1]['sent'] == 2
        await denied(env, await c.post('/mcp', json=call()), 401, used=0 if stage in ('query','before_commit') else 2)


@pytest.mark.parametrize('fault', ['prepared', 'sent', 'usage', 'timeout'])
async def test_no_fallback(probe, fault, monkeypatch):
    from app.mcp import tools
    env, token, _ = probe
    async with client(env.app, token) as c:
        if fault in ('prepared', 'sent'):
            async with env.fail_commit(fault):
                result = await c.post('/mcp', json=call())
        elif fault == 'usage':
            await env.admin.execute('ALTER TABLE mcp_usage ADD CONSTRAINT test_meter CHECK (used=0) NOT VALID')
            try:
                result = await c.post('/mcp', json=call())
            finally:
                await env.admin.execute('ALTER TABLE mcp_usage DROP CONSTRAINT test_meter')
        else:
            async def timeout(*args, **kwargs):
                raise TimeoutError()
            monkeypatch.setattr(tools, 'execute', timeout)
            await denied(env, await c.post('/mcp', json=call()), 'TIMEOUT')
            return
        if fault == 'sent':
            assert len(content(result)['rows']) == 2
            events = await env.events(result.headers['x-trace-id'])
            assert events[-1]['action'] == 'prepared' and events[-1]['sent'] is None
        else:
            await denied(env, result, 503)
        assert env.guard.audit_failed
        await denied(env, await c.post('/mcp', json=call()), 503, used=2 if fault == 'sent' else 0)


@pytest.mark.parametrize('stop', [False, True])
async def test_inflight_unknown(probe, stop):
    env, token, _ = probe
    observed = []
    async def broken(scope, receive, send):
        async def write(message):
            if message['type'] == 'http.response.start':
                observed.append(httpx.Headers(message['headers'])['x-trace-id'])
                await send(message)
            else:
                if stop:
                    await env.guard.set_enabled(False)
                    await asyncio.sleep(0)
                raise ConnectionResetError()
        try:
            await env.app(scope, receive, write)
        except ConnectionResetError:
            pass
        await send({'type':'http.response.body', 'body':b''})
    async with client(broken, token) as c:
        assert not (await c.post('/mcp', json=call())).content
    assert len(observed) == 1 and await env.used() == 2
    events = await env.events(observed[0])
    assert [e['action'] for e in events] == ['request', 'prepared', 'unknown']
    assert events[-2]['charged'] == 2 and events[-1]['sent'] is None
    assert token not in json.dumps(events)
    if stop:
        async with client(env.app, token) as c:
            await denied(env, await c.post('/mcp', json=call()), 503, used=2)


async def test_audit_privileges(probe):
    from sqlalchemy import text
    env, _, _ = probe
    async with env.sessions() as db:
        for permission in ('SELECT', 'UPDATE', 'DELETE', 'TRUNCATE', 'INSERT'):
            allowed = await db.scalar(text("SELECT has_table_privilege(current_user,'system_logs',:p)"), {'p': permission})
            assert allowed is (permission == 'INSERT')


async def test_untrusted_text_not_executed(probe, monkeypatch):
    from sqlalchemy import event
    from app.core.db import engine
    env, token, _ = probe
    effects = []

    def inspect_sql(conn, cursor, statement, parameters, context, executemany):
        sql = statement.lower().strip()
        if sql.startswith(('insert ', 'update ', 'delete ')) and not sql.startswith((
                'insert into system_logs ', 'insert into mcp_usage ', 'update mcp_usage ',
                'insert into mcp_cursors ', 'update mcp_grants ')):
            effects.append('unexpected write')

    async def reject_outbound(*args, **kwargs):
        effects.append('outbound HTTP')
        raise AssertionError()

    monkeypatch.setattr(httpx.AsyncHTTPTransport, 'handle_async_request', reject_outbound)
    event.listen(engine.sync_engine, 'before_cursor_execute', inspect_sql)
    text = 'synthetic-only: notify, publish, write'
    await env.admin.execute("UPDATE emp_realtime_roster SET position=$1 WHERE employee_no='T01'", text)
    try:
        async with client(env.app, token) as c:
            result = await c.post('/mcp', json=call())
            assert content(result)['rows'][0]['position'] == text
            events = await env.events(result.headers['x-trace-id'])
            assert text not in json.dumps(events) and token not in json.dumps(events)
            assert [e['action'] for e in events] == ['request', 'prepared', 'sent']
            assert all(e['tool'] == 'query_hr_records' for e in events)
            assert not effects
    finally:
        event.remove(engine.sync_engine, 'before_cursor_execute', inspect_sql)
        await env.admin.execute("UPDATE emp_realtime_roster SET position='测试岗一' WHERE employee_no='T01'")
