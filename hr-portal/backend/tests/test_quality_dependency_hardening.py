from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.dialects import postgresql

from app.people_avatar import _refresh_urls
from app.scheduler.engine import SchedulerEngine
from app.scheduler.handlers import get_handler
from app.warehouse.quality_engine import _ENGINE_MAP, execute_quality_rule
from app.warehouse.quality_service import _relation_dependency_tables


def test_relation_dependency_index_tracks_both_relation_tables():
    rule = SimpleNamespace(rule_type="relation_cardinality", rule_config={"relation_id": 251})
    relation = SimpleNamespace(id=251, left_alias="allocation", right_alias="factor")

    assert _relation_dependency_tables(
        rule, relation, {"allocation": "emp_monthly_allocation", "factor": "dwd_factor"}
    ) == {"emp_monthly_allocation", "dwd_factor"}


def test_relation_dependency_index_ignores_nonmatching_rule():
    rule = SimpleNamespace(rule_type="relation_cardinality", rule_config={"relation_id": 252})
    relation = SimpleNamespace(id=251, left_alias="left", right_alias="right")

    assert _relation_dependency_tables(rule, relation, {"left": "a", "right": "b"}) == set()


class _SessionContext:
    def __init__(self, db):
        self.db = db

    async def __aenter__(self):
        return self.db

    async def __aexit__(self, *args):
        return False


class _InternalJobDb:
    def __init__(self):
        self.statements = []
        self.commits = 0

    async def execute(self, statement):
        self.statements.append(statement)

    async def commit(self):
        self.commits += 1


@pytest.mark.asyncio
async def test_internal_quality_queue_creation_is_atomic_upsert():
    db = _InternalJobDb()
    engine = SchedulerEngine(lambda: _SessionContext(db))

    await engine._ensure_internal_jobs()

    assert db.commits == 1
    assert len(db.statements) == 9
    sql = "\n".join(
        str(statement.compile(dialect=postgresql.dialect()))
        for statement in db.statements
    )
    assert sql.count("ON CONFLICT (kind, business_id) DO NOTHING") == 9
    jobs = {params["kind"]: params for statement in db.statements if (params := statement.compile().params)}
    assert list(jobs) == [
        "quality_queue",
        "cost_center_notification_queue",
        "performance_result_opening",
        "performance_reconsideration",
        "performance_comparison",
        "performance_cycle_lifecycle",
        "performance_start_recovery",
        "performance_employment_sync",
        "people_avatar_refresh",
    ]
    assert jobs["performance_cycle_lifecycle"]["cron"] == "*/5 * * * *"
    assert jobs["performance_start_recovery"]["cron"] == "* * * * *"
    assert jobs["performance_employment_sync"]["cron"] == "0 9 * * *"
    assert jobs["people_avatar_refresh"]["cron"] == "*/2 * * * *"
    assert jobs["people_avatar_refresh"]["business_id"] == 0
    assert get_handler("people_avatar_refresh").__name__ == "_handler_people_avatar_refresh"


@pytest.mark.asyncio
async def test_avatar_read_uses_current_roster_and_rejects_an_old_binding(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock, Mock

    from sqlalchemy import Column, MetaData, String, Table, create_engine

    from app import people_avatar as avatar
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import User

    roster = Table("roster", MetaData(), Column("employee_no", String), Column("full_name", String))
    monkeypatch.setattr(avatar, "_roster", lambda: roster)
    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "test_app")
    external = Mock(side_effect=AssertionError("avatar reads must stay local"))
    monkeypatch.setattr(avatar, "get_feishu_client", external)
    users = User.__table__
    links = PerformanceIdentityLink.__table__
    url = "https://image.test/avatar"
    with create_engine("sqlite://").begin() as conn:
        for table in (users, links, roster, avatar._CACHE):
            table.create(conn)
        conn.execute(users.insert().values(id=1, login_name="sample", display_name="Account Alias", password_hash="unused", is_active=True, feishu_user_id="ou_original"))
        conn.execute(links.insert().values(id=1, portal_user_id=1, employee_no="E1", is_active=True))
        conn.execute(roster.insert(), [{"employee_no": "E1", "full_name": " 张三"}, {"employee_no": " E2 ", "full_name": "李四"}])
        conn.execute(avatar._CACHE.insert().values(app_id="test_app", subject_kind="employee", subject_ref="E1",
                     binding_key=avatar._Subject(open_id="ou_original").binding_key, open_id="ou_original",
                     avatar_url=url, next_refresh_at=datetime.now(UTC)))
        db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute))
        fields = await avatar.load_avatar_fields(db, employee_nos=["E1", "E2", "unknown"], portal_user_ids=[1])
        assert fields == {
            "E1": {"avatar_url": url, "avatar_fallback_text": "张"},
            "E2": {"avatar_url": None, "avatar_fallback_text": "李"},
            "unknown": {"avatar_url": None, "avatar_fallback_text": None},
            1: {"avatar_url": url, "avatar_fallback_text": "张"},
        }
        conn.execute(users.update().values(feishu_user_id="ou_new"))
        conn.execute(roster.update().where(roster.c.employee_no == "E1").values(full_name="陈三"))
        for app_id in ("test_app", ""):
            monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", app_id)
            fields = await avatar.load_avatar_fields(db, employee_nos=["E1"], portal_user_ids=[1])
            assert fields["E1"] == fields[1] == {"avatar_url": None, "avatar_fallback_text": "陈"}
    external.assert_not_called()


@pytest.mark.asyncio
async def test_avatar_refresh_queue_only_registers_local_hints(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    from app import people_avatar as avatar

    db = SimpleNamespace(flush=AsyncMock(), execute=AsyncMock(), commit=AsyncMock(), begin_nested=lambda: _SessionContext(None))
    external = Mock(side_effect=AssertionError("queueing a refresh must not call Feishu"))
    monkeypatch.setattr(avatar, "get_feishu_client", external)
    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "")
    await avatar.queue_avatar_refresh(db, ["E1"])
    db.flush.assert_not_awaited()
    db.execute.assert_not_awaited()

    monkeypatch.setattr(avatar.settings, "FEISHU_APP_ID", "test_app")
    await avatar.queue_avatar_refresh(db, ["E1", "E1", "E2", ""])
    db.flush.assert_awaited_once()
    db.execute.assert_awaited_once()
    statement = db.execute.call_args.args[0].compile(dialect=postgresql.dialect())
    assert sorted(value for key, value in statement.params.items() if key.startswith("subject_ref_")) == ["E1", "E2"]
    assert "ON CONFLICT (app_id, subject_kind, subject_ref) DO UPDATE" in str(statement)
    db.commit.assert_not_awaited()
    external.assert_not_called()


@pytest.mark.asyncio
async def test_avatar_feishu_batches_use_repeated_open_ids_and_bounded_missing_fallback():
    calls = []

    def respond(request):
        assert request.url.params["user_id_type"] == "open_id"
        ids = request.url.params.get_list("user_ids")
        calls.append(len(ids))
        if ids:
            rows = [{"open_id": value, "avatar": {"avatar_72": f"https://image.test/{value}"}}
                    for value in ids if value != "ou_000"]
            return httpx.Response(200, json={"code": 0, "data": {"items": rows}})
        assert request.url.path.endswith("/users/ou_000")
        return httpx.Response(200, json={"code": 0, "data": {"user": {
            "open_id": "ou_000", "avatar": {"avatar_72": "http://image.test/unsafe", "avatar_240": "https://image.test/valid"},
        }}})

    async with httpx.MockTransport(respond) as transport:
        urls, failed, denied, denied_ids = await _refresh_urls(transport, "test", {f"ou_{i:03}" for i in range(61)})
    assert calls == [50, 11, 0]
    assert not failed and not denied and not denied_ids
    assert len(urls) == 61
    assert urls["ou_000"] == "https://image.test/valid"


@pytest.mark.asyncio
async def test_avatar_feishu_distinguishes_no_current_photo_from_upstream_failure():
    def respond(request):
        if request.url.path.endswith("/batch"):
            return httpx.Response(200, json={"code": 0, "data": {"items": [{"open_id": "ou_no_photo"}]}})
        return httpx.Response(404, json={"code": 1})

    ids = {"ou_no_photo", "ou_missing"}
    async with httpx.MockTransport(respond) as transport:
        assert await _refresh_urls(transport, "test", ids) == ({}, False, False, ids)
    async with httpx.MockTransport(lambda _: httpx.Response(503)) as transport:
        assert await _refresh_urls(transport, "test", ids) == ({}, True, False, set())


@pytest.mark.asyncio
async def test_avatar_feishu_explicit_batch_denial_stops_remaining_requests():
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 99991672, "msg": "denied"})

    async with httpx.MockTransport(respond) as transport:
        assert await _refresh_urls(transport, "test", {f"ou_{i:03}" for i in range(61)}) == ({}, True, True, set())
    assert len(requests) == 1
    assert len(requests[0].url.params.get_list("user_ids")) == 50


@pytest.mark.asyncio
async def test_scheduler_start_bootstraps_cycle_lifecycle_before_loading_jobs(monkeypatch):
    from unittest.mock import AsyncMock, Mock
    from app.scheduler import engine as scheduler_module

    db = _InternalJobDb()
    engine = SchedulerEngine(lambda: _SessionContext(db))
    scheduler = SimpleNamespace(start=Mock())
    monkeypatch.setattr(scheduler_module, "AsyncIOScheduler", lambda **kwargs: scheduler)

    async def reload_jobs():
        lifecycle = next(statement.compile().params for statement in db.statements if statement.compile().params["kind"] == "performance_cycle_lifecycle")
        assert db.commits == 1
        assert lifecycle["business_id"] == 0
        assert lifecycle["cron"] == "*/5 * * * *"
        assert lifecycle["enabled"] is True
        return len(db.statements)

    reload = AsyncMock(side_effect=reload_jobs)
    monkeypatch.setattr(engine, "reload_all_jobs", reload)
    recover = AsyncMock(return_value=0)
    monkeypatch.setattr(engine, "recover_project_starts", recover)
    await engine.start()
    await engine.start()

    scheduler.start.assert_called_once()
    reload.assert_awaited_once()
    recover.assert_awaited_once()
    assert db.commits == 1


@pytest.mark.asyncio
async def test_quality_execution_error_exposes_only_error_code(monkeypatch, caplog):
    async def explode(*args, **kwargs):
        raise RuntimeError('relation "salary" failed near SELECT secret_column')

    monkeypatch.setitem(_ENGINE_MAP, "not_null", explode)

    result = await execute_quality_rule(
        session=SimpleNamespace(),
        rule_id=99,
        asset_type="table",
        asset_code="emp_monthly_salary",
        rule_type="not_null",
        rule_config={"column": "employee_no"},
    )

    assert result["message"] == "QUALITY_EXECUTION_FAILED"
    assert "secret_column" not in result["message"]
    assert "secret_column" not in caplog.text
