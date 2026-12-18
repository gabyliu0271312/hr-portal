from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import BigInteger, Column, MetaData, Numeric, String, Table

from app.data.dynamic_loader import _make_model_from_table
from app.data.models import DATA_TABLES, TableColumn
from app.datasources import sync_service
from tests.entity_helpers import make_legacy_raw_model


pytestmark = pytest.mark.asyncio


class FakeScalarResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)


class FakeResult:
    def __init__(self, value=None, rows=None):
        self.value = value
        self.rows = rows

    def scalar_one_or_none(self):
        return self.value

    def scalars(self):
        if self.rows is not None:
            return FakeScalarResult(self.rows)
        return FakeScalarResult([] if self.value is None else [self.value])

    def all(self):
        return list(self.rows or [])


class FakeSession:
    def __init__(self, results=()):
        self.results = list(results)
        self.executed = []
        self.added_all = []
        self.flushed = 0
        self.expired = False
        self.deleted = []
        self.rolled_back = False

    async def execute(self, statement, params=None):
        self.executed.append((statement, params))
        result = self.results.pop(0) if self.results else None
        if isinstance(result, FakeResult):
            return result
        return FakeResult(result)

    def add_all(self, objs):
        self.added_all.extend(objs)

    def add(self, obj):
        self.added_all.append(obj)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def rollback(self):
        self.rolled_back = True

    async def flush(self):
        self.flushed += 1
        for idx, obj in enumerate(self.added_all, start=1):
            if getattr(obj, "id", None) is None:
                obj.id = idx

    def expire_all(self):
        self.expired = True


class FakeInsert:
    def __init__(self, model):
        self.model = model
        self.payload = None
        self.excluded = SimpleNamespace()
        self.conflict = None

    def values(self, payload):
        self.payload = payload
        self.excluded = SimpleNamespace(
            **{key: SimpleNamespace(key=key) for key in payload[0].keys()}
        )
        return self

    def on_conflict_do_update(self, *, index_elements, set_):
        self.conflict = {
            "action": "update",
            "index_elements": index_elements,
            "set": set_,
        }
        return self

    def on_conflict_do_nothing(self, *, index_elements):
        self.conflict = {
            "action": "nothing",
            "index_elements": index_elements,
        }
        return self


def make_column(**overrides):
    data = {
        "table_name": "sync_entity_table",
        "column_code": "employee_no",
        "column_label": "工号",
        "data_type": "string",
        "is_pk_part": False,
        "is_sensitive": False,
        
        "display_order": 10,
        "auto_discovered": True,
        "copy_from_last_month": False,
        "enum_options": None,
        "agg_role": "dimension",
        "is_computed": False,
        "formula_expr": None,
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    data.update(overrides)
    return TableColumn(**data)


async def _async_none():
    return None


async def _async_value(value):
    return value


def make_entity_model(table_name: str):
    table = Table(
        table_name,
        MetaData(),
        Column("id", BigInteger, primary_key=True),
        Column("pk_hash", String(64), nullable=False),
        Column("synced_at", String),
        Column("month", String),
        Column("cost_period", String),
        Column("employee_no", String),
        Column("code", String),
        Column("dimension_value", String),
        Column("amount", Numeric),
        Column("status", String),
    )
    return _make_model_from_table(table_name, table)


def cc_node(id_, code, name, parent_id=None, source_mode="external_sync", active=True):
    return SimpleNamespace(id=id_, code=code, name=name, parent_id=parent_id,
                           source_mode=source_mode, is_active=active, level=1,
                           is_leaf=True, path=f"/{name}/", synced_at=None)


def cc_source(code="P", name="父", level=1, active=True, **path):
    return {"编码": code, "名称": name, "业务层级Id": level,
            "status": "启用" if active else "停用", **path}


@pytest.mark.parametrize('mode', ['current_snapshot', 'period_full_snapshot'])
async def test_original_sync_checks_scope_and_first_batch_before_writing(monkeypatch, mode):
    from unittest.mock import AsyncMock
    from app.datasources.policy import SnapshotEvidence, snapshot_scope

    table = 'probe'
    if mode == 'period_full_snapshot':
        monkeypatch.setitem(sync_service.PERIOD_TABLES, table, {'period_col': 'month'})
    monkeypatch.setitem(DATA_TABLES, table, object())
    settings = {'filters': ['A', 'B']}
    scope = snapshot_scope(settings)
    settings['_snapshot_scope'] = snapshot_scope([table, 'test', settings])
    client = SimpleNamespace(fetch=AsyncMock(return_value=[{'id': '1'}]))
    monkeypatch.setattr(sync_service, 'make_client', lambda *_: client)
    write = AsyncMock(return_value=1)
    monkeypatch.setattr(sync_service, '_dynamic_upsert', write)
    db = AsyncMock()
    async def run(config):
        return await sync_service._sync_to_table_impl(table, 'test', config, {}, db, ingestion_mode=mode)
    with pytest.raises(ValueError, match='范围'):
        await run({**settings, 'filters': ['A']})
    client.fetch.assert_not_awaited()
    for evidence in (None, SnapshotEvidence(2, 1, True, scope), SnapshotEvidence(1, 1, False, scope),
                     SnapshotEvidence(1, 1, True, snapshot_scope({'filters': ['A']}))):
        client.snapshot_evidence = evidence
        with pytest.raises(ValueError, match='快照'):
            await run(settings)
    write.assert_not_awaited()
    db.commit.assert_not_awaited()
    if mode == 'current_snapshot':
        client.snapshot_evidence = SnapshotEvidence(1, 1, True, scope)
        db.execute.return_value = FakeResult(rows=[])
        await run(settings)
        write.assert_awaited_once()


@pytest.mark.parametrize('mode', ['current_snapshot', 'period_full_snapshot', 'incremental_upsert', 'append'])
async def test_sheet_verifies_registered_key_columns_only_for_snapshots(monkeypatch, mode):
    from unittest.mock import AsyncMock
    from app.datasources.policy import SnapshotEvidence, snapshot_scope

    monkeypatch.setitem(DATA_TABLES, 'probe', object())
    if mode == 'period_full_snapshot':
        monkeypatch.setitem(sync_service.PERIOD_TABLES, 'probe', {'period_col': 'month', 'period_source': 'field'})
    rows = [{'month': '202612', '工号': '001'}]
    client = SimpleNamespace(fetch=AsyncMock(return_value=rows), snapshot_evidence=SnapshotEvidence(1, 1, True, snapshot_scope({})))
    monkeypatch.setattr(sync_service, 'make_client', lambda *_: client)
    write = AsyncMock(return_value=1)
    monkeypatch.setattr(sync_service, '_dynamic_upsert', write)
    db = AsyncMock()
    db.scalar.return_value = None
    db.execute.side_effect = [FakeResult(rows=[('month', None), ('employee_no', '工号')]), FakeResult()]
    config = snapshot_scope(['probe', 'feishu_sheet', {}])
    wiki = 'a' * 64 if mode == 'period_full_snapshot' else None
    settings = {'_snapshot_scope': {'config': config, 'wiki': wiki} if wiki else config}
    await sync_service._sync_to_table_impl('probe', 'feishu_sheet', settings, {}, db, ingestion_mode=mode)
    if mode in ('current_snapshot', 'period_full_snapshot'):
        client.fetch.assert_awaited_once_with(snapshot=True, key_fields={'month': None, 'employee_no': '工号'}, wiki_scope=wiki)
    else:
        client.fetch.assert_awaited_once_with()
    write.assert_awaited_once()


async def test_whole_report_count_cannot_prove_two_period_snapshots(monkeypatch):
    from unittest.mock import AsyncMock
    from app.datasources.policy import SnapshotEvidence, snapshot_scope

    monkeypatch.setitem(DATA_TABLES, 'probe', object())
    monkeypatch.setitem(sync_service.PERIOD_TABLES, 'probe', {'period_col': 'month', 'period_source': 'field'})
    rows = [{'month': '202611', 'code': 'A'}, {'month': '202612', 'code': 'A'}]
    client = SimpleNamespace(fetch=AsyncMock(return_value=rows), snapshot_evidence=SnapshotEvidence(2, 2, True, snapshot_scope({})))
    monkeypatch.setattr(sync_service, 'make_client', lambda *_: client)
    write = AsyncMock()
    monkeypatch.setattr(sync_service, '_dynamic_upsert', write)
    db = AsyncMock()
    db.scalar.return_value = None
    settings = {'_snapshot_scope': snapshot_scope(['probe', 'test', {}])}
    with pytest.raises(ValueError, match='一个有效期间'):
        await sync_service._sync_to_table_impl('probe', 'test', settings, {}, db, ingestion_mode='period_full_snapshot')
    write.assert_not_awaited()


async def test_source_key_drift_stops_before_pull(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    monkeypatch.setitem(DATA_TABLES, 'market_probe', object())
    monkeypatch.setattr(sync_service, '_get_pk_columns', AsyncMock(return_value=['a', 'b', 'c', 'd', 'e']))
    client = Mock()
    monkeypatch.setattr(sync_service, 'make_client', client)
    with pytest.raises(ValueError, match='业务主键不一致'):
        await sync_service._sync_to_table_impl('market_probe', 'feishu_sheet', {}, {}, AsyncMock(),
            ingestion_mode='current_snapshot', business_key_fields=['legacy_key'])
    client.assert_not_called()


async def test_cc_sync_preserves_local_children_and_recomputes_paths():
    parent = cc_node(1, "P", "父")
    local = cc_node(2, "L", "本地", 1, "local")
    db = FakeSession([FakeResult(), FakeResult(rows=[parent, local])])
    await sync_service._sync_cc_tree([cc_source(name="新父名")], db)
    assert not db.deleted
    assert not parent.is_leaf and local.is_leaf
    assert parent.path == "/新父名/" and local.path == "/新父名/本地/"
    assert local.parent_id == 1 and local.level == 2 and local.source_mode == "local"
    assert "pg_advisory_xact_lock" in str(db.executed[0][0])
    assert not db.rolled_back


async def test_cc_sync_missing_external_node_stops_before_writes():
    stale = cc_node(3, "OLD", "缺行")
    db = FakeSession([FakeResult(), FakeResult(rows=[stale])])
    with pytest.raises(ValueError, match="缺行"):
        await sync_service._sync_cc_tree([cc_source()], db)
    assert db.rolled_back and not db.deleted and not db.added_all and stale.is_active


async def test_cc_sync_empty_source_preserves_local_root():
    local = cc_node(1, "L", "本地", source_mode="local")
    db = FakeSession([FakeResult(), FakeResult(rows=[local])])
    await sync_service._sync_cc_tree([], db)
    assert not db.deleted and local.path == "/本地/" and local.is_leaf


@pytest.mark.parametrize("incoming", [
    [cc_source("L", "覆盖本地")],
    [],
    [cc_source(active=False)],
    [cc_source("Q", "新根"), cc_source(level=2, **{"一级成本中心": "新根"})],
])
async def test_cc_sync_rejects_local_code_or_ancestor_conflicts_without_writes(incoming):
    parent = cc_node(1, "P", "父")
    local = cc_node(2, "L", "本地", 1, "local")
    db = FakeSession([FakeResult(), FakeResult(rows=[parent, local])])
    with pytest.raises(ValueError):
        await sync_service._sync_cc_tree(incoming, db)
    assert db.rolled_back and not db.deleted and not db.added_all
    assert parent.name == "父" and local.parent_id == 1


async def test_cc_sync_retains_external_identity_and_new_ownership_default():
    parent = cc_node(10, "P", "父")
    db = FakeSession([FakeResult(), FakeResult(rows=[parent])])
    await sync_service._sync_cc_tree([
        cc_source(), cc_source("C", "子", 2, **{"一级成本中心": "父"}),
    ], db)
    assert parent.id == 10 and not parent.is_leaf
    child = db.added_all[0]
    assert child.parent_id == 10 and child.path == "/父/子/"
    assert child.source_mode == "external_sync"


async def test_ensure_columns_adds_physical_column_and_metadata(monkeypatch):
    add_calls = []
    register_calls = []

    async def fake_add_source_column(db, table_name, column_code, data_type):
        add_calls.append((db, table_name, column_code, data_type))

    async def fake_register_source_table_model(db, table_name, *, force=False):
        register_calls.append((db, table_name, force))

    async def fake_ai_translate_code(db, *, label, scope, context):
        return "new_metric", "ok", {}

    monkeypatch.setattr(sync_service, "add_source_column", fake_add_source_column)
    monkeypatch.setattr(
        sync_service,
        "register_source_table_model",
        fake_register_source_table_model,
    )
    monkeypatch.setattr("app.codegen.service.ai_translate_code", fake_ai_translate_code)
    db = FakeSession(results=[FakeResult(rows=[]), FakeResult(value=0)])

    rename_map = await sync_service._ensure_columns(
        "sync_entity_table",
        {"新增指标": "123.45"},
        db,
    )

    assert rename_map == {"新增指标": "new_metric"}
    assert add_calls == [(db, "sync_entity_table", "new_metric", "number")]
    assert register_calls == [(db, "sync_entity_table", True)]
    assert db.added_all[0].column_code == "new_metric"
    assert db.added_all[0].auto_discovered is True


async def test_manual_columns_exclude_business_keys():
    db = FakeSession(results=[FakeResult(rows=[])])

    result = await sync_service._get_manual_columns("sync_entity_table", db)

    assert result == []
    statement = db.executed[0][0]
    compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "is_pk_part IS false" in compiled


async def test_ensure_columns_keeps_identifier_code_as_string(monkeypatch):
    add_calls = []

    async def fake_add_source_column(_db, table_name, column_code, data_type):
        add_calls.append((table_name, column_code, data_type))

    async def fake_register_source_table_model(*_args, **_kwargs):
        pass

    async def fake_ai_translate_code(_db, *, label, scope, context):
        return "factor_code", "ok", {}

    monkeypatch.setattr(sync_service, "add_source_column", fake_add_source_column)
    monkeypatch.setattr(sync_service, "register_source_table_model", fake_register_source_table_model)
    monkeypatch.setattr("app.codegen.service.ai_translate_code", fake_ai_translate_code)
    db = FakeSession(results=[FakeResult(rows=[]), FakeResult(value=0)])

    rename_map = await sync_service._ensure_columns("sync_entity_table", {"编码": "001"}, db)

    assert rename_map == {"编码": "factor_code"}
    assert add_calls == [("sync_entity_table", "factor_code", "string")]
    assert db.added_all[0].data_type == "string"


async def test_wage_ods_sync_contract_excludes_dwd_only_expense_type(monkeypatch):
    assert sync_service.DWD_ONLY_DERIVED_FIELDS["emp_monthly_salary"] == {"expense_type"}

    rows = [{
        "month": "202608",
        "employee_no": "E001",
        "amount": "100",
        "expense_type": "源端错误派生值",
    }]
    model = make_entity_model("emp_monthly_salary_contract")
    old_model = sync_service.DATA_TABLES.get("emp_monthly_salary")
    sync_service.DATA_TABLES["emp_monthly_salary"] = model
    captured = {}

    async def fake_ensure_columns(*args, **kwargs):
        captured["ensure_sample"] = dict(args[1])
        return {}

    async def fake_columns(*args, **kwargs):
        return [
            make_column(table_name="emp_monthly_salary", column_code="month", is_pk_part=True),
            make_column(table_name="emp_monthly_salary", column_code="employee_no", is_pk_part=True),
            make_column(table_name="emp_monthly_salary", column_code="amount"),
        ]

    monkeypatch.setattr(sync_service, "_ensure_columns", fake_ensure_columns)
    monkeypatch.setattr(sync_service, "_ensure_period_meta", lambda *args, **kwargs: _async_none())
    monkeypatch.setattr(sync_service, "_source_columns", fake_columns)
    monkeypatch.setattr(sync_service, "_get_pk_columns", lambda *args, **kwargs: _async_value(["month", "employee_no"]))
    monkeypatch.setattr(sync_service, "_get_manual_columns", lambda *args, **kwargs: _async_value([]))
    monkeypatch.setattr(sync_service, "_get_computed_columns", lambda *args, **kwargs: _async_value([]))
    monkeypatch.setattr(sync_service, "build_lookup_maps", lambda *args, **kwargs: _async_value([]))
    monkeypatch.setattr(sync_service, "pg_insert", lambda model_arg: FakeInsert(model_arg))

    try:
        await sync_service._dynamic_upsert("emp_monthly_salary", rows, FakeSession(results=[]))
    finally:
        if old_model is None:
            sync_service.DATA_TABLES.pop("emp_monthly_salary", None)
        else:
            sync_service.DATA_TABLES["emp_monthly_salary"] = old_model

    assert "expense_type" not in captured["ensure_sample"]
    assert "expense_type" not in rows[0]


async def test_dynamic_upsert_writes_entity_payload_without_raw(monkeypatch):
    table_name = "sync_entity_upsert"
    model = make_entity_model(table_name)
    old_model = DATA_TABLES.get(table_name)
    old_period = sync_service.PERIOD_TABLES.get(table_name)
    DATA_TABLES[table_name] = model
    sync_service.PERIOD_TABLES[table_name] = {
        "period_col": "month",
        "offset_key": "MONTH_OFFSET",
        "period_source": "field",
    }
    insert_holder = {}

    def fake_pg_insert(model_arg):
        insert_holder["insert"] = FakeInsert(model_arg)
        return insert_holder["insert"]

    monkeypatch.setattr(sync_service, "pg_insert", fake_pg_insert)
    columns = [
        make_column(table_name=table_name, column_code="month", column_label="月份", is_pk_part=True),
        make_column(table_name=table_name, column_code="employee_no", column_label="工号", is_pk_part=True),
        make_column(table_name=table_name, column_code="amount", column_label="金额", data_type="number"),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),  # _ensure_columns existing cols
            FakeResult(value=30),      # _ensure_columns max order
            FakeResult(rows=[columns[0]]),  # _ensure_period_meta
            FakeResult(rows=columns),  # _source_columns
            FakeResult(rows=[("month",), ("employee_no",)]),  # _get_pk_columns
            FakeResult(rows=[]),       # _get_manual_columns
            FakeResult(rows=[]),       # _get_computed_columns
        ]
    )

    try:
        written = await sync_service._dynamic_upsert(
            table_name,
            [{"month": "202606", "employee_no": "E001", "amount": "1,234.50"}],
            db,
        )
    finally:
        if old_model is None:
            DATA_TABLES.pop(table_name, None)
        else:
            DATA_TABLES[table_name] = old_model
        if old_period is None:
            sync_service.PERIOD_TABLES.pop(table_name, None)
        else:
            sync_service.PERIOD_TABLES[table_name] = old_period

    assert written == 1
    payload = insert_holder["insert"].payload[0]
    assert "raw" not in payload
    assert payload["month"] == "202606"
    assert payload["employee_no"] == "E001"
    assert payload["amount"] == Decimal("1234.50")
    assert db.expired is True
    assert set(insert_holder["insert"].conflict["set"]) == {
        "month",
        "employee_no",
        "amount",
        "synced_at",
    }


async def test_dynamic_upsert_rejects_legacy_raw_model():
    table_name = "sync_legacy_raw_guard"
    model = make_legacy_raw_model(table_name)
    old_model = DATA_TABLES.get(table_name)
    DATA_TABLES[table_name] = model

    try:
        with pytest.raises(RuntimeError, match="不是实体列结构"):
            await sync_service._dynamic_upsert(
                table_name,
                [{"employee_no": "E001"}],
                FakeSession(),
            )
    finally:
        if old_model is None:
            DATA_TABLES.pop(table_name, None)
        else:
            DATA_TABLES[table_name] = old_model


async def test_dynamic_upsert_discards_source_values_for_local_maintenance(monkeypatch):
    table_name = "sync_entity_local_maintenance"
    model = make_entity_model(table_name)
    old_model = DATA_TABLES.get(table_name)
    old_period = sync_service.PERIOD_TABLES.get(table_name)
    DATA_TABLES[table_name] = model
    sync_service.PERIOD_TABLES[table_name] = {
        "period_col": "month",
        "offset_key": "MONTH_OFFSET",
        "period_source": "field",
    }
    insert_holder = {}

    def fake_pg_insert(model_arg):
        insert_holder["insert"] = FakeInsert(model_arg)
        return insert_holder["insert"]

    monkeypatch.setattr(sync_service, "pg_insert", fake_pg_insert)
    columns = [
        make_column(table_name=table_name, column_code="month", is_pk_part=True),
        make_column(table_name=table_name, column_code="employee_no", is_pk_part=True),
        make_column(table_name=table_name, column_code="status", auto_discovered=False),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),
            FakeResult(value=30),
            FakeResult(rows=[columns[0]]),
            FakeResult(rows=columns),
            FakeResult(rows=[("month",), ("employee_no",)]),
            FakeResult(rows=[("status", False, "string", None)]),
            FakeResult(rows=[]),
            FakeResult(rows=[]),
        ]
    )

    try:
        await sync_service._dynamic_upsert(
            table_name,
            [{"month": "202606", "employee_no": "E001", "status": "来自系统"}],
            db,
        )
    finally:
        if old_model is None:
            DATA_TABLES.pop(table_name, None)
        else:
            DATA_TABLES[table_name] = old_model
        if old_period is None:
            sync_service.PERIOD_TABLES.pop(table_name, None)
        else:
            sync_service.PERIOD_TABLES[table_name] = old_period

    assert insert_holder["insert"].payload[0]["status"] is None


async def test_dynamic_upsert_injects_period_ym_into_month_column(monkeypatch):
    table_name = "sync_entity_period_inject"
    model = make_entity_model(table_name)
    old_model = DATA_TABLES.get(table_name)
    old_period = sync_service.PERIOD_TABLES.get(table_name)
    DATA_TABLES[table_name] = model
    sync_service.PERIOD_TABLES[table_name] = {
        "period_col": "month",
        "offset_key": "MONTH_OFFSET",
        "period_source": "inject",
    }
    insert_holder = {}

    def fake_pg_insert(model_arg):
        insert_holder["insert"] = FakeInsert(model_arg)
        return insert_holder["insert"]

    monkeypatch.setattr(sync_service, "pg_insert", fake_pg_insert)
    columns = [
        make_column(table_name=table_name, column_code="month", column_label="月份", is_pk_part=True),
        make_column(table_name=table_name, column_code="employee_no", column_label="工号", is_pk_part=True),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),
            FakeResult(value=20),
            FakeResult(rows=[columns[0]]),
            FakeResult(rows=columns),
            FakeResult(rows=[("month",), ("employee_no",)]),
            FakeResult(rows=[]),
            FakeResult(rows=[]),
        ]
    )

    try:
        await sync_service._dynamic_upsert(
            table_name,
            [{"employee_no": "E001"}],
            db,
            period_ym="2026-06",
        )
    finally:
        if old_model is None:
            DATA_TABLES.pop(table_name, None)
        else:
            DATA_TABLES[table_name] = old_model
        if old_period is None:
            sync_service.PERIOD_TABLES.pop(table_name, None)
        else:
            sync_service.PERIOD_TABLES[table_name] = old_period

    assert insert_holder["insert"].payload[0]["month"] == "202606"


async def test_dynamic_upsert_uses_allocation_business_key_and_preserves_leading_zero(monkeypatch):
    table_name = "emp_monthly_allocation"
    model = make_entity_model(table_name)
    old_model = DATA_TABLES.get(table_name)
    DATA_TABLES[table_name] = model
    insert_holder = {}

    def fake_pg_insert(model_arg):
        insert_holder["insert"] = FakeInsert(model_arg)
        return insert_holder["insert"]

    monkeypatch.setattr(sync_service, "pg_insert", fake_pg_insert)
    columns = [
        make_column(table_name=table_name, column_code="cost_period", column_label="成本归属年月", is_pk_part=True, display_order=0),
        make_column(table_name=table_name, column_code="employee_no", column_label="工号", is_pk_part=True, display_order=10),
        make_column(table_name=table_name, column_code="code", column_label="编码", is_pk_part=True, display_order=20),
        make_column(table_name=table_name, column_code="dimension_value", column_label="维度值", display_order=30),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),
            FakeResult(value=30),
            FakeResult(rows=columns),
            FakeResult(rows=[("cost_period",), ("employee_no",), ("code",)]),
            FakeResult(rows=[]),
            FakeResult(rows=[]),
        ]
    )

    try:
        written = await sync_service._dynamic_upsert(
            table_name,
            [
                {
                    "cost_period": "202607",
                    "employee_no": "00123",
                    "code": "PRJ-A001",
                    "dimension_value": "项目A",
                },
                {
                    "cost_period": "202607",
                    "employee_no": "00123",
                    "code": "PRJ-A001",
                    "dimension_value": "项目A（修订）",
                },
            ],
            db,
        )
    finally:
        if old_model is None:
            DATA_TABLES.pop(table_name, None)
        else:
            DATA_TABLES[table_name] = old_model

    assert written == 1
    payload = insert_holder["insert"].payload[0]
    assert payload["cost_period"] == "202607"
    assert payload["employee_no"] == "00123"
    assert payload["code"] == "PRJ-A001"
    assert payload["dimension_value"] == "项目A（修订）"
    assert payload["pk_hash"] == sync_service._calc_pk_hash(
        payload,
        ["cost_period", "employee_no", "code"],
    )

    table_name = "sync_lookup_table"
    model = Table(
        table_name,
        MetaData(),
        Column("id", BigInteger, primary_key=True),
        Column("pk_hash", String(64), nullable=False),
        Column("field_type", String),
        Column("value", String),
        Column("cost_classification", String),
    )
    lookup_model = _make_model_from_table(table_name, model)
    old_model = DATA_TABLES.get("emp_monthly_cost_class")
    DATA_TABLES["emp_monthly_cost_class"] = lookup_model
    lookup_columns = [
        make_column(table_name=table_name, column_code="field_type"),
        make_column(table_name=table_name, column_code="value"),
        make_column(table_name=table_name, column_code="cost_classification"),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=lookup_columns),
            FakeResult(rows=[
                SimpleNamespace(
                    field_type="工号",
                    value="E001",
                    cost_classification="研发成本",
                )
            ]),
        ]
    )

    try:
        maps = await sync_service.build_lookup_maps("emp_monthly_salary", db)
    finally:
        if old_model is None:
            DATA_TABLES.pop("emp_monthly_cost_class", None)
        else:
            DATA_TABLES["emp_monthly_cost_class"] = old_model

    assert maps[0][1][("工号", "E001")] == "研发成本"

async def test_dynamic_upsert_append_only_skips_updates_and_deletes(monkeypatch):
    table_name = "sync_entity_append"
    model = make_entity_model(table_name)
    old_model = DATA_TABLES.get(table_name)
    DATA_TABLES[table_name] = model
    insert_holder = {}

    def fake_pg_insert(model_arg):
        insert_holder["insert"] = FakeInsert(model_arg)
        return insert_holder["insert"]

    monkeypatch.setattr(sync_service, "pg_insert", fake_pg_insert)
    columns = [
        make_column(table_name=table_name, column_code="employee_no", is_pk_part=True),
        make_column(table_name=table_name, column_code="amount", data_type="number"),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),
            FakeResult(value=20),
            FakeResult(rows=columns),
            FakeResult(rows=[("employee_no",)]),
            FakeResult(rows=[]),
            FakeResult(rows=[]),
        ]
    )

    try:
        result = FakeResult()
        result.rowcount = 0
        db.results.append(result)
        written = await sync_service._dynamic_upsert(
            table_name,
            [{"employee_no": "E001", "amount": "10"}],
            db,
            ingestion_mode="append",
        )
        assert written == 0
    finally:
        if old_model is None:
            DATA_TABLES.pop(table_name, None)
        else:
            DATA_TABLES[table_name] = old_model

    assert insert_holder["insert"].conflict == {
        "action": "nothing",
        "index_elements": ["pk_hash"],
    }
    assert not any("DELETE FROM" in str(statement) for statement, _ in db.executed)
