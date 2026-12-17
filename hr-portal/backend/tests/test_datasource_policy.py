import pytest

from app.datasources.policy import group_by_fields, resolve_policy, validate_batch


@pytest.mark.parametrize('mode,rows', [
    ('current_snapshot', []),
    ('incremental_upsert', [{'month': '202611'}]),
    ('incremental_upsert', [{'month': '202611', 'id': '  '}]),
    ('incremental_upsert', [{'month': '202611', 'id': 'a||b'}]),
    ('period_full_snapshot', []),
    ('period_full_snapshot', [{'month': '202613', 'id': '01'}]),
    ('period_full_snapshot', [{'month': '202611', 'id': '01'}] * 2),
    ('period_full_snapshot', [{'month': month, 'id': '01'} for month in ('202611', '202612')]),
])
def test_reject_invalid_batch_before_writes(mode, rows):
    with pytest.raises(ValueError):
        validate_batch(rows, ['month', 'id'], mode, 'month')


def test_sparse_batch_retains_distinct_field_sets():
    rows = [{'month': '202611', 'id': '01', 'value': 0}, {'month': '202611', 'id': '1'}]
    validate_batch(rows, ['month', 'id'], 'period_full_snapshot', 'month')
    assert list(group_by_fields(rows)) == [[rows[0]], [rows[1]]]
    validate_batch([], ['id'], 'incremental_upsert')
    with pytest.raises(ValueError):
        validate_batch(rows, ['id'], 'period_full_snapshot', 'month')


def test_policy_modes_map_to_shared_contract():
    assert resolve_policy(
        ingestion_mode="current_snapshot",
        sync_semantics=None,
        write_strategy=None,
        missing_row_strategy=None,
        business_key_fields=["id"],
    ).sync_semantics == "full_snapshot"
    assert resolve_policy(
        ingestion_mode="incremental_upsert",
        sync_semantics=None,
        write_strategy=None,
        missing_row_strategy=None,
        business_key_fields=["id"],
    ).missing_row_strategy == "keep_history"
    assert resolve_policy(
        ingestion_mode="append",
        sync_semantics=None,
        write_strategy=None,
        missing_row_strategy=None,
        business_key_fields=[],
    ).write_strategy == "append"
    assert resolve_policy(
        ingestion_mode="period_full_snapshot",
        sync_semantics=None,
        write_strategy=None,
        missing_row_strategy=None,
        business_key_fields=["month", "id"],
        is_period=True,
    ).missing_row_strategy == "hard_delete"


def test_policy_defaults_to_current_snapshot_for_legacy_non_period_sources():
    policy = resolve_policy(
        ingestion_mode=None,
        sync_semantics=None,
        write_strategy=None,
        missing_row_strategy=None,
        business_key_fields=["id"],
        is_period=False,
    )
    assert policy.mode == "current_snapshot"
    assert policy.sync_semantics == "full_snapshot"


def test_period_mode_is_rejected_for_non_period_sources():
    with pytest.raises(ValueError, match="期间资产"):
        resolve_policy(
            ingestion_mode="period_full_snapshot",
            sync_semantics=None,
            write_strategy=None,
            missing_row_strategy=None,
            business_key_fields=["id"],
            is_period=False,
        )
