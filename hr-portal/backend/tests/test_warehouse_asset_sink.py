from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.warehouse.asset_sink import WarehouseAssetSink, _business_key_hash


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
@pytest.mark.parametrize('asset', ['org_tree', 'cost_center_tree', 'mode_probe'])
async def test_legacy_replace_never_clears_unverified_batch(asset):
    db = AsyncMock()
    with pytest.raises(ValueError, match='完整快照'):
        await WarehouseAssetSink(db).write(target_asset=asset, write_mode='replace', primary_key=None, field_whitelist=[], rows=[])
    db.execute.assert_not_awaited()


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