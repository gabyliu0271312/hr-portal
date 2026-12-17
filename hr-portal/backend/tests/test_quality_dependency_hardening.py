from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.dialects import postgresql

from app.people_avatar import _refresh_urls
from app.scheduler.engine import SchedulerEngine
from app.scheduler.handlers import get_handler
from app.warehouse.quality_engine import _ENGINE_MAP, execute_quality_rule
from app.warehouse.quality_service import _relation_dependency_tables


def test_relation_dependency_index_tracks_both_relation_tables():
    rule = SimpleNamespace(rule_type="relation_cardinality", rule_config={"relation_id": 251})
    relation = SimpleNamespace(id=251, left_alias="allocation", right_alias="factor")

    assert _relation_dependency_tables(
        rule, relation, {"allocation": "emp_monthly_allocation", "factor": "dwd_factor"}
    ) == {"emp_monthly_allocation", "dwd_factor"}


def test_relation_dependency_index_ignores_nonmatching_rule():
    rule = SimpleNamespace(rule_type="relation_cardinality", rule_config={"relation_id": 252})
    relation = SimpleNamespace(id=251, left_alias="left", right_alias="right")

    assert _relation_dependency_tables(rule, relation, {"left": "a", "right": "b"}) == set()


class _SessionContext:
    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        return self.db

    async def __aexit__(self, *args):
        return False


class _InternalJobDb:
    def __init__(self):
        self.statements = []
        self.commits = 0

    async def execute(self, statement):
        self.statements.append(statement)

    async def commit(self):
        self.commits += 1


@pytest.mark.asyncio
@pytest.mark.parametrize('provider', ['none', 'feishu'])
async def test_internal_quality_queue_creation_is_atomic_upsert(monkeypatch, provider):
    from app.core.config import settings
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_PROVIDER', provider)
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', False)
    db = _InternalJobDb()
    engine = SchedulerEngine(lambda: _SessionContext(db))

    await engine._ensure_internal_jobs()

    assert db.commits == 1
    count = 11 if provider == 'feishu' else 10
    assert len(db.statements) == count
    sql = "\n".join(
        str(statement.compile(dialect=postgresql.dialect()))
        for statement in db.statements
    )
    assert sql.count("ON CONFLICT (kind, business_id) DO NOTHING") == count
    jobs = {params["kind"]: params for statement in db.statements if (params := statement.compile().params)}
    if provider == 'feishu':
        job = jobs.pop('performance_okr_metadata')
        assert job['cron'] == '* * * * *' and job['business_id'] == 0
        assert get_handler(job['kind']).__name__ == '_handler_performance_okr_metadata'
    assert list(jobs) == [
        "quality_queue",
        "cost_center_notification_queue",
        "performance_result_opening",
        "performance_reconsideration",
        "performance_lifecycle_notices",
        "performance_comparison",
        "performance_cycle_lifecycle",
        "performance_start_recovery",
        "performance_employment_sync",
        "people_avatar_refresh",
    ]
    assert jobs["performance_cycle_lifecycle"]["cron"] == "*/5 * * * *"
    assert jobs["performance_start_recovery"]["cron"] == "* * * * *"
    assert jobs["performance_employment_sync"]["cron"] == "0 9 * * *"
    assert jobs["people_avatar_refresh"]["cron"] == "*/2 * * * *"
    assert jobs["people_avatar_refresh"]["business_id"] == 0
    assert get_handler("people_avatar_refresh").__name__ == "_handler_people_avatar_refresh"


@pytest.mark.asyncio
async def test_performance_directory_job_respects_rollout_and_never_uses_automation(monkeypatch):
    from unittest.mock import AsyncMock
    from app.auth import performance_employee
    from app.core import db as database
    from app.core.config import settings

    db = _InternalJobDb()
    engine = SchedulerEngine(lambda: _SessionContext(db))
    job = SimpleNamespace(kind='performance_feishu_directory', business_id=0, enabled=True)
    handler = get_handler(job.kind)
    refresh = AsyncMock(return_value={'matched': 2, 'unmatched': 1})
    monkeypatch.setattr(performance_employee, 'refresh_directory', refresh)
    monkeypatch.setattr(database, 'get_session_factory', lambda: lambda: _SessionContext(db))
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', False)
    assert (await handler(job, None, 'cron'))[0] == 0
    refresh.assert_not_awaited()
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', True)
    await engine._ensure_internal_jobs()
    jobs = [s.compile().params for s in db.statements if s.compile().params['kind'] == job.kind]
    assert len(jobs) == 1 and jobs[0]['cron'] == '17 */6 * * *' and jobs[0]['business_id'] == 0
    assert (await handler(job, None, 'cron'))[0] == 2
    refresh.assert_awaited_once_with(db)
    engine._session_factory = lambda: pytest.fail('目录维护不应触发自动通知')
    await engine._publish_job_events(job_id=1, kind=job.kind, run_id=1, status='success', rows=2, message='', db=db)


@pytest.mark.asyncio
async def test_avatar_read_uses_current_roster_and_rejects_an_old_binding(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock, Mock

    from sqlalchemy import Column, MetaData, String, Table, create_engine

    from app import people_avatar as avatar
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import User

    roster = Table("roster", MetaData(), Column("employee_no", String), Column("full_name", String))
    monkeypatch.setattr(avatar, "_roster", lambda: roster)
    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "test_app")
    external = Mock(side_effect=AssertionError("avatar reads must stay local"))
    monkeypatch.setattr(avatar, "get_feishu_client", external)
    users = User.__table__
    links = PerformanceIdentityLink.__table__
    url = "https://image.test/avatar"
    with create_engine("sqlite://").begin() as conn:
        for table in (users, links, roster, avatar._CACHE):
            table.create(conn)
        conn.execute(users.insert().values(id=1, login_name="sample", display_name="Account Alias", password_hash="unused", is_active=True, feishu_user_id="ou_original"))
        conn.execute(links.insert().values(id=1, portal_user_id=1, employee_no="E1", is_active=True))
        conn.execute(roster.insert(), [{"employee_no": "E1", "full_name": " 张三"}, {"employee_no": " E2 ", "full_name": "李四"}])
        conn.execute(avatar._CACHE.insert().values(app_id="test_app", subject_kind="employee", subject_ref="E1",
                     binding_key=avatar._Subject(open_id="ou_original").binding_key, open_id="ou_original",
                     avatar_url=url, next_refresh_at=datetime.now(UTC)))
        db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute))
        fields = await avatar.load_avatar_fields(db, employee_nos=["E1", "E2", "unknown"], portal_user_ids=[1])
        assert fields == {
            "E1": {"avatar_url": url, "avatar_fallback_text": "张"},
            "E2": {"avatar_url": None, "avatar_fallback_text": "李"},
            "unknown": {"avatar_url": None, "avatar_fallback_text": None},
            1: {"avatar_url": url, "avatar_fallback_text": "张"},
        }
        conn.execute(users.update().values(feishu_user_id="ou_new"))
        conn.execute(roster.update().where(roster.c.employee_no == "E1").values(full_name="陈三"))
        for app_id in ("test_app", ""):
            monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", app_id)
            fields = await avatar.load_avatar_fields(db, employee_nos=["E1"], portal_user_ids=[1])
            assert fields["E1"] == fields[1] == {"avatar_url": None, "avatar_fallback_text": "陈"}
    external.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("url,cache_available,expected", [
    ("https://image.test/scan", True, "https://image.test/scan"),
    (None, True, None),
    ("http://image.test/unsafe", True, None),
    ("https://image.test/scan", False, None),
])
async def test_feishu_login_avatar_is_available_to_me_without_employee_link(monkeypatch, url, cache_available, expected):
    from contextlib import asynccontextmanager
    from unittest.mock import AsyncMock, Mock

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app import people_avatar as avatar
    from app.auth import router as auth
    from app.auth.feishu_client import FeishuUser
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import Role, User, UserRole

    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "test_app")
    monkeypatch.setattr(avatar.settings, "FEISHU_SSO_ENABLED", True)
    monkeypatch.setattr(avatar.settings, "FEISHU_DOCUMENT_TITLE_ENABLED", False)
    monkeypatch.setattr(avatar, "_roster", lambda: None)
    external = Mock(side_effect=AssertionError("login and /me must not call the contact API"))
    monkeypatch.setattr(avatar, "get_feishu_client", external)
    monkeypatch.setattr(auth, "get_user_menus", AsyncMock(return_value=[]))
    identity = FeishuUser("ou_scan", "User", "sample@example.test", None, avatar_url=url)
    monkeypatch.setattr(auth.feishu_client, "exchange_user_info", AsyncMock(return_value=identity))
    engine = create_engine("sqlite://")
    tables = [User.__table__, Role.__table__, UserRole.__table__, PerformanceIdentityLink.__table__]
    if cache_available:
        tables.append(avatar._CACHE)
    User.metadata.create_all(engine, tables=tables)
    with Session(engine) as session:
        session.add(User(id=7, login_name="sample", display_name="Alias", email=identity.email,
                         password_hash="unused", is_active=True))
        session.commit()

        @asynccontextmanager
        async def begin_nested():
            with session.begin_nested():
                yield

        db = SimpleNamespace(execute=AsyncMock(side_effect=session.execute), flush=AsyncMock(side_effect=session.flush),
                             commit=AsyncMock(side_effect=session.commit), begin_nested=begin_nested)
        assert (await auth.feishu_callback("code", db)).access_token
        db.commit.assert_awaited_once()
    with Session(engine) as session:
        user = session.get(User, 7)
        assert user.feishu_user_id == "ou_scan" and user.last_login_at is not None
        if cache_available:
            db = SimpleNamespace(execute=AsyncMock(side_effect=session.execute))
            me = await auth.me(user, db)
            assert me.user.avatar_url == expected
            assert me.user.avatar_fallback_text is None
            if expected:
                user.feishu_user_id = "ou_changed"
                assert (await auth.me(user, db)).user.avatar_url is None
    external.assert_not_called()
    engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["orphan", "redirected", "denied", "unavailable", "expired"])
async def test_avatar_refresh_does_not_erase_fresh_login_cache(monkeypatch, outcome):
    from contextlib import asynccontextmanager
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock

    from sqlalchemy import create_engine, select

    from app import people_avatar as avatar

    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "test_app")
    monkeypatch.setattr(avatar.settings, "FEISHU_APP_SECRET", "test-secret")
    monkeypatch.setattr(avatar, "get_feishu_client", lambda: SimpleNamespace(_ensure_token=AsyncMock(return_value="test")))
    monkeypatch.setattr(avatar, "_subjects", AsyncMock(return_value=({("portal", "7"): avatar._Subject(open_id="ou_scan")}, {})))
    login_url, job_url = "https://image.test/scan", "https://image.test/job"
    with create_engine("sqlite://").begin() as conn:
        avatar._CACHE.create(conn)

        @asynccontextmanager
        async def begin_nested():
            with conn.begin_nested():
                yield

        db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute), scalar=AsyncMock(return_value=True),
                             refresh=AsyncMock(), flush=AsyncMock(), begin_nested=begin_nested)

        async def due(*args):
            if outcome in ("orphan", "expired"):
                await avatar.cache_login_avatar(db, 7, "ou_scan", login_url)
            if outcome == "expired":
                conn.execute(avatar._CACHE.update().values(next_refresh_at=datetime.now(UTC) - timedelta(hours=1)))
            return {("portal", "7"): outcome != "orphan"}

        async def refresh_urls(*args):
            if outcome != "expired":
                await avatar.cache_login_avatar(db, 7, "ou_scan", login_url)
            if outcome == "denied":
                return {}, True, True, set()
            if outcome == "unavailable":
                return {}, False, False, {"ou_scan"}
            return {"ou_scan": job_url}, False, False, set()

        monkeypatch.setattr(avatar, "_due_subjects", due)
        monkeypatch.setattr(avatar, "_refresh_urls", refresh_urls)
        await avatar.refresh_avatar_cache(db, SimpleNamespace(enabled=True, payload={}))
        assert conn.execute(select(avatar._CACHE.c.avatar_url)).scalar_one() == (job_url if outcome == "expired" else login_url)


@pytest.mark.asyncio
async def test_avatar_refresh_queue_only_registers_local_hints(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from app import people_avatar as avatar

    db = SimpleNamespace(flush=AsyncMock(), execute=AsyncMock(), commit=AsyncMock(), begin_nested=lambda: _SessionContext(None))
    external = Mock(side_effect=AssertionError("queueing a refresh must not call Feishu"))
    monkeypatch.setattr(avatar, "get_feishu_client", external)
    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "")
    await avatar.queue_avatar_refresh(db, ["E1"])
    db.flush.assert_not_awaited()
    db.execute.assert_not_awaited()

    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "test_app")
    await avatar.queue_avatar_refresh(db, ["E1", "E1", "E2", ""])
    db.flush.assert_awaited_once()
    db.execute.assert_awaited_once()
    statement = db.execute.call_args.args[0].compile(dialect=postgresql.dialect())
    assert sorted(value for key, value in statement.params.items() if key.startswith("subject_ref_")) == ["E1", "E2"]
    assert "ON CONFLICT (app_id, subject_kind, subject_ref) DO UPDATE" in str(statement)
    db.commit.assert_not_awaited()
    external.assert_not_called()


@pytest.mark.asyncio
async def test_avatar_old_empty_cache_is_requeued_once_per_app(monkeypatch):
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock
    from sqlalchemy import create_engine
    from app import people_avatar as avatar
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import User

    monkeypatch.setattr(avatar, '_roster', lambda: None)
    now = datetime.now(UTC)
    with create_engine('sqlite://').begin() as conn:
        for table in (User.__table__, PerformanceIdentityLink.__table__, avatar._CACHE):
            table.create(conn)
        conn.exec_driver_sql('CREATE TABLE performance_project_members (employee_no TEXT)')
        conn.exec_driver_sql("INSERT INTO performance_project_members VALUES ('A')")
        conn.execute(avatar._CACHE.insert(), [dict(app_id=app, subject_kind='employee', subject_ref='A',
            binding_key='roster:' + 'a'*64, next_refresh_at=now + timedelta(hours=22)) for app in ('first', 'other')])
        db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute))
        assert await avatar._due_subjects(db, 'first', now) == {('employee','A'): True}
        binding = avatar._Subject(status='在职', contacts=(('email','a@test.invalid'),)).binding_key
        assert len(binding) <= 72
        conn.execute(avatar._CACHE.update().where(avatar._CACHE.c.app_id == 'first').values(binding_key=binding))
        assert await avatar._due_subjects(db, 'first', now) == {}
        assert await avatar._due_subjects(db, 'other', now) == {('employee','A'): True}


@pytest.fixture
def old_avatar_cache(monkeypatch):
    import hashlib
    import json
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock, Mock
    from sqlalchemy import Column, MetaData, String, Table, create_engine
    from app import people_avatar as avatar

    roster = Table('roster', MetaData(), *(Column(k, String) for k in ('employee_no', 'corporate_email', 'active_status')))
    monkeypatch.setattr(avatar, '_roster', lambda: roster)
    monkeypatch.setattr(avatar.settings, 'FEISHU_APP_ID', 'app')
    monkeypatch.setattr(avatar.settings, 'FEISHU_APP_SECRET', 'secret')
    monkeypatch.setattr(avatar, 'get_feishu_client', Mock(return_value=SimpleNamespace(_ensure_token=AsyncMock(return_value='test'))))
    expires = datetime.now(UTC) + timedelta(hours=3)
    with create_engine('sqlite://').begin() as conn:
        for table in (avatar.User.__table__, avatar.PerformanceIdentityLink.__table__, roster, avatar._CACHE):
            table.create(conn)
        conn.exec_driver_sql('CREATE TABLE performance_project_members (employee_no TEXT)')
        for no in 'ABCDE':
            email = no.lower() + '@example.test'
            conn.execute(roster.insert().values(employee_no=no, corporate_email=email, active_status='在职'))
            binding = 'roster:' + hashlib.sha256(json.dumps([['email', email]]).encode()).hexdigest()
            conn.execute(avatar._CACHE.insert().values(app_id='app', subject_kind='employee', subject_ref=no,
                binding_key=binding, open_id='ou_' + no if no != 'E' else None,
                avatar_url='https://img.test/' + no if no != 'E' else None, next_refresh_at=expires))
        db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute), scalar=AsyncMock(return_value=True), refresh=AsyncMock())
        yield avatar, conn, db, roster


@pytest.mark.asyncio
async def test_old_avatar_read_requires_independent_owner_and_fresh_matching_contacts(old_avatar_cache, monkeypatch):
    from datetime import UTC, datetime, timedelta
    avatar, conn, db, roster = old_avatar_cache
    users = avatar.User.__table__
    links = avatar.PerformanceIdentityLink.__table__

    async def photo():
        return (await avatar.load_avatar_fields(db, employee_nos=['A']))['A']['avatar_url']

    assert await photo() is None
    conn.execute(users.insert().values(id=1, login_name='sample', display_name='sample', password_hash='unused',
                                       is_active=True, feishu_user_id='ou_A'))
    conn.execute(links.insert().values(id=1, portal_user_id=1, employee_no='A', is_active=True))
    assert await photo() == 'https://img.test/A'
    monkeypatch.setattr(avatar.settings, 'FEISHU_APP_ID', 'other')
    assert await photo() is None
    monkeypatch.setattr(avatar.settings, 'FEISHU_APP_ID', 'app')
    conn.execute(users.update().values(feishu_user_id='ou_new'))
    assert await photo() is None
    conn.execute(users.update().values(feishu_user_id='ou_A'))
    row = roster.update().where(roster.c.employee_no == 'A')
    conn.execute(row.values(corporate_email='changed@example.test'))
    assert await photo() is None
    conn.execute(row.values(corporate_email='a@example.test', active_status='离职'))
    assert await photo() is None
    conn.execute(row.values(active_status='在职'))
    conn.execute(roster.insert().values(employee_no='A', active_status='在职'))
    assert await photo() is None
    conn.execute(roster.delete().where(roster.c.corporate_email.is_(None)))
    conn.execute(avatar._CACHE.update().values(next_refresh_at=datetime.now(UTC) - timedelta(seconds=1)))
    assert await photo() is None
    avatar.get_feishu_client.assert_not_called()


@pytest.mark.asyncio
async def test_old_avatar_bounded_upgrade_reuses_only_current_verified_identity(old_avatar_cache, monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from sqlalchemy import select
    avatar, conn, db, roster = old_avatar_cache
    cache = avatar._CACHE
    now = datetime.now(UTC)
    monkeypatch.setattr(avatar, '_SCAN_LIMIT', 1)
    monkeypatch.setattr(avatar, '_UPGRADE_LIMIT', 2)
    due = await avatar._due_subjects(db, 'app', now)
    assert set(due) == {('employee', no) for no in 'ABE'}
    assert await avatar._due_subjects(db, 'other', now) == {('employee', 'A'): True}
    before = conn.scalar(select(cache.c.next_refresh_at).where(cache.c.subject_ref == 'A'))
    monkeypatch.setattr(avatar, '_UPGRADE_LIMIT', 4)
    matches = {(False, 'email', no.lower() + '@example.test'): ids for no, ids in {
        'A': {'ou_A'}, 'B': {'ou_new'}, 'C': {'ou_C', 'ou_other'}, 'D': set(), 'E': {'ou_E'}}.items()}
    monkeypatch.setattr(avatar, '_contact_matches', AsyncMock(return_value=(matches, False, False)))
    fetch = AsyncMock(return_value=({'ou_new': 'https://img.test/new', 'ou_E': 'https://img.test/E'}, False, False, set()))
    monkeypatch.setattr(avatar, '_refresh_urls', fetch)
    updated, _ = await avatar.refresh_avatar_cache(db, SimpleNamespace(enabled=True, payload={}))
    assert updated == 3 and fetch.call_args.args[-1] == {'ou_new', 'ou_E'}
    rows = {row.subject_ref: row for row in conn.execute(select(cache))}
    assert rows['A'].next_refresh_at == before and all(row.binding_key.startswith('roster2:') for row in rows.values())
    assert {no: fields['avatar_url'] for no, fields in (await avatar.load_avatar_fields(db, employee_nos=rows)).items()} == {
        'A': 'https://img.test/A', 'B': 'https://img.test/new', 'C': None, 'D': None, 'E': 'https://img.test/E'}
    assert await avatar._due_subjects(db, 'app', now) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize('failure', ['timeout', 'contact_denied', 'avatar_denied'])
async def test_old_avatar_temporary_failure_preserves_evidence_but_denial_revokes(old_avatar_cache, monkeypatch, failure):
    from unittest.mock import AsyncMock
    from sqlalchemy import select
    avatar, conn, db, roster = old_avatar_cache
    cache = avatar._CACHE
    old = conn.execute(select(cache)).all()
    matches = {(False, 'email', no.lower() + '@example.test'): {'ou_' + no} for no in 'ABCDE'}
    contact = AsyncMock(return_value=(matches, failure != 'avatar_denied', failure == 'contact_denied'))
    monkeypatch.setattr(avatar, '_contact_matches', contact)
    monkeypatch.setattr(avatar, '_refresh_urls', AsyncMock(return_value=({}, True, True, set())))
    assert (await avatar.refresh_avatar_cache(db, SimpleNamespace(enabled=True, payload={})))[0] == 0
    if failure == 'timeout':
        assert conn.execute(select(cache)).all() == old
        contact.return_value = (matches, False, False)
        monkeypatch.setattr(avatar, '_refresh_urls', AsyncMock(return_value=({}, True, False, set())))
        assert (await avatar.refresh_avatar_cache(db, SimpleNamespace(enabled=True, payload={})))[0] == 4
        assert (await avatar.load_avatar_fields(db, employee_nos=['A']))['A']['avatar_url'] == 'https://img.test/A'
    else:
        assert not any(conn.scalars(select(cache.c.avatar_url)))


@pytest.mark.asyncio
async def test_avatar_refresh_reused_contacts_and_historical_identity(monkeypatch):
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock
    from sqlalchemy import Column, MetaData, String, Table, create_engine, select
    from app import people_avatar as avatar
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import User

    roster = Table('roster', MetaData(), *(Column(k, String) for k in
        ('employee_no', 'corporate_email', 'mobile_phone', 'employment_status')))
    monkeypatch.setattr(avatar, '_roster', lambda: roster)
    monkeypatch.setattr(avatar.settings, 'FEISHU_APP_ID', 'test_app')
    monkeypatch.setattr(avatar.settings, 'FEISHU_APP_SECRET', 'test_secret')
    monkeypatch.setattr(avatar, 'get_feishu_client', lambda: SimpleNamespace(_ensure_token=AsyncMock(return_value='token')))
    statuses = {'A': '在职', 'B': '在职', 'C': '离职', 'D': '在职', 'E': '在职', 'F': '未知', 'G': '离职'}
    due = {('employee', no): True for no in statuses}
    calls = []

    async def contact(transport, token, method, path, params, body):
        field = 'email' if 'emails' in body else 'mobile'
        values = body[field + 's']
        calls.append((field, body['include_resigned'], len(values)))
        rows = []
        for value in values:
            no = value[0].upper() if field == 'email' else chr(int(value[-1]) + 65)
            assert no != 'F'
            ids = [] if no in ('C', 'D') else ['ou_' + no]
            if no == 'E' or body['include_resigned'] and (no != 'A' or field == 'email'):
                ids.append('ou_old_' + no)
            for uid in ids:
                rows.append({'user_id': uid, field: '+86' + value if field == 'mobile' else value})
        return {'user_list': rows}, False

    async def urls(transport, token, ids):
        return {uid: 'https://img.test/' + uid for uid in ids}, False, False, set()

    monkeypatch.setattr(avatar, '_feishu_contact_request', contact)
    monkeypatch.setattr(avatar, '_refresh_urls', urls)
    monkeypatch.setattr(avatar, '_due_subjects', AsyncMock(return_value=due))
    with create_engine('sqlite://').begin() as conn:
        for table in (User.__table__, PerformanceIdentityLink.__table__, roster, avatar._CACHE):
            table.create(conn)
        conn.execute(roster.insert(), [dict(employee_no=no, employment_status=status,
            corporate_email=no+'@example.test', mobile_phone='1380000000'+str(i)) for i,(no,status) in enumerate(statuses.items())])
        db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute), scalar=AsyncMock(return_value=True), refresh=AsyncMock())
        await avatar.refresh_avatar_cache(db, SimpleNamespace(enabled=True, payload={}))
        rows = {row.subject_ref: row for row in conn.execute(select(avatar._CACHE))}
        assert {no: row.open_id for no, row in rows.items()} == {
            'A':'ou_A', 'B':'ou_B', 'C':'ou_old_C', 'D':None, 'E':None, 'F':None, 'G':None}
        assert rows['D'].next_refresh_at.replace(tzinfo=UTC) < datetime.now(UTC) + timedelta(hours=1)
        assert len(calls) == 4 and all(count == 2 for _, include, count in calls if include)
        assert (await avatar.load_avatar_fields(db, employee_nos={'A'}))['A']['avatar_url'] == 'https://img.test/ou_A'
        conn.execute(roster.update().where(roster.c.employee_no == 'A').values(employment_status='离职'))
        assert (await avatar.load_avatar_fields(db, employee_nos={'A'}))['A']['avatar_url'] is None


@pytest.mark.asyncio
async def test_avatar_feishu_batches_use_repeated_open_ids_and_bounded_missing_fallback():
    calls = []

    def respond(request):
        assert request.url.params["user_id_type"] == "open_id"
        ids = request.url.params.get_list("user_ids")
        calls.append(len(ids))
        if ids:
            rows = [{"open_id": value, "avatar": {"avatar_72": f"https://image.test/{value}"}}
                    for value in ids if value != "ou_000"]
            return httpx.Response(200, json={"code": 0, "data": {"items": rows}})
        assert request.url.path.endswith("/users/ou_000")
        return httpx.Response(200, json={"code": 0, "data": {"user": {
            "open_id": "ou_000", "avatar": {"avatar_72": "http://image.test/unsafe", "avatar_240": "https://image.test/valid"},
        }}})

    async with httpx.MockTransport(respond) as transport:
        urls, failed, denied, denied_ids = await _refresh_urls(transport, "test", {f"ou_{i:03}" for i in range(61)})
    assert calls == [50, 11, 0]
    assert not failed and not denied and not denied_ids
    assert len(urls) == 61
    assert urls["ou_000"] == "https://image.test/valid"


@pytest.mark.asyncio
async def test_avatar_feishu_distinguishes_no_current_photo_from_upstream_failure():
    def respond(request):
        if request.url.path.endswith("/batch"):
            return httpx.Response(200, json={"code": 0, "data": {"items": [{"open_id": "ou_no_photo"}]}})
        return httpx.Response(404, json={"code": 1})

    ids = {"ou_no_photo", "ou_missing"}
    async with httpx.MockTransport(respond) as transport:
        assert await _refresh_urls(transport, "test", ids) == ({}, False, False, ids)
    async with httpx.MockTransport(lambda _: httpx.Response(503)) as transport:
        assert await _refresh_urls(transport, "test", ids) == ({}, True, False, set())


@pytest.mark.asyncio
async def test_avatar_feishu_explicit_batch_denial_stops_remaining_requests():
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 99991672, "msg": "denied"})

    async with httpx.MockTransport(respond) as transport:
        assert await _refresh_urls(transport, "test", {f"ou_{i:03}" for i in range(61)}) == ({}, True, True, set())
    assert len(requests) == 1
    assert len(requests[0].url.params.get_list("user_ids")) == 50


@pytest.mark.asyncio
async def test_scheduler_start_bootstraps_cycle_lifecycle_before_loading_jobs(monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from app.scheduler import engine as scheduler_module

    db = _InternalJobDb()
    engine = SchedulerEngine(lambda: _SessionContext(db))
    scheduler = SimpleNamespace(start=Mock())
    monkeypatch.setattr(scheduler_module, "_RequestIsolatedScheduler", lambda **kwargs: scheduler)

    async def reload_jobs():
        lifecycle = next(statement.compile().params for statement in db.statements if statement.compile().params["kind"] == "performance_cycle_lifecycle")
        assert db.commits == 1
        assert lifecycle["business_id"] == 0
        assert lifecycle["cron"] == "*/5 * * * *"
        assert lifecycle["enabled"] is True
        return len(db.statements)

    reload = AsyncMock(side_effect=reload_jobs)
    monkeypatch.setattr(engine, "reload_all_jobs", reload)
    recover = AsyncMock(return_value=0)
    monkeypatch.setattr(engine, "recover_project_starts", recover)
    await engine.start()
    await engine.start()

    scheduler.start.assert_called_once()
    reload.assert_awaited_once()
    recover.assert_awaited_once()
    assert db.commits == 1


@pytest.mark.asyncio
async def test_quality_execution_error_exposes_only_error_code(monkeypatch, caplog):
    async def explode(*args, **kwargs):
        raise RuntimeError('relation "salary" failed near SELECT secret_column')

    monkeypatch.setitem(_ENGINE_MAP, "not_null", explode)

    result = await execute_quality_rule(
        session=SimpleNamespace(),
        rule_id=99,
        asset_type="table",
        asset_code="emp_monthly_salary",
        rule_type="not_null",
        rule_config={"column": "employee_no"},
    )

    assert result["message"] == "QUALITY_EXECUTION_FAILED"
    assert "secret_column" not in result["message"]
    assert "secret_column" not in caplog.text
