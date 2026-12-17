"""统一的数据源入仓策略解析。"""
from __future__ import annotations

from dataclasses import dataclass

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
    if ingestion_mode:
        if ingestion_mode == "period_full_snapshot" and not is_period:
            raise ValueError("按期间覆盖仅适用于期间资产")
        if is_period and ingestion_mode != "period_full_snapshot":
            raise ValueError("期间资产仅支持按期间覆盖")
        return policy_for_mode(ingestion_mode, keys)

    explicit = (sync_semantics, write_strategy, missing_row_strategy)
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
        import re
        if len(periods) != 1 or not re.fullmatch(r"[0-9]{4}-?(0[1-9]|1[0-2])", next(iter(periods))):
            raise ValueError("期间覆盖必须且只能包含一个有效期间")


async def require_period_coverage(db, model, field, period, hashes):
    from sqlalchemy import select, text

    await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"), {"lock_key": f"warehouse_snapshot:{model.__table__.name}:{period}"})
    stale = select(model.pk_hash).where(getattr(model, field) == period, model.pk_hash.not_in(hashes)).limit(1)
    if await db.scalar(stale) is not None:
        raise ValueError("期间存在缺行，未核实快照完整性，已停止覆盖")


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
