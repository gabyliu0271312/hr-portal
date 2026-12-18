from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.mapping.dto import (
    MappingDocumentV1,
    MappingRuleSetV1,
    TypeConvertRule,
    TypeConvertRuleConfig,
)
from app.ucp.pipeline_engine import (
    PipelineContext,
    _execute_capability_lookup_step,
    _execute_record_merge_step,
    _execute_resource_step,
    _execute_warehouse_asset_sink_step,
)




def test_context_resolves_result_alias_for_direct_step_results():
    context = PipelineContext("trace-1", "run-1")
    records = [{"application_id": "app-1"}]
    context.set("read_pending", {"status": "success", "data": records})

    assert context.resolve_ref("${read_pending.result.data}") == records

@pytest.mark.asyncio
async def test_capability_lookup_records_each_item_and_keeps_missing_keys_retry_safe(monkeypatch):
    context = PipelineContext("trace-1", "run-1")
    context.set("read_pending", {"result": {"data": [{"application_id": "app-1", "name": "A"}, {"name": "B"}]}})
    db = SimpleNamespace(added=[], flush=AsyncMock())
    db.add = db.added.append

    async def execute_capability(_config, _db):
        return {"status": "success", "data": [{"salary_amount": 12000}], "error_code": None, "error_message": None}

    monkeypatch.setattr("app.ucp.pipeline_engine._execute_capability_step", execute_capability)
    result = await _execute_capability_lookup_step(
        {"input_key": "${read_pending.result.data}", "lookup_field": "application_id", "capability_id": 11},
        context,
        db,
        "trace-1",
        "run-1",
        "step-1",
    )

    assert result["status"] == "partial_success"
    assert result["success_count"] == 1
    assert result["failed_count"] == 1
    assert [item.status for item in db.added] == ["SUCCESS", "MISSING_KEY"]
    assert db.added[0].response_summary_masked["salary_amount"] == "[\u5df2\u8131\u654f]"


@pytest.mark.asyncio
async def test_record_merge_never_overwrites_source_values():
    context = PipelineContext("trace-1", "run-1")
    context.set("lookup", {"result": {"data": [{"salary_amount": 8000, "lookup_data": {"salary_amount": 12000, "salary_currency": "CNY"}}]}})

    result = await _execute_record_merge_step(
        {"input_key": "${lookup.result.data}", "field_mapping": [{"target": "salary_amount", "source": "salary_amount"}, {"target": "salary_currency", "source": "salary_currency"}]},
        context,
    )

    assert result["data"] == [{"salary_amount": 8000, "salary_currency": "CNY"}]


@pytest.mark.asyncio
async def test_offer_merge_and_transform_distinguish_failed_absent_and_explicit_null():
    from app.ucp.pipeline_engine import _execute_transform_step

    ctx = PipelineContext('trace', 'run')
    ctx.set('lookup', {'data': [
        {'lookup_status': 'FAILED', 'lookup_data': {'amount': None}},
        {'lookup_status': 'NOT_FOUND', 'lookup_data': {'amount': 42}},
        {'lookup_status': 'SUCCESS', 'lookup_data': {}},
        {'lookup_status': 'SUCCESS', 'lookup_data': {'amount': None}},
        {'lookup_status': 'SUCCESS', 'lookup_data': {'amount': 0}},
        {'lookup_status': 'SUCCESS', 'lookup_data': {'amount': False}},
        {'lookup_status': 'SUCCESS', 'offer': None, 'lookup_data': {'amount': 42}},
        {'lookup_status': 'SUCCESS', 'offer': '', 'lookup_data': {'amount': 42}},
    ]})
    ctx.set('merge', await _execute_record_merge_step({
        'input_key': '${lookup.result.data}', 'field_mapping': [{'target': 'offer', 'source': 'amount'}],
    }, ctx))
    result = await _execute_transform_step({
        '_incoming_edges': [{'from': 'merge'}], 'mapping': {'version': 1, 'rules': [
            {'source_field_id': 'offer', 'target_field_id': 'value'}]},
    }, ctx, AsyncMock())
    assert result['data'] == [{}, {}, {}, {'value': None}, {'value': 0}, {'value': False}, {'value': None}, {'value': ''}]
    assert result['data'][5]['value'] is False


@pytest.mark.asyncio
@pytest.mark.parametrize('target', ['org_tree', 'cost_center_tree'])
async def test_tree_edges_do_not_authorize_implicit_event_or_connector_input(target):
    ctx = PipelineContext('trace', 'run')
    ctx.set('event', {'records': [{'code': 'event'}]})
    ctx.set('pull', {'data': [{'code': 'report'}]})
    db = AsyncMock()
    with pytest.raises(ValueError, match='未明确配置写入输入'):
        await _execute_warehouse_asset_sink_step({
            'target_asset': target, 'storageMode': 'component_v1', '_incoming_edges': [{'from': 'pull'}],
        }, ctx, db, 'run')
    db.scalar.assert_not_awaited()
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['verified', 'empty', 'event', 'replay', 'implicit', 'no_key', 'wrong_key', 'composite',
                                  'inactive', 'partial_policy', 'source_key', 'period', 'tree', 'remapped'])
async def test_legacy_single_key_requires_direct_transform_and_matching_registration(monkeypatch, case):
    from sqlalchemy import Column, MetaData, Table, Text
    from app.data.dynamic_loader import _make_model_from_table
    from app.datasources.models import DataSource
    from app.ucp.pipeline_engine import _execute_step
    from app.warehouse import asset_sink

    target = 'org_tree' if case == 'tree' else 'ods_pending_probe'
    source = DataSource(table_name=target, is_active=case != 'inactive',
                        business_key_fields=['other'] if case == 'source_key' else [])
    if case == 'partial_policy':
        source.write_strategy = 'incremental_upsert'
    db = AsyncMock()
    db.scalar.side_effect = [SimpleNamespace(asset_status='published', is_period=case == 'period', warehouse_layer='ODS'), source, True]
    columns = [SimpleNamespace(column_code='employee_id', is_pk_part=True, display_order=1),
               SimpleNamespace(column_code='offer', is_pk_part=case == 'composite', display_order=2)]
    db.execute.side_effect = [SimpleNamespace(scalars=lambda: columns),
                              SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [False]))]
    ctx = PipelineContext('trace', 'run')
    ctx.set('merge', {'data': [] if case == 'empty' else [{'employee_id': '001', 'offer': 0}]})
    transform = {'type': 'TRANSFORM', 'step_id': 'map', '_incoming_edges': [{'from': 'merge'}],
                 'mapping': {'version': 1, 'rules': [{'source_field_id': k, 'target_field_id': k} for k in ('employee_id', 'offer')]}}
    mapped = await _execute_step(transform, ctx, db, 'trace', 'run', 'step')
    if case == 'replay':
        ctx = PipelineContext('trace', 'another-run')
    ctx.set('map', mapped)
    ctx.set('event', {'records': mapped['data']})
    config = {'target_asset': target, 'write_mode': 'upsert', 'primary_key': 'employee_id',
              'input_key': '${map.result.data}', 'field_whitelist': ['employee_id', 'offer'],
              '_incoming_edges': [{'from': 'map'}], 'direct_transform': True}
    if case == 'event':
        config['input_key'] = '${event.records}'
    elif case == 'implicit':
        del config['write_mode']
    elif case == 'no_key':
        del config['primary_key']
    elif case == 'wrong_key':
        config['primary_key'] = 'offer'
    elif case == 'remapped':
        config['mapping'] = [{'source': 'offer', 'target': 'offer'}]
    run = _execute_warehouse_asset_sink_step(config, ctx, db, 'run')
    if case not in {'verified', 'empty'}:
        with pytest.raises(ValueError, match='旧写入模式|全部业务主键|期间资产'):
            await run
        db.flush.assert_not_awaited()
        assert db.execute.await_count <= 1
        return
    table = Table(target, MetaData(), Column('employee_id', Text), Column('offer', Text), Column('pk_hash', Text, primary_key=True))
    monkeypatch.setitem(asset_sink.DATA_TABLES, target, _make_model_from_table(target, table))
    monkeypatch.setattr(asset_sink, 'validate_rows_for_asset', AsyncMock(return_value=mapped['data']))
    result = (await run)['extra']
    assert db.scalar.await_args.args[1] == {'target': target}
    assert result['write_mode'] == 'incremental_upsert' and result['updated_count'] == (0 if case == 'empty' else 1)
    assert result['deleted_count'] == 0 and result['effective_policy']['business_key_fields'] == ['employee_id']
    if case == 'empty':
        db.execute.assert_awaited_once()
    else:
        assert 'ON CONFLICT (pk_hash) DO UPDATE' in str(db.execute.await_args.args[0])
    assert config['write_mode'] == 'upsert' and source.ingestion_mode is None and source.business_key_fields == []


@pytest.mark.asyncio
async def test_asset_sink_receives_pipeline_batch_id(monkeypatch):
    context = PipelineContext("trace-1", "run-99")
    context.set("merged", {"result": {"data": [{"employee_number": "107581", "salary_amount": 12000}]}})
    received = {}

    class Sink:
        def __init__(self, _db):
            pass

        async def write(self, **kwargs):
            received.update(kwargs)
            return {"written_count": 1, **kwargs}

    monkeypatch.setattr("app.warehouse.asset_sink.WarehouseAssetSink", Sink)
    result = await _execute_warehouse_asset_sink_step(
        {"input_key": "${merged.result.data}", "target_asset": "pending_hires", "write_mode": "upsert", "primary_key": "employee_number", "field_whitelist": ["employee_number", "salary_amount"]},
        context,
        AsyncMock(),
        "run-99",
    )

    assert result["success_count"] == 1
    assert received["batch_id"] == "run-99"
    assert received["write_mode"] == "upsert"


@pytest.mark.asyncio
@pytest.mark.parametrize('source, expected', [
    ({'salary_amount_text': '12000'}, {'salary_amount': 12000.0}),
    ({'salary_amount_text': None}, {'salary_amount': None}),
    ({}, {}),
])
async def test_asset_sink_component_mapping_executes_before_original_sink_contract(monkeypatch, source, expected):
    context = PipelineContext("trace-1", "run-component")
    context.set("merged", {"data": [{"employee_number": "107581", **source}]})
    received = {}

    class Sink:
        def __init__(self, _db):
            pass

        async def write(self, **kwargs):
            received.update(kwargs)
            return {"written_count": len(kwargs["rows"]), **kwargs}

    monkeypatch.setattr("app.warehouse.asset_sink.WarehouseAssetSink", Sink)
    component = MappingDocumentV1(
        ruleSet=MappingRuleSetV1(
            code="pending-hires-sink",
            name="Pending Hires Sink",
            sourceAsset="pending_hires_staging",
            targetAsset="pending_hires",
            rules=[
                TypeConvertRule(
                    id="salary-to-number",
                    sourceFields=["salary_amount_text"],
                    targetFields=["salary_amount"],
                    config=TypeConvertRuleConfig(targetType="number", onError="reject"),
                )
            ],
        )
    )

    asset = SimpleNamespace(asset_status="published")
    target_columns = [
        SimpleNamespace(column_code="employee_number"),
        SimpleNamespace(column_code="salary_amount"),
    ]
    source_columns = [
        SimpleNamespace(column_code="employee_number"),
        SimpleNamespace(column_code="salary_amount_text"),
    ]
    db = AsyncMock()
    db.scalar.side_effect = [asset, asset]
    db.execute.side_effect = [
        SimpleNamespace(scalars=lambda: iter(target_columns)),
        SimpleNamespace(scalars=lambda: iter(source_columns)),
    ]
    result = await _execute_warehouse_asset_sink_step(
        {
            "storageMode": "component_v1",
            "mapping_component": component.to_dict(),
            "mapping": [{"source": "employee_number", "target": "legacy_employee_number"}],
            "input_key": "${merged.data}",
            "source_asset": "pending_hires_staging",
            "target_asset": "pending_hires",
            "write_mode": "upsert",
            "primary_key": "employee_number",
            "field_whitelist": ["employee_number", "salary_amount"],
        },
        context,
        db,
        "run-component",
    )

    assert result["success_count"] == 1
    assert received["rows"] == [{"employee_number": "107581", **source, **expected}]
    assert "legacy_employee_number" not in received["rows"][0]
    assert received["target_asset"] == "pending_hires"
    assert received["primary_key"] == "employee_number"
    assert received["field_whitelist"] == ["employee_number", "salary_amount"]
    assert received["batch_id"] == "run-component"


@pytest.mark.asyncio
async def test_asset_sink_component_mapping_requires_published_source_asset(monkeypatch):
    context = PipelineContext("trace-1", "run-component")
    context.set("merged", {"data": [{"employee_number": "107581", "salary_amount_text": "12000"}]})

    class Sink:
        def __init__(self, _db):
            raise AssertionError("source asset validation must run before WarehouseAssetSink.write")

    monkeypatch.setattr("app.warehouse.asset_sink.WarehouseAssetSink", Sink)
    component = MappingDocumentV1(
        ruleSet=MappingRuleSetV1(
            code="pending-hires-sink",
            name="Pending Hires Sink",
            sourceAsset="pending_hires_staging",
            targetAsset="pending_hires",
            rules=[
                TypeConvertRule(
                    id="salary-to-number",
                    sourceFields=["salary_amount_text"],
                    targetFields=["salary_amount"],
                    config=TypeConvertRuleConfig(targetType="number", onError="reject"),
                )
            ],
        )
    )
    db = AsyncMock()
    db.scalar.side_effect = [SimpleNamespace(asset_status="published"), None]
    db.execute.return_value = SimpleNamespace(
        scalars=lambda: iter([SimpleNamespace(column_code="employee_number"), SimpleNamespace(column_code="salary_amount")])
    )

    with pytest.raises(RuntimeError, match="source asset is unavailable"):
        await _execute_warehouse_asset_sink_step(
            {
                "storageMode": "component_v1",
                "mapping_component": component.to_dict(),
                "input_key": "${merged.data}",
                "source_asset": "pending_hires_staging",
                "target_asset": "pending_hires",
                "write_mode": "upsert",
                "primary_key": "employee_number",
                "field_whitelist": ["employee_number", "salary_amount"],
            },
            context,
            db,
            "run-component",
        )

    context = PipelineContext("trace-1", "run-1")
    context.set("read_pending", {"result": {"data": [{"application_id": "same"}, {"application_id": "same"}, {"application_id": "missing"}]}})
    db = SimpleNamespace(added=[], flush=AsyncMock())
    db.add = db.added.append
    calls = []

    async def execute_capability(config, _db):
        calls.append(config["params"]["application_id"])
        if config["params"]["application_id"] == "missing":
            return {"status": "offer_not_found", "data": [], "error_code": None, "error_message": None}
        return {"status": "success", "data": [{"offer_id": "offer-1"}], "error_code": None, "error_message": None}

    monkeypatch.setattr("app.ucp.pipeline_engine._execute_capability_step", execute_capability)
    result = await _execute_capability_lookup_step(
        {"input_key": "${read_pending.result.data}", "lookup_field": "application_id", "capability_id": 11},
        context,
        db,
        "trace-1",
        "run-1",
        "step-1",
    )

    assert calls == ["same", "same", "missing"]
    assert result["failed_count"] == 1
    assert [item.status for item in db.added] == ["SUCCESS", "SUCCESS", "OFFER_NOT_FOUND"]
    assert db.added[-1].is_retryable == 0


@pytest.mark.asyncio
async def test_capability_lookup_marks_rate_limited_item_retryable(monkeypatch):
    context = PipelineContext("trace-1", "run-1")
    context.set("read_pending", {"result": {"data": [{"application_id": "app-1"}]}})
    db = SimpleNamespace(added=[], flush=AsyncMock())
    db.add = db.added.append

    async def execute_capability(_config, _db):
        return {"status": "failed", "data": [], "error_code": "RATE_LIMITED", "error_message": "retry later"}

    monkeypatch.setattr("app.ucp.pipeline_engine._execute_capability_step", execute_capability)
    result = await _execute_capability_lookup_step(
        {"input_key": "${read_pending.result.data}", "lookup_field": "application_id", "capability_id": 11},
        context,
        db,
        "trace-1",
        "run-1",
        "step-1",
    )

    assert result["status"] == "partial_success"
    assert db.added[0].error_code == "RATE_LIMITED"
    assert db.added[0].is_retryable == 1


@pytest.mark.asyncio
async def test_capability_lookup_stop_policy_stops_after_first_failure(monkeypatch):
    context = PipelineContext("trace-1", "run-1")
    context.set("read_pending", {"result": {"data": [{"application_id": "bad"}, {"application_id": "later"}]}})
    db = SimpleNamespace(added=[], flush=AsyncMock())
    db.add = db.added.append
    calls = []

    async def execute_capability(config, _db):
        calls.append(config["params"]["application_id"])
        return {"status": "failed", "data": [], "error_code": "UPSTREAM_ERROR", "error_message": "unavailable"}

    monkeypatch.setattr("app.ucp.pipeline_engine._execute_capability_step", execute_capability)
    result = await _execute_capability_lookup_step(
        {"input_key": "${read_pending.result.data}", "lookup_field": "application_id", "capability_id": 11, "failure_policy": "STOP"},
        context,
        db,
        "trace-1",
        "run-1",
        "step-1",
    )

    assert result["status"] == "failed"
    assert calls == ["bad"]
    assert len(db.added) == 1


@pytest.mark.asyncio
async def test_beisen_report_connector_injects_selected_data_object(monkeypatch):
    resource = SimpleNamespace(
        id=7,
        resource_code="BEISEN_PENDING_HIRES",
        adapter_code="BEISEN_REPORT_PULL_ADAPTER",
        credential_id=None,
        protocol={},
        report_config={},
        circuit_breaker_config={},
    )
    data_object = SimpleNamespace(
        id=9,
        resource_id=7,
        is_active=True,
        object_config={"report_id": "pending-hire-report"},
        field_mapping={
            "工号": "employee_number",
            "姓名": "employee_name",
            "飞书投递id": "feishu_submission_id",
        },
    )
    db = SimpleNamespace(get=AsyncMock(side_effect=[resource, data_object]))
    received = {}

    async def adapter(params, _secrets, _db):
        received.update(params)
        return SimpleNamespace(status="success", data=[{"工号": "107581", "姓名": "梅咏壮", "飞书投递id": "app-1"}], row_count=1, success_count=1, failed_count=0, extra={})

    async def write_log(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.ucp.pipeline_engine.get_adapter", lambda _code: adapter)
    monkeypatch.setattr("app.ucp.pipeline_engine._write_ucp_execution_log", write_log)

    result = await _execute_resource_step(
        {"resource_id": 7, "data_object_id": 9},
        PipelineContext("trace-1", "run-1"),
        db,
        "trace-1",
    )

    assert result["status"] == "success"
    assert received["object_config"] == {"report_id": "pending-hire-report"}
    assert result["data"] == [{"employee_number": "107581", "employee_name": "梅咏壮", "feishu_submission_id": "app-1"}]

@pytest.mark.asyncio
async def test_snapshot_proof_only_follows_original_report_rows(monkeypatch):
    from app.datasources.policy import SnapshotEvidence, require_snapshot_evidence, snapshot_scope
    from app.ucp.pipeline_template import _validate_resource_node_refs
    from app.ucp.types import AdapterResult

    from app.ucp.models import UcpResource

    resource = UcpResource(id=7, system_id=1, resource_code='SYNTHETIC', status=1,
                           adapter_code='BEISEN_REPORT_PULL_ADAPTER', protocol={}, report_config={})
    obj = SimpleNamespace(id=9, resource_id=7, is_active=True, object_config={'report_id': 'probe'}, field_mapping={})
    ctx = PipelineContext('trace', 'run')
    config = {'resource_id': 7, 'system_id': 1, 'data_object_id': 9}
    sink = {'input_key': '${pull.result.data}', 'write_mode': 'current_snapshot', 'target_asset': 'probe'}
    db = SimpleNamespace(get=AsyncMock(side_effect=[resource, obj] * 5), execute=AsyncMock(side_effect=[
        SimpleNamespace(all=lambda: [(7, 1)]), SimpleNamespace(scalars=lambda: []),
    ]))
    await _validate_resource_node_refs(db, [
        {'id': 'pull', 'type': 'CONNECTOR', 'config': config},
        {'id': 'sink', 'type': 'WAREHOUSE_ASSET_SINK', 'config': sink},
    ])
    proof = SnapshotEvidence(1, 1, True, snapshot_scope(obj.object_config))
    adapter = AsyncMock(return_value=AdapterResult('success', [{'id': 1}], 1, 1, snapshot_evidence=proof))
    monkeypatch.setattr('app.ucp.pipeline_engine.get_adapter', lambda _: adapter)
    monkeypatch.setattr('app.ucp.pipeline_engine._write_ucp_execution_log', AsyncMock())
    async def write(self, **kwargs):
        require_snapshot_evidence(kwargs['write_mode'], kwargs['rows'], kwargs['snapshot_evidence'])
        return {'written_count': 1}
    monkeypatch.setattr('app.warehouse.asset_sink.WarehouseAssetSink.write', write)
    ctx.set('pull', await _execute_resource_step(config, ctx, db, 'trace'))
    assert (await _execute_warehouse_asset_sink_step(sink, ctx, db, 'run'))['row_count'] == 1
    ctx.set('event', {'records': [{'id': 1}], 'received_rows': 1, 'snapshot_evidence': vars(proof)})
    with pytest.raises(ValueError, match='完整性'):
        await _execute_warehouse_asset_sink_step({**sink, 'input_key': '${event.records}'}, ctx, db, 'run')
    with pytest.raises(ValueError, match='范围'):
        await _execute_resource_step({**config, 'params': {'report_id': 'other'}}, ctx, db, 'trace')
    resource.status = 0
    with pytest.raises(ValueError, match='范围'):
        await _execute_resource_step(config, ctx, db, 'trace')
    resource.status = 1
    obj.object_config['report_id'] = 'other'
    with pytest.raises(ValueError, match='范围'):
        await _execute_resource_step(config, ctx, db, 'trace')
    adapter.assert_awaited_once()


@pytest.mark.asyncio
async def test_capability_lookup_preserves_static_params(monkeypatch):
    context = PipelineContext("trace-1", "run-1")
    context.set("read_pending", {"result": {"data": [{"application_id": "app-1"}]}})
    db = SimpleNamespace(added=[], flush=AsyncMock())
    db.add = db.added.append
    received = {}

    async def execute_capability(config, _db):
        received.update(config["params"])
        return {"status": "success", "data": [{"target_bonus": 50000}], "error_code": None, "error_message": None}

    monkeypatch.setattr("app.ucp.pipeline_engine._execute_capability_step", execute_capability)
    await _execute_capability_lookup_step(
        {
            "input_key": "${read_pending.result.data}",
            "lookup_field": "application_id",
            "capability_id": 11,
            "params": {"target_bonus_custom_field_ids": ["bonus-field"]},
        },
        context,
        db,
        "trace-1",
        "run-1",
        "step-1",
    )

    assert received == {"application_id": "app-1", "target_bonus_custom_field_ids": ["bonus-field"]}
