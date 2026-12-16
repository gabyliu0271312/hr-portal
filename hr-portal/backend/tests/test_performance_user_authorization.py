from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, Column, MetaData, String, Table, create_engine, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles, deregister
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.auth import performance_employee
from app.core.db import Base, get_session
from app.performance import auth_context, role_configuration_router as roles, projects_router as projects
from app.performance.auth_context import PerformanceAccessContext, PerformanceRoleGrant, get_performance_access_context, load_active_authorization
from app.performance.models import PerformanceAuditEvent, PerformanceIdentityLink, PerformancePermission, PerformanceRole, PerformanceRoleAssignment, PerformanceRolePermission, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceProject, PerformanceProjectNodeSnapshot, PerformanceProjectMemberSnapshot, PerformanceProjectMember, PerformanceNodeTask, PerformanceNodeTaskAuthorization, PerformanceOtherSetting
from app.performance import seed as performance_seed
from app.performance.models import PerformanceAuthRule, PerformanceSystemAccount
from app.users.models import Menu, Role, RoleMenu, User, UserRole


class AsyncDb:
    def __init__(self, session):
        self.session = session

    async def execute(self, statement):
        return self.session.execute(statement)

    async def scalar(self, statement):
        return self.session.scalar(statement)

    async def get(self, model, key):
        return self.session.get(model, key)

    def add(self, row):
        self.session.add(row)

    async def commit(self):
        self.session.commit()

    async def flush(self):
        self.session.flush()

    async def refresh(self, row, **kwargs):
        self.session.refresh(row, **kwargs)


@pytest.fixture
def api(monkeypatch):
    compiles(JSONB, 'sqlite')(lambda *_args, **_kwargs: 'JSON')
    compiles(BigInteger, 'sqlite')(lambda *_args, **_kwargs: 'INTEGER')
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    import json
    from app.performance.models import PerformanceCycle, PerformanceLifecycleNotification, PerformanceSubjectVisibilitySetting
    connection = engine.raw_connection()
    connection.create_function('jsonb_typeof', 1, lambda value: 'array' if isinstance(json.loads(value), list) else 'object')
    connection.close()
    tables = [PerformanceAuthRule.__table__] + [model.__table__ for model in (User, Role, Menu, RoleMenu, UserRole, PerformanceCycle, PerformanceLifecycleNotification, PerformanceSubjectVisibilitySetting, PerformanceRole, PerformancePermission, PerformanceRolePermission, PerformanceRoleAssignment, PerformanceSystemAccount, PerformanceIdentityLink, PerformanceAuditEvent, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceProject, PerformanceProjectNodeSnapshot, PerformanceProjectMemberSnapshot, PerformanceProjectMember, PerformanceNodeTask, PerformanceNodeTaskAuthorization, PerformanceOtherSetting)]
    Base.metadata.create_all(engine, tables=tables)
    roster = Table('authorization_roster', MetaData(), Column('id', BigInteger, primary_key=True),
                   *[Column(name, String) for name in ('employee_no', 'full_name', 'employment_status', 'corporate_email', 'mobile_phone')])
    roster.create(engine)
    monkeypatch.setattr(performance_employee, 'employee_roster_table', lambda: roster)
    session = Session(engine, expire_on_commit=False)
    session.execute(roster.insert(), [{'id': 8, 'employee_no': 'E8', 'full_name': '员工', 'employment_status': '在职', 'corporate_email': 'emp8@example.test'}])
    now = datetime.now(UTC)
    session.add_all([
        User(id=8, login_name='test8', display_name='员工', password_hash='unused', is_active=True),
        PerformanceRole(id=11, code='custom.evaluation', name='评估授权角色', is_system=False, is_active=True, role_type='MANAGEMENT', function_permission_keys=[projects.TASK_EVALUATION_AUTHORIZATION_KEY]),
        PerformanceRole(id=12, code='custom.calibration', name='校准授权角色', is_system=False, is_active=True, role_type='MANAGEMENT', function_permission_keys=[projects.TASK_CALIBRATION_AUTHORIZATION_KEY]),
        PerformanceRole(id=13, code='performance.admin', name='绩效管理员', is_system=True, is_active=True, role_type='MANAGEMENT', function_permission_keys=[]),
        PerformanceRole(id=14, code='custom.disabled', name='停用角色', is_system=False, is_active=False, role_type='MANAGEMENT', function_permission_keys=[]),
        PerformanceRole(id=15, code='assessment.example', name='内置评估角色', is_system=True, is_active=True, role_type='ASSESSMENT', function_permission_keys=[]),
        PerformanceIdentityLink(id=1, portal_user_id=8, employee_no='E8', is_active=True),
    ])
    session.commit()
    db = AsyncDb(session)
    admin = PerformanceAccessContext('SYSTEM_ACCOUNT', 1, '权限管理员', 'PERFORMANCE_ADMIN', (), (), ('performance.authorization.manage',))
    async def actor(*_args, **_kwargs):
        return SimpleNamespace(actor_type='SYSTEM_ACCOUNT', actor_ref='1')
    monkeypatch.setattr(roles, 'resolve_trusted_performance_actor', actor)
    app = FastAPI()
    app.include_router(roles.router, prefix='/api/v1')
    app.include_router(projects.router, prefix='/api/v1')
    async def session_override():
        try:
            yield db
        except Exception:
            session.rollback()
            raise
    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_performance_access_context] = lambda: admin
    client = TestClient(app)
    yield client, db, session, app
    session.close()
    engine.dispose()
    deregister(JSONB)
    deregister(BigInteger)


PATH = '/api/v1/performance/permission-settings/roles/user-authorizations'
EMPLOYEE_QUERY = {'subject_type': 'EMPLOYEE'}


def employee_payload(role_ids, user_id=8, employee_no='E8'):
    return {'user_id': user_id, 'subject_type': 'EMPLOYEE', 'employee_no': employee_no, 'role_ids': role_ids}


def seed_legacy_authorization(session, *role_ids):
    for role_id in role_ids:
        session.add(PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=8, role_id=role_id))
        session.add(PerformanceAuditEvent(event_type='PERFORMANCE_ROLE_ASSIGNED', actor_type='SYSTEM_ACCOUNT', actor_ref='1',
            subject_type='PERFORMANCE_ROLE_ASSIGNMENT', subject_ref=f'8:{role_id}',
            after_state={'user_id': 8, 'role_id': role_id, 'updated_by': '权限管理员'}))
    session.commit()


def replace_roles(client, role_ids):
    current = client.get(PATH).json()['items'][0]
    return client.put(f"{PATH}/{current['user_id']}", json={
        **employee_payload(role_ids, current['user_id'], current['employee_no']), 'expected_revision': current['revision'],
    })


@pytest.fixture
def direct_role_api(api):
    _, _, session, _ = api
    session.add_all([
        PerformanceRole(id=16, code='custom.assessment', name='自定义评估角色', is_system=False, is_active=True, role_type='ASSESSMENT'),
        PerformanceRole(id=17, code='performance.hrbp', name='HRBP', is_system=True, is_active=True, role_type='MANAGEMENT'),
        PerformanceRole(id=18, code='performance.project_admin', name='项目管理员', is_system=True, is_active=True, role_type='MANAGEMENT'),
        PerformanceRole(id=19, code='performance.super_admin', name='绩效超级管理员', is_system=True, is_active=True, role_type='MANAGEMENT'),
    ])
    session.commit()
    return api


def role_authorizations_path(role_id):
    return f'{PATH.rsplit("/", 1)[0]}/{role_id}/authorizations'


@pytest.fixture
def avatar_read(monkeypatch):
    read = AsyncMock(return_value={
        'E8': {'avatar_url': 'https://images.test/employee', 'avatar_fallback_text': '员'},
        8: {'avatar_url': 'https://images.test/portal'},
    })
    monkeypatch.setattr('app.people_avatar.load_avatar_fields', read)
    return read


def test_role_local_authorizations_filter_and_page_users_and_rules_together(api, avatar_read):
    client, db, session, _ = api
    older = datetime(2026, 1, 1, tzinfo=UTC)
    tied = datetime(2026, 1, 2, tzinfo=UTC)
    newer = datetime(2026, 1, 3, tzinfo=UTC)
    excluded = datetime(2026, 1, 4, tzinfo=UTC)
    seed_legacy_authorization(session, 11, 12, 13)
    session.get(PerformanceIdentityLink, 1).is_active = False
    session.add(User(id=9, login_name='test9', display_name='未绑定员工', password_hash='unused', is_active=False))
    direct = session.scalar(select(PerformanceRoleAssignment).where(PerformanceRoleAssignment.role_id == 11))
    direct.updated_at = tied
    session.add_all([
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=9, role_id=11, updated_at=older),
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=10, role_id=11, is_active=False, updated_at=excluded),
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=999, role_id=11, updated_at=excluded),
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=8, role_id=11, scope_type='PROJECT', scope_ref='P1', updated_at=excluded),
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=8, role_id=11, scope_ref='OTHER', updated_at=excluded),
        PerformanceRoleAssignment(subject_type='SYSTEM_ACCOUNT', subject_id=8, role_id=11, updated_at=excluded),
        PerformanceAuthRule(id=21, role_id=11, updated_at=newer),
        PerformanceAuthRule(id=22, role_id=11, updated_at=tied),
        PerformanceAuthRule(id=23, role_id=11, updated_at=tied),
        PerformanceAuthRule(id=24, role_id=11, is_active=False, updated_at=excluded),
        PerformanceAuthRule(id=25, role_id=12, updated_at=excluded),
        PerformanceAuthRule(id=26, role_id=13, updated_at=excluded),
    ])
    session.flush()
    for ref, role_id, name in [(str(direct.id), 11, '本角色更新人'), ('8:12', 12, '其他角色更新人')]:
        session.add(PerformanceAuditEvent(
            event_type='PERFORMANCE_ROLE_ASSIGNED', actor_type='SYSTEM_ACCOUNT', actor_ref='1',
            subject_type='PERFORMANCE_ROLE_ASSIGNMENT', subject_ref=ref, event_at=datetime(2099, 1, role_id, tzinfo=UTC),
            after_state={'user_id': 8, 'role_id': role_id, 'updated_by': name},
        ))
    session.add(PerformanceAuditEvent(
        event_type='PERFORMANCE_AUTH_RULE_CREATED', actor_type='SYSTEM_ACCOUNT', actor_ref='1',
        subject_type='PERFORMANCE_AUTH_RULE', subject_ref='21', after_state={'updated_by': '规则创建人'},
    ))
    session.commit()
    session.expunge_all()

    path = role_authorizations_path(11)
    expected_pages = [[('rule', 21), ('rule', 23)], [('rule', 22), ('user', 8)], [('user', 9)], []]
    for page, expected in enumerate(expected_pages, start=1):
        response = client.get(path, params={'page': page, 'page_size': 2})
        assert response.status_code == 200, response.text
        result = response.json()
        assert (result['total'], result['page'], result['page_size']) == (5, page, 2)
        assert [
            (item['kind'], item['rule']['id'] if item['kind'] == 'rule' else item['authorization']['user_id'])
            for item in result['items']
        ] == expected
        portal_ids = {ref for kind, ref in expected if kind == 'user'}
        assert avatar_read.await_args_list == ([call(db, employee_nos=set(), portal_user_ids=portal_ids)] if portal_ids else [])
        avatar_read.reset_mock()
    result = client.get(path).json()
    assert (result['page'], result['page_size']) == (1, 10)
    assert result['items'][0]['rule']['updated_by'] == '规则创建人'
    assert result['items'][0]['rule']['role_id'] == 11
    direct_item, unlinked = (item['authorization'] for item in result['items'] if item['kind'] == 'user')
    assert direct_item['role_ids'] == [11] and [role['id'] for role in direct_item['roles']] == [11]
    assert 'revision' not in direct_item
    assert (direct_item['employee_no'], direct_item['login_name'], direct_item['display_name']) == ('E8', 'test8', '员工')
    assert direct_item['updated_by'] == '本角色更新人'
    assert datetime.fromisoformat(direct_item['updated_at']).replace(tzinfo=UTC) == tied
    assert unlinked['employee_no'] == '' and unlinked['updated_by'] is None
    admin = client.get(role_authorizations_path(13)).json()
    assert admin['total'] == 1 and [item['kind'] for item in admin['items']] == ['user']
    assert admin['items'][0]['authorization']['updated_by'] == '权限管理员'


def test_role_local_authorizations_delete_isolates_inactive_role_assignment(api):
    client, _, session, _ = api
    seed_legacy_authorization(session, 11, 12)
    revision = client.get(PATH).json()['items'][0]['revision']
    session.get(PerformanceRole, 11).is_active = False
    session.get(PerformanceIdentityLink, 1).is_active = False
    session.add_all([
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=8, role_id=11, scope_type='PROJECT', scope_ref='P1'),
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=8, role_id=11, scope_ref='OTHER'),
        PerformanceRoleAssignment(subject_type='SYSTEM_ACCOUNT', subject_id=8, role_id=11),
        PerformanceAuthRule(id=21, role_id=11),
    ])
    session.commit()
    path = role_authorizations_path(11)
    initial = client.get(path).json()
    assert initial['total'] == 2
    assert next(item['authorization'] for item in initial['items'] if item['kind'] == 'user')['roles'][0]['is_active'] is False
    assert client.delete(path + '/users/999').status_code == 404
    assert client.delete(path + '/users/8').status_code == 204
    assert client.delete(path + '/users/8').status_code == 204
    session.expunge_all()
    remaining = client.get(path).json()
    assert remaining['total'] == 1 and remaining['items'][0]['rule']['id'] == 21
    assert client.get(role_authorizations_path(12)).json()['items'][0]['authorization']['role_ids'] == [12]
    session.get(PerformanceIdentityLink, 1).is_active = True
    session.commit()
    stale = client.put(PATH + '/8', json={'user_id': 8, 'role_ids': [12], 'expected_revision': revision})
    assert (stale.status_code, stale.json()['detail']) == (409, '授权已变更，请刷新列表后重新编辑')
    assignments = {
        (row.subject_type, row.role_id, row.scope_type, row.scope_ref): row
        for row in session.scalars(select(PerformanceRoleAssignment))
    }
    revoked_key = ('PORTAL_USER', 11, 'GLOBAL', 'GLOBAL')
    revoked = assignments.pop(revoked_key)
    assert revoked.is_active is False and all(row.is_active for row in assignments.values())
    event = session.scalars(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.event_type == 'PERFORMANCE_ROLE_REVOKED',
    )).one()
    assert (event.actor_type, event.actor_ref, event.subject_type, event.subject_ref) == (
        'SYSTEM_ACCOUNT', '1', 'PERFORMANCE_ROLE_ASSIGNMENT', str(revoked.id),
    )
    assert event.before_state == {'is_active': True}
    assert event.after_state == {'updated_by': '权限管理员', 'is_active': False, 'user_id': 8, 'role_id': 11}


def test_role_local_authorizations_require_exact_permission_and_supported_role(direct_role_api, avatar_read):
    client, _, session, app = direct_role_api
    session.add(PerformanceRole(id=20, code='performance.other', name='其他系统角色', is_system=True, role_type='MANAGEMENT'))
    session.commit()
    for role_id in (15, 16, 17, 18, 19, 20, 999):
        path = role_authorizations_path(role_id)
        assert client.get(path).status_code == 404
        assert client.delete(path + '/users/8').status_code == 404
    path = role_authorizations_path(11)
    assert client.get(path, params={'page': 0}).status_code == 422
    assert client.get(path, params={'page_size': 101}).status_code == 422
    seed_legacy_authorization(session, 11)
    app.dependency_overrides[get_performance_access_context] = lambda: PerformanceAccessContext(
        'PORTAL_USER', 8, '员工', None, ('performance.app', 'performance.admin'), (), ('performance.configuration.manage',),
    )
    assert client.get(path).status_code == 403
    assert client.delete(path + '/users/8').status_code == 403
    avatar_read.assert_not_awaited()
    assert session.scalar(select(PerformanceRoleAssignment)).is_active is True
    assert session.scalar(select(PerformanceAuditEvent)).event_type == 'PERFORMANCE_ROLE_ASSIGNED'


@pytest.mark.asyncio
@pytest.mark.parametrize('role_code', ['performance.admin', 'performance.project_admin', 'performance.hrbp', 'custom.admin'])
async def test_role_api_permissions_survive_seed_and_fresh_sql_reads(api, monkeypatch, role_code):
    client, db, session, app = api
    monkeypatch.setattr(performance_seed, 'verify_password', lambda *_args: False)
    session.add(PerformanceSystemAccount(
        username='seed-regression', display_name='初始化测试账号', password_hash='unused',
        account_type='PERFORMANCE_SUPER_ADMIN', is_active=True,
    ))
    session.commit()
    await performance_seed.seed_performance_authorization_defaults(db)
    if role_code.startswith('custom.'):
        session.add(PerformanceRole(
            code=role_code, name='自定义管理员', role_type='MANAGEMENT', is_system=False,
            is_active=True, function_permission_keys=[],
        ))
        session.commit()
    role_id = session.scalar(select(PerformanceRole.id).where(PerformanceRole.code == role_code))
    role_path = f'/api/v1/performance/permission-settings/roles/{role_id}'
    keys = list(performance_seed.TASK_AUTHORIZATION_FUNCTION_KEYS)

    original = session.get(PerformanceRole, role_id)
    name = original.name
    description = original.description if original.is_system else '已保存的配置'
    backend = [key for key in original.function_permission_keys if key in performance_seed.BACKEND_FUNCTION_PERMISSION_KEYS]
    saves = [[*backend, *keys], [*backend, keys[1]], backend]
    for saved_keys in saves:
        response = client.patch(role_path, json={
            'name': name, 'description': description, 'function_permission_keys': saved_keys,
        })
        assert response.status_code == 200, response.text
        assert response.json()['function_permission_keys'] == saved_keys
        audit_count = len(session.scalars(select(PerformanceAuditEvent)).all())

        for _ in range(2):
            await performance_seed.seed_performance_authorization_defaults(db)
            session.expunge_all()
            stored = session.get(PerformanceRole, role_id)
            assert stored.function_permission_keys == saved_keys
            assert stored.name == name and stored.description == description
            reopened = client.get(role_path)
            assert reopened.status_code == 200, reopened.text
            assert reopened.json()['function_permission_keys'] == saved_keys
            assert len(session.scalars(select(PerformanceAuditEvent)).all()) == audit_count

    events = session.scalars(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.event_type == 'PERFORMANCE_ROLE_UPDATED',
        PerformanceAuditEvent.subject_ref == str(role_id),
    ).order_by(PerformanceAuditEvent.id)).all()
    assert [event.after_state['function_permission_keys'] for event in events] == saves
    app.dependency_overrides[get_performance_access_context] = lambda: PerformanceAccessContext(
        'PORTAL_USER', 8, '无权限用户', None, (), (), (),
    )
    denied = client.patch(role_path, json={'function_permission_keys': saves[0]})
    assert denied.status_code == 403
    session.expunge_all()
    assert session.get(PerformanceRole, role_id).function_permission_keys == backend


@pytest.mark.asyncio
async def test_real_sql_api_assignment_reopen_replace_revoke_and_next_request_permission(direct_role_api):
    client, db, session, app = direct_role_api
    assert client.get(PATH).json()['total'] == 0
    options = client.get(PATH + '/options').json()
    assert options['users'] == []
    assert {role['id']: role['assignable'] for role in options['roles']} == {11: True, 12: True, 13: True, 16: False}
    response = client.post(PATH, json=employee_payload([11, 11]))
    assert response.status_code == 201, response.text
    assert response.json()['subject_type'] == 'EMPLOYEE'
    assert response.json()['role_ids'] == [11]
    assert response.json()['updated_by'] == '权限管理员'
    reopened = client.get(PATH).json()
    assert reopened['total'] == 1 and reopened['items'][0]['role_ids'] == [11]
    assert client.get(PATH, params={'keyword': 'E8'}).json()['total'] == 1
    assert client.get(PATH, params={'keyword': '不存在'}).json()['total'] == 0
    assert await load_active_authorization(db, 'PORTAL_USER', 8) == ((), ())
    assert await load_active_authorization(db, 'EMPLOYEE', 8, subject_employee_no='WRONG') == ((), ())
    grants, permissions = await load_active_authorization(db, 'EMPLOYEE', 8, subject_employee_no='E8')
    context = PerformanceAccessContext('EMPLOYEE', -8, '员工', None, ('performance.app',), grants, permissions,
        effective_employee_no='E8', feishu_employee_session=True, employee_grant_subject_id=8)
    project = SimpleNamespace(id=1, project_ref='P1', cycle_ref='C1', settings={'data_managers': []})
    with pytest.raises(HTTPException) as missing_snapshot:
        await projects._task_management_scope(context, project, db, projects.TASK_EVALUATION_AUTHORIZATION_KEY)
    assert missing_snapshot.value.status_code == 403
    session.add_all([
        PerformanceAuthorizationSnapshot(id=1, cycle_ref='C1', status='LOCKED'),
        PerformanceAuthorizationSnapshotPerson(id=1, snapshot_id=1, employee_no='E8', display_name='员工'),
        PerformanceProjectMemberSnapshot(id=1, project_id=1, cycle_ref='C1', snapshot_version=1, source_snapshot_id=1),
        PerformanceProjectMember(id=1, snapshot_id=1, employee_no='E8', display_name='员工'),
        PerformanceProjectMember(id=2, snapshot_id=1, employee_no='E2', display_name='他人'),
    ])
    session.commit()
    assert await projects._task_management_scope(context, project, db, projects.TASK_EVALUATION_AUTHORIZATION_KEY) == {'E2'}
    with pytest.raises(HTTPException) as denied:
        await projects._task_management_scope(context, project, db, projects.TASK_CALIBRATION_AUTHORIZATION_KEY)
    assert denied.value.status_code == 403
    assert client.post(PATH, json=employee_payload([11])).status_code == 409
    result = replace_roles(client, [12])
    assert result.status_code == 200, result.text
    assert result.json()['role_ids'] == [12]
    assert client.delete(PATH + '/8', params=EMPLOYEE_QUERY).status_code == 204
    assert client.get(PATH).json()['total'] == 0
    assert await load_active_authorization(db, 'PORTAL_USER', 8) == ((), ())
    with pytest.raises(HTTPException):
        await projects._task_management_scope(context, project, db, projects.TASK_EVALUATION_AUTHORIZATION_KEY)
    stored = session.scalars(select(PerformanceRoleAssignment)).all()
    assert len(stored) == 2 and all(not row.is_active for row in stored)
    assert len(session.scalars(select(PerformanceAuditEvent)).all()) == 4
    assert client.post(PATH, json=employee_payload([11])).status_code == 201
    assert len(session.scalars(select(PerformanceRoleAssignment)).all()) == 2


def test_role_local_authorizations_only_use_current_roster_fallback_for_bound_subject(api, monkeypatch):
    client, _, session, _ = api
    monkeypatch.setattr('app.people_avatar.employee_roster_table', performance_employee.employee_roster_table)
    monkeypatch.setattr('app.people_avatar.settings.FEISHU_APP_ID', '')
    seed_legacy_authorization(session, 11)
    session.get(PerformanceIdentityLink, 1).is_active = False
    session.commit()
    assert client.post(PATH, json=employee_payload([11])).status_code == 201

    rows = [item['authorization'] for item in client.get(role_authorizations_path(11)).json()['items']]
    assert {(row['subject_type'], row['display_name'], row.get('avatar_fallback_text')) for row in rows} == {
        ('EMPLOYEE', '员工', '员'), ('PORTAL_USER', '员工', None),
    }
    assert all(not row.get('avatar_url') for row in rows)


def test_matching_employee_and_portal_ids_are_listed_and_revoked_independently(api, avatar_read):
    client, db, session, _ = api
    seed_legacy_authorization(session, 11)
    response = client.post(PATH, json=employee_payload([11, 12]))
    assert response.status_code == 201, response.text
    avatar_read.assert_not_awaited()
    data = client.get(PATH).json()
    assert data['total'] == 2
    assert [(row['subject_type'], row['user_id'], row['avatar_url']) for row in data['items']] == [
        ('EMPLOYEE', 8, 'https://images.test/employee'), ('PORTAL_USER', 8, 'https://images.test/portal'),
    ]
    avatar_read.assert_awaited_once_with(db, employee_nos={'E8'}, portal_user_ids={8})
    avatar_read.reset_mock()
    assert client.get(PATH, params={'page_size': 1, 'page': 2}).json()['items'] == [data['items'][1]]
    avatar_read.assert_awaited_once_with(db, employee_nos=set(), portal_user_ids={8})
    avatar_read.reset_mock()
    exported = client.get(PATH + '/export').json()
    assert exported['total'] == 2
    assert {(row['subject_type'], row['user_id']) for row in exported['items']} == {('EMPLOYEE', 8), ('PORTAL_USER', 8)}
    assert all('avatar_url' not in row and 'avatar_fallback_text' not in row for row in exported['items'])
    avatar_read.assert_not_awaited()
    role_path = role_authorizations_path(11)
    authorizations = [item['authorization'] for item in client.get(role_path).json()['items']]
    avatar_read.assert_awaited_once_with(db, employee_nos={'E8'}, portal_user_ids={8})
    assert {(row['subject_type'], row['display_name'], row['avatar_url'], row.get('avatar_fallback_text')) for row in authorizations} == {
        ('EMPLOYEE', '员工', 'https://images.test/employee', '员'), ('PORTAL_USER', '员工', 'https://images.test/portal', None),
    }
    legacy = next(row for row in client.get(PATH).json()['items'] if row['subject_type'] == 'PORTAL_USER')
    assert client.put(PATH + '/8', json={'user_id': 8, 'role_ids': [11, 12], 'expected_revision': legacy['revision']}).status_code == 409
    assert client.delete(role_path + '/users/8', params=EMPLOYEE_QUERY).status_code == 204
    assert [row['authorization']['subject_type'] for row in client.get(role_path).json()['items']] == ['PORTAL_USER']
    roster = performance_employee.employee_roster_table()
    session.execute(roster.update().where(roster.c.id == 8).values(employee_no='NEW8'))
    session.commit()
    assert client.post(PATH, json=employee_payload([11], 8, 'NEW8')).status_code == 409
    assert client.delete(PATH + '/8', params=EMPLOYEE_QUERY).status_code == 204
    assert client.get(PATH).json()['items'][0]['subject_type'] == 'PORTAL_USER'
    assert [grant.subject_type for grant in session.scalars(select(PerformanceRoleAssignment)) if grant.is_active] == ['PORTAL_USER']


def test_search_candidates_only_with_keyword_and_trusted_identity(api, avatar_read):
    client, db, session, _ = api
    avatar_read.return_value['E9'] = {'avatar_url': 'https://images.test/nine'}
    roster = performance_employee.employee_roster_table()
    for employee_id, status, email in ((9, '在职', 'nine@example.test'), (10, '离职', 'ten@example.test'),
                                        (11, '在职', 'duplicate@example.test'), (12, '在职', 'duplicate@example.test')):
        session.execute(roster.insert().values(id=employee_id, employee_no=f'E{employee_id}', full_name='员工', employment_status=status, corporate_email=email))
    session.add(User(id=13, login_name='portal-only', display_name='员工', password_hash='unused', is_active=True))
    session.commit()
    options_path = PATH + '/options'
    assert client.get(options_path, params={'keyword': ' '}).json()['users'] == []
    assert client.get(options_path, params={'keyword': '%'}).json()['users'] == []
    avatar_read.assert_not_awaited()
    users = client.get(options_path, params={'keyword': '员工'}).json()['users']
    assert [(user['value'], user['employee_no'], user['avatar_url']) for user in users] == [
        ('8', 'E8', 'https://images.test/employee'), ('9', 'E9', 'https://images.test/nine'),
    ]
    avatar_read.assert_awaited_once_with(db, employee_nos={'E8', 'E9'}, portal_user_ids=set())
    avatar_read.reset_mock()
    assert client.get(options_path, params={'keyword': ' e9 '}).json()['users'] == [users[1]]
    avatar_read.assert_awaited_once_with(db, employee_nos={'E9'}, portal_user_ids=set())
    assert client.post(PATH, json=employee_payload([11], 9, 'E9')).status_code == 201
    assert session.get(User, 9) is None
    assert client.post(PATH, json=employee_payload([11], 10, 'E10')).status_code == 409
    assert client.post(PATH, json=employee_payload([11], 11, 'E11')).status_code == 409


def test_employee_avatar_uses_shared_cache_for_picker_and_edit(api, monkeypatch):
    from app import people_avatar

    client, _, session, _ = api
    roster = performance_employee.employee_roster_table()
    monkeypatch.setattr(people_avatar, '_roster', lambda: roster)
    monkeypatch.setattr(people_avatar.settings, 'FEISHU_APP_ID', 'test-avatar-app')
    email = 'nine@example.test'
    url = 'https://example.test/employee9.png'
    session.execute(roster.insert().values(id=9, employee_no='E9', full_name='员工九', employment_status='在职', corporate_email=email))
    people_avatar._CACHE.create(session.bind)
    session.execute(people_avatar._CACHE.insert().values(
        app_id='test-avatar-app', subject_kind='employee', subject_ref='E9',
        binding_key=people_avatar._Subject(status='在职', contacts=(('email', email),)).binding_key,
        open_id='ou_test_9', avatar_url=url, next_refresh_at=datetime.now(UTC),
    ))
    session.commit()
    candidate = client.get(PATH + '/options', params={'keyword': 'E9'}).json()['users'][0]
    assert (candidate['avatar_url'], candidate['avatar_fallback_text']) == (url, '员')
    assert 'avatar_url' not in client.get(PATH + '/options', params={'keyword': 'E8'}).json()['users'][0]
    assert client.post(PATH, json=employee_payload([11], 9, 'E9')).status_code == 201
    assert session.get(User, 9) is None
    item = client.get(PATH).json()['items'][0]
    role_item = client.get(role_authorizations_path(11)).json()['items'][0]['authorization']
    assert item['avatar_url'] == role_item['avatar_url'] == url


def test_employee_number_exact_match_precedes_paginated_substrings(api):
    client, _, session, _ = api
    roster = performance_employee.employee_roster_table()
    for user_id in range(20, 73):
        session.execute(roster.insert().values(id=user_id, employee_no=f'E8{user_id}', full_name=f'A{user_id}', employment_status='在职', corporate_email=f'candidate{user_id}@example.test'))
    session.commit()
    path = PATH + '/options'
    first = client.get(path, params={'keyword': 'e8'}).json()
    assert first['users'][0]['employee_no'] == 'E8'
    assert len(first['users']) == 50 and first['next_offset'] == 50
    next_page = client.get(path, params={'keyword': 'e8', 'offset': first['next_offset']}).json()
    assert len(next_page['users']) == 4 and next_page['next_offset'] is None
    assert len({person['value'] for person in first['users'] + next_page['users']}) == 54


def test_portal_identity_conflict_does_not_block_verified_employee_grant(api, monkeypatch):
    client, _, session, _ = api
    roster = Table('authorization_test_roster', MetaData(), Column('corporate_email', String), Column('employee_no', String))
    roster.create(session.bind)
    monkeypatch.setattr(auth_context, 'employee_roster_table', lambda: roster)
    session.get(User, 8).email = 'test@example.test'
    session.execute(roster.insert().values(corporate_email='TEST@example.test', employee_no='E9'))
    session.commit()
    assert client.get(PATH + '/options', params={'keyword': 'E8'}).json()['users'][0]['value'] == '8'
    assert client.post(PATH, json={'user_id': 8, 'role_ids': [13]}).status_code == 422
    assert client.post(PATH, json=employee_payload([13])).status_code == 201
    assert client.get(PATH).json()['items'][0]['subject_type'] == 'EMPLOYEE'


def test_stale_edit_cannot_overwrite_another_grant(api, monkeypatch):
    client, db, session, _ = api
    first = client.post(PATH, json=employee_payload([11])).json()
    assert client.post(PATH, json=employee_payload([13])).status_code == 201
    rejected = client.put(PATH + '/8', json={**employee_payload([12]), 'expected_revision': first['revision']})
    assert rejected.status_code == 409
    assert client.put(PATH + '/8', json={'user_id': 8, 'role_ids': [12]}).status_code == 422
    assert client.get(PATH).json()['items'][0]['role_ids'] == [11, 13]
    assert len(session.scalars(select(PerformanceAuditEvent)).all()) == 2
    statements = []
    original_execute = db.execute

    async def capture(statement):
        statements.append(str(statement.compile(dialect=postgresql.dialect())))
        return await original_execute(statement)

    monkeypatch.setattr(db, 'execute', capture)
    assert client.delete(PATH + '/8', params=EMPLOYEE_QUERY).status_code == 204
    assert any('FOR UPDATE OF performance_role_assignments' in sql for sql in statements)


@pytest.mark.parametrize('edit', [False, True])
def test_save_response_is_captured_before_releasing_locks(api, monkeypatch, edit):
    client, db, session, _ = api
    if edit:
        first = client.post(PATH, json=employee_payload([11])).json()
    original_commit = db.commit

    async def commit_then_revoke():
        await original_commit()
        for assignment in session.scalars(select(PerformanceRoleAssignment)):
            assignment.is_active = False
        await original_commit()

    monkeypatch.setattr(db, 'commit', commit_then_revoke)
    payload = employee_payload([12])
    response = client.put(PATH + '/8', json={**payload, 'expected_revision': first['revision']}) if edit else client.post(PATH, json=payload)
    assert response.status_code == (200 if edit else 201), response.text
    assert response.json()['role_ids'] == [12]
    assert client.get(PATH).json()['total'] == 0


@pytest.mark.asyncio
async def test_config_permission_can_grant_admin_without_changing_other_assignments(direct_role_api):
    client, db, session, app = direct_role_api
    app.dependency_overrides[get_performance_access_context] = lambda: PerformanceAccessContext(
        'PORTAL_USER', 9, '角色配置操作人', None, ('performance.admin',), (), (roles.ROLE_CONFIGURATION_PERMISSION,),
    )
    session.add(PerformancePermission(id=1, code='performance.configuration.manage', name='绩效配置', category='configuration'))
    session.add(PerformanceRolePermission(role_id=13, permission_id=1))
    session.add_all([
        PerformanceRoleAssignment(subject_type='SYSTEM_ACCOUNT', subject_id=8, role_id=13, scope_type='GLOBAL', scope_ref='GLOBAL', is_active=True),
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=8, role_id=13, scope_type='PROJECT', scope_ref='P1', is_active=True),
        PerformanceRoleAssignment(subject_type='PORTAL_USER', subject_id=8, role_id=17, scope_type='GLOBAL', scope_ref='GLOBAL', is_active=True),
    ])
    session.commit()
    assert client.post(PATH, json=employee_payload([13])).status_code == 201
    session.expunge_all()
    assert client.get(PATH, params={'keyword': '绩效管理员'}).json()['items'][0]['role_ids'] == [13]
    assert client.get(PATH + '/export').json()['items'][0]['role_ids'] == [13]
    granted, permissions = await load_active_authorization(db, 'EMPLOYEE', 8, subject_employee_no='E8')
    assert any(role.code == 'performance.admin' and role.scope_type == 'GLOBAL' for role in granted)
    assert 'performance.configuration.manage' in permissions
    assert replace_roles(client, [12]).json()['role_ids'] == [12]
    assert not any(role.code == 'performance.admin' and role.scope_type == 'GLOBAL' for role in (await load_active_authorization(db, 'EMPLOYEE', 8, subject_employee_no='E8'))[0])
    assert replace_roles(client, [12, 13]).json()['role_ids'] == [12, 13]
    assert client.delete(PATH + '/8', params=EMPLOYEE_QUERY).status_code == 204
    session.expunge_all()
    assert client.get(PATH).json()['total'] == 0
    assert client.get(PATH + '/export').json()['total'] == 0
    assert not any(role.code == 'performance.admin' and role.scope_type == 'GLOBAL' for role in (await load_active_authorization(db, 'EMPLOYEE', 8, subject_employee_no='E8'))[0])
    remaining = {(row.subject_type, row.scope_type, row.role_id) for row in session.scalars(select(PerformanceRoleAssignment)).all() if row.is_active}
    assert remaining == {('SYSTEM_ACCOUNT', 'GLOBAL', 13), ('PORTAL_USER', 'PROJECT', 13), ('PORTAL_USER', 'GLOBAL', 17)}
    audit = session.scalars(select(PerformanceAuditEvent).order_by(PerformanceAuditEvent.id)).all()
    assert [event.event_type for event in audit if event.after_state['role_id'] == 13] == [
        'PERFORMANCE_ROLE_ASSIGNED', 'PERFORMANCE_ROLE_REVOKED', 'PERFORMANCE_ROLE_ASSIGNED', 'PERFORMANCE_ROLE_REVOKED',
    ]


@pytest.mark.parametrize('role_id', [14, 15, 16, 17, 18, 19, 999])
def test_reject_system_inactive_assessment_unknown_roles_without_partial_write(direct_role_api, role_id):
    client, db, session, app = direct_role_api
    response = client.post(PATH, json=employee_payload([11, role_id]))
    assert response.status_code == 409
    assert not session.scalars(select(PerformanceRoleAssignment)).all()
    assert not session.scalars(select(PerformanceAuditEvent)).all()


def test_api_denies_missing_permission_invalid_identity_and_forged_scope(api, avatar_read):
    client, db, session, app = api
    assert client.post(PATH, json=employee_payload([11], 999)).status_code == 409
    assert client.post(PATH, json=employee_payload([11], 8, 'wrong')).status_code == 409
    assert client.post(PATH, json={'user_id': 8, 'role_ids': [11]}).status_code == 422
    assert client.post(PATH, json={'user_id': 8, 'role_ids': [11], 'scope_type': 'GLOBAL'}).status_code == 422
    assert client.post(PATH, json={'user_ids': [8], 'role_ids': [13]}).status_code == 422
    assert client.put(PATH + '/8', json={'user_id': 9, 'role_ids': [11], 'expected_revision': '0' * 64}).status_code == 422
    ordinary = PerformanceAccessContext('PORTAL_USER', 8, '员工', None, ('performance.app',), (), ())
    app.dependency_overrides[get_performance_access_context] = lambda: ordinary
    for method, suffix, payload in [('GET', '', None), ('GET', '/options?keyword=E8', None), ('GET', '/export', None), ('POST', '', {'user_id': 8, 'role_ids': [13]}), ('PUT', '/8', {'user_id': 8, 'role_ids': [13]}), ('DELETE', '/8', None)]:
        assert client.request(method, PATH + suffix, json=payload).status_code == 403
    avatar_read.assert_not_awaited()


@pytest.mark.asyncio
async def test_feature_removal_role_disable_and_assignment_revoke_deny_stale_context(api):
    client, db, session, app = api
    seed_legacy_authorization(session, 11)
    grants, permissions = await load_active_authorization(db, 'PORTAL_USER', 8)
    context = PerformanceAccessContext('PORTAL_USER', 8, '员工', None, ('performance.app',), grants, permissions)
    project = SimpleNamespace(id=1, project_ref='P1', cycle_ref='C1', settings={'data_managers': []})
    role = session.get(PerformanceRole, 11)
    for change in ('key', 'role', 'assignment'):
        role.function_permission_keys = [projects.TASK_EVALUATION_AUTHORIZATION_KEY]
        role.is_active = True
        assignment = session.scalar(select(PerformanceRoleAssignment))
        assignment.is_active = True
        if change == 'key': role.function_permission_keys = []
        if change == 'role': role.is_active = False
        if change == 'assignment': assignment.is_active = False
        session.commit()
        with pytest.raises(HTTPException) as denied:
            await projects._task_management_scope(context, project, db, projects.TASK_EVALUATION_AUTHORIZATION_KEY)
        assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_progress_scope_does_not_authorize_tasks_and_owner_rule_is_preserved(monkeypatch):
    async def scope(_context, _project, _db, key):
        if key == 'performance.frontend.progress': return None
        raise HTTPException(403, 'denied')
    monkeypatch.setattr(projects, '_project_data_scope', scope)
    context = PerformanceAccessContext('PORTAL_USER', 8, '员工', None, (), (), ())
    task = SimpleNamespace(id=1, handler_ref='OWNER', target_employee_no='E1')
    node = SimpleNamespace(node_type='evaluation')
    project = SimpleNamespace(cycle_ref='C1')
    from dataclasses import replace
    for actor, allowed in [('OTHER', False), ('OWNER', True), ('E1', False)]:
        account = replace(context, effective_employee_no=actor)
        assert await projects._authorize_task_delegation(task, node, project, account, actor, None, {1: []}, None) is allowed


def test_actual_task_delegation_endpoints_consume_assigned_keys_and_revoke_immediately(api):
    client, db, session, app = api
    now = datetime.now(UTC)
    session.add_all([
        PerformanceAuthorizationSnapshot(id=1, cycle_ref='C1', status='LOCKED'),
        PerformanceAuthorizationSnapshotPerson(id=1, snapshot_id=1, portal_user_id=8, employee_no='E8', display_name='授权管理员'),
        PerformanceAuthorizationSnapshotPerson(id=2, snapshot_id=1, employee_no='RECIPIENT', display_name='接收人', employment_status='在职'),
        PerformanceProject(id=1, project_ref='P1', cycle_ref='C1', name='隔离项目', status='STARTED', administrators=[], settings={}),
        PerformanceProjectMemberSnapshot(id=1, project_id=1, cycle_ref='C1', snapshot_version=1, source_snapshot_id=1),
        PerformanceProjectMember(id=1, snapshot_id=1, employee_no='TARGET', display_name='目标人员', direct_supervisor_employee_no='OWNER', position_level='不可泄露职级'),
        PerformanceProjectNodeSnapshot(id=1, project_id=1, node_id='eval', name='上级评估', node_type='evaluation', node_order=1, config={'template': {'executor_role_code': 'assessment.line_manager'}}),
        PerformanceProjectNodeSnapshot(id=2, project_id=1, node_id='cal', name='校准', node_type='calibration', node_order=2, config={'calibration': {'role_code': 'assessment.calibrator', 'phases': [{'phase_id': 'first', 'assignments': [{'handler_ref': 'OWNER', 'employee_no': 'TARGET', 'allow_authorize': True}]}]}}),
        PerformanceNodeTask(id=1, project_id=1, cycle_ref='C1', member_snapshot_id=1, node_snapshot_id=1, target_employee_no='TARGET', handler_ref='OWNER', task_kind='evaluation', phase_id='', answers={'historical': 'unchanged'}, draft_answers={'draft': 'unchanged'}, answer_version=3),
        PerformanceNodeTask(id=2, project_id=1, cycle_ref='C1', member_snapshot_id=1, node_snapshot_id=2, target_employee_no='TARGET', handler_ref='OWNER', task_kind='calibration', phase_id='first', answers={}),
    ])
    session.commit()
    async def employee_context():
        grants, permissions = await load_active_authorization(db, 'EMPLOYEE', 8, subject_employee_no='E8')
        return PerformanceAccessContext('EMPLOYEE', -8, '授权管理员', None, ('performance.app',), grants, permissions,
            effective_employee_no='E8', feishu_employee_session=True, employee_grant_subject_id=8)
    admin_context = app.dependency_overrides[get_performance_access_context]
    assert client.post(PATH, json=employee_payload([11])).status_code == 201
    app.dependency_overrides[get_performance_access_context] = employee_context
    payload = {'action': 'AUTHORIZE', 'recipient_employee_no': 'RECIPIENT', 'reason': '隔离授权验证'}
    evaluation = '/api/v1/performance/projects/1/tasks/1'
    calibration = '/api/v1/performance/projects/1/tasks/2'
    assert client.get(evaluation + '/delegation-candidates').status_code == 200
    created = client.post(evaluation + '/delegations', json=payload)
    assert created.status_code == 200, created.text
    assert client.get(calibration + '/delegation-candidates').status_code == 403
    assert client.post(calibration + '/delegations', json=payload).status_code == 403
    member_list = client.get('/api/v1/performance/projects/1/members')
    assert member_list.status_code == 200, member_list.text
    assert member_list.json()['items'][0]['can_authorize'] is True
    assert member_list.json()['items'][0]['position_level'] is None
    assert member_list.json()['items'][0]['rating'] is None
    assert client.get('/api/v1/performance/projects/1/matrix').status_code == 403
    app.dependency_overrides[get_performance_access_context] = admin_context
    assert replace_roles(client, [12]).status_code == 200
    app.dependency_overrides[get_performance_access_context] = employee_context
    assert client.post(evaluation + '/delegations', json=payload).status_code == 403
    created_calibration = client.post(calibration + '/delegations', json=payload)
    assert created_calibration.status_code == 200, created_calibration.text
    app.dependency_overrides[get_performance_access_context] = admin_context
    assert client.delete(PATH + '/8', params=EMPLOYEE_QUERY).status_code == 204
    app.dependency_overrides[get_performance_access_context] = employee_context
    assert client.get(calibration + '/delegation-candidates').status_code == 403
    assert client.post(calibration + '/delegations', json=payload).status_code == 403
    task = session.get(PerformanceNodeTask, 1)
    assert task.handler_ref == 'OWNER' and task.answer_version == 3
    assert task.answers == {'historical': 'unchanged'} and task.draft_answers == {'draft': 'unchanged'}
    assert len(session.scalars(select(PerformanceNodeTaskAuthorization)).all()) == 2

    from dataclasses import replace
    from datetime import timedelta
    from app.performance.models import PerformanceCycle
    PerformanceCycle.__table__.create(session.get_bind(), checkfirst=True)
    session.add(PerformanceCycle(id=1, cycle_ref='C1', name='周期', period_year=2026, period_type='YEAR', start_at=now, end_at=now + timedelta(days=365), lock_rule='IMMEDIATE', created_by_type='PORTAL_USER', created_by_ref='8'))
    target_project = session.get(PerformanceProject, 1)
    target_project.administrator_employee_nos = ['E8']
    target_project.settings = {'data_managers': ['PROJECT_ADMIN']}
    session.add(PerformanceRole(id=16, code='performance.project_admin', name='项目管理员', role_type='MANAGEMENT', is_active=True, function_permission_keys=['performance.frontend.progress', 'performance.frontend.data-view']))
    session.commit()
    session.delete(session.get(PerformanceIdentityLink, 1))
    session.add(User(id=99, login_name='operator99', display_name='操作者', password_hash='unused', is_active=True))
    session.add(PerformanceAuthorizationSnapshotPerson(id=3, snapshot_id=1, portal_user_id=99, employee_no='E99', display_name='操作者'))
    session.commit()
    async def switched_employee_context():
        return replace(await employee_context(), subject_type='EMPLOYEE', subject_id=0, effective_employee_no='E8', operator_user_id=99,
            switch_session_id='switch-99', feishu_employee_session=False, employee_grant_subject_id=None)
    app.dependency_overrides[get_performance_access_context] = switched_employee_context
    records = client.get('/api/v1/performance/project-management/authorization-records?cycle_id=1')
    assert records.status_code == 200, records.text
    assert [row['task_id'] for row in records.json()['authorization_records']] == [1]
    assert all(not row['can_revoke'] for row in records.json()['authorization_records'])
    calibration_rows = client.get('/api/v1/performance/project-management/calibration-authorization?cycle_id=1')
    assert calibration_rows.status_code == 200, calibration_rows.text
    rows = calibration_rows.json()['items']
    assert len(rows) == 2
    delegated_row = next(row for row in rows if row['source'] == 'DELEGATION')
    assert delegated_row['task_ids'] == [2]
    assert delegated_row['authorizations'][0]['id'] == created_calibration.json()['id']
    row = next(row for row in rows if row['source'] == 'BACKEND')
    assert row['allow_authorize'] is True
    assert all(row['can_authorize'] is False and row['can_revoke'] is False for row in rows)
    assert client.post(evaluation + '/delegations', json=payload).status_code == 403
    assert client.post(calibration + '/delegations', json=payload).status_code == 403
    authorization = session.scalar(select(PerformanceNodeTaskAuthorization).where(PerformanceNodeTaskAuthorization.task_id == 2))
    authorization.grantor_employee_no = 'OWNER'
    session.commit()
    assert client.delete(calibration + f'/delegations/{authorization.id}').status_code == 403
    assert session.get(PerformanceNodeTaskAuthorization, authorization.id).status == 'ACTIVE'
    target_project.administrator_employee_nos = []
    session.commit()
    assert client.get('/api/v1/performance/project-management/authorization-records?cycle_id=1').status_code == 403
    assert client.get('/api/v1/performance/project-management/calibration-authorization?cycle_id=1').status_code == 403


@pytest.mark.parametrize('scope', [None, {'E1', 'NO_NAME'}])
def test_authorization_records_display_task_snapshot_names_for_both_tabs(api, monkeypatch, scope):
    client, db, session, app = api
    session.add_all([
        PerformanceProject(id=1, project_ref='P1', cycle_ref='C1', name='项目一', status='STARTED', settings={}),
        PerformanceProject(id=2, project_ref='P2', cycle_ref='C1', name='项目二', status='STARTED', settings={}),
        PerformanceProjectMemberSnapshot(id=1, project_id=1, cycle_ref='C1', snapshot_version=1, source_snapshot_id=1),
        PerformanceProjectMemberSnapshot(id=2, project_id=1, cycle_ref='C1', snapshot_version=2, source_snapshot_id=2),
        PerformanceProjectMemberSnapshot(id=3, project_id=2, cycle_ref='C1', snapshot_version=1, source_snapshot_id=3),
        PerformanceProjectMember(id=1, snapshot_id=1, employee_no='E1', display_name='历史显示名'),
        PerformanceProjectMember(id=2, snapshot_id=2, employee_no='E1', display_name='新快照显示名'),
        PerformanceProjectMember(id=3, snapshot_id=3, employee_no='E1', display_name='其他项目显示名'),
        PerformanceProjectMember(id=4, snapshot_id=1, employee_no='NO_NAME', display_name=''),
        PerformanceProjectMember(id=5, snapshot_id=1, employee_no='HIDDEN', display_name='范围外人员'),
        PerformanceProjectNodeSnapshot(id=1, project_id=1, node_id='eval', name='上级评估', node_type='evaluation', node_order=1, config={}),
        PerformanceProjectNodeSnapshot(id=2, project_id=1, node_id='cal', name='校准', node_type='calibration', node_order=2, config={}),
        PerformanceProjectNodeSnapshot(id=3, project_id=1, node_id='comm', name='结果沟通', node_type='result_communication', node_order=3, config={}),
        PerformanceProjectNodeSnapshot(id=4, project_id=1, node_id='reconsideration', name='结果复议', node_type='result_reconsideration', node_order=4, config={}),
    ])
    for task_id, snapshot_id, employee_no, node_id, task_kind, event_type in [
        (1, 1, 'E1', 1, 'evaluation', 'PERFORMANCE_TASK_AUTHORIZED'),
        (2, 1, 'E1', 1, 'evaluation', 'PERFORMANCE_TASK_TRANSFERRED'),
        (3, 2, 'E1', 1, 'evaluation', 'PERFORMANCE_TASK_TRANSFERRED'),
        (4, 1, 'NO_NAME', 1, 'evaluation', 'PERFORMANCE_TASK_AUTHORIZED'),
        (5, 1, 'HIDDEN', 1, 'evaluation', 'PERFORMANCE_TASK_AUTHORIZED'),
        (6, 1, 'E1', 2, 'calibration', 'PERFORMANCE_TASK_AUTHORIZED'),
        (7, 1, 'E1', 2, 'calibration', 'PERFORMANCE_TASK_TRANSFERRED'),
        (8, 1, 'E1', 3, 'result_communication', 'PERFORMANCE_TASK_AUTHORIZED'),
        (9, 1, 'E1', 4, 'result_reconsideration', 'PERFORMANCE_TASK_TRANSFERRED'),
    ]:
        session.add(PerformanceNodeTask(id=task_id, project_id=1, cycle_ref='C1', member_snapshot_id=snapshot_id, node_snapshot_id=node_id, target_employee_no=employee_no, handler_ref=f'OWNER{task_id}', task_kind=task_kind, phase_id='', answers={}))
        session.add(PerformanceAuditEvent(id=task_id, cycle_ref='C1', employee_no=employee_no, event_type=event_type, actor_type='EMPLOYEE', actor_ref='OWNER', subject_type='PERFORMANCE_NODE_TASK', subject_ref=str(task_id), after_state={'project_id': 1, 'authorization_id': task_id, 'initiator_name': '发起显示名', 'recipient_name': '接收显示名', 'reviewee_names': [employee_no] if employee_no != 'NO_NAME' else ['旧记录姓名']}))
    for event_id, task_id in [(10, 6), (11, 9), (12, 1)]:
        session.add(PerformanceAuditEvent(id=event_id, cycle_ref='C1', employee_no='E1', event_type='PERFORMANCE_TASK_AUTHORIZATION_REVOKED', actor_type='EMPLOYEE', actor_ref='OWNER', subject_type='PERFORMANCE_NODE_TASK', subject_ref=str(task_id), after_state={'project_id': 1, 'authorization_id': task_id}))
    session.commit()
    project = session.get(PerformanceProject, 1)
    async def permitted(*_args): return [(project, scope)]
    async def view_scope(*_args): return scope
    monkeypatch.setattr(projects, '_task_authorization_projects', permitted)
    monkeypatch.setattr(projects, '_task_authorization_view_scope', view_scope)
    url = '/api/v1/performance/project-management/authorization-records?cycle_id=1'
    for _ in range(2):
        response = client.get(url)
        assert response.status_code == 200, response.text
        result = response.json()
        records = {row['task_id']: row for row in result['authorization_records'] + result['transfer_records']}
        assert records[1]['reviewees'] == records[2]['reviewees'] == ['历史显示名']
        assert records[3]['reviewees'] == ['新快照显示名']
        assert records[4]['reviewees'] == (['NO_NAME'] if scope is not None else ['旧记录姓名'])
        assert all(row['initiator'] == '发起显示名' and row['authorized_person'] == '接收显示名' for row in records.values())
        assert {row['task_id'] for row in result['transfer_records']} == {2, 3, 9}
        assert {row['task_id'] for row in result['authorization_records']} == ({1, 4, 5, 8} if scope is None else {1, 4, 8})
        assert records[8]['reviewees'] == records[9]['reviewees'] == ['历史显示名']
        assert records[1]['status'] == records[9]['status'] == '已撤销'
        assert records[8]['status'] == '已授权'
        assert (5 in records) == (scope is None)
        assert all('其他项目显示名' not in row['reviewees'] for row in records.values())
    assert session.get(PerformanceAuditEvent, 1).after_state['reviewee_names'] == ['E1']
    assert session.get(PerformanceProjectMember, 1).display_name == '历史显示名'


def test_authorization_record_employee_options_scope_and_keyword(member_actions_api, monkeypatch):
    from app.performance import projects_router as projects
    client, _db, session, _app, _context = member_actions_api
    project = session.get(PerformanceProject, 1)
    async def permitted(*_args): return [(project, {'OWNER'})]
    monkeypatch.setattr(projects, '_task_authorization_projects', permitted)
    url = '/api/v1/performance/project-management/authorization-records/employee-options?cycle_id=1&keyword=人'
    response = client.get(url)
    assert response.status_code == 200, response.text
    assert response.json() == {'items': [{'value': 'OWNER', 'label': '原处理人', 'sub_label': None}]}
    assert client.get('/api/v1/performance/project-management/authorization-records/employee-options?cycle_id=1&keyword=').json() == {'items': []}
    filtered = client.get('/api/v1/performance/project-management/authorization-records?cycle_id=1&from_ids=E8&to_ids=OWNER&reviewee_user_ids=TARGET&authorization_status=revoked')
    assert filtered.status_code == 200, filtered.text
    assert client.get('/api/v1/performance/project-management/authorization-records?cycle_id=1&authorization_status=unknown').status_code == 422


@pytest.fixture
def member_actions_api(api):
    from datetime import timedelta
    from app.performance.models import PerformanceCycle, PerformanceHrbpPermission, PerformanceOtherPermissionSetting, PerformanceSubjectVisibilitySetting
    client, db, session, app = api
    for model in (PerformanceCycle, PerformanceHrbpPermission, PerformanceOtherPermissionSetting, PerformanceSubjectVisibilitySetting):
        model.__table__.create(session.get_bind(), checkfirst=True)
    now = datetime.now(UTC)
    session.add_all([
        PerformanceCycle(id=1, cycle_ref='C1', name='周期', period_year=2026, period_type='YEAR', start_at=now, end_at=now + timedelta(days=365), lock_rule='IMMEDIATE', created_by_type='PORTAL_USER', created_by_ref='8'),
        PerformanceAuthorizationSnapshot(id=1, cycle_ref='C1', status='LOCKED'),
        PerformanceAuthorizationSnapshotPerson(id=1, snapshot_id=1, employee_no='E8', display_name='管理员'),
        PerformanceAuthorizationSnapshotPerson(id=2, snapshot_id=1, employee_no='OWNER', display_name='原处理人'),
        PerformanceProject(id=1, project_ref='P1', cycle_ref='C1', name='项目', status='STARTED', administrator_employee_nos=['E8'], administrators=['管理员'], settings={'data_managers': ['PROJECT_ADMIN', 'HRBP']}),
        PerformanceProjectMemberSnapshot(id=1, project_id=1, cycle_ref='C1', snapshot_version=1, source_snapshot_id=1),
        PerformanceProjectMemberSnapshot(id=2, project_id=1, cycle_ref='C1', snapshot_version=2, source_snapshot_id=1),
        PerformanceProjectMember(id=1, snapshot_id=1, employee_no='TARGET', display_name='历史人员', organization_ref='集团/旧部门'),
        PerformanceProjectMember(id=2, snapshot_id=2, employee_no='TARGET', display_name='当前人员', organization_ref='集团/研发', direct_supervisor_employee_no='OWNER'),
        PerformanceProjectMember(id=3, snapshot_id=2, employee_no='OUTSIDE', display_name='范围外人员', organization_ref='集团/销售'),
        PerformanceRole(id=16, code='performance.project_admin', name='项目管理员', role_type='MANAGEMENT', is_active=True, function_permission_keys=['performance.frontend.data-view', 'performance.frontend.progress', 'performance.frontend.manage-evaluatees', projects.TASK_EVALUATION_AUTHORIZATION_KEY]),
        PerformanceRole(id=17, code='performance.hrbp', name='HRBP', role_type='MANAGEMENT', is_active=True, function_permission_keys=['performance.frontend.data-view', 'performance.frontend.manage-evaluatees']),
        PerformanceHrbpPermission(id=1, cycle_ref='C1', hrbp_employee_no='E8', scope=['集团/研发'], invisible_people=[]),
    ])
    session.commit()
    context = PerformanceAccessContext('EMPLOYEE', 0, '管理员', None, ('performance.app',), (), (), effective_employee_no='E8', management_role='project_admin', management_cycle_id=1)
    app.dependency_overrides[get_performance_access_context] = lambda: context
    return client, db, session, app, context


@pytest.mark.parametrize('action, recipient', [('AUTHORIZE', 'OUTSIDE'), ('TRANSFER', 'NON_MEMBER')])
def test_hrbp_can_delegate_to_snapshot_people_without_expanding_task_scope(member_actions_api, action, recipient):
    from dataclasses import replace
    client, _db, session, app, context = member_actions_api
    app.dependency_overrides[get_performance_access_context] = lambda: replace(context, management_role='hrbp')
    role = session.get(PerformanceRole, 17)
    original_keys = role.function_permission_keys
    role.function_permission_keys = [*original_keys, projects.TASK_EVALUATION_AUTHORIZATION_KEY]
    session.add_all([
        PerformanceAuthorizationSnapshot(id=2, cycle_ref='C2', status='LOCKED'),
        PerformanceAuthorizationSnapshotPerson(id=3, snapshot_id=1, employee_no='TARGET', display_name='被评估人', employment_status='在职'),
        PerformanceAuthorizationSnapshotPerson(id=4, snapshot_id=1, employee_no='OUTSIDE', display_name='其他部门', employment_status='在职'),
        PerformanceAuthorizationSnapshotPerson(id=5, snapshot_id=1, employee_no='NON_MEMBER', display_name='非项目成员', employment_status='在职'),
        PerformanceAuthorizationSnapshotPerson(id=6, snapshot_id=1, employee_no='LEAVER', display_name='已离职员工', employment_status='已离职'),
        PerformanceAuthorizationSnapshotPerson(id=7, snapshot_id=2, employee_no='OTHER_SNAPSHOT', display_name='其他快照人员', employment_status='在职'),
        PerformanceProjectNodeSnapshot(id=1, project_id=1, node_id='eval', name='上级评价', node_type='evaluation', node_order=1, config={}),
        PerformanceNodeTask(id=1, project_id=1, cycle_ref='C1', member_snapshot_id=2, node_snapshot_id=1, target_employee_no='TARGET', handler_ref='OWNER', task_kind='evaluation', phase_id=''),
        PerformanceNodeTask(id=2, project_id=1, cycle_ref='C1', member_snapshot_id=2, node_snapshot_id=1, target_employee_no='OUTSIDE', handler_ref='OWNER', task_kind='evaluation', phase_id=''),
    ])
    session.commit()
    path = '/api/v1/performance/projects'
    allowed, denied = f'{path}/1/tasks/1', f'{path}/1/tasks/2'
    payload = {'action': action, 'recipient_employee_no': recipient}
    expected = {'E8', 'OUTSIDE', 'NON_MEMBER'}
    response = client.get(allowed + '/delegation-candidates')
    assert response.status_code == 200, response.text
    assert {person['employee_no'] for person in response.json()} == expected
    assert client.get(denied + '/delegation-candidates').status_code == 403
    batch = client.post(path + '/delegation-candidates/batch', json={'project_id': 1, 'task_ids': [1, 2]})
    assert batch.status_code == 200, batch.text
    assert [(group['task_id'], {person['employee_no'] for person in group['candidates']}) for group in batch.json()] == [(1, expected)]
    forbidden = client.post(denied + '/delegations', json=payload)
    assert (forbidden.status_code, forbidden.json()['detail']) == (403, 'TASK_AUTHORIZATION_FORBIDDEN')
    for excluded in ('OWNER', 'TARGET', 'LEAVER', 'OTHER_SNAPSHOT'):
        invalid = client.post(allowed + '/delegations', json={**payload, 'recipient_employee_no': excluded})
        assert (invalid.status_code, invalid.json()['detail']) == (422, 'TASK_AUTHORIZATION_RECIPIENT_INVALID')
    assert session.scalars(select(PerformanceNodeTaskAuthorization)).all() == []
    assert session.scalars(select(PerformanceAuditEvent)).all() == []

    created = client.post(allowed + '/delegations', json=payload)
    assert created.status_code == 200, created.text
    session.expunge_all()
    saved = session.scalars(select(PerformanceNodeTaskAuthorization)).one()
    assert (saved.task_id, saved.authorization_type, saved.recipient_employee_no, saved.status) == (1, action, recipient, 'ACTIVE')
    events = session.scalars(select(PerformanceAuditEvent)).all()
    assert len(events) == 1 and events[0].after_state['recipient_employee_no'] == recipient
    reopened = client.get(allowed + '/delegations')
    assert reopened.status_code == 200, reopened.text
    assert [row['recipient_employee_no'] for row in reopened.json()] == [recipient]

    session.get(PerformanceRole, 17).function_permission_keys = original_keys
    session.commit()
    assert client.get(allowed + '/delegation-candidates').status_code == 403
    assert client.post(allowed + '/delegations', json=payload).status_code == 403


@pytest.mark.parametrize('role_key', ['project_admin', None])
@pytest.mark.parametrize('function_keys, expected_status', [
    ([projects.TASK_CALIBRATION_AUTHORIZATION_KEY], 403),
    ([projects.TASK_EVALUATION_AUTHORIZATION_KEY], 200),
    (['performance.frontend.progress'], 200),
    (['performance.frontend.data-view'], 200),
    ([projects.TASK_CALIBRATION_AUTHORIZATION_KEY, 'performance.frontend.progress'], 200),
    ([projects.TASK_CALIBRATION_AUTHORIZATION_KEY, 'performance.frontend.data-view'], 200),
])
def test_authorization_records_exclude_calibration_only_permission(member_actions_api, role_key, function_keys, expected_status):
    from dataclasses import replace
    client, db, session, app, context = member_actions_api
    context = replace(context, management_role=role_key)
    app.dependency_overrides[get_performance_access_context] = lambda: context
    session.get(PerformanceRole, 16).function_permission_keys = function_keys
    session.get(PerformanceProject, 1).settings = {'data_managers': ['PROJECT_ADMIN']}
    session.commit()
    response = client.get('/api/v1/performance/project-management/authorization-records?cycle_id=1')
    assert response.status_code == expected_status, response.text
    if expected_status == 200:
        assert response.json() == {'cycle_id': 1, 'authorization_records': [], 'transfer_records': []}


@pytest.mark.parametrize('role_key', ['project_admin', None])
def test_member_detail_empty_tabs_remove_capability_and_live_role_revocation(member_actions_api, role_key):
    from dataclasses import replace
    client, db, session, app, context = member_actions_api
    context = replace(context, management_role=role_key)
    app.dependency_overrides[get_performance_access_context] = lambda: context
    detail_path = '/api/v1/performance/projects/1/members/TARGET/detail'
    delete_path = '/api/v1/performance/projects/1/members/TARGET'
    result = client.get(detail_path)
    assert result.status_code == 200, result.text
    assert result.json()['management_tabs'] == []
    assert result.json()['member_actions'] == {'can_remove': True, 'task_map': []}
    assert client.delete(delete_path, params={'root_review_id': 1}).status_code == 409
    assert session.get(PerformanceProjectMember, 1) is not None and session.get(PerformanceProjectMember, 2) is not None
    assert client.get(detail_path, params={'root_review_id': 1}).json()['member_actions'] == {'can_remove': False, 'task_map': []}
    role = session.get(PerformanceRole, 16)
    for change in ('function', 'role', 'selection', 'administrator'):
        role.function_permission_keys = ['performance.frontend.data-view', 'performance.frontend.progress', 'performance.frontend.manage-evaluatees']
        role.is_active = True
        project = session.get(PerformanceProject, 1)
        project.settings = {'data_managers': ['PROJECT_ADMIN']}
        project.administrator_employee_nos = ['E8']
        if change == 'function':
            role.function_permission_keys = ['performance.frontend.data-view', 'performance.frontend.progress']
        if change == 'role': role.is_active = False
        if change == 'selection': project.settings = {'data_managers': []}
        if change == 'administrator': project.administrator_employee_nos = []
        session.commit()
        result = client.get(detail_path)
        if change == 'function':
            assert result.status_code == 200, result.text
            assert result.json()['member_actions'] == {'can_remove': False, 'task_map': []}
        else:
            assert result.status_code == 403, result.text
        assert client.delete(delete_path).status_code == 403
        assert session.get(PerformanceProjectMember, 2) is not None


@pytest.mark.parametrize('role_key', ['hrbp', None])
def test_member_delete_scope_rejects_outside_and_invisible_without_management_role_bypass(member_actions_api, role_key):
    from dataclasses import replace
    from app.performance.models import PerformanceHrbpPermission, PerformanceOtherPermissionSetting
    client, db, session, app, context = member_actions_api
    context = replace(context, management_role=role_key)
    app.dependency_overrides[get_performance_access_context] = lambda: context
    project = session.get(PerformanceProject, 1)
    project.settings = {'data_managers': ['HRBP']}
    session.commit()
    assert client.get('/api/v1/performance/projects/1/members/TARGET/detail').json()['member_actions']['can_remove'] is True
    assert client.delete('/api/v1/performance/projects/1/members/OUTSIDE').status_code == 403
    assert client.get('/api/v1/performance/projects/1/members/OUTSIDE/detail').status_code == 404
    permission = session.get(PerformanceHrbpPermission, 1)
    permission.invisible_people = ['TARGET']
    session.commit()
    assert client.delete('/api/v1/performance/projects/1/members/TARGET').status_code == 403
    permission.invisible_people = []
    session.add(PerformanceOtherPermissionSetting(id=1, hrbp_invisible_people=['TARGET']))
    session.commit()
    assert client.delete('/api/v1/performance/projects/1/members/TARGET').status_code == 403
    assert session.get(PerformanceProjectMember, 2) is not None
    assert session.get(PerformanceProjectMember, 3) is not None


def test_member_detail_task_map_uses_latest_tasks_and_independent_authorization_permission(member_actions_api, monkeypatch):
    from unittest.mock import AsyncMock
    client, db, session, app, context = member_actions_api
    session.add_all([
        PerformanceProjectNodeSnapshot(id=1, project_id=1, node_id='eval', name='上级评价', node_type='evaluation', node_order=1, config={'template': {'executor_role_code': 'assessment.line_manager'}}),
        PerformanceNodeTask(id=1, project_id=1, cycle_ref='C1', member_snapshot_id=1, node_snapshot_id=1, target_employee_no='TARGET', handler_ref='OWNER', task_kind='evaluation', phase_id=''),
        PerformanceNodeTask(id=2, project_id=1, cycle_ref='C1', member_snapshot_id=2, node_snapshot_id=1, target_employee_no='TARGET', handler_ref='OWNER', task_kind='evaluation', phase_id=''),
    ])
    session.commit()
    monkeypatch.setattr(projects, '_project_member_detail', AsyncMock(return_value={'root_review_id': 2}))
    path = '/api/v1/performance/projects/1/members/TARGET/detail'
    actions = client.get(path).json()['member_actions']
    assert actions['can_remove'] is True
    assert [option['task_id'] for option in actions['task_map']] == [2]
    assert actions['task_map'][0]['handler_ref'] == 'OWNER' and actions['task_map'][0]['can_authorize'] is True
    role = session.get(PerformanceRole, 16)
    role.function_permission_keys = ['performance.frontend.data-view', 'performance.frontend.manage-evaluatees']
    session.commit()
    assert client.get(path).json()['member_actions'] == {'can_remove': True, 'task_map': []}
    role.function_permission_keys = ['performance.frontend.data-view', projects.TASK_EVALUATION_AUTHORIZATION_KEY]
    session.commit()
    assert client.get(path).json()['member_actions']['can_remove'] is False
    assert len(client.get(path).json()['member_actions']['task_map']) == 1
    session.get(PerformanceNodeTask, 2).revoked_at = datetime.now(UTC)
    session.commit()
    assert client.get(path).json()['member_actions']['task_map'] == []
