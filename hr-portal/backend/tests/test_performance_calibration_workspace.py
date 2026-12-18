from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import BigInteger, create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles, deregister
from sqlalchemy.orm import Session

from app.performance import calibration_workspace_service as workspace, calibration_completion_service as completion, projects_router as routes, models
from app.performance.projects_router import _effective_member_result as real_member_result
from tests.test_performance_user_authorization import AsyncDb


@pytest.fixture
def data(monkeypatch):
    compiles(JSONB, "sqlite")(lambda *_args, **_kwargs: "JSON")
    compiles(BigInteger, "sqlite")(lambda *_args, **_kwargs: "INTEGER")
    engine = create_engine("sqlite://")
    import json
    connection = engine.raw_connection()
    connection.create_function("jsonb_typeof", 1, lambda value: "array" if isinstance(json.loads(value), list) else "object")
    connection.close()
    tables = [model.__table__ for model in (models.PerformanceCycle, models.PerformanceProject, models.PerformanceProjectNodeSnapshot, models.PerformanceProjectMemberSnapshot, models.PerformanceAuthorizationSnapshot, models.PerformanceAuthorizationSnapshotPerson, models.PerformanceProjectMember, models.PerformanceNodeTask, models.PerformanceNodeTaskAuthorization, models.PerformanceResultReconsideration, models.PerformanceAuditEvent)]
    models.PerformanceProject.metadata.create_all(engine, tables=tables)
    session = Session(engine, expire_on_commit=False)
    actor = SimpleNamespace(actor_type="EMPLOYEE", actor_ref="H")
    rule = lambda identity: {"rule_id": identity, "scope": "PROJECT_ALL", "subject_type": "PERSON", "operator": "INCLUDE", "allow_authorize": True, "subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["H"]}]}]}
    projects, nodes, tasks = [], [], []
    for project_id in (1, 2):
        rules = [rule("a"), rule("b")]
        project = models.PerformanceProject(id=project_id, project_ref=f"project-{project_id}", cycle_ref="c", name=f"项目{project_id}", status="STARTED", settings={})
        phases = [{"phase_id": phase, "rule_sources": [{"rule_id": item["rule_id"], "rule": item} for item in rules], "assignments": [{"handler_ref": "H", "employee_no": employee, "allow_authorize": True, "source_rule_ids": ["a", "b"] if employee == "E1" else ["a"]} for employee in ("E1", "E2")]} for phase in ("p1", "p2")]
        node = models.PerformanceProjectNodeSnapshot(id=project_id * 10, project_id=project_id, node_id="cal", node_type="calibration", name="校准", node_order=2, config={"calibration": {"role_code": "assessment.calibrator", "phases": phases}})
        snapshot = models.PerformanceProjectMemberSnapshot(id=project_id * 100, project_id=project_id, cycle_ref="c", snapshot_version=1, source_snapshot_id=1)
        session.add_all([project, node, snapshot])
        for phase in phases:
            for employee in ("E1", "E2"):
                task = models.PerformanceNodeTask(id=len(tasks) + 1, project_id=project_id, cycle_ref="c", member_snapshot_id=snapshot.id, node_snapshot_id=node.id, target_employee_no=employee, handler_ref="H", phase_id=phase["phase_id"], task_kind="calibration", status="pending", answers={})
                tasks.append(task)
                session.add(task)
        for employee in ("E1", "E2"):
            session.add(models.PerformanceProjectMember(snapshot_id=snapshot.id, employee_no=employee, display_name=employee))
        projects.append(project); nodes.append(node)
    session.add(models.PerformanceAuthorizationSnapshot(id=1, cycle_ref="c", status="LOCKED"))
    session.add_all([models.PerformanceAuthorizationSnapshotPerson(id=index, snapshot_id=1, employee_no=employee, display_name=f"姓名{employee}") for index, employee in enumerate(("E1", "E2", "H", "SECRET"), 1)])
    session.commit()
    db = AsyncDb(session)
    from app.performance import self_exclusion
    monkeypatch.setattr(self_exclusion, "resolve_performance_viewers", AsyncMock(side_effect=lambda *_: {actor.actor_ref}))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(side_effect=lambda *_args, **_kwargs: actor))
    monkeypatch.setattr(routes, "_self_summary_task", AsyncMock(side_effect=lambda identity, *_args, **_kwargs: (session.get(models.PerformanceNodeTask, identity), nodes[0])))
    monkeypatch.setattr(routes, "_get_cycle", AsyncMock(return_value=SimpleNamespace(cycle_ref="c")))
    monkeypatch.setattr(routes, "_task_window", lambda *_args: (None, None))
    monkeypatch.setattr(routes, "_self_summary_template", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "build_self_summary_schema", lambda *_args: [{"id": "s", "fields": [{"id": "grade", "type": "rating", "label": "评级", "options": [{"id": "A", "code": "A", "label": "A"}]}]}])
    monkeypatch.setattr(routes, "_effective_member_result", AsyncMock(return_value={"answers": {"grade": "A"}, "shared_state": {"revision": 1}}))
    monkeypatch.setattr(routes, "_sync_automatic_openings", AsyncMock())
    yield SimpleNamespace(db=db, session=session, actor=actor, projects=projects, nodes=nodes, tasks=tasks)
    session.close(); engine.dispose(); deregister(JSONB); deregister(BigInteger)


@pytest.fixture
def formal_results(data):
    data.session.add(models.PerformanceProjectNodeSnapshot(id=91, project_id=1, node_id="final", node_type="evaluation", name="终评", node_order=1, config={"template": {"include_final_result": True}}))
    data.session.commit()
    return {member.employee_no: member for member in data.session.scalars(select(models.PerformanceProjectMember).where(models.PerformanceProjectMember.snapshot_id == 100))}


def test_self_calibration_excludes_pairs_per_phase_and_incremental_source():
    from app.performance.calibration_service import calibration_skipped_for_self, extend_calibration_member, resolve_calibration

    def rule(identity, *handlers):
        return {"rule_id": identity, "scope": "PROJECT_ALL", "subject_groups": [{"conditions": [
            {"field": "employee", "operator": "INCLUDE", "values": list(handlers)}]}]}

    phases = [{"phase_id": "one", "rules": [rule("a", "A")]}]
    flow = {"node_settings": {"cal": {"calibration": {"phases": phases}}}}
    people = {employee: SimpleNamespace() for employee in ("A", "C", "D")}
    node = SimpleNamespace(node_id="cal", node_type="calibration", config={})
    first = resolve_calibration({"node_id": "cal"}, flow, people, ["A"], require_complete=True)
    node.config = {"calibration": first}
    assert first["phases"][0]["assignments"] == []
    assert calibration_skipped_for_self(node, "A") and not calibration_skipped_for_self(node, "D")
    assert routes._previous_finished("A", node, []) and not routes._previous_finished("D", node, [])
    phases.append({"phase_id": "two", "rules": [rule("b", "A", "C"), rule("c", "C")]})
    frozen = resolve_calibration({"node_id": "cal"}, flow, people, ["D"], require_complete=True)
    node.config = {"calibration": frozen}
    added, delta = extend_calibration_member(node, flow, people, ["D"], "A")
    assert delta[0]["assignments"] == []
    assert [(row["handler_ref"], row["employee_no"], row["source_rule_ids"]) for row in delta[1]["assignments"]] == [("C", "A", ["b", "c"])]
    assert not calibration_skipped_for_self(SimpleNamespace(config={"calibration": added}), "A")
    assert all(item["handler_ref"] != item["employee_no"] for phase in added["phases"] for source in phase["rule_sources"] for item in source["assignments"])
    phases[0]["rules"] = []
    with pytest.raises(ValueError, match="校准规则"):
        resolve_calibration({"node_id": "cal"}, flow, people, ["A"], require_complete=True)


@pytest.mark.asyncio
async def test_started_calibration_preview_omits_hidden_unassigned_and_internal_markers(data, monkeypatch):
    from app.performance.project_service import PerformanceProjectService
    service = PerformanceProjectService(data.db)
    project = data.projects[0]
    monkeypatch.setattr(service, "serialize", lambda *_: {})
    monkeypatch.setattr(service, "_validate_payload", lambda *_: (None, None, None, {}))
    monkeypatch.setattr(service, "project_audience", AsyncMock(return_value=([], [SimpleNamespace(employee_no=no) for no in ("E1", "E2", "SECRET")], [])))
    frozen = deepcopy(data.nodes[0].config)
    source = frozen["calibration"]["phases"][0]["rule_sources"][0]
    source.update(self_excluded=["SECRET"], assignments=[{"employee_no": "E1"}, {"employee_no": "E2"}])
    data.nodes[0].config = frozen
    data.session.commit()
    result = (await service.calibration_preview(project, {}, excluded={"SECRET", "E1"}))["cal"]
    assert result["assigned_count"] == result["evaluated_count"] == 1
    assert result["unassigned_count"] == 0 and "self_excluded" not in str(result)
    assert "E1" not in str(result) and "SECRET" not in str(result)
    assert source["self_excluded"] == ["SECRET"] and len(source["assignments"]) == 2


@pytest.mark.asyncio
async def test_switched_calibration_cannot_complete_operator_task_or_read_scope_names(data, monkeypatch):
    from app.performance import self_exclusion
    snapshot = deepcopy(data.nodes[0].config)
    rule = snapshot["calibration"]["phases"][0]["rule_sources"][0]["rule"]
    rule.update(scope="RULE", scope_groups=[{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["E1", "E2"]}]}])
    data.nodes[0].config = snapshot
    data.session.commit()
    original = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    switched = object()
    monkeypatch.setattr(self_exclusion, "resolve_performance_viewers", AsyncMock(side_effect=lambda db, context, cycle: {"H", "E1"} if context is switched else {"H"}))
    result = await workspace.list_scopes(data.db, 1, switched)
    assert result["pending_member_count"] == 2 and len(result["tasks"]) == 4
    row = result["tasks"][0]
    assert row["member_count"] == 1 and "E1" not in str(row)
    assert rule["scope_groups"][0]["conditions"][0]["values"] == ["E1", "E2"]
    with pytest.raises(HTTPException) as denied:
        await workspace.resolve_scope(data.db, 1, "cal", original[1]["scope_key"], switched)
    assert denied.value.status_code == 404
    payload = routes.CalibrationCompletionPayload(node_id="cal", phase_id="p1", scope_key=row["scope_key"])
    preview = await completion.preview_completion(data.db, 1, payload, switched)
    assert preview["total_count"] == 1
    await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**payload.model_dump(), scope_version=preview["scope_version"]), switched)
    assert data.tasks[0].calibration_completed_at is None and data.tasks[1].calibration_completed_at is not None
    direct = await completion.preview_completion(data.db, 1, payload, None)
    assert direct["total_count"] == 2 and direct["completed_count"] == 1 and not direct["completed"]


@pytest.mark.asyncio
async def test_multiple_projects_phases_and_rules_have_distinct_scopes(data, monkeypatch):
    original_execute = data.db.execute
    queries = 0
    async def counted(statement):
        nonlocal queries
        queries += 1
        return await original_execute(statement)
    monkeypatch.setattr(data.db, "execute", counted)
    result = await workspace.list_scopes(data.db, 1, None)
    assert len(result["tasks"]) == 8
    assert queries == 5
    assert len({item["scope_key"] for item in result["tasks"]}) == 8
    assert [item["task_number"] for item in result["tasks"]] == list(range(1, 9))
    assert result["pending_member_count"] == 4
    assert [item["member_count"] for item in result["tasks"]] == [2, 1, 2, 1] * 2
    assert all(item["status"] == "pending" for item in result["tasks"])
    assert all(item["people_options"] for item in result["tasks"])
    assert all("SECRET" not in {person["employee_no"] for person in item["people_options"]} for item in result["tasks"])
    routes._self_summary_task.assert_not_awaited()
    data.actor.actor_ref = "OUTSIDER"
    assert (await workspace.list_scopes(data.db, 1, None))["tasks"] == []


@pytest.mark.asyncio
async def test_list_scopes_reads_only_referenced_snapshot_names_in_first_seen_order(data, monkeypatch):
    person = models.PerformanceAuthorizationSnapshotPerson
    data.session.add(models.PerformanceAuthorizationSnapshot(id=2, cycle_ref="other", status="LOCKED"))
    for identity, source in ((101, 2), (102, 1)):
        data.session.add(models.PerformanceProjectMemberSnapshot(id=identity, project_id=1, cycle_ref="c", snapshot_version=identity, source_snapshot_id=source))
    for employee in ("H", "B_ONLY", "E2", "SECRET"):
        data.session.add(person(snapshot_id=2, employee_no=employee, display_name=f"B-{employee}"))
    for task in (data.tasks[1], data.tasks[3]):
        task.member_snapshot_id = 101
    data.session.add(models.PerformanceNodeTask(project_id=1, cycle_ref="c", member_snapshot_id=102, node_snapshot_id=10, target_employee_no="E1", handler_ref="H", phase_id="p1", task_kind="calibration", status="pending"))
    config = deepcopy(data.nodes[0].config)
    for phase in config["calibration"]["phases"]:
        phase["rule_sources"][0]["rule"]["scope_groups"] = [{"conditions": [{"field": "person", "values": ["B_ONLY", "MISSING"]}]}]
    data.nodes[0].config = config
    config = deepcopy(data.nodes[1].config)
    config["calibration"]["phases"][0]["rule_sources"][0]["rule"]["subject_groups"][0]["conditions"][0]["values"].append("SECRET")
    data.nodes[1].config = config
    data.session.commit()

    name_reads = []
    execute = data.db.execute
    async def capture(statement):
        rows = await execute(statement)
        if person.__tablename__ in str(statement):
            frozen = rows.freeze()
            name_reads.append(frozen().all())
            return frozen()
        return rows
    monkeypatch.setattr(data.db, "execute", capture)
    context = SimpleNamespace(management_role="manager")
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(side_effect=lambda _, project, *args: {"E1", "E2"} if project.id == 1 else set()))
    rows = (await workspace.list_scopes(data.db, 1, context))["tasks"]
    assert [(row["phase_id"], row["source_rule_id"]) for row in rows] == [("p1", "a"), ("p1", "b"), ("p2", "a"), ("p2", "b")]
    assert [[(p["employee_no"], p["display_name"]) for p in row["people_options"]] for row in rows] == [
        [("E1", "姓名E1"), ("E2", "姓名E2"), ("H", "姓名H"), ("B_ONLY", "B-B_ONLY")],
        [("E1", "姓名E1"), ("H", "姓名H")],
        [("E1", "姓名E1"), ("E2", "B-E2"), ("H", "B-H"), ("B_ONLY", "B-B_ONLY")],
        [("E1", "姓名E1"), ("H", "姓名H")],
    ]
    assert len(name_reads) == 1
    assert len(name_reads[0]) == 6
    assert sorted(row[:3] for row in name_reads[0]) == sorted([(1, e, f"姓名{e}") for e in ("E1", "E2", "H")] + [(2, e, f"B-{e}") for e in ("E2", "H", "B_ONLY")])
    routes._project_data_scope.side_effect = HTTPException(403)
    assert await workspace.list_scopes(data.db, 1, context) == {"tasks": [], "pending_member_count": 0}
    assert len(name_reads) == 1
    await workspace.list_scopes(data.db, 1, None)
    assert len(name_reads) == 2
    assert {(row.snapshot_id, row.employee_no) for row in name_reads[1]} == {
        (row.snapshot_id, row.employee_no) for row in name_reads[0]
    } | {(1, "SECRET")}


@pytest.mark.asyncio
async def test_home_scope_avatars_only_for_visible_frozen_employee_conditions(data, monkeypatch):
    for project, node in zip(data.projects, data.nodes):
        config = deepcopy(node.config)
        for phase in config['calibration']['phases']:
            values = ['E1', 'E2', 'MISSING'] if project.id == 1 and phase['phase_id'] == 'p1' else ['SECRET']
            source = phase['rule_sources'][0]
            source['rule'] = {**source['rule'], 'scope': 'RULE', 'scope_groups': [{'conditions': [
                {'field': 'employee', 'operator': 'INCLUDE', 'values': values},
            ]}]}
        node.config = config
    data.tasks[2].calibration_completed_at = datetime.now(UTC)
    people = models.PerformanceAuthorizationSnapshotPerson
    for person in data.session.scalars(select(people).where(people.employee_no.in_(['E1', 'E2']))):
        person.display_name = '同名'
    data.session.commit()
    frozen = deepcopy(data.nodes[0].config)
    avatars = AsyncMock(return_value={'E1': {'avatar_url': '/avatar/1'}, 'E2': {'avatar_fallback_text': '乙'}})
    monkeypatch.setattr('app.people_avatar.load_avatar_fields', avatars)
    scope = AsyncMock(side_effect=lambda _, project, *args: {'E1', 'E2'} if project.id == 1 else set())
    monkeypatch.setattr(routes, '_project_data_scope', scope)
    context = SimpleNamespace(management_role='manager')
    async def home():
        return (await routes.review_calibration_tasks(1, context, data.db))['tasks']

    rows = await home()
    avatars.assert_awaited_once_with(data.db, employee_nos={'E1', 'E2'}, portal_user_ids=set())
    assert {row['project_id'] for row in rows} == {1}
    assert rows[2]['history_ambiguous']
    assert rows[0]['people_options'] == [
        {'employee_no': 'E1', 'display_name': '同名', 'avatar_url': '/avatar/1'},
        {'employee_no': 'E2', 'display_name': '同名', 'avatar_fallback_text': '乙'},
        {'employee_no': 'H', 'display_name': '姓名H'},
    ]
    assert all('avatar_url' not in p and 'avatar_fallback_text' not in p for row in rows[1:] for p in row['people_options'])
    avatars.return_value = {'E1': {'avatar_url': '/avatar/new'}}
    assert (await home())[0]['people_options'][0]['avatar_url'] == '/avatar/new'
    assert data.nodes[0].config == frozen
    avatars.reset_mock()
    scope.side_effect = HTTPException(403)
    assert await home() == []
    avatars.assert_not_awaited()


@pytest.mark.asyncio
async def test_complete_rule_is_independent_locks_final_and_all_completion_waits(data):
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    selected = rows[0]
    payload = routes.CalibrationCompletionPayload(node_id="cal", phase_id="p1", scope_key=selected["scope_key"])
    preview = await completion.preview_completion(data.db, 1, payload, None)
    confirmed = await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**payload.model_dump(), scope_version=preview["scope_version"]), None)
    assert confirmed["completed"]
    first = data.tasks[0].calibration_completed_at
    data.session.expire_all()
    updated = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    assert [item["status"] for item in updated] == ["completed", "pending", "pending", "pending"] + ["pending"] * 4
    task = data.session.get(models.PerformanceNodeTask, 1)
    assert task.calibration_completed_at is not None
    assert workspace.rule_completed(task, "a") and not workspace.rule_completed(task, "b")
    assert not routes._previous_finished("E1", data.nodes[0], [task])
    final = SimpleNamespace(project_id=1, cycle_ref="c", member_snapshot_id=100, target_employee_no="E1")
    final_node = SimpleNamespace(config={"template": {"include_final_result": True}})
    assert await routes._final_result_locked(final, final_node, data.db)
    assert not await routes._final_result_locked(task, data.nodes[0], data.db)
    await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**payload.model_dump(), scope_version=preview["scope_version"]), None)
    assert task.calibration_completed_at == first
    assert len(data.session.scalars(select(models.PerformanceAuditEvent)).all()) == 1
    other = routes.CalibrationCompletionPayload(node_id="cal", phase_id="p1", scope_key=rows[1]["scope_key"])
    check = await completion.preview_completion(data.db, 1, other, None)
    await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**other.model_dump(), scope_version=check["scope_version"]), None)
    assert routes._previous_finished("E1", data.nodes[0], [task])
    assert task.status == "pending" and task.submitted_at is None and task.answers == {}


@pytest.mark.asyncio
async def test_forged_or_cross_context_scope_never_falls_back(data):
    key = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]["scope_key"]
    for project_id, node_id, scope, phase in [(2, "cal", key, None), (1, "wrong", key, None), (1, "cal", "forged", None), (1, "cal", key, "p2")]:
        with pytest.raises(HTTPException) as error:
            await workspace.resolve_scope(data.db, project_id, node_id, scope, None, phase_id=phase)
        assert error.value.status_code == 404
    data.actor.actor_ref = "OTHER"
    with pytest.raises(HTTPException) as denied:
        await completion.preview_completion(data.db, 1, routes.CalibrationCompletionPayload(node_id="cal", scope_key=key), None)
    assert denied.value.status_code == 404
    assert all(task.calibration_completed_at is None for task in data.tasks)


def grant(data, identity, task_id, recipient, parent=None, source="a", mode="NONE", readonly=False):
    record = models.PerformanceNodeTaskAuthorization(id=identity, project_id=1, cycle_ref="c", task_id=task_id, authorization_type="AUTHORIZE", grantor_employee_no="H", recipient_employee_no=recipient, status="ACTIVE", read_only=readonly, authorization_settings={"source_rule_id": source, "distribution_mode": mode, **({"parent_authorization_id": parent} if parent else {})})
    data.session.add(record)
    return record


@pytest.fixture
def management_calibration_reminders(data, monkeypatch):
    from uuid import uuid4
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.performance import batch_reminders as batch
    from app.performance.auth_context import PerformanceAccessContext
    from app.scheduler.models import ScheduledJob

    db, project, task = data.db, data.projects[0], data.tasks[0]
    grant(data, 81, task.id, "SECRET")
    grant(data, 82, task.id, "E2")
    grant(data, 83, task.id, "E1", readonly=True)
    data.tasks[2].revoked_at = datetime.now(UTC)
    data.session.commit()
    ScheduledJob.__table__.create(data.session.get_bind())
    db.info = data.session.info
    manager = PerformanceAccessContext(subject_type="PORTAL_USER", subject_id=8, display_name="项目管理员",
        account_type=None, portal_entry_permissions=(), role_grants=(), permission_codes=())
    monkeypatch.setattr(routes, "_managed_completion_projects", AsyncMock(return_value=[(project, None)]))
    monkeypatch.setattr(batch, "load_owner", AsyncMock(return_value=manager))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"other": []}))
    monkeypatch.setattr(routes, "resolve_subject_visibility_role", AsyncMock(return_value="other"))
    monkeypatch.setattr(routes, "hydrate_task_people_rows", AsyncMock())
    monkeypatch.setattr(routes, "hydrate_avatar_bindings", AsyncMock())
    monkeypatch.setattr("app.integrations.feishu.notification_service._global_delivery_mode", AsyncMock(return_value="normal"))
    monkeypatch.setattr(routes, "deliverable_performance_employees", AsyncMock(return_value={"H", "E1", "E2", "SECRET"}))
    send = AsyncMock(return_value=(True, None, None))
    monkeypatch.setattr(routes, "_send_performance_task_reminder", send)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_performance_access_context] = lambda: manager
    app.dependency_overrides[routes.get_session] = lambda: db

    async def finish(person, rule):
        data.actor.actor_ref = person
        rows = (await workspace.list_scopes(db, 1, None))["tasks"]
        row = next(r for r in rows if r["project_id"] == project.id and r["phase_id"] == "p1" and r["source_rule_id"] == rule)
        payload = routes.CalibrationCompletionPayload(node_id="cal", phase_id="p1", scope_key=row["scope_key"])
        preview = await completion.preview_completion(db, project.id, payload, None)
        await completion.confirm_completion(db, project.id, routes.CalibrationCompletionConfirmPayload(
            **payload.model_dump(), scope_version=preview["scope_version"]), None)
        data.session.expire_all()
        data.actor.actor_ref = "MANAGER"

    async def listed(employee="E1"):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/performance/project-management/reminder-people", params={
                "cycle_id": 1, "node_key": "calibration", **({"employee_no": employee} if employee else {})})
        assert response.status_code == 200
        return response.json()

    async def queue(ids, employee="E1"):
        request = batch.ReminderRequest(cycle_id=1, node_key="calibration", skip_recently_reminded=False,
            request_id=uuid4(), selection={"is_select_all": False, "selected_task_ids": ids,
                "deselected_task_ids": [], "employee_no": employee})
        return await db.get(ScheduledJob, await batch.accept_request(request, manager, db))

    data.actor.actor_ref = "MANAGER"
    return SimpleNamespace(db=db, task=task, send=send, finish=finish, listed=listed, queue=queue)


@pytest.mark.asyncio
async def test_management_calibration_reminder_people_after_grade_submission(management_calibration_reminders):
    scene = management_calibration_reminders
    scene.task.status, scene.task.submitted_at = "completed", datetime.now(UTC)
    await scene.db.commit()

    async def assert_targets(*people):
        page = await scene.listed()
        assert page["total"] == page["selectable_count"] == len(page["items"]) == int(bool(people))
        if people:
            row, = page["items"]
            assert row["task_id"] == row["aggregate_task_id"] == scene.task.id and row["selectable"]
            expected_names = {f"姓名{person}" for person in people}
            assert set(row["reminder_target"].split("、")) == expected_names
            assert {p["display_name"] for p in row["reminder_targets"]} == expected_names

    await assert_targets("H", "SECRET", "E2")
    await scene.finish("H", "a")
    await assert_targets("H", "SECRET", "E2")
    await scene.finish("H", "b")
    await assert_targets("SECRET", "E2")
    await scene.finish("SECRET", "a")
    await assert_targets("E2")
    await scene.finish("E2", "a")
    await assert_targets()
    scene.send.assert_not_awaited()


@pytest.mark.asyncio
async def test_management_calibration_sync_remind_only_unfinished_handler(management_calibration_reminders):
    scene = management_calibration_reminders
    await scene.finish("H", "a")
    await scene.finish("H", "b")
    await scene.finish("SECRET", "a")
    scene.task.status, scene.task.submitted_at = "completed", datetime.now(UTC)
    await scene.db.commit()
    payload = routes.CycleReminderTasksPayload(cycle_id=1, node_key="calibration", task_ids=[scene.task.id], skip_recently_reminded=False)
    result = await routes.project_management_remind(payload, SimpleNamespace(management_role="project_admin"), scene.db)
    assert result["accepted_task_ids"] == [scene.task.id]
    assert [call.args[0].handler_ref for call in scene.send.await_args_list] == ["E2"]


@pytest.mark.asyncio
@pytest.mark.parametrize("finish_last", [False, True], ids=["send-remaining", "skip-all-completed"])
async def test_management_calibration_reminder_rechecks_each_handler_at_dispatch(management_calibration_reminders, finish_last):
    from app.performance import batch_reminders as batch

    scene = management_calibration_reminders
    row, = (await scene.listed())["items"]
    selected_id = row["task_id"]
    job = await scene.queue([selected_id])
    assert await batch.prepare_next(job, scene.db, run_id=1)
    await scene.db.commit()
    await scene.finish("H", "a")
    await scene.finish("H", "b")
    await scene.finish("SECRET", "a")
    if finish_last:
        await scene.finish("E2", "a")
    remaining = [] if finish_last else ["E2"]
    scene.send.assert_not_awaited()
    processed, _ = await batch.dispatch(job, scene.db)
    assert [call.args[0].handler_ref for call in scene.send.await_args_list] == remaining
    assert processed == len(remaining)
    assert job.payload["outcomes"] == [{"task_id": selected_id, "status": "skipped" if finish_last else "success"}]


@pytest.mark.asyncio
async def test_management_calibration_reminder_regroups_diverging_claims(data, management_calibration_reminders):
    from app.performance import batch_reminders as batch

    scene = management_calibration_reminders
    first, second = data.tasks[:2]
    grant(data, 84, second.id, "SECRET")
    grant(data, 85, second.id, "E2")
    data.tasks[3].revoked_at = datetime.now(UTC)
    await scene.db.commit()
    selected = [row["task_id"] for row in (await scene.listed(None))["items"]]
    assert set(selected) == {first.id, second.id}
    job = await scene.queue(selected, None)
    assert await batch.prepare_next(job, scene.db, run_id=1)
    assert {claim["task_id"] for claim in job.payload["dispatch"]} == set(selected)
    await scene.db.commit()

    await scene.finish("H", "a")
    assert (await batch.dispatch(job, scene.db))[0] == 1
    outcome, = job.payload["outcomes"]
    assert outcome["status"] == "success"
    assert await batch.prepare_next(job, scene.db, run_id=2)
    assert job.payload["dispatch"] == [{"task_id": (set(selected) - {outcome['task_id']}).pop()}]
    await scene.db.commit()
    assert (await batch.dispatch(job, scene.db))[0] == 1
    assert not await batch.prepare_next(job, scene.db, run_id=3)
    assert job.payload["state"] == "completed"
    assert sorted((row["task_id"], row["status"]) for row in job.payload["outcomes"]) == [(first.id, "success"), (second.id, "success")]
    assert sorted((call.args[0].id, call.args[0].handler_ref) for call in scene.send.await_args_list) == [
        (first.id, "E2"), (first.id, "H"), (first.id, "SECRET"), (second.id, "E2"), (second.id, "SECRET")]


@pytest.fixture
def delegation_notices(data, monkeypatch):
    from app.performance import notification_delegation as notices

    cycle = SimpleNamespace(id=1, cycle_ref="c", name="年度周期",
        start_at=datetime(2026, 11, 1, 16, tzinfo=UTC), end_at=datetime(2027, 1, 1, 16, tzinfo=UTC))
    data.session.add(models.PerformanceAuthorizationSnapshotPerson(snapshot_id=1, employee_no="PARENT", display_name="姓名PARENT"))
    monkeypatch.setattr(notices, "_cycle", AsyncMock(return_value=cycle))
    send = AsyncMock()
    monkeypatch.setattr(notices, "enqueue", send)

    async def get(model, identity, **kwargs):
        return data.session.get(model, identity, **kwargs)

    monkeypatch.setattr(data.db, "get", get)
    return notices, send


@pytest.mark.asyncio
@pytest.mark.parametrize("nested,notify,self_grant", [(False, True, False), (True, True, False), (True, False, False), (True, True, True)])
async def test_calibration_assisted_grant_uses_direct_parent_scope(data, delegation_notices, nested, notify, self_grant):
    notices, send = delegation_notices
    send.return_value = True
    project, node, task = data.projects[0], data.nodes[0], data.tasks[0]
    root = grant(data, 81, task.id, "PARENT") if nested else None
    parent = "PARENT" if root else "H"
    record = grant(data, 82, task.id, "SECRET", parent=root.id if root else None)
    record.grantor_employee_no = parent if self_grant else "ADMIN"
    record.authorization_settings = {**record.authorization_settings, "notify_original": notify}
    data.session.commit()
    now = datetime.now(UTC)
    queued = await notices.enqueue_delegation_created(data.db, project, node, task, record, "操作人", now=now)
    cards = {call.args[1]: call for call in send.await_args_list}
    assert cards["cal_authorized"].args[3] == "SECRET"
    assert ("Ta" if self_grant else "姓名" + parent) in cards["cal_authorized"].args[5]
    assert bool(queued) == (notify and not self_grant)
    if not queued:
        assert set(cards) == {"cal_authorized"}
        return
    card = cards["cal_parent_granted"]
    key = workspace.scope_key(project, node, task.phase_id, "H", "a", [root] if root else [])
    assert card.args[3:6] == (parent, "校准任务授权提醒", "操作人 将你校准任务中的部分人员授权给 姓名SECRET 校准。")
    assert f"calibration_scope={key}" in card.args[6] and card.kwargs["due_at"] == now
    assert await notices.guard_allows(data.db, parent, card.kwargs["guard"])
    assert not await notices.guard_allows(data.db, "SECRET", card.kwargs["guard"])


@pytest.mark.asyncio
async def test_calibration_assisted_delayed_parent_card_updates_one_queue_row(data, delegation_notices, monkeypatch):
    from datetime import timedelta
    from app.performance.lifecycle_notifications import enqueue

    notices, _ = delegation_notices
    monkeypatch.setattr(notices, "enqueue", enqueue)
    now = datetime.now(UTC)
    start = now + timedelta(days=1)
    end = start + timedelta(days=2)
    monkeypatch.setattr(routes, "_task_window", lambda *_: (start, end))
    table = models.PerformanceLifecycleNotification
    table.__table__.create(data.session.get_bind())
    project, node = data.projects[0], data.nodes[0]
    grants = []
    for task, no in zip(data.tasks[:2], ("E2", "SECRET")):
        record = grant(data, 81 + len(grants), task.id, no)
        record.grantor_employee_no = "ADMIN"
        record.authorization_settings = {**record.authorization_settings, "notify_original": True}
        grants.append(record)
        data.session.commit()
        assert await notices.enqueue_delegation_created(data.db, project, node, task, record, "操作人", now=now)
        data.session.commit()
    card = data.session.scalars(select(table).where(table.kind == "cal_parent_granted")).one()
    assert card.recipient == "H" and card.due_at.replace(tzinfo=UTC) == start
    assert card.payload["body"].count("姓名E2") == card.payload["body"].count("姓名SECRET") == 1
    assert not await notices.guard_allows(data.db, "H", card.payload["guard"])
    grants[0].status = "REVOKED"
    data.session.commit()
    payload, due, expiry = await notices.refresh_calibration_grant(data.db, "H", card.payload, start)
    assert due == start and expiry == start + timedelta(days=7)
    assert payload["guard"]["items"] == [[data.tasks[1].id, grants[1].id]]
    assert "姓名E2" not in payload["body"] and "姓名SECRET" in payload["body"]
    assert await notices.refresh_calibration_grant(data.db, "H", card.payload, expiry) is None
    grants[1].status = "REVOKED"
    data.session.commit()
    assert await notices.refresh_calibration_grant(data.db, "H", card.payload, start) is None


@pytest.mark.asyncio
async def test_calibration_operation_merges_grant_and_revoke_per_receiver(data, delegation_notices, monkeypatch):
    from app.performance.lifecycle_notifications import enqueue
    from datetime import timedelta

    notices, _ = delegation_notices
    monkeypatch.setattr(notices, 'enqueue', enqueue)
    now = datetime.now(UTC)
    monkeypatch.setattr(routes, '_task_window', lambda *_: (now - timedelta(days=1), now + timedelta(days=1)))
    table = models.PerformanceLifecycleNotification
    table.__table__.create(data.session.get_bind())
    project, node = data.projects[0], data.nodes[0]
    actor = SimpleNamespace(actor_type='EMPLOYEE', actor_ref='ADMIN')
    grants = []
    for index, task in enumerate(data.tasks[:2]):
        record = grant(data, 81 + index, task.id, 'SECRET')
        record.grantor_employee_no = 'ADMIN'
        record.authorization_settings = {**record.authorization_settings, 'notify_original': True}
        grants.append(record)
        data.session.commit()
        await notices.enqueue_delegation_created(data.db, project, node, task, record, '操作人', now=now, operation=('grant', index == 1))
        data.session.commit()
        cards = data.session.scalars(select(table)).all()
        assert len(cards) == 2
        assert all(len(c.payload['guard']['items']) == index + 1 for c in cards)
        assert all((c.due_at.replace(tzinfo=UTC) > now) == (index == 0) for c in cards)
    card = next(c for c in cards if c.kind == 'cal_authorized')
    refreshed, *_ = await notices.refresh_calibration_grant(data.db, 'SECRET', card.payload, now)
    assert '待校准人数： 2 人' in refreshed['body']
    for index, (task, record) in enumerate(zip(data.tasks, grants)):
        previous = await notices.capture_delegation_revoke(data.db, project, node, task)
        record.status, record.revoked_by_employee_no, record.revoked_at = 'REVOKED', 'ADMIN', now
        await notices.enqueue_delegation_revoked(data.db, actor, [(project, node, task, record, previous)], now, '操作人', operation=('revoke', index == 1))
        data.session.commit()
    cards = data.session.scalars(select(table)).all()
    assert len(cards) == 4
    assert {c.kind for c in cards} == {'cal_authorized', 'cal_parent_granted', 'cal_auth_revoked', 'cal_parent_revoked'}
    assert all(len(c.payload['guard']['items']) == 2 for c in cards)
    assert await notices.refresh_calibration_grant(data.db, 'SECRET', card.payload, now) is None
    from app.performance.lifecycle_notifications import _allowed
    revoked = next(c for c in cards if c.kind == 'cal_auth_revoked')
    assert await _allowed(data.db, revoked, now)
    assert '本次撤销：2 人' in revoked.payload['body']
    grant(data, 83, data.tasks[0].id, 'SECRET')
    data.session.commit()
    assert await _allowed(data.db, revoked, now)
    assert '本次撤销：1 人' in revoked.payload['body']
    assert '本次撤销：2 人' not in revoked.payload['body']


@pytest.mark.asyncio
async def test_delegation_notices_delay_calibration_and_recount_revoked_rows(data, delegation_notices, monkeypatch):
    notices, send = delegation_notices
    project, node, task, other = data.projects[0], data.nodes[0], *data.tasks[:2]
    now = datetime(2026, 12, 11, 2, tzinfo=UTC)
    start = now.replace(hour=3)
    monkeypatch.setattr(routes, "_task_window", lambda *_args: (start, start.replace(hour=4)))
    first = grant(data, 81, task.id, "SECRET")
    second = grant(data, 82, other.id, "SECRET")
    data.session.commit()
    await notices.enqueue_delegation_created(data.db, project, node, task, first, now=now)
    args, kwargs = send.await_args
    assert args[1] == "cal_authorized" and args[3] == "SECRET"
    assert "待校准人数： 2 人" in args[5]
    assert args[6] == "/performance/review?cycle_id=1&project_id=1&node=cal"
    assert kwargs["due_at"] == start
    assert kwargs["guard"]["items"] == [[task.id, first.id], [other.id, second.id]]
    before = await notices.capture_delegation_revoke(data.db, project, node, task)
    first.status = "REVOKED"
    await notices.enqueue_delegation_revoked(data.db, data.actor, [(project, node, task, first, before)], now)
    assert send.await_count == 1
    refreshed, starts_at, _expires = await notices.refresh_calibration_grant(
        data.db, "SECRET", {"body": args[5], "guard": kwargs["guard"]}, start,
    )
    assert starts_at == start and "待校准人数： 1 人" in refreshed["body"]
    assert refreshed["guard"]["items"] == [[other.id, second.id]]


@pytest.mark.asyncio
@pytest.mark.parametrize("nested,notify,self_revoke,window", [
    (False, True, False, "started"), (True, True, False, "started"), (True, False, False, "started"),
    (True, None, False, "started"), (True, True, True, "started"), (True, True, False, "future"),
    (True, True, False, "expired"),
])
async def test_calibration_assisted_revoke_only_notifies_direct_parent_and_lost_people(
        data, delegation_notices, monkeypatch, nested, notify, self_revoke, window):
    from datetime import timedelta

    notices, send = delegation_notices
    send.return_value = True
    project, node, task = data.projects[0], data.nodes[0], data.tasks[0]
    now = datetime.now(UTC)
    start = now + timedelta(days={"started": -1, "future": 1, "expired": -10}[window])
    monkeypatch.setattr(routes, "_task_window", lambda *_: (start, start + timedelta(days=2)))
    root = grant(data, 81, task.id, "PARENT") if nested else None
    record = grant(data, 82, task.id, "SECRET", parent=root.id if root else None)
    record.authorization_settings = {**record.authorization_settings, "notify_original": notify}
    child = grant(data, 83, task.id, "E2", parent=record.id)
    parent = "PARENT" if nested else "H"
    actor = SimpleNamespace(actor_type="EMPLOYEE", actor_ref=parent if self_revoke else "ADMIN")
    data.session.commit()
    previous = await notices.capture_delegation_revoke(data.db, project, node, task)
    event_at = now - timedelta(days=9) if window == "expired" else now
    record.status, record.revoked_by_employee_no, record.revoked_at, child.status = "REVOKED", actor.actor_ref, event_at, "REPLACED"
    status = await notices.enqueue_delegation_revoked(data.db, actor, [(project, node, task, record, previous)], event_at, "撤销人")
    parent_sent = notify is True and not self_revoke and window == "started"
    assert status == ("queued" if parent_sent else "not_requested")
    expected = {"SECRET", "E2"} if window == "started" else set()
    cards = {call.args[3]: call for call in send.await_args_list}
    assert set(cards) == (expected | {parent} if parent_sent else expected)
    assert len(cards) == send.await_count
    for who, card in cards.items():
        assert card.args[4] == "校准任务授权已撤销" and card.args[6] is None
        assert await notices.guard_allows(data.db, who, card.kwargs["guard"])
        assert card.args[5] == ("撤销人 协助你撤销了授权给 姓名SECRET 的校准任务。" if who == parent else "撤销人 撤销了授权给你的校准任务。")
    if parent_sent:
        guard = cards[parent].kwargs["guard"]
        assert not await notices.guard_allows(data.db, "SECRET", guard)
        if nested:
            assert not await notices.guard_allows(data.db, "H", guard)
            root.status = "REVOKED"
            data.session.commit()
            assert not await notices.guard_allows(data.db, parent, guard)
    assert not await notices.guard_allows(data.db, "SECRET", {"type": "delegation:granted", "items": [[task.id, record.id]], "calibration": True})


@pytest.mark.asyncio
async def test_delegation_notices_revoke_only_effectively_lost_calibration_descendants(data, delegation_notices):
    notices, send = delegation_notices
    project, node, task = data.projects[0], data.nodes[0], data.tasks[0]
    root = grant(data, 81, task.id, "E1")
    child = grant(data, 82, task.id, "SECRET", parent=root.id)
    grant(data, 83, task.id, "SECRET", source="b")
    grandchild = grant(data, 84, task.id, "E2", parent=child.id)
    data.session.commit()
    previous = await notices.capture_delegation_revoke(data.db, project, node, task)
    assert previous == {"H", "E1", "SECRET", "E2"}
    root.status, child.status, grandchild.status = "REVOKED", "REPLACED", "REPLACED"
    await notices.enqueue_delegation_revoked(data.db, data.actor, [(project, node, task, root, previous)], datetime.now(UTC))
    assert {call.args[3] for call in send.await_args_list} == {"E2"}
    for call in send.await_args_list:
        assert call.args[6] is None
        assert await notices.guard_allows(data.db, call.args[3], call.kwargs["guard"])


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["AUTHORIZE", "TRANSFER"])
@pytest.mark.parametrize("notify", [False, True])
async def test_delegation_notices_match_each_side_of_the_operation(data, delegation_notices, action, notify):
    notices, send = delegation_notices
    send.return_value = True
    project, node, task = data.projects[0], data.nodes[0], data.tasks[0]
    node.node_type, task.task_kind, node.name = "evaluation", "evaluation", "上级评估"
    record = grant(data, 81, task.id, "SECRET")
    record.authorization_type = action
    record.authorization_settings = {"notify_original": notify, "notice_owner": "H", "notice_originals": ["H"] if notify else []}
    data.session.commit()
    queued = await notices.enqueue_delegation_created(data.db, project, node, task, record, actor_name="管理员")
    assert bool(queued) == notify
    cards = {call.args[3]: call for call in send.await_args_list}
    assert len(cards) == send.await_count and set(cards) == ({"H", "SECRET"} if notify else {"SECRET"})
    transfer = action == "TRANSFER"
    for person, card in cards.items():
        assert ("转交任务" if transfer else "授权任务") + "：**上级评估**\n被评估人：E1" in card.args[5]
        assert "评估周期：年度周期\n周期范围：2026-11-02 - 2027-01-02" in card.args[5]
        assert await notices.guard_allows(data.db, person, card.kwargs["guard"])
        assert not await notices.guard_allows(data.db, "E2", card.kwargs["guard"])
    recipient = cards["SECRET"].args
    assert recipient[1] == ("task_transferred" if transfer else "task_authorized")
    assert recipient[4] == ("绩效任务转交通知" if transfer else "绩效评估授权通知")
    assert ("管理员 已将姓名H的以下评估任务转交给你。" if transfer else "管理员 已将以下各被评估人的任务授权给你。") in recipient[5]
    assert recipient[6] == "/performance/review?cycle_id=1&project_id=1&node=cal"
    if notify:
        card = cards["H"]
        assert card.args[1] == ("task_transfer_previous" if transfer else "task_auth_original")
        assert card.args[4] == ("绩效任务转交通知" if transfer else "绩效任务授权通知")
        assert "管理员" in card.args[5] and "姓名SECRET" in card.args[5]
        assert ("你已无需完成评估。" if transfer else "你在截止时间之前仍然有任务的操作权限。") in card.args[5]
        assert card.args[6] == ("/performance/workbench?cycle_id=1" if transfer else recipient[6])
        assert card.kwargs["guard"]["type"] == "delegation:original"
        record.status = "REVOKED"
        data.session.commit()
        assert not await notices.guard_allows(data.db, "H", card.kwargs["guard"])


@pytest.mark.asyncio
async def test_delegation_notices_batch_does_not_mix_previous_handlers_or_reviewees(data, delegation_notices):
    notices, send = delegation_notices
    send.return_value = True
    project, node = data.projects[0], data.nodes[0]
    first, second = data.tasks[:2]
    node.node_type, node.name = "evaluation", "上级评估"
    first.task_kind = second.task_kind = "evaluation"
    later = models.PerformanceProjectNodeSnapshot(id=91, project_id=project.id, node_id="next", node_type="evaluation", name="终评", node_order=3, config={})
    data.session.add(later)
    second.handler_ref, second.node_snapshot_id = "OTHER", later.id
    for employee in ("OTHER", "SHARED", "ADMIN"):
        data.session.add(models.PerformanceAuthorizationSnapshotPerson(snapshot_id=1, employee_no=employee, display_name=f"姓名{employee}"))
    for index, task in enumerate((first, second)):
        record = grant(data, 81 + index, task.id, "SECRET")
        record.grantor_employee_no = "ADMIN"
        record.authorization_type = "TRANSFER"
        record.authorization_settings = {"batch_id": "one", "notify_original": True, "notice_owner": task.handler_ref, "notice_originals": [task.handler_ref, "SHARED"]}
        data.session.commit()
        assert await notices.enqueue_delegation_created(data.db, project, node if index == 0 else later, task, record)
    cards = {(card.args[1], card.args[2], card.args[3]): card for card in send.await_args_list}
    assert len(cards) == 4 and all(card.kwargs["replace"] for card in cards.values())
    by_person = {card.args[3]: card for card in cards.values()}
    assert set(by_person) == {"H", "OTHER", "SHARED", "SECRET"}
    for person, reviewees in (("H", ["E1"]), ("OTHER", ["E2"]), ("SHARED", ["E1", "E2"])):
        card = by_person[person]
        assert card.args[1] == "task_transfer_previous"
        assert [employee for employee in ("E1", "E2") if employee in card.args[5]] == reviewees
        assert len(card.kwargs["guard"]["items"]) == len(reviewees)
        assert await notices.guard_allows(data.db, person, card.kwargs["guard"])
        assert not await notices.guard_allows(data.db, "SECRET", card.kwargs["guard"])
    recipient_card = by_person["SECRET"]
    body = recipient_card.args[5]
    assert body.index("姓名H") < body.index("被评估人：E1") < body.index("姓名OTHER") < body.index("被评估人：E2")
    assert recipient_card.args[6] == "/performance/review?cycle_id=1&project_id=1&node=cal"
    assert "转交任务：**终评**\n被评估人：E2" in by_person["SHARED"].args[5]
    assert await notices.guard_allows(data.db, "SECRET", recipient_card.kwargs["guard"])
    grant(data, 100, first.id, "SHARED")
    data.session.commit()
    assert not await notices.guard_allows(data.db, "SHARED", by_person["SHARED"].kwargs["guard"])
    assert await notices.guard_allows(data.db, "OTHER", by_person["OTHER"].kwargs["guard"])


@pytest.mark.asyncio
@pytest.mark.parametrize("prior_status", ["pending", "dispatching", "sent"])
async def test_delegation_batch_queue_preserves_claimed_cards(data, delegation_notices, monkeypatch, prior_status):
    from app.performance.lifecycle_notifications import enqueue

    notices, _ = delegation_notices
    monkeypatch.setattr(notices, "enqueue", enqueue)
    table = models.PerformanceLifecycleNotification
    table.__table__.create(data.session.get_bind())
    project, node = data.projects[0], data.nodes[0]
    node.node_type = "evaluation"
    for index, task in enumerate(data.tasks[:2]):
        task.task_kind = "evaluation"
        record = grant(data, 81 + index, task.id, "SECRET")
        record.authorization_settings = {"batch_id": "one", "notify_original": True, "notice_owner": "H", "notice_originals": ["H"]}
        data.session.commit()
        assert await notices.enqueue_delegation_created(data.db, project, node, task, record)
        data.session.commit()
        if not index:
            for card in data.session.scalars(select(table)):
                card.status = prior_status
            data.session.commit()
    data.session.expire_all()
    for receiver in ("H", "SECRET"):
        cards = data.session.scalars(select(table).where(table.recipient == receiver).order_by(table.id)).all()
        items = [card.payload["guard"]["items"] for card in cards]
        expected = [[1, 81], [2, 82]]
        assert items == ([expected] if prior_status == "pending" else [[expected[0]], [expected[1]]])
        assert "E2" in cards[-1].payload["body"] and ("E1" in cards[-1].payload["body"]) == (prior_status == "pending")


@pytest.mark.asyncio
async def test_delegation_notices_transfer_uses_stage_and_revoke_restores_origin(data, delegation_notices):
    notices, send = delegation_notices
    project, node, task = data.projects[0], data.nodes[0], data.tasks[0]
    node.node_type, task.task_kind, node.name = "evaluation", "evaluation", "上级评估"
    transfer = grant(data, 81, task.id, "SECRET")
    transfer.authorization_type = "TRANSFER"
    data.session.commit()
    await notices.enqueue_delegation_created(data.db, project, node, task, transfer)
    args, kwargs = send.await_args
    assert args[1:5] == ("task_transferred", "81", "SECRET", "绩效任务转交通知")
    assert "转交任务：**上级评估**\n被评估人：E1" in args[5]
    assert "2026-11-02 - 2027-01-02" in args[5]
    assert args[6] == "/performance/review?cycle_id=1&project_id=1&node=cal"
    assert await notices.guard_allows(data.db, "SECRET", kwargs["guard"])
    previous = await notices.capture_delegation_revoke(data.db, project, node, task)
    transfer.status = "REVOKED"
    await notices.enqueue_delegation_revoked(data.db, data.actor, [(project, node, task, transfer, previous)], datetime.now(UTC))
    assert not await notices.guard_allows(data.db, "SECRET", kwargs["guard"])
    recipients = {call.args[3]: call for call in send.await_args_list[1:]}
    assert recipients["SECRET"].args[6] is None
    assert recipients["H"].args[6] == "/performance/workbench?cycle_id=1"


@pytest.mark.asyncio
async def test_delegation_notices_lost_distribution_only_on_formal_new_violation(data, delegation_notices, monkeypatch):
    notices, send = delegation_notices
    project, node, task = data.projects[0], data.nodes[0], data.tasks[0]
    rule_group = workspace.scope_groups(project, node, data.tasks[:2], [], "H")[0]
    metadata = [{"key": "rating:grade", "answer_key": "grade", "options": [{"id": "A", "code": "A"}, {"id": "B", "code": "B"}]}]
    monkeypatch.setattr(routes, "_task_rating_metadata", lambda *_args: metadata)

    def tips(_project, _node, _groups, ratings, _metadata):
        return {"rules": [{"conditions": [{"violated": ratings[completion.member_key(task)]["rating:grade"]["label"] == "B", "control_mode": "SOFT"}]}]}

    monkeypatch.setattr(notices, "distribution_tips", tips)
    assert await notices._new_distribution_violation(data.db, project, node, task, rule_group, {"grade": "A"}, {"grade": "B"}, {})
    assert not await notices._new_distribution_violation(data.db, project, node, task, rule_group, {"grade": "B"}, {"grade": "B", "memo": "变更"}, {})
    assert not await notices._new_distribution_violation(data.db, project, node, task, {**rule_group, "mode": "NONE"}, {"grade": "A"}, {"grade": "B"}, {})
    finished = grant(data, 85, task.id, "SECRET", mode="INHERIT")
    finished.authorization_settings = {**finished.authorization_settings, "calibration_completed_at": "2026-12-01T09:00:00+08:00"}
    grant(data, 86, task.id, "E2")
    data.session.commit()
    await notices.enqueue_calibration_result_change(data.db, project, node, task, data.actor, {"grade": "A"}, {"grade": "B"}, 2)
    args, kwargs = send.await_args
    assert args[3:5] == ("SECRET", "绩效结果变更提醒")
    assert "不再满足强制/建议分布" in args[5] and "rootReviewId=" in args[6]
    assert await notices.guard_allows(data.db, "SECRET", kwargs["guard"])
    assert not await notices.guard_allows(data.db, "E2", kwargs["guard"])


@pytest.mark.asyncio
@pytest.mark.parametrize("delegate_first", [True, False])
async def test_workbench_calibration_follows_each_actors_open_scopes(data, monkeypatch, delegate_first):
    grant(data, 81, 1, "SECRET")
    grant(data, 82, 2, "E2", readonly=True)
    data.session.commit()
    future = datetime(2099, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(routes, "_task_window", lambda t, *_: (future if t.phase_id == "p2" else None, None))

    async def counts(actor):
        data.actor.actor_ref = actor
        result = []
        for state in ("pending", "completed"):
            items = await routes.workbench_tasks(1, state, None, data.db)
            result.append([(i["task_id"], i["pending_count"], i["completed_count"]) for i in items])
        return result

    async def finish(actor, rule):
        data.actor.actor_ref = actor
        rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
        row = next(r for r in rows if r["project_id"] == 1 and r["phase_id"] == "p1" and r["source_rule_id"] == rule)
        payload = routes.CalibrationCompletionPayload(node_id=row["node_id"], phase_id=row["phase_id"], scope_key=row["scope_key"])
        preview = await completion.preview_completion(data.db, 1, payload, None)
        await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(
            **payload.model_dump(), scope_version=preview["scope_version"]), None)
        data.session.expire_all()

    assert await counts("E2") == [[], []]
    assert await counts("SECRET") == [[(1, 1, 0)], []]
    if delegate_first:
        await finish("SECRET", "a")
        assert await counts("SECRET") == [[], [(1, 0, 1)]]
    assert await counts("H") == [[(1, 2, 0)], []]
    await finish("H", "a")
    assert await counts("H") == [[(1, 1, 1)], []]
    await finish("H", "b")
    assert await counts("H") == [[], [(1, 0, 2)]]
    if not delegate_first:
        assert await counts("SECRET") == [[(1, 1, 0)], []]
        await finish("SECRET", "a")
    assert await counts("SECRET") == [[], [(1, 0, 1)]]
    assert data.tasks[0].status == "pending" and data.tasks[0].submitted_at is None


@pytest.mark.asyncio
async def test_visible_adjusters_use_only_current_frozen_phase_and_effective_grants(data, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    task, node = data.tasks[0], data.nodes[0]
    workspace.complete_rule(task, node, "a", "H", datetime(2026, 12, 1, tzinfo=UTC))
    workspace.complete_rule(task, node, "b", "H", datetime(2026, 12, 2, tzinfo=UTC))
    finished_grant = grant(data, 21, task.id, "SECRET")
    finished_grant.authorization_settings = {**finished_grant.authorization_settings, "calibration_completed_at": "2026-12-03T00:00:00+00:00"}
    pending_grant = grant(data, 22, task.id, "SECRET", source="b")
    grant(data, 23, task.id, "E1", parent=99)
    grant(data, 24, task.id, "E2", readonly=True)
    grant(data, 25, data.tasks[2].id, "E1")
    grant(data, 26, data.tasks[1].id, "E2")
    grant(data, 27, task.id, "E1", source="not-frozen")
    grant(data, 28, data.tasks[4].id, "E1").project_id = 2
    data.session.commit()
    assert await workspace.visible_adjusters(data.db, task, node, "E1") == []
    assert await workspace.visible_adjusters(data.db, data.tasks[2], node, "SECRET") == []

    monkeypatch.setattr(routes, "_template_task_detail", AsyncMock(return_value={}))
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = f"/api/v1/performance/tasks/{task.id}/template-task"
        response = await client.get(path, params={"view": "drawer", "tab": "reference"})
        assert response.status_code == 200
        assert response.json()["calibration_adjusters"] == [
            {"adjuster_id": "H", "display_name": "姓名H", "adjust_finished": True, "finished_time": "2026-12-02T00:00:00+00:00"},
            {"adjuster_id": "SECRET", "display_name": "姓名SECRET", "adjust_finished": False, "finished_time": None},
        ]
        routes._template_task_detail.return_value = {}
        assert "calibration_adjusters" not in (await client.get(path, params={"view": "edit"})).json()
        data.actor.actor_ref = "E1"
        routes._template_task_detail.return_value = {}
        assert (await client.get(path, params={"view": "drawer"})).json()["calibration_adjusters"] == []
    data.actor.actor_ref = "H"
    pending_grant.status = "REVOKED"
    data.session.commit()
    assert (await workspace.visible_adjusters(data.db, task, node, "H"))[-1]["finished_time"] == "2026-12-03T00:00:00+00:00"


@pytest.mark.asyncio
async def test_visible_adjusters_count_same_phase_assignments_and_replace_effective_transfer(data):
    task, node = data.tasks[0], data.nodes[0]
    config = deepcopy(node.config)
    config["calibration"]["phases"][0]["assignments"].append({"handler_ref": "SECRET", "employee_no": "E1", "source_rule_ids": ["a"]})
    node.config = config
    sibling = models.PerformanceNodeTask(id=99, project_id=task.project_id, cycle_ref=task.cycle_ref, member_snapshot_id=task.member_snapshot_id, node_snapshot_id=task.node_snapshot_id, target_employee_no=task.target_employee_no, handler_ref="SECRET", phase_id=task.phase_id, task_kind="calibration", status="completed", answers={}, submitted_at=datetime(2026, 12, 1, tzinfo=UTC))
    data.session.add(sibling)
    data.session.commit()
    result = await workspace.visible_adjusters(data.db, task, node, "H")
    assert [(row["adjuster_id"], row["adjust_finished"], row["finished_time"]) for row in result] == [("H", False, None), ("SECRET", False, None)]
    transfer = grant(data, 41, sibling.id, "E1")
    transfer.authorization_type = "TRANSFER"
    data.session.commit()
    assert [row["adjuster_id"] for row in await workspace.visible_adjusters(data.db, task, node, "H")] == ["H", "E1"]
    assert await workspace.visible_adjusters(data.db, sibling, node, "SECRET") == []
    sibling.revoked_at = datetime(2026, 12, 6, tzinfo=UTC)
    data.session.commit()
    assert await workspace.visible_adjusters(data.db, task, node, "H") == []


@pytest.mark.asyncio
async def test_delegations_independent_parent_child_and_revocation(data):
    parent = grant(data, 11, 1, "R")
    grant(data, 12, 2, "R")
    child = grant(data, 13, 1, "CHILD", 11)
    data.session.commit()
    data.actor.actor_ref = "R"
    row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    assert row["member_count"] == 2
    payload = routes.CalibrationCompletionPayload(node_id="cal", scope_key=row["scope_key"])
    preview = await completion.preview_completion(data.db, 1, payload, None)
    await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**payload.model_dump(), scope_version=preview["scope_version"]), None)
    assert parent.authorization_settings["calibration_completed_at"]
    assert "calibration_completed_at" not in child.authorization_settings
    assert data.tasks[0].calibration_completed_at is None
    routes._sync_automatic_openings.assert_not_awaited()
    data.actor.actor_ref = "CHILD"
    child_row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    assert child_row["status"] == "pending" and child_row["scope_key"] != row["scope_key"]
    parent.status = "REVOKED"; data.session.commit()
    assert (await workspace.list_scopes(data.db, 1, None))["tasks"] == []
    with pytest.raises(HTTPException):
        await workspace.resolve_scope(data.db, 1, "cal", child_row["scope_key"], None)


@pytest.mark.asyncio
async def test_readonly_scope_can_read_distribution_but_cannot_complete(data, formal_results):
    grant(data, 11, 1, "R", readonly=True); data.session.commit()
    data.actor.actor_ref = "R"
    item = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    assert item["read_only"] and not item["can_complete"]
    response = await routes.workbench_task_distribution_tips("cal", 1, None, data.db, scope_key=item["scope_key"])
    assert response["total_people"] == 1
    with pytest.raises(HTTPException) as denied:
        await completion.preview_completion(data.db, 1, routes.CalibrationCompletionPayload(node_id="cal", scope_key=item["scope_key"]), None)
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_unified_distribution_tips_and_completion_ignore_saved_scope_rules(data, formal_results, monkeypatch):
    from sqlalchemy import event
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    monkeypatch.setattr(routes, '_effective_member_result', real_member_result)
    for member in formal_results.values():
        member.shared_result_state = {'revision': 1, 'answers': {'grade': 'A'}}
    hard = {"control_mode": "HARD", "grade_codes": ["A"], "operator": "LTE", "value": 2, "unit": "PEOPLE"}
    soft = {**hard, "control_mode": "SOFT", "operator": "EQ", "value": 1}
    unified = {"assessment_item_id": "grade", "conditions": [hard, soft, *({**soft, "grade_codes": [grade]} for grade in ("B", "C"))]}
    saved_scope_rule = {**unified, "conditions": [{**hard, "value": 0}]}
    data.projects[0].settings = {"flow_settings": {"node_settings": {"cal": {"calibration": {
        "force_distribution_enabled": True, "distribution": {"mode": "UNIFIED", "rules": [unified]},
        "phases": [{"phase_id": "p1", "rules": [{"rule_id": "a", "distribution_rules": [saved_scope_rule]}]}],
    }}}}}
    data.session.commit()
    scopes = (await workspace.list_scopes(data.db, 1, None))["tasks"][:2]
    app = FastAPI()
    app.include_router(routes.router, prefix='/api/v1')
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: None
    reads, old_counts, new_counts = [], [], []
    def count(_conn, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith('SELECT'):
            reads.append(statement)
    engine = data.session.get_bind()
    event.listen(engine, 'before_cursor_execute', count)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            for scope in scopes:
                key = scope['scope_key']
                reads.clear()
                preview = await completion.preview_completion(data.db, 1, routes.CalibrationCompletionPayload(node_id='cal', phase_id='p1', scope_key=key), None)
                old_counts.append(len(reads))
                reads.clear()
                response = await client.get('/api/v1/performance/workbench/tasks/cal/distribution-tips', params={'project_id': 1, 'phase_id': 'p1', 'scope_key': key})
                assert response.status_code == 200 and response.json() == preview['distribution_tips']
                new_counts.append(len(reads))
                if scope is scopes[0]:
                    tips = response.json()
        print(f'distribution SELECT (two / one): per-member={old_counts}, endpoint={new_counts}')
        assert old_counts[0] > old_counts[1] and new_counts[0] == new_counts[1] < old_counts[0]
    finally:
        event.remove(engine, 'before_cursor_execute', count)
    assert tips["total_people"] == 2
    assert len(tips["rules"]) == 1
    conditions = tips["rules"][0]["conditions"]
    assert [condition["control_mode"] for condition in conditions] == ["HARD", "SOFT", "SOFT", "SOFT"]
    assert [condition["violated"] for condition in conditions] == [False, True, True, True]
    assert preview["can_complete"]


@pytest.mark.asyncio
@pytest.mark.parametrize("overdue", [False, True])
async def test_selected_rule_confirmation_uses_latest_distribution_and_result(data, monkeypatch, overdue, formal_results):
    if overdue:
        monkeypatch.setattr(routes, "_task_window", lambda *_args: (None, datetime(2000, 1, 1, tzinfo=UTC)))
    hard = {"assessment_item_id": "grade", "min_people_count": 1, "conditions": [{"control_mode": "HARD", "grade_codes": ["A"], "operator": "LTE", "value": 0, "unit": "PEOPLE"}]}
    data.projects[0].settings = {"flow_settings": {"node_settings": {"cal": {"calibration": {"force_distribution_enabled": True, "distribution": {"mode": "BY_CALIBRATION_SCOPE"}, "phases": [{"phase_id": "p1", "rules": [{"rule_id": "a", "distribution_rules": []}, {"rule_id": "b", "distribution_rules": [hard]}]}]}}}}}
    data.session.commit()
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    a, b = [routes.CalibrationCompletionPayload(node_id="cal", scope_key=item["scope_key"]) for item in rows[:2]]
    preview = await completion.preview_completion(data.db, 1, a, None)
    assert preview["can_complete"] and preview["missing_result_count"] == 0
    missing = {"answers": {}, "shared_state": {"revision": 2}}
    monkeypatch.setattr(routes, "_effective_member_result", AsyncMock(return_value=missing))
    assert (await completion.preview_completion(data.db, 1, b, None))["can_complete"]

    formal_results["E1"].shared_result_state = {"answers": {"grade": "A"}, "revision": 3}
    data.session.commit()
    routes._effective_member_result.reset_mock()
    with pytest.raises(HTTPException) as error:
        await completion.confirm_completion(data.db, 1, routes.CalibrationTaskConfirmPayload(scope_key=b.scope_key), None)
    assert error.value.status_code == 409
    assert error.value.detail["code"] == "CALIBRATION_DISTRIBUTION_VIOLATED"
    assert error.value.detail["completion"]["distribution_tips"]["rules"][0]["conditions"][0]["violated"]
    assert data.tasks[0].calibration_completed_at is None
    assert data.session.scalars(select(models.PerformanceAuditEvent)).all() == []

    formal_results["E1"].shared_result_state = {"answers": {}, "revision": 4}
    data.session.commit()
    with pytest.raises(HTTPException) as stale:
        await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**a.model_dump(), scope_version=preview["scope_version"]), None)
    assert stale.value.detail == "CALIBRATION_SCOPE_CHANGED"
    routes._effective_member_result.reset_mock()
    confirmed = await completion.confirm_completion(data.db, 1, routes.CalibrationTaskConfirmPayload(scope_key=a.scope_key), None)
    routes._effective_member_result.assert_not_awaited()
    assert confirmed["completed"] and confirmed["missing_result_count"] == 2
    assert workspace.rule_completed(data.tasks[0], "a") and not workspace.rule_completed(data.tasks[0], "b")


@pytest.mark.asyncio
async def test_legacy_is_ambiguous_not_fabricated_and_new_member_reopens(data):
    data.tasks[0].calibration_completed_at = datetime.now(UTC)
    data.session.commit()
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    assert rows[0]["history_ambiguous"] and rows[1]["status"] == "pending"
    workspace.complete_rule(data.tasks[0], data.nodes[0], "a", "H", datetime.now(UTC))
    workspace.complete_rule(data.tasks[1], data.nodes[0], "a", "H", datetime.now(UTC))
    data.session.commit()
    assert (await workspace.list_scopes(data.db, 1, None))["tasks"][0]["status"] == "completed"
    config = deepcopy(data.nodes[0].config)
    config["calibration"]["phases"][0]["assignments"].append({"handler_ref": "H", "employee_no": "NEW", "source_rule_ids": ["a"]})
    data.nodes[0].config = config
    data.session.add(models.PerformanceNodeTask(id=99, project_id=1, cycle_ref="c", member_snapshot_id=100, node_snapshot_id=10, target_employee_no="NEW", handler_ref="H", phase_id="p1", task_kind="calibration", status="pending", answers={}))
    data.session.commit()
    assert (await workspace.list_scopes(data.db, 1, None))["tasks"][0]["status"] == "pending"
    assert workspace.rule_completed(data.tasks[0], "a")


@pytest.mark.asyncio
async def test_people_filter_applies_before_count_sort_and_pagination(data, monkeypatch):
    monkeypatch.setattr(routes, "_communication_progress_detail", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_snapshot_supervisor_names", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_communication_final_rating_values", AsyncMock(return_value=([], {})))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"calibrator": []}))
    monkeypatch.setattr(routes, "resolve_subject_visibility_role", AsyncMock(return_value="calibrator"))
    monkeypatch.setattr(routes, "_effective_project_results", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "hydrate_member_identities", AsyncMock())
    from app.performance import member_reminders
    monkeypatch.setattr(member_reminders, "reminder_source_node", lambda node: False)
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    only_e1 = rows[1]["scope_key"]
    first = await routes.workbench_task_people("cal", 1, "all", None, data.db, phase_id="p1", page=1, page_size=1, scope_key=only_e1)
    assert first["total"] == 1 and [item["employee_no"] for item in first["items"]] == ["E1"]
    second = await routes.workbench_task_people("cal", 1, "all", None, data.db, phase_id="p1", page=2, page_size=1, scope_key=only_e1)
    assert second["total"] == 1 and second["items"] == []
    with pytest.raises(HTTPException) as denied:
        await routes.workbench_task_people("cal", 1, "all", None, data.db, scope_key="forged")
    assert denied.value.status_code == 404


@pytest.mark.asyncio
async def test_missing_results_and_window_are_not_confused(data, monkeypatch):
    row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    payload = routes.CalibrationCompletionPayload(node_id="cal", scope_key=row["scope_key"])
    monkeypatch.setattr(routes, "_effective_member_result", AsyncMock(return_value={"answers": {}, "shared_state": {"revision": 0}}))
    preview = await completion.preview_completion(data.db, 1, payload, None)
    assert preview["can_complete"] and preview["missing_result_count"] == 2
    monkeypatch.setattr(routes, "_task_window", lambda *_args: (None, datetime(2000, 1, 1, tzinfo=UTC)))
    closed = await completion.preview_completion(data.db, 1, payload, None)
    assert closed["blocked_reason"] is None
    assert closed["missing_result_count"] == 2 and closed["can_complete"]
    overdue_rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    assert all(row["status"] == "overdue" and row["can_complete"] for row in overdue_rows)
    confirmed = await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**payload.model_dump(), scope_version=closed["scope_version"]), None)
    assert confirmed["completed"]
    data.session.expire_all()
    assert (await workspace.list_scopes(data.db, 1, None))["tasks"][0]["status"] == "completed"


@pytest.mark.asyncio
async def test_not_started_completion_remains_disallowed(data, monkeypatch):
    row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    monkeypatch.setattr(routes, "_task_window", lambda *_args: (datetime(2100, 1, 1, tzinfo=UTC), None))
    payload = routes.CalibrationCompletionPayload(node_id="cal", scope_key=row["scope_key"])
    preview = await completion.preview_completion(data.db, 1, payload, None)
    assert not preview["can_complete"] and preview["blocked_reason"] == "SUBMISSION_NOT_ALLOWED"
    with pytest.raises(HTTPException) as denied:
        await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**payload.model_dump(), scope_version=preview["scope_version"]), None)
    assert denied.value.status_code == 409
    assert data.tasks[0].calibration_completed_at is None


def test_legacy_without_rule_sources_can_complete_without_inventing_rule_identity():
    task = SimpleNamespace(phase_id="p", handler_ref="H", target_employee_no="E", calibration_completed_at=None, calibration_rule_completions=None)
    node = SimpleNamespace(config={"calibration": {"phases": [{"phase_id": "p", "assignments": [{"handler_ref": "H", "employee_no": "E"}]}]}})
    workspace.complete_rule(task, node, None, "H", datetime.now(UTC))
    assert workspace.rule_completed(task, None) and workspace.responsibility_completed(task, node)


def test_new_migration_adds_nullable_state_and_refuses_lossy_downgrade(monkeypatch):
    import importlib.util
    from pathlib import Path
    from unittest.mock import Mock
    path = Path(__file__).parents[1] / "alembic" / "versions" / "0322_pm_calibration_rule_completion.py"
    spec = importlib.util.spec_from_file_location("calibration_rule_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    operations = SimpleNamespace(add_column=Mock(), drop_column=Mock(), get_bind=Mock(return_value=SimpleNamespace(execute=lambda _statement: SimpleNamespace(scalar=lambda: True))))
    monkeypatch.setattr(migration, "op", operations)
    migration.upgrade()
    table, column = operations.add_column.call_args.args
    assert table == "performance_node_tasks" and column.name == "calibration_rule_completions" and column.nullable
    assert migration.down_revision == "0321_pm_pre_lock_adjustment"
    with pytest.raises(RuntimeError, match="CALIBRATION_COMPLETION_HISTORY_EXISTS"):
        migration.downgrade()
    operations.drop_column.assert_not_called()
    operations.get_bind.return_value = SimpleNamespace(execute=lambda _statement: SimpleNamespace(scalar=lambda: False))
    migration.downgrade()
    operations.drop_column.assert_called_once_with("performance_node_tasks", "calibration_rule_completions")


@pytest.mark.asyncio
async def test_confirm_transaction_rolls_back_all_rules_and_audit_on_commit_failure(data, monkeypatch):
    row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    payload = routes.CalibrationCompletionPayload(node_id="cal", scope_key=row["scope_key"])
    preview = await completion.preview_completion(data.db, 1, payload, None)
    monkeypatch.setattr(data.db, "commit", AsyncMock(side_effect=RuntimeError("transaction failed")))
    with pytest.raises(RuntimeError, match="transaction failed"):
        await completion.confirm_completion(data.db, 1, routes.CalibrationCompletionConfirmPayload(**payload.model_dump(), scope_version=preview["scope_version"]), None)
    data.session.rollback()
    data.session.expire_all()
    assert all(task.calibration_completed_at is None and task.calibration_rule_completions is None for task in data.session.scalars(select(models.PerformanceNodeTask)).all())
    assert data.session.scalars(select(models.PerformanceAuditEvent)).all() == []


@pytest.mark.asyncio
async def test_http_contract_preview_confirm_reopen_and_invalid_scope(data, formal_results, caplog):
    import json
    from uuid import UUID, uuid4
    from app.core.request_trace import RequestTraceMiddleware
    from app.main import traced_http_error
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    app = FastAPI(exception_handlers={StarletteHTTPException: traced_http_error})
    app.add_middleware(RequestTraceMiddleware, prefix="/api/v1")
    caplog.set_level("INFO", logger="uvicorn.error.request_trace")
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        listing = await client.get("/api/v1/performance/review/calibration-tasks?cycle_id=1")
        assert listing.status_code == 200
        task = listing.json()["tasks"][0]
        payload = {"node_id": task["node_id"], "phase_id": task["phase_id"], "scope_key": task["scope_key"]}
        path = "/api/v1/performance/projects/1/calibration-completion"
        preview = await client.post(path + "/preview", json=payload)
        assert preview.status_code == 200 and "distribution_tips" in preview.json()
        stale = await client.post(path + "/confirm", json={**payload, "scope_version": "stale"})
        assert stale.status_code == 409 and stale.json()["detail"] == "CALIBRATION_SCOPE_CHANGED"
        confirm_payload = {"scope_key": task["scope_key"]}
        rid, operation = str(uuid4()), str(uuid4())
        confirmed = await client.post(path + "/confirm?keyword=PRIVATE_QUERY", json=confirm_payload, headers={
            "X-Request-ID": rid, "X-Operation-ID": operation, "X-Request-Attempt": "retry", "Authorization": "Bearer PRIVATE_TOKEN"})
        assert confirmed.headers['x-request-id'] == rid
        events = [json.loads(r.message) for r in caplog.records if r.name == 'uvicorn.error.request_trace']
        log = next(e for e in events if e['request_id'] == rid)
        assert (log['action'], log['status'], log['stage'], log['written_count'], log['operation_id'], log['attempt']) == ('completion_confirm', 200, 'complete', 2, operation, 'retry')
        assert next(e for e in events if e['request_id'] == stale.headers['x-request-id'])['code'] == 'CALIBRATION_SCOPE_CHANGED'
        assert 'lock' in log['stage_ms'] and 'commit' in log['stage_ms']
        assert not any(secret in json.dumps(events) for secret in [task['scope_key'], 'PRIVATE_QUERY', 'PRIVATE_TOKEN'])
        assert confirmed.status_code == 200 and confirmed.json()["completed"]
        assert confirmed.json()["completed_count"] == 2
        repeated = await client.post(path + "/confirm", json=confirm_payload)
        assert repeated.status_code == 200 and repeated.json()["completed"]
        audits = data.session.scalars(select(models.PerformanceAuditEvent)).all()
        assert len(audits) == 1 and audits[0].after_state["phase_id"] == task["phase_id"]
        assert (await client.post(path.replace("projects/1/", "projects/2/") + "/confirm", json=confirm_payload)).status_code == 404
        assert (await client.post(path + "/confirm", json={"scope_key": ""})).status_code == 422
        grant(data, 11, 1, "R", readonly=True); data.session.commit()
        data.actor.actor_ref = "R"
        readonly = (await client.get("/api/v1/performance/review/calibration-tasks?cycle_id=1")).json()["tasks"][0]
        assert (await client.post(path + "/confirm", json=confirm_payload)).status_code == 404
        assert (await client.post(path + "/confirm", json={"scope_key": readonly["scope_key"]})).status_code == 403
        data.actor.actor_ref = "H"
        reopened = await client.get("/api/v1/performance/review/calibration-tasks?cycle_id=1")
        assert [item["status"] for item in reopened.json()["tasks"]][:2] == ["completed", "pending"]
        denied = await client.post(path + "/preview", json={**payload, "scope_key": "bad"})
        assert denied.status_code == 404 and denied.json()["detail"] == "TASK_NOT_FOUND"
        invalid = await client.post(path + "/preview", json={**payload, "scope_key": ""}, headers={
            "X-Request-ID": "PRIVATE_ID", "X-Operation-ID": operation, "X-Request-Attempt": "PRIVATE_ACTION"})
        assert invalid.status_code == 422 and UUID(invalid.headers['x-request-id']).version == 4
        invalid_event = json.loads([r.message for r in caplog.records if r.name == 'uvicorn.error.request_trace'][-1])
        assert invalid_event['request_id'] == invalid.headers['x-request-id'] and 'operation_id' not in invalid_event
        assert 'PRIVATE' not in json.dumps(invalid_event)


@pytest.mark.asyncio
async def test_unhandled_http_failure_replaces_duplicate_ids_and_never_echoes_detail(caplog):
    from uuid import UUID, uuid4
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.main import unhandled_error
    from app.core.request_trace import RequestTraceMiddleware
    app = FastAPI(exception_handlers={500: unhandled_error})
    app.add_middleware(RequestTraceMiddleware, prefix='/api/v1')
    @app.get('/broken')
    async def broken():
        raise RuntimeError('private-database-detail')
    caplog.set_level('INFO', logger='uvicorn.error.request_trace')
    ids = [str(uuid4()), str(uuid4())]
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url='http://test') as client:
        response = await client.get('/broken', headers=[('X-Request-ID', value) for value in ids])
    assert response.status_code == 500 and response.text == 'Internal Server Error'
    request_id = response.headers['x-request-id']
    assert UUID(request_id).version == 4 and request_id not in ids and request_id in caplog.text
    assert 'private-database-detail' not in caplog.text


@pytest.mark.asyncio
async def test_public_pull_access_log_preserves_only_trusted_peer_and_route_template(caplog):
    import json
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.request_trace import RequestTraceMiddleware

    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware, prefix='/api/v1')

    @app.get('/api/v1/push-targets/{pt_id}/data')
    async def pull(pt_id: str):
        return []

    caplog.set_level('INFO', logger='uvicorn.error.request_trace')
    async with AsyncClient(transport=ASGITransport(app=app, client=('192.0.2.4', 1234)), base_url='http://test') as client:
        response = await client.get('/api/v1/push-targets/private-id/data?key=private-key', headers={'X-Forwarded-For': '198.51.100.8'})
    event = next(json.loads(r.message) for r in caplog.records if r.name == 'uvicorn.error.request_trace')
    assert (event['request_id'], event['route'], event['client_ip']) == (response.headers['x-request-id'], '/push-targets/{pt_id}/data', '192.0.2.4')
    assert 'private-' not in json.dumps(event) and '198.51.100.8' not in json.dumps(event)


def test_unhandled_asgi_keeps_stack_locations_without_exception_values(caplog):
    import logging
    from app.main import app
    assert app is not None
    def fail():
        raise ValueError('private-sql-parameter')
    try:
        fail()
    except ValueError:
        logging.getLogger('uvicorn.error').error('Exception in ASGI application\n', exc_info=True)
    assert 'ValueError' in caplog.text and 'in fail' in caplog.text
    assert 'private-sql-parameter' not in caplog.text


@pytest.mark.asyncio
async def test_distribution_and_delegation_diagnostics_use_server_action_without_identity(data, formal_results, caplog, monkeypatch):
    import json
    from uuid import uuid4
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.request_trace import RequestTraceMiddleware

    app = FastAPI()
    app.add_middleware(RequestTraceMiddleware, prefix="/api/v1")
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: None
    caplog.set_level("INFO", logger="uvicorn.error.request_trace")
    scope = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    denied = AsyncMock(side_effect=HTTPException(403, "never-log-this-detail"))
    monkeypatch.setattr(routes, "_lock_task_context", denied)
    operation = str(uuid4())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for attempt in ("first", "retry"):
            response = await client.get("/api/v1/performance/workbench/tasks/cal/distribution-tips",
                params={"project_id": 1, "scope_key": scope['scope_key']},
                headers={"X-Operation-ID": operation, "X-Request-Attempt": attempt, "X-Action": "never-log-this-header"})
            assert response.status_code == 200
        rejected = await client.post("/api/v1/performance/projects/1/tasks/1/delegations", headers={
            'X-Operation-ID': operation, 'X-Request-Attempt': 'retry', 'X-Operation-Size': '100000', 'X-Operation-Index': '2'}, json={
            "action": "AUTHORIZE", "recipient_employee_no": "never-log-this-employee", "reason": "never-log-this-reason"})
        assert rejected.status_code == 403
    events = [json.loads(r.message) for r in caplog.records if r.name == 'uvicorn.error.request_trace']
    assert [e['action'] for e in events] == ['distribution_read', 'distribution_read', 'authorization_create']
    assert len({e['request_id'] for e in events}) == 3
    assert [(e['operation_id'], e['attempt']) for e in events[:2]] == [(operation, 'first'), (operation, 'retry')]
    assert all(e['stage'] == 'complete' and e['task_count'] > 0 for e in events[:2])
    assert all({'scope', 'results', 'distribution'} <= e['stage_ms'].keys() for e in events[:2])
    assert 'client_ip' not in events[0] and 'client_ip' not in events[2]
    assert events[0]['route'] == '/performance/workbench/tasks/{node_id}/distribution-tips'
    assert (events[2]['client_reported_index'], events[2]['client_reported_size']) == (2, 100000)
    assert (events[2]['request_id'], events[2]['status'], events[2]['result']) == (rejected.headers['x-request-id'], 403, 'error')
    assert 'never-log-this' not in json.dumps(events) and scope['scope_key'] not in json.dumps(events)


@pytest.mark.asyncio
async def test_missing_results_batches_current_formal_results_without_distribution(data, monkeypatch, formal_results):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import event

    for employee, member in formal_results.items():
        member.shared_result_state = {"revision": 1, "answers": {"grade": "A"} if employee == "E1" else {}}
    data.tasks[1].draft_answers = {"grade": "A"}
    data.session.commit()
    monkeypatch.setattr(completion, "distribution_tips", lambda *_args: pytest.fail("missing-results must not calculate distributions"))
    monkeypatch.setattr(completion, "completion_digest", lambda *_args: pytest.fail("missing-results must not generate a preview digest"))
    monkeypatch.setattr(routes, "_effective_member_result", AsyncMock(side_effect=AssertionError("per-person result fetch")))
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: None
    requests = []
    def count(*args):
        requests.append(args[2])
    event.listen(data.session.get_bind(), "before_cursor_execute", count)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
        path = "/api/v1/performance/projects/1/calibration-completion/missing-results"
        counts = []
        for row, missing in zip(rows[:2], (1, 0)):
            params = {key: row[key] for key in ("node_id", "phase_id", "scope_key")}
            requests.clear()
            result = await client.get(path, params=params)
            assert result.status_code == 200
            assert result.json() == {"missing_result_count": missing, "completed": False, "started": True}
            counts.append(len(requests))
        assert counts[0] == counts[1]
        print(f"missing-results SQL statements (two people / one person): {counts}")
        assert (await client.get(path, params={**params, "scope_key": "forged"})).status_code == 404
        assert (await client.get(path, params={**params, "phase_id": "p2"})).status_code == 404
        assert (await client.get(path.replace("projects/1", "projects/2"), params=params)).status_code == 404
        grant(data, 11, 1, "R", readonly=True)
        data.session.commit()
        data.actor.actor_ref = "R"
        row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
        assert (await client.get(path, params={key: row[key] for key in ("node_id", "phase_id", "scope_key")})).status_code == 403
        data.actor.actor_ref = "H"
        monkeypatch.setattr(routes, "_task_window", lambda *_args: (datetime(2099, 1, 1, tzinfo=UTC), None))
        assert (await client.get(path, params=params)).json() == {"missing_result_count": 0, "completed": False, "started": False}
    assert data.session.scalars(select(models.PerformanceAuditEvent)).all() == []


@pytest.mark.asyncio
async def test_latest_confirmation_batches_reads_for_each_scope(data, formal_results):
    from sqlalchemy import event

    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    formal_results["E1"].shared_result_state = {"revision": 1, "answers": {"grade": "A"}}
    data.tasks[1].draft_answers = {"grade": "A"}
    data.session.commit()
    reads = []
    def count(_conn, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith("SELECT"):
            reads.append(statement)
    engine = data.session.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        counts = []
        for row, expected in zip(rows[:2], (1, 0)):
            reads.clear()
            result = await completion.confirm_completion(data.db, 1, routes.CalibrationTaskConfirmPayload(scope_key=row["scope_key"]), None)
            assert result["completed"] and result["missing_result_count"] == expected
            counts.append(len(reads))
        assert counts[0] == counts[1] and counts[0] > 0
        print(f"confirm SELECT statements (two people / one person): {counts}")
        routes._self_summary_task.assert_not_awaited()
        routes._effective_member_result.assert_not_awaited()
    finally:
        event.remove(engine, "before_cursor_execute", count)


@pytest.mark.asyncio
async def test_latest_confirmation_enforces_locked_snapshot_and_management_scope(data, formal_results, monkeypatch):
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    payload = routes.CalibrationTaskConfirmPayload(scope_key=rows[1]["scope_key"])
    snapshot = data.session.get(models.PerformanceAuthorizationSnapshot, 1)
    snapshot.status = "DRAFT"
    data.session.commit()
    with pytest.raises(HTTPException) as unlocked:
        await completion.confirm_completion(data.db, 1, payload, None)
    assert unlocked.value.status_code == 404
    data.session.delete(snapshot)
    data.session.commit()
    with pytest.raises(HTTPException) as missing:
        await completion.confirm_completion(data.db, 1, payload, None)
    assert missing.value.status_code == 404
    data.session.add(models.PerformanceAuthorizationSnapshot(id=1, cycle_ref="c", status="LOCKED"))
    data.session.commit()
    manager = SimpleNamespace(management_role=True)
    data_scope = AsyncMock(return_value={"E2"})
    monkeypatch.setattr(routes, "_project_data_scope", data_scope)
    with pytest.raises(HTTPException) as denied:
        await completion.confirm_completion(data.db, 1, payload, manager)
    assert denied.value.status_code == 404
    allowed = await completion.confirm_completion(data.db, 1, routes.CalibrationTaskConfirmPayload(scope_key=rows[0]["scope_key"]), manager)
    assert allowed["completed_count"] == 1
    assert data.tasks[0].calibration_completed_at is None
    assert data.tasks[1].calibration_completed_at is not None
    assert data_scope.await_count == 2
    data_scope.assert_awaited_with(manager, data.projects[0], data.db, "performance.frontend.data-view")


@pytest.mark.asyncio
async def test_child_source_and_readonly_cannot_escape_ancestor(data):
    parent = grant(data, 11, 1, "R", source=None, readonly=True)
    child = grant(data, 12, 1, "CHILD", parent=11, source="a")
    data.session.commit()
    data.actor.actor_ref = "CHILD"
    row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    assert row["source_rule_id"] == "a" and row["read_only"]
    parent.authorization_settings = {**parent.authorization_settings, "source_rule_id": "b"}
    data.session.commit()
    assert (await workspace.list_scopes(data.db, 1, None))["tasks"] == []


@pytest.fixture
def analysis_results(data, monkeypatch):
    data.session.add_all([models.PerformanceCycle(id=identity, cycle_ref=ref, name=ref, period_year=year, period_type="YEAR", lock_rule="IMMEDIATE", created_by_type="EMPLOYEE", created_by_ref="H", start_at=datetime(year, 1, 1), end_at=datetime(year, 12, 31), status="LOCKED") for identity, ref, year in [(1, "c", 2026), (2, "old", 2025)]])
    monkeypatch.setattr(routes, "_get_cycle", AsyncMock(side_effect=lambda db, identity: db.session.get(models.PerformanceCycle, identity)))
    fields = [
        {"id": "grade", "type": "rating", "label": "绩效", "options": [{"id": key, "code": key, "label": key, "color": color} for key, color in [("S", "#3370ff"), ("A", "#00aa00"), ("B", "#ff0000")]]},
        {"id": "potential", "type": "rating", "label": "潜力", "options": [{"id": "high", "label": "高"}, {"id": "low", "label": "低"}]},
    ]
    data.session.add_all([
        models.PerformanceProjectNodeSnapshot(id=91, project_id=1, node_id="final", node_type="evaluation", name="终评", node_order=1, config={"template": {
            "include_final_result": True,
            "content": [{"type": "rating", "name": field["label"], "items": [{"id": field["id"], "label": field["label"]}], "options": field["options"]} for field in fields],
        }}),
        models.PerformanceProjectNodeSnapshot(id=92, project_id=1, node_id="self", node_type="work_summary", name="自评", node_order=0, config={}),
        models.PerformanceNodeTask(id=101, project_id=1, cycle_ref="c", member_snapshot_id=100, node_snapshot_id=92, target_employee_no="E1", handler_ref="E1", task_kind="evaluation", status="completed", answers={"grade": "B"}, submitted_at=datetime(2026, 1, 2)),
    ])
    members = data.session.scalars(select(models.PerformanceProjectMember).where(models.PerformanceProjectMember.snapshot_id == 100)).all()
    for index, member in enumerate(members):
        member.id = index + 501
        member.position_level = "P5"
        member.bu = "BU一" if index == 0 else None
        member.company_org, member.department_2, member.department_3 = "集团", "部门", "团队"
        member.job_family, member.job_category = "技术", "研发"
    data.session.commit()
    from app.performance.self_summary_service import build_self_summary_schema
    monkeypatch.setattr(routes, "build_self_summary_schema", build_self_summary_schema)
    monkeypatch.setattr(routes, "_matrix_node_schema", AsyncMock(return_value=[{"fields": fields}]))
    monkeypatch.setattr(routes, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(routes, "hydrate_project_member_rows", AsyncMock())
    async def effective(project, nodes, tasks, db, **kwargs):
        return {(100, employee): {"source_task": SimpleNamespace(id=index + 200, target_employee_no=employee, submitted_at=datetime(2026, 1, 2)), "answers": {"grade": "A", "potential": "high" if employee == "E1" else "low"}} for index, employee in enumerate(("E1", "E2"))}
    monkeypatch.setattr(routes, "_effective_project_results", effective)
    return data, fields


@pytest.fixture
def analysis_data(analysis_results, monkeypatch):
    data, fields = analysis_results
    schema = {"columns": [{"key": key, "label": label} for key, label in [("name", "姓名"), ("department", "部门"), ("rating:grade", "绩效"), ("rating:potential", "潜力")]], "allowed_column_keys": ["name", "department", "rating:grade", "rating:potential"], "default_column_keys": ["name"], "locked_column_keys": ["name"], "sort_keys": ["name", "department", "rating:grade", "rating:potential"]}
    from app.performance.member_filters_service import rating_filter_field
    schema["_filter_fields"] = [rating_filter_field({"key": f"rating:{field['id']}", **field}) for field in fields]
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=schema))
    async def member_rows(project, scope, keyword, sort_by, sort_order, context, db, *, employee_nos=None, **kwargs):
        members = data.session.scalars(select(models.PerformanceProjectMember).where(models.PerformanceProjectMember.snapshot_id == project.id * 100)).all()
        return [routes.ProjectMemberResponse(id=member.id, root_review_id=member.id, project_id=project.id, employee_no=member.employee_no, display_name=member.display_name, project_name=project.name, position_level=member.position_level, column_values={"name": member.display_name, "department": "部门", "rating:grade": {"value": "A", "label": "A"}, "rating:potential": {"value": "high" if member.employee_no == "E1" else "low", "label": "潜力"}}) for member in members if (scope is None or member.employee_no in scope) and (employee_nos is None or member.employee_no in employee_nos) and (not keyword or keyword in member.display_name)], []
    monkeypatch.setattr(routes, "_project_member_rows", member_rows)
    return data


@pytest.mark.asyncio
async def test_analysis_scope_strict_keys_identity_latest_snapshot_and_deduplication(analysis_data):
    data = analysis_data
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    selected = [rows[index]["scope_key"] for index in (0, 1, 2)]
    authorized, contexts = await workspace.analysis_scope(data.db, 1, selected, None)
    assert authorized[2] == {1: {"E1", "E2"}} and len(contexts) == 2
    assert contexts[(1, "E1")]["task_id"] == 1
    for keys in ([], {}, [None], [1], [""], ["x" * 129]):
        with pytest.raises(HTTPException) as error:
            await workspace.analysis_scope(data.db, 1, keys, None)
        assert error.value.status_code == 422
    with pytest.raises(HTTPException) as error:
        await workspace.analysis_scope(data.db, 1, [selected[0], "forged"], None)
    assert error.value.status_code == 404
    data.actor.actor_ref = "OUTSIDE"
    with pytest.raises(HTTPException) as error:
        await workspace.analysis_scope(data.db, 1, selected, None)
    assert error.value.status_code == 404
    data.actor.actor_ref = "H"
    data.session.add(models.PerformanceProjectMemberSnapshot(id=999, project_id=1, cycle_ref="c", snapshot_version=2, source_snapshot_id=1))
    data.session.commit()
    authorized, contexts = await workspace.analysis_scope(data.db, 1, selected, None)
    assert authorized[2] == {1: set()} and contexts == {}


@pytest.mark.asyncio
async def test_analysis_http_scales_axes_filters_drills_and_real_task_context(analysis_data):
    import json
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.performance.auth_context import PerformanceAccessContext
    data = analysis_data
    members = data.session.scalars(select(models.PerformanceProjectMember).where(models.PerformanceProjectMember.snapshot_id == 100))
    for member in members:
        member.direct_supervisor_employee_no = "H" if member.employee_no == "E1" else "M2"
    data.session.get(models.PerformanceAuthorizationSnapshotPerson, 3).direct_supervisor_employee_no = "TOP"
    data.session.add_all([
        models.PerformanceAuthorizationSnapshotPerson(id=5, snapshot_id=1, employee_no="TOP", display_name="顶层上级"),
        models.PerformanceAuthorizationSnapshotPerson(id=6, snapshot_id=1, employee_no="M2", display_name="二组上级", direct_supervisor_employee_no="TOP"),
    ])
    data.session.commit()
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: PerformanceAccessContext(
        "EMPLOYEE", 1, "姓名H", None, (), (), (), effective_employee_no="H",
    )
    params = {"cycle_id": 1, "scope_keys": json.dumps([rows[0]["scope_key"], rows[1]["scope_key"]])}
    url = "/api/v1/performance/review/calibration-analysis/"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        matrix = await client.get(url + "matrix", params=params)
        assert matrix.status_code == 200, matrix.text
        value = matrix.json()
        assert [rating["key"] for rating in value["ratings"]] == ["S", "A", "B"]
        assert value["ratings"][0]["color"] == "#3370ff" and value["completed_rows"][0]["cells"]["S"]["count"] == 0
        assert value["total"] == 2 and value["indicatorKey"] == "rating:grade"
        assert value["indicators"] == [{"key": "rating:grade", "label": "绩效"}, {"key": "rating:potential", "label": "潜力"}]
        exact_params = {**params, "employee_no": "E2", "page_size": 1}
        exact = await client.get(url + "members", params=exact_params)
        assert exact.status_code == 200, exact.text
        assert exact.json()["total"] == 1 and exact.json()["items"][0]["employee_no"] == "E2"
        later = await client.get(url + "members", params={**exact_params, "page": 2})
        assert later.json()["total"] == 1 and later.json()["items"] == []
        narrow = await client.get(url + "members", params={**exact_params, "scope_keys": json.dumps([rows[1]["scope_key"]])})
        assert narrow.status_code == 200 and narrow.json()["total"] == 0
        assert (await client.get(url + "matrix", params=exact_params)).json() == value
        person = value["completed_rows"][0]["cells"]["A"]["people"][0]
        assert person["task_id"] == 1 and person["node_id"] == "cal" and person["phase_id"] == "p1" and person["can_view_detail"]
        assert person["status"] == "pending" and "due_at" in person
        potential_params = {**params, "indicator_key": "rating:potential"}
        potential = await client.get(url + "matrix", params=potential_params)
        assert potential.status_code == 200, potential.text
        assert potential.json()["indicatorKey"] == "rating:potential"
        assert [rating["key"] for rating in potential.json()["ratings"]] == ["high", "low"]
        row = potential.json()["completed_rows"][0]
        low = await client.get(url + "matrix-members", params={**potential_params, "matrix_level": row["level"], "matrix_rating": "low", "matrix_bu": ""})
        assert low.status_code == 200, low.text
        assert low.json()["total"] == row["cells"]["low"]["count"] == 1
        assert [(item["employee_no"], item["task_id"], item["scope_key"]) for item in low.json()["items"]] == [("E2", 2, rows[0]["scope_key"])]
        comparison = await client.get(url + "comparison", params={**params, "kind": "dimension", "x_key": "rating:grade", "y_key": "rating:potential"})
        assert comparison.status_code == 200, comparison.text
        compared = comparison.json()
        assert [rating["key"] for rating in compared["xRatings"]] == ["S", "A", "B"]
        assert [rating["key"] for rating in compared["yRatings"]] == ["high", "low"]
        assert compared["counts"] == [[0, 1, 0], [0, 1, 0]]
        self_final = await client.get(url + "comparison", params={**params, "kind": "self-final", "x_key": "self:self:rating:grade", "y_key": "rating:grade"})
        assert self_final.status_code == 200 and self_final.json()["total"] == 1
        assert self_final.json()["counts"][1][2] == 1
        for dimension in ("department", "sequence"):
            report = await client.get(url + "statistics", params={**params, "dimension": dimension})
            assert report.status_code == 200, report.text
            report = report.json()
            assert report["distribution"] == {"S": 0, "A": 2, "B": 0}
            assert report["departments"][0]["children"] and set(report["heatLevels"]) == {"S", "A", "B"}
        single = {**params, "scope_keys": json.dumps([rows[1]["scope_key"]])}
        for scope_params, expected in ((single, {"姓名H"}), (params, {"姓名H", "二组上级"})):
            team = await client.get(url + "statistics", params={**scope_params, "dimension": "team"})
            assert team.status_code == 200, team.text
            assert team.json()["distribution"] == {"S": 0, "A": len(expected), "B": 0}
            roots = {row["name"]: row for row in team.json()["departments"]}
            assert roots.keys() == expected
            assert all(row["counts"]["A"] == 1 and not row["children"] for row in roots.values())
            row_key = roots["姓名H"]["id"]
            assert row_key == "team:顶层上级/姓名H"
            drill = await client.get(url + "statistics-members", params={
                **scope_params, "dimension": "team", "row_key": row_key, "rating_key": "A",
            })
            assert drill.status_code == 200, drill.text
            assert [person["employee_no"] for person in drill.json()["items"]] == ["E1"]
        filtered = {**params, "filters": json.dumps({"logic": "and", "conditions": [{"key": "name", "op": "in", "values": ["E2"]}]})}
        mismatched = await client.get(url + "members", params={**filtered, "employee_no": "E1"})
        assert mismatched.status_code == 200 and mismatched.json()["total"] == 0
        for kind, total_key in (("matrix", "total"), ("statistics", "totalParticipants"), ("members", "total")):
            response = await client.get(url + kind, params=filtered)
            assert response.status_code == 200, response.text
            assert response.json()[total_key] == 1
        members = await client.get(url + "members", params=filtered)
        member = members.json()["items"][0]
        assert member["employee_no"] == "E2" and member["task_id"] == 2 and member["root_review_id"] != member["task_id"]
        assert member["scope_key"] == rows[0]["scope_key"] and member["can_view_detail"]
        options = await client.get(url + "filter-options", params={**filtered, "key": "rating:grade"})
        assert options.status_code == 200, options.text
        assert [option["value"] for option in options.json()["fields"][0]["options"]] == ["S", "A", "B"]
        names = await client.get(url + "filter-options", params={**params, "scope_keys": json.dumps([rows[1]["scope_key"]]), "key": "name", "keyword": "E"})
        assert [option["value"] for option in names.json()["fields"][0]["options"]] == ["E1"]
        drill = await client.get(url + "statistics-members", params={**filtered, "dimension": "level", "rating_key": "A"})
        assert drill.status_code == 200 and drill.json()["total"] == 1
        drill = await client.get(url + "comparison-members", params={**filtered, "kind": "dimension", "x_key": "rating:grade", "y_key": "rating:potential", "x_rating_key": "A", "y_rating_key": "low"})
        assert drill.status_code == 200 and drill.json()["total"] == 1
        for bu, employee in (("BU一", "E1"), ("", "E2")):
            drill = await client.get(url + "matrix-members", params={**params, "matrix_level": value["completed_rows"][0]["level"], "matrix_rating": "A", "matrix_bu": bu})
            assert drill.status_code == 200, drill.text
            assert drill.json()["total"] == 1 and drill.json()["items"][0]["employee_no"] == employee
        zero = await client.get(url + "matrix-members", params={**params, "matrix_level": value["completed_rows"][0]["level"], "matrix_rating": "S"})
        assert zero.status_code == 200 and zero.json()["total"] == 0
        for kind, extra in (("matrix", {"indicator_key": "forged"}), ("matrix-members", {"matrix_level": "forged", "matrix_rating": "A"}), ("matrix-members", {"matrix_level": value["completed_rows"][0]["level"], "matrix_rating": "forged"}), ("statistics-members", {"row_key": "forged"}), ("members", {"filters": "{}"}), ("members", {"page_size": 201})):
            invalid = await client.get(url + kind, params={**params, **extra})
            assert invalid.status_code == 422, invalid.text
        for raw in ("[]", "{}", "[1]", "not-json", json.dumps([rows[0]["scope_key"], "forged"])):
            invalid = await client.get(url + "members", params={**exact_params, "scope_keys": raw})
            assert invalid.status_code == (404 if "forged" in raw else 422)


@pytest.mark.asyncio
async def test_analysis_filters_use_manager_standard_and_visible_live_status(analysis_results, monkeypatch):
    import json
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.performance import auth_rule_service
    from app.performance.auth_context import PerformanceAccessContext

    data, _ = analysis_results
    visibility = {"leader": ["department", "employment_status"]}
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value=visibility))
    monkeypatch.setattr(routes, "hydrate_avatar_rows", AsyncMock())
    roster = AsyncMock(return_value=[
        SimpleNamespace(employment_status="在职", employee_type="正式", direct_supervisor_employee_no="E1"),
        SimpleNamespace(employment_status="在职", employee_type="实习", direct_supervisor_employee_no="E2"),
    ])
    monkeypatch.setattr(auth_rule_service, "load_rule_roster_people", roster)
    original_get = data.db.get

    async def get(model, key):
        if model is models.PerformanceManagerStandardSetting:
            return SimpleNamespace(manager_standard="specific_employee_type_underling", specific_employee_types=["正式"])
        return await original_get(model, key)

    monkeypatch.setattr(data.db, "get", get)
    employed, departed = [data.session.get(models.PerformanceAuthorizationSnapshotPerson, key) for key in (1, 2)]
    employed.live_employment_status, employed.employment_status = "在职", "离职"
    departed.live_employment_status, departed.employment_status = "离职", "在职"
    for member in data.session.scalars(select(models.PerformanceProjectMember)):
        member.employment_status = (employed if member.employee_no == "E1" else departed).employment_status
    for task in data.tasks:
        if task.project_id == 2:
            task.revoked_at = datetime.now(UTC)
    data.session.commit()
    keys = [row["scope_key"] for row in (await workspace.list_scopes(data.db, 1, None))["tasks"]]
    assert len(keys) == 4

    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: PerformanceAccessContext(
        "EMPLOYEE", 1, "姓名H", None, (), (), (), effective_employee_no="H",
    )
    status_key = "current_employment_status"
    url = "/api/v1/performance/review/calibration-analysis/"

    def query(scopes, *conditions):
        params = {"cycle_id": 1, "scope_keys": json.dumps(scopes)}
        if conditions:
            params["filters"] = json.dumps({"logic": "and", "conditions": [
                {"key": key, "op": op, "values": [value]} for key, op, value in conditions
            ]})
        return params

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        options = await client.get(url + "filter-options", params={**query(keys), "fields_only": True})
        assert options.status_code == 200, options.text
        fields = {field["key"]: field for field in options.json()["fields"]}
        assert [option["value"] for option in fields["is_manager"]["options"]] == ["manager", "not_manager"]
        assert [option["value"] for option in fields[status_key]["options"]] == ["在职", "离职"]
        roster.assert_not_awaited()

        for scopes in (keys[:1], keys[:2], keys):
            for key, op, value, employee in (("is_manager", "in", "manager", "E1"), (status_key, "eq", "离职", "E2")):
                params = query(scopes, (key, op, value))
                for endpoint, total_key in (("members", "total"), ("matrix", "total"), ("statistics", "totalParticipants"), ("statistics-members", "total")):
                    response = await client.get(url + endpoint, params=params)
                    assert response.status_code == 200, response.text
                    result = response.json()
                    assert result[total_key] == 1
                    if "items" in result:
                        assert [item["employee_no"] for item in result["items"]] == [employee]
                        assert "filter_values" not in result["items"][0]

        params = query(keys, ("is_manager", "not_in", "manager"), (status_key, "ne", "在职"))
        match = await client.get(url + "members", params=params)
        assert [item["employee_no"] for item in match.json()["items"]] == ["E2"]
        assert (await client.get(url + "members", params={**params, "page_size": 1, "page": 2})).json()["total"] == 1
        unauthorized = await client.get(url + "members", params=query(keys[1:2], (status_key, "eq", "离职")))
        assert unauthorized.status_code == 200 and unauthorized.json()["total"] == 0

        for unknown in (None, "未知"):
            departed.live_employment_status = unknown
            data.session.commit()
            for op, value in (("eq", "在职"), ("ne", "离职")):
                response = await client.get(url + "members", params=query(keys, (status_key, op, value)))
                assert response.status_code == 200, response.text
                assert [item["employee_no"] for item in response.json()["items"]] == ["E1"]

        departed.live_employment_status = "离职"
        data.session.commit()
        project_member_rows = routes._project_member_rows

        async def hide_one_row(*args, **kwargs):
            items, ratings = await project_member_rows(*args, **kwargs)
            for item in items:
                if item.employee_no == "E2":
                    item.visible_profile_fields = [key for key in item.visible_profile_fields if key != "employment_status"]
            return items, ratings

        monkeypatch.setattr(routes, "_project_member_rows", hide_one_row)
        for op, value in (("eq", "离职"), ("ne", "在职")):
            response = await client.get(url + "members", params=query(keys, (status_key, op, value)))
            assert response.status_code == 200 and response.json()["total"] == 0

        visibility["leader"].remove("employment_status")
        options = await client.get(url + "filter-options", params={**query(keys), "fields_only": True})
        assert options.status_code == 200 and status_key not in {field["key"] for field in options.json()["fields"]}
        for op in ("eq", "ne"):
            response = await client.get(url + "members", params=query(keys, (status_key, op, "在职")))
            assert response.status_code == 422 and response.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.mark.asyncio
async def test_analysis_history_scopes_reauthorize_and_do_not_use_management(analysis_data, monkeypatch):
    data = analysis_data
    monkeypatch.setattr(routes, "_report_project_scope", AsyncMock(side_effect=AssertionError("management scope forbidden")))
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    authorized, _contexts = await workspace.analysis_scope(data.db, 1, [rows[0]["scope_key"]], None)
    async def history_loader(cycle_id):
        return await workspace.history_analysis_scope(data.db, cycle_id, None)
    report, *_ = await routes._report_comparison_data(1, "history", None, data.db, None, None, None, None, None, authorized_scope=authorized, history_scope_loader=history_loader)
    assert report.emptyReason == "NO_HISTORY" and report.historyCycles == []
    with pytest.raises(HTTPException) as error:
        await routes._report_comparison_data(1, "history", None, data.db, None, None, None, None, 2, authorized_scope=authorized, history_scope_loader=history_loader)
    assert error.value.status_code == 422
    previous = data.session.get(models.PerformanceCycle, 2)
    previous.start_at, previous.end_at = datetime(2026, 1, 1), datetime(2026, 6, 30)
    config = deepcopy(data.nodes[0].config)
    config["template"] = {"include_final_result": True}
    data.session.add_all([
        models.PerformanceAuthorizationSnapshot(id=2, cycle_ref="old", status="LOCKED"),
        models.PerformanceProject(id=3, project_ref="old-project", cycle_ref="old", name="历史项目", status="STARTED", settings={}),
        models.PerformanceProjectNodeSnapshot(id=30, project_id=3, node_id="old-cal", node_type="calibration", name="历史校准", node_order=1, config=config),
        models.PerformanceProjectMemberSnapshot(id=300, project_id=3, cycle_ref="old", snapshot_version=1, source_snapshot_id=1),
        models.PerformanceProjectMember(id=701, snapshot_id=300, employee_no="E1", display_name="历史E1"),
        models.PerformanceNodeTask(id=301, project_id=3, cycle_ref="old", member_snapshot_id=300, node_snapshot_id=30, target_employee_no="E1", handler_ref="H", phase_id="p1", task_kind="calibration", status="pending", answers={}),
    ])
    data.session.commit()
    report, *_ = await routes._report_comparison_data(1, "history", None, data.db, None, None, None, None, 2, authorized_scope=authorized, history_scope_loader=history_loader)
    assert report.historyCycleId == 2 and report.total == 1
    assert [rating.key for rating in report.xRatings] == ["S", "A", "B"]
    import json
    filtered, members, schema = await workspace.filtered_analysis_scope(data.db, authorized, None, json.dumps({"logic": "and", "conditions": [{"key": "history_rating:2:grade", "op": "in", "values": ["A"]}]}))
    assert filtered[2] == {1: {"E1"}} and [member.employee_no for member in members] == ["E1"]
    assert next(field for field in schema["_filter_fields"] if field["key"] == "history_rating:2:grade")["options"][0]["value"] == "S"
    old_key = (await workspace.list_scopes(data.db, 2, None))["tasks"][0]["scope_key"]
    with pytest.raises(HTTPException) as error:
        await workspace.analysis_scope(data.db, 1, [old_key], None)
    assert error.value.status_code == 404
    data.session.get(models.PerformanceNodeTask, 301).revoked_at = datetime.now(UTC)
    data.session.commit()
    report, *_ = await routes._report_comparison_data(1, "history", None, data.db, None, None, None, None, None, authorized_scope=authorized, history_scope_loader=history_loader)
    assert report.emptyReason == "NO_HISTORY"
    routes._report_project_scope.assert_not_awaited()


@pytest.mark.asyncio
async def test_analysis_revoked_delegation_denied_and_cross_project_overlap_conflicts(analysis_data):
    data = analysis_data
    grant(data, 11, 1, "R")
    data.session.commit()
    data.actor.actor_ref = "R"
    row = (await workspace.list_scopes(data.db, 1, None))["tasks"][0]
    authorized, contexts = await workspace.analysis_scope(data.db, 1, [row["scope_key"]], None)
    assert authorized[2] == {1: {"E1"}} and contexts[(1, "E1")]["task_id"] == 1
    data.session.get(models.PerformanceNodeTaskAuthorization, 11).status = "REVOKED"
    data.session.commit()
    with pytest.raises(HTTPException) as error:
        await workspace.analysis_scope(data.db, 1, [row["scope_key"]], None)
    assert error.value.status_code == 404
    data.actor.actor_ref = "H"
    rows = (await workspace.list_scopes(data.db, 1, None))["tasks"]
    authorized, _contexts = await workspace.analysis_scope(data.db, 1, [item["scope_key"] for item in rows], None)
    with pytest.raises(HTTPException) as error:
        await routes._aggregate_project_matrix(authorized[1], authorized[2], None, data.db, reject_conflicts=True)
    assert error.value.status_code == 409 and error.value.detail == "CYCLE_MEMBER_OVERLAP_UNRESOLVED"
