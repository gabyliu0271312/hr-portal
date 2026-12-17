from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from sqlalchemy import Column, Date, MetaData, String, Table

from app.data.models import DATA_TABLES
from app.performance.cycle_service import CycleValidationError, PerformanceCycleService
from app.performance.cycles_router import CyclePatch, CyclePayload, _build_hrbp_organization_tree, _load_hrbp_options


def _payload(**overrides):
    value = {
        "name": "2026 年度考核",
        "period_year": 2026,
        "period_type": "ANNUAL",
        "start_at": datetime(2026, 1, 1, 9, 0),
        "end_at": datetime(2026, 3, 1, 18, 0),
        "lock_rule": "IMMEDIATE",
        "pre_lock_sync_mode": "MANUAL",
        "leaver_enabled": False,
        "leaver_participation_mode": "CREATE_TASK",
    }
    value.update(overrides)
    return value


@pytest.mark.asyncio
async def test_cycle_template_options_are_read_only_and_scoped(monkeypatch):
    import httpx
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from sqlalchemy import JSON, Integer, create_engine
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from app.performance import cycles_router as routes
    from app.performance.auth_context import PerformanceAccessContext
    from app.performance.models import PerformanceTemplate
    from app.performance.template_workflow_service import PerformanceTemplateWorkflowService

    engine = create_engine('sqlite://')
    table = Table(PerformanceTemplate.__tablename__, MetaData(), *(Column(
        c.name, Integer() if c.primary_key else JSON() if isinstance(c.type, JSONB) else c.type,
        primary_key=c.primary_key) for c in PerformanceTemplate.__table__.columns))
    table.create(engine)
    app = FastAPI()
    app.include_router(routes.router)
    manager = PerformanceAccessContext('PORTAL_USER', 1, '管理员', None, (), (), ('performance.cycles.manage',))
    app.dependency_overrides[routes.get_performance_access_context] = lambda: manager
    monkeypatch.setattr(PerformanceCycleService, 'get_cycle', AsyncMock(return_value=SimpleNamespace(template_ids=[2])))
    node = {'node_type': 'evaluation', 'executor_types': ['REVIEWER_360'], 'executor_role_code': None, 'node_role_code': None}
    monkeypatch.setattr(PerformanceTemplateWorkflowService, 'get_nodes', AsyncMock(return_value=([{**node, 'content': ['private']}], 0, 0)))
    path = '/performance/cycles/template-options'
    with Session(engine) as session:
        session.execute(table.insert(), [dict(id=i, name=str(i), description='', template_kind=kind, status=status)
            for i, kind, status in [(1, 'performance', 'active'), (2, 'performance', 'inactive'), (3, 'metric', 'active')]])
        app.dependency_overrides[routes.get_session] = lambda: SimpleNamespace(execute=AsyncMock(side_effect=session.execute))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as api:
            assert (await api.get(path)).json() == [{'template_id': 1, 'name': '1', 'description': '', 'status': 'active'}]
            assert {t['template_id'] for t in (await api.get(path + '?cycle_id=1')).json()} == {1, 2}
            assert (await api.get(path + '/2/workflow')).status_code == 422
            assert (await api.get(path + '/3/workflow')).status_code == 422
            assert (await api.get(path + '/2/workflow?cycle_id=1')).json() == {'nodes': [node]}
            manager = PerformanceAccessContext('PORTAL_USER', 1, '其他', None, (), (), ('performance.projects.manage',))
            assert (await api.get(path)).status_code == (await api.get(path + '/1/workflow')).status_code == 403


@pytest.mark.asyncio
async def test_aggregate_dimensions_sql_roundtrip_permission_and_version():
    import httpx
    from fastapi import FastAPI
    from sqlalchemy import JSON, Integer, create_engine, func, select
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from app.data.employee_roster_contract import ORGANIZATION_FIELDS
    from app.performance import cycles_router
    from app.performance.auth_context import PerformanceAccessContext
    from app.performance.models import PerformanceAuditEvent, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceCycle

    engine = create_engine("sqlite://")
    metadata = MetaData()
    def clone(model, fields=None):
        return Table(model.__tablename__, metadata, *(Column(
            c.name, Integer() if c.primary_key else JSON() if isinstance(c.type, JSONB) else c.type,
            primary_key=c.primary_key,
            server_default=func.now() if c.name == "event_at" else None,
        ) for c in model.__table__.columns if fields is None or c.name in fields))

    cycles = clone(PerformanceCycle)
    snapshots = clone(PerformanceAuthorizationSnapshot, {"id", "cycle_ref"})
    people = clone(PerformanceAuthorizationSnapshotPerson, {"id", "snapshot_id", "job_family", "position_level", *ORGANIZATION_FIELDS})
    audits = clone(PerformanceAuditEvent)
    projects = Table("performance_projects", metadata, Column("id", Integer, primary_key=True), Column("cycle_ref", String), Column("status", String))
    metadata.create_all(engine)
    legacy_row = {"names": {"zh-CN": "一档"}, "lower": {"amount": 0, "unit": "month"}, "upper": None}
    legacy_settings = {"hire_date": {"enabled": True, "revision": 1, "languages": ["zh-CN"], "cards": [{"id": "legacy", "names": {"zh-CN": "司龄"}, "rows": [legacy_row]}]}}
    with engine.begin() as conn:
        conn.execute(cycles.insert(), [{"id": 1, "cycle_ref": "cycle:1", "aggregate_dimension_settings": {}, "status": "LOCKED"}, {"id": 2, "cycle_ref": "cycle:2", "aggregate_dimension_settings": legacy_settings, "status": "LOCKED"}])
        conn.execute(snapshots.insert(), [{"id": 1, "cycle_ref": "cycle:1"}, {"id": 2, "cycle_ref": "cycle:2"}])
        conn.execute(people.insert(), [{"id": 1, "snapshot_id": 1, "job_family": "工程", "position_level": "P3", ORGANIZATION_FIELDS[0]: "研发"}, {"id": 2, "snapshot_id": 2, "job_family": "其他周期", "position_level": "P4", ORGANIZATION_FIELDS[0]: "运营"}])
        conn.execute(projects.insert(), {"id": 1, "cycle_ref": "cycle:1", "status": "STARTED"})

    class TestSession(Session):
        async def scalar(self, *args, **kwargs):
            return super().scalar(*args, **kwargs)

        async def execute(self, *args, **kwargs):
            return super().execute(*args, **kwargs)

        async def commit(self):
            super().commit()

    async def session():
        with TestSession(engine) as db:
            yield db

    app = FastAPI()
    app.include_router(cycles_router.router)
    app.dependency_overrides[cycles_router.get_session] = session
    permissions = ("performance.projects.manage",)
    app.dependency_overrides[cycles_router.get_performance_access_context] = lambda: PerformanceAccessContext(
        subject_type="PORTAL_USER", subject_id=1, display_name="测试", account_type=None,
        portal_entry_permissions=("performance.admin",), role_grants=(), permission_codes=permissions,
    )
    url = "/performance/cycles/1/aggregate-dimensions"
    payload = {
        "enabled": True, "revision": 0, "languages": ["zh-CN"], "cards": [{
            "id": "group-1", "names": {"zh-CN": "技术"}, "rows": [{"names": {"zh-CN": "开发"}, "values": ["工程"]}],
        }],
    }
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(url)).status_code == 403
        assert (await client.put(f"{url}/job_family", json=payload)).status_code == 403
        permissions = ("performance.cycles.manage",)
        assert (await client.get(url.replace("/1/", "/3/"))).status_code == 404
        loaded = (await client.get(url)).json()
        assert [item["kind"] for item in loaded["settings"]] == ["job_family", "department", "hire_date", "position_level"]
        assert all(item["revision"] == 0 and not item["enabled"] for item in loaded["settings"])
        assert loaded["options"]["job_family"] == [{"value": "工程", "label": "工程"}]
        assert loaded["options"]["department"][0]["value"] == "研发"
        value = payload["cards"][0]["rows"][0]
        value["values"] = ["其他周期"]
        assert (await client.put(f"{url}/job_family", json=payload)).status_code == 422
        value["values"] = ["工程"]
        response = await client.put(f"{url}/job_family", json=payload)
        assert response.status_code == 200, response.text
        saved = response.json()
        assert saved["revision"] == 1 and saved["cards"] == payload["cards"]
        assert (await client.get(url)).json()["settings"][0] == saved
        assert (await client.put(f"{url}/job_family", json=payload)).status_code == 409
        other_settings = (await client.get(url.replace("/1/", "/2/"))).json()["settings"]
        assert not other_settings[0]["enabled"]
        assert other_settings[2]["cards"][0]["rows"][0] == {**legacy_row, "lower_inclusive": True, "upper_inclusive": False}
        payload.update(enabled=False, revision=1, cards=[])
        disabled = (await client.put(f"{url}/job_family", json=payload)).json()
        assert disabled["revision"] == 2 and not disabled["enabled"] and disabled["cards"] == saved["cards"]
        tenure = {"enabled": True, "revision": 0, "languages": ["zh-CN"], "cards": [
            {"id": "tenure-default", "names": {"zh-CN": "司龄"}, "rows": [{
                "names": {"zh-CN": "1 个月内"}, "lower": {"amount": 0, "unit": "month"}, "upper": {"amount": 1, "unit": "month"},
            }]},
            {"id": "custom", "names": {"zh-CN": "自定义司龄"}, "rows": [{
                "names": {"zh-CN": "全年"}, "lower": {"amount": 0, "unit": "month"}, "upper": {"amount": 1, "unit": "year"},
            }]},
        ]}
        tenure_url = f"{url}/hire_date"
        response = await client.put(tenure_url, json=tenure)
        assert response.status_code == 200, response.text
        for card in response.json()["cards"]:
            assert card["rows"][0]["lower_inclusive"] is True
            assert card["rows"][0]["upper_inclusive"] is False
        tenure["cards"] = response.json()["cards"]
        tenure["revision"] = 1
        tenure["cards"][0]["rows"][0].update(names={"zh-CN": "2 个月内"}, upper={"amount": 2, "unit": "month"}, lower_inclusive=False)
        tenure["cards"][1]["rows"][0]["upper_inclusive"] = True
        response = await client.put(tenure_url, json=tenure)
        assert response.status_code == 200, response.text
        assert (await client.get(url)).json()["settings"][2]["cards"] == tenure["cards"]
        tenure["revision"] = 2
        assert (await client.put(tenure_url, json={**tenure, "cards": []})).status_code == 422
        tenure["cards"].pop(0)
        response = await client.put(tenure_url, json=tenure)
        assert response.status_code == 200, response.text
        tenure_saved = response.json()
        assert tenure_saved["revision"] == 3 and tenure_saved["cards"] == tenure["cards"]
        assert (await client.get(url)).json()["settings"][2] == tenure_saved
    with engine.connect() as conn:
        record = conn.execute(select(cycles.c.aggregate_dimension_settings).where(cycles.c.id == 1)).scalar_one()
        assert record == {item["kind"]: {key: value for key, value in item.items() if key != "kind"} for item in (disabled, tenure_saved)}
        assert conn.execute(select(cycles.c.aggregate_dimension_settings).where(cycles.c.id == 2)).scalar_one() == legacy_settings
        events = conn.execute(select(audits.c.before_state, audits.c.after_state).order_by(audits.c.id)).all()
        assert [(after["kind"], before["revision"], after["revision"]) for before, after in events] == [
            ("job_family", 0, 1), ("job_family", 1, 2), ("hire_date", 0, 1), ("hire_date", 1, 2), ("hire_date", 2, 3),
        ]
        assert conn.execute(select(projects.c.status)).scalar_one() == "STARTED"
    engine.dispose()


def test_aggregate_tenure_validates_range_type_and_overlap():
    from app.performance.cycle_aggregate_dimensions import DimensionSettings, DimensionUpdate, _validate

    base = {"enabled": True, "revision": 0, "languages": ["zh-CN"], "cards": [{"id": "tenure-default", "names": {"zh-CN": "司龄"}, "rows": [
        {"names": {"zh-CN": "一组"}, "lower": {"amount": 0, "unit": "month"}, "upper": {"amount": 1, "unit": "year"}},
        {"names": {"zh-CN": "二组"}, "lower": {"amount": 6, "unit": "month"}, "upper": None},
    ]}]}
    previous = DimensionSettings(kind="hire_date", revision=0, enabled=False, languages=["zh-CN"], cards=[])
    with pytest.raises(HTTPException, match="不能重叠"):
        _validate("hire_date", DimensionUpdate(**base), previous, set())
    base["cards"][0]["rows"][1]["lower"]["amount"] = 12
    _validate("hire_date", DimensionUpdate(**base), previous, set())
    base["cards"][0]["rows"][0]["upper_inclusive"] = True
    with pytest.raises(HTTPException, match="不能重叠"):
        _validate("hire_date", DimensionUpdate(**base), previous, set())
    base["cards"][0]["rows"][1]["lower_inclusive"] = False
    _validate("hire_date", DimensionUpdate(**base), previous, set())
    base["cards"][0]["rows"][0]["upper"]["amount"] = 0
    with pytest.raises(HTTPException, match="上限必须大于下限"):
        _validate("hire_date", DimensionUpdate(**base), previous, set())


def _manager_stage_node(template_id, node_id, level="DIRECT_MANAGER", **fields):
    from app.performance.cycle_stage_service import _node_option

    template = SimpleNamespace(id=template_id, name=f"模板 {template_id}")
    return _node_option(template, {"node_id": node_id, "name": "评估", "node_type": "evaluation",
        "executor_role_code": "assessment.line_manager", "executor_types": [level], **fields})


def test_cycle_stage_auto_group_uses_business_identity_and_keeps_repeated_nodes_separate():
    from app.performance.cycle_stage_service import auto_group_stages, validate_stages

    nodes = [_manager_stage_node(1, "first-a"), _manager_stage_node(1, "second-a"),
        _manager_stage_node(2, "first-b", name="别名"), _manager_stage_node(2, "second-b"),
        _manager_stage_node(2, "upper", "LEVEL_2_MANAGER"), _manager_stage_node(2, "final", include_final_result=True)]
    stages = [stage.model_dump() for stage in auto_group_stages(nodes)]
    assert [[member["node_id"] for member in stage["members"]] for stage in stages] == [
        ["first-a", "first-b"], ["second-a", "second-b"], ["upper"], ["final"],
    ]
    assert [stage["id"] for stage in stages] == [stage.id for stage in auto_group_stages(nodes)]
    validate_stages(stages, nodes)
    stages[0]["members"][1], stages[2]["members"][0] = stages[2]["members"][0], stages[0]["members"][1]
    with pytest.raises(HTTPException) as incompatible:
        validate_stages(stages, nodes)
    assert incompatible.value.status_code == 422
    assert incompatible.value.detail["code"] == "CYCLE_STAGES_INVALID"


@pytest.mark.asyncio
async def test_cycle_stages_save_read_conflict_and_protect_started_cycles(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import cycle_service
    from app.performance.cycle_stage_service import auto_group_stages
    from app.performance.cycles_router import _summary

    nodes = [_manager_stage_node(1, "a"), _manager_stage_node(2, "b")]
    stages = [stage.model_dump() for stage in auto_group_stages(nodes)]
    events = []
    state = []
    db = SimpleNamespace(add=lambda row: setattr(row, "id", 11), flush=AsyncMock(), commit=AsyncMock(), refresh=AsyncMock(), scalar=AsyncMock(return_value=None))
    service = PerformanceCycleService(db)
    monkeypatch.setattr(service, "validate_templates", AsyncMock(return_value=[SimpleNamespace(id=i) for i in (1, 2)]))
    monkeypatch.setattr(service, "_sync_snapshot", AsyncMock())
    monkeypatch.setattr(service.snapshots, "lock_snapshot", AsyncMock())
    monkeypatch.setattr(cycle_service, "stage_node_options", AsyncMock(return_value=nodes))
    monkeypatch.setattr(service.audit, "append_event", events.append)
    actual = await service.create_cycle(CyclePayload(**_payload(template_ids=[1, 2], semester_stages=stages)).model_dump(), actor_type="SYSTEM_ACCOUNT", actor_id=1)
    assert (actual.semester_stages, actual.semester_stages_revision) == (stages, 1)
    db.execute = AsyncMock(side_effect=lambda stmt: SimpleNamespace(all=lambda: state) if hasattr(stmt, "selects") else SimpleNamespace(scalar_one=lambda: actual))
    changed = [{**stages[0], "name": "统一评估"}]
    await service.update_cycle(actual, {"semester_stages": changed, "semester_stages_revision": 1}, actor_type="SYSTEM_ACCOUNT", actor_id=1)
    result = _summary(actual, 0, 0, [], can_manage=True).model_dump()
    assert (result["semester_stages"], result["semester_stages_revision"]) == (changed, 2)
    assert _summary(actual, 0, 0, []).semester_stages == []
    assert events[-1].before_state["semester_stages"] == stages
    assert events[-1].after_state["semester_stages"] == changed
    assert db.execute.call_args_list[0].args[0]._for_update_arg is not None
    for state_value, revision, expected in [(None, 1, "CYCLE_STAGES_VERSION_CONFLICT"), ("STARTING", 2, "CYCLE_STAGES_LOCKED"), ("EVER_STARTED", 2, "CYCLE_STAGES_LOCKED")]:
        state[:] = [(actual.cycle_ref, state_value)] if state_value else []
        with pytest.raises(HTTPException) as denied:
            await service.update_cycle(actual, {"semester_stages": stages, "semester_stages_revision": revision}, actor_type="SYSTEM_ACCOUNT", actor_id=1)
        assert denied.value.status_code == 409
        assert denied.value.detail["code"] == expected
    await service.update_cycle(actual, {"name": "旧客户端修改其他设置"}, actor_type="SYSTEM_ACCOUNT", actor_id=1)
    assert (actual.semester_stages, actual.semester_stages_revision) == (changed, 2)
    assert db.commit.await_count == 3
    actual.semester_stages = []
    actual.semester_stages_revision = 0
    with pytest.raises(HTTPException) as denied:
        await service.update_cycle(actual, {"semester_stages": stages, "semester_stages_revision": 0}, actor_type="SYSTEM_ACCOUNT", actor_id=1)
    assert denied.value.detail["code"] == "CYCLE_STAGES_LOCKED"
    assert actual.semester_stages == []


@pytest.mark.asyncio
async def test_cycle_stage_preview_http_requires_cycle_management(monkeypatch):
    from unittest.mock import AsyncMock
    import httpx
    from fastapi import FastAPI
    from app.performance import cycles_router
    from app.performance.auth_context import PerformanceAccessContext
    from app.performance.cycle_stage_service import _node_option, auto_group_stages

    summary = _node_option(SimpleNamespace(id=1, name="模板 1"), {
        "node_id": "summary", "name": "填写总结", "node_type": "work_summary", "executor_label": "被评估人",
    })
    nodes = [_manager_stage_node(1, "a"), _manager_stage_node(2, "b"), summary]
    preview = AsyncMock(return_value={"stages": auto_group_stages(nodes), "nodes": nodes})
    monkeypatch.setattr(PerformanceCycleService, "stage_options", preview)
    permissions = ("performance.projects.manage",)
    app = FastAPI()
    app.include_router(cycles_router.router)
    app.dependency_overrides[cycles_router.get_session] = lambda: SimpleNamespace()
    app.dependency_overrides[cycles_router.get_performance_access_context] = lambda: PerformanceAccessContext(
        subject_type="PORTAL_USER", subject_id=1, display_name="测试", account_type=None,
        portal_entry_permissions=("performance.admin",), role_grants=(), permission_codes=permissions,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post("/performance/cycles/stage-options", json={"template_ids": [1, 2]})).status_code == 403
        preview.assert_not_awaited()
        permissions = ("performance.cycles.manage",)
        allowed = await client.post("/performance/cycles/stage-options", json={"template_ids": [1, 2], "cycle_id": 11})
    assert allowed.status_code == 200
    assert len(allowed.json()["stages"][0]["members"]) == 2
    assert [node["node_type"] for node in allowed.json()["nodes"]] == ["evaluation", "evaluation", "work_summary"]
    assert allowed.json()["stages"][1]["members"] == [{"template_id": 1, "node_id": "summary"}]
    preview.assert_awaited_once_with([1, 2], 11)


@pytest.mark.parametrize("mode,rule,offset,valid", [
    ("AUTO_DAILY", "SCHEDULED", 1, True),
    ("AUTO_DAILY", "SCHEDULED", 8, False),
    ("AUTO_DAILY", "SCHEDULED", -1, False),
    ("AUTO_DAILY", "SCHEDULED", None, False),
    ("MANUAL", "SCHEDULED", 1, False),
    ("AUTO_DAILY", "IMMEDIATE", 1, False),
    ("MANUAL", "SCHEDULED", None, True),
])
def test_pre_lock_adjust_until_contract(mode, rule, offset, valid):
    now = datetime.now(timezone.utc)
    values = _payload(lock_rule=rule, pre_lock_sync_mode=mode, lock_at=now + timedelta(hours=7),
                      pre_lock_adjust_until=now + timedelta(hours=offset) if offset is not None else None)
    if valid:
        parsed = CyclePayload(**values)
        PerformanceCycleService._validate_payload(PerformanceCycleService._normalize_payload(parsed.model_dump()))
    else:
        with pytest.raises(ValidationError):
            CyclePayload(**values)
        with pytest.raises(CycleValidationError):
            PerformanceCycleService._validate_payload(PerformanceCycleService._normalize_payload(values))
    with pytest.raises(ValidationError):
        CyclePayload(**{**_payload(), "lock_policy_version": 2})
    with pytest.raises(ValidationError):
        CyclePatch(pre_lock_adjust_until=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,version,expired,due", [
    ("MANUAL", 2, False, False), ("AUTO_DAILY", 1, False, False),
    ("AUTO_DAILY", 2, False, False), ("AUTO_DAILY", 2, True, False),
    ("AUTO_DAILY", 2, True, True),
])
async def test_lifecycle_adjustment_window_and_daily_idempotence(monkeypatch, mode, version, expired, due):
    from unittest.mock import AsyncMock
    from app.performance import cycle_service, member_service
    from zoneinfo import ZoneInfo
    now = datetime(2026, 11, 20, 16, 1, tzinfo=timezone.utc)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None): return now.astimezone(tz)
    monkeypatch.setattr(cycle_service, "datetime", Clock)
    cycle = SimpleNamespace(cycle_ref="window", status="DRAFT", lock_rule="SCHEDULED", pre_lock_sync_mode=mode,
                            lock_policy_version=version, lock_at=now + timedelta(hours=-1 if due else 10),
                            pre_lock_adjust_until=now + timedelta(hours=-2 if expired else 2),
                            pre_lock_adjusted_on=None, member_info_frozen_at=None)
    snapshot = SimpleNamespace(last_synced_at=now - timedelta(minutes=2))
    class Db(_DueLockDb):
        async def execute(self, statement):
            if "performance_authorization_snapshots" in str(statement): return _SnapshotResult(snapshot)
            if len(statement.column_descriptions) and statement.column_descriptions[0]["name"] == "cycle_ref": return _RefsResult([cycle.cycle_ref])
            return _SnapshotResult(cycle)
    db = Db(cycle)
    service = PerformanceCycleService(db)
    sync = AsyncMock()
    adjust = AsyncMock()
    freeze = AsyncMock()
    monkeypatch.setattr(service, "_sync_snapshot", sync)
    monkeypatch.setattr(service, "_prune_excluded_leavers", AsyncMock())
    monkeypatch.setattr(service.snapshots, "lock_snapshot", AsyncMock())
    monkeypatch.setattr(member_service, "adjust_cycle_members", adjust)
    monkeypatch.setattr(member_service, "freeze_cycle_members", freeze)
    await service.process_due_locks()
    assert sync.await_count == 1  # 北京时间已跨自然日，UTC仍同日
    assert adjust.await_count == int(mode == "AUTO_DAILY" and version == 2 and not expired and not due)
    assert freeze.await_count == int(version == 2 and (due or mode == "AUTO_DAILY" and expired))
    snapshot.last_synced_at = now
    if not due:
        await service.process_due_locks()
        assert sync.await_count == 1
        assert adjust.await_count <= 1
        assert freeze.await_count <= 1


def test_project_manager_import_payload_rejects_missing_identifiers_and_unknown_fields():
    from app.performance.cycles_router import ProjectManagerImportIn

    with pytest.raises(ValidationError):
        ProjectManagerImportIn(reason="导入", people=[{"target_employee_no": "E1"}])
    with pytest.raises(ValidationError):
        ProjectManagerImportIn(reason="导入", people=[{"target_employee_no": "E1", "manager_employee_no": "M1", "unknown": True}])
    with pytest.raises(ValidationError):
        ProjectManagerImportIn(reason="", people=[{"target_employee_no": "E1", "manager_employee_no": "M1"}])


def test_cycle_payload_normalizes_annual_period_type_for_compatibility():
    payload = CyclePayload(**_payload(period_type="ANNUAL"))

    assert payload.period_type == "YEAR"


def test_cycle_payload_rejects_unknown_period_type():
    with pytest.raises(ValidationError):
        CyclePayload(**_payload(period_type="WEEK"))


def test_cycle_patch_rejects_unknown_period_type():
    with pytest.raises(ValidationError):
        CyclePatch(period_type="WEEK")


@pytest.mark.asyncio
async def test_cycle_overdue_patch_is_audited_and_applies_to_locked_cycle_with_started_project(monkeypatch):
    from app.performance import cycle_service
    from app.performance.models import PerformanceOtherSetting

    cycle = SimpleNamespace(
        id=1, cycle_ref="cycle:1", name="本周期", language="zh-CN", period_year=2026,
        period_type="YEAR", period_subtype=None, template_id=None,
        start_at=datetime(2026, 1, 1, tzinfo=timezone.utc), end_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
        lock_rule="IMMEDIATE", lock_at=None, pre_lock_sync_mode="MANUAL", leaver_enabled=False,
        leaver_start_date=None, leaver_end_date=None, leaver_participation_mode="CREATE_TASK",
        overdue_submission_enabled=True, overdue_submission_scope="EVALUATION", status="LOCKED",
        projects=[SimpleNamespace(status="STARTED")],
    )

    class Db:
        def __init__(self):
            self.committed = False

        async def execute(self, _statement):
            return SimpleNamespace(scalar_one=lambda: cycle)

        async def get(self, model, _key):
            if model is PerformanceOtherSetting:
                return SimpleNamespace(overdue_single_submission_enabled=True, cycle_overdue_submission_override_enabled=True)

        async def commit(self):
            self.committed = True

        async def refresh(self, _value):
            pass

    events = []
    monkeypatch.setattr(cycle_service.PerformanceAuditService, "append_event", lambda _self, event: events.append(event))
    db = Db()
    result = await PerformanceCycleService(db).update_cycle(cycle, {"overdue_submission_enabled": False, "overdue_submission_scope": "ALL"}, actor_type="SYSTEM_ACCOUNT", actor_id=1)
    assert result.overdue_submission_enabled is False
    assert result.overdue_submission_scope == "ALL"
    assert db.committed
    assert events[-1].before_state["overdue_submission_enabled"] is True
    assert events[-1].after_state["overdue_submission_scope"] == "ALL"


@pytest.mark.asyncio
async def test_cycle_overdue_patch_requires_global_switches():
    from app.performance.models import PerformanceOtherSetting

    cycle = SimpleNamespace(id=1, overdue_submission_enabled=True, overdue_submission_scope="EVALUATION")

    class Db:
        async def execute(self, _statement):
            return SimpleNamespace(scalar_one=lambda: cycle)

        async def get(self, model, _key):
            if model is PerformanceOtherSetting:
                return SimpleNamespace(overdue_single_submission_enabled=True, cycle_overdue_submission_override_enabled=False)

    with pytest.raises(CycleValidationError, match="未开启按周期"):
        await PerformanceCycleService(Db()).update_cycle(cycle, {"overdue_submission_enabled": False}, actor_type="SYSTEM_ACCOUNT", actor_id=1)


def test_cycle_payload_validates_overdue_configuration():
    payload = CyclePayload(**_payload())
    assert payload.allow_delete_360 is False
    assert CyclePayload(**_payload(allow_delete_360=True)).allow_delete_360 is True
    assert CyclePatch(allow_delete_360=True).model_dump(exclude_unset=True) == {"allow_delete_360": True}
    assert payload.overdue_submission_enabled is True
    assert payload.overdue_submission_scope == "EVALUATION"
    assert CyclePatch(overdue_submission_enabled=False, overdue_submission_scope="ALL").model_dump(exclude_unset=True) == {
        "overdue_submission_enabled": False, "overdue_submission_scope": "ALL",
    }
    with pytest.raises(ValidationError):
        CyclePatch(overdue_submission_scope="INVALID")
    with pytest.raises(ValidationError):
        CyclePayload(**_payload(overdue_submission_enabled="not-a-boolean"))


@pytest.mark.asyncio
async def test_cycle_360_delete_policy_roundtrip_audit_and_omitted_patch(monkeypatch):
    from app.performance import cycle_service

    cycle = SimpleNamespace(
        id=1, cycle_ref="cycle:1", name="本周期", language="zh-CN", period_year=2026,
        period_type="YEAR", period_subtype=None, template_id=None,
        start_at=datetime(2026, 1, 1, tzinfo=timezone.utc), end_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
        lock_rule="IMMEDIATE", lock_at=None, pre_lock_sync_mode="MANUAL", leaver_enabled=False,
        leaver_start_date=None, leaver_end_date=None, leaver_participation_mode="CREATE_TASK",
        allow_delete_360=False, overdue_submission_enabled=True, overdue_submission_scope="EVALUATION", status="LOCKED",
    )
    class Db:
        async def execute(self, statement):
            return SimpleNamespace(scalar_one=lambda: cycle)
        async def commit(self): pass
        async def refresh(self, value): pass

    events = []
    monkeypatch.setattr(cycle_service.PerformanceAuditService, "append_event", lambda self, event: events.append(event))
    service = PerformanceCycleService(Db())
    await service.update_cycle(cycle, CyclePatch(allow_delete_360=True).model_dump(exclude_unset=True), actor_type="SYSTEM_ACCOUNT", actor_id=1)
    assert service.serialize(cycle)["allow_delete_360"] is True
    assert events[-1].before_state["allow_delete_360"] is False
    assert events[-1].after_state["allow_delete_360"] is True
    await service.update_cycle(cycle, {"name": "更新名称"}, actor_type="SYSTEM_ACCOUNT", actor_id=1)
    assert cycle.allow_delete_360 is True
    await service.update_cycle(cycle, {"allow_delete_360": False}, actor_type="SYSTEM_ACCOUNT", actor_id=1)
    assert service.serialize(cycle)["allow_delete_360"] is False


def test_cycle_360_configs_strict_validation_and_defaults():
    from app.performance.reviewer_360_policy_service import Anonymous360Config, InvitationOutOfRangeTipsConfig
    assert CyclePayload(**_payload()).anonymous_360_config.model_dump() == Anonymous360Config().model_dump()
    assert CyclePatch(name="新名称").model_dump(exclude_unset=True) == {"name": "新名称"}
    for config in ({"enable": "true"}, {"enable": 1}, {"enable": True}, {"anonymous_low_limit": True}, {"anonymous_low_limit": "3"}, {"anonymous_low_limit": -1}, {"anonymous_low_limit": 100}, {"anonymous_object": "admin"}, {"extra": 1}, {"reviewer_tag_visibility_mode": "visible"}):
        with pytest.raises(ValidationError):
            CyclePatch(anonymous_360_config=config)
    for config in ({"range_count": True}, {"range_count": "3"}, {"range_count": 100}, {"range_count": -1}, {"enable": 1}, {"tips": {"zh-CN": 1}}, {"tips": {"xx": "x"}}, {"unknown": 1}, {"enable": True, "tips": {"zh-CN": "  "}}, {"tips": {"zh-CN": "x" * 5001}}):
        with pytest.raises(ValidationError):
            CyclePatch(invitation_out_of_range_tips_config=config)
    for field in ("anonymous_360_config", "invitation_out_of_range_tips_config"):
        with pytest.raises(ValidationError):
            CyclePatch(**{field: None})
    config = InvitationOutOfRangeTipsConfig(tips={"zh-CN": " " + "字" * 5000 + " "})
    assert len(config.tips["zh-CN"]) == 5000
    assert CyclePatch(invitation_out_of_range_tips_config={"enable": True, "tips": {"zh-CN": " 提示 ", "en-US": " draft "}}).invitation_out_of_range_tips_config.tips == {"zh-CN": "提示", "en-US": "draft"}
    assert Anonymous360Config(enable=True, anonymous_object="all", anonymous_low_limit=0).enable


@pytest.mark.asyncio
async def test_cycle_360_config_roundtrip_omission_and_snapshot_freeze(monkeypatch):
    from app.performance import cycle_service
    from app.performance.reviewer_360_policy_service import Anonymous360Config, InvitationOutOfRangeTipsConfig, anonymous_360_snapshot
    cycle = SimpleNamespace(**PerformanceCycleService._normalize_payload(_payload()), id=1, cycle_ref="cycle:test", language="zh-CN", status="LOCKED", lock_at=None, leaver_start_date=None, leaver_end_date=None,
        anonymous_360_config=Anonymous360Config().model_dump(), invitation_out_of_range_tips_config=InvitationOutOfRangeTipsConfig().model_dump())
    class Db:
        async def execute(self, statement): return SimpleNamespace(scalar_one=lambda: cycle)
        async def commit(self): pass
        async def refresh(self, value): pass
    events = []
    monkeypatch.setattr(cycle_service.PerformanceAuditService, "append_event", lambda self, event: events.append(event))
    service = PerformanceCycleService(Db())
    config = {"enable": True, "anonymous_object": "all", "anonymous_low_limit": 3, "reviewer_tag_visibility_mode": "notVisible"}
    tips = {"enable": True, "range_count": 2, "tips": {"zh-CN": "  提示  "}}
    await service.update_cycle(cycle, {"anonymous_360_config": config, "invitation_out_of_range_tips_config": tips}, actor_type="PORTAL_USER", actor_id=1)
    assert service.serialize(cycle)["anonymous_360_config"] == config
    assert service.serialize(cycle)["invitation_out_of_range_tips_config"]["tips"]["zh-CN"] == "提示"
    assert events[-1].before_state["anonymous_360_config"]["enable"] is False
    frozen = anonymous_360_snapshot(cycle)
    await service.update_cycle(cycle, {"name": "重命名"}, actor_type="PORTAL_USER", actor_id=1)
    assert cycle.anonymous_360_config == config
    await service.update_cycle(cycle, {"anonymous_360_config": {"enable": False}}, actor_type="PORTAL_USER", actor_id=1)
    assert frozen == {"version": 1, "config": config}
    assert frozen["config"] is not cycle.anonymous_360_config


def _privacy_task(task_id, handler, source="SELF", **overrides):
    values = dict(id=task_id, handler_ref=handler, status="completed", submitted_at=datetime.now(timezone.utc), revoked_at=None, source_type=source)
    values.update(overrides)
    return SimpleNamespace(**values)


def test_360_anonymous_low_limit_voluntary_scope_and_description_groups():
    from app.performance.reviewer_360_policy_service import reviewer_360_visibility
    node = {"executor_role_code": "assessment.reviewer_360"}
    config = {"enable": True, "anonymous_object": "all", "anonymous_low_limit": 3, "reviewer_tag_visibility_mode": "visibleOverLowLimit"}
    project = SimpleNamespace(settings={"anonymous_360_snapshot": {"version": 1, "config": config}})
    people = {no: SimpleNamespace(employee_no=no, department=dept, direct_supervisor_employee_no="M1") for no, dept in (("E1", "A"), ("R1", "A"), ("R2", "A"), ("R3", "B"))}
    tasks = [_privacy_task(1, "R1"), _privacy_task(2, "R2", "VOLUNTARY")]
    result = reviewer_360_visibility(project, "E1", node, tasks, "admin", tasks, people)
    assert result["visibility"] == "anonymous"
    assert result["tasks"] == tasks[1:]
    assert result["description_allowed"][2] == {"relationship": False, "department": False, "source_label": False}
    tasks.append(_privacy_task(3, "R3"))
    result = reviewer_360_visibility(project, "E1", node, tasks, "R1", tasks, people)
    assert len(result["tasks"]) == 3
    assert result["description_allowed"][1] == {"relationship": True, "department": False, "source_label": False}
    config["reviewer_tag_visibility_mode"] = "notVisible"
    assert not any(reviewer_360_visibility(project, "E1", node, tasks, "admin", tasks, people)["description_allowed"][1].values())
    config["anonymous_object"] = "reviewee"
    assert reviewer_360_visibility(project, "E1", node, tasks, "manager", tasks, people)["visibility"] == "named"
    assert reviewer_360_visibility(project, "E1", node, tasks, "E1", tasks, people)["visibility"] == "anonymous"
    assert reviewer_360_visibility(SimpleNamespace(settings={}), "E1", node, tasks, "E1", tasks, people)["visibility"] == "named"


def test_360_anonymous_count_deduplicates_and_excludes_draft_revoked_and_converted_voluntary():
    from app.performance.reviewer_360_policy_service import reviewer_360_visibility
    config = {"enable": True, "anonymous_object": "all", "anonymous_low_limit": 3, "reviewer_tag_visibility_mode": "visibleOverLowLimit"}
    project = SimpleNamespace(settings={"anonymous_360_snapshot": {"version": 1, "config": config}})
    node = {"executor_role_code": "assessment.reviewer_360"}
    tasks = [_privacy_task(1, "R1"), _privacy_task(2, "R1"), _privacy_task(3, "R2", status="pending"), _privacy_task(4, "R3", revoked_at=datetime.now(timezone.utc)), _privacy_task(5, "R4", submitted_at=None)]
    assert reviewer_360_visibility(project, "E1", node, tasks, "admin", tasks, {})["visibility"] == "hidden"
    tasks[0].source_type = "VOLUNTARY"
    assert reviewer_360_visibility(project, "E1", node, tasks, "admin", tasks, {})["tasks"] == tasks[:1]
    tasks[0].source_type = "SELF"
    assert reviewer_360_visibility(project, "E1", node, tasks, "admin", tasks, {})["visibility"] == "hidden"
    config["anonymous_low_limit"] = 0
    assert reviewer_360_visibility(project, "E1", node, tasks, "admin", tasks, {})["tasks"] == tasks[:2]


@pytest.mark.asyncio
async def test_360_invitation_tip_real_sql_latest_snapshot_cycle_role_and_distinct_scope():
    from sqlalchemy import JSON, create_engine, text
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from sqlalchemy.schema import CreateTable
    from app.performance.models import PerformanceCycle, PerformanceProject, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceNodeTask
    from app.performance.reviewer_360_policy_service import reviewer_360_invitation_tip
    metadata = MetaData()
    for model in (PerformanceProject, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceNodeTask):
        table = model.__table__.to_metadata(metadata)
        table.constraints = {constraint for constraint in table.constraints if constraint.__class__.__name__ != "CheckConstraint"}
        for column in table.columns:
            if isinstance(column.type, JSONB): column.type = JSON()
            if not column.primary_key: column.nullable = True
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            for table in metadata.tables.values():
                connection.execute(CreateTable(table, include_foreign_key_constraints=[]))
            projects = metadata.tables["performance_projects"]
            connection.execute(projects.insert(), [{"id": pid, "cycle_ref": cycle} for pid, cycle in ((1, "C1"), (2, "C1"), (3, "C2"))])
            snapshots = metadata.tables["performance_project_member_snapshots"]
            connection.execute(snapshots.insert(), [{"id": sid, "project_id": pid, "snapshot_version": version} for sid, pid, version in ((10, 1, 1), (11, 1, 2), (20, 2, 1), (30, 3, 1))])
            nodes = metadata.tables["performance_project_node_snapshots"]
            connection.execute(nodes.insert(), [{"id": nid, "project_id": pid, "node_type": "evaluation", "config": {"template": {"executor_role_code": role}}} for nid, pid, role in ((100, 1, "assessment.reviewer_360"), (101, 1, "assessment.line_manager"), (200, 2, "assessment.reviewer_360"), (300, 3, "assessment.reviewer_360"))])
            tasks = metadata.tables["performance_node_tasks"]
            def task(key, project=1, snapshot=11, node=100, target="E1", source="SELF", revoked=False, handler="R1", kind="evaluation"):
                return dict(id=key, project_id=project, member_snapshot_id=snapshot, node_snapshot_id=node, target_employee_no=target, handler_ref=handler, task_kind=kind, source_type=source, status="completed", revoked_at=datetime.now(timezone.utc) if revoked else None)
            connection.execute(tasks.insert(), [task(1), task(2), task(3, target="E2", source="DEFAULT"), task(4, target="OLD", snapshot=10), task(5, source="VOLUNTARY", target="VOL"), task(6, revoked=True, target="REV"), task(7, node=101, target="LINE"), task(8, project=2, snapshot=20, node=200), task(9, project=3, snapshot=30, node=300), task(10, handler="R2", target="OTHER"), task(11, kind="work_summary", target="WORK")])
            cycle = SimpleNamespace(language="zh-CN", invitation_out_of_range_tips_config={"enable": True, "range_count": 3, "tips": {"zh-CN": "提示", "en-US": "tip"}})
            with Session(bind=connection) as session:
                class Db:
                    async def scalar(self, statement):
                        assert statement.column_descriptions[0]["entity"] is PerformanceCycle
                        assert statement.compile().params["cycle_ref_1"] == "C1"
                        return cycle
                    async def execute(self, statement): return session.execute(statement)
                project = SimpleNamespace(id=1, cycle_ref="C1")
                assert await reviewer_360_invitation_tip(Db(), project, "R1") is None
                cycle.invitation_out_of_range_tips_config["range_count"] = 2
                assert await reviewer_360_invitation_tip(Db(), project, "R1") == {"count": 3, "threshold": 2, "text": "提示"}
                connection.execute(text("UPDATE performance_node_tasks SET source_type='SELF' WHERE id=5"))
                assert (await reviewer_360_invitation_tip(Db(), project, "R1"))["count"] == 4
                connection.execute(text("UPDATE performance_node_tasks SET source_type='VOLUNTARY' WHERE id=5"))
                assert (await reviewer_360_invitation_tip(Db(), project, "R1"))["count"] == 3
                cycle.invitation_out_of_range_tips_config["enable"] = False
                assert await reviewer_360_invitation_tip(Db(), project, "R1") is None
    finally:
        engine.dispose()


def test_360_description_reuses_real_relationship_and_requires_source_audit():
    from app.performance.reviewer_360_policy_service import _descriptions
    people = {no: SimpleNamespace(employee_no=no, direct_supervisor_employee_no=manager, department="研发") for no, manager in (("E1", "M1"), ("M1", "M2"), ("M2", None), ("R1", "M1"), ("R2", "M3"))}
    task = _privacy_task(1, "M2")
    assert _descriptions(task, people, "E1")["relationship"] == "隔级上级"
    assert _descriptions(task, people, "E1")["source_label"] is None
    task.handler_ref = "R1"
    assert _descriptions(task, people, "E1")["relationship"] == "相同上级同事"
    task.handler_ref = "R2"
    assert _descriptions(task, people, "E1")["relationship"] == "不同上级同事"
    event = SimpleNamespace(event_type="REVIEWER_360_INVITED", after_state={"source_type": "SELF", "assigned_by_type": "EMPLOYEE", "assigned_by_ref": "M2"})
    assert _descriptions(task, people, "E1", event)["source_label"] == "上级邀请"
    task.source_type = "VOLUNTARY"
    assert _descriptions(task, people, "E1")["source_label"] == "自愿评估"


@pytest.mark.asyncio
async def test_360_policy_queries_scope_and_rejects_foreign_source_metadata():
    from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot
    from app.performance.reviewer_360_policy_service import project_reviewer_360_visibility
    project = SimpleNamespace(id=7, cycle_ref="C1", settings={"anonymous_360_snapshot": {"version": 1, "config": {"enable": True, "anonymous_object": "all", "anonymous_low_limit": 0}}})
    node = PerformanceProjectNodeSnapshot(id=11, project_id=7, node_id="360", node_type="evaluation", config={"template": {"executor_role_code": "assessment.reviewer_360"}})
    task = _privacy_task(8, "R1")
    people = [SimpleNamespace(employee_no=no, direct_supervisor_employee_no="M1", department="研发") for no in ("E1", "R1")]
    def event(**overrides):
        after = {"project_id": 7, "node_id": "360", "task_id": 8, "member_snapshot_id": 5, "assigned_by_type": "EMPLOYEE", "assigned_by_ref": "E1"}
        after.update(overrides)
        return SimpleNamespace(subject_ref="R1", event_type="REVIEWER_360_INVITED", after_state=after)
    statements = []
    class Db:
        async def execute(self, statement):
            statements.append(statement)
            values = [task] if len(statements) == 1 else people if len(statements) == 2 else [event(project_id=99), event(task_id=99), event(member_snapshot_id=99)]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
    result = await project_reviewer_360_visibility(project, 5, "E1", node, [task], "admin", Db())
    assert result["visibility"] == "anonymous"
    assert result["description_values"][8]["source_label"] is None
    assert result["description_allowed"][8]["source_label"] is False
    params = statements[0].compile().params
    assert {"project_id_1": 7, "cycle_ref_1": "C1", "member_snapshot_id_1": 5, "node_snapshot_id_1": 11, "target_employee_no_1": "E1"}.items() <= params.items()
    sql = str(statements[0])
    assert "submitted_at IS NOT NULL" in sql and "revoked_at IS NULL" in sql
    source_sql = str(statements[1])
    assert "performance_project_member_snapshots.project_id" in source_sql and "performance_project_member_snapshots.cycle_ref" in source_sql
    project.settings = {}
    assert (await project_reviewer_360_visibility(project, 5, "E1", node, [task], "admin", object()))["visibility"] == "named"


@pytest.mark.asyncio
async def test_360_giveup_locks_cycle_project_task_and_rechecks_submitted(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import review_360_feedback_router as feedback
    from app.performance.models import PerformanceCycle, PerformanceNodeTask, PerformanceProject
    project = PerformanceProject(id=7, cycle_ref="C1", settings={})
    node = SimpleNamespace(id=11)
    task = PerformanceNodeTask(id=8, project_id=7, node_snapshot_id=11, task_kind="evaluation", handler_ref="R1", status="completed", submitted_at=datetime.now(timezone.utc), source_type="VOLUNTARY")
    monkeypatch.setattr(feedback, "_get_project", AsyncMock(return_value=project))
    monkeypatch.setattr(feedback, "_locked_snapshot", AsyncMock())
    monkeypatch.setattr(feedback, "_resolve_cycle_member_employee", AsyncMock(return_value="R1"))
    monkeypatch.setattr(feedback, "_project_nodes", AsyncMock(return_value=[node]))
    monkeypatch.setattr(feedback, "_evaluation_node", AsyncMock(return_value=node))
    calls = []
    class Db:
        async def scalar(self, statement):
            calls.append(statement)
            return SimpleNamespace() if statement.column_descriptions[0]["entity"] is PerformanceCycle else task
        async def refresh(self, record, **kwargs):
            calls.append((record, kwargs))
    from app.performance.auth_context import PerformanceAccessContext
    actor = PerformanceAccessContext("PORTAL_USER", 1, "R1", None, (), (), (), effective_employee_no="R1")
    task.target_employee_no = "E1"
    with pytest.raises(HTTPException) as error:
        await feedback.giveup_voluntary_evaluation(7, feedback.GiveUpPayload(task_id=8), context=actor, db=Db())
    assert error.value.status_code == 409 and error.value.detail == "TASK_ALREADY_SUBMITTED"
    assert calls[0].column_descriptions[0]["entity"] is PerformanceCycle
    assert calls[0]._for_update_arg is not None
    assert calls[1] == (project, {"with_for_update": True})
    assert calls[2]._for_update_arg is not None
    assert calls[2].get_execution_options()["populate_existing"] is True


def test_cycle_payload_rejects_end_before_start():
    with pytest.raises(ValidationError, match="晚于开始时间"):
        CyclePayload(**_payload(end_at=datetime(2026, 1, 1, 9, 0)))


def test_cycle_payload_normalizes_mixed_timezone_inputs_before_comparison():
    payload = CyclePayload(
        **_payload(
            start_at=datetime(2026, 1, 1, 9, 0),
            end_at=datetime(2026, 1, 1, 2, 0, tzinfo=timezone.utc),
        )
    )
    normalized = PerformanceCycleService._normalize_payload(payload.model_dump())
    assert normalized["start_at"] < normalized["end_at"]


def test_cycle_payload_rejects_mixed_timezone_inputs_when_end_is_not_later():
    with pytest.raises(ValidationError, match="晚于开始时间"):
        CyclePayload(
            **_payload(
                start_at=datetime(2026, 1, 1, 9, 0),
                end_at=datetime(2026, 1, 1, 1, 0, tzinfo=timezone.utc),
            )
        )


def test_cycle_payload_requires_scheduled_lock_time():
    with pytest.raises(ValidationError, match="定时锁定"):
        CyclePayload(**_payload(lock_rule="SCHEDULED"))


def test_cycle_service_accepts_historical_start_and_normalizes_local_time():
    normalized = PerformanceCycleService._normalize_payload(_payload())["start_at"]
    assert normalized.tzinfo == timezone.utc
    assert normalized.hour == 1


def test_cycle_service_requires_scheduled_lock_six_hours_ahead():
    too_soon = datetime.now(timezone.utc) + timedelta(hours=5, minutes=59)
    with pytest.raises(CycleValidationError, match="至少 6 小时"):
        PerformanceCycleService._validate_payload(_payload(lock_rule="SCHEDULED", lock_at=too_soon))


@pytest.mark.parametrize("minutes, allowed", [(359, False), (360, True), (361, True)])
def test_scheduled_lock_creation_six_hour_boundary(minutes, allowed, monkeypatch):
    from app.performance import cycle_service

    now = datetime(2026, 11, 3, 3, 0, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(cycle_service, "datetime", Clock)
    payload = _payload(lock_rule="SCHEDULED", lock_at=now + timedelta(minutes=minutes))
    if allowed:
        PerformanceCycleService._validate_payload(payload)
    else:
        with pytest.raises(CycleValidationError, match="至少 6 小时"):
            PerformanceCycleService._validate_payload(payload)


def test_cycle_service_does_not_revalidate_historical_scheduled_lock_on_edit():
    now = datetime.now(timezone.utc)
    cycle = SimpleNamespace(
        name="历史定时周期",
        start_at=now - timedelta(days=1),
        end_at=now + timedelta(days=30),
        lock_rule="SCHEDULED",
        lock_at=now - timedelta(hours=12),
        leaver_enabled=False,
        leaver_start_date=None,
        leaver_end_date=None,
    )

    PerformanceCycleService._validate_cycle(cycle)


@pytest.mark.asyncio
@pytest.mark.parametrize("cycle_status", ["DRAFT", "LOCKED"])
async def test_update_historical_scheduled_cycle_preserves_lock_and_audits(cycle_status, monkeypatch):
    from unittest.mock import AsyncMock, Mock

    now = datetime.now(timezone.utc)
    cycle = SimpleNamespace(
        **PerformanceCycleService._normalize_payload(_payload(
            start_at=now - timedelta(days=1), end_at=now + timedelta(days=30),
            lock_rule="SCHEDULED", lock_at=now - timedelta(hours=12),
        )),
        id=1, cycle_ref="cycle:historical", language="zh-CN", status=cycle_status,
        leaver_start_date=None, leaver_end_date=None,
    )
    original_lock_at = cycle.lock_at
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: cycle)), commit=AsyncMock(), refresh=AsyncMock())
    service = PerformanceCycleService(db)
    audit = Mock()
    monkeypatch.setattr(service.audit, "append_event", audit)
    monkeypatch.setattr(service, "_sync_snapshot", AsyncMock())

    await service.update_cycle(cycle, {"name": "修订历史周期", "leaver_enabled": False, "leaver_start_date": None, "leaver_end_date": None}, actor_type="PORTAL_USER", actor_id=1)

    assert cycle.name == "修订历史周期"
    assert cycle.lock_rule == "SCHEDULED"
    assert cycle.lock_at == original_lock_at
    assert cycle.status == cycle_status
    db.commit.assert_awaited_once()
    service._sync_snapshot.assert_not_awaited()
    assert audit.call_args.args[0].after_state["name"] == "修订历史周期"
    with pytest.raises(CycleValidationError, match="不支持修改锁定规则"):
        await service.update_cycle(cycle, {"lock_at": now}, actor_type="PORTAL_USER", actor_id=1)
    with pytest.raises(CycleValidationError, match="需晚于开始时间"):
        await service.update_cycle(cycle, {"end_at": cycle.start_at}, actor_type="PORTAL_USER", actor_id=1)
    assert db.commit.await_count == 1
    cycle.end_at = now + timedelta(days=30)
    with pytest.raises(CycleValidationError, match="不能修改离职人员参评范围"):
        await service.update_cycle(cycle, {"leaver_enabled": True, "leaver_start_date": now.date(), "leaver_end_date": now.date()}, actor_type="PORTAL_USER", actor_id=1)
    assert db.commit.await_count == 1


def test_cycle_payload_requires_leaver_date_range_when_enabled():
    with pytest.raises(ValidationError, match="日期范围"):
        CyclePayload(**_payload(leaver_enabled=True))

def test_cycle_patch_accepts_only_editable_base_fields():
    patch = CyclePatch(name="修订名称", period_type="MONTH")

    assert patch.model_dump(exclude_unset=True) == {"name": "修订名称", "period_type": "MONTH"}


def test_cycle_patch_rejects_immutable_lock_configuration():
    with pytest.raises(ValidationError):
        CyclePatch(lock_rule="SCHEDULED")


def test_people_input_rejects_project_scope_fields():
    from app.performance.cycles_router import ManualPeopleUpdateIn, PeopleRefreshIn

    with pytest.raises(ValidationError):
        PeopleRefreshIn(reason="名单刷新", project_ref="project:one")
    with pytest.raises(ValidationError):
        ManualPeopleUpdateIn(
            reason="人员维护",
            project_ref="project:one",
            people=[{"employee_no": "E001"}],
        )


def test_manual_person_update_rejects_null_or_empty_display_name():
    from app.performance.cycles_router import ManualPersonUpdate

    with pytest.raises(ValidationError):
        ManualPersonUpdate(employee_no="E001", display_name=None)
    with pytest.raises(ValidationError):
        ManualPersonUpdate(employee_no="E001", display_name="")
    with pytest.raises(ValidationError):
        ManualPersonUpdate(employee_no="E001", display_name="   ")


def test_cycle_list_does_not_run_lifecycle_side_effect():
    import inspect

    source = inspect.getsource(PerformanceCycleService.list_cycles)
    assert "process_due_locks" not in source


def _summary_project(project_id=1, cycle_ref="cycle:1", settings=None, status="DRAFT"):
    return SimpleNamespace(
        id=project_id, project_ref=f"project:{project_id}", cycle_ref=cycle_ref,
        name=f"项目{project_id}", description="项目描述", administrators=None,
        status=status, evaluated_count=3, settings=settings,
    )


class _CycleSummaryDb:
    def __init__(self, projects, workflows=()):
        self.projects = projects
        self.workflows = workflows
        self.statements = []

    async def execute(self, statement):
        from app.performance.models import PerformanceProject, PerformanceRole, PerformanceTemplateWorkflow

        self.statements.append(statement)
        params = statement.compile().params
        query = statement.selects[0] if hasattr(statement, "selects") else statement
        entity = query.column_descriptions[0]["entity"]
        if entity is PerformanceRole:
            return SimpleNamespace(all=lambda: [("project-admin", False, [])])
        if entity is PerformanceProject:
            if len(query.column_descriptions) == 2 and query.column_descriptions[0]["name"] == "cycle_ref":
                states = {(project.cycle_ref, project.status) for project in self.projects
                          if project.cycle_ref in params["cycle_ref_1"] and project.status in params["status_1"]}
                return SimpleNamespace(all=lambda: list(states))
            if query.column_descriptions[0]["name"] == "cycle_ref":
                refs = {project.cycle_ref for project in self.projects if project.cycle_ref in params["cycle_ref_1"] and project.status == "STARTED"}
                return _PeopleResult(list(refs))
            cycle_refs = params["cycle_ref_1"]
            if isinstance(cycle_refs, str):
                cycle_refs = [cycle_refs]
            projects = [project for project in self.projects if project.cycle_ref in cycle_refs]
            if "project_ref_1" in params:
                projects = [project for project in projects if project.project_ref in params["project_ref_1"]]
            return _PeopleResult(projects)
        if entity is PerformanceTemplateWorkflow:
            return _PeopleResult([workflow for workflow in self.workflows if workflow.template_id in params["template_id_1"]])
        if "project_id_1" in params:
            return SimpleNamespace(all=lambda: [(pid, ["ADMIN", "C"]) for pid in params["project_id_1"]])
        if isinstance(params["cycle_ref_1"], str):
            assert "ADMIN" in params["employee_no_1"]
            return SimpleNamespace(all=lambda: [(params["cycle_ref_1"], 4, 2)])
        return SimpleNamespace(all=lambda: [(ref, 5, 2) for ref in params["cycle_ref_1"]])


@pytest.mark.asyncio
async def test_draft_summary_matches_preview_without_member_snapshot(monkeypatch):
    from datetime import date
    from unittest.mock import AsyncMock
    from sqlalchemy import JSON, Integer, create_engine
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from app.performance import cycles_router
    from app.performance.models import (
        PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceCycle,
        PerformanceProject, PerformanceProjectMember, PerformanceProjectMemberSnapshot,
    )
    from app.performance.project_service import PerformanceProjectService

    def rules(*numbers):
        return {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": list(numbers)}]}]}

    engine = create_engine("sqlite://")
    metadata = MetaData()
    for model in (PerformanceCycle, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson,
                  PerformanceProject, PerformanceProjectMemberSnapshot, PerformanceProjectMember):
        Table(model.__tablename__, metadata, *(Column(c.name, Integer() if c.primary_key else JSON() if isinstance(c.type, JSONB) else c.type,
              primary_key=c.primary_key) for c in model.__table__.columns))
    metadata.create_all(engine)
    settings = {"evaluator_rules": rules("A", "B", "C", "D", "E", "F", "G"), "scope_rules": rules("A", "B", "C", "D", "E", "F")}
    with Session(engine) as session:
        def insert(model, **values):
            session.execute(metadata.tables[model.__tablename__].insert().values(**values))

        insert(PerformanceCycle, id=21, cycle_ref="cycle:21", status="LOCKED", leaver_enabled=True,
               leaver_participation_mode="REPORT_ONLY", leaver_start_date=date(2026, 1, 1), leaver_end_date=date(2026, 12, 31))
        insert(PerformanceAuthorizationSnapshot, id=1, cycle_ref="cycle:21")
        for no in "ABCDEFG":
            insert(PerformanceAuthorizationSnapshotPerson, snapshot_id=1, employee_no=no, display_name=no,
                   employment_status="离职" if no == "D" else "在职", departure_date=date(2026, 5, 1) if no == "D" else None)
        insert(PerformanceProject, id=54, cycle_ref="cycle:21", status="DRAFT", settings=settings, evaluated_count=376)
        insert(PerformanceProject, id=55, cycle_ref="cycle:21", status="DRAFT", settings={"evaluator_rules": rules("E")})
        insert(PerformanceProject, id=56, cycle_ref="cycle:21", status="STARTED", settings={})
        insert(PerformanceProjectMemberSnapshot, id=8, project_id=56)
        insert(PerformanceProjectMember, snapshot_id=8, employee_no="F")
        cycle = session.get(PerformanceCycle, 21)
        db = SimpleNamespace(execute=AsyncMock(side_effect=session.execute), scalar=AsyncMock(side_effect=session.scalar))
        _, tasks, reports = await PerformanceProjectService(db).preview_people(cycle, settings, project_id=54)
        assert {p.employee_no for p in tasks} == {"A", "B", "C"}
        assert [p.employee_no for p in reports] == ["D"]
        service = PerformanceCycleService(db)
        row = {"id": 54, "status": "DRAFT", "evaluated_count": 376, "evaluator_rules": settings["evaluator_rules"]}
        service.list_summaries = AsyncMock(side_effect=lambda *a, **kw: {cycle.cycle_ref: (7, 1, [row.copy()])})
        monkeypatch.setattr(cycles_router, "_summary_for_context", lambda cycle, people, departments, rows, context: SimpleNamespace(projects=rows))
        context = SimpleNamespace(permission_codes=("performance.projects.manage",), role_grants=())
        for hidden in ({"A"}, {"A", "B"}, {"A", "B", "C"}):
            monkeypatch.setattr(cycles_router, "excluded_employee_nos", AsyncMock(return_value=hidden))
            summary = await cycles_router._cycle_detail_summary(service, cycle, context)
            assert summary.projects[0]["evaluated_count"] == sum(p.employee_no not in hidden for p in tasks)
        monkeypatch.setattr(cycles_router, "excluded_employee_nos", AsyncMock(side_effect=HTTPException(403, "PROJECT_DATA_FORBIDDEN")))
        assert (await cycles_router._cycle_detail_summary(service, cycle, context)).projects[0]["evaluated_count"] == 0
        assert session.get(PerformanceProject, 54).evaluated_count == 376


@pytest.mark.asyncio
async def test_cycle_list_and_detail_return_only_visible_administrator_avatars(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from unittest.mock import AsyncMock
    from app.performance import cycles_router

    projects = [_summary_project(i) for i in (1, 2, 3)]
    for project, numbers in zip(projects, (["A", "B"], ["HIDDEN"], ["A"])):
        project.administrator_employee_nos = numbers
        project.administrators = ["同名"] * len(numbers)
        project.unresolved_administrators = ["待确认"]
    db = _CycleSummaryDb(projects)
    cycle = SimpleNamespace(id=1, cycle_ref="cycle:1", status="DRAFT", **CyclePayload(**_payload()).model_dump())
    db.get = AsyncMock(return_value=cycle)
    monkeypatch.setattr(PerformanceCycleService, "list_cycles", AsyncMock(return_value=([cycle], 1)))
    avatars = {"A": {"avatar_url": "https://image.test/a"}, "B": {"avatar_fallback_text": "乙"}}
    cache = AsyncMock(return_value=avatars)
    monkeypatch.setattr("app.people_avatar.load_avatar_fields", cache)
    context = SimpleNamespace(permission_codes=("performance.projects.manage",), subject_type="PORTAL_USER", subject_id=1,
        effective_employee_no="ADMIN", operator_user_id=None, switch_session_id=None, management_role=None, feishu_employee_session=False, role_grants=[
        SimpleNamespace(code="project-admin", scope_type="PROJECT", scope_ref=p.project_ref) for p in (projects[0], projects[2])])
    app = FastAPI()
    app.include_router(cycles_router.router)
    app.dependency_overrides[cycles_router.get_session] = lambda: db
    app.dependency_overrides[cycles_router.get_performance_access_context] = lambda: context
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for path in ("/performance/cycles", "/performance/cycles/1"):
            response = await client.get(path)
            assert response.status_code == 200, response.text
            data = response.json()
            rows = (data["items"][0] if "items" in data else data)["projects"]
            assert [p["project_ref"] for p in rows] == ["project:1", "project:3"]
            assert [p["administrator_avatars"] for p in rows] == [avatars, {"A": avatars["A"]}]
            cache.assert_awaited_once_with(db, employee_nos={"A", "B"}, portal_user_ids=set())
            cache.reset_mock()
        context.permission_codes = ()
        for path in ("/performance/cycles", "/performance/cycles/1"):
            assert (await client.get(path)).status_code == 403
        cache.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("completed", [True, False, "missing", "no-settings"])
async def test_cycle_list_and_detail_share_configuration_completed_and_project_fields(completed):
    settings = {"configuration_completed": completed} if isinstance(completed, bool) else {}
    if completed == "no-settings":
        settings = None
    project = _summary_project(settings=settings)
    db = _CycleSummaryDb([project])
    service = PerformanceCycleService(db)
    cycle = SimpleNamespace(cycle_ref="cycle:1")

    summaries = await service.list_summaries([cycle])
    detail = await service.projects_for_cycle(cycle)

    assert summaries[cycle.cycle_ref] == (5, 2, detail)
    assert detail[0] == {
        "id": 1, "project_ref": "project:1", "name": "项目1", "description": "项目描述",
        "administrator_employee_nos": [], "unresolved_administrators": [], "administrators": [], "status": "DRAFT", "evaluated_count": 3,
        "configuration_completed": completed is True, "template_id": None,
        "start_at": None, "end_at": None, "evaluator_rules": {"groups": []},
        "flow_settings": {}, "node_meta": {},
        **({} if completed is True else {"start_blocked_reason": "项目未配置完成，无法启动"}),
    }
    assert len(db.statements) == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "node_type, node_time, blocked",
    [
        ("evaluation", {"end_at": "2026-11-08T00:00:00+00:00"}, True),
        ("evaluation", {"end_at": "2026-11-10T00:00:00+00:00"}, False),
        ("result_view", {"end_at": "2026-11-10T00:00:00+00:00", "appeal_deadline": "2026-11-08T00:00:00+00:00"}, True),
        ("result_view", {"end_at": "2026-11-08T00:00:00+00:00", "appeal_deadline": "2026-11-10T00:00:00+00:00"}, False),
        ("calibration", {"end_at": "2026-11-10T00:00:00+00:00", "phase_times": {"1": {"end_at": "2026-11-07T00:00:00+00:00"}, "2": {"end_at": "2026-11-08T00:00:00+00:00"}}}, True),
        ("calibration", {"end_at": "2026-11-08T00:00:00+00:00", "phase_times": {"1": {"end_at": "2026-11-07T00:00:00+00:00"}, "2": {"end_at": "2026-11-10T00:00:00+00:00"}}}, False),
    ],
)
async def test_cycle_list_and_detail_share_node_deadline_blocking(monkeypatch, node_type, node_time, blocked):
    from app.performance import cycle_service

    now = datetime(2026, 11, 9, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(cycle_service, "datetime", Clock)
    settings = {
        "configuration_completed": True, "template_id": 7,
        "start_at": "2026-11-01", "end_at": "2026-12-31",
        "evaluator_rules": {"groups": [{"id": "group:1"}]},
        "flow_settings": {"node_times": {"node:1": node_time}},
    }
    workflows = [SimpleNamespace(template_id=7, nodes=[{"node_id": "node:1", "name": "测试环节", "node_type": node_type}])]
    projects = [_summary_project(settings=settings), _summary_project(2, settings=settings, status="STARTED")]
    service = PerformanceCycleService(_CycleSummaryDb(projects, workflows))
    cycle = SimpleNamespace(cycle_ref="cycle:1")

    summaries = await service.list_summaries([cycle])
    detail = await service.projects_for_cycle(cycle)

    assert summaries[cycle.cycle_ref][2] == detail
    assert detail[0].get("start_blocked_reason") == ("测试环节环节截止时间早于当前时间，无法启动" if blocked else None)
    assert "start_blocked_reason" not in detail[1]
    for key in ("start_at", "end_at", "evaluator_rules", "flow_settings"):
        assert detail[0][key] == settings[key]
    assert detail[0]["node_meta"] == {"node:1": {"name": "测试环节", "node_type": node_type}}


@pytest.mark.asyncio
@pytest.mark.parametrize("project_refs", [None, {"project:1", "project:3"}, set()])
async def test_cycle_summaries_batch_queries_and_project_permissions(project_refs):
    projects = [_summary_project(i, f"cycle:{(i + 1) // 2}", {"template_id": i, "configuration_completed": True}) for i in range(1, 7)]
    workflows = [SimpleNamespace(template_id=i, nodes=[]) for i in range(1, 7)]
    cycles = [SimpleNamespace(cycle_ref=f"cycle:{i}") for i in range(1, 4)]
    db = _CycleSummaryDb(projects, workflows)
    service = PerformanceCycleService(db)

    summaries = await service.list_summaries(cycles, project_refs=project_refs)

    assert len(db.statements) == (2 if project_refs == set() else 4)
    if project_refs != set():
        assert db.statements[2].compile().params["cycle_ref_1"] == [cycle.cycle_ref for cycle in cycles]
        if project_refs is not None:
            assert set(db.statements[2].compile().params["project_ref_1"]) == project_refs
        visible_template_ids = {project.id for project in projects if project_refs is None or project.project_ref in project_refs}
        assert set(db.statements[3].compile().params["template_id_1"]) == visible_template_ids
    for cycle in cycles:
        visible = [project.project_ref for project in projects if project.cycle_ref == cycle.cycle_ref and (project_refs is None or project.project_ref in project_refs)]
        assert [project["project_ref"] for project in summaries[cycle.cycle_ref][2]] == visible
        assert summaries[cycle.cycle_ref][:2] == (5, 2)
        before = len(db.statements)
        assert await service.projects_for_cycle(cycle, project_refs=project_refs) == summaries[cycle.cycle_ref][2]
        assert len(db.statements) - before == (0 if project_refs == set() else 2 if visible else 1)
        if project_refs:
            assert set(db.statements[before].compile().params["project_ref_1"]) == project_refs
    before = len(db.statements)
    assert await service.list_summaries([], project_refs=project_refs) == {}
    assert len(db.statements) == before


def test_cycle_snapshot_model_tracks_manual_and_departure_state():
    from app.performance.models import PerformanceAuthorizationSnapshotPerson

    columns = PerformanceAuthorizationSnapshotPerson.__table__.columns
    assert "is_manually_maintained" in columns
    assert "departure_date" in columns




class _RefsResult:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return self.values


class _DueLockDb:
    def __init__(self, cycle):
        self.cycle = cycle
        self.calls = []
        self.committed = False

    async def rollback(self):
        pass

    def begin_nested(self):
        from contextlib import asynccontextmanager
        @asynccontextmanager
        async def transaction():
            yield
        return transaction()

    async def flush(self):
        pass

    async def execute(self, _statement):
        self.calls.append(_statement)
        if len(self.calls) == 1:
            return _RefsResult([self.cycle.cycle_ref])
        if "performance_authorization_snapshots" in str(_statement):
            return _SnapshotResult(None)
        return _SnapshotResult(self.cycle)

    async def commit(self):
        self.committed = True


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_stage", ["sync", "adjust", "flush", "commit"])
async def test_lifecycle_failure_rolls_back_and_continues_next_cycle(monkeypatch, caplog, failure_stage):
    from contextlib import asynccontextmanager
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from app.performance import member_service
    from app.scheduler.handlers import _handler_performance_cycle_lifecycle
    from zoneinfo import ZoneInfo

    now = datetime.now(timezone.utc)
    cycles = {ref: SimpleNamespace(cycle_ref=ref, status="DRAFT", lock_rule="SCHEDULED",
              lock_at=now + timedelta(days=3), lock_policy_version=2, pre_lock_sync_mode="AUTO_DAILY",
              pre_lock_adjust_until=now + timedelta(days=2), pre_lock_adjusted_on=None,
              member_info_frozen_at=None) for ref in ("failed-cycle", "next-cycle")}
    class Db:
        def __init__(self):
            self.pending = []
            self.saved = []
            self.rollbacks = 0
            self.current = None
        @asynccontextmanager
        async def begin_nested(self):
            self.previous = {ref: deepcopy(vars(cycle)) for ref, cycle in cycles.items()}
            try:
                yield
            except Exception:
                self.restore()
                raise
        def restore(self):
            self.pending.clear()
            for ref, values in self.previous.items():
                vars(cycles[ref]).clear()
                vars(cycles[ref]).update(deepcopy(values))
        async def execute(self, statement):
            if statement.column_descriptions[0]["name"] == "cycle_ref":
                return _RefsResult(list(cycles))
            if "performance_authorization_snapshots" in str(statement):
                return _SnapshotResult(None)
            self.current = statement.compile().params["cycle_ref_1"]
            return _SnapshotResult(cycles[self.current])
        async def flush(self):
            if failure_stage == "flush" and self.current == "failed-cycle":
                raise RuntimeError("injected flush failure")
        async def commit(self):
            if failure_stage == "commit" and self.current == "failed-cycle":
                raise RuntimeError("injected commit failure")
            self.saved.extend(self.pending)
            self.pending.clear()
        async def rollback(self):
            self.rollbacks += 1
            self.restore()
    db = Db()
    calls = []
    async def sync(_self, cycle, **_kwargs):
        calls.append(("sync", cycle.cycle_ref))
        db.pending.append(("snapshot", cycle.cycle_ref))
        if failure_stage == "sync" and cycle.cycle_ref == "failed-cycle":
            raise RuntimeError("injected sync failure")
    async def adjust(_db, cycle):
        calls.append(("adjust", cycle.cycle_ref))
        db.pending.extend([("member", cycle.cycle_ref), ("audit", cycle.cycle_ref)])
        if failure_stage == "adjust" and cycle.cycle_ref == "failed-cycle":
            raise RuntimeError("injected adjustment failure")
    monkeypatch.setattr(PerformanceCycleService, "_sync_snapshot", sync)
    monkeypatch.setattr(PerformanceCycleService, "_prune_excluded_leavers", AsyncMock())
    monkeypatch.setattr(member_service, "adjust_cycle_members", adjust)
    with pytest.raises(RuntimeError, match="failed-cycle"):
        await _handler_performance_cycle_lifecycle(None, db, "scheduler")
    assert ("sync", "next-cycle") in calls and ("adjust", "next-cycle") in calls
    assert db.rollbacks == 1
    assert db.saved == [("snapshot", "next-cycle"), ("member", "next-cycle"), ("audit", "next-cycle")]
    assert db.pending == []
    assert cycles["failed-cycle"].pre_lock_adjusted_on is None
    assert cycles["next-cycle"].pre_lock_adjusted_on == now.astimezone(ZoneInfo("Asia/Shanghai")).date()
    assert "Performance cycle lifecycle failed: failed-cycle" in caplog.text


@pytest.mark.asyncio
async def test_overdue_scheduled_cycle_locks_snapshot_and_audits_once(monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from app.performance import cycle_service, snapshot_service

    now = datetime(2026, 11, 4, 7, 44, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(cycle_service, "datetime", Clock)
    monkeypatch.setattr(snapshot_service, "datetime", Clock)
    cycle = SimpleNamespace(
        cycle_ref="cycle:overdue", status="DRAFT", lock_rule="SCHEDULED",
        lock_at=datetime(2026, 11, 3, 10, 0, tzinfo=timezone.utc), pre_lock_sync_mode="MANUAL",
    )
    snapshot = SimpleNamespace(status="DRAFT", locked_at=None)
    db = _DueLockDb(cycle)
    db.commit = AsyncMock()
    db.execute = AsyncMock(side_effect=[_RefsResult([cycle.cycle_ref]), _SnapshotResult(cycle), _SnapshotResult(None), _RefsResult([])])
    service = PerformanceCycleService(db)
    monkeypatch.setattr(service, "_sync_snapshot", AsyncMock())
    monkeypatch.setattr(service, "_prune_excluded_leavers", AsyncMock())
    monkeypatch.setattr(service.snapshots, "_get_snapshot", AsyncMock(return_value=snapshot))
    audit = Mock()
    monkeypatch.setattr(service.snapshots, "_append_audit_event", audit)

    assert await service.process_due_locks() == 1
    assert cycle.status == "LOCKED"
    assert snapshot.status == "LOCKED"
    assert snapshot.locked_at == now
    assert audit.call_args.kwargs["event_type"] == "AUTHORIZATION_SNAPSHOT_LOCKED"
    assert await service.process_due_locks() == 0
    assert db.commit.await_count == 1
    audit.assert_called_once()


@pytest.mark.asyncio
async def test_due_scheduled_auto_daily_lock_syncs_before_lock(monkeypatch):
    from app.performance import cycle_service

    cycle = SimpleNamespace(
        cycle_ref="cycle:scheduled",
        status="DRAFT",
        lock_rule="SCHEDULED",
        lock_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        pre_lock_sync_mode="AUTO_DAILY",
    )
    db = _DueLockDb(cycle)
    service = PerformanceCycleService(db)
    calls = []

    async def sync_snapshot(*args, **kwargs):
        calls.append("sync")

    async def prune_excluded_leavers(*args, **kwargs):
        calls.append("prune")

    async def lock_snapshot(*args, **kwargs):
        calls.append("lock")

    monkeypatch.setattr(service, "_sync_snapshot", sync_snapshot)
    monkeypatch.setattr(service, "_prune_excluded_leavers", prune_excluded_leavers)
    monkeypatch.setattr(service.snapshots, "lock_snapshot", lock_snapshot)

    assert await service.process_due_locks() == 1
    assert calls == ["sync", "prune", "lock"]
    assert cycle.status == "LOCKED"
    assert db.committed


@pytest.mark.asyncio
async def test_due_scheduled_manual_lock_finally_syncs_people(monkeypatch):
    cycle = SimpleNamespace(
        cycle_ref="cycle:scheduled",
        status="DRAFT",
        lock_rule="SCHEDULED",
        lock_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        pre_lock_sync_mode="MANUAL",
        lock_policy_version=2,
    )
    db = _DueLockDb(cycle)
    service = PerformanceCycleService(db)
    calls = []

    async def sync_snapshot(*args, **kwargs):
        calls.append("sync")

    async def lock_snapshot(*args, **kwargs):
        calls.append("lock")

    monkeypatch.setattr(service, "_sync_snapshot", sync_snapshot)
    from unittest.mock import AsyncMock
    monkeypatch.setattr(service, "_prune_excluded_leavers", AsyncMock())
    monkeypatch.setattr(service.snapshots, "lock_snapshot", lock_snapshot)
    import app.performance.member_service as member_service
    monkeypatch.setattr(member_service, "freeze_cycle_members", AsyncMock())
    assert await service.process_due_locks() == 1
    assert calls == ["sync", "lock"]
    member_service.freeze_cycle_members.assert_awaited_once_with(db, cycle)

    from app.scheduler.handlers import JOB_HANDLERS

    assert "performance_cycle_lifecycle" in JOB_HANDLERS


class _SnapshotResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class _PeopleResult:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return self

    def all(self):
        return self.values


class _PruneDb:
    def __init__(self, snapshot, people):
        self.responses = [_SnapshotResult(snapshot), _PeopleResult(people)]
        self.deleted = []

    async def execute(self, _statement):
        return self.responses.pop(0)

    async def delete(self, record):
        self.deleted.append(record)


@pytest.mark.asyncio
async def test_leaver_pruning_removes_all_excluded_snapshot_people():
    from datetime import date
    from types import SimpleNamespace

    snapshot = SimpleNamespace(id=1)
    manually_maintained = SimpleNamespace(
        employment_status="\u79bb\u804c",
        departure_date=date(2026, 1, 1),
        is_manually_maintained=True,
    )
    automatically_maintained = SimpleNamespace(
        employment_status="\u79bb\u804c",
        departure_date=date(2026, 1, 1),
        is_manually_maintained=False,
    )
    db = _PruneDb(snapshot, [manually_maintained, automatically_maintained])
    cycle = SimpleNamespace(
        cycle_ref="cycle:test",
        leaver_enabled=False,
        leaver_start_date=None,
        leaver_end_date=None,
    )

    await PerformanceCycleService(db)._prune_excluded_leavers(cycle)

    assert db.deleted == [manually_maintained, automatically_maintained]


def test_snapshot_allows_duplicate_display_names_with_distinct_employee_numbers():
    from app.performance.snapshot_service import RosterAuthorizationInput, build_snapshot_people

    people = build_snapshot_people([
        RosterAuthorizationInput(employee_no="E001", display_name="张三"),
        RosterAuthorizationInput(employee_no="E002", display_name="张三"),
    ])

    assert [person.employee_no for person in people] == ["E001", "E002"]



    from pathlib import Path

    migration = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0220_performance_projects.py"
    ).read_text(encoding="utf-8")

    assert "sa.dialects.postgresql.JSONB()" in migration
    assert "'[]'::jsonb" in migration


@pytest.mark.asyncio
async def test_cycle_people_route_allows_only_cycle_managers(monkeypatch):
    from types import SimpleNamespace

    from app.performance import cycles_router
    from app.performance.auth_context import PerformanceAccessContext

    class FakeService:
        async def get_cycle(self, _cycle_id):
            return SimpleNamespace(cycle_ref="cycle:test")

        async def people_for_cycle(self, _cycle):
            return [{"employee_no": employee_no, "display_name": "同名员工"} for employee_no in ("E001", "E0010")]

        async def changed_employee_nos(self, _cycle):
            return set()

    async def hydrate(_db, _people):
        pass

    monkeypatch.setattr(cycles_router, "PerformanceCycleService", lambda _db: FakeService())
    monkeypatch.setattr(cycles_router, "hydrate_avatar_rows", hydrate)
    cycle = PerformanceAccessContext(
        subject_type="PORTAL_USER", subject_id=1, display_name="管理员", account_type=None,
        portal_entry_permissions=("performance.admin",), role_grants=(),
        permission_codes=("performance.cycles.manage",), effective_employee_no="ADMIN",
    )
    project = PerformanceAccessContext(
        subject_type="PORTAL_USER", subject_id=2, display_name="项目管理员", account_type=None,
        portal_entry_permissions=("performance.admin",), role_grants=(),
        permission_codes=("performance.projects.manage",),
    )
    normal = PerformanceAccessContext(
        subject_type="PORTAL_USER", subject_id=3, display_name="普通用户", account_type=None,
        portal_entry_permissions=("performance.app",), role_grants=(), permission_codes=(),
    )

    assert len(await cycles_router.get_cycle_people(1, cycle, object())) == 2
    candidates = await cycles_router.page_cycle_people(1, keyword="e001", offset=0, limit=50, context=cycle, db=object())
    assert candidates["total"] == 2
    exact = await cycles_router.page_cycle_people(1, keyword=None, employee_no="E001", offset=0, limit=10, context=cycle, db=object())
    assert exact["total"] == 1 and exact["items"][0]["employee_no"] == "E001"
    from dataclasses import replace
    own = replace(cycle, effective_employee_no="E001")
    visible = await cycles_router.page_cycle_people(1, keyword="e001", offset=0, limit=1, context=own, db=object())
    assert visible["total"] == 1 and visible["items"][0]["employee_no"] == "E0010"
    with pytest.raises(HTTPException) as missing:
        await cycles_router.get_cycle_person_change_records(1, "E001", own, object())
    assert missing.value.status_code == 404
    with pytest.raises(HTTPException) as project_error_self:
        await cycles_router.import_cycle_project_managers(1, cycles_router.ProjectManagerImportIn(
            reason="测试", people=[{"target_employee_no": " E001 ", "manager_employee_no": "E0010"}]), own, object())
    assert project_error_self.value.status_code == 403
    with pytest.raises(HTTPException) as search_error:
        await cycles_router.page_cycle_people(1, keyword="e001", offset=0, limit=50, context=project, db=object())
    assert search_error.value.status_code == 403
    with pytest.raises(HTTPException) as project_error:
        await cycles_router.get_cycle_people(1, project, object())
    assert project_error.value.status_code == 403
    with pytest.raises(HTTPException) as normal_error:
        await cycles_router.get_cycle_people(1, normal, object())
    assert normal_error.value.status_code == 403


def test_project_manager_cycle_summary_hides_global_counts():
    from app.performance import cycles_router
    from app.performance.auth_context import PerformanceAccessContext

    context = PerformanceAccessContext(
        subject_type="PORTAL_USER", subject_id=2, display_name="项目管理员", account_type=None,
        portal_entry_permissions=("performance.admin",), role_grants=(),
        permission_codes=("performance.projects.manage",),
    )
    cycle = SimpleNamespace(
        id=1, cycle_ref="cycle:test", name="测试周期", language="zh-CN", period_year=2026,
        period_type="YEAR", start_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        end_at=datetime(2026, 12, 31, tzinfo=timezone.utc), lock_rule="IMMEDIATE",
        lock_at=None, pre_lock_sync_mode="MANUAL", leaver_enabled=False,
        leaver_start_date=None, leaver_end_date=None, leaver_participation_mode="CREATE_TASK",
        overdue_submission_enabled=True, overdue_submission_scope="EVALUATION",
        status="LOCKED",
    )
    summary = cycles_router._summary_for_context(cycle, 10, 4, [], context)
    assert summary.people_count == 0
    assert summary.department_count == 0


def test_build_hrbp_organization_tree_uses_six_roster_levels():
    tree = _build_hrbp_organization_tree([
        {
            "company_org": "集团",
            "department": "研发中心",
            "department_2": "平台部",
            "department_3": "数据组",
            "department_4": "分析小组",
            "department_5": "应用单元",
        },
        {
            "company_org": "集团",
            "department": "研发中心",
            "department_2": "产品部",
        },
    ])

    assert tree[0].value == "集团"
    assert tree[0].children[0].value == "集团/研发中心"
    assert [node.label for node in tree[0].children[0].children] == ["产品部", "平台部"]
    platform = tree[0].children[0].children[1]
    assert platform.children[0].children[0].children[0].label == "应用单元"


class _HrbpRosterMappings:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _HrbpRosterResult:
    def __init__(self, rows):
        self.rows = rows

    def mappings(self):
        return _HrbpRosterMappings(self.rows)


class _HrbpRosterDb:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None

    async def execute(self, statement):
        self.statement = statement
        return _HrbpRosterResult(self.rows)


@pytest.mark.asyncio
async def test_load_hrbp_options_filters_active_people_and_builds_tree():
    columns = [
        Column("employee_no", String),
        Column("full_name", String),
        Column("employment_status", String),
        Column("company_org", String),
        Column("department", String),
        Column("department_2", String),
        Column("department_3", String),
        Column("department_4", String),
        Column("department_5", String),
    ]
    model = SimpleNamespace(__table__=Table("emp_realtime_roster", MetaData(), *columns))
    previous = DATA_TABLES.get("emp_realtime_roster")
    DATA_TABLES["emp_realtime_roster"] = model
    db = _HrbpRosterDb([
        {
            "employee_no": "E001",
            "full_name": "张三",
            "employment_status": "在职",
            "company_org": "集团",
            "department": "研发中心",
            "department_2": "平台部",
            "department_3": None,
            "department_4": None,
            "department_5": None,
        }
    ])
    try:
        result = await _load_hrbp_options(db)
    finally:
        if previous is None:
            DATA_TABLES.pop("emp_realtime_roster", None)
        else:
            DATA_TABLES["emp_realtime_roster"] = previous

    assert result.people[0].model_dump() == {"value": "E001", "label": "张三", "department": "研发中心"}
    assert result.organization_tree[0].children[0].children[0].label == "平台部"
    assert "在职" in db.statement.compile().params.values()
    assert result.snapshot_lock_at is None
    assert result.invisible_people == []


@pytest.mark.asyncio
async def test_load_hrbp_options_exposes_cycle_snapshot_people_for_invisible_selector(monkeypatch):
    from app.performance import cycles_router

    def reject_live_roster():
        raise AssertionError("周期 HRBP 选项不得读取实时花名册")

    monkeypatch.setattr(cycles_router, "employee_roster_table", reject_live_roster)
    lock_at = datetime(2026, 11, 5, 16, 30, tzinfo=timezone.utc)

    class SnapshotResult:
        def scalars(self):
            return self

        def all(self):
            return [SimpleNamespace(employee_no="E002", display_name="李四", employment_status="在职", company_org="集团", department="研发中心", department_2=None, department_3=None, department_4=None, department_5=None)]

    class Db:
        async def scalar(self, _statement):
            return SimpleNamespace(id=3, status="LOCKED", locked_at=lock_at)

        async def execute(self, statement):
            assert statement.column_descriptions[0]["entity"] is cycles_router.PerformanceAuthorizationSnapshotPerson
            return SnapshotResult()

    result = await _load_hrbp_options(Db(), SimpleNamespace(cycle_ref="cycle:1", lock_at=None))

    assert [item.value for item in result.invisible_people] == ["E002"]
    assert result.invisible_people[0].label == "李四（E002）"
    assert result.people[0].model_dump() == {"value": "E002", "label": "李四", "department": "研发中心"}
    assert result.organization_tree[0].value == "集团"
    assert result.organization_tree[0].children[0].value == "集团/研发中心"
    assert result.snapshot_lock_at == lock_at


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lock_rule, configured_at, snapshot_status, locked_at, expected_at",
    [
        ("SCHEDULED", "2026-11-05T16:30:00+00:00", "LOCKED", "2026-11-06T01:00:00+00:00", "2026-11-05T16:30:00+00:00"),
        ("SCHEDULED", "2027-01-01T16:30:00+00:00", "DRAFT", None, "2027-01-01T16:30:00+00:00"),
        ("IMMEDIATE", None, "LOCKED", "2026-11-06T01:00:00+00:00", "2026-11-06T01:00:00+00:00"),
        ("SCHEDULED", "2027-01-01T16:30:00+00:00", None, None, "2027-01-01T16:30:00+00:00"),
        ("IMMEDIATE", None, None, None, None),
        ("SCHEDULED", None, "DRAFT", None, None),
    ],
    ids=["scheduled-config-first", "draft-future-config", "immediate-fallback", "missing-snapshot-config", "missing-snapshot-no-date", "draft-no-date"],
)
async def test_load_hrbp_options_returns_lock_date_even_without_people(
    monkeypatch, lock_rule, configured_at, snapshot_status, locked_at, expected_at
):
    from app.performance import cycles_router

    def reject_live_roster():
        raise AssertionError("周期 HRBP 选项不得读取实时花名册")

    monkeypatch.setattr(cycles_router, "employee_roster_table", reject_live_roster)
    snapshot = SimpleNamespace(
        id=3, status=snapshot_status,
        locked_at=datetime.fromisoformat(locked_at) if locked_at else None,
    ) if snapshot_status else None

    class Db:
        async def scalar(self, _statement):
            return snapshot

        async def execute(self, statement):
            assert snapshot is not None
            assert statement.column_descriptions[0]["entity"] is cycles_router.PerformanceAuthorizationSnapshotPerson
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    cycle = SimpleNamespace(
        cycle_ref="cycle:1", lock_rule=lock_rule,
        lock_at=datetime.fromisoformat(configured_at) if configured_at else None,
    )
    result = await _load_hrbp_options(Db(), cycle)

    assert result.snapshot_lock_at == (datetime.fromisoformat(expected_at) if expected_at else None)
    assert result.people == result.invisible_people == result.organization_tree == []
    assert "snapshot_status" not in result.model_dump()


@pytest.mark.asyncio
async def test_cycle_snapshot_reads_canonical_employee_roster_fields():
    from datetime import date

    columns = [
        Column("id", String),
        Column("bu", String),
        Column("employee_no", String),
        Column("full_name", String),
        Column("company_org", String),
        Column("department", String),
        Column("department_2", String),
        Column("department_3", String),
        Column("department_4", String),
        Column("department_5", String),
        Column("direct_supervisor", String),
        Column("hrbp", String),
        Column("employee_type", String),
        Column("employment_status", String),
        Column("job_family", String),
        Column("job_category", String),
        Column("standard_position", String),
        Column("position_level", String),
        Column("hire_date", Date),
        Column("expected_departure_date", Date),
    ]
    model = SimpleNamespace(__table__=Table("emp_realtime_roster", MetaData(), *columns))
    previous = DATA_TABLES.get("emp_realtime_roster")
    DATA_TABLES["emp_realtime_roster"] = model
    row = {
        "source_roster_id": "7",
        "bu": " 事业BU ",
        "employee_no": "E001",
        "display_name": "员工一",
        "company_org": "集团",
        "department": "研发中心",
        "department_2": "平台部",
        "department_3": None,
        "department_4": None,
        "department_5": None,
        "direct_supervisor_source_value": "M001",
        "hrbp_source_value": "H001",
        "employee_type": "正式员工",
        "employment_status": "在职",
        "job_family": "技术",
        "job_category": "研发",
        "position_level": "P6",
        "hire_date": date(2020, 1, 2),
        "departure_date": None,
    }
    try:
        people = await PerformanceCycleService(_HrbpRosterDb([row]))._load_roster_inputs(SimpleNamespace(
            leaver_enabled=False,
            leaver_start_date=None,
            leaver_end_date=None,
        ))
    finally:
        if previous is None:
            DATA_TABLES.pop("emp_realtime_roster", None)
        else:
            DATA_TABLES["emp_realtime_roster"] = previous

    assert len(people) == 1
    person = people[0]
    assert person.bu == "事业BU"
    assert (person.company_org, person.department, person.department_2) == ("集团", "研发中心", "平台部")
    assert person.direct_supervisor_source_value == "M001"
    assert person.employee_type == "正式员工"
    assert (person.job_family, person.job_category) == ("技术", "研发")
    assert (person.position_level, person.hire_date) == ("P6", date(2020, 1, 2))


@pytest.mark.parametrize(
    ("status_column", "departure_column"),
    (("employment_status", "expected_departure_date"), ("active_status", "terminated_date")),
)
def test_employee_roster_contract_resolves_development_and_production_columns(status_column, departure_column):
    from app.data.employee_roster_contract import require_employee_roster_columns

    table = Table(
        "emp_realtime_roster",
        MetaData(),
        Column("employee_no", String),
        Column(status_column, String),
        Column(departure_column, Date),
    )

    columns = require_employee_roster_columns(table, ("employee_no", "employment_status", "departure_date"))

    assert columns["employment_status"].name == status_column
    assert columns["departure_date"].name == departure_column


def test_manual_people_payload_rejects_derived_organization_ref():
    from app.performance.cycles_router import ManualPersonUpdate

    with pytest.raises(ValidationError, match="organization_ref"):
        ManualPersonUpdate(employee_no="E001", organization_ref="集团/研发")
    assert ManualPersonUpdate(employee_no="E001", department_2="平台").department_2 == "平台"


@pytest.mark.asyncio
async def test_cycle_manual_organization_edit_recomputes_path(monkeypatch):
    from datetime import UTC
    from app.performance.models import PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson

    cycle = SimpleNamespace(cycle_ref="cycle:org", start_at=datetime(2027, 1, 1, tzinfo=UTC))
    snapshot = SimpleNamespace(id=8)
    person = SimpleNamespace(
        employee_no="E001", display_name="员工一", company_org="集团", department="研发",
        department_2="平台", department_3=None, department_4=None, department_5=None,
        organization_ref="集团/研发/平台", bu="旧BU", direct_supervisor_employee_no=None,
        hrbp_employee_no=None, employee_type="正式", job_family=None, job_category=None,
        standard_position=None, position_level=None, hire_date=None, is_manually_maintained=False,
    )

    class Db:
        async def flush(self): pass
        async def execute(self, stmt, params=None):
            if params is not None:
                return None
            entity = stmt.column_descriptions[0]["entity"]
            if entity is PerformanceAuthorizationSnapshot:
                return SimpleNamespace(scalar_one_or_none=lambda: snapshot)
            if entity is PerformanceAuthorizationSnapshotPerson:
                return SimpleNamespace(scalars=lambda: [person])
            raise AssertionError(stmt)

        async def commit(self):
            pass

        async def refresh(self, _):
            pass

    service = PerformanceCycleService(Db())
    service.audit = SimpleNamespace(append_event=lambda _: None)
    await service.update_people_manually(
        cycle, [{"employee_no": "E001", "bu": "新BU", "department_2": "新平台", "department_3": "小组"}],
        actor_type="PORTAL_USER", actor_id=1, reason="调整组织",
    )
    assert person.organization_ref == "集团/研发/新平台/小组"
    assert person.bu == "新BU"
    assert person.company_org == "集团"
    assert person.is_manually_maintained is True


def test_cycle_template_array_normalizes_legacy_deduplicates_and_rejects_conflicts():
    normalize = PerformanceCycleService._normalize_payload
    assert normalize({"template_ids": [2, 1, 2]}) == {"template_ids": [2, 1], "template_id": 2}
    assert normalize({"template_id": 3})["template_ids"] == [3]
    assert normalize({"name": "unchanged"}) == {"name": "unchanged"}
    assert normalize({"template_ids": []})["template_id"] is None
    with pytest.raises(CycleValidationError):
        normalize({"template_id": 1, "template_ids": [2]})
    with pytest.raises(ValidationError):
        CyclePatch(template_ids=[0])
    with pytest.raises(ValidationError):
        CyclePatch(template_ids=[-1])


@pytest.mark.asyncio
async def test_cycle_template_validation_preserves_inactive_existing_but_rejects_new_or_used_removal():
    class Db:
        async def execute(self, statement):
            from app.performance.models import PerformanceCycle, PerformanceTemplate
            entity = statement.column_descriptions[0]["entity"]
            if entity is PerformanceCycle:
                return SimpleNamespace(scalar_one=lambda: cycle)
            if entity is PerformanceTemplate:
                key = statement.compile().params["id_1"]
                return SimpleNamespace(scalar_one_or_none=lambda: SimpleNamespace(id=key, template_kind="performance", status="active" if key == 2 else "inactive"))
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [SimpleNamespace(settings={"template_id": 1})]))

    service = PerformanceCycleService(Db())
    cycle = SimpleNamespace(id=1, cycle_ref="cycle:test", template_ids=[1], template_id=1)
    await service.validate_templates({"template_ids": [1, 2]}, cycle)
    with pytest.raises(CycleValidationError, match="已启用"):
        await service.validate_templates({"template_ids": [3]}, cycle)
    with pytest.raises(CycleValidationError, match="已被项目使用"):
        await service.validate_templates({"template_ids": [2]}, cycle)


# ---------- 人员信息更新 / 变更记录 ----------


class _ScalarsResult:
    def __init__(self, items):
        self._items = items

    def scalars(self):
        return SimpleNamespace(all=lambda: list(self._items))


class _SeqDb:
    """按顺序返回 execute 结果的假异步会话。"""

    def __init__(self, results):
        self.results = list(results)
        self.committed = False

    async def execute(self, _statement, params=None):
        return self.results.pop(0)

    async def commit(self):
        self.committed = True


def _audit_event(event_id, event_at, event_type, after_state):
    return SimpleNamespace(id=event_id, event_at=event_at, event_type=event_type, actor_type="PORTAL_USER", actor_ref="7", after_state=after_state)


def _change_service(events):
    service = PerformanceCycleService.__new__(PerformanceCycleService)
    service.db = _SeqDb([_ScalarsResult(events)])
    service.audit = SimpleNamespace(append_event=lambda event: None)
    return service


def test_person_info_update_payload_rejects_unknown_and_empty_fields():
    from app.performance.cycles_router import PersonInfoUpdateIn

    payload = PersonInfoUpdateIn(update_fields=["job_family", "position_level", "direct_supervisor", "department"])
    assert payload.update_fields == ["job_family", "position_level", "direct_supervisor", "department"]
    with pytest.raises(ValidationError):
        PersonInfoUpdateIn(update_fields=[])
    with pytest.raises(ValidationError):
        PersonInfoUpdateIn(update_fields=["salary"])
    with pytest.raises(ValidationError):
        PersonInfoUpdateIn(update_fields=["job_family"], extra="x")


async def test_changed_employee_nos_and_change_records_flatten_both_audit_shapes():
    events = [
        _audit_event(1, datetime(2026, 2, 1, 10, 0, tzinfo=timezone.utc), "PERFORMANCE_CYCLE_PEOPLE_INFO_UPDATED", {
            "changes": [{"employee_no": "E001", "field": "job_family", "label": "职类（序列）", "before": "技术", "after": "产品"}],
        }),
        _audit_event(2, datetime(2026, 2, 2, 10, 0, tzinfo=timezone.utc), "PERFORMANCE_CYCLE_PEOPLE_MANUALLY_UPDATED", {
            "changes": [
                {"employee_no": "E001", "before": {"job_family": "产品", "position_level": None, "is_manually_maintained": False}, "after": {"job_family": "产品", "position_level": "P6", "is_manually_maintained": True}},
                {"employee_no": "E002", "field": "job_family", "before": "A", "after": "B"},
            ],
        }),
    ]
    cycle = SimpleNamespace(cycle_ref="cycle:test")
    service = _change_service(events)
    assert await service.changed_employee_nos(cycle) == {"E001", "E002"}

    service = _change_service(events)
    records = await service.person_change_records(cycle, "E001")
    assert [record["event_id"] for record in records] == [1, 2]
    assert records[0]["changes"] == [
        {"employee_no": "E001", "field": "job_family", "label": "职类（序列）", "before": "技术", "after": "产品"},
    ]
    # 手工维护形态：全量快照差分出变更字段，跳过未变化与无标签字段
    assert [entry["field"] for entry in records[1]["changes"]] == ["position_level"]
    assert records[1]["changes"][0]["after"] == "P6"


@pytest.mark.parametrize("started", [False, True])
async def test_update_person_info_from_roster_applies_selected_dimensions_and_audits(monkeypatch, started):
    from app.performance.cycle_service import organization_path  # noqa: F401  确认可导入

    person = SimpleNamespace(
        id=21, employee_no="E001", display_name="张三", company_org=None, department="旧一级部门", department_2=None,
        department_3=None, department_4=None, department_5=None, organization_ref="旧一级部门",
        direct_supervisor_employee_no="E009", direct_supervisor_source_value=None, hrbp_employee_no=None,
        employee_type=None, employment_status=None, job_family="技术", job_category=None,
        standard_position=None, position_level="P5", hire_date=None, departure_date=None,
        is_manually_maintained=False,
    )
    snapshot = SimpleNamespace(id=11, cycle_ref="cycle:test")
    others = [
        person,
        SimpleNamespace(employee_no="E002", display_name="李四"),
        SimpleNamespace(employee_no="E009", display_name="王九"),
    ]

    class RosterRow:
        employee_no = "E001"
        display_name = "张三"
        job_family = "产品"
        job_category = None
        standard_position = None
        position_level = "P6"
        company_org = None
        department = "新一级部门"
        department_2 = None
        department_3 = None
        department_4 = None
        department_5 = None
        direct_supervisor_source_value = "李四"
        hrbp_source_value = None
        employee_type = None
        employment_status = None
        hire_date = None
        departure_date = None

    cycle = SimpleNamespace(cycle_ref="cycle:test", start_at=datetime.now(timezone.utc) + timedelta(days=-1 if started else 1))

    class _SnapshotResult:
        def scalar_one_or_none(self):
            return snapshot

    class _PeopleResult:
        def scalars(self):
            return others

    from unittest.mock import AsyncMock
    db = _SeqDb([_SnapshotResult(), _PeopleResult(), None, None])
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.rollback = AsyncMock()
    service = PerformanceCycleService.__new__(PerformanceCycleService)
    service.db = db
    recorded: list = []
    service.audit = SimpleNamespace(append_event=lambda event: recorded.append(event))

    async def _fake_roster_inputs(_cycle, **_kwargs):
        return [RosterRow(), SimpleNamespace(employee_no="E002"), SimpleNamespace(employee_no="E009")]

    monkeypatch.setattr(service, "_load_roster_inputs", _fake_roster_inputs)

    changed = await service.update_person_info_from_roster(
        cycle, "E001", ["job_family", "position_level", "direct_supervisor", "department"],
        actor_type="PORTAL_USER", actor_id=7,
    )

    fields = {entry["field"] for entry in changed}
    assert fields == {"job_family", "position_level", "direct_supervisor_employee_no", "department", "organization_ref"}
    assert person.job_family == "产品"
    assert person.position_level == "P6"
    assert person.direct_supervisor_employee_no == "E002"
    assert person.department == "新一级部门"
    assert person.is_manually_maintained is True
    assert db.committed is True
    assert recorded and recorded[0].event_type == "PERFORMANCE_CYCLE_PEOPLE_INFO_UPDATED"
    db.refresh.assert_awaited_once_with(person, with_for_update=True)
    db.flush.assert_awaited_once()
    db.rollback.assert_not_awaited()


async def test_update_person_info_rejects_unknown_dimensions_and_bulk_paths_remain_closed():
    cycle = SimpleNamespace(cycle_ref="cycle:test", start_at=datetime.now(timezone.utc) - timedelta(days=1))
    service = PerformanceCycleService.__new__(PerformanceCycleService)
    with pytest.raises(CycleValidationError, match="不支持更新的信息维度"):
        await service.update_person_info_from_roster(cycle, "E001", ["salary"], actor_type="PORTAL_USER", actor_id=7)
    with pytest.raises(CycleValidationError, match="已开始"):
        await service.refresh_people(cycle, actor_type="PORTAL_USER", actor_id=7, reason="refresh")
    with pytest.raises(CycleValidationError, match="已开始"):
        await service.update_people_manually(cycle, [], actor_type="PORTAL_USER", actor_id=7, reason="manual")


@pytest.mark.parametrize("offset", [-1, 0])
async def test_leaver_edit_uses_locked_original_start_and_rejects_same_request_delay(offset, monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from app.performance import cycle_service

    now = datetime(2026, 11, 6, tzinfo=timezone.utc)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)
    monkeypatch.setattr(cycle_service, "datetime", Clock)
    cycle = SimpleNamespace(
        **PerformanceCycleService._normalize_payload(_payload(start_at=now + timedelta(seconds=offset), end_at=now + timedelta(days=30))),
        id=1, cycle_ref="cycle:locked", language="zh-CN", status="LOCKED", lock_at=None, leaver_start_date=None, leaver_end_date=None,
    )
    stale = SimpleNamespace(id=1, start_at=now + timedelta(days=5))
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: cycle)), commit=AsyncMock())
    service = PerformanceCycleService(db)
    service.audit.append_event = Mock()
    with pytest.raises(CycleValidationError, match="不能修改离职人员参评范围"):
        await service.update_cycle(stale, {"start_at": now + timedelta(days=1), "leaver_enabled": True, "leaver_start_date": now.date(), "leaver_end_date": now.date()}, actor_type="PORTAL_USER", actor_id=7)
    assert cycle.start_at == now + timedelta(seconds=offset)
    assert cycle.leaver_enabled is False
    statement = db.execute.call_args.args[0]
    assert statement._for_update_arg is not None
    assert statement.get_execution_options()["populate_existing"] is True
    db.commit.assert_not_awaited()
    service.audit.append_event.assert_not_called()


@pytest.mark.parametrize("deadline_fields,expected", [
    ({"pre_lock_adjust_until": datetime(2026, 12, 1, 4, 30, tzinfo=timezone.utc)}, "2026-12-01T04:30:00Z"),
    ({"pre_lock_adjust_until": datetime(2026, 12, 1, 12, 30, tzinfo=timezone(timedelta(hours=8)))}, "2026-12-01T04:30:00Z"),
    ({"pre_lock_adjust_until": None}, None),
    ({}, None),
])
def test_cycle_summary_preserves_adjustment_deadline_in_responses(deadline_fields, expected):
    from app.performance.cycles_router import CyclePage, _summary

    cycle = SimpleNamespace(
        **PerformanceCycleService._normalize_payload(_payload(
            lock_rule="SCHEDULED", pre_lock_sync_mode="AUTO_DAILY", **deadline_fields,
        )),
        id=1, cycle_ref="cycle:test", language="zh-CN", status="DRAFT",
        lock_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        leaver_start_date=None, leaver_end_date=None,
    )
    summary = _summary(cycle, 1, 1, [])
    assert summary.model_dump(mode="json")["pre_lock_adjust_until"] == expected
    page = CyclePage(items=[summary], total=1, page=1, page_size=20)
    assert page.model_dump(mode="json")["items"][0]["pre_lock_adjust_until"] == expected


def test_cycle_summary_reports_real_template_references_and_start_boundary():
    from app.performance.cycles_router import _summary
    cycle = SimpleNamespace(**PerformanceCycleService._normalize_payload(_payload()), id=1, cycle_ref="cycle:test", language="zh-CN", status="LOCKED", lock_at=None, leaver_start_date=None, leaver_end_date=None, created_at=datetime(2026, 11, 18, 9, 56, 9, tzinfo=timezone.utc))
    summary = _summary(cycle, 1, 1, [{"template_id": 9, "status": "DRAFT"}, {"template_id": 7, "status": "STARTED"}, {"template_id": 9, "status": "ENDED"}])
    assert summary.created_at == cycle.created_at
    assert summary.model_dump(mode="json")["created_at"] == "2026-11-18T09:56:09Z"
    assert summary.used_template_ids == [7, 9]
    assert summary.leaver_range_editable is False
    assert "已开始" in summary.leaver_range_editable_reason


@pytest.mark.parametrize("fail_flush", [False, True])
async def test_person_info_guard_is_scoped_cleared_and_rolled_back_on_failure(monkeypatch, fail_flush):
    import json
    from unittest.mock import AsyncMock

    person = SimpleNamespace(id=21, employee_no="E001", job_family="旧", is_manually_maintained=False)
    snapshot = SimpleNamespace(id=11)
    calls = []
    class Db:
        committed = False
        async def execute(self, statement, params=None):
            if params is not None:
                calls.append(params["guard"])
                return None
            entity = statement.column_descriptions[0]["entity"]
            from app.performance.models import PerformanceAuthorizationSnapshot
            return SimpleNamespace(scalar_one_or_none=lambda: snapshot) if entity is PerformanceAuthorizationSnapshot else SimpleNamespace(scalars=lambda: [person])
        refresh = AsyncMock()
        flush = AsyncMock(side_effect=RuntimeError("flush failed") if fail_flush else None)
        rollback = AsyncMock()
        async def commit(self):
            self.committed = True
    db = Db()
    service = PerformanceCycleService(db)
    events = []
    service.audit = SimpleNamespace(append_event=events.append)
    monkeypatch.setattr(service, "_load_roster_inputs", AsyncMock(return_value=[SimpleNamespace(employee_no="E001", job_family="新")]))
    call = service.update_person_info_from_roster(SimpleNamespace(cycle_ref="cycle:test"), "E001", ["job_family"], actor_type="PORTAL_USER", actor_id=7)
    if fail_flush:
        with pytest.raises(RuntimeError, match="flush failed"):
            await call
        db.rollback.assert_awaited_once()
        assert not db.committed
    else:
        await call
        assert db.committed
        assert calls[-1] == ""
    assert json.loads(calls[0]) == {"snapshot_id": 11, "person_id": 21, "fields": ["job_family", "is_manually_maintained"]}
    assert service._load_roster_inputs.call_args.kwargs["include_excluded_leavers"] is True


def test_person_info_migration_restores_strict_guard_on_downgrade():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).parents[1] / "alembic/versions/0294_performance_person_info_update_guard.py"
    spec = importlib.util.spec_from_file_location("person_info_guard", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    statements = []
    migration.op = SimpleNamespace(execute=statements.append)
    migration.upgrade()
    assert migration.revision == "0294_pm_person_info_guard"
    assert migration.down_revision == "0293_performance_calibration_revocation"
    assert "guard->>'snapshot_id' = OLD.snapshot_id::text" in statements[0]
    assert "guard->>'person_id' = OLD.id::text" in statements[0]
    assert "allowed_fields <@ dimension_fields" in statements[0]
    assert "TG_OP IN ('INSERT', 'DELETE')" in statements[0]
    migration.downgrade()
    assert "person_info_update" not in statements[1]
    assert "live_employment_status', 'updated_at'" in statements[1]


@pytest.mark.postgres_acceptance
async def test_person_info_guard_postgres_roundtrip_and_transaction_isolation():
    import importlib.util
    import json
    from pathlib import Path
    from uuid import uuid4
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    from app.core.config import get_settings

    async def rejected_local(connection, sql):
        with pytest.raises(Exception):
            async with connection.begin_nested():
                await connection.execute(text(sql))
    schema = "test_person_guard_" + uuid4().hex
    engine = create_async_engine(get_settings().db_url_async, poolclass=NullPool)
    spec = importlib.util.spec_from_file_location("person_guard_pg", Path(__file__).parents[1] / "alembic/versions/0294_performance_person_info_update_guard.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = create_async_engine(get_settings().db_url_async, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with scoped.begin() as conn:
            await conn.execute(text("CREATE TABLE performance_authorization_snapshots(id bigint PRIMARY KEY,status text)"))
            await conn.execute(text("CREATE TABLE performance_authorization_snapshot_people(id bigint PRIMARY KEY,snapshot_id bigint,employee_no text,job_family text,department text,live_employment_status text,is_manually_maintained boolean,updated_at timestamptz)"))
            await conn.execute(text("INSERT INTO performance_authorization_snapshots VALUES (1,'LOCKED'),(2,'DRAFT')"))
            await conn.execute(text("INSERT INTO performance_authorization_snapshot_people VALUES (21,1,'E001','old','old','active',false,now()),(22,1,'E002','old','old','active',false,now())"))
            def apply(connection, action):
                migration.op = Operations(MigrationContext.configure(connection))
                getattr(migration, action)()
            await conn.run_sync(apply, "upgrade")
            await conn.execute(text("CREATE TRIGGER guard BEFORE INSERT OR UPDATE OR DELETE ON performance_authorization_snapshot_people FOR EACH ROW EXECUTE FUNCTION performance_guard_snapshot_person_mutation()"))
            async def rejected(sql, params=None):
                with pytest.raises(Exception):
                    async with conn.begin_nested():
                        await conn.execute(text(sql), params or {})
            await rejected("UPDATE performance_authorization_snapshot_people SET job_family='blocked' WHERE id=21")
            await conn.execute(text("SELECT set_config('performance.person_info_update',:guard,true)"), {"guard": json.dumps({"snapshot_id": 1, "person_id": 21, "fields": ["job_family", "is_manually_maintained"]})})
            await conn.execute(text("UPDATE performance_authorization_snapshot_people SET job_family='new',is_manually_maintained=true WHERE id=21"))
            await rejected("UPDATE performance_authorization_snapshot_people SET job_family='blocked' WHERE id=22")
            await rejected("UPDATE performance_authorization_snapshot_people SET department='blocked' WHERE id=21")
            await rejected("UPDATE performance_authorization_snapshot_people SET employee_no='blocked' WHERE id=21")
            await rejected("UPDATE performance_authorization_snapshot_people SET snapshot_id=2 WHERE id=21")
            await rejected("DELETE FROM performance_authorization_snapshot_people WHERE id=21")
            await rejected("INSERT INTO performance_authorization_snapshot_people(id,snapshot_id) VALUES(23,1)")
        async with scoped.begin() as conn:
            assert not (await conn.execute(text("SELECT current_setting('performance.person_info_update',true)"))).scalar()
            await rejected_local(conn, "UPDATE performance_authorization_snapshot_people SET job_family='blocked' WHERE id=21")
            assert (await conn.execute(text("SELECT job_family FROM performance_authorization_snapshot_people WHERE id=21"))).scalar() == "new"
            await conn.run_sync(apply, "downgrade")
            await conn.execute(text("SELECT set_config('performance.person_info_update',:guard,true)"), {"guard": json.dumps({"snapshot_id": 1, "person_id": 21, "fields": ["job_family"]})})
            await rejected_local(conn, "UPDATE performance_authorization_snapshot_people SET job_family='blocked' WHERE id=21")
            await conn.run_sync(apply, "upgrade")
            await conn.execute(text("SELECT set_config('performance.person_info_update','',true)"))
            with pytest.raises(RuntimeError, match="rollback guard"):
                async with conn.begin_nested():
                    await conn.execute(text("SELECT set_config('performance.person_info_update',:guard,true)"), {"guard": json.dumps({"snapshot_id": 1, "person_id": 21, "fields": ["job_family"]})})
                    await conn.execute(text("UPDATE performance_authorization_snapshot_people SET job_family='rolled_back' WHERE id=21"))
                    raise RuntimeError("rollback guard")
            assert not (await conn.execute(text("SELECT current_setting('performance.person_info_update',true)"))).scalar()
            assert (await conn.execute(text("SELECT job_family FROM performance_authorization_snapshot_people WHERE id=21"))).scalar() == "new"
            await rejected_local(conn, "UPDATE performance_authorization_snapshot_people SET job_family='blocked' WHERE id=21")
            await conn.execute(text("UPDATE performance_authorization_snapshot_people SET live_employment_status='left' WHERE id=21"))
    finally:
        await scoped.dispose()
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


def _review_relation_file(*data, mutate=None):
    from io import BytesIO
    from openpyxl import load_workbook
    from app.performance.review_relations_workbook import build_template

    workbook = load_workbook(BytesIO(build_template()))
    for row in data:
        workbook.active.append(row)
    if mutate:
        mutate(workbook.active)
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


@pytest.mark.parametrize(("kind", "expected"), [
    ("formula", "第 4 行不能包含公式"),
    ("column", "第 4 行：模板仅允许 12 列"),
    ("header", "第 3 行"),
    ("numeric", "第 4 行：E 列"),
    ("external", "外部链接"),
    ("empty", "没有可导入"),
])
def test_review_relation_workbook_validation(kind, expected):
    from app.performance.review_relations_workbook import ReviewRelationWorkbookError, parse_upload

    def mutate(sheet):
        if kind == "external":
            sheet["A4"].hyperlink = "https://example.invalid"
        elif kind == "empty":
            sheet.delete_rows(4)
        else:
            address, value = {
                "formula": ("A4", "=1+1"), "column": ("M4", "多余"),
                "header": ("B3", "修改"), "numeric": ("E4", 123),
            }[kind]
            sheet[address] = value

    data = _review_relation_file(["项目", None, None, None, "001", None, None, None, None, "002"], mutate=mutate)
    with pytest.raises(ReviewRelationWorkbookError, match=expected):
        parse_upload(data, "上传.xlsx")


@pytest.mark.asyncio
async def test_review_relations_http_roundtrip_atomicity_and_legacy_contract(monkeypatch):
    from unittest.mock import AsyncMock
    from io import BytesIO
    from urllib.parse import unquote
    from openpyxl import load_workbook
    import httpx
    from fastapi import FastAPI
    from sqlalchemy import JSON, Integer, create_engine, func, select
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from app.performance import cycles_router, models
    from app.performance.auth_context import PerformanceAccessContext
    from app.users.models import User

    engine = create_engine("sqlite://")
    metadata = MetaData()

    def clone(model):
        return Table(model.__tablename__, metadata, *(Column(
            c.name, Integer() if c.primary_key else JSON() if isinstance(c.type, JSONB) else c.type,
            primary_key=c.primary_key,
            server_default=func.now() if c.name == "event_at" else None,
        ) for c in model.__table__.columns))

    cycles, snapshots, people, mappings, details, audits, projects, users, links = [clone(model) for model in (
        models.PerformanceCycle, models.PerformanceAuthorizationSnapshot, models.PerformanceAuthorizationSnapshotPerson,
        models.PerformanceCycleProjectManager, models.PerformanceCycleReviewRelationDetail, models.PerformanceAuditEvent,
        models.PerformanceProject, User, models.PerformanceIdentityLink,
    )]
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(cycles.insert(), [{"id": n, "cycle_ref": f"cycle:{n}"} for n in (1, 2)])
        conn.execute(snapshots.insert(), [{"id": n, "cycle_ref": f"cycle:{n}"} for n in (1, 2)])
        conn.execute(people.insert(), [
            {"id": n, "snapshot_id": cycle, "employee_no": number, "display_name": name, "portal_user_id": uid, "is_manually_maintained": False}
            for n, (cycle, number, name, uid) in enumerate([
                (1, "001", "快照成员", 11), (1, "002", "快照上级", None), (1, "003", "其他上级", None),
                (1, "004", "旧关系成员", None), (1, "005", "未导入成员", None),
                (2, "101", "其他周期员工", 21), (2, "001", "其他周期同工号", None),
            ], 1)
        ])
        conn.execute(users.insert(), [
            {"id": 11, "email": "member@example.invalid", "feishu_user_id": "member-user", "is_active": True},
            {"id": 12, "email": "manager@example.invalid", "feishu_user_id": "manager-user", "is_active": True},
            {"id": 21, "email": "other@example.invalid", "feishu_user_id": "other-user", "is_active": True},
        ])
        conn.execute(links.insert(), {"id": 1, "portal_user_id": 12, "employee_no": "002", "is_active": True})
        conn.execute(mappings.insert(), {"id": 1, "cycle_ref": "cycle:1", "target_employee_no": "004", "manager_employee_no": "002"})

    writes = []

    class TestSession:
        def __init__(self, db):
            self.db = db
            self.add = db.add

        async def scalar(self, statement):
            if statement._for_update_arg is not None:
                writes.append(str(statement.compile(dialect=postgresql.dialect())))
            return self.db.scalar(statement)

        async def execute(self, *args, **kwargs):
            return self.db.execute(*args, **kwargs)

        async def get(self, *args, **kwargs):
            return self.db.get(*args, **kwargs)

        async def scalars(self, *args, **kwargs):
            return self.db.scalars(*args, **kwargs)

        async def flush(self):
            self.db.flush()

        async def commit(self):
            self.db.commit()

    async def session():
        with Session(engine, autoflush=False, expire_on_commit=False) as db:
            yield TestSession(db)

    app = FastAPI()
    app.include_router(cycles_router.router, prefix="/api/v1")
    app.dependency_overrides[cycles_router.get_session] = session
    permissions = ("performance.projects.manage",)
    viewer_no = "IMPORTER"
    app.dependency_overrides[cycles_router.get_performance_access_context] = lambda: PerformanceAccessContext(
        subject_type="PORTAL_USER", subject_id=11, display_name="导入人", account_type=None, effective_employee_no=viewer_no,
        portal_entry_permissions=("performance.admin",), role_grants=(), permission_codes=permissions,
    )
    avatars = AsyncMock(return_value={
        "001": {"avatar_url": "https://example.invalid/member.png", "avatar_fallback_text": "王"},
        "002": {"avatar_url": "https://example.invalid/manager.png", "avatar_fallback_text": "李"},
    })
    monkeypatch.setattr("app.people_avatar.load_avatar_fields", avatars)
    root = "/api/v1/performance/cycles/1/review-relations"
    other_cycle = root.replace("/1/", "/2/")
    valid = _review_relation_file(
        ["平台", "Platform", "研发", "忽略上传姓名", "001", "unused@example.invalid", None, "直属", "忽略上传姓名", "002"],
        [None, "=literal", None, None, None, "member@example.invalid", None, None, None, None, None, "manager-user"],
        mutate=lambda sheet: setattr(sheet["B5"], "data_type", "s"),
    )

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        async def submit(content, url=root, filename="导入.xlsx"):
            return await client.post(f"{url}/import", files={"file": (filename, content)})

        for route in ("", "/export", "/template", "/logs"):
            assert (await client.get(root + route)).status_code == 403
        assert (await submit(valid)).status_code == 403
        permissions = ("performance.cycles.manage",)
        for route in ("", "/export", "/template", "/logs"):
            assert (await client.get(root.replace("/1/", "/9/") + route)).status_code == 404
        assert (await submit(valid, root.replace("/1/", "/9/"))).status_code == 404
        invalid = await client.get(root, params={"page_size": 101})
        assert invalid.status_code == 422 and isinstance(invalid.json()["detail"], str)
        invalid = await client.post(f"{root}/import")
        assert invalid.status_code == 422 and isinstance(invalid.json()["detail"], str)
        avatars.assert_not_awaited()
        initial = (await client.get(root)).json()
        assert initial["total"] == 1 and initial["items"][0]["project_name_zh"] is None
        assert not any(key.startswith("member_avatar_") for key in initial["items"][0])
        assert initial["items"][0]["manager_avatar_fallback_text"] == "李"
        avatars.reset_mock()
        assert initial["can_import"]
        response = await client.get(f"{root}/template")
        sheet = load_workbook(BytesIO(response.content)).active
        assert sheet.max_row == 3 and sheet.max_column == 12
        assert {str(merge) for merge in sheet.merged_cells.ranges} == {"A1:L1", "A2:B2", "C2:G2", "H2:L2"}
        assert sheet["A1"].value.startswith("填写须知：\n1.")
        assert "不参与绩效任务派发" in sheet["A1"].value and "整批拒绝导入并提示行号" in sheet["A1"].value
        assert [sheet[cell].value for cell in ("A2", "C2", "H2", "E3", "L3")] == ["业务项目", "项目成员", "直属项目上级", "工号*", "用户 ID*"]
        assert sheet.column_dimensions["E"].number_format == "@"
        for _ in range(2):
            response = await submit(valid)
            assert response.status_code == 200, response.text
            assert response.json() == {"imported_count": 2}
        assert writes and all("performance_cycles" in sql and "FOR UPDATE" in sql for sql in writes)
        avatars.assert_not_awaited()
        first_page = (await client.get(root, params={"page_size": 1})).json()
        assert first_page["total"] == 3
        avatars.assert_awaited_once()
        assert avatars.await_args.kwargs == {"employee_nos": {"001", "002"}, "portal_user_ids": set()}
        for role, number in (("member", "001"), ("manager", "002")):
            for key, value in avatars.return_value[number].items():
                assert first_page["items"][0][f"{role}_{key}"] == value
        filtered = (await client.get(root, params={"member": "001", "manager": "002", "page_size": 1})).json()
        assert filtered["total"] == 2 and len(filtered["items"]) == 1
        assert filtered["items"][0]["member_name"] == "快照成员" and filtered["items"][0]["manager_name"] == "快照上级"
        assert {option["value"] for option in filtered["options"]["members"]} == {"001", "004"}
        projects_options = filtered["options"]["projects"]
        chosen = next(option["value"] for option in projects_options if option["label"] == "平台 / Platform")
        params = {"project": chosen, "member": "001", "manager": "002"}
        assert (await client.get(root, params=params)).json()["total"] == 1
        assert (await client.get(root, params={**params, "manager": "003"})).json()["total"] == 0
        assert (await client.get(root, params={"page": 2, "page_size": 1})).json()["items"][0]["project_name_en"] == "=literal"
        avatars.reset_mock()
        response = await client.get(f"{root}/export", params={"member": "001", "page_size": 1})
        assert "直属项目上级评估关系.xlsx" in unquote(response.headers["content-disposition"])
        sheet = load_workbook(BytesIO(response.content)).active
        assert list(sheet.values) == [
            ("项目名称_简体中文", "项目名称_英文", "成员姓名", "成员工号", "成员角色", "项目上级姓名", "项目上级工号", "项目上级角色"),
            ("平台", "Platform", "快照成员", "001", "研发", "快照上级", "002", "直属"),
            (None, "=literal", "快照成员", "001", None, "快照上级", "002", None),
        ]
        assert sheet["D2"].data_type == sheet["G2"].data_type == sheet["B3"].data_type == "s"
        exact = await client.get(f"{root}/export", params=params)
        assert load_workbook(BytesIO(exact.content)).active.max_row == 2
        empty = await client.get(f"{other_cycle}/export")
        assert load_workbook(BytesIO(empty.content)).active["A1"].value is None
        assert (await client.get(other_cycle)).json()["options"] == {"projects": [], "members": [], "managers": []}
        avatars.assert_not_awaited()
        viewer_no = "001"
        hidden = (await client.get(root)).json()
        assert hidden["total"] == 1 and hidden["items"][0]["member_employee_no"] == "004"
        assert {option["value"] for option in hidden["options"]["members"]} == {"004"}
        hidden_file = await client.get(f"{root}/export", params={"member": "001"})
        assert load_workbook(BytesIO(hidden_file.content)).active["A1"].value is None
        assert (await submit(valid)).status_code == 403
        viewer_no = "IMPORTER"

        def relate(project, member, manager):
            return [project, None, None, None, member, None, None, None, None, manager]

        conflict = await submit(_review_relation_file(relate("A", "005", "002"), [None], [None], relate("B", "005", "003")))
        assert conflict.status_code == 422 and "第 7 行" in conflict.json()["detail"] and "第 4 行" in conflict.json()["detail"]
        conflict = await submit(_review_relation_file(relate("A", "005", "002"), relate("B", "001", "003")))
        assert conflict.status_code == 422 and "第 5 行" in conflict.json()["detail"]
        invalid = await submit(_review_relation_file(relate("A", "005", "005")))
        assert invalid.status_code == 422 and "第 4 行" in invalid.json()["detail"]
        invalid = await submit(_review_relation_file(["A", None, None, None, None, "other@example.invalid", None, None, None, "002"]))
        assert invalid.status_code == 422 and "无法唯一匹配" in invalid.json()["detail"]
        with engine.begin() as conn:
            conn.execute(links.insert(), {"id": 2, "portal_user_id": 11, "employee_no": "004", "is_active": True})
        invalid = await submit(valid)
        assert invalid.status_code == 422 and "第 5 行" in invalid.json()["detail"] and "无法唯一匹配" in invalid.json()["detail"]
        with engine.begin() as conn:
            conn.execute(links.delete().where(links.c.id == 2))
        invalid = await submit(valid, filename="旧表.xls")
        assert invalid.status_code == 422 and ".xlsx" in invalid.json()["detail"]
        invalid = await submit(b"x" * (6 * 1024 * 1024))
        assert invalid.status_code == 422 and "5 MB" in invalid.json()["detail"]
        assert (await client.get(root)).json()["total"] == 3
        assert (await client.get(root, params={"member": "005"})).json()["total"] == 0
        history = (await client.get(f"{root}/logs", params={"page_size": 1})).json()
        assert history["total"] == 2 and len(history["items"]) == 1
        assert history["items"][0]["filename"] == "导入.xlsx" and history["items"][0]["result"] == "成功"
        assert history["items"][0]["imported_by"] == "导入人" and history["items"][0]["imported_at"]
        assert (await client.get(f"{other_cycle}/logs")).json() == {"items": [], "total": 0}

        patch = root.replace("/review-relations", "/people/project-managers")
        response = await client.patch(patch, json={"reason": "旧入口更正", "people": [{"target_employee_no": "001", "manager_employee_no": "003"}]})
        assert response.status_code == 200, response.text
        updated = (await client.get(root, params={"member": "001"})).json()["items"]
        assert len(updated) == 1 and updated[0]["manager_employee_no"] == "003"
        assert all(updated[0][field] is None for field in ("project_name_zh", "project_name_en", "member_role", "manager_role"))
        assert (await client.get(f"{root}/logs", params={"page_size": 1})).json() == history
        for project_status in ("STARTING", "STARTED"):
            with engine.begin() as conn:
                conn.execute(projects.delete())
                conn.execute(projects.insert(), {"id": 1, "cycle_ref": "cycle:1", "status": project_status})
            assert (await client.get(root)).json()["can_import"] is False
            assert (await submit(_review_relation_file(relate("A", "005", "002")))).status_code == 409
    with engine.connect() as conn:
        assert conn.execute(select(mappings.c.target_employee_no).order_by(mappings.c.target_employee_no)).scalars().all() == ["001", "004"]
        assert conn.execute(select(func.count()).select_from(details)).scalar_one() == 0
        assert conn.execute(select(func.count()).select_from(audits)).scalar_one() == 3
    engine.dispose()


def test_people_notification_uses_beijing_slots_and_respects_enablement():
    from app.performance.notification_people import _late_feedback_slot, digest_window

    morning = datetime(2026, 1, 9, 3, tzinfo=timezone.utc)
    evening = datetime(2026, 1, 9, 11, tzinfo=timezone.utc)
    enabled = evening - timedelta(hours=4)
    assert digest_window(evening - timedelta(seconds=1), enabled) is None
    assert digest_window(evening, enabled) == (enabled, evening)
    assert digest_window(evening + timedelta(minutes=30), enabled) is None
    assert digest_window(evening, evening) is None
    assert _late_feedback_slot(morning - timedelta(seconds=1)) == morning
    assert _late_feedback_slot(morning) == morning + timedelta(days=1)


@pytest.mark.asyncio
async def test_member_digest_uses_formal_business_actor_without_replaying_legacy_switches(monkeypatch):
    from unittest.mock import AsyncMock

    from sqlalchemy.dialects.postgresql import dialect

    from app.performance import notification_people as notices

    now = datetime(2026, 12, 14, 11, tzinfo=timezone.utc)
    project = SimpleNamespace(id=10, cycle_ref="C10", name="年度项目", administrator_employee_nos=["Admin", "Denied"])
    effective_actor = {"business_actor_type": "EMPLOYEE", "business_actor_ref": "E1"}
    direct = SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1", employee_no="M1",
        event_type="PROJECT_REVIEWEE_ADDED", after_state={"project_id": 10, "display_name": "正常成员"})
    switched = SimpleNamespace(actor_type="PORTAL_USER", actor_ref="17", employee_no="M2",
        event_type="PROJECT_REVIEWEE_REMOVED", after_state={"project_id": 10, "display_name": "切换成员",
            "identity_switch": {**effective_actor, "formal_notifications": True}})
    legacy = SimpleNamespace(**{**vars(switched), "employee_no": "M3", "after_state": {"project_id": 10,
        "display_name": "历史成员", "identity_switch": effective_actor}})
    malformed = SimpleNamespace(**{**vars(switched), "after_state": {"project_id": 10,
        "display_name": "非布尔标记", "identity_switch": {**effective_actor, "formal_notifications": "true"}}})
    actor = SimpleNamespace(employee_no="E1", display_name="业务操作人", portal_user_id=None)
    operator = SimpleNamespace(employee_no="E17", display_name="原操作者", portal_user_id=17)
    db = SimpleNamespace(execute=AsyncMock(side_effect=[
        SimpleNamespace(all=lambda: [(event, project) for event in (direct, switched, legacy, malformed)]),
        SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [actor, operator])),
    ]), scalar=AsyncMock(return_value=1))
    monkeypatch.setattr(notices, "_can_manage", AsyncMock(return_value=True))
    monkeypatch.setattr(notices, "_cycle", AsyncMock(return_value=SimpleNamespace(id=2)))
    monkeypatch.setattr(notices, "confirmed_project_administrator", AsyncMock(side_effect=[True, False]))

    assert await notices.collect_daily_member_changes(db, now, enabled_since=now - timedelta(hours=8)) == 1
    db.scalar.assert_awaited_once()
    queued = db.scalar.await_args.args[0].compile(dialect=dialect()).params
    assert queued["recipient"] == "Admin"
    assert "发生 2 次人员变动" in queued["payload"]["body"]
    assert "业务操作人新增了正常成员" in queued["payload"]["body"]
    assert "业务操作人删除了切换成员" in queued["payload"]["body"]
    assert all(name not in queued["payload"]["body"] for name in ("历史成员", "原操作者", "非布尔标记"))
    assert [ref for _, _, ref in queued["payload"]["card_mentions"]] == ["E1", "M1", "E1", "M2"]
    assert queued["due_at"] == now and queued["expires_at"] == now + timedelta(hours=2)


@pytest.mark.asyncio
@pytest.mark.parametrize("switched", [False, True])
async def test_late_360_source_enqueues_identically_for_first_late_submission(monkeypatch, switched):
    from unittest.mock import AsyncMock

    from sqlalchemy.dialects.postgresql import dialect

    from app.identity_switch.service import SwitchCall, current_switch
    from app.performance import notification_people as notices, projects_router

    now = datetime(2026, 12, 14, 3, tzinfo=timezone.utc)
    deadline = now - timedelta(hours=2)
    task = SimpleNamespace(id=51, task_kind="evaluation", handler_ref="other", submitted_at=deadline)
    node = SimpleNamespace(node_type="evaluation", config={"template": {"executor_role_code": notices.ROLE_REVIEWER_360}})
    project = SimpleNamespace(id=10, status="STARTED")
    db = SimpleNamespace(scalar=AsyncMock(return_value=1))
    monkeypatch.setattr(projects_router, "_task_window", lambda *_args: (None, deadline))
    token = current_switch.set(SwitchCall("s", 17, "E1", "r", "review") if switched else None)
    try:
        await notices.enqueue_late_feedback(db, task, node, project, first_submission=True, actor_ref="E1")
        task.submitted_at = deadline + timedelta(seconds=1)
        await notices.enqueue_late_feedback(db, task, node, project, first_submission=False, actor_ref="E1")
        db.scalar.assert_not_awaited()
        await notices.enqueue_late_feedback(db, task, node, project, first_submission=True, actor_ref="E1")
    finally:
        current_switch.reset(token)
    db.scalar.assert_awaited_once()
    queued = db.scalar.await_args.args[0].compile(dialect=dialect()).params
    assert queued["kind"] == "late_360_feedback_source" and queued["recipient"] == "E1"
    assert queued["due_at"] == now and queued["expires_at"] == now + timedelta(hours=2)
    assert queued["payload"]["guard"] == {"project_id": 10, "source_task": 51, "submitted_at": task.submitted_at.isoformat()}


@pytest.mark.asyncio
async def test_late_360_prior_submission_matches_only_the_employee_business_actor(monkeypatch):
    from unittest.mock import AsyncMock

    from sqlalchemy.dialects.postgresql import dialect

    from app.performance import notification_people as notices, projects_router

    now = datetime(2026, 12, 14, 3, tzinfo=timezone.utc)
    submitted_at = now - timedelta(hours=1)
    project = SimpleNamespace(id=10, cycle_ref="C10")
    task = {"project_id": 10, "cycle_ref": "C10", "member_snapshot_id": 7, "target_employee_no": "M1", "task_kind": "evaluation"}
    source = SimpleNamespace(**task, id=51, node_snapshot_id=20, status="completed")
    target = SimpleNamespace(**task, id=52, node_snapshot_id=21, revoked_at=None, submitted_at=now - timedelta(hours=2))
    source_node = SimpleNamespace(id=20, node_id="360", project_id=10, node_type="evaluation",
        config={"template": {"executor_role_code": notices.ROLE_REVIEWER_360}})
    target_node = SimpleNamespace(id=21, project_id=10)
    db = SimpleNamespace(scalar=AsyncMock(return_value=1))
    monkeypatch.setattr(projects_router, "_task_handler_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(projects_router, "_task_window", lambda *_args: (None, now))
    monkeypatch.setattr(projects_router, "_self_summary_template", AsyncMock(return_value={}))
    monkeypatch.setattr(projects_router, "_viewable_node_reference", lambda *_args: {"node_id": "360"})
    async def reference(*args, viewer_ref):
        if viewer_ref == "R1":
            return {"reviewers": [{"task_id": 51, "reviewer": {"employee_no": "E1", "display_name": "来源"}}]}
        if viewer_ref == "R2":
            return {"visibility": "anonymous", "reviewers": [{"reviewer": {"display_name": "匿名评估人"}}]}
        return {"visibility": "hidden", "reviewers": []}

    visibility = AsyncMock(side_effect=reference)
    monkeypatch.setattr(projects_router, "_reviewer_360_reference", visibility)
    for recipient, expected in [("R3", None), ("R2", (None, None)), ("R1", ("E1", "来源"))]:
        assert await notices._late_feedback_disclosure(db, source, target, target_node, source_node, project, recipient, now, submitted_at) == expected
    compiled = db.scalar.await_args.args[0].compile(dialect=dialect())
    sql = str(compiled)
    assert "NOT ((performance_audit_events.after_state ? %(after_state_1)s))" in sql, sql
    assert "performance_audit_events.actor_type = %(actor_type_1)s AND performance_audit_events.actor_ref = %(actor_ref_1)s" in sql
    assert "OR (performance_audit_events.after_state @> %(after_state_2)s::JSONB)" in sql
    assert compiled.params["after_state_1"] == "identity_switch"
    assert compiled.params["actor_type_1"] == "EMPLOYEE" and compiled.params["actor_ref_1"] == "R1"
    assert compiled.params["after_state_2"] == {"identity_switch": {
        "formal_notifications": True, "business_actor_type": "EMPLOYEE", "business_actor_ref": "R1"}}
    assert compiled.params["event_at_1"] == submitted_at
    db.scalar.return_value = None
    visibility.reset_mock()
    assert await notices._late_feedback_disclosure(db, source, target, target_node, source_node, project, "R1", now, submitted_at) is None
    visibility.assert_not_awaited()


def test_failed_snapshot_notice_uses_local_product_name():
    from app.performance.notification_people import snapshot_reply

    assert snapshot_reply("年度", ["department"], False) == ("人员信息更新失败", "年度 周期内指定人员的部门更新失败，可前往创梦绩效重试。")


@pytest.mark.asyncio
@pytest.mark.parametrize('offset,delivered,expected', [(-1, False, False), (0, False, False), (1, False, False),
                                                      (-1, True, True), (1, True, True), (1440, True, True)])
async def test_360_invite_only_after_last_day_delivery(monkeypatch, offset, delivered, expected):
    from unittest.mock import AsyncMock
    from app.performance import lifecycle_notifications, notification_people as notices

    due = datetime(2026, 1, 9, 10, tzinfo=timezone.utc)
    cycle = SimpleNamespace(id=2, name='年度', start_at=due, end_at=due)
    project = SimpleNamespace(id=10, cycle_ref='C10')
    node = SimpleNamespace(id=20, node_id='feedback')
    task = SimpleNamespace(target_employee_no='E1')
    evaluation = SimpleNamespace(id=6, submitted_at=None, handler_ref='R1', member_snapshot_id=8)
    db = SimpleNamespace(scalar=AsyncMock(return_value=41 if delivered else None))
    monkeypatch.setattr(notices, '_cycle', AsyncMock(return_value=cycle))
    monkeypatch.setattr(notices, '_snapshot_person', AsyncMock(return_value=SimpleNamespace(display_name='邀请人')))
    monkeypatch.setattr(notices, '_latest_member', AsyncMock(return_value=SimpleNamespace(display_name='员工', snapshot_id=8)))
    send = AsyncMock()
    monkeypatch.setattr(lifecycle_notifications, 'enqueue', send)
    await notices.invite_notice(db, project, task, node, SimpleNamespace(actor_ref='I1'), evaluation, due, due + timedelta(minutes=offset))
    assert send.await_count == int(expected)
    if expected:
        args = send.await_args.args
        assert args[1:5] == ('late_360_invite', '6', 'R1', '360° 评估邀请')
        assert '邀请人 邀请你对 员工 进行 360° 评估。\n截止时间：2026-01-09 18:00' in args[5]
        assert args[6] == '/performance/review?cycle_id=2&project_id=10&node=feedback'


@pytest.mark.asyncio
async def test_last_day_360_invite_requires_real_todo_for_same_project_and_stage():
    from unittest.mock import AsyncMock

    from sqlalchemy.dialects.postgresql import dialect

    from app.performance.notification_people import _last_day_todo_sent

    now = datetime(2026, 1, 9, 3, tzinfo=timezone.utc)
    actor = "R1"
    project = SimpleNamespace(id=10, cycle_ref="C10")
    node = SimpleNamespace(id=20)
    db = SimpleNamespace(scalar=AsyncMock(return_value=41))
    assert not await _last_day_todo_sent(db, project, node, actor, now + timedelta(days=1), now)
    db.scalar.assert_not_awaited()
    assert await _last_day_todo_sent(db, project, node, actor, now + timedelta(hours=6), now)
    compiled = db.scalar.await_args.args[0].compile(dialect=dialect())
    assert "@> jsonb_build_array(performance_node_tasks.id)" in str(compiled)
    assert compiled.params["claimed_at_1"] == datetime(2026, 1, 8, 16, tzinfo=timezone.utc)
    assert compiled.params["claimed_at_2"] == datetime(2026, 1, 9, 16, tzinfo=timezone.utc)
    assert compiled.params["claimed_at_3"] == now
    assert {"project_id_1": 10, "node_snapshot_id_1": 20, "cycle_ref_1": "C10",
            "recipient_1": actor, "kind_1": "todo", "status_1": "sent", "outcome_1": "DELIVERED"}.items() <= compiled.params.items()
    db.scalar.return_value = None
    assert not await _last_day_todo_sent(db, project, node, actor, now + timedelta(hours=6), now)


@pytest.mark.asyncio
async def test_late_360_messages_merge_visible_sources_and_choose_first_task_list(monkeypatch):
    from unittest.mock import AsyncMock

    from app.performance import lifecycle_notifications, notification_people as notices

    now = datetime(2026, 1, 9, 3, tzinfo=timezone.utc)
    submitted = (now - timedelta(hours=1)).isoformat()
    project = SimpleNamespace(id=10, cycle_ref="C10", status="STARTED")
    cycle = SimpleNamespace(id=2, name="年度", start_at=now - timedelta(days=10), end_at=now)
    member = SimpleNamespace(id=1, snapshot_id=7, display_name="评估对象")
    source_tasks = {i: SimpleNamespace(id=i, project_id=10, cycle_ref="C10", node_snapshot_id=20,
        member_snapshot_id=7, target_employee_no="E1", task_kind="evaluation", revoked_at=None,
        submitted_at=now - timedelta(hours=1)) for i in (51, 52, 53)}
    source_rows = [SimpleNamespace(due_at=now, recipient="评估人", payload={"guard": {
        "source_task": i, "submitted_at": submitted}}) for i in source_tasks]
    early = SimpleNamespace(id=30, node_id="early", node_order=1)
    later = SimpleNamespace(id=31, node_id="later", node_order=2)
    db = SimpleNamespace(scalar=AsyncMock(return_value=project), get=AsyncMock(
        side_effect=lambda _model, key: source_tasks.get(key, SimpleNamespace(id=20))),
        scalars=AsyncMock(side_effect=[SimpleNamespace(all=lambda: [10]), SimpleNamespace(all=lambda: source_rows)]))
    monkeypatch.setattr(notices, "_cycle", AsyncMock(return_value=cycle))
    monkeypatch.setattr(notices, "_latest_member", AsyncMock(return_value=member))
    monkeypatch.setattr(notices, "_late_feedback_targets", AsyncMock(side_effect=[
        {"R1": (101, later, ("S1", "来源甲"))}, {"R1": (102, early, (None, None))}, {}]))
    enqueue = AsyncMock(return_value=True)
    monkeypatch.setattr(lifecycle_notifications, "enqueue", enqueue)
    assert await notices.collect_late_feedback_notices(db, now) == 1
    args, kwargs = enqueue.await_args
    assert args[1] == "late_360_feedback" and args[3] == "R1"
    assert "评估对象收到来自来源甲的新评价" in args[5] and "评估对象收到 1 条新评价" in args[5]
    assert "评估人" not in args[5]
    assert [(args[5][start:end], ref) for start, end, ref in args[5].mentions] == [
        ("评估对象", "E1"), ("来源甲", "S1"), ("评估对象", "E1")]
    assert args[6] == "/performance/review?cycle_id=2&project_id=10&node=early"
    assert kwargs["guard"]["pairs"] == [[51, 101, submitted], [52, 102, submitted]]
    assert [row.outcome for row in source_rows] == ["MERGED", "MERGED", "NOT_AUTHORIZED"]


@pytest.mark.asyncio
@pytest.mark.parametrize("still_authorized", [True, False])
async def test_dispatch_late_360_rebuilds_body_mentions_and_destination(monkeypatch, still_authorized):
    from unittest.mock import AsyncMock
    from app.integrations.feishu import notification_service, receiver_resolver
    from app.performance import lifecycle_notifications as queue, notification_people as notices, projects_router as shared

    now = datetime.now(timezone.utc)
    stamp = (now - timedelta(hours=1)).isoformat()
    project = SimpleNamespace(id=10, cycle_ref="C10", status="STARTED")
    cycle = SimpleNamespace(id=2, name="年度", start_at=now, end_at=now)
    source_node = SimpleNamespace(id=20, project_id=10, node_id="360", node_type="evaluation",
        config={"template": {"executor_role_code": notices.ROLE_REVIEWER_360}})
    target_node = SimpleNamespace(id=31, project_id=10, node_id="later", node_order=2)
    task = dict(project_id=10, cycle_ref="C10", member_snapshot_id=7, target_employee_no="M1",
        task_kind="evaluation", status="completed", submitted_at=now - timedelta(hours=2), revoked_at=None)
    target = SimpleNamespace(**task, id=102, node_snapshot_id=31)
    sources = {i: SimpleNamespace(**task, id=i, node_snapshot_id=20) for i in (51, 52)}
    row = SimpleNamespace(kind="late_360_feedback", recipient="R1", status="dispatching", event_key="late",
        expires_at=now + timedelta(hours=1), payload={"title": "360", "body": "原实名甲、原实名乙",
            "card_mentions": [[0, 4, "S1"], [5, 9, "S2"]], "path": "/performance/review?node=early",
            "guard": {"type": "people:late_360", "project_id": 10, "pairs": [[51, 101, stamp], [52, 101, stamp]]}})
    objects = {notices.PerformanceProject: {10: project}, notices.PerformanceNodeTask: sources,
        notices.PerformanceProjectNodeSnapshot: {20: source_node}}
    log = SimpleNamespace(result_snapshot=[{"message_id": "simulated"}])
    db = SimpleNamespace(get=AsyncMock(side_effect=lambda model, key, **_: objects.get(model, {}).get(key)
        if model in objects else None if model is queue.PerformanceNotificationSetting else log),
        scalar=AsyncMock(side_effect=[row, 1, 1] if still_authorized else [row]), flush=AsyncMock(),
        execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [(target, target_node)])))
    monkeypatch.setattr(notices, "_cycle", AsyncMock(return_value=cycle))
    monkeypatch.setattr(notices, "_latest_member", AsyncMock(return_value=SimpleNamespace(snapshot_id=7, display_name="对象")))
    monkeypatch.setattr(shared, "_task_handler_allowed", AsyncMock(return_value=still_authorized))
    monkeypatch.setattr(shared, "_task_window", lambda *_: (None, now + timedelta(days=1)))
    monkeypatch.setattr(shared, "_self_summary_template", AsyncMock(return_value={}))
    monkeypatch.setattr(shared, "_viewable_node_reference", lambda *_: {"node_id": "360"})
    visibility = AsyncMock(side_effect=[{"visibility": "hidden", "reviewers": []},
        {"visibility": "anonymous", "reviewers": [{"reviewer": {"display_name": "匿名评估人"}}]}])
    monkeypatch.setattr(shared, "_reviewer_360_reference", visibility)
    monkeypatch.setattr(queue, "performance_notice_url", lambda path: "https://example.invalid" + path)
    monkeypatch.setattr(receiver_resolver, "performance_notification_config", AsyncMock(return_value=object()))
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value="normal"))
    send = AsyncMock(return_value=SimpleNamespace(log_id=1, errors=[]))
    monkeypatch.setattr(notification_service, "send_notification", send)

    count, _ = await queue.dispatch_notifications(db, [1], 7)
    if not still_authorized:
        assert count == 0 and row.status == "skipped"
        visibility.assert_not_awaited()
        send.assert_not_awaited()
        return
    assert count == 1 and row.status == "sent"
    send.assert_awaited_once()
    body = send.await_args.args[1]["body"]
    assert "对象收到 1 条新评价" in body and "原实名" not in body
    assert [(body[a:b], ref) for a, b, ref in send.await_args.kwargs["card_mentions"]] == [("对象", "M1")]
    assert row.payload["guard"]["pairs"] == [[52, 102, stamp]]
    assert row.payload["path"] == "/performance/review?cycle_id=2&project_id=10&node=later"


@pytest.mark.asyncio
async def test_hrbp_notification_revalidates_scope_and_landing_permission(monkeypatch):
    from unittest.mock import AsyncMock

    from app.performance import notification_people as notices

    db = SimpleNamespace(scalar=AsyncMock(), get=AsyncMock(return_value=SimpleNamespace(id=2)))
    guard = {"type": "people:hrbp", "cycle_ref": "C2", "cycle_id": 2, "active": True,
        "scope": ["研发"], "invisible_people": [], "requires_team": True}
    team = AsyncMock(return_value=True)
    monkeypatch.setattr(notices, "_has_hrbp_team", team)
    db.scalar.return_value = SimpleNamespace(scope=["研发"], invisible_people=["E1"])
    assert not await notices.guard_allows(db, "R1", guard)
    team.assert_not_awaited()
    db.scalar.return_value.invisible_people = []
    assert await notices.guard_allows(db, "R1", guard)
    team.return_value = False
    assert not await notices.guard_allows(db, "R1", guard)
    db.scalar.return_value = None
    assert not await notices.guard_allows(db, "R1", guard)
    assert await notices.guard_allows(db, "R1", {**guard, "active": False, "requires_team": False})
