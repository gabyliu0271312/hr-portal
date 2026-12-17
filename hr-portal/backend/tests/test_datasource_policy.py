import pytest

from app.datasources.policy import (
    SnapshotEvidence, group_by_fields, require_snapshot_evidence, resolve_policy, snapshot_scope, validate_batch,
)


@pytest.mark.parametrize('mode', ['current_snapshot', 'period_full_snapshot'])
def test_snapshot_requires_independent_counts_and_termination(mode):
    scope = snapshot_scope({'report': 'a', 'filters': {'company': ['a', 'b']}})
    assert scope == snapshot_scope({'filters': {'company': ['a', 'b']}, 'report': 'a'})
    assert scope != snapshot_scope({'report': 'a', 'filters': {'company': ['a']}})
    rows = [{'id': 'a'}]
    require_snapshot_evidence(mode, rows, SnapshotEvidence(1, 1, True, scope))
    for bad in (None, {'received_rows': 1}, SnapshotEvidence(2, 1, True, scope),
                SnapshotEvidence(2, 2, True, scope), SnapshotEvidence(1, 1, False, scope),
                SnapshotEvidence(True, 1, True, scope), SnapshotEvidence(1, 1, True, '')):
        with pytest.raises(ValueError, match='完整性'):
            require_snapshot_evidence(mode, rows, bad)
    with pytest.raises(ValueError, match='空数据'):
        require_snapshot_evidence(mode, [], SnapshotEvidence(0, 0, True, scope))
    for other in ('append', 'incremental_upsert'):
        require_snapshot_evidence(other, rows, None)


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


def test_period_snapshot_requires_identical_keys_and_month():
    from app.datasources.policy import period_snapshot_keys

    def keys(rows):
        return period_snapshot_keys(rows, ['month', 'id'], 'month', '2026-12')

    row = {'month': '202612', 'id': '001'}
    assert keys([row]) != keys([{**row, 'id': '002'}])
    for rows in ([], [row, row], [{**row, 'month': '202611'}], [{**row, 'pk_hash': 'other'}]):
        with pytest.raises(ValueError):
            keys(rows)


@pytest.mark.parametrize('mode', [None, 'period_full_snapshot'])
def test_period_asset_rejects_legacy_incremental_policy(mode):
    with pytest.raises(ValueError, match='期间覆盖'):
        resolve_policy(ingestion_mode=mode, sync_semantics='incremental_upsert', write_strategy='incremental_upsert',
                       missing_row_strategy='keep_history', business_key_fields=['month', 'code'], is_period=True)


def test_period_coverage_rejects_cross_month_hash_and_duplicate_history():
    from app.datasources.policy import covered_period_history, period_snapshot_keys

    row = {'month': '202612', 'code': 'A'}
    keys = ['month', 'code']
    digest, = period_snapshot_keys([row], keys, 'month', '202612')
    for history in ([row, row], [dict(row, month='202611', pk_hash=digest)], [dict(row, pk_hash='wrong')]):
        with pytest.raises(ValueError):
            covered_period_history(history, [row], keys, 'month', '202612')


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
