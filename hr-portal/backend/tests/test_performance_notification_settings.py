import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.sql.dml import Insert

from app.core.db import get_session
from app.performance import notification_settings_router
from app.performance.auth_context import PerformanceAccessContext
from app.performance.models import PerformanceNotificationSetting
from app.performance.notification_settings_router import (
    NotificationSettingsPatch,
    _defaults,
    get_notification_settings,
    update_notification_settings,
)


class MemoryNotificationDb:
    def __init__(self):
        self.info = {}
        self.setting = None
        self.commits = 0

    async def get(self, *_args):
        return self.setting

    async def execute(self, statement):
        if isinstance(statement, Insert) and self.setting is None:
            self.setting = PerformanceNotificationSetting(id=1, **_defaults().model_dump())
        return self

    def scalar_one(self):
        return self.setting

    async def commit(self):
        self.commits += 1

    async def refresh(self, _setting):
        pass


def _context() -> PerformanceAccessContext:
    return PerformanceAccessContext(
        subject_type="SYSTEM_ACCOUNT",
        subject_id=1,
        display_name="绩效管理员",
        account_type="PERFORMANCE_SUPER_ADMIN",
        portal_entry_permissions=("performance.admin",),
        role_grants=(),
        permission_codes=("performance.configuration.manage",),
    )


def _client(*, allowed: bool, db=None) -> TestClient:
    app = FastAPI()
    app.include_router(notification_settings_router.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: db or MemoryNotificationDb()
    if allowed:
        app.dependency_overrides[notification_settings_router._context] = _context
    else:
        async def deny():
            raise HTTPException(status_code=403, detail="forbidden")

        app.dependency_overrides[notification_settings_router._context] = deny
    return TestClient(app)


def test_notification_get_returns_capture_defaults_without_writing():
    db = MemoryNotificationDb()
    response = _client(allowed=True, db=db).get("/api/v1/performance/system-settings/notifications")

    assert response.status_code == 200
    assert response.json() == _defaults().model_dump()
    assert response.json()["progress_daily_rule"]["time"] == "18:00"
    assert response.json()["todo_task_rule"]["time"] == "10:00"
    assert db.setting is None
    assert db.commits == 0


def test_notification_get_and_patch_require_configuration_permission():
    client = _client(allowed=False)

    assert client.get("/api/v1/performance/system-settings/notifications").status_code == 403
    assert client.patch(
        "/api/v1/performance/system-settings/notifications",
        json={"calibration_delivery_mode": "after_calibration"},
    ).status_code == 403


def test_notification_patch_rejects_invalid_fields_and_null():
    for values in (
        {"feishu_push_enabled": False},
        {"unknown": False},
        {"calibration_delivery_mode": "invalid"},
        {"result_change_notification_scope": "invalid"},
        {"progress_daily_notification_enabled": None},
        {"progress_daily_rule": None},
    ):
        with pytest.raises(ValidationError):
            NotificationSettingsPatch(**values)


def test_each_policy_patch_persists_without_overwriting_others(monkeypatch):
    db = MemoryNotificationDb()
    events = []

    class Audit:
        def __init__(self, _db):
            pass

        def append_event(self, event):
            events.append(event)

    monkeypatch.setattr(notification_settings_router, "PerformanceAuditService", Audit)
    patches = (
        {"calibration_delivery_mode": "after_calibration"},
        {"result_change_notification_scope": "any_content"},
        {"todo_task_notification_enabled": False},
        {"progress_daily_notification_enabled": False},
        {"stage_start_notification_enabled": False},
        {"email_enabled": True},
    )
    for patch in patches:
        asyncio.run(update_notification_settings(NotificationSettingsPatch(**patch), _context(), db))

    reopened = asyncio.run(get_notification_settings(_context(), db))
    for patch in patches:
        for field, value in patch.items():
            assert getattr(reopened, field) == value
    assert reopened.feishu_push_enabled is True
    assert db.commits == len(patches)
    assert len(events) == len(patches)
    assert events[0].before_state["calibration_delivery_mode"] == "realtime"
    assert events[-1].after_state["email_enabled"] is True
    assert all(event.event_type == "PERFORMANCE_NOTIFICATION_SETTING_UPDATED" for event in events)

    asyncio.run(update_notification_settings(NotificationSettingsPatch(email_enabled=True), _context(), db))
    assert len(events) == len(patches)


def test_patch_http_returns_persisted_state_and_validates_unknown_fields(monkeypatch):
    db = MemoryNotificationDb()

    class Audit:
        def __init__(self, _db):
            pass

        def append_event(self, _event):
            pass

    monkeypatch.setattr(notification_settings_router, "PerformanceAuditService", Audit)
    client = _client(allowed=True, db=db)
    response = client.patch(
        "/api/v1/performance/system-settings/notifications",
        json={"stage_start_notification_enabled": False},
    )
    assert response.status_code == 200
    assert response.json()["stage_start_notification_enabled"] is False
    assert client.get("/api/v1/performance/system-settings/notifications").json()["stage_start_notification_enabled"] is False
    assert client.patch("/api/v1/performance/system-settings/notifications", json={"unexpected": True}).status_code == 422
    assert client.patch("/api/v1/performance/system-settings/notifications", json={"todo_task_notification_enabled": None}).status_code == 422


@pytest.mark.parametrize("field", ["todo_task_rule", "progress_daily_rule"])
@pytest.mark.parametrize("day_kind", ["calendar_day", "working_day"])
def test_todo_rule_three_modes_normalize_and_reopen(monkeypatch, day_kind, field):
    db = MemoryNotificationDb()

    class Audit:
        def __init__(self, _db):
            pass

        def append_event(self, _event):
            pass

    monkeypatch.setattr(notification_settings_router, "PerformanceAuditService", Audit)
    client = _client(allowed=True, db=db)
    for rule in (
        {
            "frequency": "specified",
            "days_before": [30, 0, 30],
            "day_kind": day_kind,
            "time": "09:05",
            "timezone": "Asia/Shanghai",
            "suppress_non_working_days": True,
        },
        {"frequency": "daily", "interval": 3, "time": "10:15", "timezone": "person"},
        {"frequency": "weekly", "interval": 2, "weekdays": [7, 1, 7], "time": "23:59", "timezone": "UTC"},
    ):
        response = client.patch("/api/v1/performance/system-settings/notifications", json={field: rule})
        assert response.status_code == 200
        saved = response.json()[field]
        assert saved["day_kind"] == rule.get("day_kind", "calendar_day")
        assert saved["days_before"] == sorted(set(rule.get("days_before", []))) if rule["frequency"] == "specified" else saved["days_before"] == []
        assert saved["weekdays"] == list(dict.fromkeys(rule.get("weekdays", []))) if rule["frequency"] == "weekly" else saved["weekdays"] == []
        assert client.get("/api/v1/performance/system-settings/notifications").json()[field] == saved


def test_day_kind_change_is_audited_once_and_sibling_patch_preserves_it(monkeypatch):
    db = MemoryNotificationDb()
    events = []

    class Audit:
        def __init__(self, _db):
            pass

        def append_event(self, event):
            events.append(event)

    monkeypatch.setattr(notification_settings_router, "PerformanceAuditService", Audit)
    client = _client(allowed=True, db=db)
    url = "/api/v1/performance/system-settings/notifications"
    rule = {"frequency": "specified", "days_before": [3], "day_kind": "calendar_day"}
    assert client.patch(url, json={"todo_task_rule": rule}).status_code == 200
    rule["day_kind"] = "working_day"
    assert client.patch(url, json={"todo_task_rule": rule}).status_code == 200
    assert len(events) == 2
    assert events[-1].before_state["todo_task_rule"]["day_kind"] == "calendar_day"
    assert events[-1].after_state["todo_task_rule"]["day_kind"] == "working_day"
    assert client.patch(url, json={"todo_task_rule": rule}).status_code == 200
    assert len(events) == 2
    assert client.patch(url, json={"email_enabled": True}).json()["todo_task_rule"]["day_kind"] == "working_day"
    for invalid in ("workday", ["calendar_day", "working_day"], None):
        commits = db.commits
        response = client.patch(url, json={"todo_task_rule": {**rule, "day_kind": invalid}})
        assert response.status_code == 422
        assert db.commits == commits
        assert client.get(url).json()["todo_task_rule"]["day_kind"] == "working_day"


def test_progress_rule_is_independent_audited_and_preserved_by_switches(monkeypatch):
    db = MemoryNotificationDb()
    events = []

    class Audit:
        def __init__(self, _db):
            pass

        def append_event(self, event):
            events.append(event)

    monkeypatch.setattr(notification_settings_router, "PerformanceAuditService", Audit)
    client = _client(allowed=True, db=db)
    url = "/api/v1/performance/system-settings/notifications"
    assert client.patch(url, json={"progress_daily_notification_enabled": False}).status_code == 200
    before = client.get(url).json()
    rule = {"frequency": "weekly", "interval": 2, "weekdays": [5, 1, 5], "time": "09:05"}
    saved = client.patch(url, json={"progress_daily_rule": rule}).json()
    assert saved["progress_daily_rule"]["weekdays"] == [5, 1]
    assert saved["todo_task_rule"] == before["todo_task_rule"]
    assert saved["progress_daily_notification_enabled"] is False
    assert events[-1].before_state["progress_daily_rule"]["time"] == "18:00"
    assert events[-1].after_state["progress_daily_rule"]["time"] == "09:05"
    count = len(events)
    assert client.patch(url, json={"progress_daily_rule": rule}).status_code == 200
    assert len(events) == count
    changed = client.patch(url, json={"todo_task_rule": {"time": "11:30"}, "email_enabled": True, "progress_daily_notification_enabled": True}).json()
    assert changed["progress_daily_rule"] == saved["progress_daily_rule"]
    commits = db.commits
    for invalid in (None, {"time": "24:00"}, {"unknown": True}):
        assert client.patch(url, json={"progress_daily_rule": invalid}).status_code == 422
    assert db.commits == commits
    assert client.get(url).json()["progress_daily_rule"] == saved["progress_daily_rule"]


def test_todo_rule_patch_does_not_overwrite_sibling_fields(monkeypatch):
    db = MemoryNotificationDb()

    class Audit:
        def __init__(self, _db):
            pass

        def append_event(self, _event):
            pass

    monkeypatch.setattr(notification_settings_router, "PerformanceAuditService", Audit)
    client = _client(allowed=True, db=db)
    assert client.patch("/api/v1/performance/system-settings/notifications", json={"email_enabled": True}).status_code == 200
    response = client.patch(
        "/api/v1/performance/system-settings/notifications",
        json={"todo_task_rule": {"frequency": "daily", "interval": 2}},
    )
    assert response.status_code == 200
    assert response.json()["email_enabled"] is True


@pytest.mark.parametrize(
    "rule",
    [
        {"frequency": "specified", "days_before": []},
        {"frequency": "weekly", "weekdays": []},
        {"frequency": "daily", "interval": 0},
        {"frequency": "daily", "interval": 1.5},
        {"frequency": "daily", "interval": True},
        {"frequency": "daily", "days_before": [366]},
        {"frequency": "weekly", "weekdays": [0]},
        {"frequency": "daily", "time": "9:00"},
        {"frequency": "daily", "time": "24:00"},
        {"frequency": "daily", "timezone": "Mars/Olympus"},
        {"frequency": "daily", "suppress_non_working_days": None},
        {"frequency": "daily", "unknown": 1},
        {"frequency": "specified", "days_before": [1], "day_kind": "workday"},
        {"frequency": "specified", "days_before": [1], "day_kind": ["calendar_day", "working_day"]},
        {"frequency": "specified", "days_before": [1], "day_kind": None},
    ],
)
@pytest.mark.parametrize("field", ["todo_task_rule", "progress_daily_rule"])
def test_todo_rule_invalid_values_are_rejected(rule, field):
    with pytest.raises(ValidationError):
        NotificationSettingsPatch(**{field: rule})


@pytest.mark.parametrize("field", ["todo_task_rule", "progress_daily_rule"])
def test_weekday_order_survives_reopen_and_reordering_is_audited(monkeypatch, field):
    db = MemoryNotificationDb()
    events = []

    class Audit:
        def __init__(self, _db):
            pass

        def append_event(self, event):
            events.append(event)

    monkeypatch.setattr(notification_settings_router, "PerformanceAuditService", Audit)
    client = _client(allowed=True, db=db)
    url = "/api/v1/performance/system-settings/notifications"
    rule = {"frequency": "weekly", "weekdays": [5, 1, 5, 3, 7]}
    saved = client.patch(url, json={field: rule})
    assert saved.status_code == 200
    assert saved.json()[field]["weekdays"] == [5, 1, 3, 7]
    assert client.get(url).json()[field]["weekdays"] == [5, 1, 3, 7]
    assert client.patch(url, json={field: rule}).status_code == 200
    assert len(events) == 1
    reordered = {**rule, "weekdays": [7, 3, 1, 5]}
    assert client.patch(url, json={field: reordered}).json()[field]["weekdays"] == [7, 3, 1, 5]
    assert len(events) == 2
    assert events[-1].before_state[field]["weekdays"] == [5, 1, 3, 7]
    assert events[-1].after_state[field]["weekdays"] == [7, 3, 1, 5]
    assert client.get(url).json()[field]["weekdays"] == [7, 3, 1, 5]


def test_schedule_beijing_frequency_and_communication_cutoff():
    from app.performance import notification_schedule as schedule
    from app.performance.notification_settings_router import TodoTaskRule

    friday = datetime(2026, 12, 11, 2, tzinfo=UTC)
    monday = friday + timedelta(days=3, hours=8)
    start = friday - timedelta(days=15)
    working = TodoTaskRule(frequency="specified", days_before=[1], day_kind="working_day", timezone="America/Los_Angeles")
    assert schedule.rule_slot(working, friday).isoformat() == "2026-12-11T10:00:00+08:00"
    assert schedule._rule_matches(working, start, monday, schedule.rule_slot(working, friday))
    assert not schedule._rule_matches(working, start, monday, schedule.rule_slot(working, friday + timedelta(days=1)))
    daily = TodoTaskRule(interval=3)
    assert schedule._rule_matches(daily, start, monday, schedule.rule_slot(daily, friday))
    weekly = TodoTaskRule(frequency="weekly", interval=2, weekdays=[1, 5])
    assert not schedule._rule_matches(weekly, start, monday, schedule.rule_slot(weekly, friday))
    assert schedule._rule_matches(weekly, start, monday, schedule.rule_slot(weekly, friday - timedelta(days=7)))
    assert schedule._communication_slot(monday).isoformat() == "2026-12-15T10:00:00+08:00"
    assert schedule._communication_slot(monday - timedelta(hours=9)).isoformat() == "2026-12-14T10:00:00+08:00"
    assert not schedule._due(friday, friday + timedelta(minutes=1), friday + timedelta(seconds=1))


def _scheduled_work(task_id, kind, start, end, *, completed=False, person=None, project_id=1):
    from app.performance.notification_schedule import Work

    return Work(
        SimpleNamespace(id=task_id, phase_id="", task_kind=kind, project_id=project_id, cycle_ref="cycle",
                        target_employee_no=person or f"member-{task_id}", handler_ref="employee",
                        created_at=start - timedelta(hours=2), status="completed" if completed else "pending",
                        revoked_at=None, submitted_at=start if completed else None, source_type=None),
        SimpleNamespace(id=task_id if kind != "result_communication" else 99,
                        node_id=f"node-{kind}", node_order=task_id, node_type=kind, name=kind, config={}),
        SimpleNamespace(id=project_id, project_ref=f"project-{project_id}", cycle_ref="cycle", name="绩效项目"),
        SimpleNamespace(id=2, cycle_ref="cycle", name="年度周期", start_at=start - timedelta(days=30), end_at=end + timedelta(days=30)),
        SimpleNamespace(employee_no=person or f"member-{task_id}", display_name=f"Member {task_id}"), SimpleNamespace(source_snapshot_id=1),
        start, end, completed,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["change", "first", "draft", "other_only", "format_only", "ambiguous", "unmatched", "live_template"])
async def test_key_work_marker_only_for_unique_changed_formal_answer(monkeypatch, case):
    from app.performance import notification_results, projects_router as api
    from app.performance.models import PerformanceNodeTask

    before = {"work": "<p>原内容</p>", "other": "备注"}
    task = PerformanceNodeTask(id=91, project_id=1, cycle_ref="C", target_employee_no="M", task_kind="work_summary",
        submitted_at=None if case == "first" else datetime.now(UTC), answer_version=1, answers=before,
        draft_answers={"work": "草稿", "other": "备注"}, status="pending" if case == "first" else "completed")
    fields = [{"id": "work", "label": "自由题" if case == "unmatched" else "重点工作总结："},
              {"id": "other", "label": "工作总结" if case == "ambiguous" else "其他"}]
    template = {"content": [{"content_id": "summary", "type": "work_summary", "items": fields}]}
    node = SimpleNamespace(node_type="work_summary", node_id="summary", config={} if case == "live_template" else {"template": template})
    actor = SimpleNamespace(actor_type="EMPLOYEE", actor_ref="M")
    db = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(status="STARTED", settings={})), commit=AsyncMock())
    for name, result in [("_self_summary_task", (task, node)), ("resolve_trusted_performance_actor", actor),
            ("_lock_task_context", None), ("_task_edit_allowed", True), ("_final_result_locked", False),
            ("_task_overdue_submission_allowed", True), ("_self_summary_template", template),
            ("_prepare_task_comparison", (None, None, None)), ("_sync_automatic_openings", None)]:
        monkeypatch.setattr(api, name, AsyncMock(return_value=result))
    monkeypatch.setattr(api, "_task_window", lambda *_: (None, None))
    monkeypatch.setattr(api.comparison_service, "evaluate_task", AsyncMock(return_value=(None, None)))
    for name in ("capture_final_result", "capture_result", "enqueue_result_change", "enqueue_final_result_change"):
        monkeypatch.setattr(notification_results, name, AsyncMock(return_value=None))
    events = []
    monkeypatch.setattr(api.PerformanceAuditService, "append_event", lambda _, event: events.append(event))
    work = before["work"] if case == "other_only" else "<b>原内容</b>" if case == "format_only" else "<p>新内容</p>"
    await api._save_self_summary(91, api.SelfSummaryAnswersPayload(answers={"work": work, "other": "新备注"}),
        case != "draft", _context(), db)
    assert len(events) == 1
    assert events[0].after_state.get("key_work_changed", False) is (case == "change")
    assert "新内容" not in str(events[0].after_state)


@pytest.mark.asyncio
async def test_key_work_digest_only_current_submitted_invitees_and_rechecks_each_task(monkeypatch):
    from sqlalchemy.dialects.postgresql import dialect
    from app.performance import notification_people as notices, notification_schedule as schedule, lifecycle_notifications as queue

    slot = datetime(2026, 12, 14, 19, tzinfo=schedule.BEIJING)
    start = slot - timedelta(hours=9)
    work = [_scheduled_work(i, "evaluation", start, slot + timedelta(hours=i) if i != 5 else slot, completed=i != 4)
            for i in range(1, 8)]
    for item in work:
        item.node.id, item.node.name = 20, "360°互评"
        item.node.config = {"template": {"executor_role_code": notices.ROLE_REVIEWER_360}}
    work[2].task.source_type = "VOLUNTARY"
    work[6].node.config = {}
    load = AsyncMock(return_value=work)
    monkeypatch.setattr(schedule, "_work", load)
    allowed = {i: {"R"} for i in range(1, 8)}
    monkeypatch.setattr(schedule, "_handlers", AsyncMock(return_value=allowed))
    submitted = AsyncMock(side_effect=lambda db, task, recipient, cutoff: task.id != 6 and recipient == "R" and cutoff == slot)
    monkeypatch.setattr(notices, "_submitted_by", submitted)
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[123, None]))
    assert not await notices.collect_key_work_notices(db, slot - timedelta(seconds=1), enabled_since=start)
    load.assert_not_awaited()
    assert await notices.collect_key_work_notices(db, slot, enabled_since=start) == 1
    insert = db.scalar.await_args.args[0].compile(dialect=dialect())
    assert "ON CONFLICT (event_key) DO NOTHING" in str(insert)
    payload = insert.params["payload"]
    assert insert.params["recipient"] == "R" and insert.params["due_at"] == slot
    assert payload["guard"]["ids"] == [1, 2] and payload["title"] == "360°互评内容变更"
    assert "Member 1、Member 2" in payload["body"] and schedule._deadline(slot + timedelta(hours=1)) in payload["body"]
    assert "评估周期：年度周期" in payload["body"] and payload["path"].endswith("node=node-evaluation")
    assert {call.args[1].id for call in submitted.await_args_list} == {1, 2, 6}
    condition = load.await_args.kwargs["condition"].compile(dialect=dialect())
    assert {"key_work_changed": True} in condition.params.values() and start in condition.params.values() and slot in condition.params.values()
    assert "PERFORMANCE_TASK_SUBMITTED" in condition.params.values() and "work_summary" in condition.params.values()
    assert await notices.collect_key_work_notices(db, slot + timedelta(minutes=1), enabled_since=start) == 0
    assert db.scalar.await_args.args[0].compile(dialect=dialect()).params["event_key"] == insert.params["event_key"]
    load.return_value = work[:2]
    allowed[1] = set()
    fresh = await notices.refresh_key_work(db, "R", payload, slot + timedelta(minutes=3))
    assert fresh["guard"]["ids"] == [2] and "Member 1" not in fresh["body"]
    assert schedule._deadline(slot + timedelta(hours=2)) in fresh["body"]
    assert [ref for _, _, ref in fresh["card_mentions"]] == ["member-2"]
    row = SimpleNamespace(expires_at=slot + timedelta(days=1), payload=payload, kind="key_work_change", recipient="R")
    allowed[2] = set()
    class AtSlot(datetime):
        @classmethod
        def now(cls, tz):
            return slot.astimezone(tz)
    monkeypatch.setattr(queue, "datetime", AtSlot)
    dispatch_db = SimpleNamespace(scalar=AsyncMock(return_value=row), get=AsyncMock(return_value=None), flush=AsyncMock())
    count, _ = await queue.dispatch_notifications(dispatch_db, [1], 7)
    assert count == 0 and row.status == "skipped"


def test_collect_four_schedule_notices_and_retry_without_duplicate(monkeypatch):
    from app.performance import lifecycle_notifications, notification_schedule as schedule

    day = datetime(2026, 12, 11, tzinfo=schedule.BEIJING)
    launched = day + timedelta(hours=9)
    previous = day - timedelta(days=1)
    work = [
        _scheduled_work(1, "work_summary", launched, day + timedelta(days=1)),
        _scheduled_work(2, "evaluation", launched, day + timedelta(days=1)),
        _scheduled_work(3, "evaluation", launched + timedelta(minutes=2), day + timedelta(days=1)),
        _scheduled_work(4, "work_summary", previous, day + timedelta(days=1), project_id=7),
        _scheduled_work(5, "result_communication", previous, previous + timedelta(hours=19), project_id=7),
        _scheduled_work(6, "result_communication", previous, previous + timedelta(hours=22), completed=True, project_id=7),
        _scheduled_work(7, "result_communication", previous, previous + timedelta(hours=20), project_id=1),
    ]
    work[1].node.name = "评分 *[复核]*"
    rows = {}

    class Db(MemoryNotificationDb):
        async def execute(self, statement):
            from sqlalchemy.dialects import postgresql
            sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
            if "performance_lifecycle_notifications" in sql:
                assert "'stage_start'" in sql and "due_at >=" in sql
                return SimpleNamespace(all=lambda: [(recipient, value[3]["ids"])
                    for (kind, _, recipient), value in rows.items() if kind == "stage_start"])
            assert "PERFORMANCE_PROJECT_STARTED" in sql
            return self

        def all(self):
            return [("cycle", "project-1", launched), ("cycle", "project-7", previous - timedelta(days=1))]

    async def enqueue(_db, kind, key, person, title, body, path, **kwargs):
        identity = kind, key, person
        if identity in rows:
            return False
        rows[identity] = title, body, path, kwargs["guard"]
        return True

    monkeypatch.setattr(lifecycle_notifications, "enqueue", enqueue)
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=work))
    monkeypatch.setattr(schedule, "_handlers", AsyncMock(return_value={item.task.id: {"employee"} for item in work}))

    async def management(_db, items, **_kwargs):
        return {item.task.id: {"hrbp-1": "hrbp"} for item in items}

    monkeypatch.setattr(schedule, "_management", management)
    db = Db()
    for when, expected in ((launched - timedelta(seconds=1), 0), (launched, 1),
                           (launched + timedelta(minutes=1), 0), (launched + timedelta(minutes=2), 1),
                           (day + timedelta(hours=10), 3), (day + timedelta(hours=18), 1)):
        assert asyncio.run(schedule.collect_due_notifications(db, when, enabled_since=previous)) == expected
        assert asyncio.run(schedule.collect_due_notifications(db, when, enabled_since=previous)) == 0

    stage_notices = [value for key, value in rows.items() if key[0] == "stage_start"]
    assert [notice[3]["ids"] for notice in stage_notices] == [[1, 2], [3]]
    by_kind = {key[0]: value for key, value in rows.items()}
    by_kind["stage_start"] = stage_notices[0]
    assert by_kind["stage_start"][2] == by_kind["todo"][2] == "/performance/workbench?cycle_id=2"
    for kind in ("stage_start", "todo", "progress_daily"):
        assert "\n**绩效项目**\n• **work\\_summary**\n" in by_kind[kind][1]
    assert r"• **评分 \*\[复核\]\***" + "\n" in by_kind["stage_start"][1]
    assert by_kind["todo"][0] == "创梦绩效任务提醒"
    assert by_kind["todo"][3]["ids"] == [4]
    for kind in ("communication_management", "communication_executor"):
        title, body, *_ = by_kind[kind]
        assert title == "result_communication截止提醒"
        assert body.startswith(r"**result\_communication**已截止")
    assert "\n**绩效项目**\n" in by_kind["communication_management"][1]
    assert by_kind["progress_daily"][2] == "/performance/project-management?cycle_id=2&management_role=hrbp&tab=overview"
    assert "待完成：1 人 完成率：50.00%" in by_kind["communication_management"][1]
    assert by_kind["communication_management"][2].endswith("management_role=hrbp&node_key=communicate")
    assert by_kind["communication_executor"][2] == "/performance/project-management/reminder?cycle_id=2&node_key=communicate&source=communication-executor"
    assert by_kind["communication_executor"][3]["cycle_id"] == 2
    assert by_kind["communication_executor"][3]["pending"] == [5, 7]
    assert "2 个沟通任务" in by_kind["communication_executor"][1]


@pytest.mark.asyncio
async def test_progress_daily_counts_writable_calibration_groups_and_rechecks_pending(monkeypatch):
    from app.performance import projects_router as perf, notification_schedule as schedule
    from app.performance.calibration_service import CALIBRATOR_ROLE_CODE

    now = datetime(2026, 12, 11, 18, tzinfo=schedule.BEIJING)
    item = _scheduled_work(1, "calibration", now - timedelta(days=1), now + timedelta(days=1), completed=True)
    item.task.phase_id, item.task.member_snapshot_id, item.task.calibration_completed_at = "p", 8, now
    item.node.project_id = item.project.id
    item.node.config = {"calibration": {"role_code": CALIBRATOR_ROLE_CODE, "phases": [{"phase_id": "p", "assignments": [
        {"handler_ref": item.task.handler_ref, "employee_no": item.task.target_employee_no}]}]}}
    grants = [SimpleNamespace(id=i, task_id=1, cycle_ref="cycle", project_id=1, status="ACTIVE", authorization_type="AUTHORIZE",
        grantor_employee_no="employee", recipient_employee_no=f"delegate-{i}", read_only=i == 3, authorization_settings={}) for i in (1, 2, 3)]
    load = AsyncMock(return_value={1: grants})
    monkeypatch.setattr(perf, "_calibration_progress_grants", load)
    monkeypatch.setattr(schedule, "_management", AsyncMock(return_value={1: {"H": "hrbp"}}))
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=[item]))
    db, post = SimpleNamespace(get=AsyncMock(return_value=None)), AsyncMock()
    await schedule._collect_progress(db, [item], schedule.ProgressDailyRule(), now, now, post)
    load.assert_awaited_once_with(db, {8})
    _, _, recipient, _, body, _ = post.await_args.args
    guard = post.await_args.kwargs["guard"]
    assert recipient == "H" and "待完成：1 人 完成率：33.33%" in body and guard["pending"] == [1]
    assert await schedule.validate_schedule_guard(db, "H", guard, now)
    grants[0].authorization_settings["calibration_completed_at"] = now.isoformat()
    fresh = await schedule.refresh_progress_daily(db, "H", {"guard": guard}, now)
    assert "待完成：1 人 完成率：66.67%" in fresh["body"]
    grants[1].authorization_settings["calibration_completed_at"] = now.isoformat()
    assert not await schedule.validate_schedule_guard(db, "H", guard, now)
    post.reset_mock()
    await schedule._collect_progress(db, [item], schedule.ProgressDailyRule(), now, now, post)
    post.assert_not_awaited()


@pytest.mark.asyncio
async def test_todo_dispatch_rejects_exact_deadline(monkeypatch):
    from app.performance import notification_schedule as s

    now = datetime(2026, 12, 15, 12, tzinfo=s.BEIJING)
    item = _scheduled_work(1, "work_summary", now - timedelta(days=1), now)
    monkeypatch.setattr(s, "_work", AsyncMock(return_value=[item]))
    monkeypatch.setattr(s, "_handlers", AsyncMock(return_value={1: {"E"}}))
    payload = {"guard": s._guard("todo", [item])}
    expires = now + timedelta(minutes=10)
    assert await s.refresh_todo(None, "E", payload, now - timedelta(microseconds=1), expires)
    assert await s.refresh_todo(None, "E", payload, now, expires) is None


@pytest.mark.asyncio
async def test_timed_collection_deadline_start_day_and_job_summary(monkeypatch):
    from app.performance import lifecycle_notifications as queue, notification_schedule as s

    slot = datetime(2026, 12, 15, 12, tzinfo=s.BEIJING)
    previous, later = slot - timedelta(days=1), slot + timedelta(hours=1)
    db = MemoryNotificationDb()
    db.flush = AsyncMock()
    db.setting = SimpleNamespace(feishu_push_enabled=True, stage_start_notification_enabled=False,
        todo_task_notification_enabled=True, progress_daily_notification_enabled=True,
        todo_task_rule={"time": "12:00"}, progress_daily_rule={"time": "12:00"})
    items = [
        _scheduled_work(1, "work_summary", previous, slot),
        _scheduled_work(2, "evaluation", slot - timedelta(minutes=90), later),
        _scheduled_work(3, "evaluation", previous, later),
        _scheduled_work(4, "evaluation", later, later + timedelta(days=1)),
        _scheduled_work(5, "evaluation", previous, later, completed=True),
        _scheduled_work(6, "evaluation", previous, later),
    ]
    monkeypatch.setattr(s, "_work", AsyncMock(return_value=items))
    monkeypatch.setattr(s, "_project_start_times", AsyncMock(return_value={}))
    monkeypatch.setattr(s, "_handlers", AsyncMock(return_value={i: {"employee-private"} for i in range(1, 6)}))
    monkeypatch.setattr(s, "_management", AsyncMock(return_value={2: {"private-hr": "hrbp"}, 3: {"private-hr": "hrbp"},
                                                                 5: {"other-hr": "hrbp"}, 6: {}}))
    monkeypatch.setattr(s, "_active_pending", AsyncMock(side_effect=lambda db, item: not item.completed))
    enqueue = AsyncMock(side_effect=[True, True, False, False])
    monkeypatch.setattr(queue, "enqueue", enqueue)
    assert not s._rule_matches(s.TodoTaskRule(), previous, slot, slot)
    assert s._rule_matches(s.TodoTaskRule(), previous, slot, slot - timedelta(microseconds=1))
    assert await s.collect_due_notifications(db, slot, enabled_since=previous) == 2
    todo, daily = enqueue.await_args_list
    assert todo.args[1:3] == ("todo", "2:2026-12-15") and todo.kwargs["guard"]["ids"] == [3]
    assert daily.args[1:3] == ("progress_daily", "2:2026-12-15") and daily.kwargs["guard"]["ids"] == [2, 3]
    _, log = await queue.dispatch_notifications(db, [], 1)
    for reason in ("todo.task.STAGE_START_DAY", "todo.task.NO_ELIGIBLE_HANDLER", "todo.task.NO_PENDING_TASKS",
                   "todo.task.SCHEDULE_AT_DEADLINE", "progress_daily.task.SCHEDULE_AT_DEADLINE",
                   "progress_daily.task.NO_HRBP_SCOPE", "progress_daily.notice.NO_PENDING_TASKS",
                   "progress_daily.task.STAGE_NOT_STARTED", "progress_daily.notice.ENQUEUED"):
        assert f"{reason}=1" in log
    assert "private" not in log and "绩效项目" not in log
    assert await s.collect_due_notifications(db, slot + timedelta(microseconds=154839), enabled_since=previous) == 0
    _, log = await queue.dispatch_notifications(db, [], 2)
    assert "todo.notice.DUPLICATE_NOTIFICATION=1" in log and "progress_daily.notice.DUPLICATE_NOTIFICATION=1" in log
    assert "ENQUEUED" not in log
    assert await queue.dispatch_notifications(db, [], 3) == (0, "performance lifecycle notices: claimed=0, delivered=0")


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["partial", "complete", "revoked", "disabled", "missing", "bad_role", "bad_pending", "moved", "deadline"])
async def test_progress_daily_dispatch_refreshes_only_original_hrbp_scope(monkeypatch, case):
    from dataclasses import replace
    from app.integrations.feishu import notification_service, receiver_resolver
    from app.performance import lifecycle_notifications as q, notification_schedule as s

    now = datetime(2026, 12, 15, 12, tzinfo=UTC)
    start, end = now - timedelta(days=1), now + timedelta(hours=1)
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now
    monkeypatch.setattr(q, "datetime", Clock)
    first, second = [_scheduled_work(i, "evaluation", start, now if case == "deadline" else end) for i in (1, 2)]
    second.node.id = first.node.id
    hidden = _scheduled_work(3, "evaluation", start, end, project_id=7)
    hidden.project.name = "不应外发的项目"
    expired = _scheduled_work(4, "work_summary", start, now)
    original = [first, second, hidden, expired] if case == "partial" else [first, second]
    guard = s._guard("progress_daily", original, role="hrbp")
    if case == "bad_role":
        guard["role"] = "project_admin"
    if case == "bad_pending":
        guard["pending"] = [999]
    row = SimpleNamespace(kind="progress_daily", recipient="H", event_key="original-key", status="dispatching",
        expires_at=now + timedelta(minutes=20), payload={"title": "绩效进度日报", "body": "旧正文", "guard": guard,
        "path": "/performance/project-management?cycle_id=2&management_role=hrbp&tab=overview"})
    live = []
    for item in original:
        if case == "missing":
            continue
        if case == "complete" or case == "partial" and item is second:
            item.task.status = "completed"
            item = replace(item, completed=True)
        if case == "moved":
            item = replace(item, end=end + timedelta(hours=1))
        live.append(item)
    work = AsyncMock(return_value=live)
    monkeypatch.setattr(s, "_work", work)
    scope = AsyncMock(return_value={} if case == "revoked" else {1: {"H": "hrbp"}, 2: {"H": "hrbp"},
                                                                 3: {"H": "project_admin"}, 4: {"H": "hrbp"}})
    monkeypatch.setattr(s, "_management", scope)
    setting = SimpleNamespace(feishu_push_enabled=True, progress_daily_notification_enabled=case != "disabled")
    log = SimpleNamespace(result_snapshot=[{"message_id": "simulated"}])
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[row, None]), flush=AsyncMock(),
        get=AsyncMock(side_effect=lambda model, *_, **__: setting if model is PerformanceNotificationSetting else log))
    monkeypatch.setattr(q, "performance_notice_url", lambda path: "https://example.invalid" + path)
    monkeypatch.setattr(receiver_resolver, "performance_notification_config", AsyncMock(return_value=object()))
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value="normal"))
    send = AsyncMock(return_value=SimpleNamespace(log_id=42, errors=[]))
    monkeypatch.setattr(notification_service, "send_notification", send)
    count, message = await q.dispatch_notifications(db, [1, 1], 7)
    if case == "partial":
        assert count == 1 and row.outcome == "DELIVERED"
        work.assert_awaited_once_with(db, {1, 2, 3, 4})
        scope.assert_awaited_once_with(db, live, include_admin=False, recipient="H")
        send.assert_awaited_once()
        assert send.await_args.kwargs["biz_id"] == "original-key"
        body = send.await_args.args[1]["body"]
        assert "待完成：1 人 完成率：50.00%" in body and "旧正文" not in body
        assert hidden.project.name not in body and "work" not in body
        assert row.payload["guard"]["ids"] == [1, 2] and row.payload["guard"]["pending"] == [1]
        assert "PERMISSION_REVOKED=1" in message and "STAGE_DEADLINE_REACHED=1" in message
    else:
        assert count == 0 and row.status == "skipped"
        assert row.outcome == {"complete": "NO_PENDING_TASKS", "revoked": "PERMISSION_REVOKED",
            "disabled": "NOTIFICATION_DISABLED", "missing": "TASK_SCOPE_INVALID", "moved": "TASK_WINDOW_CHANGED",
            "deadline": "STAGE_DEADLINE_REACHED"}.get(case, "INVALID_SCHEDULE_GUARD")
        send.assert_not_awaited()


def _stage_review(task_id, start, source, offset=0):
    item = _scheduled_work(task_id, "evaluation", start, start + timedelta(hours=2))
    item.node.name = "360°反馈"
    item.node.config = {"template": {"executor_role_code": "assessment.reviewer_360"}}
    item.task.source_type = source
    item.task.created_at = start + timedelta(seconds=offset)
    return item


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", [-1, 0, 10, 137, 171, 180, 181])
async def test_stage_start_excludes_voluntary_before_grouping(offset):
    from app.performance import notification_schedule as schedule

    start = datetime(2026, 12, 15, 10, 30, tzinfo=schedule.BEIJING)
    item = _stage_review(1, start, "VOLUNTARY", offset)
    post = AsyncMock()
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    await schedule._collect_stage(db, [item], {1: {"E1"}}, {("cycle", "project-1"): start},
                                  start + timedelta(minutes=4), start, post)
    post.assert_not_awaited()
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_stage_start_no_second_card_after_volunteering():
    from app.performance import notification_schedule as schedule

    start = datetime(2026, 12, 15, 10, 30, tzinfo=schedule.BEIJING)
    launched = {("cycle", "project-1"): start - timedelta(minutes=10)}
    work = [_scheduled_work(i, kind, start, start + timedelta(hours=2))
            for i, kind in [(176, "work_summary"), (177, "evaluation")]]
    handlers = {176: {"E1"}, 177: {"E1"}, 34621: {"E1"}, 34622: {"E2"}}
    recorded = []
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: recorded)))
    post = AsyncMock()
    await schedule._collect_stage(db, work, handlers, launched, start, start, post)
    post.assert_awaited_once()
    first = post.await_args
    assert first.kwargs["guard"]["ids"] == [176, 177]
    recorded.append((first.args[2], first.kwargs["guard"]["ids"]))
    work.extend([_stage_review(34621, start, "VOLUNTARY", 137), _stage_review(34622, start, "VOLUNTARY", 171)])
    await schedule._collect_stage(db, work, handlers, launched, start + timedelta(minutes=3), start, post)
    post.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("source", [None, "DEFAULT", "INVITE"])
async def test_stage_start_only_formal_tasks_contribute_to_key_and_body(source):
    from app.performance import notification_schedule as schedule

    start = datetime(2026, 12, 15, 10, 30, tzinfo=schedule.BEIJING)
    formal = _stage_review(1, start, source) if source else _scheduled_work(1, "evaluation", start, start + timedelta(hours=2))
    voluntary = _stage_review(2, start, "VOLUNTARY")
    voluntary.node.name = "不应出现的环节"
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    post = AsyncMock()
    await schedule._collect_stage(db, [formal, voluntary], {1: {"E1"}, 2: {"E1"}},
                                  {("cycle", "project-1"): start}, start, start, post)
    post.assert_awaited_once()
    call = post.await_args
    assert call.args[1] == "2:((1, 1, ''),)"
    assert formal.node.name in call.args[4] and voluntary.node.name not in call.args[4]
    assert call.kwargs["guard"] == schedule._guard("stage_start", [formal])


@pytest.mark.asyncio
async def test_stage_start_uses_first_tick_after_actual_launch():
    from app.performance import notification_schedule as schedule

    start = datetime(2026, 12, 14, 3, 20, tzinfo=UTC)
    actual = start + timedelta(seconds=37)
    tick = start + timedelta(minutes=1)
    first = _scheduled_work(1, "work_summary", start, start + timedelta(minutes=2))
    future = _scheduled_work(2, "work_summary", start + timedelta(minutes=2), start + timedelta(hours=2))
    completed = _scheduled_work(3, "work_summary", start, start + timedelta(hours=2), completed=True)
    denied = _scheduled_work(4, "work_summary", start, start + timedelta(hours=2))
    closed = _scheduled_work(5, "work_summary", start, actual - timedelta(seconds=1))
    handlers = {task_id: {"E1"} for task_id in (1, 2, 3, 5)}
    launched = {("cycle", "project-1"): actual}
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    post = AsyncMock()
    work = [first, future, completed, denied, closed]
    await schedule._collect_stage(db, work, handlers, launched, start, start, post)
    post.assert_not_awaited()
    db.execute.assert_not_awaited()
    await schedule._collect_stage(db, work, handlers, launched, tick, start, post)
    post.assert_awaited_once()
    call = post.await_args
    assert call.args[0:3] == ("stage_start", "2:((1, 1, ''), (1, 3, ''), (1, 4, ''))", "E1")
    assert call.kwargs["guard"]["ids"] == [1]
    assert call.kwargs["expires_at"] == actual + timedelta(minutes=30)


@pytest.mark.asyncio
@pytest.mark.parametrize("mixed", [False, True])
async def test_stage_start_excludes_reconsideration_at_submission(monkeypatch, mixed):
    from app.performance import notification_schedule as schedule, projects_router

    start = datetime(2026, 12, 15, 10, 30, tzinfo=schedule.BEIJING)
    launched = start - timedelta(days=5)
    appeal = _scheduled_work(2, "result_reconsideration", start, start + timedelta(days=1))
    appeal.task.created_at = start
    formal = _scheduled_work(1, "work_summary", start, start + timedelta(hours=2))
    monkeypatch.setattr(projects_router, "_completion_reconsideration_valid", AsyncMock(return_value=True))
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    post = AsyncMock()
    await schedule._collect_stage(db, [formal, appeal] if mixed else [appeal], {1: {"E1"}, 2: {"E1"}},
                                  {("cycle", "project-1"): launched}, start + timedelta(seconds=30), launched, post)
    if not mixed:
        post.assert_not_awaited()
        return
    post.assert_awaited_once()
    assert post.await_args.args[1] == "2:((1, 1, ''),)"
    assert post.await_args.kwargs["guard"] == schedule._guard("stage_start", [formal])


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["only", "mixed", "withdrawn"])
async def test_stage_start_rechecks_queued_reconsideration(monkeypatch, case):
    from app.performance import notification_schedule as schedule, projects_router

    now = datetime.now(UTC)
    start = now - timedelta(minutes=5)
    formal = _scheduled_work(1, "work_summary", start, now + timedelta(hours=1))
    appeal = _scheduled_work(2, "result_reconsideration", start, now + timedelta(days=1))
    appeal.node.name = "绩效申诉"
    items = [appeal] if case == "only" else [formal, appeal]
    payload = {"guard": schedule._guard("stage_start", items), "body": schedule._body_for_stages(items)}
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=[formal] if case == "withdrawn" else items))
    monkeypatch.setattr(schedule, "_handlers", AsyncMock(return_value={1: {"E1"}, 2: {"E1"}}))
    monkeypatch.setattr(projects_router, "_completion_reconsideration_valid", AsyncMock(return_value=True))
    db = SimpleNamespace(scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [2])))
    refreshed = await schedule.refresh_stage_start(db, "E1", payload, now)
    if case == "only":
        assert refreshed is None
        return
    if case == "withdrawn":
        sql = db.scalars.await_args.args[0].compile(compile_kwargs={"literal_binds": True})
        assert "'result_reconsideration'" in str(sql) and "revoked_at IS NOT NULL" in str(sql)
    assert refreshed["guard"] == schedule._guard("stage_start", [formal])
    assert refreshed["body"] == schedule._body_for_stages([formal])


@pytest.mark.asyncio
async def test_stage_start_reuses_legacy_queue_coverage_per_recipient():
    from app.performance import notification_schedule as schedule

    start = datetime(2026, 12, 14, 3, 20, tzinfo=UTC)
    work = [_scheduled_work(task_id, "work_summary", start + timedelta(minutes=offset), start + timedelta(hours=1))
            for task_id, offset in ((1, 0), (2, 2), (3, 2), (4, 2))]
    work[3].task.created_at = start + timedelta(minutes=6)
    handlers = {task_id: {"E1"} for task_id in (1, 2, 3, 4)}
    handlers[2].add("E2")
    launched = {("cycle", "project-1"): start}
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [("E1", [1, 2])])))
    post = AsyncMock()
    tick = start + timedelta(minutes=6)
    await schedule._collect_stage(db, work, handlers, launched, tick, start, post)
    assert {call.args[2]: call.kwargs["guard"]["ids"] for call in post.await_args_list} == {"E1": [3], "E2": [2]}
    assert db.execute.await_count == 1
    sql = db.execute.await_args.args[0].compile()
    assert start in sql.params.values()
    assert ["pending", "dispatching", "sent", "skipped", "unknown"] in sql.params.values()

    post.reset_mock()
    await schedule._collect_stage(db, work[:1], handlers, launched, tick, start + timedelta(seconds=1), post)
    await schedule._collect_stage(db, work[:1], handlers, launched, start + timedelta(minutes=30), start, post)
    post.assert_not_awaited()
    assert db.execute.await_count == 1


@pytest.mark.asyncio
async def test_scoped_notice_link_reuses_delivery_key_without_exposing_employee_numbers():
    from urllib.parse import parse_qs, urlsplit
    from app.performance.lifecycle_notifications import enqueue

    statement = AsyncMock(return_value=1)
    db = SimpleNamespace(scalar=statement)
    path = "/performance/review?cycle_id=2&tab=members&node=__team-results__"
    kwargs = {"guard": {"members": {"PERSON-123": 3}}, "scoped_link": True, "replace": True}
    assert await enqueue(db, "calibration_changed_merge", [1, "manager"], "RECIPIENT-123", "title", "body", path, **kwargs)
    compiled = statement.await_args.args[0].compile()
    assert compiled.params["payload"]["button_text"] == "前往创梦绩效"
    query = parse_qs(urlsplit(compiled.params["payload"]["path"]).query)
    assert query == {"cycle_id": ["2"], "tab": ["members"], "node": ["__team-results__"], "notice": [compiled.params["event_key"]]}
    assert len(query["notice"][0]) == 64
    assert "ON CONFLICT (event_key) DO UPDATE" in str(compiled)


def test_communication_notice_http_contract_rejects_invalid_scope_key(monkeypatch):
    from app.performance import lifecycle_notifications as notices, projects_router

    load = AsyncMock(return_value={"items": [], "total": 0})
    monkeypatch.setattr(notices, "communication_notice_tasks", load)
    app = FastAPI()
    app.include_router(projects_router.router)
    db = object()
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[projects_router.get_performance_access_context] = _context
    client = TestClient(app)
    notice = "a" * 64
    path = "/performance/notifications"
    assert client.get(f"{path}/invalid/communication-tasks?cycle_id=2").status_code == 422
    load.assert_not_awaited()
    response = client.get(f"{path}/{notice}/communication-tasks?cycle_id=2&page=2&page_size=10")
    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0}
    load.assert_awaited_once_with(db, _context(), 2, notice, None, 2, 10)


def _notice_context(employee_no):
    return PerformanceAccessContext("EMPLOYEE", 0, employee_no, None, (), (), (), effective_employee_no=employee_no)


@pytest.mark.asyncio
async def test_notice_scope_requires_authenticated_recipient_kind_status_and_cycle(monkeypatch):
    from app.performance import auth_context, lifecycle_notifications as notices
    from sqlalchemy.dialects import postgresql

    actor = AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1"))
    monkeypatch.setattr(auth_context, "resolve_trusted_performance_actor", actor)
    event = "a" * 64
    cycle = SimpleNamespace(id=2, cycle_ref="cycle")
    notice = SimpleNamespace(recipient="E1", payload={"guard": {"cycle_id": 2, "pending": []}})

    async def select_notice(statement):
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        assert f"event_key = '{event}'" in sql
        assert "kind IN ('communication_executor')" in sql
        assert "status IN ('dispatching', 'sent', 'unknown')" in sql
        return notice if "recipient = 'E1'" in sql else None

    db = SimpleNamespace(get=AsyncMock(return_value=cycle), scalar=select_notice)
    assert await notices.communication_notice_tasks(db, _notice_context("E1"), 2, event, None, 1, 50) == {"items": [], "total": 0}
    actor.return_value.actor_ref = "E2"
    with pytest.raises(HTTPException) as wrong_recipient:
        await notices.communication_notice_tasks(db, _notice_context("E1"), 2, event, None, 1, 50)
    assert wrong_recipient.value.status_code == 404
    actor.return_value.actor_ref = "E1"
    with pytest.raises(HTTPException) as wrong_cycle:
        await notices.communication_notice_tasks(db, _notice_context("E1"), 3, event, None, 1, 50)
    assert wrong_cycle.value.status_code == 404


@pytest.mark.asyncio
async def test_communication_landing_filters_completed_and_reassigned_tasks_before_pagination(monkeypatch):
    from app.performance import lifecycle_notifications as notices, notification_schedule as schedule

    now = datetime.now(UTC)
    work = [_scheduled_work(i, schedule.COMMUNICATION, now, now, project_id=2 if i == 5 else 1, completed=i == 3)
            for i in (5, 3, 4, 1)]
    monkeypatch.setattr(notices, "_landing_notice", AsyncMock(return_value=(work[0].cycle, SimpleNamespace(recipient="E1"), {"cycle_id": 2, "pending": [1, 3, 4, 5]})))
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=work))
    handlers = AsyncMock(return_value={1: {"E1"}, 4: {"replacement"}, 5: {"E1"}})
    monkeypatch.setattr(schedule, "_handlers", handlers)
    db = SimpleNamespace(get=AsyncMock(return_value=None))
    result = await notices.communication_notice_tasks(db, _notice_context("E1"), 2, "event", "member", 2, 1)
    assert result["total"] == 2 and result["items"][0]["task_id"] == 5
    assert result["items"][0]["project_id"] == 2
    schedule._work.assert_awaited_once_with(db, {1, 3, 4, 5})
    handlers.assert_awaited_once_with(db, [work[0], work[2], work[3]], recipient="E1")
    db.get.return_value = SimpleNamespace(overdue_single_submission_enabled=False)
    assert await notices.communication_notice_tasks(db, _notice_context("E1"), 2, "event", "member", 1, 50) == {"items": [], "total": 0}


@pytest.mark.asyncio
async def test_switch_filters_real_operator_from_notice_before_pagination(monkeypatch):
    from app.performance import self_exclusion, lifecycle_notifications as notices, notification_schedule as schedule

    now = datetime.now(UTC)
    work = [_scheduled_work(i, schedule.COMMUNICATION, now, now, person=no) for i, no in enumerate(("A", "B", "D"), 1)]
    monkeypatch.setattr(notices, "_landing_notice", AsyncMock(return_value=(work[0].cycle, SimpleNamespace(recipient="B"), {"cycle_id": 2, "pending": [1, 2, 3]})))
    monkeypatch.setattr(self_exclusion, "resolve_performance_viewers", AsyncMock(return_value=("A", "B")))
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=work))
    monkeypatch.setattr(schedule, "_handlers", AsyncMock(return_value={i: {"B"} for i in [1, 2, 3]}))
    db = SimpleNamespace(get=AsyncMock(return_value=None))
    result = await notices.communication_notice_tasks(db, _notice_context("B"), 2, "event", None, 1, 1)
    assert result["total"] == 1 and result["items"][0]["task_id"] == 3


@pytest.mark.asyncio
async def test_calibration_notice_filters_role_project_and_current_member_access(monkeypatch):
    from app.performance import lifecycle_notifications as notices, notification_results as results
    from app.performance.models import PROJECT_STATUS_STARTED

    project = SimpleNamespace(id=1, cycle_ref="cycle", status=PROJECT_STATUS_STARTED)
    cycle = SimpleNamespace(cycle_ref="cycle")
    guard = {"project_id": 1, "role": "manager", "members": {"E1": 11, "E2": 12, "E3": 13}}
    db = SimpleNamespace(get=AsyncMock(return_value=project))
    monkeypatch.setattr(notices, "_landing_notice", AsyncMock(return_value=(cycle, SimpleNamespace(kind="calibration_changed_merge", recipient="M"), guard)))
    monkeypatch.setattr(results, "_member", AsyncMock(side_effect=[SimpleNamespace(id=11), SimpleNamespace(id=12), SimpleNamespace(id=99)]))
    monkeypatch.setattr(results, "_manager_final_access", AsyncMock(side_effect=[True, False]))
    scope = await notices.notice_member_scope(db, _notice_context("M"), 2, "event", "manager")
    assert scope == {1: {"E1"}}
    assert notices.limit_notice_members([(project, {"E1", "E2"}), (SimpleNamespace(id=2), {"E1"})], scope) == [(project, {"E1"})]
    assert notices.limit_notice_members([(project, {"E2"})], scope) == [(project, set())]
    with pytest.raises(HTTPException) as wrong_role:
        await notices.notice_member_scope(db, _notice_context("M"), 2, "event", "hrbp")
    assert wrong_role.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize('kind,original,has_source,eligible', [
    ('evaluation', True, True, False), ('evaluation', False, False, False),
    ('evaluation', False, True, True), ('work_summary', False, True, False),
    ('result_reconsideration', False, True, True), ('calibration', True, True, True),
])
async def test_final_change_requires_formal_baseline_and_non_original_executor(monkeypatch, kind, original, has_source, eligible):
    from app.performance import notification_results as results, projects_router as shared
    from app.performance.models import PROJECT_STATUS_STARTED

    project = SimpleNamespace(id=9, cycle_ref='C', status=PROJECT_STATUS_STARTED)
    node = SimpleNamespace(id=4, node_type=kind, config={'template': {'include_final_result': True}})
    task = SimpleNamespace(member_snapshot_id=3, target_employee_no='E', handler_ref='original')
    db = SimpleNamespace(scalar=AsyncMock(return_value=1 if original else None))
    monkeypatch.setattr(results, '_active_member_calibration', AsyncMock(return_value=False))
    monkeypatch.setattr(shared, '_effective_member_result', AsyncMock(return_value={
        'final_node': node, 'source_tasks': [task] if has_source else [], 'answers': {'rating': 'B'}}))
    monkeypatch.setattr(shared, '_matrix_node_schema', AsyncMock(return_value=[{'id': 's', 'fields': [
        {'id': 'rating', 'type': 'rating', 'options': [{'id': 'B'}]}]}]))
    captured = await results.capture_final_result(db, project, task, node,
        actor=SimpleNamespace(actor_ref='original' if original else 'delegate'))
    assert captured == ({'rating': 'B'} if eligible else None)
    if original and kind == 'evaluation':
        monkeypatch.setattr(results, '_active_member_calibration', AsyncMock(return_value=True))
        assert await results.capture_final_result(db, project, task, node, actor=SimpleNamespace(actor_ref='original')) == {'rating': 'B'}


@pytest.mark.asyncio
@pytest.mark.parametrize('kind,mode,changed,expected', [
    ('calibration', 'after_calibration', True, 'calibration_merge_source'),
    ('calibration', 'immediate', True, 'calibration_changed'),
    ('evaluation', 'after_calibration', True, 'calibration_changed'),
    ('result_reconsideration', 'after_calibration', True, 'calibration_changed'),
    ('evaluation', 'immediate', False, None),
])
async def test_project_report_final_change_routes_and_mode(monkeypatch, kind, mode, changed, expected):
    from app.performance import notification_results as results

    project = SimpleNamespace(id=12)
    cycle = SimpleNamespace(id=8, name='年度', start_at=None, end_at=None)
    member = SimpleNamespace(id=4, snapshot_id=5, employee_no='E', display_name='成员',
                             project_manager_employee_no='P', direct_supervisor_employee_no=None)
    task = SimpleNamespace(id=22, answer_version=2, member_snapshot_id=5, target_employee_no='E')
    db = SimpleNamespace(flush=AsyncMock(), get=AsyncMock(return_value=SimpleNamespace(calibration_delivery_mode=mode)))
    for key, value in {'_cycle': cycle, '_member': member, '_actor_name': '校准人', '_calibration_hrbps': set(),
        '_active_member_calibration': False,
        '_project_manager_task': (3, 'pm', 42, 'final'), '_last_calibration_deadline': datetime.now(UTC) + timedelta(days=1),
        'capture_final_result': {'rating': 'B' if changed else 'A'}}.items():
        monkeypatch.setattr(results, key, AsyncMock(return_value=value))
    queue = AsyncMock()
    monkeypatch.setattr(results, 'enqueue', queue)
    await results.enqueue_final_result_change(db, project, task, SimpleNamespace(node_type=kind), SimpleNamespace(actor_ref='A'),
                                            {'rating': 'A'})
    if not expected:
        queue.assert_not_awaited()
        return
    queue.assert_awaited_once()
    args, kwargs = queue.await_args
    assert args[1] == expected and args[3:5] == ('P', '项目下级的绩效评估结果变更')
    assert '校准人 修改了 成员' in args[5] and 'rootReviewId=42' in args[6] and 'activeTab=management-final' in args[6]
    assert kwargs['guard']['destination'] == [3, 'pm', 42, 'final']
    assert kwargs['replace'] == (expected == 'calibration_merge_source')


@pytest.mark.asyncio
async def test_project_report_permission_needs_current_task_and_visible_final_fields(monkeypatch):
    from app.performance import notification_results as results, projects_router as shared

    final_template = {'content': [{'id': 'score', 'type': 'custom', 'items': [{'id': 'note', 'kind': 'fill'}]}]}
    ref = {'content_slot': 'reference', 'reference_kind': 'node', 'reference_value': 'final'}
    template = {'executor_types': ['PROJECT_MANAGER'], 'content': [ref]}
    final = SimpleNamespace(id=5, node_id='final')
    node = SimpleNamespace(id=4, node_id='project-lead', node_order=2, config={'template': template})
    rows = [(SimpleNamespace(id=7), node)]
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: rows)))
    project, member = SimpleNamespace(id=8, cycle_ref='C'), SimpleNamespace(employee_no='E', project_manager_employee_no='P', snapshot_id=3)
    monkeypatch.setattr(results, '_notice_final_node', AsyncMock(return_value=final))
    monkeypatch.setattr(shared, '_reference_template', AsyncMock(return_value=final_template))
    monkeypatch.setattr(shared, '_task_window', lambda *_: (None, None))
    read = lambda recipient: results._project_manager_task(db, project, member, recipient)
    assert await read('admin') is None
    assert await read('P') == (2, 'project-lead', 7, 'final')
    ref['reference_settings'] = {'content_settings': {'score': {'items': {'note': {'allowView': False}}}}}
    assert await read('P') is None
    ref.pop('reference_settings')
    ref['settings'] = {'allowView': False}
    assert await read('P') is None
    ref.pop('settings')
    template['executor_types'] = ['DIRECT_MANAGER']
    assert await read('P') is None
    template['executor_types'] = ['PROJECT_MANAGER']
    rows.clear()
    assert await read('P') is None


@pytest.mark.asyncio
async def test_project_report_merge_rechecks_each_member_before_delivery(monkeypatch):
    from app.performance import notification_results as results
    from app.performance.models import PROJECT_STATUS_STARTED

    project = SimpleNamespace(id=10, name='项目', status=PROJECT_STATUS_STARTED)
    db = SimpleNamespace(get=AsyncMock(return_value=project))
    cycle = SimpleNamespace(id=9, name='周期', start_at=None, end_at=None)
    monkeypatch.setattr(results, '_cycle', AsyncMock(return_value=cycle))
    monkeypatch.setattr(results, '_member', AsyncMock(side_effect=lambda _db, _project, no: SimpleNamespace(id=int(no))))
    access = AsyncMock(side_effect=[None, (2, 'other-stage', 5, 'final')])
    monkeypatch.setattr(results, '_project_manager_task', access)
    row = SimpleNamespace(recipient='P', event_key='key', payload={'body': '旧名单', 'card_mentions': [[0, 3, '1']],
        'guard': {'project_id': 10, 'members': {'1': 1, '2': 2}, 'changes': [dict(actor='a',actor_name='处理人',
            employee_no=no,target_name=name) for no, name in [('1','已移除'),('2','仍可见')]]}})
    refreshed = await results.refresh_project_report(db, row)
    assert '已移除' not in refreshed['body'] and '仍可见' in refreshed['body']
    assert [entry[-1] for entry in refreshed['card_mentions']] == ['a', '2']
    assert refreshed['guard']['members'] == {'2': 2} and 'node=other-stage&notice=key' in refreshed['path']
    access.side_effect = [None, None]
    assert await results.refresh_project_report(db, row) is None


def test_project_report_merge_groups_by_actor_and_deduplicates_members():
    from app.performance.notification_results import _project_report_summary
    project, cycle = SimpleNamespace(name='项目'), SimpleNamespace(name='周期', start_at=None, end_at=None)
    guards = [dict(actor=a, actor_name=a, employee_no=b, target_name=b) for a, b in [('甲','一'),('乙','一'),('甲','二'),('甲','一')]]
    body = _project_report_summary(project, cycle, guards)
    assert '甲 修改了以下人员的绩效评估结果：一、二' in body
    assert '乙 修改了以下人员的绩效评估结果：一\n' in body
    assert len(body.mentions) == 5


@pytest.mark.asyncio
async def test_offboarding_groups_same_reviewer_and_hrbp_across_projects_and_rechecks_scope(monkeypatch):
    from app.performance import lifecycle_notifications as notices, notification_people as people
    from app.performance.models import PerformanceCycle, PROJECT_STATUS_STARTED

    cycle = SimpleNamespace(id=2, cycle_ref="cycle")
    projects = {n: SimpleNamespace(id=n, cycle_ref="cycle", status=PROJECT_STATUS_STARTED) for n in (1, 2)}
    first = SimpleNamespace(employee_no="E1", display_name="成员甲", hrbps={"H1", "H2"})
    second = SimpleNamespace(employee_no="E2", display_name="成员乙", hrbps={"H1"})
    affected = {1: {11: first, 12: first}, 2: {21: first, 22: second}}
    now = datetime(2026, 12, 11, 10, tzinfo=notices.BEIJING)
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(i, "M", projects[p]) for p in projects for i in affected[p]])),
                         get=AsyncMock(side_effect=lambda model, id_: cycle if model is PerformanceCycle else projects[id_]))
    monkeypatch.setattr(people, "_can_manage", AsyncMock(return_value=True))
    monkeypatch.setattr(people, "_cycle", AsyncMock(return_value=cycle))
    monkeypatch.setattr(people, "_snapshot_person", AsyncMock(return_value=SimpleNamespace(display_name="评估人")))
    monkeypatch.setattr(people, "load_cycle_hrbp_scopes", AsyncMock())
    monkeypatch.setattr(people, "matching_hrbp_employee_nos", lambda member, _scopes: member.hrbps)
    monkeypatch.setattr(people, "_leaver_members", AsyncMock(side_effect=lambda _db, project, _reviewer, ids, _now: {i: member for i, member in affected[project.id].items() if i in ids}))
    enqueue = AsyncMock(return_value=True)
    monkeypatch.setattr(notices, "enqueue", enqueue)
    assert await people.collect_leaver_notices(db, now, enabled_since=now - timedelta(days=1)) == 2
    sends = {call.args[3]: call for call in enqueue.await_args_list}
    assert sends["H1"].args[2] == [2, "M"]
    assert "2 名下级" in sends["H1"].args[5] and sends["H1"].args[5].endswith("成员甲、成员乙")
    body = notices.body_payload(sends["H1"].args[5])
    assert body["body"].startswith("评估人已离职")
    assert [(body["body"][start:end], employee) for start, end, employee in body["card_mentions"]] == [
        ("成员甲", "E1"), ("成员乙", "E2"),
    ]
    assert "1 名下级" in sends["H2"].args[5] and "成员乙" not in sends["H2"].args[5]
    assert sends["H1"].args[6].endswith("management_role=hrbp&tab=members") and sends["H1"].kwargs["scoped_link"]
    guard = sends["H1"].kwargs["guard"]
    assert await people.leaver_group_scope(db, "H1", guard) == ({1: {"E1"}, 2: {"E1", "E2"}}, True)
    affected[2].pop(21)
    second.hrbps.clear()
    assert await people.leaver_group_scope(db, "H1", guard) == ({1: {"E1"}}, False)
    assert not await people.guard_allows(db, "H1", guard)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["only", "mixed", "same_node", "disabled", "denied", "moved", "missing_guard",
                                  "normal", "revoked_voluntary", "missing_formal"])
async def test_stage_start_dispatch_rechecks_voluntary(monkeypatch, case):
    from app.integrations.feishu import notification_service, receiver_resolver
    from app.performance import lifecycle_notifications as notices, notification_schedule as schedule

    now = datetime.now(UTC)
    start = now - timedelta(minutes=1)
    voluntary = _stage_review(2, start, "INVITE")
    if case == "same_node":
        formal = _stage_review(1, start, "INVITE")
        voluntary.node.id = formal.node.id
    else:
        formal = _scheduled_work(1, "work_summary", start, start + timedelta(hours=2))
        formal.node.name = "填写工作总结"
    items = [voluntary] if case == "only" else [formal] if case == "normal" else [formal, voluntary]
    guard = schedule._guard("stage_start", items)
    voluntary.task.source_type = "VOLUNTARY"
    if case == "moved":
        guard["windows"]["1"][0] -= 60
    row = SimpleNamespace(kind="stage_start", recipient="employee", event_key="old-key", status="dispatching",
                          expires_at=start + schedule.GRACE, payload={"title": "绩效环节已启动", "body": "原始正文",
                          "path": "/performance/workbench?cycle_id=2", "guard": {} if case == "missing_guard" else guard})
    live = [formal] if case in {"revoked_voluntary", "missing_formal"} else items
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=live))
    monkeypatch.setattr(schedule, "_handlers", AsyncMock(return_value={1: set() if case == "denied" else {"employee"}, 2: {"employee"}}))
    setting = SimpleNamespace(feishu_push_enabled=True, stage_start_notification_enabled=case != "disabled")
    log = SimpleNamespace(result_snapshot=[{"message_id": "simulated"}])
    revoked = SimpleNamespace(all=lambda: [2] if case == "revoked_voluntary" else [])
    db = SimpleNamespace(scalar=AsyncMock(return_value=row), scalars=AsyncMock(return_value=revoked), flush=AsyncMock(),
                         get=AsyncMock(side_effect=lambda model, *_, **__: setting if model is PerformanceNotificationSetting else log))
    monkeypatch.setattr(notices, "performance_notice_url", lambda path: "https://example.invalid" + path)
    monkeypatch.setattr(receiver_resolver, "performance_notification_config", AsyncMock(return_value=object()))
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value="normal"))
    send = AsyncMock(return_value=SimpleNamespace(log_id=3, errors=[]))
    monkeypatch.setattr(notification_service, "send_notification", send)
    count, _ = await notices.dispatch_notifications(db, [1], 7)
    if case in {"mixed", "same_node", "normal", "revoked_voluntary"}:
        assert count == 1 and row.status == "sent"
        send.assert_awaited_once()
        assert send.await_args.kwargs["biz_id"] == "old-key"
        assert row.payload["guard"] == schedule._guard("stage_start", [formal])
        body = send.await_args.args[1]["body"]
        if case == "normal":
            assert body == "原始正文"
        else:
            assert formal.node.name in body and "原始正文" not in body
            assert body.count("360°反馈") == int(case == "same_node")
    else:
        assert count == 0 and row.status == "skipped"
        send.assert_not_awaited()


@pytest.mark.asyncio
async def test_member_change_digest_does_not_mention_operator_from_frozen_binding(monkeypatch):
    from app.performance import lifecycle_notifications as notices, notification_people as people

    now = datetime(2026, 12, 11, 11, tzinfo=UTC)
    event = SimpleNamespace(employee_no="E2", actor_type="PORTAL_USER", actor_ref="5",
        event_type="PROJECT_REVIEWEE_ADDED", after_state={"project_id": 1, "display_name": "新增成员"})
    project = SimpleNamespace(id=1, cycle_ref="c1", name="项目", administrator_employee_nos=["ADMIN"])
    historical_actor = SimpleNamespace(employee_no="E1", portal_user_id=5, display_name="历史操作人")
    db = SimpleNamespace(execute=AsyncMock(side_effect=[SimpleNamespace(all=lambda: [(event, project)]),
        SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [historical_actor]))]))
    enqueue = AsyncMock(return_value=True)
    monkeypatch.setattr(notices, "enqueue", enqueue)
    monkeypatch.setattr(people, "_can_manage", AsyncMock(return_value=True))
    monkeypatch.setattr(people, "confirmed_project_administrator", AsyncMock(return_value=True))
    monkeypatch.setattr(people, "_cycle", AsyncMock(return_value=SimpleNamespace(id=1)))
    assert await people.collect_daily_member_changes(db, now, enabled_since=now - timedelta(days=1)) == 1
    body = notices.body_payload(enqueue.await_args.args[5])
    assert "历史操作人新增了新增成员" in body["body"]
    start, end, employee = body["card_mentions"][0]
    assert len(body["card_mentions"]) == 1 and (body["body"][start:end], employee) == ("新增成员", "E2")


def test_schedule_dispatch_rechecks_authority_full_membership_and_deadline(monkeypatch):
    from app.performance import notification_schedule as schedule

    now = datetime(2026, 12, 11, 10, tzinfo=schedule.BEIJING)
    start = now - timedelta(days=2)
    end = now - timedelta(days=1)
    pending = _scheduled_work(1, "result_communication", start, end)
    completed = _scheduled_work(2, "result_communication", start, end, completed=True)
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=[pending, completed]))
    scope = AsyncMock(return_value={1: {"manager": "hrbp"}, 2: {"manager": "hrbp"}})
    monkeypatch.setattr(schedule, "_management", scope)
    db = MemoryNotificationDb()
    guard = schedule._guard("communication_management", [pending, completed], pending=[pending], role="hrbp")
    assert asyncio.run(schedule.validate_schedule_guard(db, "manager", guard, now))
    scope.return_value[2] = {"manager": "project_admin"}
    assert not asyncio.run(schedule.validate_schedule_guard(db, "manager", guard, now))
    scope.return_value[2] = {"manager": "hrbp"}
    moved = _scheduled_work(1, "result_communication", start, now + timedelta(days=1))
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=[moved, completed]))
    assert not asyncio.run(schedule.validate_schedule_guard(db, "manager", guard, now))


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["partial", "all_invalid", "disabled", "expired", "invalid_path"])
async def test_dispatch_aggregate_todo_uses_only_remaining_work(monkeypatch, case):
    from dataclasses import replace
    from app.integrations.feishu import notification_service, receiver_resolver
    from app.performance import lifecycle_notifications as notices, notification_schedule as schedule

    now = datetime.now(UTC)
    start, end = now - timedelta(days=2), now + timedelta(days=1)
    tasks = [_scheduled_work(i, "result_communication", start, end if i == 1 else now + timedelta(minutes=i)) for i in range(1, 7)]
    tasks[2] = _scheduled_work(3, "work_summary", start, end, project_id=7)
    tasks[2].project.name = "已移交的项目"
    tasks[5] = replace(tasks[5], end=now - timedelta(seconds=1))
    guard = schedule._guard("todo", tasks)
    row = SimpleNamespace(kind="todo", recipient="employee", event_key="daily-key", status="dispatching",
                          expires_at=now + (-schedule.GRACE if case == "expired" else schedule.GRACE),
                          payload={"title": "创梦绩效任务提醒", "body": "旧正文：已移交的项目", "guard": guard,
                                   "path": "https://example.invalid" if case == "invalid_path" else "/performance/workbench?cycle_id=2"})
    live = [tasks[0], replace(tasks[1], completed=True), tasks[2], replace(tasks[4], end=end), tasks[5]]
    work = AsyncMock(return_value=live)
    monkeypatch.setattr(schedule, "_work", work)
    monkeypatch.setattr(schedule, "_handlers", AsyncMock(return_value={i: {"employee"} for i in (2, 5, 6)} |
                        {1: set() if case == "all_invalid" else {"employee"}}))
    setting = SimpleNamespace(feishu_push_enabled=True, todo_task_notification_enabled=case != "disabled")
    log = SimpleNamespace(result_snapshot=[{"message_id": "simulated"}])
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[row, None]), flush=AsyncMock(),
                         get=AsyncMock(side_effect=lambda model, *_, **__: setting if model is PerformanceNotificationSetting else log))
    monkeypatch.setattr(notices, "performance_notice_url", lambda path: "https://example.invalid" + path)
    monkeypatch.setattr(receiver_resolver, "performance_notification_config", AsyncMock(return_value=object()))
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value="normal"))
    send = AsyncMock(return_value=SimpleNamespace(log_id=3, errors=[]))
    monkeypatch.setattr(notification_service, "send_notification", send)
    count, _ = await notices.dispatch_notifications(db, [1, 1], 7)
    if case == "partial":
        assert count == 1 and row.status == "sent"
        send.assert_awaited_once()
        body = send.await_args.args[1]["body"]
        assert body == row.payload["body"] and "还有 1 人待提交最终反馈" in body and schedule._deadline(end) in body
        assert "已移交的项目" not in body and "旧正文" not in body
        assert row.payload["guard"] == schedule._guard("todo", [tasks[0]])
        assert send.await_args.kwargs["biz_id"] == "daily-key"
    else:
        assert count == 0 and row.status == "skipped"
        send.assert_not_awaited()
    if case in {"disabled", "expired"}:
        work.assert_not_awaited()
    else:
        work.assert_awaited_once_with(db, set(range(1, 7)))


@pytest.mark.asyncio
async def test_refreshed_todo_keeps_360_totals_separate_from_pending(monkeypatch):
    from app.performance import notification_schedule as schedule
    from app.performance import projects_router as perf

    slot = datetime(2026, 12, 11, 10, tzinfo=schedule.BEIJING)
    start, end = slot - timedelta(days=2), slot + timedelta(days=1)
    review, done, hidden = [_scheduled_work(i, "evaluation", start, end, completed=i == 2) for i in (1, 2, 3)]
    for item in (review, done, hidden):
        item.node.id = 11
        item.task.source_type = "INVITE"
    review.task.created_at = slot - timedelta(days=1) + timedelta(seconds=1)
    confirm = _scheduled_work(4, "reviewer_360_confirm", start, end)
    invitation = _scheduled_work(5, "reviewer_360_invite", start, end, completed=True, person=confirm.task.target_employee_no)
    monkeypatch.setattr(perf, "_completion_node_key", lambda node: "review-360")
    monkeypatch.setattr(schedule, "_active_pending", AsyncMock(side_effect=lambda db, item: not item.completed))
    monkeypatch.setattr(schedule, "_work", AsyncMock(side_effect=[[review, done, confirm], [review, done, hidden, invitation]]))
    monkeypatch.setattr(schedule, "_handlers", AsyncMock(return_value={i: {"employee"} for i in (1, 2, 4)}))
    result = await schedule.refresh_todo(None, "employee", {"guard": schedule._guard("todo", [review, done, confirm])},
                                         slot + timedelta(minutes=1), slot + schedule.GRACE)
    assert result["guard"]["ids"] == [1, 4]
    assert "新增 1 个邀请，共收到 2 个邀请，还有 1 人待评估" in result["body"]
    assert "1 位下属的邀请关系待确认，其中 1 人已完成邀请" in result["body"]


def test_schedule_query_excludes_only_legacy_switched_starts():
    from sqlalchemy.dialects import postgresql
    from app.performance import notification_schedule as schedule

    class Db:
        async def execute(self, statement):
            compiled = statement.compile(dialect=postgresql.dialect())
            sql = str(compiled)
            assert "performance_project_member_snapshots" in sql
            assert "performance_result_reconsiderations" in sql
            assert "NOT (EXISTS (SELECT performance_audit_events.id" in sql
            assert "performance_audit_events.after_state ? %(after_state_1)s" in sql
            assert "NOT (performance_audit_events.after_state @> %(after_state_2)s::JSONB)" in sql
            assert compiled.params["after_state_1"] == "identity_switch"
            assert compiled.params["after_state_2"] == {"identity_switch": {"formal_notifications": True}}
            assert compiled.params["event_type_1"] == "PERFORMANCE_PROJECT_STARTED"
            assert "performance_node_tasks.id IN (__[POSTCOMPILE_" in sql
            assert [12] in compiled.params.values()
            assert "performance_node_tasks.answers" not in sql
            return self

        def all(self):
            return []

    assert not asyncio.run(schedule._work(Db(), {12}))


@pytest.mark.asyncio
async def test_daily_recipient_excludes_reviewee_before_aggregation_and_refresh(monkeypatch):
    from app.performance import notification_schedule as schedule

    now = datetime.now(UTC)
    work = [_scheduled_work(i, "work_summary", now - timedelta(days=1), now + timedelta(days=1), person=no)
            for i, no in enumerate(("A", "B", "C"), 1)]
    for item in work:
        item.project.settings = {}
        item.node.id = 1
    roles = [SimpleNamespace(code="performance.hrbp", function_permission_keys=["performance.frontend.progress"])]
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: roles))))
    monkeypatch.setattr(schedule, "load_cycle_hrbp_scopes", AsyncMock(return_value=[]))
    monkeypatch.setattr(schedule, "matching_hrbp_employee_nos", lambda *_: {"A", "B"})
    monkeypatch.setattr(schedule, "_active_people_by_task", AsyncMock(side_effect=lambda db, items, allowed: allowed))
    monkeypatch.setattr(schedule, "_work", AsyncMock(return_value=work))
    guard = schedule._guard("progress_daily", work, role="hrbp")
    for recipient, expected in [("A", [2, 3]), ("B", [1, 3])]:
        payload = await schedule.refresh_progress_daily(db, recipient, {"guard": guard}, now)
        assert payload["guard"]["ids"] == expected
        assert "待完成：2 人" in payload["body"]


@pytest.mark.asyncio
async def test_schedule_only_preserves_personal_tasks_for_reviewee(monkeypatch):
    from app.performance import notification_schedule as schedule

    now = datetime.now(UTC)
    work = [_scheduled_work(i, kind, now, now, person="employee")
            for i, kind in enumerate(("work_summary", "reviewer_360_invite", "calibration", "evaluation"), 1)]
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))))
    monkeypatch.setattr(schedule, "_active_people_by_task", AsyncMock(side_effect=lambda db, items, allowed: allowed))
    assert await schedule._handlers(db, work) == {1: {"employee"}, 2: {"employee"}, 3: set(), 4: set()}


def test_schedule_writable_handlers_exclude_transferred_original_readonly_and_departed():
    from app.performance import notification_schedule as schedule

    now = datetime(2026, 12, 11, 10, tzinfo=schedule.BEIJING)
    item = _scheduled_work(12, "evaluation", now, now + timedelta(days=1))

    def grant(person, kind, *, read_only=False, project_id=1):
        return SimpleNamespace(task_id=12, project_id=project_id, cycle_ref="cycle", status="ACTIVE",
                               recipient_employee_no=person, authorization_type=kind, read_only=read_only)

    authorizations = [grant("replacement", "TRANSFER"), grant("reader", "AUTHORIZE", read_only=True),
                      grant("departed", "AUTHORIZE"), grant("unrelated", "AUTHORIZE", project_id=999)]

    class Db:
        async def execute(self, _statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: authorizations), all=lambda: [
                (1, "employee", "在职", None), (1, "replacement", "在职", None), (1, "reader", "在职", None),
                (1, "departed", "在职", "离职"), (1, "unrelated", "在职", None),
            ])

    assert asyncio.run(schedule._handlers(Db(), [item])) == {12: {"replacement"}}
    assert asyncio.run(schedule._handlers(Db(), [item], recipient="reader")) == {12: set()}


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,allowed,snapshot,expected", [
    ("normal", False, [], ("skipped", "NO_LONGER_AUTHORIZED_OR_INVALID_PATH", 0)),
    ("normal", True, [{"status": "success", "message_id": "message"}], ("sent", "DELIVERED", 1)),
    ("normal", True, [{"status": "failed"}], ("unknown", "DELIVERY_UNCONFIRMED", 0)),
    ("normal", True, [{"status": "resolve_error"}], ("pending", "RECIPIENT_UNMAPPED", 0)),
    ("test_receiver", True, [{"status": "success", "message_id": "message"}], ("sent", "TEST_RECEIVER", 0)),
    ("blocked", True, [{"status": "success", "message_id": None}], ("skipped", "NOTIFICATION_PREVIEW_ONLY", 0)),
])
@pytest.mark.parametrize("stored_button,button_label", [
    (None, "前往创梦绩效"), ("前往飞书绩效", "前往创梦绩效"), ("前往查看", "前往查看"),
])
async def test_lifecycle_dispatch_requires_authority_and_real_delivery(monkeypatch, mode, allowed, snapshot, expected, stored_button, button_label):
    from app.integrations.feishu import notification_service, receiver_resolver
    from app.performance import lifecycle_notifications as notices

    row = SimpleNamespace(expires_at=datetime.now(UTC) + timedelta(hours=1), kind="notice", recipient="E1",
                          event_key="event", payload={"title": "标题", "body": "消息", "path": "/performance/review?node=result",
                          "button_text": stored_button}, status="dispatching", claim_run_id=1, claimed_at=datetime.now(UTC))
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[row, None]), flush=AsyncMock(),
                         get=AsyncMock(side_effect=lambda model, *_args, **_kw: None if model is PerformanceNotificationSetting
                                       else SimpleNamespace(result_snapshot=snapshot)))
    send = AsyncMock(return_value=SimpleNamespace(log_id=10, errors=[]))
    configure = AsyncMock(return_value=object())
    monkeypatch.setattr(notices, "_allowed", AsyncMock(return_value=allowed))
    monkeypatch.setattr(notices, "performance_notice_url", lambda path: "https://example.invalid" + path)
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value=mode))
    monkeypatch.setattr(notification_service, "send_notification", send)
    monkeypatch.setattr(receiver_resolver, "performance_notification_config", configure)

    delivered, _ = await notices.dispatch_notifications(db, [3, 3], 1)
    assert (row.status, row.outcome, delivered) == expected
    assert send.await_count == int(allowed)
    if allowed:
        assert send.await_args.kwargs["is_test"] == (mode == "test_receiver")
        assert configure.await_args.kwargs["card_button"].text == button_label
        assert configure.await_args.kwargs["card_button"].url.endswith("/performance/review?node=result")


@pytest.mark.asyncio
async def test_lifecycle_claim_locks_only_due_delivery_rows():
    from sqlalchemy.dialects import postgresql
    from app.performance.lifecycle_notifications import claim_notifications

    now = datetime.now(UTC)
    row = SimpleNamespace(id=3, status="pending")
    db = SimpleNamespace(execute=AsyncMock(), flush=AsyncMock(), scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [row])))
    assert await claim_notifications(db, 42, now, batch_size=5) == [3]
    statement = db.scalars.await_args.args[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    sql = str(statement)
    assert "FOR UPDATE SKIP LOCKED" in sql and "LIMIT 5" in sql
    assert "calibration_merge_source" in sql and "late_360_feedback_source" in sql
    assert (row.status, row.claim_run_id, row.claimed_at) == ("dispatching", 42, now)
    db.flush.assert_awaited_once()


def test_lifecycle_path_cannot_escape_performance():
    from app.performance.lifecycle_notifications import internal_path

    assert internal_path("/performance/review?node=%E8%AF%84%E4%BC%B0")
    for path in ("https://example.invalid/performance", "//example.invalid/performance", "/performance/../admin",
                 "/performance/%2e%2e/admin", "/performance\\admin", "/performance/review?node=%0a"):
        assert not internal_path(path)
