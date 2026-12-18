from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.datasources.policy import SnapshotEvidence
from app.warehouse.asset_sink import WarehouseAssetSink, _business_key_hash


@pytest.mark.asyncio
@pytest.mark.parametrize('physical', ['master_records_3', 'master_records_rel_7', 'source_view'])
async def test_warehouse_alias_cannot_write_master_records_or_views(monkeypatch, physical):
    from sqlalchemy import MetaData, Table
    from app.data.models import DATA_TABLES

    db = AsyncMock()
    db.scalar.side_effect = [SimpleNamespace(asset_status='published', is_period=False), False]
    db.execute.return_value = SimpleNamespace(scalars=lambda: [
        SimpleNamespace(column_code='code', display_order=0, is_pk_part=True)])
    model = SimpleNamespace(__table__=Table(physical, MetaData(), schema='public'))
    monkeypatch.setitem(DATA_TABLES, 'source_view', model)
    rows = [{'code': '001'}]
    monkeypatch.setattr('app.warehouse.asset_sink.validate_rows_for_asset', AsyncMock(return_value=rows))
    with pytest.raises(ValueError, match='物理表' if physical == 'source_view' else '受控主数据服务'):
        await WarehouseAssetSink(db).write(target_asset='source_view', write_mode='incremental_upsert',
            primary_key='code', field_whitelist=['code'], rows=rows)
    db.execute.assert_awaited_once()
    db.flush.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['current_snapshot', 'incremental_upsert', 'append'])
async def test_explicit_mode_ignores_other_pull_source_and_checks_all_keys(mode):
    cols = [SimpleNamespace(column_code=code, display_order=i, is_pk_part=i < 2) for i, code in enumerate(['month', 'staff_no', 'tag'])]
    db = SimpleNamespace(
        scalar=AsyncMock(return_value=SimpleNamespace(asset_status='published', is_period=False)),
        execute=AsyncMock(return_value=SimpleNamespace(scalars=lambda: cols)),
    )
    sink = WarehouseAssetSink(db)
    params = dict(target_asset='mode_probe', write_mode=mode, primary_key=None, field_whitelist=['month', 'staff_no', 'tag'])
    with pytest.raises(ValueError, match='业务主键'):
        await sink.write(**params, rows=[{'month': '202611'}])
    db.scalar.assert_awaited_once()
    with pytest.raises(ValueError, match='业务主键'):
        await sink.write(**params, rows=[{'month': '202611', 'staff_no': None}])
    for empty in ('', '  '):
        with pytest.raises(ValueError, match='空字符串'):
            await sink.write(**params, rows=[{'month': '202611', 'staff_no': '01', 'tag': empty}])
    with pytest.raises(ValueError, match='全部业务主键'):
        await sink.write(**{**params, 'primary_key': 'month'}, rows=[])


@pytest.mark.asyncio
async def test_period_does_not_ignore_conflicting_node_key():
    db = AsyncMock()
    db.scalar.return_value = SimpleNamespace(asset_status='published', is_period=True, period_col='month')
    db.execute.return_value = SimpleNamespace(scalars=lambda: [
        SimpleNamespace(column_code=key, display_order=i, is_pk_part=True) for i, key in enumerate(['month', 'code'])
    ])
    with pytest.raises(ValueError, match='全部业务主键'):
        await WarehouseAssetSink(db).write(target_asset='mode_probe', write_mode='period_full_snapshot',
            primary_key='month', field_whitelist=['month', 'code'], rows=[{'month': '202612', 'code': 'A'}])
    db.flush.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('asset', ['org_tree', 'cost_center_tree', 'mode_probe'])
async def test_legacy_replace_never_clears_unverified_batch(asset):
    db = AsyncMock()
    with pytest.raises(ValueError, match='完整快照'):
        await WarehouseAssetSink(db).write(target_asset=asset, write_mode='replace', primary_key=None, field_whitelist=[], rows=[])
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['current_snapshot', 'period_full_snapshot', 'upsert'])
@pytest.mark.parametrize('proof', [None, SnapshotEvidence(2, 1, True, 'a' * 64), SnapshotEvidence(1, 1, False, 'a' * 64)])
async def test_first_nonempty_snapshot_requires_complete_source_before_writes(mode, proof):
    asset = SimpleNamespace(asset_status='published', is_period=mode == 'period_full_snapshot', period_col='month')
    source = SimpleNamespace(ingestion_mode='current_snapshot', sync_semantics=None, write_strategy=None,
                             missing_row_strategy=None, business_key_fields=['month'])
    columns = [SimpleNamespace(column_code='month', display_order=0, is_pk_part=True)]
    db = AsyncMock()
    db.scalar.side_effect = [asset, source]
    db.execute.return_value = SimpleNamespace(scalars=lambda: columns)
    with pytest.raises(ValueError, match='快照完整性'):
        await WarehouseAssetSink(db).write(target_asset='mode_probe', write_mode=mode, primary_key=None,
            field_whitelist=['month'], rows=[{'month': '202611'}], snapshot_evidence=proof)
    db.execute.assert_awaited_once()
    db.flush.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('asset', ['org_tree', 'mode_probe'])
@pytest.mark.parametrize('source', [
    None,
    SimpleNamespace(ingestion_mode=None, sync_semantics=None),
    SimpleNamespace(ingestion_mode='incremental_upsert', sync_semantics='full_snapshot',
                    write_strategy='incremental_upsert', missing_row_strategy='hard_delete', business_key_fields=['code']),
    SimpleNamespace(ingestion_mode='incremental_upsert', sync_semantics=None,
                    write_strategy=None, missing_row_strategy=None, business_key_fields=['other_key']),
])
async def test_legacy_upsert_rejects_unproven_or_conflicting_source(asset, source):
    db = AsyncMock()
    db.scalar.side_effect = [SimpleNamespace(asset_status='published', is_period=False), source]
    with pytest.raises(ValueError, match='旧写入模式'):
        await WarehouseAssetSink(db).write(target_asset=asset, write_mode='upsert', primary_key='code',
            field_whitelist=['code'], rows=[{'code': 'A'}])
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['upsert', 'current_snapshot'])
async def test_tree_preserves_missing_nodes_and_omitted_or_unapproved_fields(mode, monkeypatch):
    from app.warehouse import asset_sink_tree as tree
    db = AsyncMock()
    source = SimpleNamespace(ingestion_mode=None, sync_semantics='incremental_upsert',
                             write_strategy='incremental_upsert', missing_row_strategy='keep_history', business_key_fields=['code'])
    asset = SimpleNamespace(asset_status='published', is_period=False)
    db.scalar.side_effect = [asset, source if mode == 'upsert' else asset]
    root = SimpleNamespace(id=1, code=tree._ORG_ROOT_CODE, level=0)
    parent = SimpleNamespace(id=2, code='P', parent_id=1, is_active=True)
    child = SimpleNamespace(id=3, code='C', parent_id=2, is_active=False, name='保留')
    db.execute.return_value = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [root, parent, child]))
    monkeypatch.setattr(tree, '_resolve_tree_roles', AsyncMock(return_value={
        tree._TREE_ROLE_CODE: 'code', tree._TREE_ROLE_NAME: 'name', tree._TREE_ROLE_PARENT: 'parent', tree._TREE_ROLE_ACTIVE: 'status',
    }))
    monkeypatch.setattr('app.datasources.sync_service._recompute_tree_paths', AsyncMock())
    params = dict(target_asset='org_tree', write_mode=mode, primary_key='code', field_whitelist=['code', 'name', 'parent'],
                  rows=[{'code': 'C', 'status': '启用'}])
    sink = WarehouseAssetSink(db)
    if mode == 'current_snapshot':
        with pytest.raises(ValueError, match='快照完整性'):
            await sink.write(**params)
        db.execute.assert_not_awaited()
        params['snapshot_evidence'] = SnapshotEvidence(1, 1, True, 'a' * 64)
    result = await sink.write(**params)
    assert result['write_mode'] == ('incremental_upsert' if mode == 'upsert' else mode)
    assert result['deleted_count'] == 0 and parent.is_active
    assert (child.name, child.parent_id, child.is_active, child.level) == ('保留', 2, False, 2)
    db.delete.assert_not_awaited()


def test_business_key_hash_is_stable_and_business_key_specific():
    assert _business_key_hash({"employ_no": "107130", "name": "A"}, "employ_no") == _business_key_hash(
        {"employ_no": "107130", "name": "B"}, "employ_no"
    )
    assert _business_key_hash({"employ_no": "107130"}, "employ_no") != _business_key_hash(
        {"employ_no": "107131"}, "employ_no"
    )


def test_business_key_hash_uses_all_declared_key_columns_and_keeps_leading_zero():
    row = {"cost_period": "202607", "employee_no": "00123", "code": "PRJ-A001"}

    assert _business_key_hash(row, ["cost_period", "employee_no", "code"]) == _business_key_hash(
        {**row, "employee_no": "00123", "name": "张三"},
        ("cost_period", "employee_no", "code"),
    )
    assert _business_key_hash(row, ["cost_period", "employee_no", "code"]) != _business_key_hash(
        {**row, "employee_no": "123"},
        ["cost_period", "employee_no", "code"],
    )