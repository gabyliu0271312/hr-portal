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
        SimpleNamespace(id=2, name="年度周期", start_at=start - timedelta(days=30), end_at=end + timedelta(days=30)),
        SimpleNamespace(employee_no=person or f"member-{task_id}", display_name=f"Member {task_id}"), SimpleNamespace(source_snapshot_id=1),
        start, end, completed,
    )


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
    assert by_kind["stage_start"][2] == "/performance/workbench?cycle_id=2"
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
    assert await notices.communication_notice_tasks(db, object(), 2, event, None, 1, 50) == {"items": [], "total": 0}
    actor.return_value.actor_ref = "E2"
    with pytest.raises(HTTPException) as wrong_recipient:
        await notices.communication_notice_tasks(db, object(), 2, event, None, 1, 50)
    assert wrong_recipient.value.status_code == 404
    actor.return_value.actor_ref = "E1"
    with pytest.raises(HTTPException) as wrong_cycle:
        await notices.communication_notice_tasks(db, object(), 3, event, None, 1, 50)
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
    result = await notices.communication_notice_tasks(db, object(), 2, "event", "member", 2, 1)
    assert result["total"] == 2 and result["items"][0]["task_id"] == 5
    assert result["items"][0]["project_id"] == 2
    schedule._work.assert_awaited_once_with(db, {1, 3, 4, 5})
    handlers.assert_awaited_once_with(db, [work[0], work[2], work[3]], recipient="E1")
    db.get.return_value = SimpleNamespace(overdue_single_submission_enabled=False)
    assert await notices.communication_notice_tasks(db, object(), 2, "event", "member", 1, 50) == {"items": [], "total": 0}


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
    monkeypatch.setattr(results, "_calibration_access", AsyncMock(side_effect=[True, False]))
    scope = await notices.notice_member_scope(db, object(), 2, "event", "manager")
    assert scope == {1: {"E1"}}
    assert notices.limit_notice_members([(project, {"E1", "E2"}), (SimpleNamespace(id=2), {"E1"})], scope) == [(project, {"E1"})]
    assert notices.limit_notice_members([(project, {"E2"})], scope) == [(project, set())]
    with pytest.raises(HTTPException) as wrong_role:
        await notices.notice_member_scope(db, object(), 2, "event", "hrbp")
    assert wrong_role.value.status_code == 404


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
