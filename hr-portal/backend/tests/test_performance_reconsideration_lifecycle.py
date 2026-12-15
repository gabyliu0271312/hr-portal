from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import importlib.util

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.performance import projects_router as router
from app.performance import reconsideration_service as service
from app.performance.models import (
    PerformanceAuditEvent, PerformanceNodeTask, PerformanceProject,
    PerformanceReconsiderationNotification, PerformanceResultReconsideration,
)


def test_schedule_existing_processing_without_start_allows_historical_deadline_only():
    from copy import deepcopy
    from app.performance.project_service import PerformanceProjectService, ProjectValidationError
    now = datetime(2026, 11, 11, tzinfo=UTC)
    flow = {"node_settings": {"appeal": {"result_reconsideration": {}}}, "node_times": {"appeal": {"end_at": (now - timedelta(days=1)).isoformat()}}}
    updated = deepcopy(flow)
    updated["node_times"]["appeal"]["end_at"] = (now - timedelta(hours=1)).isoformat()
    PerformanceProjectService._validate_schedule("STARTED", flow, updated, now=now)
    with pytest.raises(ProjectValidationError, match="当前时间"):
        PerformanceProjectService._validate_schedule("DRAFT", flow, updated, now=now)
    with pytest.raises(ProjectValidationError, match="当前时间"):
        PerformanceProjectService._validate_schedule("STARTED", {}, updated, now=now)


def test_schedule_new_phase_deadline_at_now_is_allowed_and_empty_rules_block_completion():
    from app.performance.project_service import PerformanceProjectService, ProjectValidationError
    from app.performance.calibration_service import resolve_calibration
    now = datetime(2026, 11, 11, tzinfo=UTC)
    flow = {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": "new", "rules": []}]}}}, "node_times": {"cal": {"phase_times": {"new": {"start_at": (now - timedelta(days=1)).isoformat(), "end_at": now.isoformat()}}}}}
    PerformanceProjectService._validate_schedule("STARTED", {}, flow, now=now)
    for status in ("DRAFT", "STARTED"):
        with pytest.raises(ProjectValidationError, match="校准规则"):
            PerformanceProjectService._validate_schedule(status, flow, flow, complete=True, now=now)
    with pytest.raises(ValueError, match="校准规则"):
        resolve_calibration({"node_id": "cal"}, flow, {}, [], require_complete=True)


def result(rows):
    return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))


@pytest.fixture
def lifecycle(monkeypatch):
    now = datetime.now(UTC)
    project = SimpleNamespace(id=1, cycle_ref="cycle:one", settings={})
    node = SimpleNamespace(id=4, node_id="appeal", config={
        "time": {"start_at": (now - timedelta(days=1)).isoformat(), "appeal_deadline": (now + timedelta(days=1)).isoformat()},
        "template": {"executor_config": {"mode": "MULTI_ROLE", "roles": [
            {"type": "SPECIFIED_PERSON", "people": [{"employee_no": "H1", "display_name": "复议处理人"}]},
        ]}},
    })
    values = [project, SimpleNamespace(id=2, source_snapshot_id=3),
              SimpleNamespace(employee_no="E1"),
              SimpleNamespace(result_version={"original": 7}), node, None]

    class Db:
        def __init__(self):
            self.rows, self.sql = [], []
            self.commits = 0

        def add(self, row):
            row.id = len(self.rows) + 1
            self.rows.append(row)
            if isinstance(row, PerformanceResultReconsideration):
                values[-1] = row

        async def flush(self):
            pass

        async def execute(self, statement):
            self.sql.append(str(statement.compile(dialect=postgresql.dialect())))
            table = statement.column_descriptions[0]["entity"]
            if table is PerformanceNodeTask:
                return result([row for row in self.rows if isinstance(row, table) and row.revoked_at is None and row.task_kind == "result_reconsideration"])
            if table is PerformanceReconsiderationNotification:
                return result([row for row in self.rows if isinstance(row, table) and row.status in {"pending", "retrying"}])
            return result([])

        async def commit(self):
            self.commits += 1

    async def context(db, project_id, employee_no, **kwargs):
        assert project_id == 1 and employee_no == "E1"
        return values

    monkeypatch.setattr(service, "submission_context", context)
    monkeypatch.setattr(service, "freeze_published_result", AsyncMock(return_value=({"task_versions": {"original": 7}}, 2)))
    return SimpleNamespace(db=Db(), values=values, node=node,
                           actor=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1"))


@pytest.mark.parametrize("view", [
    {"start_at": "2099-01-01T00:00:00Z", "appeal_deadline": "2099-01-02T00:00:00Z"},
    {"start_at": "2099-01-01T00:00:00Z"},
    {"appeal_deadline": "2099-01-02T00:00:00Z"},
    {},
    {"start_at": "", "appeal_deadline": ""},
])
@pytest.mark.parametrize("frozen", [False, True])
def test_submission_window_prefers_result_view_field_by_field_with_legacy_fallback(view, frozen):
    legacy = {"start_at": "2026-01-01T00:00:00Z", "appeal_deadline": "2099-02-01T00:00:00Z", "end_at": "2099-03-01T00:00:00Z"}
    node = SimpleNamespace(node_id="appeal", config={"time": legacy})
    flow = {"node_settings": {"view": {"result_view": {}}}, "node_times": {"appeal": legacy}}
    if frozen:
        node._result_view_node = SimpleNamespace(node_id="view", config={"time": view})
    else:
        flow["node_times"]["view"] = view
    project = SimpleNamespace(settings={"flow_settings": flow})
    start, end, processing = service.submission_window(project, node)
    assert start == service._parse_time(view.get("start_at") if "start_at" in view else legacy["start_at"])
    assert end == service._parse_time(view.get("appeal_deadline") if "appeal_deadline" in view else legacy["appeal_deadline"])
    assert processing == legacy


@pytest.mark.asyncio
async def test_submission_result_view_window_blocks_early_and_late_without_using_processing_deadline(lifecycle):
    data = lifecycle
    now = datetime.now(UTC)
    flow = {"node_settings": {"view": {"result_view": {}}}, "node_times": {
        "view": {"start_at": (now + timedelta(days=1)).isoformat(), "appeal_deadline": (now + timedelta(days=2)).isoformat()},
        "appeal": {"start_at": (now - timedelta(days=2)).isoformat(), "end_at": (now + timedelta(days=5)).isoformat()},
    }}
    data.values[0].settings = {"flow_settings": flow}
    with pytest.raises(HTTPException, match="RECONSIDERATION_WINDOW_CLOSED"):
        await service.submit_reconsideration(data.db, 1, "E1", "理由", data.actor)
    flow["node_times"]["view"]["start_at"] = (now - timedelta(days=1)).isoformat()
    response = await service.submit_reconsideration(data.db, 1, "E1", "理由", data.actor)
    task = next(row for row in data.db.rows if isinstance(row, PerformanceNodeTask))
    assert task.due_at == service._parse_time(flow["node_times"]["appeal"]["end_at"])
    assert response["deadline_at"] == service._parse_time(flow["node_times"]["view"]["appeal_deadline"])
    flow["node_times"]["view"]["appeal_deadline"] = (now - timedelta(hours=1)).isoformat()
    status = await service.read_status(data.db, 1, "E1")
    assert not status["window_open"] and not status["can_edit"]
    with pytest.raises(HTTPException, match="RECONSIDERATION_WINDOW_CLOSED"):
        await service.edit_reconsideration(data.db, 1, "E1", "更正", 1, data.actor)
    assert task.due_at > now


@pytest.mark.asyncio
async def test_switched_reconsideration_enqueues_formally_without_sending(lifecycle, monkeypatch):
    from app.identity_switch import notifications as switch_notifications
    from app.identity_switch.service import SwitchCall, current_switch
    from app.integrations.feishu import notification_service

    send, intercept = AsyncMock(), AsyncMock()
    monkeypatch.setattr(notification_service, "send_notification", send)
    monkeypatch.setattr(switch_notifications, "intercept_notification", intercept)
    data = lifecycle
    token = current_switch.set(SwitchCall("switch", 7, data.actor.actor_ref, "request", "http"))
    try:
        response = await service.submit_reconsideration(data.db, 1, "E1", "理由", data.actor)
    finally:
        current_switch.reset(token)
    task, = [row for row in data.db.rows if isinstance(row, PerformanceNodeTask)]
    notice, = [row for row in data.db.rows if isinstance(row, PerformanceReconsiderationNotification)]
    assert response["notification_status"] == "pending" and response["task_count"] == 1
    assert (notice.status, notice.last_error, notice.attempts) == ("pending", None, 0)
    assert notice.task_id == task.id and task.handler_ref == "H1"
    assert data.db.commits == 1
    send.assert_not_awaited()
    intercept.assert_not_awaited()


@pytest.mark.asyncio
async def test_edit_withdraw_resubmit_preserves_history_and_audit(lifecycle):
    data = lifecycle
    db, actor = data.db, data.actor
    first = await service.submit_reconsideration(db, 1, "E1", "<p>原理由</p>", actor)
    appeal = data.values[-1]
    old_task = next(row for row in db.rows if isinstance(row, PerformanceNodeTask))
    old_task.answers, old_task.draft_answers = {"feedback": "旧答案"}, {"feedback": "旧草稿"}
    old_task.status, old_task.submitted_at = "completed", datetime.now(UTC)
    assert first["version"] == 1 and first["can_edit"]
    edited = await service.edit_reconsideration(db, 1, "E1", "<p>编辑后</p>", 1, actor)
    assert edited["version"] == 2 and edited["reason"] == "<p>编辑后</p>"
    withdrawn = await service.withdraw_reconsideration(db, 1, "E1", 2, actor)
    assert withdrawn["version"] == 3 and withdrawn["can_submit"]
    assert withdrawn["reason"] is None and withdrawn["submitted_at"] is None
    assert withdrawn["withdrawn_at"] is not None
    assert not withdrawn["can_edit"] and not withdrawn["can_withdraw"]
    notification = next(row for row in db.rows if isinstance(row, PerformanceReconsiderationNotification))
    assert notification.status == "skipped" and old_task.revoked_at is not None
    second = await service.submit_reconsideration(db, 1, "E1", "再次发起", actor, 3)
    tasks = [row for row in db.rows if isinstance(row, PerformanceNodeTask)]
    assert second["id"] == first["id"] and second["version"] == 4
    assert len(tasks) == 2 and tasks[1].id != old_task.id and tasks[1].revoked_at is None
    assert old_task.answers == {"feedback": "旧答案"} and old_task.draft_answers == {"feedback": "旧草稿"}
    assert old_task.status == "completed" and old_task.revoked_at is not None
    assert appeal.result_version == {"original": 7}
    events = [row for row in db.rows if isinstance(row, PerformanceAuditEvent)]
    assert [event.event_type for event in events] == [
        "PERFORMANCE_RECONSIDERATION_SUBMITTED", "PERFORMANCE_RECONSIDERATION_EDITED",
        "PERFORMANCE_RECONSIDERATION_WITHDRAWN", "PERFORMANCE_RECONSIDERATION_RESUBMITTED",
    ]
    assert events[1].before_state["reason"] == "<p>原理由</p>"
    assert events[1].after_state["reason"] == "<p>编辑后</p>"
    assert events[2].before_state["withdrawn"] is False and events[2].after_state["withdrawn"] is True
    assert events[3].before_state["version"] == 3 and events[3].after_state["version"] == 4
    assert events[3].before_state["withdrawn"] is True and events[3].after_state["withdrawn"] is False
    status = await service.read_status(db, 1, "E1")
    assert status["reason"] == "再次发起" and status["version"] == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("source,message_id,state,handler,transferred,expected", [
    ("performance_employee", "om_real", None, "H1", False, True),
    ("fixed_users", "om_real", "accepted", "H1", False, True),
    ("global_test_receiver", "om_test", "test_receiver", "H1", False, False),
    ("performance_employee", "om_test", "test_receiver", "H1", False, False),
    ("performance_employee", "om_stale", "unknown", "H1", False, False),
    ("performance_employee", None, "blocked", "H1", False, False),
    ("performance_employee", "om_real", "accepted", "E1", False, False),
    ("performance_employee", "om_real", "accepted", "H1", True, False),
])
async def test_withdrawal_only_notifies_the_actual_invited_handler(lifecycle, monkeypatch, source, message_id, state, handler, transferred, expected):
    from app.integrations.feishu.models import FeishuNotificationLog
    from app.performance import notification_results as notices

    data = lifecycle
    db = data.db
    await service.submit_reconsideration(db, 1, "E1", "理由", data.actor)
    task = next(row for row in db.rows if isinstance(row, PerformanceNodeTask))
    task.handler_ref = handler
    log = SimpleNamespace(biz_id=str(task.id), receiver_snapshot=[{"source": source, "receiver_id": "ou_demo"}],
                          result_snapshot=[{"status": "success", "receiver_id": "ou_demo", "message_id": message_id,
                                            **({"delivery_state": state} if state is not None else {})}])
    execute = db.execute

    async def load(statement):
        if statement.column_descriptions[0]["entity"] is FeishuNotificationLog:
            return result([log])
        if statement.column_descriptions[0]["entity"] is notices.PerformanceNodeTaskAuthorization:
            grant = SimpleNamespace(id=81, task_id=task.id, recipient_employee_no="H2", read_only=False)
            return result([grant] if transferred else [])
        return await execute(statement)

    monkeypatch.setattr(db, "execute", load)
    monkeypatch.setattr(notices, "_cycle", AsyncMock(return_value=SimpleNamespace(name="年度绩效", start_at=None, end_at=None)))
    monkeypatch.setattr(notices, "_member", AsyncMock(return_value=SimpleNamespace(display_name="员工甲")))
    enqueue = AsyncMock()
    monkeypatch.setattr(notices, "enqueue", enqueue)
    await service.withdraw_reconsideration(db, 1, "E1", 1, data.actor)
    if expected:
        enqueue.assert_awaited_once()
        assert enqueue.await_args.args[1:5] == ("reconsideration_withdrawn", [data.values[-1].id, 2], "H1", "结果复议已撤回")
        assert len(enqueue.await_args.args) == 6
        assert enqueue.await_args.args[5].startswith("员工甲 撤回了结果复议。你无需再对 Ta 本次复议进行处理")
        guard = enqueue.await_args.kwargs["guard"]
        assert guard["task_id"] == task.id
        async def get(model, pk, **kwargs):
            return data.values[0] if model is PerformanceProject else data.values[-1]
        data.values[0].status = "STARTED"
        db.get, db.scalar = get, AsyncMock(return_value=task.id)
        assert await notices.guard_allows(db, "H1", guard)
        condition = db.scalar.await_args.args[0].compile(dialect=postgresql.dialect())
        assert "performance_node_tasks.revoked_at =" in str(condition) and "NOT IN" in str(condition)
        assert "TRANSFER" in condition.params.values() and "H1" in condition.params.values()
        assert not await notices.guard_allows(db, "E1", guard)
        assert not await notices.guard_allows(db, "H1", {**guard, "version": 1})
        db.scalar.return_value = None
        assert not await notices.guard_allows(db, "H1", guard)
        db.scalar.return_value = task.id
        log.result_snapshot[0]["delivery_state"] = "unknown"
        assert not await notices.guard_allows(db, "H1", guard)
        data.values[-1].withdrawn_at = None
        assert not await notices.guard_allows(db, "H1", guard)
    else:
        enqueue.assert_not_awaited()


@pytest.fixture
def appeal_notices(monkeypatch):
    from app.performance import notification_results as notices

    project = SimpleNamespace(id=10, status="STARTED", cycle_ref="C3", name="研发项目")
    cycle = SimpleNamespace(id=3, name="年度绩效", start_at=None, end_at=None)
    member = SimpleNamespace(id=9, snapshot_id=2, employee_no="E1", display_name="员工乙", direct_supervisor_employee_no="M1")
    appeal = SimpleNamespace(id=7, version=3, employee_no="E1", project_id=10, member_snapshot_id=2, node_snapshot_id=4,
        result_snapshot={"opening_id": 11, "member_snapshot_id": 2}, effective_result={"employee_no": "E1", "project_id": 10},
        closed_at=datetime.now(UTC), withdrawn_at=None, closed_by_type="EMPLOYEE", closed_by_ref="H1")
    tasks = [SimpleNamespace(id=i, handler_ref=handler, revoked_at=None, answers={"feedback": "结论"})
             for i, handler in enumerate(["H1", "H2", "M1", "E1", "transferred"], 1)]
    grant = SimpleNamespace(task_id=5, authorization_type="TRANSFER", status="ACTIVE", recipient_employee_no="H3")
    flush = AsyncMock()
    async def scalar(statement):
        name = statement.column_descriptions[0]["entity"]
        if name is notices.PerformanceResultOpening:
            return 11
        if name is notices.PerformanceProjectNodeSnapshot:
            assert flush.await_count > 0
            return "appeal"
        assert name is PerformanceNodeTask
        return 2
    db = SimpleNamespace(flush=flush, scalar=AsyncMock(side_effect=scalar), scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [grant])),
        get=AsyncMock(side_effect=lambda model, pk, **kwargs: project if model is PerformanceProject else appeal))
    monkeypatch.setattr(notices, "_cycle", AsyncMock(return_value=cycle))
    monkeypatch.setattr(notices, "_view", AsyncMock(return_value=SimpleNamespace(node_id="view")))
    monkeypatch.setattr(notices, "_member", AsyncMock(return_value=member))
    monkeypatch.setattr(notices, "_actor_name", AsyncMock(return_value="处理人甲"))
    scope = AsyncMock(return_value=SimpleNamespace(scopes={10: {"E1"}}))
    monkeypatch.setattr(notices, "resolve_result_view_scope", scope)
    send = AsyncMock()
    monkeypatch.setattr(notices, "enqueue", send)
    async def decide(actor="H1", previous_closed=False, previous_answers=None):
        await notices.enqueue_reconsideration_decision(db, project, tasks[0], appeal, tasks,
            SimpleNamespace(actor_ref=actor, actor_type="EMPLOYEE"), None,
            previous_closed=previous_closed, previous_answers=previous_answers)
    return SimpleNamespace(decide=decide, db=db, send=send, scope=scope, member=member, appeal=appeal, tasks=tasks, notices=notices)


@pytest.mark.asyncio
async def test_transferred_appeal_withdrawal_requires_same_delivery_and_writable_grant(appeal_notices):
    from app.integrations.feishu.models import FeishuNotificationLog

    data = appeal_notices
    db, notices, appeal = data.db, data.notices, data.appeal
    project = await db.get(PerformanceProject, appeal.project_id)
    appeal.closed_at = None
    appeal.submitted_at = datetime.now(UTC) - timedelta(hours=1)
    appeal.withdrawn_at = datetime.now(UTC)
    task = data.tasks[0]
    task.revoked_at = appeal.withdrawn_at
    grant = SimpleNamespace(id=81, task_id=task.id, recipient_employee_no="H3", read_only=False)
    grants = [grant]
    log = SimpleNamespace(biz_id=str(task.id), receiver_snapshot=[{"source": "performance_employee", "receiver_id": "ou_demo"}],
        result_snapshot=[{"status": "success", "receiver_id": "ou_demo", "message_id": "om_real",
                          "delivery_state": "accepted", "appeal_transfer_id": 81}])

    async def execute(statement):
        if statement.column_descriptions[0]["entity"] is FeishuNotificationLog:
            return result([log])
        sql = statement.compile(dialect=postgresql.dialect())
        assert all(value in sql.params.values() for value in ("TRANSFER", "ACTIVE", project.id, project.cycle_ref))
        return result(grants)

    db.execute = execute
    await notices.enqueue_reconsideration_withdrawal(db, project, appeal, [task])
    data.send.assert_awaited_once()
    assert data.send.await_args.args[3] == "H3"
    guard = data.send.await_args.kwargs["guard"]
    assert guard["transfer_id"] == 81
    assert await notices.guard_allows(db, "H3", guard)
    assert not await notices.guard_allows(db, "H1", guard)
    data.send.reset_mock()
    for grants in ([], [SimpleNamespace(id=82, task_id=task.id, recipient_employee_no="H3", read_only=False)],
                   [grant, grant], [SimpleNamespace(id=81, task_id=task.id, recipient_employee_no="H3", read_only=True)]):
        assert not await notices.guard_allows(db, "H3", guard)
        await notices.enqueue_reconsideration_withdrawal(db, project, appeal, [task])
        data.send.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True])
async def test_appeal_cards_select_authorized_role_copy_and_landing(appeal_notices, changed):
    from urllib.parse import parse_qs, urlsplit

    data = appeal_notices
    await data.decide(previous_closed=changed)
    cards = {call.args[3]: call for call in data.send.await_args_list}
    assert len(cards) == data.send.await_count == 4
    assert set(cards) == {"E1", "H2", "H3", "M1"}
    title = "复议结论变更" if changed else "结果复议已处理"
    assert cards["E1"].args[4] == cards["H2"].args[4] == title
    employee = "你提交的复议结论有变更，可前往创梦绩效查看详情。" if changed else "你提交的结果复议已处理完成，你可前往创梦绩效查看详情。"
    assert cards["E1"].args[5] == employee + "\n\n评估周期：年度绩效\n周期范围：— - —"
    assert cards["E1"].args[6] == "/performance/review?cycle_id=3&project_id=10&node=view"
    for person, task_id in [("H2", 2), ("H3", 5)]:
        action = "处理人甲 修改了 员工乙 复议结果" if changed else "处理人甲 提交了 员工乙 结果复议处理结果"
        assert cards[person].args[5] == action + "，可前往绩效系统查看详情。\n\n评估周期：年度绩效\n周期范围：— - —"
        assert [item[2] for item in cards[person].args[5].mentions] == ["H1", "E1"]
        assert cards[person].args[6] == "/performance/review?cycle_id=3&project_id=10&node=appeal"
        assert cards[person].kwargs["guard"]["task_id"] == task_id
    card = cards["M1"]
    assert card.args[4] == "结果复议已处理"
    message = ("你的直属下级的绩效复议结论有变更，可前往绩效系统查看详情。" if changed else
               "你的直属下级提交的绩效结果复议已处理完成，可前往绩效系统查看详情。")
    details = "" if changed else "\n评估项目：**研发项目**"
    assert card.args[5] == f"{message}\n被评估人：员工乙{details}\n评估周期：年度绩效\n周期范围：— - —"
    assert [item[2] for item in card.args[5].mentions] == ["E1"]
    link = urlsplit(card.args[6])
    assert link.path == "/performance/review"
    assert parse_qs(link.query) == {"cycle_id": ["3"], "node": ["__team-results__"], "tab": ["members"],
        "member_project_id": ["10"], "employee_no": ["E1"], "rootReviewId": ["9"], "activeTab": ["management-appeal"]}
    for person, entry in cards.items():
        assert await data.notices.guard_allows(data.db, person, entry.kwargs["guard"])
    guard = card.kwargs["guard"]
    assert not await data.notices.guard_allows(data.db, "H1", guard)
    assert not await data.notices.guard_allows(data.db, "unrelated", guard)
    data.scope.return_value = SimpleNamespace(scopes={10: {"another"}})
    assert not await data.notices.guard_allows(data.db, "M1", guard)
    data.scope.return_value = SimpleNamespace(scopes={10: {"E1"}})
    data.db.scalar.side_effect = None
    data.db.scalar.return_value = None
    for person, entry in cards.items():
        assert not await data.notices.guard_allows(data.db, person, entry.kwargs["guard"])


@pytest.mark.asyncio
async def test_appeal_decision_excludes_operator_invalid_content_and_unchanged(appeal_notices):
    data = appeal_notices
    await data.decide(previous_closed=True, previous_answers=data.tasks[0].answers)
    data.send.assert_not_awaited()
    for actor in ("M1", "E1"):
        data.send.reset_mock()
        await data.decide(actor=actor)
        assert actor not in {call.args[3] for call in data.send.await_args_list}
    data.send.reset_mock()
    data.appeal.effective_result["employee_no"] = "another"
    data.scope.return_value = SimpleNamespace(scopes={})
    data.tasks[2].revoked_at = datetime.now(UTC)
    await data.decide()
    assert {call.args[3] for call in data.send.await_args_list} == {"H2", "H3"}


def test_anonymous_result_diff_does_not_depend_on_shuffled_order_or_display_keys():
    from app.performance.notification_results import _visible_answers

    a = {"answers": {"rating": "A"}, "display_key": "anonymous-1", "reviewer": {"display_name": "匿名评估人"}}
    b = {"answers": {"rating": "B"}, "display_key": "anonymous-2", "reviewer": {"display_name": "匿名评估人"}}
    original = _visible_answers([{"key": "reference:360", "contents": [a, b]}])
    shuffled = _visible_answers([{"key": "reference:360", "contents": [b, {**a, "display_key": "anonymous-2"}]}])
    changed = _visible_answers([{"key": "reference:360", "contents": [b, {**a, "answers": {"rating": "C"}}]}])
    assert original == shuffled and original != changed


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,expected", [("final_score_grade", False), ("any_content", True)])
async def test_result_change_uses_visible_content_setting(monkeypatch, mode, expected):
    from app.performance import notification_results as notices

    db = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(result_change_notification_scope=mode)), flush=AsyncMock())
    project = SimpleNamespace(id=10)
    task = SimpleNamespace(id=20, answer_version=2, target_employee_no="E1")
    monkeypatch.setattr(notices, "capture_result", AsyncMock(return_value=(99, [("grade", "a", "A")], {"result": ["新的评语"]})))
    monkeypatch.setattr(notices, "_cycle", AsyncMock(return_value=SimpleNamespace(id=3, name="年度绩效", start_at=None, end_at=None)))
    monkeypatch.setattr(notices, "_view", AsyncMock(return_value=SimpleNamespace(node_id="view")))
    enqueue = AsyncMock()
    monkeypatch.setattr(notices, "enqueue", enqueue)
    await notices.enqueue_result_change(db, project, task, None, (99, [("grade", "a", "A")], {"result": ["原评语"]}))
    if expected:
        enqueue.assert_awaited_once()
        assert enqueue.await_args.args[6] == "/performance/review?cycle_id=3&project_id=10&node=view"
    else:
        enqueue.assert_not_awaited()


@pytest.mark.asyncio
async def test_calibration_notice_prefers_nearest_authorized_hrbp(monkeypatch):
    from app.performance import notification_results as notices

    member = SimpleNamespace(employee_no="E1", organization_ref="集团/研发/平台")
    project = SimpleNamespace(cycle_ref="C1")
    cycle = SimpleNamespace(id=3)
    scopes = [(SimpleNamespace(hrbp_employee_no=employee, scope=[path], invisible_people=[]), hidden)
              for employee, path, hidden in [("direct", "集团/研发/平台", set()),
                   ("hidden", "集团/研发/平台", {"E1"}), ("parent", "集团/研发", set()), ("outer", "集团", set())]]
    monkeypatch.setattr(notices, "load_cycle_hrbp_scopes", AsyncMock(return_value=scopes))
    access = AsyncMock(return_value=True)
    monkeypatch.setattr(notices, "_calibration_access", access)
    assert await notices._calibration_hrbps(None, project, cycle, member) == {"direct"}
    access.side_effect = lambda _db, _project, _cycle, _member, recipient, _role: recipient != "direct"
    assert await notices._calibration_hrbps(None, project, cycle, member) == {"parent"}


@pytest.mark.asyncio
async def test_merge_waits_for_latest_calibration_phase_in_beijing_time():
    from app.performance.notification_results import _last_calibration_deadline

    node = SimpleNamespace(node_id="cal", config={"time": {"phase_times": {
        "first": {"end_at": "2026-12-11T16:00:00"},
        "second": {"end_at": "2026-12-11T10:00:00Z"},
    }}})
    db = SimpleNamespace(scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [node])))
    project = SimpleNamespace(id=10, settings={})
    assert await _last_calibration_deadline(db, project) == datetime(2026, 12, 11, 10, tzinfo=UTC)
    node.config["time"]["phase_times"]["third"] = {}
    assert await _last_calibration_deadline(db, project) is None


@pytest.mark.asyncio
async def test_deadline_blocks_edit_and_resubmit_but_not_withdraw(lifecycle):
    data = lifecycle
    await service.submit_reconsideration(data.db, 1, "E1", "理由", data.actor)
    data.node.config["time"]["appeal_deadline"] = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
    status = await service.read_status(data.db, 1, "E1")
    assert not status["window_open"] and not status["can_edit"] and status["can_withdraw"]
    with pytest.raises(HTTPException, match="RECONSIDERATION_WINDOW_CLOSED"):
        await service.edit_reconsideration(data.db, 1, "E1", "修改", 1, data.actor)
    withdrawn = await service.withdraw_reconsideration(data.db, 1, "E1", 1, data.actor)
    assert withdrawn["version"] == 2 and not withdrawn["can_submit"]
    with pytest.raises(HTTPException, match="RECONSIDERATION_WINDOW_CLOSED"):
        await service.submit_reconsideration(data.db, 1, "E1", "再发起", data.actor, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["edit", "withdraw", "resubmit"])
async def test_stale_version_never_changes_state(lifecycle, action):
    data = lifecycle
    await service.submit_reconsideration(data.db, 1, "E1", "理由", data.actor)
    if action == "resubmit":
        await service.withdraw_reconsideration(data.db, 1, "E1", 1, data.actor)
    appeal = data.values[-1]
    before = service._appeal_state(appeal)
    with pytest.raises(HTTPException, match="VERSION_CONFLICT"):
        if action == "edit":
            await service.edit_reconsideration(data.db, 1, "E1", "新理由", 99, data.actor)
        elif action == "withdraw":
            await service.withdraw_reconsideration(data.db, 1, "E1", 99, data.actor)
        else:
            await service.submit_reconsideration(data.db, 1, "E1", "新理由", data.actor, 99)
    assert service._appeal_state(appeal) == before
    if action == "resubmit":
        with pytest.raises(HTTPException, match="VERSION_REQUIRED"):
            await service.submit_reconsideration(data.db, 1, "E1", "新理由", data.actor)


@pytest.mark.asyncio
async def test_first_submit_reuses_only_active_unsubmitted_legacy_task(lifecycle):
    data = lifecycle
    legacy = PerformanceNodeTask(task_kind="result_reconsideration", handler_ref="H1", revoked_at=None, answers={"legacy": True}, draft_answers={"old": True})
    data.db.add(legacy)
    response = await service.submit_reconsideration(data.db, 1, "E1", "理由", data.actor)
    assert response["task_count"] == 1
    assert len([row for row in data.db.rows if isinstance(row, PerformanceNodeTask)]) == 1
    assert legacy.answers == {"legacy": True} and legacy.draft_answers == {"old": True}
    sql = next(sql for sql in data.db.sql if "FROM performance_node_tasks" in sql)
    assert "revoked_at IS NULL" in sql and "task_kind =" in sql


@pytest.mark.parametrize("value", ["", "  ", "<p><br>&nbsp;​</p>", "<script>alert(1)</script>", "<img src=x onerror=alert(1)>", "<p>" + "字" * 1501 + "</p>", "x" * 30001])
def test_reason_rejects_empty_unsafe_only_and_visible_overflow(value):
    with pytest.raises(HTTPException) as exc:
        service.validate_reason(value)
    assert exc.value.status_code == 422


def test_reason_counts_visible_text_not_wire_and_sanitizes():
    rich = "<p>" + "<strong>字</strong>" * 1500 + "</p>"
    assert len(rich) > 1500 and service.validate_reason(rich) == rich
    assert service.validate_reason("事实 1 < 2 & 3 > 2") == "事实 1 &lt; 2 &amp; 3 &gt; 2"
    clean = service.validate_reason('<p onclick="evil()">事实<script>evil()</script><a href="javascript:evil()">依据</a></p>')
    assert clean == "<p>事实<a>依据</a></p>"
    assert service.validate_reason("<p>" + "&amp;" * 1500 + "</p>")


def test_payload_version_requirements_and_wire_limit():
    assert router.ReconsiderationPayload(reason="首次理由").version is None
    assert router.ReconsiderationEditPayload(reason="<b>" + "字" * 1500 + "</b>", version=1)
    for payload, kwargs in [
        (router.ReconsiderationEditPayload, {"reason": "理由"}),
        (router.ReconsiderationWithdrawPayload, {}),
        (router.ReconsiderationWithdrawPayload, {"version": 0}),
        (router.ReconsiderationPayload, {"reason": "x" * 30001}),
    ]:
        with pytest.raises(ValidationError):
            payload(**kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("revoked,withdrawn", [(True, False), (False, True)])
async def test_old_tasks_cannot_read_active_or_withdrawn_appeal(revoked, withdrawn):
    task = SimpleNamespace(project_id=1, member_snapshot_id=2, node_snapshot_id=4, target_employee_no="E1",
                           task_kind="result_reconsideration", revoked_at=datetime.now(UTC) if revoked else None)
    db = SimpleNamespace(scalar=AsyncMock(return_value=None))
    with pytest.raises(HTTPException, match="TASK_NOT_FOUND"):
        await service.reconsideration_for_task(db, task)
    if revoked:
        db.scalar.assert_not_called()
    else:
        sql = str(db.scalar.call_args.args[0])
        assert "withdrawn_at IS NULL" in sql
    sql = str(service.valid_reconsideration_task())
    assert "withdrawn_at IS NULL" in sql and "revoked_at IS NULL" in sql


@pytest.mark.asyncio
async def test_submission_context_locks_project_before_appeal():
    project = SimpleNamespace(id=1, status="STARTED")
    node = SimpleNamespace(id=4, node_id="appeal", node_type="result_reconsideration")
    values = [project, object(), SimpleNamespace(id=2), object(), None]
    statements = []

    async def scalar(statement):
        statements.append(statement)
        return values.pop(0)

    db = SimpleNamespace(scalar=scalar, execute=AsyncMock(return_value=result([
        SimpleNamespace(node_type="result_view"), node,
    ])))
    await service.submission_context(db, 1, "E1", lock=True)
    assert "FROM performance_projects" in str(statements[0]) and "FOR UPDATE" in str(statements[0])
    assert "FROM performance_result_reconsiderations" in str(statements[-1]) and "FOR UPDATE" in str(statements[-1])


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["DRAFT", "ENDED", None])
async def test_nonstarted_result_remains_not_found(status):
    db = SimpleNamespace(scalar=AsyncMock(return_value=SimpleNamespace(status=status) if status else None))
    with pytest.raises(HTTPException, match="RESULT_NOT_FOUND"):
        await service.submission_context(db, 1, "E1", lock=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("revoked", [False, True])
async def test_handler_lock_is_project_first_and_refresh_detects_withdraw(monkeypatch, revoked):
    calls = []
    task = PerformanceNodeTask(project_id=1, task_kind="result_reconsideration", revoked_at=None)
    node = object()

    async def scalar(statement):
        calls.append("project")
        assert "FOR UPDATE" in str(statement)
        return SimpleNamespace(id=1)

    async def refresh(row, **kwargs):
        calls.append("node" if row is node else "task_lock" if kwargs else "task_refresh")
        if row is task and revoked:
            row.revoked_at = datetime.now(UTC)

    async def appeal(db, row, **kwargs):
        calls.append("appeal_lock")
        if row.revoked_at:
            raise HTTPException(404, "TASK_NOT_FOUND")
        return object()

    monkeypatch.setattr(service, "reconsideration_for_task", appeal)
    db = SimpleNamespace(scalar=scalar, refresh=refresh)
    if revoked:
        with pytest.raises(HTTPException, match="TASK_NOT_FOUND"):
            await router._lock_task_context(db, task, node)
        assert calls == ["project", "node", "task_refresh", "appeal_lock"]
    else:
        await router._lock_task_context(db, task, node)
        assert calls == ["project", "node", "task_refresh", "appeal_lock", "task_lock"]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["locked_project", "revoked_after_refresh", "withdrawn", "missing_task", "completed", "inactive_project", "historically_skipped"])
async def test_dispatch_never_sends_invalid_or_busy_tasks(monkeypatch, case):
    from app.integrations.feishu import notification_service
    row = SimpleNamespace(id=1, task_id=5, status="retrying", attempts=3, next_retry_at=datetime.now(UTC), last_error="old")
    if case == "historically_skipped":
        row.status, row.last_error = "skipped", "IDENTITY_SWITCH_NOTIFICATION_INTERCEPTED"
    original_retry = row.next_retry_at
    task = SimpleNamespace(id=5, project_id=1, task_kind="result_reconsideration", revoked_at=None, status="completed" if case == "completed" else "pending")
    project = SimpleNamespace(id=1, status="ENDED" if case == "inactive_project" else "STARTED")
    statements = []

    class Savepoint:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    async def execute(statement):
        compiled = statement.compile(dialect=postgresql.dialect())
        statements.append(str(compiled))
        return result([row] if row.status in compiled.params["status_1"] else [])

    async def get(model, key):
        return None if model is not PerformanceNodeTask or case == "missing_task" else task

    async def scalar(statement):
        sql = str(statement.compile(dialect=postgresql.dialect()))
        assert "FOR UPDATE SKIP LOCKED" in sql
        return None if case == "locked_project" else project

    async def refresh(row):
        if case == "revoked_after_refresh":
            row.revoked_at = datetime.now(UTC)

    db = SimpleNamespace(execute=execute, get=get, scalar=scalar, refresh=refresh, begin_nested=Savepoint)
    send = AsyncMock()
    monkeypatch.setattr(notification_service, "send_notification", send)
    monkeypatch.setattr(service, "reconsideration_for_task", AsyncMock(side_effect=HTTPException(404, "TASK_NOT_FOUND")))
    processed, _ = await service.dispatch_notifications(db)
    send.assert_not_called()
    assert row.attempts == 3 and row.next_retry_at == original_retry
    if case == "locked_project":
        assert row.status == "retrying" and row.last_error == "old" and processed == 0
    elif case == "historically_skipped":
        assert row.status == "skipped" and row.last_error == "IDENTITY_SWITCH_NOTIFICATION_INTERCEPTED" and processed == 0
    else:
        assert row.status == "skipped" and processed == 1
    assert "FOR UPDATE" not in statements[0]


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['initial', 'retry_transfer', 'readonly', 'expired', 'closed', 'no_url',
                                  'test_receiver', 'blocked', 'unknown'])
async def test_reconsideration_invitation_dispatch_card_and_current_handler(monkeypatch, mode):
    from contextlib import nullcontext
    from urllib.parse import parse_qs, urlsplit
    from app.core.config import settings
    from app.integrations.feishu import notification_service
    from app.performance import notification_results as notices

    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', True)
    monkeypatch.setattr(settings, 'PUBLIC_BASE_URL', '' if mode == 'no_url' else 'https://app.invalid')
    row = SimpleNamespace(id=1, task_id=5, attempts=1 if mode == 'retry_transfer' else 0, status='pending')
    project = SimpleNamespace(id=10, cycle_ref='C3', name='项目', status='STARTED')
    due = datetime(2099, 1, 10, 10, tzinfo=UTC)
    task = SimpleNamespace(id=5, project_id=10, cycle_ref='C3', node_snapshot_id=42, member_snapshot_id=9,
        target_employee_no='E1', handler_ref='H1', status='pending', task_kind='result_reconsideration', revoked_at=None,
        due_at=datetime(2001, 1, 1, tzinfo=UTC) if mode == 'expired' else due)
    node = SimpleNamespace(node_id='appeal', project_id=10, node_type='result_reconsideration')
    cycle = SimpleNamespace(id=3, name='年度绩效', start_at=due-timedelta(days=9), end_at=due)
    grant = SimpleNamespace(id=81, task_id=5, recipient_employee_no='H2', read_only=mode == 'readonly')
    state = mode if mode in {'test_receiver', 'blocked', 'unknown'} else 'accepted'
    log = SimpleNamespace(result_snapshot=[{'delivery_state': state, 'message_id': 'om_real' if state in {'accepted', 'test_receiver'} else None}])
    async def execute(statement):
        if statement.column_descriptions[0]['entity'] is notices.PerformanceNodeTaskAuthorization:
            return result([grant] if mode in {'retry_transfer', 'readonly'} or state != 'accepted' else [])
        return result([row])
    async def get(model, key):
        from app.integrations.feishu.models import FeishuNotificationLog
        return {PerformanceNodeTask: task, service.PerformanceProjectNodeSnapshot: node, FeishuNotificationLog: log}.get(model)
    db = SimpleNamespace(execute=execute, get=get, scalar=AsyncMock(return_value=project),
                         refresh=AsyncMock(), begin_nested=nullcontext)
    appeal = SimpleNamespace(closed_at=due if mode == 'closed' else None, employee_no='E1', member_snapshot_id=9)
    monkeypatch.setattr(service, 'reconsideration_for_task', AsyncMock(return_value=appeal))
    monkeypatch.setattr(notices, '_cycle', AsyncMock(return_value=cycle))
    member = AsyncMock(return_value=SimpleNamespace(display_name='员工乙', employee_no='E1'))
    monkeypatch.setattr(notices, '_member', member)
    send = AsyncMock(return_value=SimpleNamespace(status='success', success_count=1, log_id=12))
    monkeypatch.setattr(notification_service, 'send_notification', send)
    await service.dispatch_notifications(db)
    if mode in {'readonly', 'expired', 'closed', 'no_url'}:
        send.assert_not_awaited()
        assert row.status == ('retrying' if mode == 'no_url' else 'skipped')
        return
    if state != 'accepted':
        send.assert_awaited_once()
        assert row.status == ('retrying' if state == 'unknown' else 'skipped')
        assert 'appeal_transfer_id' not in log.result_snapshot[0]
        return
    assert row.status == 'sent', row.last_error
    member.assert_awaited_once_with(db, project, 'E1', 9)
    send.assert_awaited_once()
    config, context, _ = send.await_args.args
    assert config.recipient_employee_no == ('H2' if mode == 'retry_transfer' else 'H1')
    render = notification_service.render_template
    assert render(config.message.title_template, context)[0] == '结果复议'
    assert render(config.message.content_template, context)[0] == ('员工乙 发起了结果复议，请尽快前往查看并处理。\n'
        '截止时间：2099-01-10 18:00\n评估周期：年度绩效\n周期范围：2099-01-01 - 2099-01-10')
    assert send.await_args.kwargs['card_mentions'] == [[0, 3, 'E1']]
    assert send.await_args.kwargs['biz_type'] == 'performance_reconsideration' and send.await_args.kwargs['biz_id'] == '5'
    assert config.card_button.enabled and config.card_button.text == '前往创梦绩效'
    assert parse_qs(urlsplit(config.card_button.url).query)['redirect'] == ['/performance/review?cycle_id=3&project_id=10&node=appeal']
    assert log.result_snapshot[0].get('appeal_transfer_id') == (81 if mode == 'retry_transfer' else None)


@pytest.mark.asyncio
async def test_router_mutations_return_same_status_and_use_current_employee(monkeypatch):
    app = FastAPI()
    app.include_router(router.router)
    db = object()
    context = object()
    app.dependency_overrides[router.get_session] = lambda: db
    app.dependency_overrides[router.get_performance_access_context] = lambda: context
    actor = SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1")
    monkeypatch.setattr(router, "_reconsideration_actor", AsyncMock(return_value=actor))
    output = {"id": 7, "version": 2, "can_edit": True, "can_withdraw": True, "window_open": True}
    submit, edit, withdraw = AsyncMock(return_value=output), AsyncMock(return_value=output), AsyncMock(return_value=output)
    monkeypatch.setattr(service, "submit_reconsideration", submit)
    monkeypatch.setattr(service, "edit_reconsideration", edit)
    monkeypatch.setattr(service, "withdraw_reconsideration", withdraw)
    url = "/performance/projects/1/result-reconsiderations"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(url, json={"reason": "初次"})).status_code == 201
        assert (await client.patch(url, json={"reason": "修改", "version": 1})).json() == output
        assert (await client.post(url + "/withdraw", json={"version": 2})).json() == output
        assert (await client.patch(url, json={"reason": "无版本"})).status_code == 422
        assert (await client.post(url + "/withdraw", json={})).status_code == 422
    submit.assert_awaited_once_with(db, 1, "E1", "初次", actor, None, context=context)
    edit.assert_awaited_once_with(db, 1, "E1", "修改", 1, actor)
    withdraw.assert_awaited_once_with(db, 1, "E1", 2, actor)


def test_migration_is_linear_and_preserves_rows(monkeypatch):
    path = Path(__file__).parents[1] / "alembic/versions/0300_pm_reconsideration_lifecycle.py"
    spec = importlib.util.spec_from_file_location("reconsideration_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.revision == "0300_pm_reconsideration_lifecycle"
    assert migration.down_revision == "0299_pm_node_task_source_type"
    calls = []
    monkeypatch.setattr(migration.op, "add_column", lambda table, column: calls.append((table, column)))
    migration.upgrade()
    assert [column.name for table, column in calls] == ["withdrawn_at", "version"]
    assert calls[0][1].nullable and not calls[1][1].nullable
    assert str(calls[1][1].server_default.arg) == "1"
    dropped = []
    monkeypatch.setattr(migration.op, "drop_column", lambda table, column: dropped.append(column))
    migration.downgrade()
    assert dropped == ["version", "withdrawn_at"]
