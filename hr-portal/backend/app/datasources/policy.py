"""统一的数据源入仓策略解析。"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

SNAPSHOT_MODES = {"current_snapshot", "period_full_snapshot"}


@dataclass(frozen=True)
class SnapshotEvidence:
    expected_rows: int
    received_rows: int
    pagination_complete: bool
    scope: str


def snapshot_scope(settings):
    payload = json.dumps(settings, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def require_snapshot_evidence(mode, rows, evidence):
    if mode not in SNAPSHOT_MODES:
        return
    if not rows:
        raise ValueError("快照不允许空数据批次")
    if (
        not isinstance(evidence, SnapshotEvidence)
        or type(evidence.expected_rows) is not int
        or type(evidence.received_rows) is not int
        or evidence.expected_rows != evidence.received_rows
        or evidence.received_rows != len(rows)
        or evidence.pagination_complete is not True
        or not isinstance(evidence.scope, str)
        or not re.fullmatch(r"[0-9a-f]{64}", evidence.scope)
    ):
        raise ValueError("快照完整性不足，请核对来源范围、预期总数、实收行数和分页结束条件")


INGESTION_MODES = {
    "current_snapshot",
    "incremental_upsert",
    "append",
    "period_full_snapshot",
}
SYNC_SEMANTICS = {"full_snapshot", "incremental_append", "incremental_upsert"}
WRITE_STRATEGIES = {"full_refresh", "incremental_upsert", "append"}
MISSING_ROW_STRATEGIES = {"hard_delete", "mark_inactive", "keep_history"}

_MODE_POLICIES = {
    "current_snapshot": ("full_snapshot", "incremental_upsert", "mark_inactive"),
    "incremental_upsert": ("incremental_upsert", "incremental_upsert", "keep_history"),
    "append": ("incremental_append", "append", "keep_history"),
    "period_full_snapshot": ("full_snapshot", "incremental_upsert", "hard_delete"),
}


@dataclass(frozen=True)
class IngestionPolicy:
    mode: str
    sync_semantics: str
    write_strategy: str
    missing_row_strategy: str
    business_key_fields: tuple[str, ...] = ()


def policy_for_mode(mode: str, business_key_fields: list[str] | None = None) -> IngestionPolicy:
    if mode not in INGESTION_MODES:
        raise ValueError(f"入仓方式无效: {mode}")
    semantics, write_strategy, missing_strategy = _MODE_POLICIES[mode]
    return IngestionPolicy(
        mode=mode,
        sync_semantics=semantics,
        write_strategy=write_strategy,
        missing_row_strategy=missing_strategy,
        business_key_fields=tuple(str(item).strip() for item in (business_key_fields or []) if str(item).strip()),
    )


def resolve_policy(
    *,
    ingestion_mode: str | None,
    sync_semantics: str | None,
    write_strategy: str | None,
    missing_row_strategy: str | None,
    business_key_fields: list[str] | None,
    is_period: bool = False,
    default_mode: str | None = None,
) -> IngestionPolicy:
    keys = [str(item).strip() for item in (business_key_fields or []) if str(item).strip()]
    explicit = (sync_semantics, write_strategy, missing_row_strategy)
    if is_period and any(value is not None for value in explicit) and explicit != _MODE_POLICIES['period_full_snapshot']:
        raise ValueError('期间资产的旧策略与期间覆盖不一致，请重新确认')
    if ingestion_mode:
        if ingestion_mode == "period_full_snapshot" and not is_period:
            raise ValueError("按期间覆盖仅适用于期间资产")
        if is_period and ingestion_mode != "period_full_snapshot":
            raise ValueError("期间资产仅支持按期间覆盖")
        return policy_for_mode(ingestion_mode, keys)

    if any(value is not None for value in explicit):
        if any(value not in SYNC_SEMANTICS for value in (sync_semantics,)) or any(
            value not in WRITE_STRATEGIES for value in (write_strategy,)
        ) or any(value not in MISSING_ROW_STRATEGIES for value in (missing_row_strategy,)):
            raise ValueError("入仓更新策略无效")
        if None in explicit:
            raise ValueError("入仓更新策略必须同时提供语义、写入策略和缺失行策略")
        if write_strategy == "incremental_upsert" and not keys:
            raise ValueError("增量更新策略必须配置业务主键")
        if sync_semantics == "incremental_append" and write_strategy == "append":
            mode = "append"
        elif sync_semantics == "full_snapshot" and missing_row_strategy == "hard_delete" and is_period:
            mode = "period_full_snapshot"
        elif sync_semantics == "full_snapshot":
            mode = "current_snapshot"
        else:
            mode = "incremental_upsert"
        return IngestionPolicy(
            mode=mode,
            sync_semantics=sync_semantics,
            write_strategy=write_strategy,
            missing_row_strategy=missing_row_strategy,
            business_key_fields=tuple(keys),
        )

    if default_mode is None:
        default_mode = "period_full_snapshot" if is_period else "current_snapshot"
    return policy_for_mode(default_mode, keys)


def validate_batch(rows, keys, mode, period_field=None, *, reject_duplicates=True):
    if not rows and mode in {"current_snapshot", "period_full_snapshot"}:
        raise ValueError("快照不允许空数据批次")
    if mode != "append" and not keys:
        raise ValueError("必须配置完整业务主键")
    if mode == "period_full_snapshot" and (not period_field or period_field not in keys):
        raise ValueError("期间字段必须属于资产登记的业务主键")
    seen = set()
    periods = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("同步批次包含无效记录")
        key = tuple(str(row[k]).strip() if row.get(k) is not None else "" for k in keys)
        if not all(key) or any("||" in value for value in key):
            raise ValueError("同步行缺少业务主键字段或键值不明确")
        if reject_duplicates and key and key in seen:
            raise ValueError("同步批次包含重复业务主键")
        seen.add(key)
        if mode == "period_full_snapshot":
            periods.add(str(row[period_field]))
    if mode == "period_full_snapshot":
        if len(periods) != 1 or not re.fullmatch(r"[0-9]{4}-?(0[1-9]|1[0-2])", next(iter(periods))):
            raise ValueError("期间覆盖必须且只能包含一个有效期间")


def snapshot_period(value):
    text = str(value or "").strip()
    if not re.fullmatch(r"[0-9]{4}-?(0[1-9]|1[0-2])", text):
        raise ValueError("期间值必须是 YYYYMM 或 YYYY-MM")
    return text.replace("-", "")


def period_snapshot_keys(rows, keys, field, period):
    from app.datasources.sync_service import _calc_pk_hash

    validate_batch(rows, keys, "period_full_snapshot", field)
    if snapshot_period(rows[0][field]) != snapshot_period(period):
        raise ValueError("快照数据与指定期间不一致")
    hashes = set()
    for row in rows:
        key = _calc_pk_hash(row, keys)
        if row.get("pk_hash") not in (None, key):
            raise ValueError("期间业务主键与登记摘要不一致")
        hashes.add(key)
    return hashes


def covered_period_history(existing, rows, keys, field, period):
    incoming = period_snapshot_keys(rows, keys, field, period)
    ym = snapshot_period(period)
    history = []
    for record in existing:
        if snapshot_period(record.get(field)) == ym:
            history.append(dict(record))
        elif record.get('pk_hash') in incoming:
            raise ValueError('期间业务主键与其他期间冲突')
    if history and not period_snapshot_keys(history, keys, field, ym) <= incoming:
        raise ValueError('期间存在缺行，已停止覆盖')
    return history


async def lock_snapshot_period(db, table, period):
    from sqlalchemy import text

    ym = snapshot_period(period)
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"), {"lock_key": f"warehouse_snapshot:{table}:{ym}"})
    return ym


async def require_period_coverage(db, model, field, period, hashes):
    from sqlalchemy import ARRAY, Text, any_, bindparam, cast, select

    ym = await lock_snapshot_period(db, model.__table__.name, period)
    month = cast(getattr(model, field), Text)
    current = month.in_([ym, ym[:4] + '-' + ym[4:]])
    incoming = model.pk_hash == any_(bindparam('hashes', list(hashes), type_=ARRAY(Text)))
    stale = select(1).select_from(model).where(
        (current & incoming.is_not(True))
        | ((~current | month.is_(None)) & incoming)
    ).limit(1)
    if await db.scalar(stale) is not None:
        raise ValueError("期间存在缺行或跨期主键冲突，已停止覆盖")


def group_by_fields(rows):
    groups = {}
    for row in rows:
        groups.setdefault(frozenset(row), []).append(row)
    return groups.values()


def policy_tuple(policy: IngestionPolicy) -> tuple[str, str, str, list[str]]:
    return (
        policy.sync_semantics,
        policy.write_strategy,
        policy.missing_row_strategy,
        list(policy.business_key_fields),
    )
