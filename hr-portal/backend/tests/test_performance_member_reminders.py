from dataclasses import asdict, replace
from datetime import UTC, date, datetime, timedelta
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.integrations.feishu import notification_service
from app.integrations.feishu.models import FeishuNotificationLog
from app.performance import member_reminders as adapter
from app.performance import projects_router as shared
from app.performance.auth_context import PerformanceAccessContext, TrustedPerformanceActor
from app.performance.models import (
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceIdentityLink,
    PerformanceNodeTask,
    PerformanceNodeTaskAuthorization,
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    PerformanceProjectNodeSnapshot,
    PerformanceCycle,
    PerformanceDynamicIdentityAssignment,
    PerformanceHrbpPermission,
    PerformanceOtherPermissionSetting,
)
from app.users.models import User


def result(values):
    return SimpleNamespace(all=lambda: values, scalars=lambda: SimpleNamespace(all=lambda: values), scalar_one_or_none=lambda: values[0] if values else None)


def node(node_id=11, kind="work_summary", role=None):
    return PerformanceProjectNodeSnapshot(id=node_id, project_id=1, node_id=f"node-{node_id}",
        node_type=kind, name=f"环节{node_id}", node_order=node_id,
        config={"template": {"executor_role_code": role}} if role else {})


def task(task_id=1, node_id=11, kind="work_summary", handler="E1", **kwargs):
    values = dict(id=task_id, project_id=1, cycle_ref="cycle:1", member_snapshot_id=10,
        node_snapshot_id=node_id, target_employee_no="E1", handler_ref=handler,
        task_kind=kind, phase_id="", status="pending", revoked_at=None, submitted_at=None,
        available_at=None, due_at=None)
    values.update(kwargs)
    return PerformanceNodeTask(**values)


def delegation(task_id, recipient, kind="AUTHORIZE", read_only=False, **kwargs):
    values = dict(task_id=task_id, project_id=1, cycle_ref="cycle:1", status="ACTIVE",
        recipient_employee_no=recipient, authorization_type=kind, read_only=read_only,
        created_at=datetime.now(UTC))
    values.update(kwargs)
    return PerformanceNodeTaskAuthorization(**values)


class Db:
    def __init__(self):
        self.project = PerformanceProject(id=1, project_ref="p1", cycle_ref="cycle:1", name="项目", status="STARTED", settings={})
        self.snapshot = PerformanceProjectMemberSnapshot(id=10, project_id=1, cycle_ref="cycle:1", source_snapshot_id=100)
        self.member = PerformanceProjectMember(id=7, snapshot_id=10, employee_no="E1", display_name="冻结姓名",
            company_org="集团", department="研发", organization_ref="集团/研发", job_family="技术", job_category="研发",
            direct_supervisor_employee_no="M1", hire_date=date(2020, 1, 1), position_level="P5", employee_type="正式")
        self.nodes = {11: node(), 12: node(12, "evaluation", shared.ROLE_REVIEWER_360),
            13: node(13, "evaluation", shared.ROLE_LINE_MANAGER)}
        self.tasks = {1: task(), 2: task(2, 12, "evaluation", "R1"), 3: task(3, 13, "evaluation", "M1")}
        self.people = [PerformanceAuthorizationSnapshotPerson(snapshot_id=100, employee_no=no, display_name=f"姓名{no}", employment_status="在职") for no in ["E1", "R1", "M1", "A1", "T1"]]
        self.delegations = []
        self.logs = []
        self.events = []
        self.queries = []
        self.mapped = {person.employee_no for person in self.people}
        self.permission_setting = None
        self.user = User(id=8, is_active=True, feishu_user_id="fixture")
        self.cycle = SimpleNamespace(id=7, name="周期", start_at=datetime(2026, 1, 1, tzinfo=UTC), end_at=datetime(2026, 12, 31, tzinfo=UTC))
        self.commit = AsyncMock()
        self.flush = AsyncMock()

    async def get(self, model, key):
        if model is PerformanceProject:
            return self.project if key == self.project.id else None
        if model is PerformanceProjectMemberSnapshot:
            return self.snapshot if key == self.snapshot.id else None
        if model is PerformanceAuthorizationSnapshot:
            return SimpleNamespace(cycle_ref=self.snapshot.cycle_ref)
        if model is PerformanceProjectNodeSnapshot:
            return self.nodes.get(key)
        if model is PerformanceOtherPermissionSetting:
            return self.permission_setting
        if model is PerformanceNodeTask:
            return self.tasks.get(key)
        return None

    def get_bind(self):
        return SimpleNamespace(dialect=SimpleNamespace(name='sqlite'))

    async def scalar(self, statement):
        entity = statement.column_descriptions[0]["entity"]
        if entity is FeishuNotificationLog:
            return (await self.execute(statement)).scalar_one_or_none()
        if entity is PerformanceCycle:
            return self.cycle
        if entity is User:
            return self.user
        if entity is PerformanceProjectMember:
            values = statement.compile().params
            return self.member if self.member.employee_no in values.values() and self.snapshot.id in values.values() else None
        return self.snapshot.id

    async def execute(self, statement):
        self.queries.append(statement)
        entity = statement.column_descriptions[0]["entity"]
        values = statement.compile().params
        if entity is PerformanceNodeTask:
            return result([(item, self.nodes[item.node_snapshot_id]) for item in self.tasks.values()])
        if entity is PerformanceAuthorizationSnapshot:
            return result([SimpleNamespace(id=100, cycle_ref=self.snapshot.cycle_ref, status="LOCKED")])
        if entity in (PerformanceDynamicIdentityAssignment, PerformanceHrbpPermission):
            return result([])
        if entity is PerformanceAuthorizationSnapshotPerson:
            return result(self.people)
        if entity is PerformanceIdentityLink:
            return result(list(self.mapped))
        if entity is PerformanceNodeTaskAuthorization:
            task_ids = next((value for key, value in values.items() if key.startswith("task_id")), [])
            if not isinstance(task_ids, list):
                task_ids = [task_ids]
            return result([item for item in self.delegations if item.task_id in task_ids
                and item.status == "ACTIVE" and item.project_id == self.project.id and item.cycle_ref == self.project.cycle_ref])
        if entity is FeishuNotificationLog:
            ids = values["biz_id_1"]
            cutoff = values["created_at_1"]
            return result([log.biz_id for log in self.logs if log.biz_type == values["biz_type_1"]
                and log.biz_id in ids and not log.is_test and log.status == "success" and log.created_at >= cutoff])
        raise AssertionError(str(statement))

    def add(self, value):
        self.events.append(value)


@pytest.fixture
def environment(monkeypatch):
    db = Db()
    context = PerformanceAccessContext(subject_type="PORTAL_USER", subject_id=8, display_name="操作者",
        account_type=None, portal_entry_permissions=(), role_grants=(), permission_codes=(), effective_employee_no="M1")
    monkeypatch.setattr(shared, "resolve_trusted_performance_actor", AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "M1")))
    monkeypatch.setattr(shared, "_can_manage_project_like_overview", AsyncMock(return_value=True))
    monkeypatch.setattr(shared, "_project_data_scope", AsyncMock(return_value=None))
    monkeypatch.setattr(shared, "load_subject_visibility_rules", AsyncMock(return_value={"leader": ["department"], "other": ["department"]}))
    monkeypatch.setattr(shared, "resolve_subject_visibility_role", AsyncMock(return_value="leader"))
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value="normal"))
    sender = AsyncMock(return_value=(True, None))
    sender.real_sender = shared._send_performance_task_reminder
    monkeypatch.setattr(shared, "_send_performance_task_reminder", sender)
    return db, context, sender


async def listing(db, context, **kwargs):
    return await adapter.project_member_reminder_tasks(1, "E1", context=context, db=db,
        source_task_id=kwargs.get("source_task_id"), node_id=kwargs.get("node_id"), task_id=kwargs.get("task_id"),
        target_kind=kwargs.get("target_kind"))


async def sending(db, context, task_ids=None, **kwargs):
    return await adapter.project_member_remind_batch(1, "E1", adapter.MemberReminderBatchPayload(
        task_ids=[1, 2] if task_ids is None else task_ids, **kwargs), context, db)


@pytest.fixture
def reconsideration_manager(environment, monkeypatch):
    db, context, sender = environment
    db.info = {}
    db.nodes[14] = node(14, "result_reconsideration")
    db.tasks[4] = task(4, 14, "result_reconsideration", "R1")
    db.permission_setting = SimpleNamespace(manager_reminder_enabled=True, manager_reminder_node_types=["result_reconsideration"])
    for person in db.people:
        if person.employee_no == "E1":
            person.direct_supervisor_employee_no = "R1"
        if person.employee_no == "R1":
            person.direct_supervisor_employee_no = "A1"
        if person.employee_no == "A1":
            person.direct_supervisor_employee_no = "M1"
    monkeypatch.setattr(shared, "_can_manage_project_like_overview", AsyncMock(return_value=False))
    monkeypatch.setattr(shared, "_member_manager_task_for_actor", AsyncMock(return_value=None))
    monkeypatch.setattr(shared, "_completion_reconsideration_valid", AsyncMock(return_value=True))
    return db, context, sender


@pytest.mark.asyncio
@pytest.mark.parametrize("preload", [False, True])
async def test_reconsideration_handler_supervisor_without_evaluation_task_can_preview_and_send(reconsideration_manager, preload):
    db, context, sender = reconsideration_manager
    if preload:
        await adapter.preload_member_reminders(db.project, [db.member], context, db)
    assert await adapter.can_remind_member(db.project, "E1", context, db, node_id="node-14", task_id=4)
    preview = await shared.project_member_reminder_preview(1, "E1", "node-14", 4, context, db)
    assert preview["reminder_target"] == "姓名R1"
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()
    response = await sending(db, context, [1, 4])
    assert response["accepted_task_ids"] == [4]
    assert response["skipped_task_ids"] == [1]
    assert sender.await_args.args[0].handler_ref == "R1"


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["disabled", "excluded", "empty", "unrelated_chain", "no_result_read", "readonly_transfer", "transfer_old_chain", "invalid_appeal", "invalid_source"])
async def test_reconsideration_manager_policy_rejects_display_preview_and_send(reconsideration_manager, reason, monkeypatch):
    db, context, sender = reconsideration_manager
    if reason == "disabled":
        db.permission_setting.manager_reminder_enabled = False
    elif reason == "excluded":
        db.permission_setting.manager_reminder_node_types = ["evaluation"]
    elif reason == "empty":
        db.permission_setting.manager_reminder_node_types = []
    elif reason == "unrelated_chain":
        next(p for p in db.people if p.employee_no == "R1").direct_supervisor_employee_no = None
    elif reason == "no_result_read":
        next(p for p in db.people if p.employee_no == "E1").direct_supervisor_employee_no = None
        db.member.direct_supervisor_employee_no = None
    elif reason in {"readonly_transfer", "transfer_old_chain"}:
        db.delegations = [delegation(4, "T1", "TRANSFER", reason == "readonly_transfer")]
    elif reason == "invalid_appeal":
        shared._completion_reconsideration_valid.return_value = False
    kwargs = {"source_task_id": 999} if reason == "invalid_source" else {}
    assert not await adapter.can_remind_member(db.project, "E1", context, db, node_id="node-14", task_id=4, **kwargs)
    with pytest.raises(HTTPException):
        await shared.project_member_reminder_preview(1, "E1", "node-14", 4, context, db, **kwargs)
    try:
        response = await sending(db, context, [4], **kwargs)
        assert response["accepted_task_ids"] == []
    except HTTPException as exc:
        assert exc.status_code in {403, 404}
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_reconsideration_detail_uses_real_reminder_policy_and_updated_configuration(reconsideration_manager, monkeypatch):
    from app.performance import reconsideration_service, reconsideration_result_service
    from app.performance.models import PerformanceAuditEvent

    db, context, sender = reconsideration_manager
    appeal = SimpleNamespace(id=1, reason="申请核对", closed_at=None, closed_by_ref=None, result_snapshot={})
    monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", AsyncMock(return_value=appeal))
    monkeypatch.setattr(reconsideration_result_service, "task_result", lambda _appeal: ([], {}))
    monkeypatch.setattr(reconsideration_result_service, "submitted_answers", lambda _snapshot, _answers: {})
    monkeypatch.setattr(shared, "_member_task_options", AsyncMock(return_value=[SimpleNamespace(task_id=4, role_key="HRBP", role_label="HRBP")]))
    monkeypatch.setattr(shared, "_delegation_snapshot_people", AsyncMock(return_value={p.employee_no: p for p in db.people}))
    execute = db.execute
    async def detail_execute(statement):
        if statement.column_descriptions[0]["entity"] is PerformanceAuditEvent:
            return result([])
        return await execute(statement)
    db.execute = detail_execute
    actor = TrustedPerformanceActor("EMPLOYEE", "M1")
    detail, _ = await shared._reconsideration_detail(db.project, db.member, db.nodes[14], [db.tasks[4]], context, actor, db)
    assert detail["handlers"][0]["can_remind"] is True
    assert detail["can_edit"] is False
    db.permission_setting.manager_reminder_node_types = []
    db.info.clear()
    detail, _ = await shared._reconsideration_detail(db.project, db.member, db.nodes[14], [db.tasks[4]], context, actor, db)
    assert detail["handlers"][0]["can_remind"] is False
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_reconsideration_permission_is_rechecked_after_detail_load(reconsideration_manager):
    db, context, sender = reconsideration_manager
    assert await adapter.can_remind_member(db.project, "E1", context, db, task_id=4)
    db.permission_setting.manager_reminder_enabled = False
    response = await sending(db, context, [4])
    assert response["accepted_task_ids"] == []
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_settings_patch_drives_member_listing_preview_and_old_single_send(reconsideration_manager, monkeypatch):
    from app.performance import other_permission_settings_router as settings_api
    from app.performance.auth_context import get_performance_access_context
    from app.core.db import get_session
    from httpx import ASGITransport, AsyncClient

    db, context, sender = reconsideration_manager
    db.permission_setting = PerformanceOtherPermissionSetting(id=1, hrbp_invisible_scope_enabled=False,
        hrbp_invisible_people=[], hrbp_invisible_rules=[], hrbp_permissions=[],
        manager_reminder_enabled=True, manager_reminder_node_types=["evaluation"])
    admin = PerformanceAccessContext(subject_type="SYSTEM_ACCOUNT", subject_id=1, display_name="配置管理员",
        account_type=None, portal_entry_permissions=(), role_grants=(), permission_codes=("performance.configuration.manage",))
    monkeypatch.setattr(settings_api, "_load_options", AsyncMock(return_value=([], [])))
    monkeypatch.setattr(settings_api, "resolve_trusted_performance_actor", AsyncMock(return_value=TrustedPerformanceActor("SYSTEM_ACCOUNT", "1")))
    db.refresh = AsyncMock()
    app = FastAPI()
    app.include_router(settings_api.router)
    app.include_router(adapter.router)
    app.include_router(shared.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_performance_access_context] = lambda: admin
    path = "/performance/permission-settings/other"
    target = "/projects/1/members/E1"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        saved = await client.patch(path, json={"manager_reminder_node_types": ["evaluation", "result_reconsideration"]})
        assert saved.status_code == 200
        assert (await client.get(path)).json()["manager_reminder_node_types"] == ["evaluation", "result_reconsideration"]
        app.dependency_overrides[get_performance_access_context] = lambda: context
        response = await client.get(target + "/reminder-tasks", params={"node_id": "node-14", "task_id": 4})
        assert response.status_code == 200 and response.json()["can_remind"]
        preview = await client.get("/performance" + target + "/reminder-preview", params={"node_id": "node-14", "task_id": 4})
        assert preview.status_code == 200
        response = await client.post("/performance" + target + "/remind", json={"node_id": "node-14", "task_id": 4})
        assert response.status_code == 200 and response.json()["accepted_task_ids"] == [4]
        sender.reset_mock()
        app.dependency_overrides[get_performance_access_context] = lambda: admin
        assert (await client.patch(path, json={"manager_reminder_enabled": False})).status_code == 200
        app.dependency_overrides[get_performance_access_context] = lambda: context
        db.info.clear()
        assert not await adapter.can_remind_member(db.project, "E1", context, db, task_id=4)
        assert (await client.get("/performance" + target + "/reminder-preview", params={"node_id": "node-14", "task_id": 4})).status_code == 404
        assert (await client.post("/performance" + target + "/remind", json={"node_id": "node-14", "task_id": 4})).status_code == 422
        sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_reminder_checks_share_snapshot_queries_and_revalidate_tasks(environment):
    db, context, _sender = environment
    db.info = {}
    assert await adapter.can_remind_member(db.project, "E1", context, db)
    assert await adapter.can_remind_member(db.project, "E1", context, db)
    entities = [query.column_descriptions[0]["entity"] for query in db.queries]
    assert entities.count(PerformanceAuthorizationSnapshotPerson) == 1
    assert entities.count(PerformanceIdentityLink) == 1
    shared._can_manage_project_like_overview.assert_awaited_once()
    shared._project_data_scope.assert_awaited_once()
    for item in db.tasks.values():
        item.status = "completed"
    assert not await adapter.can_remind_member(db.project, "E1", context, db)
    db.info.clear()
    assert not await adapter.can_remind_member(db.project, "E1", context, db)
    entities = [query.column_descriptions[0]["entity"] for query in db.queries]
    assert entities.count(PerformanceAuthorizationSnapshotPerson) == 2
    assert entities.count(PerformanceIdentityLink) == 2


@pytest.mark.asyncio
async def test_preloaded_reminder_checks_batch_queries_and_sending_revalidates(environment):
    db, context, sender = environment
    db.info = {}
    await adapter.preload_member_reminders(db.project, [db.member], context, db)
    assert await adapter.can_remind_member(db.project, "E1", context, db)
    first_count = len(db.queries)
    assert await adapter.can_remind_member(db.project, "E1", context, db)
    assert len(db.queries) == first_count
    entities = [query.column_descriptions[0]["entity"] for query in db.queries]
    assert entities.count(PerformanceNodeTask) == 1
    assert entities.count(PerformanceNodeTaskAuthorization) == 1
    db.delegations = [delegation(1, "UNKNOWN", "TRANSFER")]
    response = await sending(db, context, [1])
    assert response["accepted_task_ids"] == []
    sender.assert_not_awaited()
    assert len(db.queries) > first_count


@pytest.mark.asyncio
@pytest.mark.parametrize("reuse_grants", [False, True])
async def test_preload_reuses_read_context_without_duplicate_task_actor_or_snapshot_queries(environment, reuse_grants):
    db, context, sender = environment
    db.info = {}
    db.get = AsyncMock(wraps=db.get)
    db.scalar = AsyncMock(wraps=db.scalar)
    actor = TrustedPerformanceActor("EMPLOYEE", "M1")
    kwargs = dict(tasks=list(reversed(db.tasks.values())), nodes=list(db.nodes.values()), actor=actor)
    if reuse_grants:
        kwargs["active_by_task"] = {1: [delegation(1, "A1")]}
    await adapter.preload_member_reminders(db.project, [db.member], context, db, **kwargs)
    preloaded = next(iter(db.info["performance_member_reminder_preload"].values()))
    assert [item.id for item, _ in preloaded["rows"][(10, "E1")]] == [1, 2, 3]
    assert preloaded["actor"] is actor
    assert preloaded["grants"].get(1, []) == (kwargs["active_by_task"][1] if reuse_grants else [])
    assert await adapter.can_remind_member(db.project, "E1", context, db)
    await adapter.preload_member_reminders(db.project, [db.member], context, db, **kwargs)
    entities = [query.column_descriptions[0]["entity"] for query in db.queries]
    assert entities.count(PerformanceNodeTask) == 0
    assert entities.count(PerformanceNodeTaskAuthorization) == (0 if reuse_grants else 2)
    shared.resolve_trusted_performance_actor.assert_not_awaited()
    assert db.get.await_args_list.count(((PerformanceProjectMemberSnapshot, 10), {})) == 1
    assert db.get.await_args_list.count(((PerformanceAuthorizationSnapshot, 100), {})) == 1
    assert db.scalar.await_count == 2
    db.info.clear()
    await adapter.preload_member_reminders(db.project, [db.member], context, db, **kwargs)
    assert db.get.await_args_list.count(((PerformanceProjectMemberSnapshot, 10), {})) == 2
    assert db.get.await_args_list.count(((PerformanceAuthorizationSnapshot, 100), {})) == 2
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("project_id", 2), ("cycle_ref", "cycle:2"),
    ("member_snapshot_id", 99), ("target_employee_no", "OTHER"),
    ("revoked_at", datetime.now(UTC)), ("node_snapshot_id", 99), ("node_project", 2)])
async def test_supplied_reminder_context_filters_untrusted_tasks_and_nodes(environment, field, value):
    db, context, sender = environment
    db.info = {}
    if field == "node_project":
        db.nodes[11].project_id = value
    else:
        setattr(db.tasks[1], field, value)
    await adapter.preload_member_reminders(db.project, [db.member], context, db,
        tasks=list(db.tasks.values()), nodes=list(db.nodes.values()), active_by_task={},
        actor=TrustedPerformanceActor("EMPLOYEE", "M1"))
    preloaded = next(iter(db.info["performance_member_reminder_preload"].values()))
    assert 1 not in preloaded["tasks"]
    assert not await adapter.can_remind_member(db.project, "E1", context, db, task_id=1)
    assert await adapter.can_remind_member(db.project, "E1", context, db, task_id=2)
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_supplied_context_keeps_snapshot_employee_pairs_and_authorizations_isolated(environment):
    db, context, _sender = environment
    db.info = {}
    other_member = PerformanceProjectMember(id=8, snapshot_id=9, employee_no="E2")
    tasks = [db.tasks[1], task(4, target_employee_no="E2"), task(5, member_snapshot_id=9)]
    valid = delegation(1, "A1")
    grants = {1: [valid, delegation(1, "T1", project_id=2), delegation(1, "T1", cycle_ref="cycle:2"),
        delegation(1, "T1", status="REVOKED"), delegation(2, "T1")], 2: [delegation(1, "T1")]}
    await adapter.preload_member_reminders(db.project, [db.member, other_member], context, db,
        tasks=tasks, nodes=list(db.nodes.values()), active_by_task=grants,
        actor=TrustedPerformanceActor("EMPLOYEE", "M1"))
    preloaded = next(iter(db.info["performance_member_reminder_preload"].values()))
    assert set(preloaded["tasks"]) == {1}
    assert preloaded["rows"][(9, "E2")] == []
    assert preloaded["grants"] == {1: [valid]}


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["snapshot_project", "snapshot_cycle", "source_missing", "source_cycle", "latest_changed"])
async def test_supplied_context_preserves_snapshot_source_and_latest_checks(environment, reason):
    db, context, _sender = environment
    db.info = {}
    if reason == "snapshot_project":
        db.snapshot.project_id = 2
    elif reason == "snapshot_cycle":
        db.snapshot.cycle_ref = "cycle:2"
    elif reason in {"source_missing", "source_cycle"}:
        get = db.get
        async def get_snapshot(model, key):
            if model is PerformanceAuthorizationSnapshot:
                return None if reason == "source_missing" else SimpleNamespace(cycle_ref="cycle:2")
            return await get(model, key)
        db.get = get_snapshot
    else:
        db.scalar = AsyncMock(return_value=99)
    await adapter.preload_member_reminders(db.project, [db.member], context, db,
        tasks=list(db.tasks.values()), nodes=list(db.nodes.values()), active_by_task={},
        actor=TrustedPerformanceActor("EMPLOYEE", "M1"))
    assert not await adapter.can_remind_member(db.project, "E1", context, db)
    if reason == "latest_changed":
        assert await adapter.can_remind_member(db.project, "E1", context, db, source_task_id=3)
    else:
        assert not await adapter.can_remind_member(db.project, "E1", context, db, source_task_id=3)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["management", "actor", "grant", "handler", "setting"])
async def test_sending_rechecks_permissions_and_delivery_after_supplied_context_preload(environment, monkeypatch, reason):
    db, context, sender = environment
    db.info = {}
    await adapter.preload_member_reminders(db.project, [db.member], context, db,
        tasks=list(db.tasks.values()), nodes=list(db.nodes.values()), active_by_task={},
        actor=TrustedPerformanceActor("EMPLOYEE", "M1"))
    source_task_id = 3 if reason == "setting" else None
    assert await adapter.can_remind_member(db.project, "E1", context, db, source_task_id=source_task_id)
    if reason == "management":
        shared._can_manage_project_like_overview.return_value = False
        shared._project_data_scope.return_value = set()
        monkeypatch.setattr(shared, "_member_manager_task_for_actor", AsyncMock(return_value=None))
    elif reason == "actor":
        shared.resolve_trusted_performance_actor.return_value = TrustedPerformanceActor("EMPLOYEE", "E1")
    elif reason == "grant":
        db.delegations = [delegation(1, "UNKNOWN", "TRANSFER")]
    elif reason == "handler":
        db.mapped.remove("E1")
    else:
        db.permission_setting = SimpleNamespace(manager_reminder_enabled=False, manager_reminder_node_types=[])
    try:
        response = await sending(db, context, [1], **({"source_task_id": source_task_id} if source_task_id else {}))
        assert response["accepted_task_ids"] == []
    except HTTPException as exc:
        assert reason == "management" and exc.status_code == 403
    sender.assert_not_awaited()
    shared.resolve_trusted_performance_actor.assert_awaited()


@pytest.mark.asyncio
async def test_all_member_task_types_are_listed_and_sent_without_self_or_profile_leaks(environment):
    db, context, sender = environment
    response = await listing(db, context)
    assert response["total"] == 2 and response["can_remind"] is True
    assert {item["task_kind"] for item in response["items"]} == {"work_summary", "evaluation"}
    assert {item["reminder_target"] for item in response["items"]} == {"姓名E1", "360°评估人"}
    assert all(item["display_name"] == "冻结姓名" and item["department"] == "研发" for item in response["items"])
    assert all(item["position_level"] is None and item["hire_date"] is None and item["can_authorize"] is False for item in response["items"])
    response = await sending(db, context, [1, 2, 3, 1])
    assert response["accepted_task_ids"] == [1, 2] and response["skipped_task_ids"] == [3]
    assert response["delivery_status"] == "partial_success"
    assert [call.args[0].handler_ref for call in sender.await_args_list] == ["E1", "R1"]
    assert all(call.args[0].member_snapshot_id == 10 for call in sender.await_args_list)
    assert [event.after_state["delivery_status"] for event in db.events] == ["sent", "sent"]


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("target_employee_no", "OTHER"), ("project_id", 2),
    ("member_snapshot_id", 9), ("cycle_ref", "cycle:2"), ("revoked_at", datetime.now(UTC)),
    ("status", "completed"), ("submitted_at", datetime.now(UTC)), ("available_at", datetime.now(UTC) + timedelta(days=1))])
async def test_invalid_tasks_are_never_sent(environment, field, value):
    db, context, sender = environment
    setattr(db.tasks[1], field, value)
    response = await sending(db, context, [1, 99])
    assert response["accepted_task_ids"] == [] and response["skipped_task_ids"] == [1, 99]
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_concrete_task_and_node_filters_cannot_cross_snapshot(environment):
    db, context, sender = environment
    assert [item["task_id"] for item in (await listing(db, context, node_id="node-12"))["items"]] == [2]
    assert [item["task_id"] for item in (await listing(db, context, task_id=1))["items"]] == [1]
    response = await sending(db, context, [1, 2], node_id="node-12")
    assert response["accepted_task_ids"] == [2] and response["skipped_task_ids"] == [1]
    db.tasks[1].member_snapshot_id = 9
    with pytest.raises(HTTPException) as exc:
        await listing(db, context, task_id=1)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,read_only,allowed", [("AUTHORIZE", False, True), ("TRANSFER", False, True),
    ("AUTHORIZE", True, False), ("TRANSFER", True, False)])
async def test_manager_handler_access_revalidates_write_authorization(environment, monkeypatch, kind, read_only, allowed):
    db, context, sender = environment
    monkeypatch.setattr(shared, "_can_manage_project_like_overview", AsyncMock(return_value=False))
    monkeypatch.setattr(shared, "resolve_trusted_performance_actor", AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "A1")))
    db.delegations = [delegation(3, "A1", kind, read_only)]
    if allowed:
        response = await listing(db, context, source_task_id=3)
        assert response["can_remind"] is True
        await sending(db, context, [1], source_task_id=3)
        sender.assert_awaited_once()
    else:
        with pytest.raises(HTTPException) as exc:
            await sending(db, context, [1], source_task_id=3)
        assert exc.value.status_code == 403
        assert await adapter.can_remind_member(db.project, "E1", context, db, source_task_id=3) is False
        sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("target_employee_no", "OTHER"), ("project_id", 2),
    ("cycle_ref", "cycle:2"), ("revoked_at", datetime.now(UTC)), ("task_kind", "work_summary"),
    ("handler_ref", "OTHER"), ("available_at", datetime.now(UTC) + timedelta(days=1))])
async def test_source_task_is_a_trusted_manager_task_not_a_snapshot_selector(environment, field, value):
    db, context, sender = environment
    setattr(db.tasks[3], field, value)
    with pytest.raises(HTTPException) as exc:
        await sending(db, context, [1], source_task_id=3)
    assert exc.value.status_code == 403
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_source_task_can_bind_historical_snapshot_but_cannot_mix_other_snapshot(environment):
    db, context, sender = environment
    db.snapshot.id = db.member.snapshot_id = 9
    db.tasks[3].member_snapshot_id = 9
    db.tasks[1].member_snapshot_id = 9
    response = await sending(db, context, [1, 2], source_task_id=3)
    assert response["accepted_task_ids"] == [1] and response["skipped_task_ids"] == [2]
    assert sender.call_args.args[0].member_snapshot_id == 9


@pytest.mark.asyncio
async def test_manager_scope_does_not_expand_to_all_members(environment, monkeypatch):
    db, context, sender = environment
    monkeypatch.setattr(shared, "_project_data_scope", AsyncMock(return_value={"OTHER"}))
    db.tasks.pop(3)
    with pytest.raises(HTTPException) as exc:
        await listing(db, context)
    assert exc.value.status_code == 403
    assert await adapter.can_remind_member(db.project, "E1", context, db) is False
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_readonly_or_unrelated_reviewer_cannot_remind_even_without_source(environment, monkeypatch):
    db, context, sender = environment
    monkeypatch.setattr(shared, "_can_manage_project_like_overview", AsyncMock(return_value=False))
    monkeypatch.setattr(shared, "resolve_trusted_performance_actor", AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "R1")))
    with pytest.raises(HTTPException) as exc:
        await listing(db, context)
    assert exc.value.status_code == 403
    db.delegations = [delegation(3, "R1", read_only=True)]
    with pytest.raises(HTTPException) as exc:
        await sending(db, context)
    assert exc.value.status_code == 403
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_effective_transfer_and_writable_authorization_receivers_are_server_resolved(environment):
    db, context, sender = environment
    db.delegations = [delegation(1, "T1", "TRANSFER"), delegation(1, "A1"), delegation(1, "R1", read_only=True)]
    response = await sending(db, context, [1])
    assert response["accepted_task_ids"] == [1]
    assert [call.args[0].handler_ref for call in sender.await_args_list] == ["A1", "T1"]
    assert db.tasks[1].handler_ref == "E1" and db.member.display_name == "冻结姓名"


@pytest.mark.asyncio
async def test_reminder_skips_only_recent_handler_not_new_delegate(environment):
    db, context, sender = environment
    db.delegations = [delegation(1, 'A1')]
    sender.side_effect = [(True, None, 101), (False, 'RECENTLY_REMINDED', None)]
    response = await sending(db, context, [1])
    assert [call.args[0].handler_ref for call in sender.await_args_list] == ['A1', 'E1']
    assert response['accepted_task_ids'] == [1] and not response['skipped_task_ids']
    assert not response['failed_task_ids']


@pytest.mark.asyncio
async def test_self_task_via_delegation_is_not_remindable(environment):
    db, context, sender = environment
    db.delegations = [delegation(1, "M1")]
    response = await sending(db, context, [1])
    assert response["skipped_task_ids"] == [1]
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome,key,status", [((True, None), "accepted_task_ids", "success"),
    ((False, "NOTIFICATION_PREVIEW_ONLY"), "preview_task_ids", "preview_only"),
    ((False, "failed"), "failed_task_ids", "failed"),
    ((False, "recorded"), "failed_task_ids", "failed")])
async def test_delivery_result_and_audit_match_sender_without_promoting_previews(environment, outcome, key, status):
    db, context, sender = environment
    sender.return_value = outcome
    response = await sending(db, context, [1])
    assert response[key] == [1] and response["delivery_status"] == status
    if status != "success":
        assert response["accepted_task_ids"] == []
    assert db.events[0].event_type == "PERFORMANCE_TASK_REMINDER_REQUESTED"
    assert db.events[0].after_state["delivery_status"] == ("sent" if status == "success" else status)
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("is_test,status,hours,biz_type,skip,expected", [
    (False, "success", 1, "performance_task_reminder", True, True),
    (True, "success", 1, "performance_task_reminder", True, False),
    (False, "failed", 1, "performance_task_reminder", True, False),
    (False, "skipped", 1, "performance_task_reminder", True, False),
    (False, "success", 7, "performance_task_reminder", True, False),
    (False, "success", 1, "other", True, False),
    (False, "success", 1, "performance_task_reminder", False, False),
])
async def test_six_hour_dedup_uses_only_successful_non_test_task_logs(environment, is_test, status, hours, biz_type, skip, expected):
    db, context, sender = environment
    db.logs = [SimpleNamespace(biz_id="1", biz_type=biz_type, is_test=is_test, status=status, created_at=datetime.now(UTC) - timedelta(hours=hours))]
    from app.performance.batch_reminders import check_reminder

    async def deliver(task, *_):
        recent = await check_reminder(db, ('scope', task.skip_recently_reminded, None), {'receiver_id': 'r'}, 'normal', task.id)
        return (False, 'RECENTLY_REMINDED', None) if recent else (True, None, 1)

    sender.side_effect = deliver
    response = await sending(db, context, [1], skip_recently_reminded=skip)
    assert response["skipped_task_ids"] == ([1] if expected else [])
    assert response['accepted_task_ids'] == ([] if expected else [1])
    if skip:
        query = next(query for query in db.queries if query.column_descriptions[0]["entity"] is FeishuNotificationLog)
        sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        assert "is_test IS false" in sql and "status = 'success'" in sql and "performance_task_reminder" in sql


@pytest.mark.asyncio
async def test_can_remind_member_requires_eligible_tasks_without_sending_or_committing(environment):
    db, context, sender = environment
    assert await adapter.can_remind_member(db.project, "E1", context, db) is True
    for item in db.tasks.values():
        item.status = "completed"
    assert await adapter.can_remind_member(db.project, "E1", context, db) is False
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["leaver", "unmapped", "missing"])
async def test_unavailable_handlers_are_not_selectable_or_sent(environment, reason):
    db, context, sender = environment
    if reason == "leaver":
        db.people[0].employment_status = "离职"
    elif reason == "unmapped":
        db.mapped.remove("E1")
    else:
        db.people.pop(0)
    item = next(item for item in (await listing(db, context))["items"] if item["task_id"] == 1)
    assert item["selectable"] is False
    response = await sending(db, context, [1])
    assert response["skipped_task_ids"] == [1]
    sender.assert_not_awaited()


def test_empty_prefix_router_contract_and_client_receivers_are_rejected():
    app = FastAPI()
    app.include_router(adapter.router, prefix="/performance")
    schema = app.openapi()
    path = "/performance/projects/{project_id}/members/{employee_no}"
    assert "get" in schema["paths"][path + "/reminder-tasks"]
    assert "post" in schema["paths"][path + "/remind-batch"]
    assert adapter.router.prefix == ""
    assert adapter.MemberReminderBatchPayload(task_ids=[1]).skip_recently_reminded is True
    with pytest.raises(ValidationError):
        adapter.MemberReminderBatchPayload(task_ids=[1], receivers=["CLIENT_EMPLOYEE"])
    with pytest.raises(ValidationError):
        adapter.MemberReminderBatchPayload(task_ids=[])


@pytest.mark.asyncio
@pytest.mark.parametrize(("case", "expected"), [("unique", 5), ("ambiguous", None), ("undeliverable", None), ("forbidden", None)])
async def test_calibration_result_reminder_matches_only_selectable_final_task(environment, monkeypatch, case, expected):
    db, context, sender = environment
    source = db.tasks[3]
    source.task_kind, source.phase_id = "calibration", "phase-1"
    db.nodes[13] = node(13, "calibration")
    db.nodes[13].config["calibration"] = {"role_code": "assessment.calibrator", "phases": [
        {"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": "E1"}]}]}
    monkeypatch.setattr(shared.PerformanceObjectAuthorizationService, "authorize", AsyncMock())
    final = db.nodes[14] = node(14, "evaluation", shared.ROLE_LINE_MANAGER)
    final.config["template"]["include_final_result"] = True
    db.tasks[4] = task(4, 14, "evaluation", "M1")  # 操作者本人的任务不可催
    db.tasks[5] = task(5, 14, "evaluation", "A1")
    db.tasks[6] = task(6, 14, "evaluation", "T1", member_snapshot_id=20)
    db.tasks[7] = task(7, 14, "evaluation", "T1", target_employee_no="E2")
    if case == "ambiguous":
        db.tasks[8] = task(8, 14, "evaluation", "T1")
    elif case == "undeliverable":
        db.mapped.remove("A1")
    elif case == "forbidden":
        source.revoked_at = datetime.now(UTC)
    assert await adapter.calibration_result_reminder_task_id(db.project, source, final, context, db) == expected
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["calibration", "result_communication", "result_reconsideration"])
async def test_non_management_source_uses_its_own_permission_without_manager_fallback(environment, monkeypatch, kind):
    db, context, sender = environment
    db.nodes[13] = node(13, kind)
    db.tasks[3].task_kind = kind
    db.tasks[3].phase_id = "phase-1" if kind == "calibration" else ""
    db.nodes[13].config["calibration"] = {"role_code": "assessment.calibrator", "phases": [
        {"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": "E1"}]}]}
    monkeypatch.setattr(shared, "_can_manage_project_like_overview", AsyncMock(return_value=False))
    fallback = AsyncMock(side_effect=AssertionError("source must not be replaced"))
    monkeypatch.setattr(shared, "_member_manager_task_for_actor", fallback)
    authorize = AsyncMock()
    monkeypatch.setattr(shared.PerformanceObjectAuthorizationService, "authorize", authorize)
    if kind == "result_reconsideration":
        from app.performance import reconsideration_service
        monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", AsyncMock(return_value=SimpleNamespace(closed_at=datetime.now(UTC))))
        db.tasks[3].status = "completed"
        db.tasks[3].submitted_at = datetime.now(UTC)
    assert (await listing(db, context, source_task_id=3))["can_remind"]
    response = await sending(db, context, [1], source_task_id=3)
    assert response["accepted_task_ids"] == [1]
    fallback.assert_not_awaited()
    if kind == "calibration":
        assert authorize.await_args.args[0].phase_id == "phase-1"
    else:
        authorize.assert_not_awaited()
    sender.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("preload", [False, True])
@pytest.mark.parametrize("delivery_mode", ["normal", "test_receiver"])
@pytest.mark.parametrize("source_kind", ["evaluation", "result_communication"])
@pytest.mark.parametrize("submitted", [False, True])
async def test_completed_expired_manager_source_can_remind_overdue_summary_and_self_review(environment, monkeypatch, preload, delivery_mode, source_kind, submitted):
    db, context, sender = environment
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value=delivery_mode))
    if delivery_mode == "test_receiver":
        db.mapped.clear()
    monkeypatch.setattr(shared, "_can_manage_project_like_overview", AsyncMock(return_value=False))
    now = datetime.now(UTC)
    source = db.tasks[3]
    source.task_kind = source_kind
    db.nodes[13].node_type = source_kind
    source.status = "completed" if submitted else "pending"
    source.submitted_at = source.completed_at = now - timedelta(days=5) if submitted else None
    source.available_at = now - timedelta(days=9)
    source.due_at = now - timedelta(days=4)
    db.nodes[12] = node(12, "evaluation", shared.ROLE_REVIEWEE)
    db.tasks[2].handler_ref = "E1"
    for target in (db.tasks[1], db.tasks[2]):
        target.available_at = now - timedelta(days=8)
        target.due_at = now - timedelta(days=6)
    db.permission_setting = SimpleNamespace(manager_reminder_enabled=True,
        manager_reminder_node_types=["work_summary", "evaluation"])
    if preload:
        db.info = {}
        await adapter.preload_member_reminders(db.project, [db.member], context, db)
    for task_id in (1, 2):
        target = db.tasks[task_id]
        assert await adapter.can_remind_member(db.project, "E1", context, db,
            source_task_id=3, node_id=db.nodes[target.node_snapshot_id].node_id, task_id=task_id)
        preview = await shared.project_member_reminder_preview(1, "E1",
            db.nodes[target.node_snapshot_id].node_id, task_id, context, db, source_task_id=3)
        assert preview["reminder_target"] == "姓名E1"
    db.commit.assert_not_awaited()
    sender.assert_not_awaited()
    response = await listing(db, context, source_task_id=3)
    assert {item["task_id"] for item in response["items"]} == {1, 2}
    sent = await sending(db, context, [1, 2], source_task_id=3)
    assert sent["accepted_task_ids"] == [1, 2]
    assert sender.await_count == 2
    assert {call.args[0].handler_ref for call in sender.await_args_list} == {"E1"}
    assert source.status == ("completed" if submitted else "pending")
    assert source.submitted_at == (now - timedelta(days=5) if submitted else None)
    assert all(db.tasks[key].submitted_at is None for key in (1, 2))


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["readonly", "transferred", "wrong_actor", "revoked", "other_snapshot", "disabled"])
@pytest.mark.parametrize("source_kind", ["evaluation", "result_communication"])
async def test_expired_manager_source_still_enforces_authorization_and_settings(environment, monkeypatch, reason, source_kind):
    db, context, sender = environment
    monkeypatch.setattr(shared, "_can_manage_project_like_overview", AsyncMock(return_value=False))
    db.tasks[3].task_kind = source_kind
    db.nodes[13].node_type = source_kind
    db.tasks[3].status = "completed"
    db.tasks[3].submitted_at = datetime.now(UTC) - timedelta(days=5)
    db.tasks[3].due_at = datetime.now(UTC) - timedelta(days=4)
    if reason == "readonly":
        db.tasks[3].handler_ref = "OTHER"
        db.delegations = [delegation(3, "M1", read_only=True)]
    elif reason == "transferred":
        db.delegations = [delegation(3, "A1", "TRANSFER")]
    elif reason == "wrong_actor":
        db.tasks[3].handler_ref = "OTHER"
    elif reason == "revoked":
        db.tasks[3].revoked_at = datetime.now(UTC)
    elif reason == "other_snapshot":
        db.tasks[3].member_snapshot_id = 99
    else:
        db.permission_setting = SimpleNamespace(manager_reminder_enabled=False,
            manager_reminder_node_types=["work_summary", "evaluation"])
    assert not await adapter.can_remind_member(db.project, "E1", context, db, source_task_id=3)
    with pytest.raises(HTTPException):
        await shared.project_member_reminder_preview(1, "E1", "node-11", 1, context, db, source_task_id=3)
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["phase", "assignment", "object_authorization", "readonly", "transfer", "snapshot", "expired"])
async def test_invalid_calibration_source_has_no_delivery_or_audit(environment, monkeypatch, reason):
    db, context, sender = environment
    db.nodes[13] = node(13, "calibration")
    db.tasks[3].task_kind = "calibration"
    db.tasks[3].phase_id = "phase-1"
    db.nodes[13].config["calibration"] = {"role_code": "assessment.calibrator", "phases": [
        {"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": "E1"}]}]}
    authorize = AsyncMock(side_effect=shared.PerformanceObjectAuthorizationDenied() if reason == "object_authorization" else None)
    monkeypatch.setattr(shared.PerformanceObjectAuthorizationService, "authorize", authorize)
    if reason == "phase":
        db.tasks[3].phase_id = "other"
    elif reason == "assignment":
        db.nodes[13].config["calibration"]["phases"][0]["assignments"][0]["employee_no"] = "OTHER"
    elif reason == "readonly":
        db.tasks[3].handler_ref = "A1"
        db.delegations = [delegation(3, "M1", read_only=True)]
    elif reason == "transfer":
        db.delegations = [delegation(3, "A1", "TRANSFER")]
    elif reason == "snapshot":
        db.tasks[3].member_snapshot_id = 99
    elif reason == "expired":
        db.tasks[3].due_at = datetime.now(UTC) - timedelta(days=1)
    with pytest.raises(HTTPException):
        await sending(db, context, [1], source_task_id=3)
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()
    assert db.events == []


@pytest.mark.asyncio
async def test_confirm_source_reminds_only_bound_360_evaluation(environment, monkeypatch):
    from app.performance import reviewer_360_task_service as service
    db, context, sender = environment
    db.nodes[13].node_type = db.tasks[3].task_kind = "reviewer_360_confirm"
    monkeypatch.setattr(service, "evaluation_node", AsyncMock(return_value=db.nodes[12]))
    response = await listing(db, context, source_task_id=3)
    assert [item["task_id"] for item in response["items"]] == [2]
    response = await sending(db, context, [1, 2], source_task_id=3)
    assert response["accepted_task_ids"] == [2] and response["skipped_task_ids"] == [1]
    assert sender.await_args.args[0].id == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["expired", "not_started", "readonly", "transfer"])
async def test_confirm_source_denies_invalid_time_or_permissions(environment, reason):
    db, context, sender = environment
    db.nodes[13].node_type = db.tasks[3].task_kind = "reviewer_360_confirm"
    if reason == "expired": db.tasks[3].due_at = datetime.now(UTC) - timedelta(days=1)
    if reason == "not_started": db.tasks[3].available_at = datetime.now(UTC) + timedelta(days=1)
    if reason == "readonly": db.tasks[3].handler_ref = "A1"; db.delegations = [delegation(3, "M1", read_only=True)]
    if reason == "transfer": db.delegations = [delegation(3, "A1", "TRANSFER")]
    with pytest.raises(HTTPException):
        await sending(db, context, [2], source_task_id=3)
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_360_filter_intersects_task_node_and_preloaded_scope_without_display_name_fallback(environment):
    db, context, sender = environment
    db.nodes[11].name = "360°评估人"
    db.nodes[12].name = "任意名字"
    assert [item["task_id"] for item in (await listing(db, context, target_kind="reviewer_360"))["items"]] == [2]
    assert (await listing(db, context, target_kind="reviewer_360", node_id="node-11"))["items"] == []
    with pytest.raises(HTTPException) as exc:
        await listing(db, context, target_kind="reviewer_360", task_id=1)
    assert exc.value.status_code == 404
    db.info = {}
    await adapter.preload_member_reminders(db.project, [db.member], context, db)
    assert not await adapter.can_remind_member(db.project, "E1", context, db, node_id="node-11", target_kind="reviewer_360")
    response = await sending(db, context, [1, 2], target_kind="reviewer_360")
    assert response["accepted_task_ids"] == [2] and response["skipped_task_ids"] == [1]
    assert sender.await_args.args[0].handler_ref == "R1"


@pytest.mark.asyncio
async def test_manager_reminder_settings_apply_to_source_not_management_scope(environment):
    db, context, sender = environment
    db.permission_setting = SimpleNamespace(manager_reminder_enabled=False, manager_reminder_node_types=["work_summary", "evaluation"])
    assert not (await listing(db, context, source_task_id=3))["can_remind"]
    assert (await listing(db, context))["can_remind"]
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_preview_and_actual_message_share_content_deadline_and_actual_actor_without_preview_writes(environment, monkeypatch):
    db, context, sender = environment
    db.tasks[1].due_at = datetime(2026, 12, 20, tzinfo=UTC)
    preview = await shared.project_member_reminder_preview(1, "E1", "node-11", 1, context, db, source_task_id=3)
    assert preview["reminder_name"] == "操作者" and preview["assessee_name"] == "冻结姓名"
    assert preview["deadline_at"] == db.tasks[1].due_at.isoformat()
    db.commit.assert_not_awaited()
    db.flush.assert_not_awaited()
    sender.assert_not_awaited()
    assert db.events == []
    transport = AsyncMock(return_value=SimpleNamespace(status="success", success_count=1, log_id=9))
    monkeypatch.setattr(shared, "send_notification", transport)
    ok, _error, log_id = await sender.real_sender(db.tasks[1], db.project, db.nodes[11], context, db)
    assert ok and log_id == 9
    config, values, _db = transport.await_args.args
    assert config.message.title_template == "{{title}}" and config.message.content_template == "{{content}}"
    assert {key: values[key] for key in preview if key != "reminder_target"} == {
        key: preview[key] for key in preview if key != "reminder_target"
    }
    assert preview["reminder_target"] == "姓名E1"
    anonymous_preview = await shared.project_member_reminder_preview(1, "E1", "node-12", 2, context, db, source_task_id=3)
    assert anonymous_preview["reminder_target"] == "360°评估人"
    assert anonymous_preview["reminder_name"] == "操作者"
    assert "姓名R1" not in str(anonymous_preview)
    assert "提醒人：操作者" in values["content"]
    assert "截止时间：2026-12-20 08:00" in values["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["readonly", "cross_snapshot", "completed", "self"])
async def test_old_single_endpoint_and_preview_reject_unsafe_target_without_side_effect(environment, reason):
    db, context, sender = environment
    if reason == "readonly":
        db.delegations = [delegation(1, "A1", "TRANSFER", True)]
    elif reason == "cross_snapshot":
        db.tasks[1].member_snapshot_id = 99
    elif reason == "completed":
        db.tasks[1].status = "completed"
    else:
        db.tasks[1].handler_ref = "M1"
    with pytest.raises(HTTPException):
        await shared.project_member_reminder_preview(1, "E1", "node-11", 1, context, db, source_task_id=3)
    with pytest.raises(HTTPException):
        await shared.project_member_remind(1, "E1", shared.MemberRemindPayload(node_id="node-11", task_id=1, source_task_id=3), context, db)
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()
    assert db.events == []


@pytest.mark.asyncio
async def test_old_single_endpoint_uses_source_and_shared_six_hour_dedup(environment):
    db, context, sender = environment
    db.logs = [SimpleNamespace(biz_id="1", biz_type="performance_task_reminder", is_test=False,
        status="success", created_at=datetime.now(UTC))]
    payload = shared.MemberRemindPayload(node_id="node-11", task_id=1, source_task_id=3)
    sender.side_effect = [(False, 'RECENTLY_REMINDED', None), (True, None, 2)]
    response = await shared.project_member_remind(1, "E1", payload, context, db)
    assert response["skipped_task_ids"] == [1] and response["accepted_task_ids"] == []
    assert sender.await_args.args[0].skip_recently_reminded
    payload.skip_recently_reminded = False
    response = await shared.project_member_remind(1, "E1", payload, context, db)
    assert not sender.await_args.args[0].skip_recently_reminded
    assert response["accepted_task_ids"] == [1]


def batch_request(**updates):
    from app.performance.batch_reminders import ReminderRequest
    values = dict(cycle_id=1, node_key="work-summary", skip_recently_reminded=True,
        request_id="cad32846-e56f-40ab-8ad0-dbb690b59f02",
        selection={"is_select_all": True, "selected_task_ids": [], "deselected_task_ids": []})
    values.update(updates)
    return ReminderRequest(**values)


@pytest.mark.parametrize("updates", [
    {"selection": {"is_select_all": True, "selected_task_ids": [1], "deselected_task_ids": []}},
    {"selection": {"is_select_all": False, "selected_task_ids": [], "deselected_task_ids": []}},
    {"selection": {"is_select_all": False, "selected_task_ids": [1], "deselected_task_ids": [2]}},
    {"selection": {"is_select_all": False, "selected_task_ids": [0], "deselected_task_ids": []}},
    {"selection": {"is_select_all": False, "selected_task_ids": [True], "deselected_task_ids": []}},
    {"selection": {"is_select_all": True, "selected_task_ids": [], "deselected_task_ids": [], "extra": 1}},
    {"selection": {"is_select_all": True, "selected_task_ids": [], "deselected_task_ids": [], "employee_no": ""}},
    {"selection": {"is_select_all": True, "selected_task_ids": [], "deselected_task_ids": [], "employee_no": "x" * 129}},
    {"extra": 1}, {"request_id": "not-uuid"},
])
def test_batch_request_rejects_invalid_and_unknown(updates):
    with pytest.raises(ValidationError):
        batch_request(**updates)


def test_batch_request_normalizes_selection():
    request = batch_request(selection={"is_select_all": False, "selected_task_ids": [3, 1, 3], "deselected_task_ids": [], "keyword": "  测试  ", "employee_no": " E1 "})
    assert request.selection.selected_task_ids == [1, 3]
    assert request.selection.keyword == "测试"
    assert request.selection.employee_no == " E1 "


@pytest.mark.asyncio
@pytest.mark.parametrize("switched", [False, True])
async def test_batch_accept_persists_scope_without_list_or_send(environment, monkeypatch, switched):
    from app.performance import batch_reminders as batch
    from app.identity_switch.service import SwitchCall, current_switch
    db, context, sender = environment
    call = SwitchCall("s1", 9, "R1", "req", "team-reminder") if switched else None
    if call:
        context = replace(context, subject_type="EMPLOYEE", subject_id=-91, effective_employee_no="R1",
                          feishu_employee_session=True, employee_grant_subject_id=91,
                          switch_session_id=call.session_id, operator_user_id=call.operator_user_id)
    db.scalar = AsyncMock(side_effect=[None, 10])
    db.execute = AsyncMock(return_value=result([37]))
    monkeypatch.setattr(batch, "reminder_projects", AsyncMock(return_value=[(db.project, {"E1"})]))
    listing_mock = AsyncMock(side_effect=AssertionError("accept must not build list"))
    monkeypatch.setattr(shared, "_completion_reminder_rows", listing_mock)
    token = current_switch.set(call)
    try:
        assert await batch.accept_request(batch_request(result_kind="team"), context, db) == 37
    finally:
        current_switch.reset(token)
    params = db.execute.await_args.args[0].compile().params
    assert params["payload"]["projects"] == [{"project_id": 1, "snapshot_id": 10, "employee_nos": ["E1"]}]
    assert params["payload"]["state"] == "queued" and params["enabled"] is True
    assert params["payload"]["owner"].get("identity_switch") == (asdict(call) if call else None)
    assert "ON CONFLICT" in str(db.execute.await_args.args[0].compile(dialect=postgresql.dialect()))
    db.commit.assert_awaited_once()
    listing_mock.assert_not_awaited()
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("identity,has_disabled_user", [
    ("employee_session", False), ("plain_portal", False), ("plain_portal", True),
    ("conflict", False), ("lookup_error", False), ("switched", False), ("switched_unmapped", False),
])
async def test_managed_member_reminder_uses_handler_employee_not_portal_binding(environment, monkeypatch, identity, has_disabled_user):
    from contextlib import nullcontext
    from dataclasses import replace
    from sqlalchemy import column, table
    from sqlalchemy.exc import SQLAlchemyError
    from app.core.config import settings
    from app.integrations.feishu import receiver_resolver as resolver

    db, context, sender = environment
    if identity == "employee_session":
        context = replace(context, feishu_employee_session=True)
    elif identity in {"switched", "switched_unmapped"}:
        context = replace(context, switch_session_id="test-switch", operator_user_id=17,
            effective_employee_no=context.effective_employee_no if identity == "switched" else None)
    else:
        context = replace(context, effective_employee_no=None)
    db.tasks[2].source_type = "VOLUNTARY"
    db.begin_nested = nullcontext
    db.user = SimpleNamespace(id=9, is_active=False, feishu_user_id="ou_old") if has_disabled_user else None
    db.mapped = set()
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "https://example.invalid")
    monkeypatch.setattr(settings, "PERFORMANCE_FEISHU_ENABLED", True)
    monkeypatch.setattr(settings, "FEISHU_NOTIFICATION_DELIVERY_ENABLED", True)
    monkeypatch.setattr(resolver, "employee_roster_table", lambda: table("emp_realtime_roster", column("employee_no"), column("corporate_email"), column("employment_status")))
    execute, get = db.execute, db.get

    async def roster_rows(stmt):
        if "emp_realtime_roster" in str(stmt):
            return result(["R1"])
        column_info = stmt.column_descriptions[0]
        if column_info["entity"] is PerformanceIdentityLink:
            if identity == "switched":
                assert context.operator_user_id in stmt.compile().params.values()
                return result(["A1"] if column_info["name"] == "employee_no" else [])
            assert identity not in {"employee_session", "switched_unmapped"}
            assert context.subject_id in stmt.compile().params.values()
            if identity == "lookup_error":
                raise SQLAlchemyError("identity query failed")
            return result(["M1"] if column_info["name"] == "employee_no" else [99] if identity == "conflict" else [])
        return await execute(stmt)

    async def get_with_portal_actor(model, key):
        if model is User and key in {context.subject_id, context.operator_user_id}:
            return User(id=key, is_active=True)
        return await get(model, key)

    db.execute, db.get = roster_rows, get_with_portal_actor
    lookup = AsyncMock(side_effect=["ou_new_R1", "ou_new_M1"])
    client = SimpleNamespace(send_interactive_card_to_user=AsyncMock(return_value={"data": {"message_id": "mock"}}))
    monkeypatch.setattr(notification_service, "get_performance_feishu_client", lambda: client)
    monkeypatch.setattr(notification_service, "resolve_performance_open_id", lookup)
    monkeypatch.setattr(shared, "_send_performance_task_reminder", sender.real_sender)
    if identity in {"conflict", "lookup_error", "switched_unmapped"}:
        with pytest.raises(SQLAlchemyError if identity == "lookup_error" else HTTPException) as denied:
            await sending(db, context, [2])
        if identity != "lookup_error":
            assert denied.value.status_code == 403
        lookup.assert_not_awaited()
        client.send_interactive_card_to_user.assert_not_awaited()
        await sender.real_sender(db.tasks[2], db.project, db.nodes[12], context, db)
    else:
        response = await sending(db, context, [2])
        assert response["accepted_task_ids"] == [2]
    receiver, card_json = client.send_interactive_card_to_user.await_args.args
    assert receiver == "ou_new_R1"
    card = json.loads(card_json)
    assert card["header"]["title"] == {"tag": "plain_text", "content": "环节12任务提醒"}
    if identity in {"conflict", "lookup_error", "switched_unmapped"}:
        assert [call.args for call in lookup.await_args_list] == [(db, "R1", client)]
        content = card["elements"][0]["text"]["content"]
        assert f"提醒人：{context.display_name}" in content and "<at " not in content
        return
    assert [call.args for call in lookup.await_args_list] == [(db, "R1", client), (db, "M1", client)]
    elements = card["body"]["elements"]
    assert card["schema"] == "2.0" and elements[0]["tag"] == "markdown"
    assert "• **环节12**\n" in elements[0]["content"]
    assert "提醒人：<at id=ou_new_M1></at>" in elements[0]["content"] and "ou_new_R1" not in elements[0]["content"]
    assert elements[2]["text"]["content"] == "前往创梦绩效"
    from urllib.parse import urlsplit, parse_qs
    url = urlsplit(elements[2]["behaviors"][0]["default_url"])
    assert (url.scheme, url.netloc, url.path) == ("https", "example.invalid", "/performance/feishu/entry")
    assert parse_qs(url.query)["redirect"] == ["/performance/review?cycle_id=7&project_id=1&node=node-12"]


@pytest.mark.asyncio
async def test_unverified_employee_cannot_queue_batch_reminders(environment):
    from dataclasses import replace
    from app.performance import batch_reminders as batch
    db, context, sender = environment
    employee = replace(context, subject_type="EMPLOYEE", subject_id=0, effective_employee_no="R1")
    with pytest.raises(HTTPException) as exc:
        await batch.accept_request(batch_request(), employee, db)
    assert exc.value.status_code == 403 and exc.value.detail == "REMINDER_OWNER_FORBIDDEN"
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("portal_id", [None, 8])
async def test_feishu_batch_owner_uses_live_employee_and_current_grants(environment, monkeypatch, portal_id):
    from app.auth import performance_employee, performance_feishu_oauth
    from app.performance import auth_context, batch_reminders as batch
    db, _, sender = environment
    employee = SimpleNamespace(id=91, employee_no="R1", name="发起人")
    user = SimpleNamespace(id=portal_id, is_active=True) if portal_id else None
    monkeypatch.setattr(auth_context, "user_has_op", AsyncMock(return_value=False))
    employee_permissions = ("employee.current",)

    async def current_grants(_db, subject_type, _subject_id, **_kwargs):
        return (), employee_permissions if subject_type == "EMPLOYEE" else ()

    monkeypatch.setattr(auth_context, "load_active_authorization", current_grants)
    monkeypatch.setattr(performance_feishu_oauth, "require_app", lambda: None)
    monkeypatch.setattr(performance_employee, "live_employee", AsyncMock(return_value=employee))
    monkeypatch.setattr(performance_employee, "trusted_portal_user", AsyncMock(return_value=user))
    context = await auth_context.performance_feishu_context(db, employee, user)
    db.scalar = AsyncMock(side_effect=[None, 10])
    db.execute = AsyncMock(return_value=result([37]))
    scope = AsyncMock(return_value=[(db.project, {"E1"})])
    monkeypatch.setattr(batch, "reminder_projects", scope)
    assert await batch.accept_request(batch_request(result_kind="team"), context, db) == 37
    payload = db.execute.await_args.args[0].compile().params["payload"]
    assert payload["owner"]["subject_type"] == ("PORTAL_USER" if user else "EMPLOYEE")
    assert payload["owner"]["feishu_employee_id"] == 91
    assert payload["projects"] == [{"project_id": 1, "snapshot_id": 10, "employee_nos": ["E1"]}]
    employee_permissions = ("employee.updated",)
    restored = await batch.load_owner(db, payload["owner"])
    assert restored.effective_employee_no == "R1"
    assert restored.permission_codes == ("employee.updated",)
    performance_employee.live_employee.assert_awaited_once_with(db, 91)
    performance_employee.trusted_portal_user.return_value = None if user else SimpleNamespace(id=8)
    with pytest.raises(HTTPException, match="REMINDER_OWNER_FORBIDDEN"):
        await batch.load_owner(db, payload["owner"])
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [False, True])
@pytest.mark.parametrize("switched", [False, True])
async def test_team_batch_uses_target_scope_before_waking_scheduler(environment, monkeypatch, allowed, switched):
    from app.identity_switch.service import SwitchCall, current_switch
    from app.performance import result_view_scope
    from app.scheduler import engine

    db, context, sender = environment
    call = SwitchCall("s1", 9, "R1", "req", "team-reminder") if switched else None
    context = replace(context, subject_type="EMPLOYEE", subject_id=-91, effective_employee_no="R1",
                      feishu_employee_session=True, employee_grant_subject_id=91,
                      switch_session_id=call.session_id if call else None, operator_user_id=call.operator_user_id if call else None)
    scopes = {db.project.id: {"E1"}} if allowed else {}
    resolve = AsyncMock(return_value=SimpleNamespace(employee_nos={"E1"} if allowed else set(),
                                                      projects=[db.project], scopes=scopes))
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", resolve)
    db.scalar = AsyncMock(side_effect=[None, 10])
    db.execute = AsyncMock(return_value=result([37]))
    scheduler = SimpleNamespace(reload_job=AsyncMock(), trigger_job_soon=Mock())
    monkeypatch.setattr(engine, "get_engine", lambda: scheduler)
    token = current_switch.set(call)
    try:
        if allowed:
            response = await shared.project_management_reminder_request(batch_request(result_kind="team"), context, db)
            assert response["data"] == {"job_id": 37}
            scheduler.trigger_job_soon.assert_called_once_with(37)
        else:
            with pytest.raises(HTTPException, match="RESULT_VIEW_FORBIDDEN"):
                await shared.project_management_reminder_request(batch_request(result_kind="team"), context, db)
            db.commit.assert_not_awaited()
            scheduler.trigger_job_soon.assert_not_called()
    finally:
        current_switch.reset(token)
    assert resolve.await_args.args[1] is context
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["permission", "commit"])
async def test_batch_accept_failure_never_sends(environment, monkeypatch, failure):
    from app.performance import batch_reminders as batch
    db, context, sender = environment
    db.scalar = AsyncMock(side_effect=[None, 10])
    db.execute = AsyncMock(return_value=result([37]))
    monkeypatch.setattr(batch, "reminder_projects", AsyncMock(return_value=[(db.project, None)],
        side_effect=HTTPException(403, "forbidden") if failure == "permission" else None))
    if failure == "commit":
        db.commit.side_effect = RuntimeError("commit failed")
    with pytest.raises((HTTPException, RuntimeError)):
        await batch.accept_request(batch_request(), context, db)
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", [False, True])
async def test_batch_idempotency_existing_owner_request(environment, monkeypatch, conflict):
    from app.performance import batch_reminders as batch
    db, context, sender = environment
    db.scalar = AsyncMock(side_effect=[None, 10])
    db.execute = AsyncMock(return_value=result([37]))
    monkeypatch.setattr(batch, "reminder_projects", AsyncMock(return_value=[(db.project, None)]))
    await batch.accept_request(batch_request(), context, db)
    payload = db.execute.await_args.args[0].compile().params["payload"]
    db.scalar = AsyncMock(return_value=SimpleNamespace(id=37, payload=payload))
    if conflict:
        with pytest.raises(HTTPException) as error:
            await batch.accept_request(batch_request(department="其它"), context, db)
        assert error.value.status_code == 409
    else:
        assert await batch.accept_request(batch_request(), context, db) == 37
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_exact_employee_keeps_old_fingerprint_and_conflicts_when_changed(environment, monkeypatch):
    from hashlib import sha256
    from json import dumps
    from app.performance import batch_reminders as batch

    db, context, sender = environment
    db.scalar = AsyncMock(side_effect=[None, 10])
    db.execute = AsyncMock(return_value=result([37]))
    monkeypatch.setattr(batch, "reminder_projects", AsyncMock(return_value=[(db.project, None)]))
    request = batch_request()
    await batch.accept_request(request, context, db)
    payload = db.execute.await_args.args[0].compile().params["payload"]
    legacy_request = request.model_dump(mode="json")
    legacy_request["selection"] = {"is_select_all": True, "selected_task_ids": [], "deselected_task_ids": [], "keyword": None}
    legacy_fingerprint = sha256(dumps([legacy_request, payload["owner"]], sort_keys=True).encode()).hexdigest()
    assert payload["request"] == legacy_request and payload["fingerprint"] == legacy_fingerprint
    db.scalar = AsyncMock(return_value=SimpleNamespace(id=37, payload={"fingerprint": legacy_fingerprint}))
    assert await batch.accept_request(request, context, db) == 37
    chosen = batch_request(selection={**legacy_request["selection"], "employee_no": "E1"})
    with pytest.raises(HTTPException) as conflict:
        await batch.accept_request(chosen, context, db)
    assert (conflict.value.status_code, conflict.value.detail) == (409, "REMINDER_REQUEST_CONFLICT")
    db.scalar = AsyncMock(side_effect=[None, 10])
    assert await batch.accept_request(chosen, context, db) == 37
    chosen_payload = db.execute.await_args.args[0].compile().params["payload"]
    assert chosen_payload["request"]["selection"]["employee_no"] == "E1"
    assert chosen_payload["fingerprint"] != legacy_fingerprint
    db.scalar = AsyncMock(return_value=SimpleNamespace(id=37, payload=chosen_payload))
    assert await batch.accept_request(chosen, context, db) == 37
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_snapshot_inputs_reuse_only_the_matching_frozen_snapshot():
    people = [SimpleNamespace(employee_no='M', display_name=name) for name in ('旧名', '新名')]
    db = SimpleNamespace(get=AsyncMock(side_effect=[SimpleNamespace(source_snapshot_id=i) for i in (1, 1, 2)]),
        execute=AsyncMock(side_effect=[result(['A']), result(people[:1]), result(['B']), result(['C']), result(people[1:])]))
    cache = {}
    for snapshot_id, member, name in [(10,'A','旧名'), (10,'A','旧名'), (20,'B','旧名'), (30,'C','新名')]:
        members, by_no = await adapter.reminder_snapshot_inputs(db, snapshot_id, cache)
        assert members == [member] and by_no['M'].display_name == name
    assert db.get.await_count == 3 and db.execute.await_count == 5


@pytest.mark.asyncio
async def test_batch_page_hydrates_only_current_page(environment, monkeypatch):
    db, context, _ = environment
    calls, caches = [], []
    async def rows(*args, display_task_ids=None, **kwargs):
        calls.append(display_task_ids)
        caches.append(kwargs['snapshot_cache'])
        return [{"task_id": index, "selectable": index % 2 == 0} for index in range(1, 602)]
    monkeypatch.setattr(shared, "_completion_reminder_rows", rows)
    hydrate = AsyncMock()
    monkeypatch.setattr(shared, "hydrate_task_people_rows", hydrate)
    response = await shared.project_management_reminder_people(1, "work-summary", None, None, 2, 50, context, db, None)
    assert calls == [set(), set(range(51, 101))] and caches[0] is caches[1]
    assert len(response["items"]) == 50 and response["total"] == 601 and response["selectable_count"] == 300
    assert len(hydrate.await_args.args[1]) == 50


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["A", "B"])
async def test_reminder_denies_switched_reviewees_before_read_or_send(environment, monkeypatch, target):
    from app.performance import self_exclusion

    db, context, sender = environment
    context = replace(context, effective_employee_no="B", operator_user_id=9, switch_session_id="sw")
    monkeypatch.setattr(self_exclusion, "resolve_performance_viewers", AsyncMock(return_value=("A", "B")))
    for first_only in (False, True):
        with pytest.raises(HTTPException) as denied:
            await adapter._member_tasks(db.project, target, context, db, source_task_id=5, first_only=first_only)
        assert denied.value.status_code == 403
    sender.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_worker_intersects_frozen_scope_and_snapshot(environment, monkeypatch):
    from app.performance import batch_reminders as batch
    db, context, _ = environment
    job = SimpleNamespace(payload={"owner": {}, "projects": [
        {"project_id": 1, "snapshot_id": 10, "employee_nos": ["E1", "E2"]},
        {"project_id": 2, "snapshot_id": 20, "employee_nos": None}], "request": batch_request().model_dump(mode="json")})
    monkeypatch.setattr(batch, "load_owner", AsyncMock(return_value=context))
    monkeypatch.setattr(batch, "reminder_projects", AsyncMock(return_value=[(db.project, {"E2", "E3"}), (SimpleNamespace(id=2), None)]))
    db.scalar = AsyncMock(side_effect=[10, 21])
    rows = AsyncMock(return_value=[])
    monkeypatch.setattr(shared, "_completion_reminder_rows", rows)
    await batch.eligible_rows(job, db)
    assert rows.await_args.kwargs["permitted_projects"] == [(db.project, {"E2"})]
    assert rows.await_args.kwargs["display_task_ids"] == set()


@pytest.mark.asyncio
async def test_filtered_batch_and_list_intersect_member_visibility_and_reminder_scope(environment, monkeypatch):
    import json
    from app.performance import batch_reminders as batch

    db, context, sender = environment
    filters = json.dumps({"logic": "and", "conditions": [{"key": "department", "op": "not_in", "values": ["Other"]}]})
    original = [(db.project, {"E1", "E2", "E3"})]
    members = [SimpleNamespace(project_id=1, employee_no=employee, column_values=values) for employee, values in (
        ("E1", {"department": "Eligible"}), ("E2", {"department": "Other"}),
        ("E3", {}), ("E4", {"department": "Outside reminder scope"}),
    )]
    schema = {"columns": [{"key": "department", "label": "所属部门"}]}
    monkeypatch.setattr(shared, "_management_filter_scope", AsyncMock(return_value=(context, [(db.project, None)])))
    monkeypatch.setattr(shared, "_get_cycle", AsyncMock(return_value=SimpleNamespace(id=1)))
    monkeypatch.setattr(shared, "_management_member_schema", AsyncMock(return_value=schema))
    monkeypatch.setattr(shared, "_authorized_member_rows", AsyncMock(return_value=(members, [], len(members))))
    monkeypatch.setattr(shared, "_managed_completion_projects", AsyncMock(return_value=original))
    monkeypatch.setattr(shared, "hydrate_task_people_rows", AsyncMock())
    rows = AsyncMock(return_value=[{"task_id": 1, "selectable": True}])
    monkeypatch.setattr(shared, "_completion_reminder_rows", rows)

    listing = await shared.project_management_reminder_people(1, "work-summary", "E", "Group", 1, 50, context, db, None, filters, employee_no="E1")
    assert listing["total"] == listing["selectable_count"] == 1
    assert [call.kwargs["permitted_projects"] for call in rows.await_args_list] == [[(db.project, {"E1"})]] * 2
    assert [call.kwargs["employee_no"] for call in rows.await_args_list] == ["E1", "E1"]
    assert rows.await_args.args[4:6] == ("E", "Group")

    job = SimpleNamespace(payload={"owner": {}, "projects": [{"project_id": 1, "snapshot_id": 10, "employee_nos": ["E1", "E2", "E3"]}],
        "request": batch_request(department="Group", selection={"is_select_all": True, "selected_task_ids": [], "deselected_task_ids": [], "filters": filters, "keyword": "E", "employee_no": "E1"}).model_dump(mode="json")})
    db.scalar = AsyncMock(return_value=10)
    monkeypatch.setattr(batch, "load_owner", AsyncMock(return_value=context))
    _, eligible = await batch.eligible_rows(job, db, [1])
    assert [row["task_id"] for row in eligible] == [1]
    assert rows.await_args.kwargs["permitted_projects"] == [(db.project, {"E1"})]
    assert rows.await_args.kwargs["employee_no"] == "E1" and rows.await_args.kwargs["candidate_task_ids"] == {1}
    assert rows.await_args.args[4:6] == ("E", "Group")
    sender.assert_not_awaited()

    shared._management_filter_scope.side_effect = HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    with pytest.raises(HTTPException) as error:
        await batch.eligible_rows(job, db, [1])
    assert error.value.status_code == 403
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_accept_invalid_member_filters_never_queues(environment):
    from app.performance import batch_reminders as batch
    db, context, sender = environment
    payload = batch_request(selection={"is_select_all": True, "selected_task_ids": [], "deselected_task_ids": [], "filters": "invalid"})
    with pytest.raises(HTTPException) as error:
        await batch.accept_request(payload, context, db)
    assert (error.value.status_code, error.value.detail) == (422, "INVALID_MEMBER_FILTER")
    db.commit.assert_not_awaited()
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_recovery_marks_dispatch_unknown_and_keeps_queue(environment, monkeypatch):
    from app.performance import batch_reminders as batch
    db, context, _ = environment
    db.info = {}
    job = SimpleNamespace(id=37, enabled=True, payload={"state": "dispatching", "dispatch": [{"task_id": 1}],
        "pending_task_ids": [1, 2], "request": {"skip_recently_reminded": False}})
    monkeypatch.setattr(batch, "eligible_rows", AsyncMock(return_value=(context, [{"task_id": 2, "selectable": True, "eligible_handlers": ["E1"]}])))
    db.execute = AsyncMock(return_value=result([(db.tasks[2], db.nodes[12], db.project)]))
    await batch.prepare_next(job, db, 5)
    assert job.payload["outcomes"] == [{"task_id": 1, "status": "unknown"}]
    assert job.payload["dispatch"] == [{"task_id": 2}]
    assert db.info[batch.CLAIM_KEY]["task_ids"] == [2]
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_handler_requires_engine_claim(environment):
    from app.performance import batch_reminders as batch
    db, _, sender = environment
    db.info = {}
    with pytest.raises(RuntimeError, match="engine-owned"):
        await batch.dispatch(SimpleNamespace(id=37), db)
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_dispatch_applies_both_exclusions_before_grouping(environment, monkeypatch):
    from app.performance import batch_reminders as batch, self_exclusion

    db, context, sender = environment
    context = replace(context, effective_employee_no="B", operator_user_id=9, switch_session_id="sw")
    ids = [1, 2, 3]
    db.info = {batch.CLAIM_KEY: {"job_id": 37, "run_id": 5, "task_ids": ids}}
    job = SimpleNamespace(id=37, payload={"dispatch_run_id": 5, "request": {"skip_recently_reminded": False}, "owner": {}})
    tasks = [task(i, node_id=13, kind="evaluation", handler="C", target_employee_no=no) for i, no in zip(ids, ("A", "B", "D"))]
    db.execute = AsyncMock(return_value=result([(item, db.nodes[13], db.project) for item in tasks]))
    monkeypatch.setattr(batch, "eligible_rows", AsyncMock(return_value=(context, [
        {"task_id": value, "eligible_handlers": ["C"]} for value in ids])))
    monkeypatch.setattr(self_exclusion, "resolve_performance_viewers", AsyncMock(return_value=("A", "B")))
    sender.return_value = (True, None, None)
    count, _ = await batch.dispatch(job, db)
    assert count == 1
    sender.assert_awaited_once()
    sent = sender.await_args.args[0]
    assert (sent.target_employee_no, sent.handler_ref) == ("D", "C")


@pytest.mark.asyncio
async def test_batch_dispatch_records_revocation_as_skipped_before_transport(environment, monkeypatch):
    from app.performance import batch_reminders as batch

    db, _, sender = environment
    db.info = {batch.CLAIM_KEY: {"job_id": 37, "run_id": 5, "task_ids": [1]}}
    job = SimpleNamespace(id=37, enabled=True, payload={"dispatch_run_id": 5, "dispatch": [{"task_id": 1}]})
    monkeypatch.setattr(batch, "eligible_rows", AsyncMock(side_effect=HTTPException(403, "REMINDER_OWNER_FORBIDDEN")))
    assert await batch.dispatch(job, db) == (0, "skipped")
    assert job.payload["state"] == "skipped" and job.payload["reason"] == "REMINDER_OWNER_FORBIDDEN"
    assert job.payload["outcomes"] == [{"task_id": 1, "status": "skipped"}]
    assert not job.enabled and "dispatch" not in job.payload
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("recent", [False, True])
@pytest.mark.parametrize("state", ["blocked", "test_receiver", "accepted", "failed", "unknown"])
@pytest.mark.parametrize("switched", [False, True])
async def test_batch_dispatch_merges_logs_and_rechecks_recent(environment, monkeypatch, recent, state, switched):
    from app.identity_switch.service import SwitchCall, current_switch
    from app.performance import batch_reminders as batch
    db, context, sender = environment
    db.info = {batch.CLAIM_KEY: {"job_id": 37, "run_id": 5, "task_ids": [1, 4]}}
    owner = {"identity_switch": asdict(SwitchCall("session", 17, "M1", "request", "/performance/action"))} if switched else {}
    monkeypatch.setattr(shared, "resolve_trusted_performance_actor", AsyncMock(return_value=TrustedPerformanceActor("EMPLOYEE", "M1")))
    assert current_switch.get() is None
    job = SimpleNamespace(id=37, payload={"dispatch_run_id": 5, "dispatch": [{"task_id": 1}, {"task_id": 4}],
        "request": {"skip_recently_reminded": True}, "owner": owner})
    second = task(4)
    db.execute = AsyncMock(return_value=result([(db.tasks[1], db.nodes[11], db.project), (second, db.nodes[11], db.project)]))
    ok = state not in {"failed", "unknown"}
    sender.return_value = (False, 'RECENTLY_REMINDED', None) if recent else (ok, None if ok else "failed", 19)
    source = FeishuNotificationLog(id=19, biz_type="performance_task_reminder", biz_id="1", is_test=False,
        status="success" if ok else "failed", success_count=int(ok), failed_count=int(not ok), message_format="markdown",
        created_at=datetime.now(UTC), result_snapshot=[{"delivery_state": state}])
    db.get = AsyncMock(return_value=source)
    monkeypatch.setattr(batch, "eligible_rows", AsyncMock(return_value=(context,
        [{"task_id": value, "selectable": True, "eligible_handlers": ["E1"]} for value in [1, 4]])))
    rows, _ = await batch.dispatch(job, db)
    if recent:
        assert rows == 0
        db.get.assert_not_awaited()
    else:
        assert rows == 2
        db.get.assert_awaited_once_with(FeishuNotificationLog, 19)
        copy, = [entry for entry in db.events if isinstance(entry, FeishuNotificationLog)]
        assert (copy.biz_id, copy.result_snapshot, copy.created_at) == ("4", source.result_snapshot, source.created_at)
    expected = "skipped" if recent else "success" if ok else "failed"
    assert job.payload['outcomes'] == [{'task_id': value, 'status': expected,
        **({'reason': 'RECENTLY_REMINDED'} if recent else {})} for value in [1, 4]]
    audits = [entry for entry in db.events if getattr(entry, "event_type", None) == "PERFORMANCE_TASK_REMINDER_REQUESTED"]
    if ok and not recent:
        assert len(audits) == 2
        for audit in audits:
            assert (audit.actor_type, audit.actor_ref) == (("PORTAL_USER", "17") if switched else ("EMPLOYEE", "M1"))
            if switched:
                assert audit.after_state["identity_switch"]["business_actor_ref"] == "M1"
    else:
        assert not audits
    assert current_switch.get() is None
    db.commit.assert_not_awaited()
    sender.assert_awaited_once()
    assert sender.await_args.args[0].reminder_job == 37
    assert sender.await_args.args[0].skip_recently_reminded


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["disabled", "entry", "switch", "system"])
async def test_batch_owner_loader_rejects_revoked_accounts_and_entry(environment, monkeypatch, reason):
    from app.performance import batch_reminders as batch
    from app.core import deps
    db, context, sender = environment
    owner = {"subject_type": "SYSTEM_ACCOUNT" if reason == "system" else "PORTAL_USER", "subject_id": 8,
        "switch_session_id": "switched" if reason == "switch" else None}
    db.get = AsyncMock(return_value=SimpleNamespace(is_active=reason != "disabled", display_name="操作者"))
    monkeypatch.setattr(deps, "user_has_op", AsyncMock(return_value=False))
    with pytest.raises(HTTPException) as error:
        await batch.load_owner(db, owner)
    assert error.value.status_code == 403
    sender.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", [None, "revoked", "expired", "operator", "generation", "employee"])
async def test_batch_owner_revalidates_switched_target(environment, monkeypatch, reason):
    from app.identity_switch import context as switch_context, service
    from app.identity_switch.models import IdentitySwitchSession
    from app.performance import batch_reminders as batch

    db, _, sender = environment
    call = service.SwitchCall("session", 17, "M1", "request", "/performance/action")
    session = SimpleNamespace(id=call.session_id, operator_user_id=17, target_employee_no="M1", generation=3,
        expires_at=datetime.now(UTC) + timedelta(minutes=-1 if reason == "expired" else 10),
        revoked_at=datetime.now(UTC) if reason == "revoked" else None)
    operator = SimpleNamespace(id=17, is_active=True)
    db.get = AsyncMock(side_effect=lambda model, key, *, populate_existing: {
        (IdentitySwitchSession, call.session_id): session, (User, 17): operator,
    }.get((model, key)))
    monkeypatch.setattr(service, "get_setting", AsyncMock(return_value=SimpleNamespace(
        admin_operator_user_id=1, generation=4 if reason == "generation" else 3)))
    monkeypatch.setattr(service, "can_switch", AsyncMock(return_value=reason != "operator"))
    employee = {"employee_no": "M1"}
    monkeypatch.setattr(service, "find_employee", AsyncMock(return_value=employee))
    target = PerformanceAccessContext(subject_type="EMPLOYEE", subject_id=-91, display_name="目标员工",
        account_type=None, portal_entry_permissions=("performance.app",), role_grants=(),
        permission_codes=("target.permission",), feishu_employee_session=True,
        effective_employee_no="OTHER" if reason == "employee" else "M1", employee_grant_subject_id=91)
    load_target = AsyncMock(return_value=target)
    monkeypatch.setattr(switch_context, "load_switched_target", load_target)
    owner = {"subject_type": "EMPLOYEE", "subject_id": -91, "feishu_employee_id": 91, "employee_no": "M1",
        "management_role": "hrbp", "management_cycle_id": 1, "switch_session_id": call.session_id,
        "operator_user_id": 17, "identity_switch": asdict(call)}
    if reason is None:
        loaded = await batch.load_owner(db, owner)
        assert loaded.permission_codes == ("target.permission",)
        assert (loaded.management_role, loaded.management_cycle_id) == ("hrbp", 1)
        assert (loaded.operator_user_id, loaded.switch_session_id) == (17, call.session_id)
        load_target.assert_awaited_once_with(db, employee)
    else:
        with pytest.raises(HTTPException) as error:
            await batch.load_owner(db, owner)
        assert (error.value.status_code, error.value.detail) == (403, "REMINDER_OWNER_FORBIDDEN")
        if reason != "employee":
            load_target.assert_not_awaited()
    sender.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_owner_loader_uses_current_account_permissions_mapping(environment, monkeypatch):
    from app.performance import batch_reminders as batch
    from app.core import deps
    db, _, _ = environment
    db.get = AsyncMock(return_value=SimpleNamespace(is_active=True, display_name="当前姓名"))
    monkeypatch.setattr(deps, "user_has_op", AsyncMock(return_value=True))
    monkeypatch.setattr(batch, "load_active_authorization", AsyncMock(return_value=((), ("fresh.permission",))))
    mapping = AsyncMock(return_value="CURRENT")
    monkeypatch.setattr(batch, "resolve_performance_employee_no", mapping)
    current = await batch.load_owner(db, {"subject_type": "PORTAL_USER", "subject_id": 8, "management_role": "hrbp", "management_cycle_id": 1})
    assert current.permission_codes == ("fresh.permission",)
    assert current.display_name == "当前姓名" and current.management_role == "hrbp"
    assert current.effective_employee_no is None
    mapping.assert_awaited_once()


@pytest.mark.asyncio
async def test_batch_engine_claim_commits_dispatch_before_send_and_recovers_lost_claim(monkeypatch):
    from contextlib import asynccontextmanager
    from app.performance import batch_reminders as batch
    from app.scheduler import engine as engine_module
    from app.scheduler.models import JobRun
    order = []
    job = SimpleNamespace(id=37, kind=batch.KIND, business_id=91, enabled=True, payload={"state": "queued"})
    class Session:
        def __init__(self):
            self.info = {}
            self.run = None
        async def connection(self): return self
        async def scalar(self, query):
            if "pg_try_advisory_xact_lock" in str(query):
                order.append("claim")
                return True
            return job
        def add(self, value):
            if isinstance(value, JobRun):
                value.id = 5
                self.run = value
        async def flush(self): pass
        async def commit(self): order.append("commit")
        async def rollback(self): order.append("release")
        async def refresh(self, value): pass
    @asynccontextmanager
    async def factory(): yield Session()
    async def prepare(current, db, run_id):
        order.append("prepare")
        current.payload = {"state": "dispatching", "dispatch": [{"task_id": 1}]}
        return True
    async def handler(current, db, triggered_by):
        assert order[-1] == "commit"
        order.append("send")
        current.enabled = False
        return 1, "sent"
    monkeypatch.setattr(batch, "prepare_next", prepare)
    monkeypatch.setattr(engine_module, "get_handler", lambda kind: handler)
    engine = engine_module.SchedulerEngine(factory)
    run = await engine._run_reminder_batch(37, "cron")
    assert run.status == "success"
    assert order == ["claim", "prepare", "commit", "send", "commit", "release"]
    async def held(self, query): return False
    monkeypatch.setattr(Session, "scalar", held)
    order.clear()
    assert await engine._run_reminder_batch(37, "cron") is None
    assert order == []


@pytest.mark.asyncio
async def test_batch_status_only_owner_and_no_task_ids(environment, monkeypatch):
    from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine
    from app.performance import batch_reminders as batch, auth_context

    db, context, _ = environment
    context = replace(context, effective_employee_no="B", operator_user_id=9, switch_session_id="sw")
    owner = dict(subject_type=context.subject_type, subject_id=context.subject_id, operator_user_id=9,
                 switch_session_id="sw", management_role="hrbp", management_cycle_id=1, management_project_id=1)
    targets = ["E1", "E2", "A", "B", "REVOKED", "NEW"]
    payload = {"owner": owner, "request": batch_request().model_dump(mode="json"),
        "projects": [{"project_id": 1, "snapshot_id": 10, "employee_nos": targets[:-1]}],
        "state": "completed", "outcomes": [{"task_id": i, "status": status} for i, status in enumerate(
            ("success", "unknown", "success", "failed", "skipped", "preview_only"), 1)]}
    db.get = AsyncMock(return_value=SimpleNamespace(id=37, kind=batch.KIND, payload=payload))
    monkeypatch.setattr(auth_context, "resolve_trusted_performance_actor", AsyncMock(side_effect=lambda db, ctx, **kw:
        TrustedPerformanceActor("EMPLOYEE", "A" if ctx.subject_id == 9 else ctx.effective_employee_no)))
    projects = AsyncMock(return_value=[(db.project, set(targets) - {"REVOKED"})])
    monkeypatch.setattr(batch, "reminder_projects", projects)
    metadata = MetaData()
    snapshots = Table(PerformanceProjectMemberSnapshot.__tablename__, metadata, Column("id", Integer), Column("project_id", Integer))
    tasks = Table(PerformanceNodeTask.__tablename__, metadata, Column("id", Integer), Column("project_id", Integer),
                  Column("member_snapshot_id", Integer), Column("target_employee_no", String))
    with create_engine("sqlite://").begin() as conn:
        metadata.create_all(conn)
        conn.execute(snapshots.insert(), dict(id=10, project_id=1))
        conn.execute(tasks.insert(), [dict(id=i, project_id=1, member_snapshot_id=10, target_employee_no=no)
                                      for i, no in enumerate(targets, 1)])
        db.scalars = AsyncMock(side_effect=conn.scalars)
        response = await shared.project_management_reminder_request_status(37, context, db)
        assert projects.await_args.args[2].management_role == "hrbp"
        assert response["counts"] == {"success": 1, "failed": 0, "skipped": 0, "preview_only": 0, "unknown": 1}
        conn.execute(snapshots.insert(), dict(id=11, project_id=1))
        stale = await shared.project_management_reminder_request_status(37, context, db)
        assert not any(stale["counts"].values())
    assert "task_id" not in str(response)
    payload["owner"]["subject_id"] += 1
    with pytest.raises(HTTPException) as error:
        await shared.project_management_reminder_request_status(37, context, db)
    assert error.value.status_code == 404
