import base64
import hashlib
import importlib.util
import json
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, Column, Integer, MetaData, String, Table, create_engine, inspect, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles, deregister
from sqlalchemy.orm import Session

from app import people_avatar
from app.auth import router as portal_auth
from app.auth import performance_employee, performance_feishu_oauth as oauth
from app.core.config import settings
from app.core.db import Base, get_session
from app.core.deps import current_user
from app.core.jwt import create_access_token, create_performance_system_access_token, decode_token_payload
from app.performance.auth_context import get_performance_access_context, require_performance_permission, resolve_trusted_performance_actor
from app.performance.models import PerformanceAuditEvent, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson
from app.performance.role_configuration_router import router as role_router
from app.performance.models import PerformanceAuthRule, PerformanceIdentityLink, PerformancePermission, PerformanceRole, PerformanceRoleAssignment, PerformanceRolePermission, PerformanceSystemAccount
from app.identity_switch.models import IdentitySwitchSession, IdentitySwitchSetting
from app.identity_switch import service as switch_service
from app.identity_switch.router import router as switch_router
from app.performance.router import router
from app.users.models import Menu, Role, RoleMenu, User, UserRole

AUTH = '/api/v1/performance/auth'
CONTACTS = {'person@example.test': 'ou_performance', '13800000000': 'ou_performance'}


class Db:
    def __init__(self, session):
        self.session = session

    async def execute(self, statement, *args):
        return self.session.execute(statement, *args)

    @asynccontextmanager
    async def begin_nested(self):
        with self.session.begin_nested():
            yield

    async def get(self, model, key):
        return self.session.get(model, key)

    async def scalar(self, statement):
        return self.session.scalar(statement)

    async def scalars(self, statement):
        return self.session.scalars(statement)

    def add(self, row):
        self.session.add(row)

    async def flush(self):
        self.session.flush()

    async def commit(self):
        self.session.commit()

    async def rollback(self):
        self.session.rollback()


@pytest.fixture
def api(monkeypatch, tmp_path):
    from app.integrations.feishu.feishu_client import _performance_client
    _performance_client.cache_clear()
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_PROVIDER', 'none')
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_OFFLINE_ACCESS', False)
    compiles(JSONB, 'sqlite')(lambda *args, **kwargs: 'JSON')
    compiles(BigInteger, 'sqlite')(lambda *args, **kwargs: 'INTEGER')
    engine = create_engine(f'sqlite:///{tmp_path / "test.db"}', connect_args={'check_same_thread': False})
    roster = Table('roster', MetaData(), Column('id', Integer, primary_key=True), *[Column(k, String) for k in
                   ('employee_no', 'full_name', 'employment_status', 'corporate_email', 'mobile_phone')])
    roster.create(engine)
    people_avatar._CACHE.create(engine)
    monkeypatch.setattr(people_avatar, 'employee_roster_table', lambda: roster)
    monkeypatch.setattr(performance_employee, 'employee_roster_table', lambda: roster)
    models = (PerformanceAuditEvent, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, IdentitySwitchSetting, User, Role, Menu, RoleMenu, UserRole, PerformanceRole, PerformanceRoleAssignment,
              PerformanceAuthRule, PerformanceIdentityLink, PerformanceSystemAccount, PerformanceRolePermission, PerformancePermission)
    Base.metadata.create_all(engine, tables=[m.__table__ for m in models])
    path = Path(__file__).resolve().parents[1] / 'alembic/versions/0337_perf_feishu_state.py'
    spec = importlib.util.spec_from_file_location('perf_migration', path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            assert inspect(conn).get_indexes(oauth.STATE.name)[0]['column_names'] == ['expires_at']
    seed = dict(id=91, employee_no='0009', full_name='同名', employment_status='在职', corporate_email='Person@Example.test', mobile_phone='+8613800000000')
    with engine.begin() as conn:
        conn.execute(roster.insert().values(**seed))
        spec = importlib.util.spec_from_file_location('okr_migration', path.with_name('0341_perf_okr_sessions.py'))
        okr_migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(okr_migration)
        with Operations.context(MigrationContext.configure(conn)):
            okr_migration.upgrade()
            assert inspect(conn).get_indexes(oauth.OKR_SESSIONS.name)[0]['column_names'] == ['expires_at']
            assert conn.scalar(select(roster.c.employee_no)) == seed['employee_no']
    for key, value in {'PERFORMANCE_FEISHU_ENABLED': True, 'PERFORMANCE_FEISHU_APP_ID': 'new-app',
                       'PERFORMANCE_FEISHU_APP_SECRET': 'new-secret', 'PERFORMANCE_FEISHU_REDIRECT_URI': 'https://testserver/auth/performance/feishu/callback',
                       'FEISHU_APP_ID': 'old-app', 'FEISHU_APP_SECRET': 'old-secret'}.items():
        monkeypatch.setattr(settings, key, value)
    state = SimpleNamespace(contacts=CONTACTS.copy(), open_id='ou_performance', token_calls=0, contact_calls=0, roster=roster, seed=seed, verifiers=set(), grant={}, refreshes=[])
    original = httpx.AsyncClient

    def provider(req):
        assert req.url.host == 'open.feishu.cn'
        path = req.url.path
        if path.endswith('/oauth/token'):
            data = json.loads(req.content)
            assert data['client_id'] == 'new-app' and data['client_secret'] == 'new-secret'
            if data['grant_type'] == 'refresh_token':
                state.refreshes.append(data['refresh_token'])
                return httpx.Response(200, json=state.renewal)
            assert data['redirect_uri'] == settings.PERFORMANCE_FEISHU_REDIRECT_URI
            assert data['code_verifier'] in state.verifiers
            state.token_calls += 1
            return httpx.Response(200, json={'code': 0, 'access_token': 'user-token', **state.grant})
        if path.endswith('/user_info'):
            assert req.headers['Authorization'] in ('Bearer user-token', 'Bearer new-token')
            return httpx.Response(200, json={'code': 0, 'data': {'open_id': state.open_id, 'name': '同名'}})
        if path.endswith('/tenant_access_token/internal'):
            assert json.loads(req.content) == {'app_id': 'new-app', 'app_secret': 'new-secret'}
            return httpx.Response(200, json={'code': 0, 'tenant_access_token': 'tenant-token'})
        assert path.endswith('/users/batch_get_id') and req.url.params['user_id_type'] == 'open_id'
        state.contact_calls += 1
        assert req.headers['Authorization'] == 'Bearer tenant-token'
        data = json.loads(req.content)
        assert not data.pop('include_resigned')
        (field, values), = data.items()
        return httpx.Response(200, json={'code': 0, 'data': {'user_list': [
            {field[:-1]: v, 'user_id': state.contacts[v]} for v in reversed(values) if v in state.contacts]}})

    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: original(transport=httpx.MockTransport(provider), **kw))
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    app.include_router(portal_auth.router, prefix='/api/v1')
    app.include_router(switch_router, prefix='/api/v1')
    app.include_router(role_router, prefix='/api/v1')

    async def avatars(*args, **kwargs):
        return {}
    monkeypatch.setattr(portal_auth, 'load_avatar_fields', avatars)

    async def database():
        with Session(engine) as s:
            yield Db(s)
    app.dependency_overrides[get_session] = database

    @app.get('/portal')
    async def portal(user=Depends(current_user)):
        return user.id

    @app.get('/manage')
    async def manage(context=Depends(require_performance_permission('performance.configuration.manage'))):
        return context.subject_id

    @app.get('/actor')
    async def actor(cycle: str | None = None, context=Depends(get_performance_access_context), db=Depends(get_session)):
        return await resolve_trusted_performance_actor(db, context, cycle_ref=cycle)

    with TestClient(app, base_url='https://testserver') as client, Session(engine) as session:
        state.client, state.session = client, session
        session.add_all([
            PerformanceSystemAccount(id=501, username='directory-admin', display_name='Admin', account_type='PERFORMANCE_SUPER_ADMIN', password_hash='unused', is_active=True),
            PerformanceRole(id=501, code='directory-role', name='Directory admin'),
            PerformancePermission(id=501, name='manage', category='admin', code='performance.authorization.manage'),
            PerformanceRoleAssignment(id=501, subject_type='SYSTEM_ACCOUNT', subject_id=501, role_id=501),
            PerformanceRolePermission(role_id=501, permission_id=501),
        ]); session.commit()
        state.admin = auth(create_performance_system_access_token(501))
        assert client.post(AUTH + '/feishu/directory/refresh', headers=state.admin).json()['matched'] == 1
        yield state
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            okr_migration.downgrade()
            assert not inspect(conn).has_table(oauth.OKR_SESSIONS.name) and inspect(conn).has_table(roster.name)
            migration.downgrade()
            assert not inspect(conn).has_table(oauth.STATE.name)
    _performance_client.cache_clear()
    engine.dispose()
    deregister(JSONB)
    deregister(BigInteger)


def start(api, portal=None):
    response = api.client.get(AUTH + ('/feishu/portal-url' if portal else '/feishu/url'), headers=portal)
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    url, state = response.json()['url'], response.json()['state']
    q = parse_qs(urlsplit(url).query)
    assert q['client_id'] == ['new-app'] and q['state'] == [state]
    if oauth.okr_enabled():
        assert q['scope'] == [oauth.OKR_SCOPE + (' offline_access' if settings.PERFORMANCE_OKR_OFFLINE_ACCESS else '')]
    else:
        assert 'scope' not in q
    cookie = response.headers['set-cookie']
    assert all(v in cookie for v in ('HttpOnly', 'SameSite=lax', oauth.COOKIE_PATH))
    assert ('Secure' in cookie) == settings.PERFORMANCE_FEISHU_REDIRECT_URI.startswith('https:')
    api.verifier = api.client.cookies.get(oauth.COOKIE)
    api.verifiers.add(api.verifier)
    assert q['code_challenge'] == [base64.urlsafe_b64encode(hashlib.sha256(api.verifier.encode()).digest()).decode().rstrip('=')]
    return {'code': 'oauth-code', 'state': state}


def callback(api):
    return api.client.post(AUTH + '/feishu/callback', json=start(api))


def auth(token):
    return {'Authorization': 'Bearer ' + token}


def test_portal_entry_requires_same_active_portal_identity(api):
    headers = auth(create_access_token(add_portal(api).id))
    path = AUTH + '/feishu/portal-url'
    assert api.client.get(path).status_code == 401
    assert api.client.get(path, headers={**headers, 'X-App-Switch-Session': 'test'}).status_code == 403
    body = start(api, headers)
    assert body['state'].startswith('p.')
    assert api.client.post(AUTH + '/feishu/callback', json=body).status_code == 200
    body = start(api, headers)
    api.session.get(User, 7).email = 'changed@example.test'
    api.session.add(User(id=8, login_name='other', display_name='other', email='person@example.test', password_hash='unused', is_active=True))
    api.session.commit()
    assert api.client.post(AUTH + '/feishu/callback', json=body).status_code == 403
    assert api.client.get(path, headers=headers).status_code == 403


@pytest.mark.parametrize('action', ['/feishu/logout', '/switch-to-portal'])
def test_only_current_okr_grant_removed_on_exit(api, monkeypatch, action):
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_PROVIDER', 'feishu')
    api.grant = dict(scope=oauth.OKR_SCOPE, expires_in=7200)
    if action == '/switch-to-portal':
        add_portal(api)
    first, second = [callback(api).json()['access_token'] for _ in range(2)]
    assert len(api.session.scalars(select(oauth.OKR_SESSIONS.c.digest)).all()) == 2
    api.session.commit()
    assert api.client.post(AUTH + action, headers=auth(first)).is_success
    assert api.session.scalars(select(oauth.OKR_SESSIONS.c.digest)).all() == [oauth._session(decode_token_payload(second), '0009')[0]]


def test_okr_storage_failure_does_not_block_login(api, monkeypatch):
    from sqlalchemy.exc import OperationalError
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_PROVIDER', 'feishu')
    api.grant = dict(scope=oauth.OKR_SCOPE, expires_in=7200)
    original = Db.execute
    async def failure(db, statement, *args):
        if getattr(statement, 'table', None) is oauth.OKR_SESSIONS:
            raise OperationalError('storage', {}, RuntimeError())
        return await original(db, statement, *args)
    monkeypatch.setattr(Db, 'execute', failure)
    result = callback(api)
    assert result.status_code == 200 and 'user-token' not in result.text
    assert not api.session.scalar(select(oauth.OKR_SESSIONS.c.digest))


@pytest.mark.asyncio
@pytest.mark.parametrize('scope', ['', oauth.OKR_SCOPE])
async def test_okr_grant_bound_to_independent_login(api, monkeypatch, scope):
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_PROVIDER', 'feishu')
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_REDIRECT_URI', 'http://testserver/auth/performance/feishu/callback')
    api.grant = dict(scope=scope, expires_in=7200, refresh_token='rotation-secret')
    response = callback(api)
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    claims = decode_token_payload(response.json()['access_token'])
    req = SimpleNamespace(state=SimpleNamespace(performance_token_payload=claims))
    db = Db(api.session)
    data = await oauth.viewer_credentials(db, req, '0009')
    encrypted = await db.scalar(select(oauth.OKR_SESSIONS.c.encrypted))
    if not scope:
        assert data is None and encrypted is None
        return
    assert data['viewer'] == 'ou_performance' and data['token'] == 'user-token' and not data['refresh']
    for secret in ('user-token', 'rotation-secret', 'ou_performance'):
        assert secret not in encrypted + str(claims) + response.text + str(response.headers)
    assert not await oauth.viewer_credentials(db, req, 'other')
    for key in ('jti', 'sub', 'roster_binding', 'subject_type'):
        req.state.performance_token_payload = {**claims, key: 'different'}
        assert not await oauth.viewer_credentials(db, req, '0009')
    req.state.performance_token_payload = claims
    monkeypatch.setattr(oauth, 'time', SimpleNamespace(time=lambda: data['expires'] + 1))
    assert not await oauth.viewer_credentials(db, req, '0009')
    assert not api.refreshes


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['success', 'wrong_user', 'revoked', 'lost_scope'])
async def test_okr_refresh_rotation(api, monkeypatch, case):
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_PROVIDER', 'feishu')
    monkeypatch.setattr(settings, 'PERFORMANCE_OKR_OFFLINE_ACCESS', True)
    api.grant = dict(scope=oauth.OKR_SCOPE, expires_in=100, refresh_token='first')
    claims = decode_token_payload(callback(api).json()['access_token'])
    req = SimpleNamespace(state=SimpleNamespace(performance_token_payload=claims))
    db = Db(api.session)
    @asynccontextmanager
    async def transaction():
        yield db
        await db.commit()
    monkeypatch.setattr(oauth, 'AsyncSessionLocal', SimpleNamespace(begin=transaction))
    read = lambda: oauth.viewer_credentials(db, req, '0009')
    data = await read()
    monkeypatch.setattr(oauth, 'time', SimpleNamespace(time=lambda: data['expires'] + 1))
    api.renewal = dict(code=20037 if case == 'revoked' else 0, access_token='new-token', refresh_token='second',
                       expires_in=7200, scope='' if case == 'lost_scope' else oauth.OKR_SCOPE)
    if case == 'wrong_user':
        api.open_id = 'ou_other'
    result = await read()
    if case == 'success':
        assert result['token'] == 'new-token' and result['refresh'] == 'second' and await read() == result
    else:
        assert result is None and not await read()
    assert api.refreshes == ['first']


def test_one_time_state_bound_to_browser_and_pkce(api):
    body = start(api)
    with TestClient(api.client.app, base_url='https://testserver') as other:
        assert other.post(AUTH + '/feishu/callback', json=body).status_code == 403
    assert api.client.post(AUTH + '/feishu/callback', json={**body, 'state': 'wrong'}).status_code == 403
    assert api.token_calls == 0
    assert api.client.post(AUTH + '/feishu/callback', json=body, headers={'X-App-Switch-Session': 'simulated'}).status_code == 403
    assert api.client.post(AUTH + '/feishu/callback', json=body).status_code == 200
    assert api.client.post(AUTH + '/feishu/callback', json=body, headers={'Cookie': f'{oauth.COOKIE}={api.verifier}'}).status_code == 403
    assert api.token_calls == 1
    body = start(api)
    api.session.execute(oauth.STATE.update().values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    api.session.commit()
    assert api.client.post(AUTH + '/feishu/callback', json=body).status_code == 403 and api.token_calls == 1


def test_live_employee_without_portal_and_no_confusion(api, monkeypatch):
    token = callback(api).json()['access_token']
    h = auth(token)
    assert decode_token_payload(token)['subject_type'] == 'PERFORMANCE_EMPLOYEE'
    ctx = api.client.get(AUTH + '/context', headers=h).json()
    assert (ctx['subject_type'], ctx['effective_employee_no'], ctx['portal_entry_permissions']) == ('EMPLOYEE', '0009', ['performance.app'])
    assert not ctx['can_switch_to_portal'] and not ctx['permission_codes'] and not ctx['operator_user_id'] and not ctx['switch_session_id']
    assert api.client.get('/actor', headers=h).json() == {'actor_type': 'EMPLOYEE', 'actor_ref': '0009'}
    api.session.add(PerformanceAuthorizationSnapshot(id=1, cycle_ref='mine'))
    api.session.add(PerformanceAuthorizationSnapshotPerson(id=2, snapshot_id=1, employee_no='0009', display_name='同名'))
    api.session.commit()
    assert api.client.get('/actor?cycle=mine', headers=h).json()['actor_ref'] == '0009'
    assert api.client.get('/actor?cycle=another', headers=h).status_code == 403
    assert api.client.get('/portal', headers=h).status_code == 401
    assert api.client.get('/manage', headers=h).status_code == 403
    assert api.client.post(AUTH + '/switch-to-portal', headers=h, json={'portal_user_id': 91}).status_code == 403
    denied = api.client.get(AUTH + '/context', headers={**h, 'X-App-Switch-Session': 'bogus'})
    assert denied.status_code == 403 and denied.json()['detail']['code'] == 'SWITCH_OPERATOR_UNLINKED'
    assert not api.session.scalars(select(User)).all()
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', False)
    assert api.client.get(AUTH + '/context', headers=h).status_code == 403
    assert api.client.get(AUTH + '/feishu/url').status_code == 403
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', True)
    api.session.execute(api.roster.update().values(employment_status='离职')); api.session.commit()
    assert api.client.get(AUTH + '/context', headers=h).status_code == 403 and callback(api).status_code == 403


@pytest.mark.parametrize('has_portal', [False, True])
def test_employee_context_avatar_uses_only_the_bound_employee_cache(api, has_portal):
    if has_portal:
        add_portal(api)
    headers = auth(callback(api).json()['access_token'])
    contact_calls = api.contact_calls
    def read():
        response = api.client.get(AUTH + '/context', headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    ctx = read()
    assert ctx['effective_employee_no'] == '0009' and ctx['subject_id'] == (7 if has_portal else -91)
    assert ctx['avatar_fallback_text'] == '同' and 'avatar_url' not in ctx
    key = people_avatar._Subject(status='在职', contacts=(('email', 'person@example.test'), ('mobile', '13800000000'))).binding_key
    cache = people_avatar._CACHE
    api.session.execute(cache.insert(), [dict(app_id=settings.FEISHU_APP_ID, subject_kind='employee', subject_ref=no,
        binding_key=key, avatar_url=url, next_refresh_at=datetime.now(UTC)) for no, url in (
        ('0009', 'https://avatar.test/me.png'), (str(ctx['subject_id']), 'https://avatar.test/other.png'))])
    api.session.commit()
    assert read()['avatar_url'] == 'https://avatar.test/me.png'
    api.session.execute(cache.update().where(cache.c.subject_ref == '0009').values(binding_key='stale'))
    api.session.commit()
    assert read() == ctx
    assert api.contact_calls == contact_calls
    for other in [api.admin, *([auth(create_access_token(7))] if has_portal else [])]:
        response = api.client.get(AUTH + '/context', headers=other)
        assert response.status_code == 200 and 'avatar_url' not in response.json() and 'avatar_fallback_text' not in response.json()


@pytest.mark.parametrize('has_portal', [False, True])
def test_employee_authorization_applies_to_existing_feishu_session_without_granting_portal(api, has_portal):
    if has_portal:
        add_portal(api)
    key = 'performance.frontend.authorize-evaluation-tasks'
    api.session.add_all([
        PerformanceRole(id=601, code='custom.employee-manager', name='授权角色', role_type='MANAGEMENT', is_system=False),
        PerformancePermission(id=601, name='评估授权', category='frontend', code=key),
        PerformanceRolePermission(role_id=601, permission_id=601),
    ])
    api.session.commit()
    h = auth(callback(api).json()['access_token'])
    ctx = lambda: api.client.get(AUTH + '/context', headers=h).json()
    assert key not in ctx()['permission_codes']
    path = '/api/v1/performance/permission-settings/roles/user-authorizations'
    response = api.client.post(path, headers=api.admin, json={
        'user_id': 91, 'subject_type': 'EMPLOYEE', 'employee_no': '0009', 'role_ids': [601],
    })
    assert response.status_code == 201, response.text
    assert key in ctx()['permission_codes']
    assert api.client.get('/portal', headers=h).status_code == 401
    if has_portal:
        portal_ctx = api.client.get(AUTH + '/context', headers=auth(create_access_token(7))).json()
        assert key not in portal_ctx['permission_codes']
    else:
        assert not ctx()['can_switch_to_portal'] and not api.session.scalars(select(User)).all()
    assert api.client.delete(path + '/91', headers=api.admin, params={'subject_type': 'EMPLOYEE'}).status_code == 204
    assert key not in ctx()['permission_codes']


def add_portal(api, *, active=True, email='person@example.test'):
    u = User(id=7, display_name='同名', login_name='test7', password_hash='unused', is_active=active, email=email, feishu_user_id='ou_old')
    api.session.add_all([u, Role(id=5, name='role'), UserRole(user_id=7, role_id=5), Menu(id=2, code='performance.admin', label='Admin'), RoleMenu(id=8, role_id=5, menu_id=2, can_view=True),
                         Menu(id=12, code='performance.app', label='App'), RoleMenu(id=18, role_id=5, menu_id=12, can_view=True)])
    api.session.commit()
    return u


def test_switch_operator_is_shared_without_exchanging_the_employee_token(api, monkeypatch):
    from sqlalchemy import event
    from sqlalchemy.orm.attributes import set_committed_value

    # SQLite drops timezone information from PostgreSQL TIMESTAMPTZ columns.
    def utc_expiry(row, _):
        set_committed_value(row, 'expires_at', row.expires_at.replace(tzinfo=UTC))

    user = add_portal(api)
    IdentitySwitchSession.__table__.create(api.session.get_bind())
    monkeypatch.setattr(switch_service, 'employee_roster_table', lambda: api.roster)
    api.session.execute(api.roster.insert().values(id=92, employee_no='target', full_name='目标员工'))
    setting = IdentitySwitchSetting(id=1, others_enabled=False)
    grant = RoleMenu(role_id=5, menu_id=3, can_view=True)
    api.session.add_all([setting, Menu(id=3, code=switch_service.SWITCH_PERMISSION, label='切换'), grant])
    api.session.commit()
    employee = auth(callback(api).json()['access_token'])
    portal = auth(create_access_token(user.id))
    path = '/api/v1/performance/identity-switch'
    capability = lambda headers: api.client.get(path + '/capability', headers=headers).json()['can_switch']
    start_session = lambda: api.client.post(path + '/sessions', headers=employee, json={
        'employee_no': 'target', 'expected_generation': 0, 'request_id': 'switch-test',
    })
    assert not capability(employee) and not capability(portal)
    assert start_session().status_code == 403
    setting.admin_operator_user_id = user.id; api.session.commit()
    assert capability(employee) and capability(portal)
    assert api.client.get('/api/v1/identity-switch/control', headers=employee).status_code == 401
    setting.admin_operator_user_id = None; setting.others_enabled = True; api.session.commit()
    assert capability(employee) and capability(portal)
    assert api.client.get(path + '/capability', headers=api.admin).status_code == 401
    started = start_session()
    assert started.status_code == 201, started.text
    switched = {**employee, 'X-App-Switch-Session': started.json()['session_token']}
    event.listen(IdentitySwitchSession, 'load', utc_expiry)
    try:
        ctx = api.client.get(AUTH + '/context', headers=switched).json()
        assert (ctx['effective_employee_no'], ctx['operator_user_id'], ctx['permission_codes']) == ('target', user.id, [])
        assert api.client.post(AUTH + '/switch-to-portal', headers=switched).status_code == 403
        assert api.client.get(path + '/session', headers=switched).status_code == 200
        grant.can_view = False; api.session.commit()
        assert not capability(employee) and not capability(portal)
        assert api.client.get(AUTH + '/context', headers=switched).status_code == 410
        assert start_session().status_code == 403
        assert api.client.delete(path + '/sessions/' + started.json()['session_id'], headers=employee).status_code == 204
        own = api.client.get(AUTH + '/context', headers=employee).json()
        assert own['effective_employee_no'] == '0009' and own['operator_user_id'] is None
        assert api.client.get('/portal', headers=employee).status_code == 401
        events = api.session.scalars(select(PerformanceAuditEvent).where(PerformanceAuditEvent.subject_type == 'IDENTITY_SWITCH')).all()
        assert {(e.event_type, e.actor_ref) for e in events} == {('IDENTITY_SWITCH_STARTED', str(user.id)), ('IDENTITY_SWITCH_ENDED', str(user.id))}
        user.is_active = False; api.session.commit()
        assert start_session().json()['detail']['code'] == 'SWITCH_OPERATOR_UNLINKED'
    finally:
        event.remove(IdentitySwitchSession, 'load', utc_expiry)


@pytest.mark.parametrize('has_portal', [False, True])
def test_internal_admin_and_configured_project_admin(api, has_portal):
    from app.performance.models import PerformanceProject
    from app.performance.projects_router import get_project
    api.client.app.get('/test/projects/{project_id}')(get_project)
    if has_portal:
        add_portal(api)
    h = auth(callback(api).json()['access_token'])
    ctx = lambda: api.client.get(AUTH + '/context', headers=h).json()
    PerformanceProject.__table__.create(api.session.get_bind())
    project = PerformanceProject(id=1, cycle_ref='mine', project_ref='p1', name='项目', administrator_employee_nos=['0009'])
    role = PerformanceRole(id=602, code='performance.project_admin', name='项目管理员', is_system=True,
                           function_permission_keys=['performance.backend.cycles-projects'])
    api.session.add_all([
        role, project,
        PerformanceProject(id=2, cycle_ref='mine', project_ref='p2', name='同周期', administrators=['同名']),
        PerformanceProject(id=3, cycle_ref='other', project_ref='p3', name='无快照', administrator_employee_nos=['0009']),
        PerformanceAuthorizationSnapshot(id=1, cycle_ref='mine'),
        PerformanceAuthorizationSnapshotPerson(id=2, snapshot_id=1, employee_no='0009', display_name='同名'),
        PerformancePermission(id=602, name='管理项目', category='project', code='performance.projects.manage'),
        PerformanceRolePermission(role_id=602, permission_id=602),
        PerformanceRole(id=604, code='custom.reader', name='其他项目角色'),
        PerformanceRoleAssignment(id=604, subject_type='PORTAL_USER', subject_id=7,
                                  role_id=604, scope_type='PROJECT', scope_ref='p2'),
    ])
    api.session.commit()
    assert api.client.get('/test/projects/1', headers=h).status_code == 200
    assert api.client.get('/test/projects/2', headers=h).status_code == 403
    assert api.client.get('/test/projects/3', headers=h).status_code == 403
    assert ctx()['role_grants'] == [{'code': role.code, 'scope_type': 'PROJECT', 'scope_ref': 'p1'}]
    assert ctx()['permission_codes'] == ['performance.projects.manage']
    assert api.client.get('/manage', headers=h).status_code == 403
    role.is_active = False; api.session.commit()
    assert not ctx()['role_grants']
    role.is_active = True; project.administrator_employee_nos = []; api.session.commit()
    assert not ctx()['permission_codes']
    api.session.add_all([
        PerformanceRole(id=603, code='performance.admin', name='绩效管理员', is_system=True),
        PerformancePermission(id=603, name='管理配置', category='admin', code='performance.configuration.manage'),
        PerformanceRolePermission(role_id=603, permission_id=603),
        PerformanceRoleAssignment(id=603, subject_type='EMPLOYEE', subject_id=91, subject_employee_no='0009', role_id=603),
    ]); api.session.commit()
    assert api.client.get('/manage', headers=h).status_code == 200
    assert ctx()['can_switch_to_portal'] is has_portal


def test_live_switch_and_admin_eligibility(api):
    u = add_portal(api, active=False)
    login = callback(api)
    token = login.json()['access_token']; h = auth(token)
    url, switch = AUTH + '/context', AUTH + '/switch-to-portal'
    assert not api.client.get(url, headers=h).json()['can_switch_to_portal']
    assert api.client.get('/manage', headers=h).status_code == 403
    u.is_active = True; api.session.commit()
    assert api.client.get(url, headers=h).json()['can_switch_to_portal']
    assert api.client.get('/manage', headers=h).status_code == 403
    target = api.client.post(switch, headers=h).json()['access_token']
    assert api.client.get('/portal', headers=auth(target)).json() == 7
    assert decode_token_payload(target)['exp'] == decode_token_payload(token)['exp']
    assert api.client.get('/portal', headers=h).status_code == 401
    u.is_active = False; api.session.commit()
    assert api.client.post(switch, headers=h).status_code == 403
    ctx = api.client.get(url, headers=h).json()
    assert ctx['subject_type'] == 'EMPLOYEE' and not ctx['permission_codes'] and not ctx['can_switch_to_portal']
    assert api.client.get('/portal', headers=auth(target)).status_code == 401
    u.is_active = True; u.locked_until = datetime.now(UTC) + timedelta(minutes=2); api.session.commit()
    assert not api.client.get(url, headers=h).json()['can_switch_to_portal']
    assert api.client.post(switch, headers=h).status_code == 403 and api.client.get('/manage', headers=h).status_code == 403
    u.locked_until = None; api.session.commit()
    assert api.client.post(switch, headers={**auth(create_access_token(7)), 'X-App-Switch-Session': 'admin-test-session'}).status_code == 403
    assert u.feishu_user_id == 'ou_old'


def test_trusted_binding_conflict_and_revocation(api):
    u = add_portal(api, email='different@example.test')
    h = auth(callback(api).json()['access_token'])
    assert not api.client.get(AUTH + '/context', headers=h).json()['can_switch_to_portal']
    link = PerformanceIdentityLink(id=1, portal_user_id=u.id, employee_no='0009', is_active=True)
    api.session.add(link); api.session.commit()
    assert api.client.get(AUTH + '/context', headers=h).json()['can_switch_to_portal']
    link.is_active = False; u.email = 'person@example.test'; api.session.commit()
    assert api.client.post(AUTH + '/switch-to-portal', headers=h).status_code == 403
    link.is_active = True; link.employee_no = 'different'; api.session.commit()
    assert api.client.post(AUTH + '/switch-to-portal', headers=h).status_code == 403
    assert api.client.get('/api/v1/performance/identity-switch/capability', headers=h).json()['detail']['code'] == 'SWITCH_OPERATOR_UNLINKED'
    assert api.client.get('/actor', headers=h).json()['actor_ref'] == '0009'


@pytest.mark.parametrize('conflict', ['phone_disagrees', 'duplicate_contact', 'duplicate_no', 'old_app_only', 'no_match', 'changed_contact'])
def test_roster_conflicts_fail_closed(api, conflict):
    h = auth(callback(api).json()['access_token'])
    if conflict == 'phone_disagrees':
        api.contacts['13800000000'] = 'ou_other'
        api.session.execute(performance_employee.REFRESH.update().values(retry_after=datetime.now(UTC) - timedelta(hours=1))); api.session.commit()
        assert api.client.post(AUTH + '/feishu/directory/refresh', headers=api.admin).json()['matched'] == 0
        assert api.client.get(AUTH + '/context', headers=h).status_code == 403
    elif conflict in ('duplicate_contact', 'duplicate_no'):
        row = dict(api.seed, id=92, corporate_email='other@example.test', employee_no='0009' if conflict == 'duplicate_no' else '0010', mobile_phone=None if conflict == 'duplicate_no' else '13800000000')
        api.session.execute(api.roster.insert().values(**row)); api.session.commit()
        assert api.client.get(AUTH + '/context', headers=h).status_code == 403
    elif conflict == 'changed_contact':
        api.session.execute(api.roster.update().values(corporate_email=None, mobile_phone='18800000000')); api.session.commit()
        assert api.client.get(AUTH + '/context', headers=h).status_code == 403
    else:
        api.open_id = 'ou_old' if conflict == 'old_app_only' else 'ou_unknown'
        add_portal(api)
    assert callback(api).status_code == 403


def test_system_account_cannot_exchange_and_normal_portal_can(api):
    user = add_portal(api)
    api.session.add(PerformanceSystemAccount(id=user.id, username='test-system', account_type='PERFORMANCE_ADMIN', password_hash='unused', display_name='同名', is_active=True)); api.session.commit()
    system = auth(create_performance_system_access_token(user.id))
    assert not api.client.get(AUTH + '/context', headers=system).json()['can_switch_to_portal']
    assert api.client.post(AUTH + '/switch-to-portal', headers=system).status_code == 403
    portal_token = create_access_token(user.id)
    assert api.client.post(AUTH + '/switch-to-portal', headers=auth(portal_token)).json()['access_token'] == portal_token


def test_concurrent_login_is_local_and_refresh_is_single_flight(api):
    path = AUTH + '/feishu/directory/refresh'
    assert api.contact_calls == 2
    assert api.client.post(path, headers=api.admin).status_code == 429
    def login(_):
        with TestClient(api.client.app, base_url='https://testserver') as browser:
            data = browser.get(AUTH + '/feishu/url').json()
            api.verifiers.add(browser.cookies.get(oauth.COOKIE))
            return browser.post(AUTH + '/feishu/callback', json={'state': data['state'], 'code': 'code'}).status_code
    with ThreadPoolExecutor(4) as pool:
        assert list(pool.map(login, range(4))) == [200] * 4
    assert api.contact_calls == 2
    token = callback(api).json()['access_token']
    assert api.client.post(path, headers=auth(token)).status_code == 403
    api.session.execute(performance_employee.REFRESH.update().values(retry_after=datetime.now(UTC) - timedelta(hours=1))); api.session.commit()
    with ThreadPoolExecutor(2) as pool:
        statuses = list(pool.map(lambda _: api.client.post(path, headers=api.admin).status_code, range(2)))
    assert sorted(statuses) == [200, 429] and api.contact_calls == 4
    api.session.execute(performance_employee.DIRECTORY.update().values(verified_until=datetime.now(UTC) - timedelta(minutes=1))); api.session.commit()
    assert callback(api).status_code == 403 and api.contact_calls == 4
    assert api.client.get(AUTH + '/context', headers=auth(token)).status_code == 403


def test_portal_switcher_checks_independent_entry_without_granting_menus(api, monkeypatch):
    u = add_portal(api)
    api.session.execute(RoleMenu.__table__.delete()); api.session.commit()
    def me():
        response = api.client.get('/api/v1/auth/me', headers=auth(create_access_token(u.id)))
        assert response.status_code == 200, response.text
        return response.json()
    assert me()['can_enter_performance_independently'] and not me()['menus']
    u.email = None; api.session.commit()
    assert not me()['can_enter_performance_independently']
    api.session.add(PerformanceIdentityLink(id=1, portal_user_id=u.id, employee_no='0009', is_active=True)); api.session.commit()
    assert me()['can_enter_performance_independently']
    api.session.execute(api.roster.update().values(employment_status='离职')); api.session.commit()
    assert not me()['can_enter_performance_independently']
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', False)
    monkeypatch.setattr(performance_employee, 'employee_identity_roster', lambda: pytest.fail('disabled independent entry queried the roster'))
    assert not me()['can_enter_performance_independently']
