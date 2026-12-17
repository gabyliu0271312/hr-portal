from types import SimpleNamespace

import pytest

from app.automation.action_registry import _ensure_default_config, _reconcile_cleaning_mode
from app.warehouse.router import _has_business_key_drift
from app.data.models import RegisteredTable


pytestmark = pytest.mark.asyncio


class FakeResult:
    def __init__(self, value=None, rows=None):
        self.value = value
        self.rows = rows or []

    def scalar_one_or_none(self):
        return self.value

    def scalar(self):
        return self.value

    def all(self):
        return list(self.rows)

    def scalars(self):
        return self


class FakeSession:
    def __init__(self, results):
        self.results = list(results)
        self.added = []
        self.committed = False

    async def execute(self, statement, params=None):
        result = self.results.pop(0)
        if isinstance(result, FakeResult):
            return result
        return FakeResult(result)

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.committed = True

    async def flush(self):
        pass


async def test_full_refresh_does_not_require_business_key_match():
    config = SimpleNamespace(
        dwd_write_strategy="full_refresh",
        business_key_fields=None,
    )
    detected = {"business_key_fields": ["employee_id"]}

    assert _has_business_key_drift(config, detected) is False


async def test_incremental_upsert_requires_business_key_match():
    config = SimpleNamespace(
        dwd_write_strategy="incremental_upsert",
        business_key_fields=None,
    )
    detected = {"business_key_fields": ["employee_id"]}

    assert _has_business_key_drift(config, detected) is True


async def test_default_config_without_business_key_never_falls_back_to_delete(monkeypatch):
    async def fake_detect_ods_config(table_name, db):
        return {
            "ods_sync_semantics": "incremental_upsert",
            "dwd_write_strategy": "incremental_upsert",
            "missing_row_strategy": "keep_history",
            "business_key_fields": None,
        }

    import app.warehouse.router as warehouse_router
    monkeypatch.setattr(warehouse_router, "_detect_ods_config", fake_detect_ods_config)

    db = FakeSession([
        FakeResult(RegisteredTable(table_name="dwd__d1_special_personnel_list")),
        FakeResult(0),
    ])

    config = await _ensure_default_config("ods__d1_special_personnel_list", db)

    assert config is None
    assert not db.added and not db.committed


async def test_full_snapshot_never_infers_delete_from_missing_status_columns(monkeypatch):
    async def detect(*args):
        return dict(ods_sync_semantics='full_snapshot', dwd_write_strategy='incremental_upsert',
                    missing_row_strategy='mark_inactive', business_key_fields=['code'])

    monkeypatch.setattr('app.warehouse.router._detect_ods_config', detect)
    db = FakeSession([FakeResult(RegisteredTable(table_name='dwd_probe')), FakeResult(1)])
    config = await _ensure_default_config('ods_probe', db)
    assert config.missing_row_strategy == 'mark_inactive'
    assert config.dwd_write_strategy == 'incremental_upsert'


@pytest.mark.parametrize('period, missing', [(False, True), (True, True), (True, False)])
async def test_passthrough_never_removes_absent_rows(monkeypatch, period, missing):
    from unittest.mock import AsyncMock
    from app.automation.action_registry import _passthrough_sync
    from app.data.ddl import normalize_data_type

    col = SimpleNamespace(column_code='month', is_pk_part=True, display_order=1, data_type='text',
                          column_label='month', is_sensitive=False, description=None)
    monkeypatch.setattr('app.data.ddl.get_physical_column_types', AsyncMock(return_value={'month': normalize_data_type('text')}))
    monkeypatch.setattr('app.data.ddl.column_exists', AsyncMock(return_value=True))
    from app.datasources.sync_service import _calc_pk_hash
    config = SimpleNamespace(ods_sync_semantics='full_snapshot', dwd_write_strategy='incremental_upsert',
                             business_key_fields=['month'], missing_row_strategy='hard_delete' if period else 'mark_inactive')
    ods = [{'month': '202612'}]
    dwd = [{'month': '2026-12' if missing else '202611', 'is_active': True}]
    dwd[0]['pk_hash'] = _calc_pk_hash(dwd[0], ['month'])
    db = FakeSession([])
    lock = [FakeResult()] if period else []
    db.execute = AsyncMock(side_effect=[*lock, FakeResult(rows=[col]), FakeResult(rows=[col]),
        SimpleNamespace(mappings=lambda: FakeResult(rows=ods)), SimpleNamespace(mappings=lambda: FakeResult(rows=dwd)), FakeResult()])
    run = _passthrough_sync('ods_probe', 'dwd_probe', config, db, period_value='2026-12', period_field='month' if period else None)
    if period and missing:
        with pytest.raises(ValueError, match='缺行'):
            await run
        assert not db.committed and db.execute.await_count == 5
    else:
        assert await run == 1
        assert db.committed and db.execute.await_count == 5 + len(lock)
        assert str(db.execute.await_args.args[0]).startswith('INSERT')
    if period:
        assert db.execute.await_args_list[0].args[1]['lock_key'] == 'warehouse_snapshot:dwd_probe:202612'


async def test_period_automation_checks_coverage_before_cleaning(monkeypatch):
    from unittest.mock import AsyncMock
    from app.automation.action_registry import _execute_dwd_update

    async def detect(*args):
        return dict(effective_ingestion_mode='period_full_snapshot', period_field='month',
                    ods_sync_semantics='full_snapshot', dwd_write_strategy='incremental_upsert',
                    missing_row_strategy='hard_delete', business_key_fields=['month', 'code'])

    monkeypatch.setattr('app.warehouse.router._detect_ods_config', detect)
    monkeypatch.setattr('app.automation.action_registry._reconcile_cleaning_mode', AsyncMock())
    monkeypatch.setattr('app.automation.action_registry._update_config_execution_status', AsyncMock())
    config = SimpleNamespace(update_mode='cleaning_rule')
    result = await _execute_dwd_update(config, 'ods_probe', FakeSession([]), {})
    assert result['status'] == 'review_required'


@pytest.mark.parametrize('case', ['source_key', 'period_field', 'full_refresh', 'keep_rows', 'absent',
                                  'reordered', 'no_target_keys', 'no_keys', 'append'])
async def test_runtime_policy_does_not_rewrite_registered_strategy(monkeypatch, case):
    from unittest.mock import AsyncMock, MagicMock
    from app.automation import action_registry as actions

    period = case == 'period_field'
    keys = ['month_to_rename', 'factor_code'] if period else ['a', 'b', 'c', 'd', 'e']
    cfg = SimpleNamespace(update_mode='passthrough', target_dwd_table_name='dwd_probe', business_key_fields=keys,
                          dwd_write_strategy='full_refresh' if case == 'full_refresh' else 'incremental_upsert',
                          missing_row_strategy='hard_delete', ods_sync_semantics='full_snapshot')
    detected = dict(business_key_fields=keys, dwd_write_strategy='incremental_upsert', ods_sync_semantics='full_snapshot',
                    missing_row_strategy='hard_delete' if period else 'mark_inactive',
                    effective_ingestion_mode='period_full_snapshot' if period else 'current_snapshot',
                    period_field='month_to_rename' if period else None)
    db = AsyncMock()
    target = SimpleNamespace(warehouse_layer='DWD', is_period=period, period_col='month')
    db.scalar.side_effect = [['old_key'] if case == 'source_key' else keys, None if case == 'absent' else target]
    if case == 'append':
        cfg.dwd_write_strategy = 'append'
    if case == 'no_keys':
        cfg.business_key_fields = []
    target_keys = keys[::-1] if case == 'reordered' else [] if case == 'no_target_keys' else keys
    monkeypatch.setattr('app.datasources.sync_service._get_pk_columns', AsyncMock(side_effect=[keys, target_keys]))
    monkeypatch.setattr('app.warehouse.router._detect_ods_config', AsyncMock(return_value=detected))
    reconcile, write = AsyncMock(), AsyncMock(return_value=1)
    monkeypatch.setattr(actions, '_reconcile_cleaning_mode', reconcile)
    monkeypatch.setattr(actions, '_passthrough_sync', write)
    monkeypatch.setattr(actions, '_publish_dwd_refreshed', AsyncMock())
    monkeypatch.setattr('app.core.db.get_session_factory', lambda: MagicMock())
    result = await actions._execute_dwd_update(cfg, 'ods_probe', db, {'period': '202612'})
    assert cfg.missing_row_strategy == 'hard_delete'
    if case == 'keep_rows':
        assert result['status'] == 'success' and write.await_args.args[2] is not cfg
    else:
        assert result['status'] == 'review_required'
        reconcile.assert_not_awaited()
        write.assert_not_awaited()


async def test_reconcile_uses_enabled_cleaning_rules_without_overwriting_write_strategy():
    config = SimpleNamespace(
        update_mode="passthrough",
        standardization_rule_ids=None,
        standardization_rule_set_id=99,
        dwd_write_strategy="incremental_upsert",
    )
    db = FakeSession([FakeResult(rows=[6, 9])])

    rule_ids = await _reconcile_cleaning_mode(config, "emp_monthly_salary", db)

    assert rule_ids == [6, 9]
    assert config.update_mode == "cleaning_rule"
    assert config.standardization_rule_ids == [6, 9]
    assert config.standardization_rule_set_id is None
    assert config.dwd_write_strategy == "incremental_upsert"


async def test_reconcile_falls_back_to_passthrough_when_no_enabled_rules_remain():
    config = SimpleNamespace(
        update_mode="cleaning_rule",
        standardization_rule_ids=[6],
        standardization_rule_set_id=99,
        dwd_write_strategy="append",
    )
    db = FakeSession([FakeResult(rows=[])])

    rule_ids = await _reconcile_cleaning_mode(config, "emp_monthly_salary", db)

    assert rule_ids == []
    assert config.update_mode == "passthrough"
    assert config.standardization_rule_ids is None
    assert config.standardization_rule_set_id is None
    assert config.dwd_write_strategy == "append"
