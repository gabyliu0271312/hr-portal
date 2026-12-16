from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.performance.models import PerformanceProject
from app.performance.project_service import PerformanceProjectService, ProjectValidationError
from app.scheduler.engine import SchedulerEngine
from app.scheduler.models import ScheduledJob, JobRun


def test_generic_scheduler_summary_omits_performance_payload_and_messages():
    from app.scheduler.router import _job_summary

    job = ScheduledJob(id=1, kind="performance_focus_scope", business_id=9, enabled=True, cron="manual",
                       payload={"group_peoples": [[{"employee_no": "private-employee"}]]}, last_message="private-detail")
    summary = _job_summary(job)
    assert summary.payload == {} and summary.last_message is None
    assert job.payload and job.last_message and summary.business_id == 9
    job.kind = "table_sync"
    assert _job_summary(job).payload == job.payload


def project(status="DRAFT"):
    return PerformanceProject(id=31, project_ref="p31", cycle_ref="c1", name="项目", status=status,
                              administrators=[], evaluated_count=2,
                              settings={"template_id": 7, "configuration_completed": True})


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["STARTING", "STARTED"])
async def test_repeated_acceptance_returns_state_without_resetting_job(state, monkeypatch):
    target = project(state)
    db = SimpleNamespace(scalar=AsyncMock(), refresh=AsyncMock(), commit=AsyncMock())
    upsert = AsyncMock()
    monkeypatch.setattr("app.scheduler.service.upsert_job", upsert)
    value, job_id = await PerformanceProjectService(db).request_start(target, actor_type="PORTAL_USER", actor_id=1)
    assert value.status == state and job_id is None
    upsert.assert_not_awaited()
    db.commit.assert_not_awaited()
    assert db.refresh.call_args.kwargs["with_for_update"] is True


@pytest.mark.asyncio
async def test_acceptance_commits_state_job_and_audit_together_and_keeps_actor(monkeypatch):
    from app.identity_switch.service import SwitchCall, current_switch
    target = project()
    events = []
    job = ScheduledJob(id=9, kind="performance_project_start", business_id=31)
    async def persist(db, **kwargs):
        assert target.status == "STARTING"
        assert kwargs["cron"] == "手动触发" and kwargs["enabled"] is True
        assert kwargs["payload"]["actor_id"] == 17
        assert kwargs["payload"]["identity_switch"]["request_id"] == "request-1"
        return job
    db = SimpleNamespace(scalar=AsyncMock(), refresh=AsyncMock(), commit=AsyncMock())
    monkeypatch.setattr("app.scheduler.service.upsert_job", persist)
    service = PerformanceProjectService(db)
    service.audit = SimpleNamespace(append_event=events.append)
    token = current_switch.set(SwitchCall("session-1", 17, "E1", "request-1", "project-start"))
    try:
        value, job_id = await service.request_start(target, actor_type="PORTAL_USER", actor_id=17)
    finally:
        current_switch.reset(token)
    assert value.status == "STARTING" and job_id == 9
    db.commit.assert_awaited_once()
    assert events[0].event_type == "PERFORMANCE_PROJECT_START_REQUESTED"
    assert events[0].before_state["status"] == "DRAFT"
    assert events[0].after_state["status"] == "STARTING"
    locks = [str(call.args[0]) for call in db.scalar.call_args_list]
    assert "performance_cycles" in locks[0] and "performance_templates" in locks[1]


@pytest.mark.asyncio
async def test_incomplete_configuration_is_not_accepted(monkeypatch):
    target = project()
    target.settings["configuration_completed"] = False
    db = SimpleNamespace(scalar=AsyncMock(), refresh=AsyncMock(), commit=AsyncMock())
    with pytest.raises(ProjectValidationError, match="未配置完成"):
        await PerformanceProjectService(db).request_start(target, actor_type="PORTAL_USER", actor_id=1)
    assert target.status == "DRAFT"
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_starting_project_is_frozen_for_update_and_delete():
    target = project("STARTING")
    db = SimpleNamespace(scalar=AsyncMock(), refresh=AsyncMock(), commit=AsyncMock(), delete=AsyncMock())
    service = PerformanceProjectService(db)
    with pytest.raises(ProjectValidationError, match="启动中"):
        await service.update_project(target, {"name": "new"}, actor_type="PORTAL_USER", actor_id=1)
    with pytest.raises(ProjectValidationError, match="启动中"):
        await service.delete_project(target, actor_type="PORTAL_USER", actor_id=1)
    db.commit.assert_not_awaited()
    db.delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_starting_freezes_cycle_and_template_dependencies():
    from app.performance.models import PerformanceCycle
    from app.performance.cycle_service import PerformanceCycleService, CycleValidationError
    from app.performance.template_workflow_service import PerformanceTemplateWorkflowService, TemplateWorkflowLockedError
    cycle = PerformanceCycle(id=1, cycle_ref="c1")
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: cycle)), scalar=AsyncMock(return_value=31))
    with pytest.raises(CycleValidationError, match="启动中"):
        await PerformanceCycleService(db).update_cycle(cycle, {"name": "new"}, actor_type="PORTAL_USER", actor_id=1)
    with pytest.raises(TemplateWorkflowLockedError, match="启动中"):
        await PerformanceTemplateWorkflowService(db).lock_usage(7)


@pytest.mark.asyncio
async def test_full_configuration_save_runs_static_readiness_checks():
    db = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(nodes=[{"node_id": "review", "node_type": "evaluation"}])) )
    with pytest.raises(ProjectValidationError, match="结果查看"):
        await PerformanceProjectService(db)._validate_configuration({"template_id": 7, "flow_settings": {"node_times": {"review": {"start_at": "2099-01-01T00:00:00Z", "end_at": "2099-01-02T00:00:00Z"}}}}, "DRAFT", {})


@pytest.mark.parametrize("nodes,flow,message", [
    ([], {}, "未配置流程"),
    ([{"node_type": "evaluation", "include_final_result": True}], {}, "结果查看"),
    ([{"node_id": "view", "node_type": "result_view"}], {}, "至少选择"),
    ([{"node_id": "view", "node_type": "result_view"}], {"node_settings": {"view": {"result_view": {"manual_enabled": True}}}}, "最终结果"),
])
def test_static_start_checks_are_shared_with_save_validation(nodes, flow, message):
    with pytest.raises(ProjectValidationError, match=message):
        PerformanceProjectService._validate_workflow_readiness(nodes, flow)


class Session:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_args):
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,last,terminal,state,claimed,executes", [
    (True, None, None, "STARTING", True, True),
    (False, None, None, "STARTING", True, False),
    (True, "failed", None, "STARTING", True, False),
    (True, "success", None, "STARTING", True, False),
    (True, None, 2, "STARTING", True, False),
    (True, None, None, "STARTED", True, False),
    (True, None, None, "STARTING", False, False),
])
async def test_engine_guard_blocks_duplicate_and_manual_retry(enabled, last, terminal, state, claimed, executes, monkeypatch):
    job = ScheduledJob(id=9, business_id=31, kind="performance_project_start", enabled=enabled, last_status=last)
    lock_db = Session(scalar=AsyncMock(side_effect=[claimed, terminal]),
                      get=AsyncMock(side_effect=[job, project(state)]), rollback=AsyncMock())
    engine = SchedulerEngine(lambda: lock_db)
    core = AsyncMock(return_value="executed")
    monkeypatch.setattr(engine, "_execute_job", core)
    result = await engine._run_project_start(9, "retry:admin")
    assert (result == "executed") is executes
    assert core.await_count == int(executes)
    if claimed:
        lock_db.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_failure_history_and_disable_are_written_after_rollback_under_execution_lock(monkeypatch):
    job = ScheduledJob(id=9, business_id=31, kind="performance_project_start", enabled=True, payload={"actor_id": 1})
    failed = []
    work = Session(get=AsyncMock(return_value=job), add=Mock(), flush=AsyncMock(),
                   rollback=AsyncMock(), commit=AsyncMock())
    history = Session(get=AsyncMock(return_value=job), add=failed.append, commit=AsyncMock())
    sessions = iter([work, history])
    engine = SchedulerEngine(lambda: next(sessions))
    async def handler(*_args):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr("app.scheduler.engine.get_handler", lambda _kind: handler)
    monkeypatch.setattr(engine, "_publish_job_events", AsyncMock())
    result = await engine._execute_job(9, "cron")
    work.rollback.assert_awaited_once()
    work.commit.assert_not_awaited()
    history.commit.assert_awaited_once()
    assert result.status == "failed" and job.last_status == "failed" and not job.enabled
    assert failed[0].kind == "performance_project_start"


@pytest.mark.asyncio
async def test_worker_reuses_start_core_without_committing_and_restores_identity(monkeypatch):
    from app.identity_switch.service import current_switch
    from app.scheduler.handlers import get_handler
    target = project("STARTING")
    job = ScheduledJob(id=9, business_id=31, enabled=True, payload={"actor_type": "PORTAL_USER", "actor_id": 5,
        "identity_switch": {"session_id": "s", "operator_user_id": 5, "employee_no": "E1", "request_id": "r", "source": "start"}})
    async def start(_self, value, **kwargs):
        assert kwargs == {"actor_type": "PORTAL_USER", "actor_id": 5, "commit": False, "background": True}
        assert current_switch.get().session_id == "s"
        value.status = "STARTED"
    monkeypatch.setattr(PerformanceProjectService, "start_project", start)
    db = SimpleNamespace(get=AsyncMock(return_value=target))
    previous = current_switch.get()
    rows, _ = await get_handler("performance_project_start")(job, db, "cron")
    assert rows == 2 and not job.enabled and target.status == "STARTED"
    assert current_switch.get() is previous


@pytest.mark.asyncio
async def test_recovery_selects_only_pending_intentions_and_schedules_same_guarded_entry(monkeypatch):
    statements = []
    async def execute(stmt):
        statements.append(str(stmt))
        return SimpleNamespace(scalars=lambda: [9])
    engine = SchedulerEngine(lambda: Session(execute=execute))
    schedule = Mock()
    monkeypatch.setattr(engine, "trigger_job_soon", schedule)
    assert await engine.recover_project_starts() == 1
    schedule.assert_called_once_with(9)
    sql = statements[0]
    assert "EXISTS" in sql and "last_status" in sql and "enabled IS true" in sql


@pytest.mark.asyncio
async def test_start_route_returns_accepted_even_if_immediate_dispatch_is_unavailable(monkeypatch):
    from app.performance import projects_router as router
    target = project("STARTING")
    monkeypatch.setattr(router, "_get_project", AsyncMock(return_value=target))
    monkeypatch.setattr(router, "_can_manage_project", lambda *_args: True)
    monkeypatch.setattr(PerformanceProjectService, "request_start", AsyncMock(return_value=(target, 9)))
    monkeypatch.setattr("app.scheduler.engine.get_engine", Mock(side_effect=RuntimeError("not running")))
    context = router.PerformanceAccessContext("PORTAL_USER", 1, "管理员", None, (), (), (), effective_employee_no="admin")
    db = SimpleNamespace(scalar=AsyncMock(return_value=SimpleNamespace(cycle_ref=target.cycle_ref)))
    people = [SimpleNamespace(employee_no=no) for no in ("admin", "other")]
    monkeypatch.setattr(PerformanceProjectService, "preview_people", AsyncMock(return_value=(people, people, [])))
    value = await router.start_project(31, context, db)
    assert value.status == "STARTING" and value.evaluated_count == 1
    assert target.evaluated_count == 2


@pytest.mark.asyncio
async def test_start_route_preserves_permission_denial_before_acceptance(monkeypatch):
    from app.performance import projects_router as router
    monkeypatch.setattr(router, "_get_project", AsyncMock(return_value=project()))
    monkeypatch.setattr(router, "_can_manage_project", lambda *_args: False)
    acceptance = AsyncMock()
    monkeypatch.setattr(PerformanceProjectService, "request_start", acceptance)
    with pytest.raises(HTTPException) as error:
        await router.start_project(31, SimpleNamespace(subject_type="PORTAL_USER", subject_id=1), None)
    assert error.value.status_code == 403
    acceptance.assert_not_awaited()


@pytest.mark.asyncio
async def test_success_commits_products_state_history_and_disabled_job_together(monkeypatch):
    target = project("STARTING")
    job = ScheduledJob(id=9, business_id=31, kind="performance_project_start", enabled=True, payload={})
    runs = []
    async def commit():
        assert target.status == "STARTED" and not job.enabled
        assert runs[0].status == "success" and runs[0].rows == 2
    db = Session(get=AsyncMock(return_value=job), add=runs.append, flush=AsyncMock(),
                 commit=AsyncMock(side_effect=commit), refresh=AsyncMock())
    engine = SchedulerEngine(lambda: db)
    async def handler(job, db, triggered_by):
        target.status = "STARTED"
        job.enabled = False
        return 2, "done"
    monkeypatch.setattr("app.scheduler.engine.get_handler", lambda _kind: handler)
    monkeypatch.setattr(engine, "_publish_job_events", AsyncMock())
    result = await engine._execute_job(9, "cron")
    assert result.status == "success"
    db.commit.assert_awaited_once()


def test_starting_migration_roundtrip_and_refuses_lossy_downgrade():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).parents[1] / "alembic/versions/0332_performance_project_starting.py"
    spec = importlib.util.spec_from_file_location("project_starting_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    calls = []
    migration.op = SimpleNamespace(
        drop_constraint=lambda *a, **kw: calls.append(("drop", a)),
        create_check_constraint=lambda *a: calls.append(("create", a)),
        get_bind=lambda: SimpleNamespace(execute=lambda _stmt: SimpleNamespace(scalar=lambda: False)),
    )
    migration.upgrade()
    assert "'STARTING'" in calls[-1][1][-1]
    migration.downgrade()
    assert "'STARTING'" not in calls[-1][1][-1]
    migration.op.get_bind = lambda: SimpleNamespace(execute=lambda _stmt: SimpleNamespace(scalar=lambda: True))
    before = deepcopy(calls)
    with pytest.raises(RuntimeError, match="STARTING"):
        migration.downgrade()
    assert calls == before


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["success", "failed", None])
@pytest.mark.parametrize("finalize_error", [False, True])
async def test_identity_notification_finalizes_only_after_successful_commit(status, finalize_error, monkeypatch):
    payload = {"identity_switch": {"session_id": "s", "operator_user_id": 5, "employee_no": "E1", "request_id": "r", "source": "start"}}
    job = ScheduledJob(id=9, business_id=31, kind="performance_project_start", enabled=True, payload=payload)
    lock = Session(scalar=AsyncMock(side_effect=[True, None]), get=AsyncMock(side_effect=[job, project("STARTING")]), rollback=AsyncMock())
    engine = SchedulerEngine(lambda: lock)
    committed = []
    run = SimpleNamespace(status=status) if status else None
    async def execute(*_args):
        committed.append(status)
        return run
    async def finalize(call, session_factory):
        assert committed == ["success"]
        assert call.request_id == "r" and session_factory is engine._session_factory
        if finalize_error:
            raise RuntimeError("notification transport unavailable")
    delivery = AsyncMock(side_effect=finalize)
    monkeypatch.setattr(engine, "_execute_job", execute)
    monkeypatch.setattr("app.identity_switch.notifications.finalize_operation", delivery)
    assert await engine._run_project_start(9, "cron") is run
    assert delivery.await_count == int(status == "success")
    lock.rollback.assert_awaited_once()


@pytest.mark.asyncio
async def test_project_concurrency_is_bounded_before_opening_lock_sessions(monkeypatch):
    import asyncio
    entered = 0
    peak = 0
    release = asyncio.Event()
    two_entered = asyncio.Event()
    engine = SchedulerEngine(Mock(side_effect=AssertionError("unexpected connection")))
    async def locked(*_args):
        nonlocal entered, peak
        entered += 1
        peak = max(peak, entered)
        if entered == 2:
            two_entered.set()
        await release.wait()
        entered -= 1
    monkeypatch.setattr(engine, "_run_project_start_locked", locked)
    jobs = [asyncio.create_task(engine._run_project_start(i, "cron")) for i in range(20)]
    await asyncio.wait_for(two_entered.wait(), timeout=2)
    assert entered == 2
    release.set()
    await asyncio.gather(*jobs)
    assert peak == 2
