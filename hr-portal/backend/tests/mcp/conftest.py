import asyncio
import json
import os
import secrets
from contextlib import asynccontextmanager
from datetime import timedelta
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio

if os.getenv('MCP_TEST_SANDBOX') != '022-synthetic':
    collect_ignore_glob = ['test_*.py']
else:
    import sandbox


class Environment:
    def __init__(self, app, admin, auditor, cert, key):
        self.app = app
        self.guard = app.state.guard
        self.delivery = app.state.delivery
        self.sessions = self.guard.sessions
        self.advance = self.guard.clock.advance
        self.admin = admin
        self.auditor = auditor
        self.cert = cert
        self.key = key
        self.loop = asyncio.get_running_loop()

    async def events(self, trace):
        rows = await self.auditor.fetch('SELECT action, metadata_json FROM system_logs WHERE trace_id=$1 ORDER BY id', trace)
        return [dict(action=r['action'], **json.loads(r['metadata_json'])) for r in rows]

    async def used(self, user_id=1):
        window = self.guard.clock().replace(minute=0, second=0, microsecond=0)
        if self.admin is None:
            from app.mcp.models import Usage
            async with self.sessions() as db:
                entry = await db.get(Usage, (user_id, window))
                return entry.used if entry else 0
        return await self.admin.fetchval('SELECT used FROM mcp_usage WHERE user_id=$1 AND window_start=$2', user_id, window) or 0

    @asynccontextmanager
    async def fail_commit(self, stage):
        assert stage in ('prepared', 'sent')
        await self.admin.execute(f"""
            CREATE OR REPLACE FUNCTION fail_audit() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'synthetic commit failure'; END $$;
            CREATE CONSTRAINT TRIGGER fail_audit AFTER INSERT ON system_logs DEFERRABLE INITIALLY DEFERRED
            FOR EACH ROW WHEN (NEW.action='{stage}') EXECUTE FUNCTION fail_audit();
        """)
        try:
            yield
        finally:
            await self.admin.execute('DROP TRIGGER fail_audit ON system_logs')

    async def start_case(self):
        from app.mcp.guard import digest
        from app.mcp.models import Credential, Grant
        self.advance(hours=1)
        self.guard.audit_failed = False
        await self.admin.execute('UPDATE roles SET is_active=true WHERE id=1; UPDATE scope_tags SET org_scope_enabled=true WHERE id=1')
        await self.guard.set_enabled(True)
        await self.guard.set_enabled(True, 'query_hr_records')
        await self.guard.set_access(1, True)
        token, grant = secrets.token_urlsafe(32), uuid4().hex
        now = self.guard.clock()
        async with self.guard.authorizing(1) as db:
            db.add(Grant(id=grant, user_id=1, client_id='test-client', issuer=sandbox.ORIGIN,
                         resource=sandbox.ORIGIN+'/mcp', scope='hr.read', confirmed_at=now,
                         expires_at=now+timedelta(hours=2)))
            await db.flush()
            db.add(Credential(digest=digest(token), grant_id=grant, family=uuid4().hex, kind='access',
                              expires_at=now+timedelta(minutes=5)))
        return self, token, grant


@pytest_asyncio.fixture(scope='session')
async def env():
    async with sandbox.application() as (app, box, password, cert, key):
        admin = await asyncpg.connect(host=str(box.data.parent), user='postgres', database=box.database, port=sandbox.PORT)
        auditor = await asyncpg.connect(host=sandbox.HOST, port=sandbox.PORT, database=box.database,
                                        user='mcp_auditor', password=password, ssl=False)
        try:
            yield Environment(app, admin, auditor, cert, key)
        finally:
            await auditor.close()
            await admin.close()


@pytest.fixture
def probe(env):
    return env.loop.run_until_complete(env.start_case())
