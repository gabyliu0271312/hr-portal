from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.scheduler.engine import SchedulerEngine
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
    assert len(db.statements) == 8
    sql = "\n".join(
        str(statement.compile(dialect=postgresql.dialect()))
        for statement in db.statements
    )
    assert sql.count("ON CONFLICT (kind, business_id) DO NOTHING") == 8
    assert [statement.compile().params["kind"] for statement in db.statements] == [
        "quality_queue",
        "cost_center_notification_queue",
        "performance_result_opening",
        "performance_reconsideration",
        "performance_comparison",
        "performance_cycle_lifecycle",
        "performance_start_recovery",
        "performance_employment_sync",
    ]
    assert db.statements[-3].compile().params["cron"] == "*/5 * * * *"
    assert db.statements[-2].compile().params["cron"] == "* * * * *"
    assert db.statements[-1].compile().params["cron"] == "0 9 * * *"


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
