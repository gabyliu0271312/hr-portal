from types import SimpleNamespace

import pytest


def _locked_payload():
    from app.ucp.warehouse_ingest_service import payload_checksum

    rows = [{'employee_no': '001', 'employee_name': '合成', 'project_code': code,
             'project_name': '示例', 'allocation_percentage': '50.00'} for code in ('A', 'B')]
    return dict(event_type='allocation_period.locked', source_system='cost_allocation_system',
                request_id='ca-202612-period-9-v2', batch_id='ca-period-9-lock-20261215T010203Z',
                period='2026-12', period_id=9, lock_version=2, locked_at='2026-12-15T01:02:03Z',
                record_count=2, records=rows, records_checksum=payload_checksum(rows))


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['valid', 'truncated', 'changed', 'reordered', 'bool', 'empty', 'received',
    'period', 'override', 'locked_at', 'batch', 'request', 'event', 'unverified', 'resource', 'drift', 'trigger',
    'run', 'source', 'tampered', 'old', 'same', 'missing_history', 'other_period_id', 'other_resource', 'moved'])
async def test_locked_snapshot_requires_bound_delivery_and_complete_original_batch(case):
    from unittest.mock import AsyncMock
    from sqlalchemy.dialects.postgresql import asyncpg
    from app.ucp.warehouse_ingest_service import allocation_ingress_scope, locked_allocation_snapshot, payload_checksum

    payload = _locked_payload()
    if case == 'truncated':
        payload['records'].pop()
    if case == 'changed':
        payload['records'][0]['employee_name'] = '变更'
    if case == 'reordered':
        payload['records'].reverse()
    if case == 'empty':
        payload.update(records=[], records_checksum=payload_checksum([]), record_count=0)
    if case == 'override':
        payload['records'][0]['period'] = '2026-11'
        payload['records_checksum'] = payload_checksum(payload['records'])
    payload.update({'bool': {'lock_version': True}, 'period': {'period': '2026-11'},
                    'locked_at': {'locked_at': '2026-12-14T01:02:03Z'}, 'source': {'source_system': 'other'}}.get(case, {}))
    resource = SimpleNamespace(id=7, system_id=2, credential_id=3, protocol={'ingress': {'verification_strategy': 'HMAC_SHA256_TIMESTAMPED'}})
    checksum = payload_checksum(payload)
    scope = allocation_ingress_scope(resource, 4, 5, checksum)
    if case == 'drift':
        resource.credential_id = 8
    event = SimpleNamespace(id=1, event_id='webhook:7:' + payload['request_id'], external_event_id=payload['request_id'],
        event_type=payload['event_type'], source='WEBHOOK', resource_id=7, resource_object_id=4, event_definition_id=5,
        payload=payload, metadata_={} if case == 'unverified' else {'warehouse_ingest': {'verified_scope': scope}})
    batch = SimpleNamespace(resource_id=7, target_asset='emp_monthly_allocation', event_id=event.event_id,
        payload_checksum=checksum, received_rows=len(payload['records']), batch_id=payload['batch_id'])
    delivery = SimpleNamespace(event_id=1, event_uuid=event.event_id, trigger_code='COST_ALLOCATION_LOCKED_TRIGGER',
                               trigger_id=10, pipeline_run_id='run')
    if case == 'batch': batch.batch_id = 'other'
    if case == 'request': event.external_event_id = 'other'
    if case == 'event': event.source = 'MANUAL'
    if case == 'trigger': delivery.trigger_code = 'other'
    if case == 'run': delivery.pipeline_run_id = 'other'
    if case == 'received': batch.received_rows = 1
    if case == 'tampered': payload['extra'] = 1
    prior = (8 if case == 'other_resource' else 7, 8 if case == 'other_period_id' else 9,
             {'old': 3, 'same': 2, 'missing_history': None}.get(case, 1), '2026-11' if case == 'moved' else '2026-12')
    db = AsyncMock()
    db.scalar.return_value = None if case == 'resource' else resource
    db.execute.side_effect = [None, None, [prior]]
    check = locked_allocation_snapshot(db, event, batch, delivery, 'run', 'COST_ALLOCATION_LOCKED_TRIGGER', 'COST_ALLOCATION_LOCKED_INGEST')
    if case != 'valid':
        with pytest.raises(ValueError, match='分摊快照'):
            await check
    else:
        proof = await check
        assert proof.expected_rows == proof.received_rows == 2 and proof.scope == scope
        assert 'ucp_credentials' in str(db.scalar.await_args.args[0].compile(dialect=asyncpg.dialect()))
        assert 'pg_advisory_xact_lock' in str(db.execute.await_args_list[0].args[0])
        assert 'SUCCEEDED' in db.execute.await_args.args[0].compile(dialect=asyncpg.dialect()).params.values()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['ok', 'legacy_ingress', 'bad_signature', 'unsigned', 'manual', 'wrong_mapping', 'required', 'short_write', 'deleted'])
async def test_allocation_signed_ingress_to_original_pipeline(monkeypatch, case):
    import hashlib
    import hmac
    import json
    import time
    from unittest.mock import AsyncMock, Mock
    from fastapi import HTTPException
    from app.ucp import event_bus, pipeline_engine
    from app.ucp.routers import webhook_platform as route
    from app.ucp.models import UcpEvent, UcpEventDelivery, UcpWarehouseIngestBatch
    from app.warehouse.asset_sink import WarehouseAssetSink

    payload = _locked_payload()
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    stamp = str(int(time.time()))
    material = '\n'.join([stamp, 'nonce', payload['request_id'], hashlib.sha256(raw).hexdigest()])
    signature = hmac.new(b'fixture', material.encode(), hashlib.sha256).hexdigest()
    headers = {'content-type': 'application/json', 'X-Integration-Id': 'cost_allocation_system',
               'X-Timestamp': stamp, 'X-Nonce': 'nonce', 'X-Request-Id': payload['request_id'],
               'X-Signature': 'invalid' if case == 'bad_signature' else signature}
    ingress = dict(verification_strategy='NONE' if case == 'unsigned' else 'HMAC_SHA256_TIMESTAMPED',
        integration_id='cost_allocation_system', integration_id_header='X-Integration-Id', signature_header='X-Signature',
        timestamp_header='X-Timestamp', request_id_header='X-Request-Id', nonce_header='X-Nonce',
        event_id_path='request_id', max_timestamp_diff_seconds=300)
    resource = SimpleNamespace(id=7, system_id=2, credential_id=3, protocol={'ingress': ingress},
        resource_code='cost-allocation-locked', status=1, connector_type='webhook_ingress', test_status='VERIFIED')
    obj = SimpleNamespace(id=4, event_definition_id=5)
    definition = SimpleNamespace(id=5, event_code=payload['event_type'])
    db = AsyncMock()
    db.add = Mock()
    db.get.return_value = SimpleNamespace(system_code='COST_ALLOCATION_SYSTEM', is_active=1)
    db.execute.side_effect = [_Result([resource]), _Result([obj]), _Result([definition]), SimpleNamespace(scalar_one_or_none=lambda: 1)]
    monkeypatch.setattr(route, 'acquire_rate_limit', Mock())
    monkeypatch.setattr(route, '_read_webhook_body', AsyncMock(return_value=raw))
    monkeypatch.setattr(route, 'decrypt_credential_secrets', AsyncMock(return_value={'signing_secret': 'fixture'}))
    monkeypatch.setattr(route, '_warehouse_target_asset', AsyncMock(return_value='emp_monthly_allocation'))
    monkeypatch.setattr(route, 'process_event_pipeline', AsyncMock())
    monkeypatch.setattr(event_bus, 'start_pending_event_deliveries', AsyncMock())
    event = UcpEvent(id=1, trace_id='t')
    batch = UcpWarehouseIngestBatch(status='RECEIVED')

    async def receive(db, metadata, is_dedup, **kwargs):
        event.metadata_ = metadata
        for k, v in kwargs.items(): setattr(event, k, v)
        return event

    async def reserve(db, **kwargs):
        for k, v in kwargs.items(): setattr(batch, k, v)
        return batch, True

    monkeypatch.setattr(route, 'receive_event', receive)
    monkeypatch.setattr(route, 'reserve_ingest_batch', reserve)
    request = SimpleNamespace(headers=headers)
    if case == 'legacy_ingress':
        ingress['timestamp_tolerance_seconds'] = ingress.pop('max_timestamp_diff_seconds')
    if case in ('bad_signature', 'legacy_ingress'):
        with pytest.raises(HTTPException) as exc:
            await route.receive_resource_webhook(resource.resource_code, request, db)
        assert exc.value.status_code == (401 if case == 'bad_signature' else 409)
        assert not event.metadata_
        route.process_event_pipeline.assert_not_awaited()
        return
    await route.receive_resource_webhook(resource.resource_code, request, db)
    step = dict(step_id='sink', type='WAREHOUSE_ASSET_SINK', target_asset=batch.target_asset, write_mode='period_full_snapshot',
        period_field='cost_period', input_key='${event.records}', event_fields=['period'],
        field_whitelist=['cost_period', 'employee_no', 'code', 'headcount'], mapping=[
            dict(source='period', target='cost_period', transform='yyyy_mm_to_yyyymm'),
            dict(source='project_name' if case == 'wrong_mapping' else 'project_code', target='code'),
            dict(source='allocation_percentage', target='headcount', transform='decimal_divide_100')],
        validations=[dict(type='group_sum_equals', group_by=['cost_period', 'employee_no'], sum_field='headcount', expected=1)])
    pipeline = SimpleNamespace(steps=[step], status=1, error_handling='STOP_ON_ERROR', run_as_type='SERVICE_ACCOUNT',
                               run_as_user_id=None, service_account_code=None)
    trigger = 'COST_ALLOCATION_LOCKED_TRIGGER'
    delivery = UcpEventDelivery(id=2, event_id=1, event_uuid=event.event_id, trigger_id=9, trigger_code=trigger,
                                pipeline_run_id='run', status='RUNNING')
    db.get.side_effect = lambda model, key: event if model == UcpEvent else delivery
    db.scalar.side_effect = [pipeline, resource]
    if case == 'required':
        step['mapping'].append(dict(source='not_returned', target='employee', required=True))
    db.execute.side_effect = [None, None, [], SimpleNamespace(scalar_one_or_none=lambda: None), _Result(['FAILED', 'SUCCESS'])]
    db.commit.reset_mock()
    monkeypatch.setattr('app.core.db.get_session_factory', lambda: lambda: _SessionContext(db))
    monkeypatch.setattr('app.ucp.warehouse_ingest_service.get_ingest_batch_for_event', AsyncMock(return_value=batch))
    monkeypatch.setattr('app.ucp.event_reliability.mark_delivery_failed', AsyncMock())
    monkeypatch.setattr(pipeline_engine, '_load_pipeline_config', AsyncMock(return_value=pipeline))
    enqueue = AsyncMock()
    monkeypatch.setattr('app.ucp.outbox_service.enqueue_asset_change', enqueue)
    write = AsyncMock(return_value=dict(target_asset=batch.target_asset, write_mode='period_full_snapshot',
        period_value='202612', written_count=1 if case == 'short_write' else 2, deleted_count=int(case == 'deleted')))
    monkeypatch.setattr(WarehouseAssetSink, 'write', write)
    code = 'COST_ALLOCATION_LOCKED_INGEST'
    if case == 'manual':
        with pytest.raises(ValueError, match='正式事件投递'):
            await pipeline_engine.execute_pipeline(code, db, trigger_type='event', defer_commit=True,
                trigger_payload={'event': payload, 'event_snapshot': event.metadata_, 'trigger_code': trigger})
        write.assert_not_awaited()
        return
    await event_bus._run_pipeline_in_background(pipeline_code=code, run_id='run', trace_id='t', event_payload={},
        run_as_type='SERVICE_ACCOUNT', service_account_code=None, event_db_id=1, event_id=event.event_id,
        trigger_code=trigger, delivery_id=2)
    if case == 'ok':
        assert batch.status == 'SUCCEEDED' and batch.written_rows == 2
        assert event.status == 'COMPLETED' and event.error_message is None
        assert db.execute.await_args.args[0].is_update
        assert db.commit.await_count == 2
        enqueue.assert_awaited_once()
        args = write.await_args.kwargs
        assert args['snapshot_evidence'].expected_rows == 2 and args['batch_id'] == payload['batch_id']
        assert args['primary_key'] == ['cost_period', 'employee_no', 'code']
        assert [r['code'] for r in args['rows']] == ['A', 'B']
    else:
        assert batch.status == 'FAILED'
        enqueue.assert_not_awaited()
        if case in ('unsigned', 'wrong_mapping', 'required'):
            write.assert_not_awaited()


class _Result:
    def __init__(self, values):
        self.values = values

    def scalars(self):
        return self

    def __iter__(self):
        return iter(self.values)


class _Session:
    def __init__(self, event, batch, pipeline, delivery):
        self.event = event
        self.batch = batch
        self.pipeline = pipeline
        self.delivery = delivery

    async def get(self, model, _key):
        if model.__name__ == "UcpEvent":
            return self.event
        if model.__name__ == "UcpEventDelivery":
            return self.delivery
        return None

    async def scalar(self, _statement):
        return self.pipeline

    async def execute(self, _statement):
        return _Result([self.delivery.status])

    async def flush(self):
        return None

    async def commit(self):
        return None

    async def rollback(self):
        self.rollback_count = getattr(self, "rollback_count", 0) + 1
        return None


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *_args):
        return False


async def _run_background(event_bus):
    await event_bus._run_pipeline_in_background(
        pipeline_code="COST_ALLOCATION_INGEST", run_id="run-1", trace_id="trace-1",
        event_payload={"records": []}, run_as_type="SERVICE_ACCOUNT", service_account_code=None,
        event_db_id=1, event_id="request-1", trigger_code="allocation-locked", delivery_id=2,
    )


def _setup(monkeypatch, *, execution, event_status="DISPATCHED", batch_status="RECEIVED"):
    event = SimpleNamespace(id=1, resource_id=9, status=event_status, trace_id="trace-1", error_code=None, error_message=None, completed_at=None)
    batch = SimpleNamespace(target_asset="emp_monthly_allocation", batch_id="batch-1", period_value=None, status=batch_status, pipeline_run_id="run-old" if batch_status == "DEAD_LETTER" else None, written_rows=0, error_summary="old" if batch_status == "DEAD_LETTER" else None, processed_at=None)
    pipeline = SimpleNamespace(steps=[{"type": "WAREHOUSE_ASSET_SINK", "target_asset": "emp_monthly_allocation"}])
    delivery = SimpleNamespace(status="RUNNING", attempt=2 if batch_status == "DEAD_LETTER" else 1, error_code=None, error_message=None, last_retry_at=None, next_retry_at=None)
    session = _Session(event, batch, pipeline, delivery)
    monkeypatch.setattr("app.core.db.get_session_factory", lambda: lambda: _SessionContext(session))

    async def get_batch(_db, **_kwargs):
        return batch

    async def execute_pipeline(**_kwargs):
        return execution

    monkeypatch.setattr("app.ucp.warehouse_ingest_service.get_ingest_batch_for_event", get_batch)
    monkeypatch.setattr("app.ucp.pipeline_engine.execute_pipeline", execute_pipeline)
    return batch, delivery


@pytest.mark.asyncio
async def test_background_ingest_transitions_to_succeeded_and_publishes_asset_event(monkeypatch):
    import app.ucp.event_bus as event_bus

    execution = SimpleNamespace(status="SUCCESS", context_summary={"sink": {"extra": {"target_asset": "emp_monthly_allocation", "write_mode": "period_full_snapshot", "written_count": 2, "period_value": "202607"}}})
    batch, delivery = _setup(monkeypatch, execution=execution)
    enqueued = []

    async def mark_success(_db, item):
        item.status = "SUCCESS"

    async def enqueue(_db, **kwargs):
        enqueued.append(kwargs)

    monkeypatch.setattr("app.ucp.event_reliability.mark_delivery_success", mark_success)
    monkeypatch.setattr("app.ucp.outbox_service.enqueue_asset_change", enqueue)
    await _run_background(event_bus)

    assert batch.status == "SUCCEEDED"
    assert batch.period_value == "202607"
    assert batch.written_rows == 2
    assert delivery.status == "SUCCESS"
    assert enqueued and enqueued[0]["dedup_key"] == "warehouse:9:emp_monthly_allocation:batch-1"
    assert enqueued[0]["payload"]["affected_row_count"] == 2


@pytest.mark.asyncio
async def test_background_database_failure_hides_statement_and_parameters(monkeypatch, caplog):
    from sqlalchemy.exc import IntegrityError
    from unittest.mock import AsyncMock
    from app.ucp import event_bus, pipeline_engine

    batch, delivery = _setup(monkeypatch, execution=None)
    error = IntegrityError('INSERT private_table', {'value': 'private_value'}, Exception('constraint'))
    monkeypatch.setattr(pipeline_engine, 'execute_pipeline', AsyncMock(side_effect=error))
    await _run_background(event_bus)
    assert batch.status == 'FAILED' and delivery.next_retry_at
    assert batch.error_summary == delivery.error_message == '流程数据库操作失败'
    assert 'private_table' not in caplog.text and 'private_value' not in caplog.text


@pytest.mark.asyncio
async def test_background_ingest_marks_validation_failure_dead_letter_without_retry(monkeypatch):
    import app.ucp.event_bus as event_bus

    batch, delivery = _setup(monkeypatch, execution=SimpleNamespace(status="FAILED", error_message="聚合校验失败: allocation percentage", context_summary={}))

    async def mark_failed(_db, item, **kwargs):
        assert kwargs["retryable"] is False
        item.status = "DEAD_LETTER"

    monkeypatch.setattr("app.ucp.event_reliability.mark_delivery_failed", mark_failed)
    await _run_background(event_bus)

    assert delivery.status == "DEAD_LETTER"
    assert batch.status == "DEAD_LETTER"
    assert "聚合校验失败" in batch.error_summary


@pytest.mark.asyncio
async def test_background_ingest_marks_operational_failure_retryable(monkeypatch):
    import app.ucp.event_bus as event_bus

    batch, delivery = _setup(monkeypatch, execution=SimpleNamespace(status="FAILED", error_message="database connection reset", context_summary={}))

    async def mark_failed(_db, item, **kwargs):
        assert kwargs["retryable"] is True
        item.status = "FAILED"
        item.next_retry_at = object()

    monkeypatch.setattr("app.ucp.event_reliability.mark_delivery_failed", mark_failed)
    await _run_background(event_bus)

    assert delivery.status == "FAILED"
    assert delivery.next_retry_at is not None
    assert batch.status == "FAILED"
    assert batch.error_summary == "database connection reset"


@pytest.mark.asyncio
async def test_replayed_batch_returns_from_dead_letter_to_succeeded(monkeypatch):
    import app.ucp.event_bus as event_bus

    execution = SimpleNamespace(status="SUCCESS", context_summary={"sink": {"extra": {"target_asset": "emp_monthly_allocation", "write_mode": "period_full_snapshot", "written_count": 2, "period_value": "202607"}}})
    batch, delivery = _setup(monkeypatch, execution=execution, event_status="DEAD_LETTER", batch_status="DEAD_LETTER")

    async def mark_success(_db, item):
        item.status = "SUCCESS"

    async def publish(*_args):
        return None

    monkeypatch.setattr("app.ucp.event_reliability.mark_delivery_success", mark_success)
    monkeypatch.setattr("app.datasources.sync_service._publish_ods_data_changed_event", publish)
    await _run_background(event_bus)

    assert batch.status == "SUCCEEDED"
    assert batch.pipeline_run_id == "run-1"
    assert batch.written_rows == 2
    assert delivery.status == "SUCCESS"


@pytest.mark.asyncio
async def test_background_ingest_rolls_back_before_persisting_failure_state(monkeypatch):
    import app.ucp.event_bus as event_bus

    batch, _delivery = _setup(
        monkeypatch,
        execution=SimpleNamespace(status="FAILED", error_message="聚合校验失败", context_summary={}),
    )
    session = None

    def factory():
        nonlocal session
        event = SimpleNamespace(id=1, resource_id=9, status="DISPATCHED", trace_id="trace-1", error_code=None, error_message=None, completed_at=None)
        pipeline = SimpleNamespace(steps=[{"type": "WAREHOUSE_ASSET_SINK", "target_asset": "emp_monthly_allocation"}])
        delivery = SimpleNamespace(status="RUNNING", attempt=1, error_code=None, error_message=None, last_retry_at=None, next_retry_at=None)
        session = _Session(event, batch, pipeline, delivery)
        return _SessionContext(session)

    monkeypatch.setattr("app.core.db.get_session_factory", lambda: factory)

    async def get_batch(_db, **_kwargs): return batch
    async def execute_pipeline(**_kwargs): return SimpleNamespace(status="FAILED", error_message="聚合校验失败", context_summary={})
    async def mark_failed(_db, item, **_kwargs): item.status = "DEAD_LETTER"

    monkeypatch.setattr("app.ucp.warehouse_ingest_service.get_ingest_batch_for_event", get_batch)
    monkeypatch.setattr("app.ucp.pipeline_engine.execute_pipeline", execute_pipeline)
    monkeypatch.setattr("app.ucp.event_reliability.mark_delivery_failed", mark_failed)
    await _run_background(event_bus)

    assert session.rollback_count == 1
    assert batch.status == "DEAD_LETTER"
