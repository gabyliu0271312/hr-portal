"""Persistence helpers for auditable UCP warehouse ingest batches."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ucp.models import UcpWarehouseIngestBatch


def payload_checksum(payload):
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def allocation_ingress_scope(resource, object_id, definition_id, checksum):
    from app.datasources.policy import snapshot_scope

    return snapshot_scope([resource.system_id, resource.id, resource.credential_id, resource.protocol,
                           object_id, definition_id, checksum])


async def locked_allocation_snapshot(db, event, batch, delivery, run_id, trigger_code, pipeline_code):
    from app.datasources.policy import SnapshotEvidence, lock_snapshot_period, snapshot_period
    from app.ucp.event_bus import COST_ALLOCATION_CANONICAL_TRIGGER_CODE, COST_ALLOCATION_LOCKED_EVENT_TYPE
    from app.ucp.models import (UcpCredential, UcpEvent, UcpEventDefinition, UcpEventTrigger,
                                UcpResource, UcpResourceDataObject, UcpSystem)

    if (event.source != 'WEBHOOK' or event.event_type != COST_ALLOCATION_LOCKED_EVENT_TYPE
            or pipeline_code != 'COST_ALLOCATION_LOCKED_INGEST' or trigger_code != COST_ALLOCATION_CANONICAL_TRIGGER_CODE
            or not delivery or delivery.event_id != event.id or delivery.event_uuid != event.event_id
            or delivery.trigger_code != trigger_code or delivery.pipeline_run_id != run_id
            or batch.resource_id != event.resource_id or batch.event_id != event.event_id
            or batch.target_asset != 'emp_monthly_allocation'):
        raise ValueError('分摊快照来源、派发或目标不一致')
    resource = await db.scalar(
        select(UcpResource)
        .join(UcpSystem, UcpSystem.id == UcpResource.system_id)
        .join(UcpCredential, UcpCredential.id == UcpResource.credential_id)
        .join(UcpResourceDataObject, UcpResourceDataObject.resource_id == UcpResource.id)
        .join(UcpEventDefinition, UcpEventDefinition.id == UcpResourceDataObject.event_definition_id)
        .join(UcpEventTrigger, UcpEventTrigger.source_resource_object_id == UcpResourceDataObject.id)
        .where(
            UcpResource.id == event.resource_id, UcpResource.status == 1, UcpResource.test_status == 'VERIFIED',
            UcpResource.resource_code == 'cost-allocation-locked', UcpResource.connector_type == 'webhook_ingress',
            UcpSystem.system_code == 'COST_ALLOCATION_SYSTEM', UcpSystem.is_active == 1,
            UcpCredential.system_id == UcpSystem.id, UcpCredential.is_active == 1,
            (UcpCredential.expires_at.is_(None) | (UcpCredential.expires_at > datetime.now(timezone.utc))),
            UcpResourceDataObject.id == event.resource_object_id, UcpResourceDataObject.is_active == 1,
            UcpResourceDataObject.verification_status == 'VERIFIED', UcpResourceDataObject.object_type == 'EVENT_TYPE',
            UcpEventDefinition.id == event.event_definition_id, UcpEventDefinition.event_code == event.event_type,
            UcpEventDefinition.verification_strategy == 'HMAC_SHA256_TIMESTAMPED', UcpEventDefinition.status == 'PUBLISHED',
            UcpEventTrigger.id == delivery.trigger_id, UcpEventTrigger.trigger_code == trigger_code,
            UcpEventTrigger.is_active == 1, UcpEventTrigger.source_resource_id == event.resource_id,
            UcpEventTrigger.pipeline_code == pipeline_code, UcpEventTrigger.event_source == 'WEBHOOK',
        )
    )
    payload = event.payload
    checksum = payload_checksum(payload)
    scope = (event.metadata_ or {}).get('warehouse_ingest', {}).get('verified_scope')
    if (not resource or checksum != batch.payload_checksum or not scope
            or scope != allocation_ingress_scope(resource, event.resource_object_id, event.event_definition_id, checksum)):
        raise ValueError('分摊快照验签依据缺失或范围已变化')
    period_id, version, count = (payload.get(k) for k in ('period_id', 'lock_version', 'record_count'))
    rows = payload.get('records')
    ym = snapshot_period(payload.get('period'))
    request_id = f'ca-{ym}-period-{period_id}-v{version}'
    try:
        locked = datetime.strptime(payload.get('locked_at'), '%Y-%m-%dT%H:%M:%SZ')
    except (TypeError, ValueError):
        raise ValueError('分摊快照锁定时间无效') from None
    if (any(type(v) is not int or v <= 0 for v in (period_id, version, count))
            or payload.get('event_type') != event.event_type or payload.get('source_system') != 'cost_allocation_system'
            or payload.get('period') != f'{ym[:4]}-{ym[4:]}'
            or payload.get('request_id') != request_id or event.external_event_id != request_id
            or event.event_id != f'webhook:{resource.id}:{request_id}' or payload.get('batch_id') != batch.batch_id
            or batch.batch_id != f'ca-period-{period_id}-lock-{locked:%Y%m%dT%H%M%SZ}'
            or not isinstance(rows, list) or count != len(rows) or batch.received_rows != count
            or any(not isinstance(row, dict) or 'period' in row for row in rows)
            or payload.get('records_checksum') != payload_checksum(rows)):
        raise ValueError('分摊快照锁定批次、数量或明细摘要不一致')

    from sqlalchemy import func

    await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f'allocation_period:{period_id}'))))
    await lock_snapshot_period(db, batch.target_asset, ym)
    history = UcpWarehouseIngestBatch
    previous = await db.execute(
        select(history.resource_id, UcpEvent.payload['period_id'], UcpEvent.payload['lock_version'], UcpEvent.payload['period'])
        .select_from(history).outerjoin(UcpEvent, UcpEvent.event_id == history.event_id)
        .where(history.target_asset == batch.target_asset, history.status == 'SUCCEEDED',
               (history.period_value.in_([ym, payload['period']])
                | (UcpEvent.payload['period_id'].as_string() == str(period_id))))
    )
    for source, prior_id, prior_version, prior_period in previous:
        if (source != resource.id or type(prior_id) is not int or prior_id != period_id
                or snapshot_period(prior_period) != ym or type(prior_version) is not int or not 0 < prior_version < version):
            raise ValueError('分摊快照历史周期冲突或锁定版本未递增')
    return SnapshotEvidence(count, batch.received_rows, True, scope)


class IngestBatchConflictError(ValueError):
    pass


async def reserve_ingest_batch(
    db: AsyncSession,
    *,
    resource_id: int,
    target_asset: str,
    event_id: str,
    batch_id: str,
    period_value: str | None,
    payload_checksum: str,
    received_rows: int,
    trace_id: str | None,
) -> tuple[UcpWarehouseIngestBatch, bool]:
    """Create a batch or return its idempotent prior record.

    ``False`` means the exact event/batch was already reserved. A reused batch ID
    with different content is a conflict and must never overwrite formal data.
    """
    existing_event = await db.scalar(
        select(UcpWarehouseIngestBatch).where(
            UcpWarehouseIngestBatch.resource_id == resource_id,
            UcpWarehouseIngestBatch.event_id == event_id,
        )
    )
    if existing_event is not None:
        if existing_event.payload_checksum != payload_checksum:
            raise IngestBatchConflictError("同一请求标识的数据摘要不一致")
        return existing_event, False

    existing_batch = await db.scalar(
        select(UcpWarehouseIngestBatch).where(
            UcpWarehouseIngestBatch.resource_id == resource_id,
            UcpWarehouseIngestBatch.target_asset == target_asset,
            UcpWarehouseIngestBatch.batch_id == batch_id,
        )
    )
    if existing_batch is not None:
        if existing_batch.payload_checksum != payload_checksum:
            raise IngestBatchConflictError("同一批次标识的数据摘要不一致")
        return existing_batch, False

    batch = UcpWarehouseIngestBatch(
        resource_id=resource_id,
        target_asset=target_asset,
        event_id=event_id,
        batch_id=batch_id,
        period_value=period_value,
        payload_checksum=payload_checksum,
        status="RECEIVED",
        received_rows=received_rows,
        trace_id=trace_id,
    )
    try:
        async with db.begin_nested():
            db.add(batch)
            await db.flush()
        return batch, True
    except IntegrityError:
        existing_event = await db.scalar(
            select(UcpWarehouseIngestBatch).where(
                UcpWarehouseIngestBatch.resource_id == resource_id,
                UcpWarehouseIngestBatch.event_id == event_id,
            )
        )
        existing_batch = existing_event or await db.scalar(
            select(UcpWarehouseIngestBatch).where(
                UcpWarehouseIngestBatch.resource_id == resource_id,
                UcpWarehouseIngestBatch.target_asset == target_asset,
                UcpWarehouseIngestBatch.batch_id == batch_id,
            )
        )
        if existing_batch is None:
            raise
        if existing_batch.payload_checksum != payload_checksum:
            raise IngestBatchConflictError("同一批次标识的数据摘要不一致")
        return existing_batch, False


async def get_ingest_batch_for_event(
    db: AsyncSession,
    *,
    resource_id: int | None,
    event_id: str,
    for_update=False,
) -> UcpWarehouseIngestBatch | None:
    if resource_id is None:
        return None
    query = select(UcpWarehouseIngestBatch).where(
        UcpWarehouseIngestBatch.resource_id == resource_id,
        UcpWarehouseIngestBatch.event_id == event_id,
    )
    return await db.scalar(query.with_for_update() if for_update else query)


async def get_ingest_batch(
    db: AsyncSession,
    *,
    resource_code: str,
    batch_id: str,
) -> UcpWarehouseIngestBatch | None:
    from app.ucp.models import UcpResource

    return await db.scalar(
        select(UcpWarehouseIngestBatch)
        .join(UcpResource, UcpResource.id == UcpWarehouseIngestBatch.resource_id)
        .where(UcpResource.resource_code == resource_code, UcpWarehouseIngestBatch.batch_id == batch_id)
    )


async def list_ingest_batches(
    db: AsyncSession,
    *,
    resource_code: str | None = None,
    target_asset: str | None = None,
    period_value: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[tuple[UcpWarehouseIngestBatch, str]], int]:
    from sqlalchemy import func
    from app.ucp.models import UcpResource

    stmt = select(UcpWarehouseIngestBatch, UcpResource.resource_code).join(UcpResource, UcpResource.id == UcpWarehouseIngestBatch.resource_id)
    if resource_code:
        stmt = stmt.where(UcpResource.resource_code == resource_code)
    if target_asset:
        stmt = stmt.where(UcpWarehouseIngestBatch.target_asset == target_asset)
    if period_value:
        stmt = stmt.where(UcpWarehouseIngestBatch.period_value == period_value)
    if status:
        stmt = stmt.where(UcpWarehouseIngestBatch.status == status)
    total = int((await db.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    items = list((await db.execute(
        stmt.order_by(UcpWarehouseIngestBatch.received_at.desc()).limit(limit).offset(offset)
    )).all())
    return items, total


def serialize_ingest_batch(batch: UcpWarehouseIngestBatch) -> dict:
    return {
        "batch_id": batch.batch_id,
        "event_id": batch.event_id,
        "status": batch.status,
        "target_asset": batch.target_asset,
        "period_value": batch.period_value,
        "received_rows": batch.received_rows,
        "written_rows": batch.written_rows,
        "processed_at": batch.processed_at,
        "received_at": batch.received_at,
        "trace_id": batch.trace_id,
        "error_summary": batch.error_summary,
        "pipeline_run_id": batch.pipeline_run_id,
    }


def mark_ingest_batch_processing(batch: UcpWarehouseIngestBatch, pipeline_run_id: str | None) -> None:
    batch.status = "PROCESSING"
    batch.pipeline_run_id = pipeline_run_id
    batch.written_rows = 0
    batch.error_summary = None
    batch.processed_at = None


def mark_ingest_batch_succeeded(batch: UcpWarehouseIngestBatch, written_rows: int) -> None:
    batch.status = "SUCCEEDED"
    batch.written_rows = written_rows
    batch.error_summary = None
    batch.processed_at = datetime.now(timezone.utc)


def mark_ingest_batch_failed(
    batch: UcpWarehouseIngestBatch,
    error_summary: str,
    *,
    dead_letter: bool = False,
) -> None:
    batch.status = "DEAD_LETTER" if dead_letter else "FAILED"
    batch.error_summary = (error_summary or "入仓处理失败")[:1000]
    batch.processed_at = datetime.now(timezone.utc)
