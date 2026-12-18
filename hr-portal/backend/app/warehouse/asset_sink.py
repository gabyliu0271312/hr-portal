"""Controlled UCP writer for registered warehouse assets."""
from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.ddl import validate_column_name, require_warehouse_table
from app.data.models import DATA_TABLES, RegisteredTable, TableColumn
from app.datasources.models import DataSource
from app.datasources.policy import (
    group_by_fields, policy_for_mode, require_period_coverage, require_snapshot_evidence,
    resolve_policy, validate_batch,
)
from app.warehouse.asset_sink_validation import validate_rows_for_asset
from app.warehouse.asset_sink_tree import TREE_ASSET_NAMES, _write_tree_upsert


def _business_key_hash(row: dict, primary_key: str | list[str] | tuple[str, ...]) -> str:
    from app.datasources.sync_service import _calc_pk_hash

    return _calc_pk_hash(row, [primary_key] if isinstance(primary_key, str) else list(primary_key))


class WarehouseAssetSink:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def write(self, *, target_asset: str, rows: list[dict], write_mode: str, primary_key: str | None, field_whitelist: list[str], batch_id: str | None = None, period_field: str | None = None, snapshot_evidence=None, direct_transform=False) -> dict:
        target_asset = require_warehouse_table(target_asset)
        if write_mode == "replace":
            raise ValueError("旧清表重写缺少完整快照证明，请核对写入模式")
        if write_mode == "period_full_snapshot":
            return await self._write_period_full_snapshot(
                target_asset=target_asset, rows=rows, field_whitelist=field_whitelist,
                batch_id=batch_id, period_field=period_field, primary_key=primary_key, snapshot_evidence=snapshot_evidence,
            )
        asset = await self.db.scalar(select(RegisteredTable).where(RegisteredTable.table_name == target_asset))
        if asset is None or asset.asset_status != "published":
            raise ValueError("目标数据资产不存在或尚未发布")
        if write_mode not in {"upsert", "incremental_upsert", "current_snapshot", "append"}:
            raise ValueError("写入模式无效")
        if asset.is_period:
            raise ValueError("期间资产必须使用期间覆盖")
        if write_mode == "upsert":
            source = await self.db.scalar(select(DataSource).where(DataSource.table_name == target_asset))
            if source is None:
                raise ValueError("旧写入模式缺少来源，请重新确认")
            if not (source.ingestion_mode or source.sync_semantics):
                if not (
                    direct_transform and target_asset not in TREE_ASSET_NAMES and asset.warehouse_layer == 'ODS'
                    and source.is_active and source.ingestion_mode is None and source.sync_semantics is None
                    and source.write_strategy is None and source.missing_row_strategy is None
                    and source.business_key_fields == [] and isinstance(primary_key, str) and primary_key in field_whitelist
                ):
                    raise ValueError("旧写入模式缺少来源策略或明确的节点业务主键，请重新确认")
                return await self._write_rows(target_asset, rows, 'incremental_upsert', field_whitelist, batch_id, primary_key)
            legacy = resolve_policy(
                ingestion_mode=source.ingestion_mode, sync_semantics=source.sync_semantics,
                write_strategy=source.write_strategy, missing_row_strategy=source.missing_row_strategy,
                business_key_fields=source.business_key_fields,
            )
            declared = (source.sync_semantics, source.write_strategy, source.missing_row_strategy)
            canonical = policy_for_mode(legacy.mode)
            if legacy.mode not in {"current_snapshot", "incremental_upsert"} or declared not in {
                (None, None, None), (canonical.sync_semantics, canonical.write_strategy, canonical.missing_row_strategy),
            }:
                raise ValueError("旧写入模式与来源策略冲突，请重新确认")
            write_mode = legacy.mode
            if legacy.business_key_fields:
                declared_keys = [primary_key] if isinstance(primary_key, str) else primary_key
                if declared_keys is not None and tuple(declared_keys) != legacy.business_key_fields:
                    raise ValueError("旧写入模式与来源业务主键冲突，请重新确认")
                primary_key = list(legacy.business_key_fields)
        if target_asset in TREE_ASSET_NAMES:
            if write_mode == "append" or not rows:
                raise ValueError("树资产不支持追加或空批次")
            require_snapshot_evidence(write_mode, rows, snapshot_evidence)
            result = await _write_tree_upsert(
                self.db, table_name=target_asset, rows=rows, primary_key=primary_key,
                field_whitelist=field_whitelist, default_active=True,
            )
            return {**result, "write_mode": write_mode}
        return await self._write_rows(target_asset, rows, write_mode, field_whitelist, batch_id, primary_key, snapshot_evidence=snapshot_evidence)

    async def _write_period_full_snapshot(self, *, target_asset, rows, field_whitelist, batch_id, period_field, primary_key=None, snapshot_evidence=None):
        target_asset = require_warehouse_table(target_asset)
        asset = await self.db.scalar(select(RegisteredTable).where(RegisteredTable.table_name == target_asset))
        if asset is None or asset.asset_status != "published" or not asset.is_period:
            raise ValueError("按期间全量快照仅支持已发布的期间数据资产")
        period_field = validate_column_name(period_field or asset.period_col)
        if period_field != asset.period_col:
            raise ValueError("按期间全量快照必须使用资产登记的期间字段")
        return await self._write_rows(target_asset, rows, "period_full_snapshot", field_whitelist, batch_id, primary_key, period_field, snapshot_evidence=snapshot_evidence)

    async def _write_rows(self, target_asset, rows, write_mode, field_whitelist, batch_id, primary_key, period_field=None, *, snapshot_evidence=None):
        columns = list((await self.db.execute(select(TableColumn).where(TableColumn.table_name == target_asset))).scalars())
        allowed = {column.column_code for column in columns if not getattr(column, "is_computed", False)}
        whitelist = {validate_column_name(field) for field in field_whitelist}
        if not whitelist or not whitelist.issubset(allowed):
            raise ValueError("字段白名单包含目标资产未批准的字段")
        keys = [column.column_code for column in sorted(columns, key=lambda c: (c.display_order, getattr(c, 'id', 0))) if column.is_pk_part]
        declared = [primary_key] if isinstance(primary_key, str) else primary_key
        if not set(keys).issubset(whitelist) or (declared is not None and list(declared) != keys):
            raise ValueError("必须使用资产登记的全部业务主键")
        policy = policy_for_mode(write_mode, keys)
        validate_batch(rows, keys, policy.mode, period_field)
        clean_rows = [{key: row[key] for key in whitelist if key in row} for row in rows]
        if any(not row or any(isinstance(value, str) and not value.strip() for value in row.values()) for row in clean_rows):
            raise ValueError("写入记录为空或包含未确认的空字符串")
        require_snapshot_evidence(policy.mode, clean_rows, snapshot_evidence)
        clean_rows = await validate_rows_for_asset(self.db, target_asset, clean_rows)
        for row in clean_rows:
            row["pk_hash"] = _business_key_hash(row, keys)
        if target_asset not in DATA_TABLES:
            from app.data.dynamic_loader import register_source_table_model
            await register_source_table_model(self.db, target_asset, force=True)
        model = DATA_TABLES.get(target_asset)
        if model is None or require_warehouse_table(model.__table__.name) != target_asset:
            raise ValueError("目标数据资产物理表不可用")
        if not await self.db.scalar(text(
            "SELECT relkind IN ('r', 'p') FROM pg_catalog.pg_class WHERE oid = to_regclass(:target)"
        ), {"target": model.__table__.fullname}):
            raise ValueError("资产写入仅支持已登记的物理表")
        if any(value is None and not model.__table__.c[key].nullable for row in clean_rows for key, value in row.items()):
            raise ValueError("非空字段不能清空")
        extra = {}
        if period_field:
            period = clean_rows[0][period_field]
            await require_period_coverage(self.db, model, period_field, period, [row["pk_hash"] for row in clean_rows])
            extra = {"period_value": period, "business_key_fields": keys}
        inserted = updated = 0
        for group in group_by_fields(clean_rows):
            size = max(1, 30000 // len(group[0]))
            for start in range(0, len(group), size):
                stmt = pg_insert(model).values(group[start:start + size])
                updates = {key: getattr(stmt.excluded, key) for key in group[0] if key not in keys and key != "pk_hash"}
                if "synced_at" in model.__table__.columns:
                    updates["synced_at"] = stmt.excluded.synced_at
                if policy.write_strategy == "append" or not updates:
                    stmt = stmt.on_conflict_do_nothing(index_elements=["pk_hash"])
                else:
                    stmt = stmt.on_conflict_do_update(index_elements=["pk_hash"], set_=updates)
                flags = (await self.db.execute(stmt.returning(text("xmax = 0")))).scalars().all()
                inserted += sum(flags)
                updated += len(flags) - sum(flags)
        await self.db.flush()
        return {
            "target_asset": target_asset, "write_mode": write_mode, "written_count": inserted + updated,
            "inserted_count": inserted, "updated_count": updated, "deleted_count": 0,
            "field_whitelist": sorted(whitelist), "batch_id": batch_id,
            "effective_policy": {"ingestion_mode": policy.mode, "sync_semantics": policy.sync_semantics,
                                 "write_strategy": policy.write_strategy, "missing_row_strategy": policy.missing_row_strategy,
                                 "business_key_fields": keys}, **extra,
        }
