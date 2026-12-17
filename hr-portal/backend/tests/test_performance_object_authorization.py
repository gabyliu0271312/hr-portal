from pathlib import Path

import pytest

from app.performance.authorization_service import (
    CYCLE_STATUS_ACTIVE,
    NODE_STATUS_OPEN,
    OBJECT_ACTION_PUBLISH,
    OBJECT_ACTION_WORK_SUMMARY_READ,
    OBJECT_ACTION_RESULT_READ,
    OBJECT_ACTION_TRANSFER_PUBLICATION,
    RECORD_STATUS_PUBLISHED,
    AuditEventInput,
    ObjectAuthorizationRequest,
    PerformanceAuditService,
    PerformanceObjectAuthorizationDenied,
    evaluate_object_authorization,
)
from app.performance.models import (
    DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_HRBP,
    DYNAMIC_IDENTITY_TYPE_REVIEWER_360,
    DYNAMIC_IDENTITY_TYPE_SELF,
    SYSTEM_ACCOUNT_TYPE_ADMIN,
)


class _AuditDb:
    def __init__(self):
        self.records = []

    def add(self, record):
        self.records.append(record)


def _request(action, *, actor_ref="400", record_status="READY_TO_PUBLISH"):
    return ObjectAuthorizationRequest(
        cycle_ref="PM-T04-TEST",
        employee_no="300",
        actor_type="EMPLOYEE",
        actor_ref=actor_ref,
        action=action,
        cycle_status=CYCLE_STATUS_ACTIVE,
        node_status=NODE_STATUS_OPEN,
        record_status=record_status,
    )


def test_hrbp_can_transfer_but_cannot_directly_publish():
    scopes = {DYNAMIC_IDENTITY_TYPE_HRBP: {"300"}}

    evaluate_object_authorization(
        _request(OBJECT_ACTION_TRANSFER_PUBLICATION),
        scopes,
        is_active_publication_recipient=False,
    )
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        evaluate_object_authorization(
            _request(OBJECT_ACTION_PUBLISH),
            scopes,
            is_active_publication_recipient=False,
        )


def test_transferred_recipient_can_publish_immediately():
    evaluate_object_authorization(
        _request(OBJECT_ACTION_PUBLISH, actor_ref="600"),
        {},
        is_active_publication_recipient=True,
    )


def test_published_result_cannot_be_published_again():
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        evaluate_object_authorization(
            _request(
                OBJECT_ACTION_PUBLISH,
                actor_ref="600",
                record_status=RECORD_STATUS_PUBLISHED,
            ),
            {},
            is_active_publication_recipient=True,
        )


def test_out_of_scope_read_is_rejected():
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        evaluate_object_authorization(
            _request(OBJECT_ACTION_WORK_SUMMARY_READ, actor_ref="999"),
            {DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER: {"301"}},
            is_active_publication_recipient=False,
        )


def test_result_read_rejects_360_reviewer_and_unpublished_employee():
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        evaluate_object_authorization(
            _request(OBJECT_ACTION_RESULT_READ, actor_ref="700"),
            {DYNAMIC_IDENTITY_TYPE_REVIEWER_360: {"300"}},
            is_active_publication_recipient=False,
        )
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        evaluate_object_authorization(
            _request(OBJECT_ACTION_RESULT_READ, actor_ref="300"),
            {DYNAMIC_IDENTITY_TYPE_SELF: {"300"}},
            is_active_publication_recipient=False,
        )
    evaluate_object_authorization(
        _request(
            OBJECT_ACTION_RESULT_READ,
            actor_ref="300",
            record_status=RECORD_STATUS_PUBLISHED,
        ),
        {DYNAMIC_IDENTITY_TYPE_SELF: {"300"}},
        is_active_publication_recipient=False,
    )


def test_audit_service_captures_reconstructable_before_and_after_states():
    db = _AuditDb()
    audit = PerformanceAuditService(db)

    record = audit.append_event(
        AuditEventInput(
            event_type="RESULT_PUBLICATION_TRANSFERRED",
            cycle_ref="PM-T04-TEST",
            employee_no="300",
            actor_type="EMPLOYEE",
            actor_ref="400",
            subject_type="EMPLOYEE",
            subject_ref="600",
            before_state={"effective_publisher": {"actor_ref": "200"}},
            after_state={
                "effective_publisher": {"actor_ref": "600"},
                "original_direct_supervisor_employee_no": "200",
                "reason": "原直属上级无法处理",
            },
        )
    )

    assert db.records == [record]
    assert record.before_state["effective_publisher"]["actor_ref"] == "200"
    assert record.after_state["effective_publisher"]["actor_ref"] == "600"
    assert record.after_state["original_direct_supervisor_employee_no"] == "200"


from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException, Request
from app.performance.auth_context import PerformanceAccessContext, PerformanceIdentityMappingNotFound, TrustedPerformanceActor
from app.performance.feature_authorization import PerformanceFeatureAuthorizationService
from app.performance.authorization_service import PerformanceObjectAuthorizationService
from app.performance.focus_group_members_router import (
    FocusGroupMembersPayload, append_focus_group_members, get_focus_group_members,
    remove_focus_group_member, update_focus_group_members,
)


class _FocusDb:
    def __init__(self):
        self.snapshot = SimpleNamespace(id=1, status="LOCKED")
        self.people = [self.person("actor", "管理员"), self.person("A", "甲"), self.person("B", "乙")]
        self.people[1].direct_supervisor_employee_no = "actor"
        self.roles = [SimpleNamespace(code=code, is_active=True, is_system=True, role_type=kind) for code, kind in (
            ("assessment.line_manager", "ASSESSMENT"), ("performance.hrbp", "MANAGEMENT"), ("performance.project_admin", "MANAGEMENT"),
        )]
        self.group = SimpleNamespace(id=8, name="重点人员", cycle_ref="C", tab="semester", scope_setting_mode=1,
            roles_of_managing_scope=["leader"], activity_ids=[], project_ref=None, employee_nos=["B", "A"])
        self.projects = []
        self.members = {3: {"A"}, 4: {"B"}}
        self.project_orgs = {"A": "New/Team", "B": "Org/Team"}
        self.permission = None
        self.events = []
        self.pending_events = []
        self.commits = 0
        self.member_locks = []

    @staticmethod
    def person(no, name):
        return SimpleNamespace(employee_no=no, display_name=name, department="Org", organization_ref="Org/Team",
            direct_supervisor_employee_no=None, hrbp_employee_no=None, department_2="一级", department_5="末级",
            job_family="序列", job_category="研发", position_level=None, hire_date=None)

    async def scalar(self, statement):
        text = str(statement)
        if "FROM performance_focus_groups" in text:
            params = statement.compile().params
            self.member_locks.append(("FOR UPDATE" in text, statement.get_execution_options().get("populate_existing")))
            return self.group if params.get("cycle_ref_1") == self.group.cycle_ref else None
        if "FROM performance_authorization_snapshots" in text:
            return self.snapshot
        if "FROM performance_hrbp_permissions" in text:
            return self.permission
        if "FROM performance_project_member_snapshots" in text:
            project_id = statement.compile().params["project_id_1"]
            return project_id if "max(" in text else SimpleNamespace(id=project_id)
        raise AssertionError(text)

    async def execute(self, statement):
        text = str(statement)
        if "FROM performance_focus_groups" in text:
            rows = [self.group] if self.group.scope_setting_mode == 1 else []
        elif "FROM performance_authorization_snapshot_people" in text:
            rows = self.people
        elif "FROM performance_roles" in text:
            rows = self.roles
        elif "FROM performance_hrbp_permissions" in text:
            params = statement.compile().params
            rows = [self.permission] if self.permission and params.get("cycle_ref_1") == "C" and params.get("hrbp_employee_no_1") == "actor" else []
        elif "FROM performance_project_members" in text and "FROM performance_projects" in text:
            params = statement.compile().params
            assert "ORDER BY performance_project_member_snapshots.snapshot_version DESC" in text
            assert "performance_project_member_snapshots.cycle_ref = performance_projects.cycle_ref" in text
            assert params["cycle_ref_1"] == "C"
            bound = set(params["project_ref_1"])
            rows = sorted({no for project in self.projects if str(project.id) in bound or project.project_ref in bound
                           for no in self.members.get(project.id, [])} & set(params["employee_no_1"]))
        elif "FROM performance_projects" in text:
            project_id = statement.compile().params.get("id_1")
            rows = [project for project in self.projects if project_id is None or project.id == project_id]
        elif "FROM performance_project_members" in text:
            rows = list(self.members[statement.compile().params["snapshot_id_1"]])
            if statement.column_descriptions[0]["name"] == "PerformanceProjectMember":
                rows = [SimpleNamespace(employee_no=no, organization_ref=self.project_orgs.get(no, "Org/Team")) for no in rows]
        elif "FROM performance_audit_events" in text:
            rows = self.events
        elif "FROM users" in text:
            params = statement.compile().params
            ids = []
            for value in params.values():
                if isinstance(value, list):
                    ids.extend(v for v in value if str(v).isdigit())
                elif str(value).isdigit():
                    ids.append(value)
            rows = [SimpleNamespace(id=int(value), display_name="管理员") for value in ids]
        else:
            raise AssertionError(text)
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    async def get(self, model, pk):
        from app.performance.models import PerformanceAuditEvent, PerformanceCycle
        if model is PerformanceAuditEvent:
            return next((event for event in self.events if event.id == pk), None)
        return SimpleNamespace(id=pk, cycle_ref="C" if pk == 1 else "OTHER") if model is PerformanceCycle else None

    def add(self, event):
        self.pending_events.append(event)

    async def flush(self):
        from datetime import UTC, datetime

        self.events.extend(self.pending_events)
        self.pending_events.clear()
        for index, event in enumerate(self.events, 1):
            if event.event_at is None:
                event.id = index
                event.event_at = datetime(2026, 8, 7, tzinfo=UTC)

    async def commit(self):
        await self.flush()
        self.commits += 1


@pytest.fixture
def focus_auth(monkeypatch):
    db = _FocusDb()
    context = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ())
    actor = AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "actor"))
    monkeypatch.setattr("app.performance.auth_context.resolve_trusted_performance_actor", AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "actor")))
    monkeypatch.setattr("app.performance.authorization_service.resolve_trusted_performance_actor", actor)
    monkeypatch.setattr("app.performance.hrbp_scope_service.global_hrbp_invisible_people", AsyncMock(return_value=set()))
    service = PerformanceObjectAuthorizationService(db)
    async def scopes(cycle_ref, *, actor_type, actor_ref, identity_type):
        assert cycle_ref == "C" and actor_type == "EMPLOYEE" and actor_ref == "actor"
        targets = {"DIRECT_MANAGER": [("EMPLOYEE", "A")], "HRBP": [("EMPLOYEE", "A")], "PROJECT_ADMIN": [("PROJECT", "P4")]}
        return [SimpleNamespace(target_type=kind, target_ref=ref) for kind, ref in targets.get(identity_type, [])]
    service.snapshot_service.resolve_scopes = scopes
    facade = PerformanceFeatureAuthorizationService(db, object_authorization=service)
    return db, context, actor, facade


class _NamedFocusDb(_FocusDb):
    def __init__(self):
        super().__init__()
        self.people.append(self.person("C", "丙"))
        self.people[2].organization_ref = "Admin/Team"
        self.project_orgs = {person.employee_no: person.organization_ref for person in self.people}
        self.permission = SimpleNamespace(hrbp_employee_no="actor", scope=["Org"], invisible_people=["actor"])
        for role in self.roles[1:]:
            role.function_permission_keys = ["performance.frontend.data-view"]
        self.projects = [
            SimpleNamespace(id=3, cycle_ref="C", project_ref="P3", status="STARTED", name="HR项目",
                            administrators=[], settings={"data_managers": ["HRBP"]}),
            SimpleNamespace(id=4, cycle_ref="C", project_ref="P4", status="STARTED", name="管理项目",
                            administrator_employee_nos=["actor"], administrators=["管理员"], settings={"data_managers": ["PROJECT_ADMIN"]}),
            SimpleNamespace(id=5, cycle_ref="C", project_ref="P5", status="STARTED", name="他人项目",
                            administrators=["其他人"], settings={"data_managers": ["PROJECT_ADMIN"]}),
            SimpleNamespace(id=6, cycle_ref="OTHER", project_ref="P6", status="STARTED", name="其他周期",
                            administrator_employee_nos=["actor"], administrators=["管理员"], settings={"data_managers": ["PROJECT_ADMIN"]}),
        ]
        self.members = {3: {"A"}, 4: {"B", "MISSING"}, 5: {"C"}, 6: {"A"}}
        self.group.roles_of_managing_scope = ["leader", "hrbp", "activity_manager"]
        self.group.employee_nos = ["B", "A", "C", "MISSING"]
        self.groups = {8: self.group}
        for group_id, group in {
            9: dict(tab="project", activity_ids=["3", "5", "6", "unknown"], project_ref="P4"),
            10: dict(employee_nos=[], roles_of_managing_scope=["hrbp"]),
            11: dict(scope_setting_mode=0),
            12: dict(scope_setting_mode=2),
            13: dict(roles_of_managing_scope=["leader"]),
            14: dict(tab="project", activity_ids=["5"], project_ref=None),
        }.items():
            self.groups[group_id] = SimpleNamespace(**{**vars(self.group), "id": group_id, **group})
        self.project_member_batches = 0

    async def get(self, model, pk):
        from app.performance.models import PerformanceFocusGroup, PerformanceProject

        if model is PerformanceProject:
            return next((project for project in self.projects if project.id == pk), None)
        if model is PerformanceFocusGroup:
            return self.groups.get(pk)
        return await super().get(model, pk)

    async def scalar(self, statement):
        text = str(statement)
        params = statement.compile().params
        if "FROM performance_roles" in text:
            return next((role for role in self.roles if role.code == params["code_1"] and role.is_active), None)
        if "FROM performance_focus_groups" in text:
            self.member_locks.append(("FOR UPDATE" in text, statement.get_execution_options().get("populate_existing")))
            group = self.groups.get(params["id_1"])
            return group if group and group.cycle_ref == params["cycle_ref_1"] else None
        if "FROM performance_authorization_snapshots" in text and "status_1" in params:
            return self.snapshot if self.snapshot and self.snapshot.status == params["status_1"] else None
        return await super().scalar(statement)

    async def execute(self, statement):
        text = str(statement)
        params = statement.compile().params
        if "JOIN performance_project_members" in text:
            self.project_member_batches += 1
            assert "ORDER BY performance_project_member_snapshots.snapshot_version DESC" in text
            assert params["cycle_ref_1"] == "C"
            rows = [(project_id, no) for project_id in params["id_1"] for no in self.members[project_id]]
        elif "FROM performance_focus_groups" in text:
            rows = [group for group in sorted(self.groups.values(), key=lambda group: -group.id)
                    if group.cycle_ref == params["cycle_ref_1"] and group.scope_setting_mode == params["scope_setting_mode_1"]]
        elif "FROM performance_projects" in text:
            rows = [project for project in self.projects if project.cycle_ref == params["cycle_ref_1"]
                    and project.status == params["status_1"] and project.id == params.get("id_1", project.id)]
        elif "FROM performance_project_members" in text and "project_id_1" in params:
            rows = [SimpleNamespace(employee_no=no, organization_ref=self.project_orgs[no])
                    for no in self.members[params["project_id_1"]] if no in self.project_orgs]
        else:
            return await super().execute(statement)
        return SimpleNamespace(all=lambda: rows, scalars=lambda: SimpleNamespace(all=lambda: rows))


@pytest.fixture
def named_focus_client(monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.db import get_session
    from app.performance import focus_group_members_router, focus_groups_router
    from app.performance.auth_context import get_performance_access_context, management_request_context

    db = _NamedFocusDb()
    context = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",))
    actor = AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "actor"))
    monkeypatch.setattr("app.performance.auth_context.resolve_trusted_performance_actor", AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "actor")))
    monkeypatch.setattr("app.performance.management_scope.resolve_trusted_performance_actor", actor)
    monkeypatch.setattr("app.performance.hrbp_scope_service.global_hrbp_invisible_people", AsyncMock(return_value=set()))
    app = FastAPI()
    app.include_router(focus_groups_router.router)
    app.include_router(focus_group_members_router.router)
    app.dependency_overrides[get_session] = lambda: db

    def request_context(request: Request):
        return management_request_context(request, context)

    app.dependency_overrides[get_performance_access_context] = request_context
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test"), db, actor


@pytest.mark.asyncio
async def test_named_focus_overview_switches_roles_and_respects_project_bindings(named_focus_client):
    client, db, actor = named_focus_client
    url = "/performance/cycles/1/focus-groups/overview"
    async with client:
        hrbp = await client.get(url, params={"management_role": "hrbp"})
        assert hrbp.status_code == 200, hrbp.text
        assert hrbp.json()["can_show"] is True
        assert [(g["id"], g["count"], g["activity_names"]) for g in hrbp.json()["groups"]] == [
            (10, 0, []), (9, 1, ["HR项目"]), (8, 2, []),
        ]
        assert db.project_member_batches == 1
        admin = await client.get(url, params={"management_role": "project_admin"})
        assert admin.status_code == 200, admin.text
        assert [(g["id"], g["count"], g["activity_names"]) for g in admin.json()["groups"]] == [
            (9, 1, ["管理项目"]), (8, 1, []),
        ]
        assert db.project_member_batches == 2
        hrbp_project = await client.get(url, params={"management_role": "hrbp", "project_id": 3})
        assert [(g["id"], g["count"]) for g in hrbp_project.json()["groups"]] == [(10, 0), (9, 1), (8, 1)]
        assert all(g["scope_setting_mode"] == 1 for g in hrbp_project.json()["groups"])
        db.projects[2].administrator_employee_nos = ["actor"]
        admin_project = await client.get(url, params={"management_role": "project_admin", "project_id": 4})
        assert [(g["id"], g["count"], g["activity_names"]) for g in admin_project.json()["groups"]] == [
            (9, 1, ["管理项目"]), (8, 1, []),
        ]
        db.projects[2].administrator_employee_nos = []
        db.members[4] = {"MISSING"}
        no_candidates = await client.get(url, params={"management_role": "project_admin", "project_id": 4})
        assert no_candidates.status_code == 200 and no_candidates.json() == {"can_show": False, "groups": []}
        db.members[4].add("B")
        for params, code in [
            ({}, 403), ({"management_role": "leader"}, 422),
            ({"management_role": "hrbp", "project_id": 0}, 422),
            ({"management_role": "project_admin", "project_id": 6}, 404),
            ({"management_role": "project_admin", "project_id": 5}, 403),
        ]:
            assert (await client.get(url, params=params)).status_code == code
        db.roles[2].function_permission_keys = []
        assert (await client.get(url, params={"management_role": "project_admin"})).status_code == 403
        db.roles[2].function_permission_keys = ["performance.frontend.data-view"]
        actor.return_value = TrustedPerformanceActor("PORTAL_USER", "9")
        assert (await client.get(url, params={"management_role": "project_admin"})).status_code == 403
        actor.return_value = TrustedPerformanceActor("EMPLOYEE", "actor")
        db.snapshot.status = "SYNCED"
        assert (await client.get(url, params={"management_role": "project_admin"})).status_code == 403
        db.snapshot.status = "LOCKED"
        db.groups = {g_id: db.groups[g_id] for g_id in (11, 12, 13, 14)}
        empty = await client.get(url, params={"management_role": "project_admin"})
        assert empty.status_code == 200 and empty.json() == {"can_show": False, "groups": []}


@pytest.mark.asyncio
async def test_named_focus_members_and_mutations_share_scope_and_do_not_bypass_for_admin(named_focus_client):
    client, db, _ = named_focus_client
    url = "/performance/cycles/1/focus-groups/8/members"
    hrbp = {"management_role": "hrbp", "project_id": 3}
    admin = {"management_role": "project_admin", "project_id": 4}
    candidates = url.replace("/members", "/member-candidates")
    async with client:
        assert (await client.get(url, params=hrbp)).json()["employee_nos"] == ["A"]
        assert (await client.get(url, params=admin)).json()["employee_nos"] == ["B"]
        assert (await client.get(url.replace("/8/", "/999/"), params=hrbp)).status_code == 404
        assert (await client.get(url.replace("/8/", "/13/"), params=hrbp)).status_code == 403
        assert (await client.get(url.replace("/8/", "/14/"), params=admin)).status_code == 403
        assert (await client.get(candidates, params={**hrbp, "keyword": "丙"})).json() == []
        assert (await client.post(url, params=hrbp, json={"employee_nos": ["B"]})).status_code == 403
        assert (await client.patch(url, params=hrbp, json={"employee_nos": ["A", "B"]})).status_code == 403
        assert (await client.delete(url, params={**hrbp, "employee_no": "B"})).status_code == 403
        assert (await client.patch(url.removesuffix("/members"), params=hrbp, json={"name": "绕过", "scope_setting_mode": 1})).status_code == 403
        for group_id in (11, 12):
            protected = url.replace("/8/", f"/{group_id}/")
            assert (await client.get(protected, params=hrbp)).status_code == 403
            assert (await client.post(protected, params=hrbp, json={"employee_nos": ["A"]})).status_code == 409
            assert (await client.patch(protected, params=hrbp, json={"employee_nos": []})).status_code == 403
            assert (await client.delete(protected, params={**hrbp, "employee_no": "A"})).status_code == 403
        assert db.commits == 0 and db.events == []
        patched = await client.patch(url, params=hrbp, json={"employee_nos": []})
        assert patched.status_code == 200 and patched.json()["employee_nos"] == []
        assert db.group.employee_nos == ["B", "C", "MISSING"]
        response = await client.get(candidates, params={**hrbp, "keyword": "甲"})
        assert response.status_code == 200 and [person["value"] for person in response.json()] == ["A"]
        added = await client.post(url, params=hrbp, json={"employee_nos": ["A"]})
        assert added.status_code == 200 and added.json()["employee_nos"] == ["A"]
        assert (await client.delete(url, params={**hrbp, "employee_no": "A"})).status_code == 204
        assert (await client.get(url, params=hrbp)).json()["employee_nos"] == []
        assert (await client.get(url)).json()["employee_nos"] == ["B", "C", "MISSING"]
        assert db.commits == len(db.events) == 3
        assert all((e.actor_type, e.actor_ref) == ("EMPLOYEE", "actor") for e in db.events)
        assert db.events[-1].after_state == {"employee_nos": ["B", "C", "MISSING"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [None, "DRAFT", "SYNCED"])
async def test_focus_facade_rejects_missing_or_unlocked_snapshot(focus_auth, status):
    db, context, _, facade = focus_auth
    db.snapshot = None if status is None else SimpleNamespace(id=1, status=status)
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)


@pytest.mark.asyncio
async def test_focus_direct_scope_and_disabled_directory(focus_auth):
    db, context, actor, facade = focus_auth
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert [person.employee_no for person in people] == ["A"]
    actor.assert_awaited_once_with(db, context, cycle_ref="C", require_employee_identity=True)
    db.roles[0].is_active = False
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.roles[0].is_active = True
    db.group.roles_of_managing_scope = ["assessment.line_manager", "administrator"]
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)


@pytest.mark.asyncio
async def test_focus_admin_with_cycles_manage_excludes_own_employee(focus_auth):
    db, _, actor, facade = focus_auth
    admin_context = PerformanceAccessContext(
        "PORTAL_USER", 9, "管理员", None, ("performance.app", "performance.admin"),
        (), ("performance.cycles.manage",),
    )
    _, people = await facade.resolve_focus_group_member_scope(admin_context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"A", "B"}
    actor.assert_not_awaited()
    db.group.tab = "project"
    _, people = await facade.resolve_focus_group_member_scope(admin_context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"A", "B"}
    # 无 cycles.manage 的 PORTAL_USER 仍走原员工门禁（不进入管理员分支）
    db.group.tab = "semester"
    actor.return_value = TrustedPerformanceActor("EMPLOYEE", "actor")
    _, people = await facade.resolve_focus_group_member_scope(focus_auth[1], cycle_ref="C", group=db.group)
    assert [person.employee_no for person in people] == ["A"]


@pytest.mark.asyncio
async def test_focus_rejects_forged_actor_and_cross_cycle(focus_auth):
    db, context, actor, facade = focus_auth
    actor.return_value = TrustedPerformanceActor("EMPLOYEE", "not-in-snapshot")
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="OTHER", group=db.group)
    actor.return_value = TrustedPerformanceActor("SYSTEM_ACCOUNT", "9")
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)


@pytest.mark.asyncio
async def test_focus_hrbp_grant_uses_cycle_only_and_honors_person_and_global_exclusions(focus_auth, monkeypatch):
    db, context, _, facade = focus_auth
    db.group.roles_of_managing_scope = ["hrbp"]
    db.people[1].hrbp_employee_no = "actor"
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.permission = SimpleNamespace(hrbp_employee_no="actor", scope=["Org"], invisible_people=["actor"])
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"A", "B"}
    db.group.tab = "project"
    db.group.project_ref = "P3"
    db.projects = [SimpleNamespace(id=3, project_ref="P3"), SimpleNamespace(id=4, project_ref="P4")]
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.permission.scope = ["New"]
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"A"}
    db.group.tab = "semester"
    db.permission.scope = ["Org"]
    db.permission.invisible_people = ["actor", "A"]
    monkeypatch.setattr("app.performance.hrbp_scope_service.global_hrbp_invisible_people", AsyncMock(return_value={"B"}))
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.permission = None
    monkeypatch.setattr("app.performance.hrbp_scope_service.global_hrbp_invisible_people", AsyncMock(return_value=set()))
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.permission = SimpleNamespace(hrbp_employee_no="actor", scope=["Org"], invisible_people=[])
    db.roles[1].is_active = False
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)


@pytest.mark.asyncio
async def test_focus_admin_employee_number_dynamic_assignment_and_project_binding(focus_auth):
    db, context, _, facade = focus_auth
    db.group.roles_of_managing_scope = ["activity_manager"]
    db.projects = [SimpleNamespace(id=3, project_ref="P3", administrator_employee_nos=["actor"], administrators=["管理员"]), SimpleNamespace(id=4, project_ref="P4", administrators=[])]
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"A", "B"}
    db.people.append(db.person("duplicate", "管理员"))
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"A", "B"}
    db.projects[0].administrator_employee_nos = []
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"B"}
    db.group.tab, db.group.activity_ids = "project", ["3"]
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.group.activity_ids = ["4"]
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert {person.employee_no for person in people} == {"B"}
    db.roles[2].is_active = False
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)


@pytest.mark.asyncio
async def test_focus_members_partial_replace_preserves_others_audits_and_rejects(focus_auth, monkeypatch):
    db, context, _, facade = focus_auth
    monkeypatch.setattr("app.performance.focus_group_members_router.PerformanceFeatureAuthorizationService", lambda db: facade)
    result = await get_focus_group_members(1, 8, context, db)
    assert result["employee_nos"] == ["A"]
    assert [person["value"] for person in result["people"]] == ["A"]
    assert result["total"] == 1
    with pytest.raises(HTTPException) as error:
        await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=["B"]), context, db)
    assert error.value.status_code == 403 and db.commits == 0
    assert db.group.employee_nos == ["B", "A"] and not db.events
    result = await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=[]), context, db)
    assert result["employee_nos"] == result["people"] == []
    assert db.group.employee_nos == ["B"]
    assert db.commits == 1 and db.events[0].before_state == {"employee_nos": ["B", "A"]}
    assert db.events[0].after_state == {"employee_nos": ["B"]}
    assert (await get_focus_group_members(1, 8, context, db))["employee_nos"] == []
    with pytest.raises(HTTPException) as error:
        await get_focus_group_members(2, 8, context, db)
    assert error.value.status_code == 404
    # 周期级规则组允许后台管理员手动移除，但禁止添加新成员
    db.group.scope_setting_mode = 0
    db.group.tab = "semester"
    admin_context = PerformanceAccessContext(
        "PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",),
    )
    assert (await get_focus_group_members(1, 8, admin_context, db))["employee_nos"] == ["B"]
    result = await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=[]), admin_context, db)
    assert result["employee_nos"] == [] and db.commits == 2
    db.group.employee_nos = ["B"]
    with pytest.raises(HTTPException) as error:
        await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=["A", "B"]), admin_context, db)
    assert error.value.status_code == 403 and db.commits == 2
    with pytest.raises(ValueError):
        FocusGroupMembersPayload(employee_nos=["A"], actor_ref="other")


@pytest.mark.asyncio
async def test_focus_members_keeps_group_nos_not_in_snapshot(focus_auth):
    db, _, actor, _ = focus_auth
    context = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",))
    db.group.employee_nos = ["B", "A", "ZZ"]
    result = await get_focus_group_members(1, 8, context, db)
    assert result["employee_nos"] == ["B", "A", "ZZ"]
    people_by_value = {person["value"]: person for person in result["people"]}
    assert list(people_by_value) == ["B", "A", "ZZ"]
    assert people_by_value["ZZ"]["display_name"] == "ZZ"
    assert people_by_value["ZZ"]["direct_supervisor_name"] is None
    assert people_by_value["ZZ"]["department_2"] is None
    assert people_by_value["ZZ"]["department"] is None
    assert people_by_value["ZZ"]["job_sequence"] is None
    assert people_by_value["A"]["display_name"] == "甲"
    # 规则组（scope_setting_mode=0，scope_mode='rule'）：详情页同样能查看成员（问题 1 生产数据形态）
    db.group.scope_setting_mode = 0
    db.group.scope_mode = "rule"
    db.snapshot = None
    result = await get_focus_group_members(1, 8, context, db)
    assert result["employee_nos"] == ["B", "A", "ZZ"]
    assert [person["value"] for person in result["people"]] == ["B", "A", "ZZ"]
    actor.assert_not_awaited()


@pytest.mark.asyncio
async def test_focus_http_contract_uses_real_facade_and_rejects_extra_actor(focus_auth, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    from app.performance.focus_group_members_router import router
    db, context, _, facade = focus_auth
    monkeypatch.setattr("app.performance.focus_group_members_router.PerformanceFeatureAuthorizationService", lambda db: facade)
    db.people[1].organization_ref = "Org / Actual Team / / "
    db.people[1].job_family = db.people[1].job_category = None
    db.people[2].organization_ref = None
    db.people[2].department_5 = None
    db.people[2].department_3 = "Fallback Team"
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_performance_access_context] = lambda: context
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        url = "/api/v1/performance/cycles/1/focus-groups/8/members"
        response = await client.get(url)
        assert response.status_code == 200 and response.json()["employee_nos"] == ["A"]
        response = await client.get(url, params={"current": 1, "size": 1})
        assert response.status_code == 200 and [person["value"] for person in response.json()["people"]] == ["A"]
        assert response.json()["total"] == 1
        response = await client.get(url, params={"current": 2, "size": 1})
        assert response.json()["people"] == [] and response.json()["employee_nos"] == ["A"]
        response = await client.get(url, params={"keyword": "甲"})
        assert response.status_code == 200 and [person["value"] for person in response.json()["people"]] == ["A"]
        assert response.json()["total"] == 1
        response = await client.get(url, params={"keyword": "actual team"})
        assert response.json()["total"] == 1
        person, = response.json()["people"]
        assert person["value"] == "A" and person["leaf_department"] == "Actual Team"
        assert person["job_family"] is person["job_category"] is person["job_sequence"] is None
        response = await client.get(url, params={"keyword": "Fallback Team"})
        assert response.json()["employee_nos"] == ["A"]
        assert response.json()["total"] == 0 and response.json()["people"] == []
        found = await client.get(url, params={"person_keyword": "a", "size": 1, "filters": '{"leaderIds":["actor"]}'})
        assert found.status_code == 200 and [person["value"] for person in found.json()["people"]] == ["A"]
        for search in ({"person_keyword": "Actual Team"}, {"person_keyword": "b"}, {"employee_no": "B"}):
            result = await client.get(url, params=search)
            assert result.status_code == 200 and result.json()["total"] == 0 and result.json()["people"] == []
        assert (await client.patch(url, json={"employee_nos": ["A"], "actor_ref": "other"})).status_code == 422
        assert (await client.patch(url, json={"employee_nos": ["unknown"]})).status_code == 403
        response = await client.patch(url, json={"employee_nos": []})
        assert response.status_code == 200 and response.json()["employee_nos"] == response.json()["people"] == []
        assert db.group.employee_nos == ["B"] and db.commits == 1
        assert (await client.get(url)).json()["employee_nos"] == []
        assert (await client.post(url, json={"employee_nos": ["A"], "actor_ref": "other"})).status_code == 422
        assert (await client.post(url, json={"employee_nos": ["A", "unknown"]})).status_code == 403
        assert db.group.employee_nos == ["B"] and len(db.events) == db.commits == 1
        response = await client.post(url, json={"employee_nos": [" A ", "A"]})
        assert response.status_code == 200
        data = response.json()
        assert data["added_count"] == 1 and data["employee_nos"] == ["A"]
        person, = data["people"]
        assert person["value"] == "A" and person["added_by"] == "管理员" and person["added_at"]
        event = db.events[-1]
        assert event.event_type == "PERFORMANCE_FOCUS_GROUP_MEMBERS_UPDATED"
        assert (event.actor_type, event.actor_ref) == ("EMPLOYEE", "actor")
        assert event.before_state == {"employee_nos": ["B"]}
        assert event.after_state == {"employee_nos": ["B", "A"]}
        assert db.member_locks[-1] == (True, True)
        for employee_nos in (["A", "A"], []):
            response = await client.post(url, json={"employee_nos": employee_nos})
            assert response.status_code == 200 and response.json() == {**data, "added_count": 0}
        assert len(db.events) == db.commits == 2
        response = await client.get(url)
        assert response.json()["people"][0]["added_at"] == person["added_at"]
        assert (await client.get(url.replace("cycles/1", "cycles/2"))).status_code == 404
        assert (await client.post(url.replace("cycles/1", "cycles/2"), json={"employee_nos": ["A"]})).status_code == 404
        db.roles[0].is_active = False
        assert (await client.get(url)).status_code == 403
        assert (await client.patch(url, json={"employee_nos": []})).status_code == 403
        assert (await client.post(url, json={"employee_nos": []})).status_code == 403
        assert len(db.events) == db.commits == 2


@pytest.mark.asyncio
async def test_focus_remove_only_target_preserves_new_members_and_scope(focus_auth, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    from app.performance.focus_group_members_router import router

    db, context, _, facade = focus_auth
    monkeypatch.setattr("app.performance.focus_group_members_router.PerformanceFeatureAuthorizationService", lambda _: facade)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_performance_access_context] = lambda: context

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        url = "/performance/cycles/1/focus-groups/8/members"
        assert (await client.get(url)).json()["employee_nos"] == ["A"]
        db.group.employee_nos.append("NEW")
        assert (await client.delete(url, params={"employee_no": "B"})).status_code == 403
        response = await client.delete(url, params={"employee_no": "A"})
        assert response.status_code == 204 and not response.content
        assert db.member_locks[-1] == (True, True)
        assert db.group.employee_nos == ["B", "NEW"]
        assert db.events[-1].before_state == {"employee_nos": ["B", "A", "NEW"]}
        assert db.events[-1].after_state == {"employee_nos": ["B", "NEW"]}
        assert (await client.delete(url, params={"employee_no": "A"})).status_code == 204
        assert len(db.events) == db.commits == 1


@pytest.mark.asyncio
async def test_focus_rule_semester_system_admin_retains_read_and_remove(focus_auth):
    from dataclasses import replace

    db, _, actor, _ = focus_auth
    actor.return_value = TrustedPerformanceActor("SYSTEM_ACCOUNT", "9")
    db.group.scope_setting_mode = 0
    db.group.employee_nos = ["A", "LEGACY"]
    db.snapshot = None
    admin = PerformanceAccessContext("SYSTEM_ACCOUNT", 9, "管理员", SYSTEM_ACCOUNT_TYPE_ADMIN, (), (), ("performance.cycles.manage",))

    for denied in (replace(admin, permission_codes=()), replace(admin, management_role="hrbp")):
        with pytest.raises(HTTPException) as error:
            await get_focus_group_members(1, 8, denied, db)
        assert error.value.status_code == 403
        with pytest.raises(HTTPException) as error:
            await remove_focus_group_member(1, 8, "LEGACY", denied, db)
        assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=["A", "NEW"]), admin, db)
    assert error.value.status_code == 403
    assert not db.events and db.commits == 0

    assert (await get_focus_group_members(1, 8, admin, db))["employee_nos"] == ["A", "LEGACY"]
    assert (await remove_focus_group_member(1, 8, "LEGACY", admin, db)).status_code == 204
    assert (db.events[0].actor_type, db.events[0].actor_ref) == ("SYSTEM_ACCOUNT", "9")
    assert (await get_focus_group_members(1, 8, admin, db))["employee_nos"] == ["A"]
    assert (await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=[]), admin, db))["employee_nos"] == []
    assert db.commits == 2

    db.group.tab = "project"
    db.group.employee_nos = ["LEGACY"]
    assert (await get_focus_group_members(1, 8, admin, db))["employee_nos"] == ["LEGACY"]
    with pytest.raises(HTTPException) as error:
        await remove_focus_group_member(1, 8, "LEGACY", admin, db)
    assert error.value.status_code == 403 and db.commits == 2
    db.group.tab, db.group.scope_setting_mode = "semester", 1
    db.snapshot = SimpleNamespace(id=1, status="LOCKED")
    assert (await get_focus_group_members(1, 8, admin, db))["employee_nos"] == ["LEGACY"]
    with pytest.raises(HTTPException) as error:
        await append_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=["A"]), admin, db)
    assert error.value.status_code == 403 and db.commits == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("tab", ["project", "semester"])
@pytest.mark.parametrize("role, allowed, denied, project_id", [("hrbp", "A", "B", 3), ("project_admin", "B", "A", 4)])
async def test_focus_named_view_uses_only_selected_role_and_project(named_focus_client, tab, role, allowed, denied, project_id):
    client, db, actor = named_focus_client
    db.group.tab = tab
    db.group.activity_ids = ["3", "4"]
    db.group.employee_nos = ["A", "LEGACY", "B"]
    db.people[1].organization_ref = "New/Team"
    db.project_orgs["A"] = "New/Team"
    db.permission = SimpleNamespace(hrbp_employee_no="actor", scope=["New"], invisible_people=[])
    async with client:
        url = "/performance/cycles/1/focus-groups/8/members"
        params = {"management_role": role}
        unscoped = await client.get(url)
        assert unscoped.json()["employee_nos"] == ["A", "LEGACY", "B"]
        for scope in (params, {**params, "project_id": project_id}):
            response = await client.get(url, params=scope)
            assert response.status_code == 200 and response.json()["employee_nos"] == [allowed]
        assert (await client.get(url, params={**params, "project_id": 7 - project_id})).status_code == 403
        assert (await client.get(url, params={**params, "cycle_id": 2})).status_code == 404
        for method in (client.post, client.patch):
            assert (await method(url, params=params, json={"employee_nos": [denied]})).status_code == 403
            assert (await method(url, params=params, json={"employee_nos": ["LEGACY"]})).status_code == 403
        assert (await client.delete(url, params={**params, "employee_no": denied})).status_code == 403
        assert not db.events and db.commits == 0
        assert (await client.post(url, params=params, json={"employee_nos": [allowed]})).json()["employee_nos"] == [allowed]
        assert (await client.patch(url, params=params, json={"employee_nos": []})).json()["employee_nos"] == []
        assert set(db.group.employee_nos) == {denied, "LEGACY"}
        assert (db.events[0].actor_type, db.events[0].actor_ref) == ("EMPLOYEE", "actor")

        actor.side_effect = PerformanceIdentityMappingNotFound("no trusted mapping")
        assert (await client.get(url, params=params)).status_code == 403
        assert db.commits == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [0, 2])
async def test_focus_append_denies_non_manual_modes_for_admin(focus_auth, mode):
    db, _, _, _ = focus_auth
    db.group.scope_setting_mode = mode
    admin = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",))
    with pytest.raises(HTTPException) as error:
        await append_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=["A"]), admin, db)
    assert error.value.status_code == 409
    assert db.group.employee_nos == ["B", "A"] and db.commits == 0 and not db.events


@pytest.mark.asyncio
async def test_focus_append_admin_candidates_are_bounded_by_associated_project_pool(focus_auth):
    db, _, _, _ = focus_auth
    db.group.tab = "project"
    db.group.project_ref = "P4"
    db.group.employee_nos = ["legacy"]
    db.projects = [SimpleNamespace(id=3, project_ref="P3"), SimpleNamespace(id=4, project_ref="P4")]
    db.people.append(db.person("C", "丙"))
    db.members[4].add("C")
    admin = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",))
    with pytest.raises(HTTPException) as error:
        await append_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=["B", "A"]), admin, db)
    assert error.value.status_code == 403
    assert db.group.employee_nos == ["legacy"] and db.commits == 0 and not db.events
    result = await append_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=["C", "B"]), admin, db)
    assert result["employee_nos"] == ["legacy", "C", "B"] and result["added_count"] == 2
    assert (db.events[0].actor_type, db.events[0].actor_ref) == ("PORTAL_USER", "9")


@pytest.mark.asyncio
async def test_project_focus_scope_preview_and_submit_share_eligible_members(focus_auth, monkeypatch):
    from datetime import UTC, datetime
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.db import get_session
    from app.performance import focus_group_members_router, focus_groups_router
    from app.performance.auth_context import get_performance_access_context

    db, _, _, _ = focus_auth
    db.group.tab = "project"
    db.group.project_ref = "P4"
    db.group.employee_nos = []
    db.projects = [SimpleNamespace(id=3, project_ref="P3"), SimpleNamespace(id=4, project_ref="P4")]
    admin = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",))
    body = {"scopes": [[{"key": "department", "condition": "eq", "value": ["Org"]}],
                      [{"key": "employee", "condition": "eq", "value": ["A"]}]], "member_group_id": 8}
    task_id = "test-task"
    job = SimpleNamespace(id=11, payload={
        **body, "task_id": task_id, "cycle_id": 1, "cycle_ref": "C",
        "owner": {"subject_type": "PORTAL_USER", "subject_id": "9"},
        "selected": ["A", "B"], "group_selected": [["A", "B"], ["A"]],
        "group_peoples": [[{"employee_no": "A", "display_name": "甲"}, {"employee_no": "B", "display_name": "乙"}],
                          [{"employee_no": "A", "display_name": "甲"}]],
    })
    avatars = AsyncMock(return_value={'B': {'avatar_url': '/avatar/b', 'avatar_fallback_text': '花'}})
    monkeypatch.setattr('app.people_avatar.load_avatar_fields', avatars)
    monkeypatch.setattr(focus_groups_router, "_find_resolve_job", AsyncMock(return_value=job))
    monkeypatch.setattr(focus_groups_router, "_find_resolve_run", AsyncMock(return_value=SimpleNamespace(status="success", started_at=datetime.now(UTC))))
    app = FastAPI()
    app.include_router(focus_groups_router.router)
    app.include_router(focus_group_members_router.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_performance_access_context] = lambda: admin

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        base = "/performance/cycles/1/focus-groups"
        scope_url = f"{base}/resolve-scope"
        response = await client.post(scope_url, params={"task_id": task_id}, json=body)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["scopes"][0]["selected"] == ["B"]
        assert data["scopes"][0]["selected_count"] == 1
        assert data["group_counts"] == [1, 0]
        assert [[person["employee_no"] for person in group] for group in data["group_peoples"]] == [["B"], []]
        assert data['group_peoples'][0][0]['avatar_url'] == '/avatar/b'
        assert data['group_peoples'][0][0]['avatar_fallback_text'] == '花'
        assert all('avatar_url' not in row and 'avatar_fallback_text' not in row for group in job.payload['group_peoples'] for row in group)
        res = await client.post(scope_url, params={"task_id": task_id}, json={**body, "member_group_id": 9})
        assert res.status_code == 409
        avatars.assert_awaited_once_with(db, employee_nos={'B'}, portal_user_ids=set())
        assert job.payload["selected"] == ["A", "B"]
        response = await client.post(f"{base}/8/members", json={"employee_nos": data["scopes"][0]["selected"]})
        assert response.status_code == 200 and response.json()["employee_nos"] == ["B"]
        db.group.scope_setting_mode = 0
        assert (await client.post(scope_url, json=body)).status_code == 409
        assert (await client.post(scope_url, params={"task_id": task_id}, json=body)).status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("activity_ids, project_ref", [(["4"], None), ([], "P4")])
async def test_focus_patch_limits_only_new_members_to_attached_project(focus_auth, activity_ids, project_ref):
    db, _, _, _ = focus_auth
    db.group.tab = "project"
    db.group.activity_ids = activity_ids
    db.group.project_ref = project_ref
    db.group.employee_nos = ["HISTORICAL", "B", "LEGACY"]
    db.projects = [SimpleNamespace(id=3, project_ref="P3"), SimpleNamespace(id=4, project_ref="P4")]
    db.people.extend([db.person("HISTORICAL", "历史成员"), db.person("C", "丙")])
    db.members[4].add("C")
    admin = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",))
    requested = ["HISTORICAL", "B", "LEGACY", "C"]

    with pytest.raises(HTTPException) as error:
        await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=[*requested, "A"]), admin, db)
    assert error.value.status_code == 403
    assert db.group.employee_nos == ["HISTORICAL", "B", "LEGACY"]
    assert db.commits == 0 and not db.events and not db.pending_events

    result = await update_focus_group_members(1, 8, FocusGroupMembersPayload(employee_nos=requested), admin, db)
    assert result["employee_nos"] == db.group.employee_nos == requested
    assert [person["value"] for person in result["people"]] == requested
    assert result["people"][2]["display_name"] == "LEGACY"
    assert (await get_focus_group_members(1, 8, admin, db))["employee_nos"] == requested
    assert db.events[0].after_state == {"employee_nos": requested}
    assert len(db.events) == db.commits == 1


@pytest.mark.asyncio
async def test_focus_project_tab_intersects_bound_members_but_semester_does_not(focus_auth):
    db, context, _, facade = focus_auth
    db.projects = [SimpleNamespace(id=4, project_ref="P4", administrators=[])]
    db.group.activity_ids = ["4"]
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert [person.employee_no for person in people] == ["A"]
    db.group.tab = "project"
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.members[4] = {"A", "B"}
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert [person.employee_no for person in people] == ["A"]


@pytest.mark.asyncio
async def test_focus_inner_leader_keeps_directs_inside_group_members(focus_auth):
    db, context, _, facade = focus_auth
    db.group.roles_of_managing_scope = ["leader", "inner_leader"]
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert [person.employee_no for person in people] == ["A"]
    db.group.employee_nos = ["B"]
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.group.employee_nos = ["B", "A"]


@pytest.mark.asyncio
async def test_focus_inner_leader_project_tab_uses_bound_project_members(focus_auth):
    db, context, _, facade = focus_auth
    db.group.roles_of_managing_scope = ["leader", "inner_leader"]
    db.projects = [SimpleNamespace(id=4, project_ref="P4", administrators=[])]
    db.group.activity_ids = ["4"]
    db.group.tab = "project"
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    db.members[4] = {"A"}
    _, people = await facade.resolve_focus_group_member_scope(context, cycle_ref="C", group=db.group)
    assert [person.employee_no for person in people] == ["A"]


def test_object_authorization_migration_has_immutable_audit_trigger():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0171_performance_object_authorization_audit.py"
    )
    migration = migration_path.read_text(encoding="utf-8")

    assert 'down_revision = "0170_performance_authorization_snapshots"' in migration
    assert '"performance_publication_transfers"' in migration
    assert '"performance_audit_events"' in migration
    assert "uq_performance_publication_transfer_active_target" in migration
    assert "performance_reject_audit_event_mutation" in migration
    assert "trg_performance_audit_events_immutable" in migration
    assert 'op.drop_table("performance_audit_events")' in migration


def _audit_event(event_id, cycle_ref, actor_ref, before, after, event_at):
    return SimpleNamespace(
        id=event_id, cycle_ref=cycle_ref, event_type="PERFORMANCE_FOCUS_GROUP_MEMBERS_UPDATED",
        actor_type="PORTAL_USER", actor_ref=actor_ref, subject_type="PERFORMANCE_FOCUS_GROUP",
        subject_ref="8", before_state={"employee_nos": before}, after_state={"employee_nos": after},
        event_at=event_at,
    )


@pytest.mark.asyncio
async def test_focus_change_log_diff_add_remove_and_added_by(focus_auth, monkeypatch):
    """变更记录：一次 updateMembers 事件 diff 成「新增」「移除」两条，操作条件仅移除显示姓名；
    添加人/时间 = 成员最近一次「新增」事件的操作人/时间。"""
    from datetime import UTC, datetime

    from app.performance.focus_group_members_router import (
        get_focus_group_change_log, get_focus_group_change_people, get_focus_group_members,
    )

    db, context, _, facade = focus_auth
    monkeypatch.setattr("app.performance.focus_group_members_router.PerformanceFeatureAuthorizationService", lambda db: facade)
    # hrbp + 组织范围覆盖：A/B 都在可维护范围内
    db.group.roles_of_managing_scope = ["hrbp"]
    db.permission = SimpleNamespace(hrbp_employee_no="actor", scope=["Org"], invisible_people=[])
    for person in db.people:
        person.department = "Org"
        person.department_2 = "一级"
        person.department_5 = "末级"
        person.job_family = "序列"
        person.job_category = "研发"
    db.group.employee_nos = ["A", "B"]
    # 最近事件：actor 加入 B（before=[A]，after=[A,B]）
    db.events = [
        _audit_event(3, "C", "9", ["A"], ["A", "B"], datetime(2026, 8, 4, 10, 54, tzinfo=UTC)),
        # 更早事件：同批加入 A + B（before=[], after=[A,B]）→ A 的 added_by 取这条
        _audit_event(1, "C", "9", [], ["A", "B"], datetime(2026, 8, 3, 9, 0, tzinfo=UTC)),
    ]

    log = await get_focus_group_change_log(1, 8, 1, 10, context, db)
    assert log["total"] == 2
    # 倒序：B 加入(事件3) → A/B 同批加入(事件1)
    assert [item["id"] for item in log["items"]] == ["3-add", "1-add"]
    assert log["items"][0]["change_type"] == "新增"
    assert log["items"][0]["condition"] == ""
    assert log["items"][0]["user_ids"] == ["B"]
    assert log["items"][0]["count"] == 1
    assert log["items"][0]["operator"] == "管理员"
    assert log["items"][0]["changed_at"].startswith("2026-08-04T10:54")

    # 移除：事件 diff 出移除记录，操作条件显示被移除成员姓名
    db.events = [
        _audit_event(5, "C", "9", ["A", "B", "C"], ["A", "B"], datetime(2026, 8, 5, 11, 0, tzinfo=UTC)),
    ]
    db.people.append(db.person("C", "丙"))
    log = await get_focus_group_change_log(1, 8, 1, 10, context, db)
    assert len(log["items"]) == 1
    assert log["items"][0]["change_type"] == "移除"
    assert log["items"][0]["condition"] == "丙"
    assert log["items"][0]["user_ids"] == ["C"]

    # 仅可见事件参与计数和分页。
    db.events = [_audit_event(6, "C", "9", [], ["A", "B"], datetime(2026, 8, 6, 12, 0, tzinfo=UTC))]
    log = await get_focus_group_change_log(1, 8, 2, 1, context, db)
    assert log == {"total": 1, "items": []}

    # 变更人员数展开：按 user_ids 回传快照画像（一级部门 department / 序列 job_sequence 复用上级评估逻辑）
    admin = PerformanceAccessContext("PORTAL_USER", 9, "管理员", None, ("performance.app",), (), ("performance.cycles.manage",))
    people = (await get_focus_group_change_people(1, 8, 6, "A,B,C", admin, db))["items"]
    assert [person["employee_no"] for person in people] == ["A", "B"]
    assert people[0]["display_name"] == "甲" and people[0]["department"] == "Org" and people[0]["job_sequence"] == "序列-研发"
    assert people[0]["leaf_department"] == "Team"
    db.people[2].organization_ref = " / "
    db.people[2].department_5 = "分组"
    fallback = await get_focus_group_change_people(1, 8, 6, "A,B", admin, db, keyword="分组")
    assert [person["employee_no"] for person in fallback["items"]] == ["B"]
    assert fallback["items"][0]["leaf_department"] == "分组"

    # 分页 / 搜索：按画像字段返回和过滤
    paged = await get_focus_group_change_people(1, 8, 6, "A,B", admin, db, current=1, size=1)
    assert paged["total"] == 2 and len(paged["items"]) == 1 and paged["items"][0]["employee_no"] == "A"
    assert paged["items"][0]["organization_ref"] is not None
    searched = await get_focus_group_change_people(1, 8, 6, "A,B", admin, db, keyword="乙")
    assert searched["total"] == 1 and searched["items"][0]["employee_no"] == "B"
    empty = await get_focus_group_change_people(1, 8, 6, "A,B", admin, db, keyword="不存在")
    assert empty["total"] == 0 and empty["items"] == []
    candidates = await get_focus_group_change_people(1, 8, 6, "A,B", admin, db, person_keyword="b", size=1)
    assert candidates["total"] == 1 and candidates["items"][0]["employee_no"] == "B"
    exact = await get_focus_group_change_people(1, 8, 6, "A,B", admin, db, employee_no="B")
    assert [person["employee_no"] for person in exact["items"]] == ["B"]
    db.people[2].organization_ref = "Org/Team"
    db.permission.invisible_people = ["B"]
    empty = await get_focus_group_change_people(1, 8, 6, "A,B", context, db, person_keyword="b")
    assert empty == {"total": 0, "items": []}
    visible = await get_focus_group_change_log(1, 8, 1, 10, context, db)
    assert visible["total"] == 1 and visible["items"][0]["user_ids"] == ["A"]
    assert visible["items"][0]["count"] == 1
    mixed = db.events[0]
    db.events = [_audit_event(7, "C", "9", ["A", "B"], ["A"], datetime.now(UTC))]
    assert await get_focus_group_change_log(1, 8, 1, 10, context, db) == {"total": 0, "items": []}
    db.events.append(mixed)
    first = await get_focus_group_change_log(1, 8, 1, 1, context, db)
    assert first == visible
    assert await get_focus_group_change_log(1, 8, 2, 1, context, db) == {"total": 1, "items": []}
    unrestricted = await get_focus_group_change_log(1, 8, 1, 10, admin, db)
    assert unrestricted['total'] == 2 and unrestricted['items'][0]['user_ids'] == ['B']
    with pytest.raises(HTTPException) as missing:
        await get_focus_group_change_people(1, 8, 999, "A,B", admin, db)
    assert missing.value.status_code == 404

    # 添加人/添加时间：A 取事件1，B 取事件3
    db.events = [
        _audit_event(3, "C", "9", ["A"], ["A", "B"], datetime(2026, 8, 4, 10, 54, tzinfo=UTC)),
        _audit_event(1, "C", "9", [], ["A", "B"], datetime(2026, 8, 3, 9, 0, tzinfo=UTC)),
    ]
    result = await get_focus_group_members(1, 8, admin, db)
    by_no = {person["value"]: person for person in result["people"]}
    assert by_no["B"]["added_by"] == "管理员" and by_no["B"]["added_at"].startswith("2026-08-04")
    assert by_no["A"]["added_at"].startswith("2026-08-03")
