import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import Column, JSON, MetaData, Table, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from starlette.requests import Request

from app.performance import projects_router as router
from app.performance.auth_context import PerformanceAccessContext, management_request_context
from app.performance.management_scope import MANAGEMENT_FEATURES, management_projects, named_project_scope
from app.performance.models import (
    PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceCycle,
    PerformanceFocusGroup, PerformanceHrbpPermission, PerformanceOtherPermissionSetting, PerformanceProject, PerformanceProjectMember,
    PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceRole, PerformanceNodeTask, PerformanceNodeTaskAuthorization,
    PerformanceResultOpening, PerformanceResultReconsideration,
)


def context(role="hrbp", project=None):
    return PerformanceAccessContext(
        subject_type="EMPLOYEE", subject_id=1, display_name="管理人", account_type=None,
        portal_entry_permissions=("performance.app",), role_grants=(),
        permission_codes=("performance.cycles.manage", "performance.projects.manage"),
        effective_employee_no="ADMIN", management_role=role, management_cycle_id=1,
        management_project_id=project,
    )


@pytest.mark.asyncio
async def test_permanent_exclusion_full_limited_and_switched_scopes(scope_db, monkeypatch):
    from dataclasses import replace
    from app.performance import auth_context

    db = scope_db
    db.insert(PerformanceProjectMember, id=14, snapshot_id=10, employee_no="ADMIN", display_name="管理人", organization_ref="集团/A")
    db.session.commit()
    project = await db.get(PerformanceProject, 1)
    key = "performance.frontend.data-view"
    assert await router._project_data_scope(context(), project, db, key) == {"VISIBLE1"}
    assert await router._project_data_scope(context("project_admin"), project, db, key) == {"VISIBLE1", "HIDDEN", "GLOBAL_HIDDEN", "OUTSIDE1"}
    resolve = auth_context.resolve_trusted_performance_actor

    async def switched(session, ctx, **kwargs):
        if ctx.subject_id == 8:
            return auth_context.TrustedPerformanceActor("EMPLOYEE", "VISIBLE1")
        return await resolve(session, ctx, **kwargs)

    monkeypatch.setattr(auth_context, "resolve_trusted_performance_actor", switched)
    for role in ("hrbp", "project_admin"):
        ctx = replace(context(role), operator_user_id=8, switch_session_id="active")
        scope = await router._project_data_scope(ctx, project, db, key)
        assert scope == (set() if role == "hrbp" else {"HIDDEN", "GLOBAL_HIDDEN", "OUTSIDE1"})
        assert await router._limited_project_role(ctx, project, db, scope) == (role == "hrbp")
    assert await router._project_data_scope(context(), project, db, key) == {"VISIBLE1"}


@pytest.fixture
def scope_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    metadata = MetaData()
    models = [PerformanceCycle, PerformanceProject, PerformanceAuthorizationSnapshot,
              PerformanceAuthorizationSnapshotPerson, PerformanceHrbpPermission, PerformanceRole,
              PerformanceProjectMemberSnapshot, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask,
              PerformanceNodeTaskAuthorization, PerformanceResultOpening, PerformanceResultReconsideration, PerformanceFocusGroup, PerformanceOtherPermissionSetting]
    tables = {model: Table(model.__tablename__, metadata, *[
        Column(column.name, JSON() if isinstance(column.type, JSONB) else column.type,
               primary_key=column.primary_key, nullable=True) for column in model.__table__.columns
    ]) for model in models}
    metadata.create_all(engine)
    session = Session(engine)
    def insert(model, **values):
        session.execute(tables[model].insert().values(**values))
    insert(PerformanceCycle, id=1, cycle_ref="C1", name="本周期", start_at=datetime(2026, 1, 1, tzinfo=UTC))
    insert(PerformanceCycle, id=2, cycle_ref="C2", name="其他周期")
    insert(PerformanceAuthorizationSnapshot, id=1, cycle_ref="C1")
    insert(PerformanceAuthorizationSnapshotPerson, id=1, snapshot_id=1, employee_no="ADMIN", display_name="管理人")
    for index, role in enumerate(("hrbp", "project_admin"), 1):
        insert(PerformanceRole, id=index, code=f"performance.{role}", role_type="MANAGEMENT", is_active=True,
               function_permission_keys=list(MANAGEMENT_FEATURES) + ["performance.frontend.export-members"])
    insert(PerformanceHrbpPermission, id=1, cycle_ref="C1", hrbp_employee_no="ADMIN", scope=["集团/A"], invisible_people=["HIDDEN"])
    for project_id in (1, 2, 3):
        insert(PerformanceProject, id=project_id, cycle_ref="C1" if project_id != 3 else "C2", project_ref=f"P{project_id}",
               name=f"项目{project_id}", status="STARTED", administrator_employee_nos=["ADMIN"], administrators=["管理人"], settings={"data_managers": ["PROJECT_ADMIN", "HRBP"]})
        insert(PerformanceProjectMemberSnapshot, id=project_id * 10, project_id=project_id, cycle_ref="C1" if project_id != 3 else "C2")
        for offset, (no, organization) in enumerate(((f"VISIBLE{project_id}", "集团/A/子部门"), (f"OUTSIDE{project_id}", "集团/B"), ("HIDDEN", "集团/A"), ("GLOBAL_HIDDEN", "集团/A"))):
            insert(PerformanceProjectMember, id=project_id * 10 + offset, snapshot_id=project_id * 10,
                   employee_no=no, display_name=no, organization_ref=organization, position_level="P5")
    # Earlier membership cannot enlarge the current HRBP scope.
    insert(PerformanceProjectMemberSnapshot, id=1, project_id=1, cycle_ref="C1")
    insert(PerformanceProjectMember, id=100, snapshot_id=1, employee_no="OLD", display_name="历史", organization_ref="集团/A")
    session.commit()
    monkeypatch.setattr(router, "_global_hrbp_invisible_people", AsyncMock(return_value={"GLOBAL_HIDDEN"}))
    db = SimpleNamespace(
        execute=AsyncMock(side_effect=session.execute), scalar=AsyncMock(side_effect=session.scalar),
        get=AsyncMock(side_effect=session.get), session=session, insert=insert,
    )
    yield db
    session.close()
    engine.dispose()


@pytest.mark.asyncio
async def test_history_archive_navigation_and_named_permissions(scope_db):
    from app.performance.assessment_roles import ROLE_REVIEWEE
    from app.performance.history_archive import HISTORY_PROJECT_REF
    from app.performance.navigation_service import resolve_frontend_access

    db = scope_db
    project = db.session.get(PerformanceProject, 1)
    project.status, project.project_ref = "ARCHIVED", HISTORY_PROJECT_REF
    db.session.get(PerformanceProject, 2).status = "ARCHIVED"
    db.insert(PerformanceProjectMember, id=14, snapshot_id=10, employee_no="ADMIN", organization_ref="集团/A")
    db.insert(PerformanceRole, id=3, code=ROLE_REVIEWEE, role_type="ASSESSMENT", is_system=True, is_active=True)
    db.insert(PerformanceProjectNodeSnapshot, id=1, project_id=1, node_type="result_view")
    db.insert(PerformanceProjectNodeSnapshot, id=2, project_id=1, node_type="evaluation")
    db.session.commit()
    key = "performance.frontend.data-view"
    for role, allowed in (("project_admin", {"VISIBLE1", "OUTSIDE1", "HIDDEN", "GLOBAL_HIDDEN"}), ("hrbp", {"VISIBLE1"})):
        assert await management_projects(1, context(role), db) == [(project, allowed)]
        assert await management_projects(1, context(role), db, (key,)) == [(project, allowed)]
        for operation in (*MANAGEMENT_FEATURES, "performance.frontend.export-members"):
            if operation != key:
                with pytest.raises(HTTPException) as denied:
                    await named_project_scope(context(role), project, db, operation)
                assert denied.value.status_code == 403
        with pytest.raises(HTTPException) as denied:
            await management_projects(1, context(role), db, (key, "performance.frontend.authorize-evaluation-tasks"))
        assert denied.value.status_code == 403
    access = await resolve_frontend_access(db, context(None))
    assert access.management_features == {1: {key}}
    assert await router._project_data_scope(context(None), project, db, key) == access.management_scopes[1]
    assert not access.workbench_projects and not access.review_projects
    with pytest.raises(HTTPException, match='RESULT_NOT_FOUND'):
        await router.read_my_project_results(1, context(None), db)
    db.insert(PerformanceResultOpening, id=1, project_id=1, cycle_ref="C1", employee_no="ADMIN", opened_at=datetime(2026, 1, 1))
    db.session.commit()
    access = await resolve_frontend_access(db, context(None))
    assert access.member_project_ids == {1}
    assert access.workbench_projects == access.review_projects == [(project, db.session.get(PerformanceCycle, 1))]
    assert access.visible_node_ids_by_project == {1: {1}}
    assert not access.own_task_project_ids


@pytest.mark.asyncio
async def test_admin_access_rechecks_target_cycle_after_snapshot_removal(scope_db, monkeypatch):
    from dataclasses import replace
    from app.performance.navigation_service import resolve_frontend_access
    from app.performance.subject_visibility_service import resolve_subject_visibility_role, subject_read_batch

    db = scope_db
    project = db.session.get(PerformanceProject, 1)
    db.session.delete(db.session.get(PerformanceRole, 1))
    db.session.get(PerformanceCycle, 2).start_at = datetime(2025, 1, 1, tzinfo=UTC)
    db.insert(PerformanceAuthorizationSnapshot, id=2, cycle_ref="C2")
    db.insert(PerformanceAuthorizationSnapshot, id=3, cycle_ref="EMPTY")
    db.insert(PerformanceAuthorizationSnapshotPerson, id=2, snapshot_id=2, employee_no="ADMIN", display_name="管理人")
    db.insert(PerformanceAuthorizationSnapshotPerson, id=3, snapshot_id=1, employee_no="TWIN", display_name="管理人")
    db.session.commit()
    named = replace(context("project_admin"), permission_codes=(), switch_session_id="synthetic-switch", operator_user_id=8)
    from app.performance import auth_context
    trusted = auth_context.resolve_trusted_performance_actor
    async def resolve(session, ctx, **kwargs):
        if ctx.subject_id == 8:
            return auth_context.TrustedPerformanceActor("EMPLOYEE", "TWIN")
        return await trusted(session, ctx, **kwargs)
    monkeypatch.setattr(auth_context, "resolve_trusted_performance_actor", resolve)
    ordinary = replace(named, management_role=None)
    monkeypatch.setattr(router, "_opening_role_grants", AsyncMock(return_value=[]))
    key = "performance.frontend.data-view"
    node = SimpleNamespace(config={})
    for allowed in (True, False):
        if not allowed:
            db.session.delete(db.session.get(PerformanceAuthorizationSnapshotPerson, 1))
            db.session.commit()
        db.execute.reset_mock()
        access = await resolve_frontend_access(SimpleNamespace(execute=db.execute), ordinary)
        people_query = db.execute.await_args_list[0].args[0]
        assert {(snapshot.cycle_ref, person.employee_no if person else None) for person, snapshot in db.session.execute(people_query)} == {
            ("C1", "ADMIN" if allowed else None), ("C2", "ADMIN"),
        }
        assert access.actor_refs_by_cycle == {"C1": "ADMIN", "C2": "ADMIN"}
        assert {p.id for p, _ in access.management_projects_by_role["project_admin"]} == ({1, 2, 3} if allowed else {3})
        assert {p.id for p, _ in access.manage_projects} == ({1, 2, 3} if allowed else {3})
        db.scalar.reset_mock()
        with subject_read_batch(db):
            for ctx in (named, ordinary):
                if allowed:
                    assert await router._project_data_scope(ctx, project, db, key) == {"VISIBLE1", "OUTSIDE1", "HIDDEN", "GLOBAL_HIDDEN"}
                else:
                    with pytest.raises(HTTPException) as denied:
                        await router._project_data_scope(ctx, project, db, key)
                    assert denied.value.status_code == 403
                assert await resolve_subject_visibility_role(db, ctx, "ADMIN", None, node, project) == ("activity_manager" if allowed else "other")
            assert bool(await router._opening_access_grants(db, ordinary, [project])) == allowed
        checks = [call.args[0] for call in db.scalar.await_args_list if "performance_authorization_snapshot_people" in str(call.args[0])]
        assert len(checks) == 1
        assert checks[0].compile().params["employee_no_1"] == "ADMIN" and checks[0].compile().params["cycle_ref_1"] == "C1"


@pytest.mark.asyncio
async def test_named_roles_are_independent_and_cycle_manager_cannot_expand_scope(scope_db):
    db = scope_db
    project = db.session.get(PerformanceProject, 1)
    assert await router._project_data_scope(context(), project, db, "performance.frontend.data-view") == {"VISIBLE1"}
    assert await router._project_data_scope(context("project_admin"), project, db, "performance.frontend.data-view") == {"VISIBLE1", "OUTSIDE1", "HIDDEN", "GLOBAL_HIDDEN"}
    assert not router._can_manage_project(context(), project)
    assert not router._is_cycle_manager(context())
    permitted = await management_projects(1, context(project=2), db, ("performance.frontend.data-view",))
    assert [(project.id, scope) for project, scope in permitted] == [(2, {"VISIBLE2"})]


@pytest.mark.asyncio
async def test_object_result_authorization_uses_current_cycle_configuration_and_project_snapshot(scope_db, monkeypatch):
    from dataclasses import replace
    from app.performance.authorization_service import (
        ObjectAuthorizationRequest, PerformanceObjectAuthorizationDenied, PerformanceObjectAuthorizationService,
    )
    from app.performance.models import PerformanceDynamicIdentityAssignment

    db = scope_db
    PerformanceDynamicIdentityAssignment.__table__.create(db.session.get_bind())
    db.session.get(PerformanceAuthorizationSnapshot, 1).status = "LOCKED"
    db.insert(PerformanceAuthorizationSnapshotPerson, id=20, snapshot_id=1, employee_no="VISIBLE1",
              display_name="成员", department="周期旧组织", hrbp_employee_no="LEGACY")
    db.session.add(PerformanceDynamicIdentityAssignment(
        id=1, snapshot_id=1, actor_type="EMPLOYEE", actor_ref="LEGACY", identity_type="HRBP",
        target_type="EMPLOYEE", target_ref="VISIBLE1", source_type="MANUAL", is_active=True,
    ))
    member = db.session.get(PerformanceProjectMember, 10)
    member.hrbp_employee_no = "LEGACY"
    db.insert(PerformanceHrbpPermission, id=2, cycle_ref="C2", hrbp_employee_no="LEGACY", scope=["集团/A"], invisible_people=[])
    db.insert(PerformanceHrbpPermission, id=3, cycle_ref="C1", hrbp_employee_no="SECOND", scope=["集团/A"], invisible_people=[])
    db.session.commit()
    hidden = AsyncMock(return_value={"GLOBAL_HIDDEN"})
    monkeypatch.setattr("app.performance.hrbp_scope_service.global_hrbp_invisible_people", hidden)
    service = PerformanceObjectAuthorizationService(db)
    request = ObjectAuthorizationRequest(cycle_ref="C1", employee_no="VISIBLE1", actor_type="EMPLOYEE",
        actor_ref="ADMIN", action="RESULT_READ", cycle_status="ACTIVE", node_status="OPEN", record_status="PUBLISHED", project_id=1)

    await service.authorize(request)
    await service.authorize(replace(request, actor_ref="SECOND"))
    for denied in (replace(request, actor_ref="LEGACY"), replace(request, project_id=3),
                   replace(request, employee_no="HIDDEN"), replace(request, employee_no="GLOBAL_HIDDEN"),
                   replace(request, project_id=None)):
        with pytest.raises(PerformanceObjectAuthorizationDenied):
            await service.authorize(denied)
    db.session.delete(db.session.get(PerformanceHrbpPermission, 1))
    db.session.commit()
    with pytest.raises(PerformanceObjectAuthorizationDenied):
        await service.authorize(request)
    await service.authorize(replace(request, actor_ref="SECOND"))


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["disabled", "function", "selected", "admin_number"])
async def test_named_identity_revocations_do_not_borrow_other_role(scope_db, change):
    db = scope_db
    project = db.session.get(PerformanceProject, 1)
    role = db.session.get(PerformanceRole, 2)
    if change == "disabled":
        role.is_active = False
    elif change == "function":
        role.function_permission_keys = []
    elif change == "selected":
        project.settings = {"data_managers": ["HRBP"]}
    else:
        project.administrator_employee_nos = []
    db.session.flush()
    with pytest.raises(HTTPException) as error:
        await router._project_data_scope(context("project_admin"), project, db, "performance.frontend.data-view")
    assert error.value.status_code == 403
    assert await router._project_data_scope(context(), project, db, "performance.frontend.data-view") == {"VISIBLE1"}


@pytest.mark.asyncio
async def test_cross_cycle_and_explicit_project_conflicts_are_rejected(scope_db):
    for ctx, project_id in ((context(), 3), (context(project=2), 1)):
        with pytest.raises(HTTPException) as error:
            await named_project_scope(ctx, scope_db.session.get(PerformanceProject, project_id), scope_db, "performance.frontend.data-view")
        assert error.value.status_code == 404
    with pytest.raises(HTTPException) as error:
        await management_projects(1, context(project=3), scope_db)
    assert error.value.status_code == 404


@pytest.mark.parametrize("query,path,code", [
    ("management_role=unknown", {}, 422),
    ("management_role=hrbp&project_id=2", {"project_id": 1}, 404),
    ("management_role=hrbp&cycle_id=2", {"cycle_id": 1}, 404),
    ("management_role=hrbp&cycle_id=0", {}, 422),
])
def test_request_scope_rejects_invalid_role_and_path_conflicts(query, path, code):
    request = Request({"type": "http", "query_string": query.encode(), "path_params": path})
    with pytest.raises(HTTPException) as error:
        management_request_context(request, context(None))
    assert error.value.status_code == code


def test_request_scope_uses_project_path_without_project_query_and_preserves_old_callers():
    request = Request({"type": "http", "query_string": b"management_role=hrbp&cycle_id=1", "path_params": {"project_id": 2}})
    selected = management_request_context(request, context(None))
    assert (selected.management_role, selected.management_cycle_id, selected.management_project_id) == ("hrbp", 1, 2)
    old = context(None)
    assert management_request_context(Request({"type": "http", "query_string": b"project_id=2"}), old) is old


@pytest.mark.asyncio
async def test_handler_and_member_reminder_cannot_bypass_selected_scope(scope_db, monkeypatch):
    project = scope_db.session.get(PerformanceProject, 1)
    node = SimpleNamespace(node_type="evaluation")
    task = SimpleNamespace(target_employee_no="OUTSIDE1", revoked_at=None, handler_ref="ADMIN")
    assert not await router._authorize_task_delegation(task, node, project, context(), "ADMIN", scope_db, active_by_task={})
    from app.performance import member_reminders
    with pytest.raises(HTTPException) as error:
        await member_reminders._member_scope(project, "OUTSIDE1", context(), scope_db, source_task_id=123)
    assert error.value.status_code == 403
    with pytest.raises(HTTPException) as error:
        await router._project_member_detail(project, "OUTSIDE1", context(), scope_db, skip_scope=True)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_named_opening_grants_and_add_candidates_retain_only_selected_scope(scope_db):
    project = scope_db.session.get(PerformanceProject, 1)
    grants = await router._opening_access_grants(scope_db, context(), [project])
    for employee, expected in (("VISIBLE1", True), ("OUTSIDE1", False), ("HIDDEN", False)):
        assert router._result_opening_scope(context(), grants, project, SimpleNamespace(employee_no=employee)) is expected
    candidates = [SimpleNamespace(employee_no="NEW", organization_ref="集团/A"), SimpleNamespace(employee_no="OTHER", organization_ref="集团/B")]
    assert await router._reviewee_management_scope(context(), project, candidates, scope_db) == {"NEW"}


@pytest.mark.asyncio
async def test_overview_preserves_sidebar_but_filters_content_and_lists_both_roles(scope_db, monkeypatch):
    db = scope_db
    cycle = db.session.get(PerformanceCycle, 1)
    monkeypatch.setattr(router, "resolve_frontend_access", AsyncMock(return_value=SimpleNamespace(cycles=[cycle])))
    completion = AsyncMock(return_value=[])
    monkeypatch.setattr(router, "_project_completion_nodes", completion)
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=[]))
    monkeypatch.setattr(router, "_result_opening_candidates", AsyncMock(return_value=([], {})))
    result = await router.project_management_overview(1, context(), db, project_id=2)
    assert [item["key"] for item in result["categories"]] == ["hrbp", "project_admin"]
    assert [item["project_id"] for item in result["projects"]] == [1, 2]
    assert result["active_role"] == "hrbp"
    assert [project.id for project in completion.await_args.args[0]] == [2]
    assert completion.await_args.kwargs["scopes"] == {2: {"VISIBLE2"}}
    default = await router._named_management_overview(1, None, context(None), db)
    assert default["active_role"] == "hrbp"


@pytest.mark.asyncio
async def test_management_timeline_includes_reconsideration_workbench_excludes_it(scope_db):
    db = scope_db
    for index, kind in enumerate(("work_summary", "result_reconsideration"), 1):
        db.insert(PerformanceProjectNodeSnapshot, id=index, project_id=1, node_id=f"N{index}", name=kind,
                  node_type=kind, node_order=index, config={"time": {}, "template": {}})
    db.session.commit()
    project = db.session.get(PerformanceProject, 1)
    result = await router.project_management_timeline(1, 1, context(), db)
    assert [item["node_type"] for item in result] == ["work_summary", "result_reconsideration"]
    assert [item["node_type"] for item in await router._project_timeline(project, db)] == ["work_summary"]


def seed_matrix_ratings(db, project_id, *fields):
    db.insert(PerformanceProjectNodeSnapshot, id=100 + project_id, project_id=project_id, node_id="matrix-final",
              name="矩阵终评", node_type="evaluation", node_order=99, config={"template": {
                  "include_final_result": True,
                  "content": [{"type": "rating", "name": label, "items": [{"id": field_id, "label": label}],
                               "options": [{"id": key, "label": key} for key in options]} for field_id, label, options in fields],
              }})


@pytest.mark.asyncio
async def test_cycle_matrix_reuses_aggregation_and_rejects_overlap_and_scale_conflicts(scope_db, monkeypatch):
    db = scope_db
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    final = AsyncMock(return_value=([{"key": "A", "label": "A"}], {}, ["scale1"]))
    monkeypatch.setattr(router, "_project_final_ratings", final)
    result = await router.project_management_matrix(1, None, context(), db)
    assert result.total == 2 and result.pending_count == 2
    assert [call.args[1] for call in final.await_args_list] == [{"VISIBLE1"}, {"VISIBLE2"}]
    db.session.get(PerformanceProjectMember, 20).employee_no = "VISIBLE1"
    db.session.commit()
    with pytest.raises(HTTPException) as overlap:
        await router.project_management_matrix(1, None, context(), db)
    assert overlap.value.detail == "CYCLE_MEMBER_OVERLAP_UNRESOLVED"
    db.session.get(PerformanceProjectMember, 20).employee_no = "VISIBLE2"
    db.session.commit()
    final.side_effect = [([], {}, [[("A", "A", None, None)]]), ([], {}, [[("B", "B", None, None)]])]
    with pytest.raises(HTTPException) as conflict:
        await router.project_management_matrix(1, None, context(), db)
    assert conflict.value.detail == "RATING_SCALE_CONFLICT"


@pytest.mark.parametrize("difference", ["color", "id", "label", "code", "order", "overlap"])
def test_management_cycle_analysis_checks_rating_meaning_not_cross_project_color(scope_db, monkeypatch, difference):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    db = scope_db
    colors = {"A": "#3370ff", "B": "#f54a45"}
    for project_id in (1, 2):
        employee = f"VISIBLE{project_id}"
        options = [{"id": key, "label": f"评级{key}", "code": key, "color": color} for key, color in colors.items()]
        if project_id == 2:
            if difference == "overlap":
                employee = "VISIBLE1"
                db.session.get(PerformanceProjectMember, 20).employee_no = employee
            elif difference == "order":
                options.reverse()
            else:
                options[0][difference] = "#34a853" if difference == "color" else "different"
        db.insert(PerformanceProjectNodeSnapshot, id=100 + project_id, project_id=project_id, node_id="final",
                  node_type="evaluation", node_order=1, config={"template": {"include_final_result": True,
                      "content": [{"type": "rating", "name": "绩效", "options": options,
                                   "items": [{"id": "grade", "label": "绩效"}]}]}})
        db.insert(PerformanceNodeTask, id=project_id, project_id=project_id, cycle_ref="C1",
                  member_snapshot_id=project_id * 10, node_snapshot_id=100 + project_id, target_employee_no=employee,
                  task_kind="evaluation", status="completed", submitted_at=datetime(2026, 9, 20, tzinfo=UTC),
                  answers={"grade": "A" if project_id == 1 else "B"})
    db.session.commit()
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "hydrate_avatar_rows", AsyncMock())
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    app.dependency_overrides[router.get_session] = lambda: db
    app.dependency_overrides[router.get_performance_access_context] = lambda: context()
    url = "/api/v1/performance/project-management"
    with TestClient(app) as client:
        matrix = client.get(f"{url}/matrix", params={"cycle_id": 1})
        report = client.get(f"{url}/statistics", params={"cycle_id": 1, "dimension": "department"})
        comparison = client.get(f"{url}/comparison", params={"cycle_id": 1, "kind": "dimension"})
        self_final = client.get(f"{url}/self-final-comparison", params={"cycle_id": 1})
    responses = (matrix, report, comparison, self_final)

    if difference == "color":
        for response in responses:
            assert response.status_code == 200, response.text
        matrix_data, report_data = matrix.json(), report.json()
        assert (matrix_data["total"], matrix_data["completed_count"], matrix_data["pending_count"]) == (2, 2, 0)
        assert {key: cell["count"] for key, cell in matrix_data["completed_rows"][0]["cells"].items()} == {"A": 1, "B": 1}
        assert report_data["totalParticipants"] == 2
        assert report_data["distribution"] == {"A": 1, "B": 1}
        for data in (matrix_data, report_data):
            assert {rating["key"]: rating["color"] for rating in data["ratings"]} == colors
    else:
        detail = "CYCLE_MEMBER_OVERLAP_UNRESOLVED" if difference == "overlap" else "RATING_SCALE_CONFLICT"
        for response in responses:
            assert (response.status_code, response.json()["detail"]) == (409, detail)


@pytest.mark.asyncio
async def test_cycle_matrix_keeps_mixed_defaults_and_never_falls_back_when_explicit(scope_db, monkeypatch):
    db = scope_db
    seed_matrix_ratings(db, 1, ("grade", "绩效", ("A",)), ("potential", "潜力", ("high",)))
    seed_matrix_ratings(db, 2, ("quality", "质量", ("A",)))
    db.session.commit()
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "hydrate_avatar_rows", AsyncMock())

    async def effective(project, nodes, tasks, db):
        employee = f"VISIBLE{project.id}"
        task = SimpleNamespace(target_employee_no=employee, id=project.id, submitted_at=datetime(2026, 1, 1, tzinfo=UTC))
        return {(project.id * 10, employee): {"source_task": task, "answers": {"grade": "A", "potential": "high", "quality": "A"}}}

    monkeypatch.setattr(router, "_effective_project_results", effective)
    default = await router.project_management_matrix(1, None, context(), db)
    assert default.indicatorKey is None and default.indicatorLabel == "各项目默认"
    assert default.completed_rows[0].cells["A"].count == 2
    explicit = await router.project_management_matrix(1, None, context(), db, indicator_key="rating:potential")
    assert explicit.indicatorKey == "rating:potential"
    assert [rating.key for rating in explicit.ratings] == ["high"]
    assert [person.employee_no for person in explicit.completed_rows[0].cells["high"].people] == ["VISIBLE1"]
    assert [person.employee_no for person in explicit.pending_rows[0].cells["pending"].people] == ["VISIBLE2"]


@pytest.mark.asyncio
async def test_exact_result_view_scope_matches_list_intersection_in_sqlite(scope_db):
    from app.performance.models import PerformanceDynamicIdentityAssignment as Assignment
    from app.performance.result_view_scope import resolve_result_view_scope

    db = scope_db
    Assignment.__table__.create(db.session.get_bind())
    db.session.get(PerformanceProject, 1).administrator_employee_nos = ["ADMIN"]
    for i, (employee, manager) in enumerate((("VISIBLE1", "ADMIN"), ("LEAD", "ADMIN"), ("VISIBLE2", "LEAD"),
                                             ("OLD", "ADMIN"), ("LOOP", "BACK"), ("BACK", "LOOP")), 2):
        db.insert(PerformanceAuthorizationSnapshotPerson, id=i, snapshot_id=1, employee_no=employee,
                  display_name=employee, direct_supervisor_employee_no=manager)
    db.session.add(Assignment(id=1, snapshot_id=1, actor_type="EMPLOYEE", actor_ref="ADMIN", identity_type="CALIBRATOR",
                              target_type="EMPLOYEE", target_ref="OUTSIDE2", source_type="MANUAL", is_active=True))
    db.insert(PerformanceProjectMember, id=101, snapshot_id=10, employee_no="OUTSIDE2", organization_ref="集团/B")
    db.insert(PerformanceProjectMember, id=102, snapshot_id=20, employee_no="LOOP", organization_ref="集团/B")
    db.insert(PerformanceProjectMember, id=103, snapshot_id=10, employee_no="HR_ONLY", organization_ref="集团/A")
    for i, (mode, members, followers) in enumerate(((1, ["OUTSIDE2", "VISIBLE1", "HIDDEN", "HR_ONLY", "OLD"], []),
                                                   (2, ["OUTSIDE1"], ["ADMIN"]), (0, ["GLOBAL_HIDDEN"], ["OTHER"])), 1):
        db.insert(PerformanceFocusGroup, id=i, cycle_ref="C1", tab="activity", project_ref="P1", view_permission=mode,
                  employee_nos=members, followee_user_ids=followers)
    db.session.commit()

    async def scope(kind, **filters):
        return await resolve_result_view_scope(db, context(None), cycle_id=1, kind=kind, **filters)

    for kind, expected in (("team", {1: {"VISIBLE1"}, 2: {"VISIBLE2"}}),
                           ("focus", {1: {"VISIBLE1", "OUTSIDE1", "OUTSIDE2", "HR_ONLY"}})):
        full = await scope(kind)
        assert full.scopes == expected
        for project_id in (1, 2, 3):
            for employee_no in ("VISIBLE1", "VISIBLE2", "OUTSIDE1", "OUTSIDE2", "HIDDEN", "GLOBAL_HIDDEN", "HR_ONLY", "OLD", "LOOP", "VISIBLE"):
                exact = await scope(kind, project_id=project_id, employee_no=employee_no)
                allowed = employee_no in full.scopes.get(project_id, ())
                assert exact.scopes == ({project_id: {employee_no}} if allowed else {})
                assert [p.id for p in exact.projects] == ([project_id] if allowed else [])
                assert (exact.cycle.id, exact.actor_ref) == (1, "ADMIN")

    db.execute.reset_mock()
    assert (await scope("team", project_id=2, employee_no="VISIBLE2")).scopes == {2: {"VISIBLE2"}}
    queries = {call.args[0].column_descriptions[0]["entity"]: call.args[0] for call in db.execute.await_args_list}
    chain = queries[PerformanceAuthorizationSnapshotPerson]
    assert "WITH RECURSIVE" in str(chain) and "VISIBLE2" in chain.compile().params.values()
    assert {p.employee_no for p in db.session.scalars(chain)} == {"VISIBLE2", "LEAD", "ADMIN"}
    assert db.session.scalars(queries[Assignment]).all() == []
    assert "VISIBLE2" in queries[Assignment].compile().params.values()
    assert [p.id for p in db.session.scalars(queries[PerformanceProject])] == [2]
    assert [(p, m.employee_no) for p, m in db.session.execute(queries[PerformanceProjectMemberSnapshot])] == [(2, "VISIBLE2")]

    db.insert(PerformanceAuthorizationSnapshotPerson, id=20, snapshot_id=1, employee_no="NAMESAKE", display_name="管理人")
    db.session.get(PerformanceProject, 1).administrator_employee_nos = ["NAMESAKE"]
    db.session.commit()
    assert (await scope("focus", project_id=1, employee_no="OUTSIDE1")).scopes == {}
    assert (await scope("focus")).scopes == {1: {"VISIBLE1", "OUTSIDE2", "HR_ONLY"}}
    db.session.delete(db.session.get(PerformanceHrbpPermission, 1))
    db.session.get(PerformanceProject, 2).status = "DRAFT"
    db.session.commit()
    assert (await scope("focus", project_id=1, employee_no="HR_ONLY")).scopes == {}
    assert (await scope("team", project_id=2, employee_no="VISIBLE2")).scopes == {}


def test_result_view_matrix_uses_only_team_and_focus_authorized_dimensions(scope_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance import result_view_scope as views
    from app.performance.auth_context import get_performance_access_context

    db = scope_db
    seed_matrix_ratings(db, 1, ("grade", "绩效", ("A",)), ("potential", "潜力", ("high",)))
    seed_matrix_ratings(db, 2, ("private", "不可见项目维度", ("X",)))
    db.insert(PerformanceFocusGroup, id=1, cycle_ref="C1", tab="activity", project_ref="P1", view_permission=1,
              employee_nos=["OUTSIDE1", "VISIBLE2"])
    db.session.commit()
    monkeypatch.setattr(views, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")))
    target = lambda employee: SimpleNamespace(target_ref=employee, target_type=views.DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE)
    assignments = AsyncMock(return_value={
        views.DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER: [target("VISIBLE1")],
        views.DYNAMIC_IDENTITY_TYPE_CALIBRATOR: [target("OUTSIDE1"), target("VISIBLE2")],
    })
    monkeypatch.setattr(views.PerformanceAuthorizationSnapshotService, "resolve_scopes_batch", assignments)
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "hydrate_avatar_rows", AsyncMock())
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    app.dependency_overrides[get_performance_access_context] = lambda: context(None)
    app.dependency_overrides[get_session] = lambda: db
    with TestClient(app) as client:
        for kind, employee in [("team", "VISIBLE1"), ("focus", "OUTSIDE1")]:
            url = f"/api/v1/performance/result-views/{kind}/matrix"
            query = {"cycle_id": 1, "indicator_key": "rating:potential"}
            result = client.get(url, params=query)
            assert result.status_code == 200, result.text
            assert [item["key"] for item in result.json()["indicators"]] == ["rating:grade", "rating:potential"]
            assert result.json()["indicatorKey"] == "rating:potential"
            assert [rating["key"] for rating in result.json()["ratings"]] == ["high"]
            assert [person["employee_no"] for person in result.json()["pending_rows"][0]["cells"]["pending"]["people"]] == [employee]
            invalid = client.get(url, params={**query, "indicator_key": "rating:private"})
            assert (invalid.status_code, invalid.json()["detail"]) == (422, "INVALID_INDICATOR_KEY")
        assignments.return_value = {}
        denied = client.get(url, params={**query, "indicator_key": "rating:private"})
        assert (denied.status_code, denied.json()["detail"]) == (403, "RESULT_VIEW_FORBIDDEN")


@pytest.mark.parametrize("entry", ["team", "focus", "task"])
def test_readonly_matrix_members_matches_filtered_cell_and_preserves_access(entry, scope_db, monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from app.performance import result_view_scope as views

    db = scope_db
    seed_review_analysis(db, monkeypatch)
    for task_id in (1, 2, 3):
        db.session.get(PerformanceNodeTask, task_id).task_kind = "evaluation"
    primary = db.session.get(PerformanceProjectMember, 10)
    primary.bu = " 工程 "
    primary.department = "不可披露部门"
    second_project, second = {"team": (2, "VISIBLE2"), "focus": (2, "OUTSIDE2"), "task": (1, "VISIBLE10")}[entry]
    db.insert(PerformanceProjectMember, id=19, snapshot_id=10, employee_no="VISIBLE10", display_name="VISIBLE10", position_level="P5")
    db.insert(PerformanceNodeTask, id=8, project_id=1, cycle_ref="C1", node_snapshot_id=11, member_snapshot_id=10,
              target_employee_no="VISIBLE10", handler_ref="ADMIN", phase_id="P1", task_kind="evaluation", status="pending")
    db.insert(PerformanceFocusGroup, id=1, cycle_ref="C1", tab="semester", view_permission=1,
              employee_nos=["VISIBLE1", "OUTSIDE2"])
    for project_id in (1, 2):
        seed_matrix_ratings(db, project_id, ("grade", "绩效", ("A", "B")), ("potential", "潜力", ("high", "low")))
    for index, (project_id, employee, potential) in enumerate([
        (1, "VISIBLE1", "high"), (1, "VISIBLE10", "low"), (1, "OUTSIDE1", "high"), (1, "HIDDEN", "high"),
        (2, "VISIBLE2", "low"), (2, "OUTSIDE2", "low"),
    ], 200):
        db.insert(PerformanceNodeTask, id=index, project_id=project_id, cycle_ref="C1", node_snapshot_id=100 + project_id,
                  member_snapshot_id=project_id * 10, target_employee_no=employee, task_kind="evaluation", status="completed",
                  submitted_at=datetime(2026, 1, 2, tzinfo=UTC), answers={"grade": "A", "potential": potential})
    db.session.commit()
    actor = SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")
    monkeypatch.setattr(views, "resolve_trusted_performance_actor", AsyncMock(return_value=actor))
    assignments = AsyncMock(return_value={
        views.DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER: [SimpleNamespace(target_ref=employee, target_type=views.DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE)
            for employee in ("VISIBLE1", "VISIBLE2")],
        views.DYNAMIC_IDENTITY_TYPE_CALIBRATOR: [SimpleNamespace(target_ref="OUTSIDE2", target_type=views.DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE)],
    })
    monkeypatch.setattr(views.PerformanceAuthorizationSnapshotService, "resolve_scopes_batch", assignments)
    monkeypatch.setattr(views, "load_cycle_hrbp_scopes", AsyncMock(return_value=[]))
    monkeypatch.setattr(router, "load_subject_visibility_rules", AsyncMock(return_value={"leader": ["position_level"]}))
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "hydrate_avatar_rows", AsyncMock())
    monkeypatch.setattr(router, "hydrate_project_member_rows", AsyncMock())
    monkeypatch.setattr(router, "_communication_progress_detail", AsyncMock(return_value={}))
    monkeypatch.setattr(router, "_previous_published_position_levels", AsyncMock(return_value={}))
    resolve_result_detail = router._project_member_detail
    result_detail = AsyncMock(return_value={})
    monkeypatch.setattr(router, "_project_member_detail", result_detail)
    task_detail = AsyncMock(return_value={})
    monkeypatch.setattr(router, "_template_task_detail", task_detail)
    monkeypatch.setattr(router, "_project_data_scope", AsyncMock(side_effect=AssertionError("management data scope must not be called")))
    monkeypatch.setattr(router, "_task_management_scope_or_empty", AsyncMock(side_effect=AssertionError("member actions must not be checked")))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    app.dependency_overrides[router.get_session] = lambda: db

    async def request_context(request: Request):
        return context(request.query_params.get("management_role"))

    app.dependency_overrides[router.get_performance_access_context] = request_context
    url = f"/api/v1/performance/result-views/{entry}/matrix"
    scope = {"cycle_id": 1}
    if entry == "task":
        url = "/api/v1/performance/workbench/tasks/N11/analysis/matrix"
        scope = {"project_id": 1, "phase_id": "P1"}
    selected = {"matrix_level": "P5", "matrix_rating": "A"}
    filters = json.dumps({"logic": "or", "conditions": [
        {"key": "name", "op": "eq", "values": ["VISIBLE1"]},
        {"key": "name", "op": "eq", "values": ["OUTSIDE1"]},
    ]})
    with TestClient(app) as client:
        def get(url, params):
            response = client.get(url, params={**scope, **params})
            assert response.status_code == 200, response.text
            return response.json()

        def members(**params):
            return get(url + "/members", {**selected, **params})

        matrix = get(url, {})
        page = members(page_size=1, sort_by="name", sort_order="asc")
        assert page["total"] == matrix["completed_rows"][0]["cells"]["A"]["count"] == 2
        assert (page["page"], page["page_size"]) == (1, 1)
        expected = sorted([(1, "VISIBLE1"), (second_project, second)], key=lambda pair: pair[1])
        assert [(item["project_id"], item["employee_no"]) for item in page["items"]] == expected[:1]
        second_page = members(page=2, page_size=1, sort_by="name", sort_order="asc")
        assert second_page["total"] == 2
        assert [(item["project_id"], item["employee_no"]) for item in second_page["items"]] == expected[1:]
        all_items = members(sort_by="name", sort_order="desc")["items"]
        assert [(item["project_id"], item["employee_no"]) for item in all_items] == expected[::-1]
        assert next(item for item in all_items if item["employee_no"] == "VISIBLE1")["root_review_id"] == 10
        for item in all_items:
            assert item["visible_profile_fields"] == ["position_level"] and item["department"] is None
            assert item["can_view_detail"] and item["task_id"] is None and item["task_map"] == []
            assert not item["can_authorize"] and not item["can_remind"]
        assert [item["employee_no"] for item in members(matrix_bu="")["items"]] == [second]
        assert [item["employee_no"] for item in members(matrix_bu="工程")["items"]] == ["VISIBLE1"]
        assert members(keyword="OUTSIDE1")["total"] == 0
        assert [item["employee_no"] for item in members(employee_no="VISIBLE1")["items"]] == ["VISIBLE1"]
        assert members(employee_no="OUTSIDE1")["total"] == 0
        assert members(matrix_rating="B")["total"] == 0
        assert members(indicator_key="rating:potential", matrix_rating="high")["total"] == get(url, {"indicator_key": "rating:potential"})["completed_rows"][0]["cells"]["high"]["count"] == 1
        filtered = members(filters=filters)
        assert filtered["total"] == get(url, {"filters": filters})["completed_rows"][0]["cells"]["A"]["count"] == 1
        assert [item["employee_no"] for item in filtered["items"]] == ["VISIBLE1"]
        if entry != "task":
            list_url = f"/api/v1/performance/result-views/{entry}/members"
            visible = get(list_url, {"filters": filters, "page_size": 1, "sort_by": "name", "sort_order": "desc"})
            assert visible["total"] == 1
            assert [item["employee_no"] for item in visible["items"]] == ["VISIBLE1"]
            assert visible["items"][0]["department"] is None and not visible["items"][0]["can_authorize"]
            assert not get(list_url, {"filters": filters, "page_size": 1, "page": 2})["items"]
        if entry == "team":
            async def managers(_db, items):
                for item in items:
                    item.filter_values["is_manager"] = "manager" if item.employee_no == "VISIBLE1" else "not_manager"

            completion = AsyncMock(return_value=[])
            monkeypatch.setattr(router, "_inject_is_manager_values", managers)
            monkeypatch.setattr(router, "_project_completion_nodes", completion)
            overview_filter = json.dumps({"logic": "and", "conditions": [{"key": "is_manager", "op": "eq", "values": ["manager"]}]})
            overview = get("/api/v1/performance/result-views/team/overview", {"filters": overview_filter})
            assert overview["member_count"] == 1 and completion.await_args.kwargs["scopes"] == {1: {"VISIBLE1"}, 2: set()}
        rejected = [({"matrix_level": "forged"}, 422, "INVALID_MATRIX_LEVEL"), ({"matrix_rating": "forged"}, 422, "INVALID_RATING_KEY"),
                    ({"indicator_key": "forged"}, 422, "INVALID_INDICATOR_KEY"), ({"filters": "invalid"}, 422, "INVALID_MEMBER_FILTER"),
                    ({"management_role": "project_admin"}, 422, "MANAGEMENT_REVIEW_SCOPE_CONFLICT" if entry == "task" else "MANAGEMENT_RESULT_SCOPE_CONFLICT")]
        if entry == "task":
            rejected += [({"project_id": 2}, 403, "REVIEW_ANALYSIS_FORBIDDEN"), ({"phase_id": "missing"}, 403, "REVIEW_ANALYSIS_FORBIDDEN")]
        else:
            rejected += [({"cycle_id": 999}, 404, "CYCLE_NOT_FOUND"), ({"cycle_id": 2}, 403, "RESULT_VIEW_FORBIDDEN")]
        for overrides, status, detail in rejected:
            response = client.get(url + "/members", params={**scope, **selected, **overrides})
            assert (response.status_code, response.json()["detail"]) == (status, detail)
        if entry == "task":
            detail_url = "/api/v1/performance/tasks/1/template-task"
            assert client.get(detail_url, params={"view": "drawer", "employee_no": "VISIBLE1"}).status_code == 200
            assert task_detail.await_args.args[0].id == 1
            for other_employee in ("OUTSIDE1", "HIDDEN"):
                denied = client.get(detail_url, params={"view": "drawer", "employee_no": other_employee})
                assert (denied.status_code, denied.json()["detail"]) == (404, "TASK_NOT_FOUND")
            for task_id in (1, 8):
                db.session.get(PerformanceNodeTask, task_id).revoked_at = datetime(2026, 1, 3, tzinfo=UTC)
            db.session.commit()
            assert client.get(detail_url, params={"view": "drawer"}).status_code == 404
        else:
            detail_root = f"/api/v1/performance/result-views/{entry}/projects"
            assert client.get(f"{detail_root}/1/members/VISIBLE1/detail", params={"cycle_id": 1, "view": "drawer", "root_review_id": 10}).status_code == 200
            assert result_detail.await_args.kwargs["visibility_role"] == "leader"
            denied = client.get(f"{detail_root}/1/members/OUTSIDE1/detail", params={"cycle_id": 1, "view": "drawer"})
            assert (denied.status_code, denied.json()["detail"]) == (404, "PROJECT_MEMBER_NOT_FOUND")

            duplicate_id, duplicate_task_id = (20, 204) if entry == "team" else (21, 205)
            db.session.get(PerformanceProjectMember, duplicate_id).employee_no = "VISIBLE1"
            db.session.get(PerformanceNodeTask, duplicate_task_id).target_employee_no = "VISIBLE1"
            db.session.commit()
            same_employee_page = members()
            assert same_employee_page["total"] == 2
            assert {(row["project_id"], row["employee_no"], row["root_review_id"]) for row in same_employee_page["items"]} == {
                (1, "VISIBLE1", 10), (2, "VISIBLE1", duplicate_id),
            }
            assert [row["project_id"] for row in members(indicator_key="rating:potential", matrix_rating="high")["items"]] == [1]
            assert [row["project_id"] for row in members(matrix_bu="")["items"]] == [2]
            duplicate_detail_url = f"{detail_root}/2/members/VISIBLE1/detail"
            assert client.get(duplicate_detail_url, params={"cycle_id": 1, "view": "drawer", "root_review_id": duplicate_id}).status_code == 200
            assert result_detail.await_args.args[4] == duplicate_id
            with monkeypatch.context() as detail_patch:
                detail_patch.setattr(router, "_project_member_detail", resolve_result_detail)
                denied = client.get(duplicate_detail_url, params={"cycle_id": 1, "view": "drawer", "root_review_id": 10})
            assert (denied.status_code, denied.json()["detail"]) == (404, "PROJECT_MEMBER_NOT_FOUND")
            db.session.get(PerformanceProjectMember, duplicate_id).position_level = "P6"
            db.session.commit()
            assert [row["project_id"] for row in members()["items"]] == [1]
            assert [row["project_id"] for row in members(matrix_level="P6")["items"]] == [2]
            assignments.return_value = {}
        assert client.get(url + "/members", params={**scope, **selected}).status_code == 403


def test_management_matrix_drilldown_uses_actual_scoped_api_and_exact_cell_counts(scope_db, monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance import member_reminders
    from app.performance.auth_context import get_performance_access_context

    db = scope_db
    db.session.get(PerformanceProjectMember, 10).bu = " 工程 "
    db.session.get(PerformanceProjectMember, 21).employee_no = "VISIBLE1"  # outside scope in project 2
    db.insert(PerformanceFocusGroup, id=1, cycle_ref="C1", name="二组", view_permission=1,
              employee_nos=["VISIBLE2", "OUTSIDE1"], tab="semester")
    for project_id in (1, 2):
        seed_matrix_ratings(db, project_id, ("grade", "绩效", ("A", "B")), ("potential", "潜力", ("high", "low")))
    seed_matrix_ratings(db, 3, ("hidden", "其他周期指标", ("hidden",)))
    db.session.commit()
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "hydrate_avatar_rows", AsyncMock())
    monkeypatch.setattr(router, "hydrate_project_member_rows", AsyncMock())
    monkeypatch.setattr(router, "load_subject_visibility_rules", AsyncMock(return_value={"hrbp": []}))
    monkeypatch.setattr(router, "_communication_progress_detail", AsyncMock(return_value={}))
    monkeypatch.setattr(member_reminders, "preload_member_reminders", AsyncMock())
    monkeypatch.setattr(member_reminders, "can_remind_member", AsyncMock(return_value=False))

    async def final(project, employees, _db, **kwargs):
        potential = kwargs.get("indicator_key") == "rating:potential"
        keys = ("high", "low") if potential else ("A", "B")
        return ([{"key": key, "label": key} for key in keys],
                {employee: (1, 1, "", {"key": keys[1] if potential and project.id == 2 else keys[0]}) for employee in employees}, ["scale"])

    monkeypatch.setattr(router, "_project_final_ratings", final)
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")

    async def selected_context(request: Request):
        return management_request_context(request, context(None))

    app.dependency_overrides[get_performance_access_context] = selected_context
    app.dependency_overrides[get_session] = lambda: db
    url = "/api/v1/performance/project-management/matrix"
    scope = {"cycle_id": 1, "management_role": "hrbp"}
    selected = {**scope, "matrix_level": "P5", "matrix_rating": "A"}
    with TestClient(app) as client:
        matrix = client.get(url, params=scope).json()
        assert matrix["indicatorKey"] == "rating:grade"
        assert [item["key"] for item in matrix["indicators"]] == ["rating:grade", "rating:potential"]
        cell = matrix["completed_rows"][0]["cells"]["A"]
        potential = {**scope, "indicator_key": "rating:potential"}
        switched = client.get(url, params=potential)
        assert switched.status_code == 200 and switched.json()["indicatorLabel"] == "潜力"
        low = client.get(url + "/members", params={**potential, "matrix_level": "P5", "matrix_rating": "low", "matrix_bu": ""})
        assert low.status_code == 200
        assert low.json()["total"] == switched.json()["completed_rows"][0]["cells"]["low"]["count"] == 1
        assert [item["employee_no"] for item in low.json()["items"]] == ["VISIBLE2"]
        for endpoint, query in [(url, scope), (url + "/members", selected)]:
            invalid = client.get(endpoint, params={**query, "indicator_key": "rating:hidden"})
            assert (invalid.status_code, invalid.json()["detail"]) == (422, "INVALID_INDICATOR_KEY")
        page = client.get(url + "/members", params={**selected, "page_size": 1, "sort_by": "name", "sort_order": "desc"})
        assert page.status_code == 200
        assert page.json()["total"] == cell["count"] == 2
        assert [(item["project_id"], item["employee_no"], item["root_review_id"]) for item in page.json()["items"]] == [(2, "VISIBLE2", 20)]
        for query, employees in [({"page": 2, "page_size": 1, "sort_by": "name", "sort_order": "desc"}, ["VISIBLE1"]),
                                 ({"matrix_bu": ""}, ["VISIBLE2"]), ({"matrix_bu": "工程"}, ["VISIBLE1"]),
                                 ({"matrix_bu": "missing"}, []), ({"keyword": "OUTSIDE"}, []),
                                 ({"employee_no": "VISIBLE1"}, ["VISIBLE1"]), ({"employee_no": "VISIBLE"}, []),
                                 ({"employee_no": "OUTSIDE1"}, []), ({"project_id": 2, "employee_no": "VISIBLE1"}, []),
                                 ({"project_id": 2}, ["VISIBLE2"]), ({"matrix_rating": "B"}, [])]:
            result = client.get(url + "/members", params={**selected, **query})
            assert result.status_code == 200
            assert [item["employee_no"] for item in result.json()["items"]] == employees
        filters = json.dumps({"logic": "or", "conditions": [
            {"key": "people_group", "op": "in", "values": ["1"]},
            {"key": "name", "op": "eq", "values": ["OUTSIDE1"]},
        ]})
        cell = client.get(url, params={**scope, "filters": filters}).json()["completed_rows"][0]["cells"]["A"]
        drilldown = client.get(url + "/members", params={**selected, "filters": filters})
        assert [item["employee_no"] for item in drilldown.json()["items"]] == ["VISIBLE2"]
        assert drilldown.json()["total"] == cell["count"] == 1
        statistics = url.removesuffix("matrix") + "statistics"
        report = client.get(statistics, params={**scope, "filters": filters})
        assert report.status_code == 200, report.text
        assert report.json()["totalParticipants"] == 1
        report_people = client.get(statistics + "/members", params={**scope, "filters": filters, "rating_key": "A"})
        assert report_people.status_code == 200, report_people.text
        assert [item["employee_no"] for item in report_people.json()["items"]] == ["VISIBLE2"]
        candidate_params = {**scope, "filters": filters, "rating_key": "A", "candidates_only": True, "keyword": "visible"}
        report_candidates = client.get(statistics + "/members", params=candidate_params)
        assert report_candidates.status_code == 200, report_candidates.text
        assert [item["employee_no"] for item in report_candidates.json()["items"]] == ["VISIBLE2"]
        assert client.get(statistics + "/members", params={**scope, "filters": filters, "rating_key": "A", "employee_no": "VISIBLE1"}).json()["items"] == []
        project_url = "/api/v1/performance/projects/2"
        scoped = {**potential, "project_id": 2, "filters": filters}
        project_matrix = client.get(project_url + "/matrix", params=scoped)
        assert project_matrix.status_code == 200 and project_matrix.json()["indicatorKey"] == "rating:potential"
        project_people = client.get(project_url + "/members", params={**scoped, "matrix_level": "P5", "matrix_rating": "low", "matrix_bu": ""})
        assert project_people.status_code == 200, project_people.text
        assert project_people.json()["total"] == project_matrix.json()["completed_rows"][0]["cells"]["low"]["count"] == 1
        for query, status, detail in [({"project_id": 3}, 404, "PROJECT_NOT_FOUND"), ({"cycle_id": 9}, 404, "CYCLE_NOT_FOUND"),
                                      ({"matrix_level": "invalid"}, 422, "INVALID_MATRIX_LEVEL"), ({"matrix_rating": "invalid"}, 422, "INVALID_RATING_KEY"),
                                      ({"sort_by": "stage:private"}, 422, "INVALID_MEMBER_SORT_KEY"), ({"filters": "invalid"}, 422, "INVALID_MEMBER_FILTER")]:
            rejected = client.get(url + "/members", params={**selected, **query})
            assert (rejected.status_code, rejected.json()["detail"]) == (status, detail)
        assert client.get(url + "/members", params=scope).status_code == 422
        db.session.get(PerformanceProjectMember, 20).employee_no = "VISIBLE1"
        db.session.commit()
        overlap = client.get(url + "/members", params=selected)
        assert (overlap.status_code, overlap.json()["detail"]) == (409, "CYCLE_MEMBER_OVERLAP_UNRESOLVED")
        db.session.get(PerformanceProject, 2).settings = {"data_managers": ["PROJECT_ADMIN"]}
        db.session.commit()
        denied = client.get(url + "/members", params={**selected, "project_id": 2})
        assert (denied.status_code, denied.json()["detail"]) == (403, "PROJECT_DATA_FORBIDDEN")
        for section, args in [("statistics", {}), ("comparison", {"kind": "dimension", "x_rating_key": "A", "y_rating_key": "A"})]:
            denied = client.get(f"/api/v1/performance/project-management/{section}/members", params={**scope, "project_id": 2, **args})
            assert (denied.status_code, denied.json()["detail"]) == (403, "PROJECT_DATA_FORBIDDEN")


@pytest.mark.asyncio
@pytest.mark.parametrize("role,expected", [("hrbp", "hrbp"), ("project_admin", "activity_manager")])
async def test_named_disclosure_role_does_not_borrow_self_or_project_admin(scope_db, role, expected):
    from app.performance.subject_visibility_service import resolve_subject_visibility_role
    project = scope_db.session.get(PerformanceProject, 1)
    member = SimpleNamespace(employee_no="ADMIN", direct_supervisor_employee_no="ADMIN")
    assert await resolve_subject_visibility_role(scope_db, context(role), "ADMIN", member, SimpleNamespace(), project) == expected


@pytest.mark.asyncio
async def test_named_statistics_and_comparison_limit_the_selected_project(scope_db, monkeypatch):
    final = AsyncMock(return_value=([], {}, []))
    self_ratings = AsyncMock(return_value=([], {}, []))
    monkeypatch.setattr(router, "_project_final_ratings", final)
    monkeypatch.setattr(router, "_project_self_ratings", self_ratings)
    result = await router.project_management_statistics(1, "level", context(), scope_db, project_id=2)
    assert result.totalParticipants == 1
    final.assert_awaited_once()
    assert final.await_args.args[0].id == 2 and final.await_args.args[1] == {"VISIBLE2"}
    final.reset_mock()
    await router.project_management_self_final_comparison(1, context(), scope_db, project_id=2)
    assert final.await_args.args[0].id == 2 and self_ratings.await_args.args[1] == {"VISIBLE2"}


def test_actual_api_request_preserves_selected_project_and_rejects_path_tampering(scope_db, monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    async def selected_context(request: Request):
        return management_request_context(request, context(None))
    app.dependency_overrides[get_performance_access_context] = selected_context
    app.dependency_overrides[get_session] = lambda: scope_db
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "_project_final_ratings", AsyncMock(return_value=([], {}, [])))
    with TestClient(app) as client:
        allowed = client.get("/api/v1/performance/project-management/matrix?cycle_id=1&management_role=hrbp&project_id=2")
        assert allowed.status_code == 200 and allowed.json()["total"] == 1
        rejected = client.get("/api/v1/performance/projects/2/members/OUTSIDE2/detail?cycle_id=1&management_role=hrbp&project_id=1")
        assert rejected.status_code == 404
        actions_url = '/api/v1/performance/projects/2/members/VISIBLE2/actions'
        params = dict(cycle_id=1, management_role='hrbp', project_id=2, root_review_id=20)
        actions = client.get(actions_url, params=params)
        assert actions.status_code == 200 and actions.json() == {"can_remove": True, "task_map": []}
        assert client.get(actions_url, params={**params, 'root_review_id': 10}).status_code == 404
        assert client.get(actions_url, params={**params, 'project_id': 1}).status_code == 404
        assert client.get(actions_url.replace('VISIBLE2', 'OUTSIDE2'), params={**params, 'root_review_id': 21}).status_code == 404
        unknown = client.get("/api/v1/performance/project-management/matrix?cycle_id=1&management_role=other")
        assert unknown.status_code == 422


@pytest.mark.asyncio
async def test_member_read_scope_reuse_is_identity_function_and_request_scoped(scope_db):
    from dataclasses import replace
    db = scope_db
    db.info = {}
    project = db.session.get(PerformanceProject, 1)
    ctx = context()
    router._enable_member_read_reuse(db)
    first = await router._project_data_scope(ctx, project, db, "performance.frontend.data-view")
    queries = db.execute.await_count
    first.add("FORGED")
    assert await router._project_data_scope(ctx, project, db, "performance.frontend.data-view") == {"VISIBLE1"}
    assert db.execute.await_count == queries
    assert await router._project_data_scope(ctx, project, db, "performance.frontend.progress") == {"VISIBLE1"}
    assert db.execute.await_count > queries
    switched = replace(ctx, management_role="project_admin")
    assert await router._project_data_scope(switched, project, db, "performance.frontend.data-view") == {"VISIBLE1", "OUTSIDE1", "HIDDEN", "GLOBAL_HIDDEN"}
    role = db.session.get(PerformanceRole, 1)
    role.function_permission_keys = []
    db.session.flush()
    db.info = {}
    router._enable_member_read_reuse(db)
    with pytest.raises(HTTPException) as denied:
        await router._project_data_scope(ctx, project, db, "performance.frontend.data-view")
    assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_light_overview_skips_statistics_and_opening_queries(scope_db, monkeypatch):
    db = scope_db
    cycle = db.session.get(PerformanceCycle, 1)
    monkeypatch.setattr(router, "resolve_frontend_access", AsyncMock(return_value=SimpleNamespace(cycles=[cycle])))
    completion = AsyncMock(side_effect=AssertionError("statistics must be deferred"))
    openings = AsyncMock(side_effect=AssertionError("opening must be deferred"))
    monkeypatch.setattr(router, "_project_completion_nodes", completion)
    monkeypatch.setattr(router, "_opening_project_members", openings)
    result = await router.project_management_overview(1, context(), db, project_id=2, include_statistics=False)
    assert result["completion_nodes"] == []
    assert result["active_role"] == "hrbp"
    assert [project["project_id"] for project in result["projects"]] == [1, 2]
    completion.assert_not_awaited()
    openings.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("sort_order", ["asc", "desc"])
async def test_cycle_member_sql_pagination_filters_before_count_and_skips_empty_projects(scope_db, monkeypatch, sort_order):
    from app.performance.member_columns_service import column_schema
    db = scope_db
    db.session.connection().connection.create_collation("C", lambda a, b: (a > b) - (a < b))
    monkeypatch.setattr(router, "_management_member_schema", AsyncMock(return_value=column_schema(
        [{"key": "rating:first", "label": "第一项目"}, {"key": "rating:second", "label": "第二项目"}], [])))
    visited = []
    async def rows(project, scope, keyword, sort_by, order, actor, session, *, employee_nos):
        visited.append(project.id)
        assert len(employee_nos) == 1
        statement = router.select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == router._latest_member_snapshot_statement(project.id),
            PerformanceProjectMember.employee_no.in_(employee_nos))
        members = db.session.execute(statement).scalars().all()
        return [router.ProjectMemberResponse(id=member.id, root_review_id=member.id, project_id=project.id,
            employee_no=member.employee_no, display_name=member.display_name) for member in members], []
    monkeypatch.setattr(router, "_project_member_rows", rows)
    monkeypatch.setattr(router, "hydrate_project_member_rows", AsyncMock())
    pages = [await router.cycle_project_members(1, None, page, 1, "name", sort_order, context(), db) for page in (1, 2, 3)]
    expected = ["VISIBLE1", "VISIBLE2"] if sort_order == "asc" else ["VISIBLE2", "VISIBLE1"]
    assert [page.items[0].employee_no for page in pages[:2]] == expected
    assert all(page.total == 2 for page in pages)
    assert pages[2].items == [] and len(visited) == 2
    assert all({column.key for column in page.rating_columns} == {"rating:first", "rating:second"} for page in pages)
    filtered = await router.cycle_project_members(1, "VISIBLE2", 1, 1, None, None, context(), db)
    assert filtered.total == 1 and filtered.items[0].employee_no == "VISIBLE2"


@pytest.mark.asyncio
async def test_task_authorization_member_fallback_applies_exact_employee_before_paging(scope_db, monkeypatch):
    db = scope_db
    role = db.session.get(PerformanceRole, 1)
    role.function_permission_keys = [router.TASK_EVALUATION_AUTHORIZATION_KEY]
    db.insert(PerformanceProjectMember, id=19, snapshot_id=10, employee_no="VISIBLE10",
              display_name="A", organization_ref="集团/A")
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="ADMIN")))
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "hydrate_project_member_avatars", AsyncMock())

    async def members(employee_no=None, *, keyword="VISIBLE1", page=1):
        return await router.list_project_members(1, keyword, page, 1, None, None, context(), db, employee_no=employee_no)

    fuzzy = await members()
    assert fuzzy.total == 2 and fuzzy.items[0].employee_no == "VISIBLE10"
    exact = await members("VISIBLE1")
    assert exact.total == 1 and exact.items[0].employee_no == "VISIBLE1"
    assert exact.columns == fuzzy.columns and not exact.items[0].can_view_detail
    page_two = await members("VISIBLE1", page=2)
    assert page_two.total == 1 and page_two.items == []
    for requested, keyword in (("VISIBLE1", "VISIBLE10"), ("OUTSIDE1", "OUTSIDE"), ("OLD", None)):
        empty = await members(requested, keyword=keyword)
        assert empty.total == 0 and empty.items == []
    role.function_permission_keys = []
    db.session.flush()
    with pytest.raises(HTTPException) as denied:
        await members("VISIBLE1")
    assert denied.value.status_code == 403


def seed_review_analysis(db, monkeypatch):
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="ADMIN")))
    for node_id, project_id, kind in ((11, 1, "evaluation"), (12, 1, "work_summary"), (21, 2, "evaluation")):
        db.insert(PerformanceProjectNodeSnapshot, id=node_id, project_id=project_id, node_id=f"N{node_id}", node_type=kind,
                  node_order=1, config={"template": {"executor_role_code": "assessment.direct_manager"}})
    for task_id, node, snapshot, employee, handler, phase, revoked in (
        (1, 11, 10, "VISIBLE1", "ADMIN", "P1", None),
        (2, 11, 10, "OUTSIDE1", "OTHER", "P1", None),
        (3, 11, 10, "HIDDEN", "ADMIN", "P2", None),
        (4, 11, 10, "GLOBAL_HIDDEN", "ADMIN", "P1", datetime(2026, 1, 1)),
        (5, 11, 1, "OLD", "ADMIN", "P1", None),
        (6, 12, 10, "OUTSIDE1", "ADMIN", "P1", None),
        (7, 21, 20, "VISIBLE2", "ADMIN", "P1", None),
    ):
        db.insert(PerformanceNodeTask, id=task_id, project_id=2 if node == 21 else 1, cycle_ref="C1",
                  node_snapshot_id=node, member_snapshot_id=snapshot, target_employee_no=employee,
                  handler_ref=handler, phase_id=phase, revoked_at=revoked, status="completed" if task_id == 1 else "pending")
    db.session.commit()


@pytest.mark.asyncio
async def test_workbench_exact_employee_intersects_handler_phase_state_and_keyword(scope_db, monkeypatch):
    from app.performance import member_reminders

    db = scope_db
    seed_review_analysis(db, monkeypatch)
    db.insert(PerformanceProjectMember, id=19, snapshot_id=10, employee_no="VISIBLE10", display_name="A")
    db.insert(PerformanceNodeTask, id=8, project_id=1, cycle_ref="C1", node_snapshot_id=11,
              member_snapshot_id=10, target_employee_no="VISIBLE10", handler_ref="ADMIN", phase_id="P1", status="completed")
    monkeypatch.setattr(router, "load_subject_visibility_rules", AsyncMock(return_value={"leader": []}))
    monkeypatch.setattr(router, "resolve_subject_visibility_role", AsyncMock(return_value="leader"))
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "hydrate_avatar_bindings", AsyncMock())
    monkeypatch.setattr(member_reminders, "preload_member_reminders", AsyncMock())
    monkeypatch.setattr(member_reminders, "can_remind_member", AsyncMock(return_value=False))

    async def people(employee_no=None, *, state="completed", keyword=None, page=1, sort_by="name"):
        return await router.workbench_task_people("N11", 1, state, context(None), db, keyword=keyword,
            phase_id="P1", page=page, page_size=1, sort_by=sort_by, employee_no=employee_no)

    fuzzy = await people(keyword="VISIBLE1")
    assert fuzzy["total"] == 2 and fuzzy["items"][0]["employee_no"] == "VISIBLE10"
    for sort_by in ("name", "status"):
        exact = await people("VISIBLE1", keyword="VISIBLE1", sort_by=sort_by)
        assert exact["total"] == 1 and exact["items"][0]["task_id"] == 1
        assert exact["columns"] == fuzzy["columns"]
        later = await people("VISIBLE1", sort_by=sort_by, page=2)
        assert later["total"] == 1 and later["items"] == []
    for employee in ("OUTSIDE1", "HIDDEN", "GLOBAL_HIDDEN", "OLD"):
        empty = await people(employee, state="all")
        assert empty["total"] == 0 and empty["items"] == []
    assert (await people(state="all"))["total"] == 2
    assert (await people("VISIBLE1", keyword="VISIBLE10"))["total"] == 0
    assert (await people("VISIBLE1", state="pending"))["total"] == 0


@pytest.mark.asyncio
async def test_review_analysis_scope_uses_handler_phase_and_current_snapshot_not_management(scope_db, monkeypatch):
    seed_review_analysis(scope_db, monkeypatch)
    _, projects, scopes = await router._review_analysis_scope(1, context(None), scope_db, project_id=1, node_id="N11", phase_id="P1")
    assert [project.id for project in projects] == [1]
    assert scopes == {1: {"VISIBLE1"}}
    _, _, all_phases = await router._review_analysis_scope(1, context(None), scope_db, project_id=1, node_id="N11")
    assert all_phases == {1: {"VISIBLE1", "HIDDEN"}}
    with pytest.raises(HTTPException) as mixed:
        await router._review_analysis_scope(1, context("project_admin"), scope_db, project_id=1, node_id="N11")
    assert mixed.value.detail == "MANAGEMENT_REVIEW_SCOPE_CONFLICT"


@pytest.mark.asyncio
async def test_review_analysis_respects_effective_transfer_and_authorization(scope_db, monkeypatch):
    seed_review_analysis(scope_db, monkeypatch)
    scope_db.insert(PerformanceNodeTaskAuthorization, id=1, task_id=1, project_id=1, cycle_ref="C1", status="ACTIVE", authorization_type="TRANSFER", recipient_employee_no="OTHER")
    scope_db.insert(PerformanceNodeTaskAuthorization, id=2, task_id=2, project_id=1, cycle_ref="C1", status="ACTIVE", authorization_type="AUTHORIZE", recipient_employee_no="ADMIN")
    scope_db.session.commit()
    _, _, scopes = await router._review_analysis_scope(1, context(None), scope_db, project_id=1, node_id="N11", phase_id="P1")
    assert scopes == {1: {"OUTSIDE1"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("project_id,node_id,phase_id", [(1, "N12", "P1"), (1, "N11", "missing"), (2, "N11", "P1"), (3, "N11", "P1")])
async def test_review_analysis_scope_rejects_self_cross_project_phase_and_cycle(scope_db, monkeypatch, project_id, node_id, phase_id):
    seed_review_analysis(scope_db, monkeypatch)
    with pytest.raises(HTTPException) as denied:
        await router._review_analysis_scope(1, context(None), scope_db, project_id=project_id, node_id=node_id, phase_id=phase_id)
    assert denied.value.status_code == 403


def test_review_analysis_actual_api_reuses_matrix_reports_and_blocks_scope_tampering(scope_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    seed_review_analysis(scope_db, monkeypatch)
    seed_matrix_ratings(scope_db, 1, ("R", "绩效评级", ("A",)), ("potential", "潜力", ("high",)))
    scope_db.session.get(PerformanceProjectMemberSnapshot, 10).source_snapshot_id = 1
    scope_db.session.get(PerformanceProjectMember, 10).direct_supervisor_employee_no = "ADMIN"
    scope_db.session.get(PerformanceProjectMember, 11).direct_supervisor_employee_no = "ADMIN"
    scope_db.session.get(PerformanceAuthorizationSnapshotPerson, 1).direct_supervisor_employee_no = "TOP"
    scope_db.insert(PerformanceAuthorizationSnapshotPerson, id=2, snapshot_id=1, employee_no="TOP", display_name="顶层上级")
    scope_db.session.commit()
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())

    def rating_result(_project, employees, _db, *, indicator_key=None, **kwargs):
        key = "high" if indicator_key == "rating:potential" else "A"
        return ([{"key": key, "label": key}], {employee: (1, 1, "", {"key": key}) for employee in employees & {"VISIBLE1"}}, [])

    final = AsyncMock(side_effect=rating_result)
    monkeypatch.setattr(router, "_project_final_ratings", final)
    member_page = AsyncMock(return_value=router.ProjectMemberPage(items=[], total=0, page=1, page_size=50, rating_columns=[]))
    monkeypatch.setattr(router, "_report_member_page", member_page)
    options_item = SimpleNamespace(employee_no="VISIBLE1", display_name="VISIBLE1", column_values={"name": "VISIBLE1"}, filter_values={})
    options_schema = {"columns": [{"key": "name", "label": "姓名"}]}
    async def filter_schema(_context, _db, *, authorized, readonly=False):
        if not authorized:
            assert not readonly
            return {"columns": []}
        assert [(project.id, employees) for project, employees in authorized] == [(1, {"VISIBLE1"})]
        assert readonly is True
        return options_schema
    monkeypatch.setattr(router, "_management_member_schema", filter_schema)
    history_cycle = scope_db.session.get(PerformanceCycle, 2)
    history_project = scope_db.session.get(PerformanceProject, 3)
    access = SimpleNamespace(cycles=[history_cycle], manage_projects=[(history_project, history_cycle)])
    frontend_access = AsyncMock(return_value=access)
    monkeypatch.setattr(router, "resolve_frontend_access", frontend_access)
    history_scope = AsyncMock(return_value=[])
    monkeypatch.setattr(router, "_cycle_member_scope", history_scope)
    options_rows = AsyncMock(side_effect=lambda authorized, *_args, **_kwargs: ([options_item], [], 1) if authorized else ([], [], 0))
    monkeypatch.setattr(router, "_authorized_member_rows", options_rows)
    monkeypatch.setattr(router, "hydrate_avatar_rows", AsyncMock())
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    app.dependency_overrides[get_performance_access_context] = lambda: context(None)
    app.dependency_overrides[get_session] = lambda: scope_db
    url = "/api/v1/performance/workbench/tasks/N11/analysis/"
    query = "?project_id=1&phase_id=P1"
    with TestClient(app) as client:
        definitions = client.get(url + "filter-options" + query + "&fields_only=true")
        assert definitions.status_code == 200
        assert definitions.json()["fields"][0]["key"] == "name"
        options_rows.assert_not_awaited()
        frontend_access.assert_awaited_once()
        assert [call.args[0] for call in history_scope.await_args_list] == [2]
        assert history_scope.await_args.kwargs["frontend_access"] is access
        options = client.get(url + "filter-options" + query)
        assert options.status_code == 200
        assert options.json() == definitions.json()
        candidate = client.get(url + "filter-options" + query + "&key=name&keyword=VISIBLE")
        assert candidate.status_code == 200
        assert candidate.json()["fields"][0]["options"][0]["value"] == "VISIBLE1"
        assert client.get(url + "filter-options" + query + "&key=").status_code == 422
        assert client.get(url + "filter-options?project_id=1&phase_id=missing").status_code == 403
        matrix = client.get(url + "matrix" + query)
        assert matrix.status_code == 200
        assert matrix.json()["total"] == matrix.json()["completed_count"] == 1
        assert matrix.json()["indicatorKey"] == "rating:R"
        changed = client.get(url + "matrix" + query + "&indicator_key=rating%3Apotential")
        assert changed.status_code == 200 and changed.json()["indicatorKey"] == "rating:potential"
        assert changed.json()["completed_rows"][0]["cells"]["high"]["people"][0]["employee_no"] == "VISIBLE1"
        invalid = client.get(url + "matrix" + query + "&indicator_key=forged")
        assert (invalid.status_code, invalid.json()["detail"]) == (422, "INVALID_INDICATOR_KEY")
        denied = client.get(url + "matrix?project_id=1&phase_id=missing&indicator_key=forged")
        assert (denied.status_code, denied.json()["detail"]) == (403, "REVIEW_ANALYSIS_FORBIDDEN")
        report = client.get(url + "statistics" + query + "&dimension=level")
        assert report.status_code == 200
        assert report.json()["totalParticipants"] == 1 and report.json()["distribution"] == {"A": 1}
        assert all(call.args[1] == {"VISIBLE1"} for call in final.await_args_list)
        assert client.get(url + "statistics-members" + query + "&dimension=level&rating_key=A").status_code == 200
        assert member_page.await_args.args[2] == {"VISIBLE1"}
        assert member_page.await_args.args[1] == {1: {"VISIBLE1"}}
        assert member_page.await_args.kwargs == {"readonly": True}
        candidates_url = url + "statistics-members" + query + "&dimension=level&rating_key=A&candidates_only=true"
        candidates = client.get(candidates_url + "&keyword=visible")
        assert candidates.status_code == 200
        assert [item["employee_no"] for item in candidates.json()["items"]] == ["VISIBLE1"]
        assert client.get(candidates_url + "&keyword=outside").json()["items"] == []
        assert client.get(url + "statistics-members" + query + "&dimension=level&rating_key=A&employee_no=OUTSIDE1").status_code == 200
        assert member_page.await_args.args[2] == set()
        assert client.get(url + "statistics-members" + query + "&dimension=level&rating_key=A&employee_no=VISIBLE1").status_code == 200
        assert member_page.await_args.args[2] == {"VISIBLE1"}
        team = client.get(url + "statistics" + query + "&dimension=team")
        assert team.status_code == 200
        assert team.json()["totalParticipants"] == 1 and team.json()["distribution"] == {"A": 1}
        roots = team.json()["departments"]
        assert [root["name"] for root in roots] == ["管理人"]
        assert roots[0]["children"] == [] and roots[0]["counts"] == {"A": 1}
        row_key = roots[0]["id"]
        assert row_key == "team:顶层上级/管理人"
        drilldown = client.get(url + "statistics-members", params={
            "project_id": 1, "phase_id": "P1", "dimension": "team", "row_key": row_key, "rating_key": "A",
        })
        assert drilldown.status_code == 200
        assert member_page.await_args.args[1:3] == ({1: {"VISIBLE1"}}, {"VISIBLE1"})
        assert client.get(url + "statistics?project_id=1&phase_id=missing&dimension=team").status_code == 403
        assert client.get(url + "comparison" + query + "&kind=dimension").status_code == 200
        assert client.get(url + "statistics" + query + "&indicator_key=forged").status_code == 422
        assert client.get(url + "statistics-members" + query + "&row_key=forged").status_code == 422
        assert client.get(url + "matrix?project_id=1&phase_id=P2").json()["total"] == 1
        assert client.get(url + "matrix?project_id=2&phase_id=P1").status_code == 403
        assert client.get(url + "matrix?project_id=1&phase_id=missing").status_code == 403
        assert client.get(url + "matrix?project_id=999").status_code == 404
        assert client.get(url + "statistics" + query + "&dimension=forged").status_code == 422
        assert client.get(url + "statistics-members" + query + "&page_size=201").status_code == 422
        scope_db.session.get(PerformanceNodeTask, 1).revoked_at = datetime(2026, 1, 1)
        scope_db.session.commit()
        assert client.get(url + "matrix" + query).status_code == 403


@pytest.mark.asyncio
async def test_history_field_discovery_reuses_navigation_without_bypassing_cycle_actor_or_data_scope(scope_db, monkeypatch):
    db = scope_db
    for cycle_id in range(3, 13):
        db.insert(PerformanceCycle, id=cycle_id, cycle_ref=f"C{cycle_id}", name=f"历史{cycle_id}")
    for cycle_id in (3, 4, 5):
        db.insert(PerformanceProject, id=cycle_id + 1, cycle_ref=f"C{cycle_id}", project_ref=f"P{cycle_id + 1}",
                  name=f"历史项目{cycle_id}", status="STARTED", settings={})
    db.session.commit()
    cycles = [db.session.get(PerformanceCycle, cycle_id) for cycle_id in (2, 3, 4, 5)]
    access = SimpleNamespace(cycles=cycles, manage_projects=[(db.session.get(PerformanceProject, cycle.id + 1), cycle) for cycle in cycles])
    navigation = AsyncMock(return_value=access)
    monkeypatch.setattr(router, "resolve_frontend_access", navigation)
    actor = AsyncMock(side_effect=lambda _db, _context, *, cycle_ref: SimpleNamespace(actor_ref="OTHER" if cycle_ref == "C3" else "ADMIN"))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)

    async def data_scope(_context, project, _db, _feature):
        if project.id == 5:
            raise HTTPException(403)
        return {"VISIBLE"}

    scope = AsyncMock(side_effect=data_scope)
    monkeypatch.setattr(router, "_project_data_scope", scope)
    rating = {"key": "rating:grade", "options": [{"value": "a", "label": "优秀"}]}
    columns = AsyncMock(return_value={"columns": [rating], "_filter_fields": [rating]})
    monkeypatch.setattr(router, "_management_member_schema", columns)
    rows = AsyncMock()
    monkeypatch.setattr(router, "_cycle_member_rows", rows)

    schema = {}
    await router._cycle_member_history_filters(1, [], schema, context(None), db, fields_only=True)

    navigation.assert_awaited_once()
    assert [call.kwargs["cycle_ref"] for call in actor.await_args_list] == ["C1", "C2", "C3", "C4", "C5"]
    assert [call.args[1].id for call in scope.await_args_list] == [3, 5, 6]
    assert [[(project.id, members) for project, members in call.kwargs["authorized"]] for call in columns.await_args_list] == [[(3, {"VISIBLE"})], [(6, {"VISIBLE"})]]
    assert schema["_filter_fields"] == [
        {**rating, "key": "history_rating:2:grade", "group": ["历史周期绩效结果", "其他周期"]},
        {**rating, "key": "history_rating:5:grade", "group": ["历史周期绩效结果", "历史5"]},
    ]
    rows.assert_not_awaited()


def test_communication_sidebar_filter_options_people_and_presets_share_task_scope(scope_db, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance import member_reminders
    from app.performance.auth_context import get_performance_access_context
    from app.performance.member_filter_presets_model import PerformanceMemberFilterPreset

    db = scope_db
    monkeypatch.setattr(member_reminders, "can_remind_member", AsyncMock(return_value=False))
    PerformanceMemberFilterPreset.__table__.create(db.session.get_bind())
    db.get_bind = db.session.get_bind
    db.commit = AsyncMock(side_effect=db.session.commit)
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")))
    monkeypatch.setattr(router, "_communication_progress_detail", AsyncMock(return_value={}))
    monkeypatch.setattr(router, "_previous_published_position_levels", AsyncMock(return_value={}))
    monkeypatch.setattr(router, "_self_summary_template", AsyncMock(return_value={}))
    monkeypatch.setattr(router, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(router, "load_subject_visibility_rules", AsyncMock(return_value={"leader": ["position_level"], "activity_manager": []}))
    db.session.get(PerformanceProjectMember, 10).direct_supervisor_employee_no = "ADMIN"
    db.session.get(PerformanceProjectMember, 12).position_level = "PRIVATE"
    db.insert(PerformanceProjectNodeSnapshot, id=13, project_id=1, node_id="communication", name="绩效沟通并开通结果",
              node_type="result_communication", node_order=1, config={})
    for task_id, employee, handler, phase, revoked in (
        (1, "VISIBLE1", "ADMIN", "P1", None), (2, "HIDDEN", "ADMIN", "P1", None),
        (3, "OUTSIDE1", "OTHER", "P1", None), (4, "GLOBAL_HIDDEN", "ADMIN", "P2", None),
        (5, "GLOBAL_HIDDEN", "ADMIN", "P1", datetime(2026, 1, 1)),
    ):
        db.insert(PerformanceNodeTask, id=task_id, project_id=1, cycle_ref="C1", node_snapshot_id=13,
                  member_snapshot_id=10, target_employee_no=employee, handler_ref=handler, phase_id=phase,
                  task_kind="result_communication", status="completed" if task_id == 1 else "pending", revoked_at=revoked)
    db.session.commit()

    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    app.dependency_overrides[get_performance_access_context] = lambda: context(None)
    app.dependency_overrides[get_session] = lambda: db
    task_url = "/api/v1/performance/workbench/tasks/communication"
    options_url = task_url + "/analysis/filter-options"
    scope = {"project_id": 1, "phase_id": "P1"}
    presets = "/api/v1/performance/filter-presets"
    preset_scope = {**scope, "cycle_id": 1, "source": "review", "node_id": "communication"}
    conditions = {"logic": "and", "conditions": [{"key": "position_level", "op": "not_in", "values": ["P0"]}]}
    with TestClient(app) as client:
        assert client.get(options_url, params={"project_id": 1}).status_code == 200
        response = client.get(options_url, params=scope)
        assert response.status_code == 200, response.text
        fields = {field["key"]: field["options"] for field in response.json()["fields"]}
        assert fields["position_level"] == [{"value": "P5", "label": "P5"}]
        assert fields["name"] == []
        for needle in ("OUTSIDE1", "GLOBAL_HIDDEN"):
            searched = client.get(options_url, params={**scope, "key": "name", "keyword": needle})
            assert searched.status_code == 200 and searched.json()["fields"][0]["options"] == []
        people_params = {**scope, "state": "all", "page": 1, "page_size": 1}
        unfiltered = client.get(task_url + "/people", params=people_params)
        assert unfiltered.status_code == 200 and unfiltered.json()["total"] == 2
        filtered = client.get(task_url + "/people", params={**people_params, "filters": json.dumps(conditions)})
        assert filtered.status_code == 200, filtered.text
        assert filtered.json()["total"] == 1
        assert [row["employee_no"] for row in filtered.json()["items"]] == ["VISIBLE1"]
        assert client.get(task_url + "/analysis/matrix", params=scope).status_code == 403
        assert client.get(options_url, params={**scope, "phase_id": "missing"}).status_code == 403
        assert client.get(options_url, params={**scope, "project_id": 2}).status_code == 403
        assert client.get(options_url, params={**scope, "key": "invalid"}).status_code == 422
        assert client.get(presets, params={**preset_scope, "cycle_id": 2}).status_code == 403
        saved = client.post(presets, params=preset_scope, json={"name": "我的沟通筛选", "filters": conditions})
        assert saved.status_code == 200, saved.text
        assert client.get(presets, params=preset_scope).json() == {"items": [saved.json()]}
        assert client.delete(f"{presets}/{saved.json()['id']}", params=preset_scope).status_code == 200
        db.insert(PerformanceNodeTaskAuthorization, id=1, task_id=1, project_id=1, cycle_ref="C1", status="ACTIVE",
                  authorization_type="TRANSFER", recipient_employee_no="OTHER")
        db.session.commit()
        options = client.get(options_url, params=scope).json()["fields"]
        assert not any(field["key"] == "position_level" for field in options)
        assert client.get(task_url + "/people", params={**people_params, "filters": json.dumps(conditions)}).status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("comparison_start", [datetime(2025, 1, 1), datetime(2026, 1, 1), datetime(2026, 10, 1), datetime(2099, 1, 1)])
async def test_review_comparison_history_resolves_each_cycle_separately(scope_db, monkeypatch, comparison_start):
    seed_review_analysis(scope_db, monkeypatch)
    db = scope_db
    db.session.get(PerformanceCycle, 2).start_at = comparison_start
    db.session.commit()
    authorized = await router._review_analysis_scope(1, context(None), db, project_id=1, node_id="N11", phase_id="P1")
    monkeypatch.setattr(router, "_project_report_indicators", AsyncMock(return_value=[{"key": "rating:R", "label": "绩效评级"}]))
    monkeypatch.setattr(router, "_project_final_ratings", AsyncMock(return_value=([{"key": "A", "label": "A"}], {}, [])))
    history = AsyncMock()
    async def load_previous(cycle_id):
        await history(cycle_id)
        return await router._review_analysis_scope(cycle_id, context(None), db)
    report, *_ = await router._report_comparison_data(1, "history", context(None), db, None, 1, None, None, None,
        authorized_scope=authorized, history_scope_loader=load_previous)
    assert report.emptyReason == "NO_HISTORY" and report.historyCycles == []
    history.assert_awaited_once_with(2)
    db.insert(PerformanceProjectNodeSnapshot, id=31, project_id=3, node_id="old-manager", node_type="evaluation", node_order=1, config={"template": {"executor_role_code": "assessment.direct_manager"}})
    db.insert(PerformanceNodeTask, id=31, project_id=3, cycle_ref="C2", node_snapshot_id=31, member_snapshot_id=30,
              target_employee_no="VISIBLE3", handler_ref="ADMIN", phase_id="old-phase", status="completed", revoked_at=None)
    db.session.commit()
    report, *_ = await router._report_comparison_data(1, "history", context(None), db, None, 1, None, None, 2,
        authorized_scope=authorized, history_scope_loader=load_previous)
    assert report.historyCycleId == 2 and report.total == 0
    calls = router._project_final_ratings.await_args_list
    assert any(call.args[0].id == 3 and call.args[1] == {"VISIBLE3"} for call in calls)
    assert all(call.args[1] <= ({"VISIBLE3"} if call.args[0].id == 3 else {"VISIBLE1"}) for call in calls)
