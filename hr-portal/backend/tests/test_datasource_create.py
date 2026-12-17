from types import SimpleNamespace

import pytest

from app.datasources import router


pytestmark = pytest.mark.asyncio


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    def __init__(self, insert_result, existing):
        self.insert_result = insert_result
        self.existing = existing
        self.committed = False

    async def execute(self, _statement):
        return FakeResult(self.insert_result)

    async def commit(self):
        self.committed = True

    async def scalar(self, _statement):
        return self.existing

    async def get(self, _model, _id):
        return self.existing


def body():
    return router.DataSourceCreateIn(table_name="ods_unique", table_label="唯一来源")


async def test_only_explicit_snapshot_save_binds_scope_and_changes_invalidate_it(monkeypatch):
    from unittest.mock import AsyncMock
    from app.datasources.policy import snapshot_scope

    ds = SimpleNamespace(id=1, table_name='probe', source_type='beisen_api', settings={}, secrets_encrypted={}, ingestion_mode=None)
    db = FakeSession(None, ds)
    db.refresh = AsyncMock()
    monkeypatch.setattr(router, '_to_out', lambda source: source)
    monkeypatch.setattr(router, '_resolve_ingestion_policy', AsyncMock(return_value=(
        'full_snapshot', 'incremental_upsert', 'mark_inactive', ['id'])))
    monkeypatch.setattr('app.scheduler.service.upsert_job', AsyncMock(return_value=SimpleNamespace(id=1)))
    monkeypatch.setattr('app.scheduler.engine.get_engine', lambda: SimpleNamespace(reload_job=AsyncMock()))
    async def save(scope, mode='current_snapshot'):
        payload = router.DataSourceUpdateIn(settings={'company': scope, '_snapshot_scope': 'forged'}, ingestion_mode=mode)
        await router.update_datasource(1, payload, db=db)
    await save('all', None)
    assert '_snapshot_scope' not in ds.settings
    await save('all')
    assert ds.settings['_snapshot_scope'] == snapshot_scope(['probe', 'beisen_api', {'company': 'all'}])
    await save('A')
    assert '_snapshot_scope' not in ds.settings
    await save('A')
    assert ds.settings['_snapshot_scope'] == snapshot_scope(['probe', 'beisen_api', {'company': 'A'}])


async def test_wiki_snapshot_save_uses_server_binding_and_rejects_silent_retarget(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.datasources.policy import snapshot_scope

    settings = {'FEISHU_WIKI_URL_OR_TOKEN': 'fixture', 'FEISHU_SHEET_ID': 's1', 'FEISHU_RANGE': 'B3:D6'}
    ds = SimpleNamespace(id=1, table_name='probe', source_type='feishu_sheet', settings=settings,
                         secrets_encrypted={}, ingestion_mode='current_snapshot')
    db = FakeSession(None, ds)
    db.refresh = AsyncMock()
    monkeypatch.setattr(router, '_to_out', lambda source: source)
    monkeypatch.setattr(router, '_resolve_ingestion_policy', AsyncMock(return_value=(
        'full_snapshot', 'incremental_upsert', 'mark_inactive', ['id'])))
    monkeypatch.setattr('app.scheduler.service.upsert_job', AsyncMock(return_value=SimpleNamespace(id=1)))
    monkeypatch.setattr('app.scheduler.engine.get_engine', lambda: SimpleNamespace(reload_job=AsyncMock()))
    resolve = AsyncMock(side_effect=['a' * 64, 'b' * 64, RuntimeError('核验失败')])
    monkeypatch.setattr(router, 'make_client', lambda *_: SimpleNamespace(snapshot_wiki_scope=resolve))
    payload = router.DataSourceUpdateIn(settings={**settings, '_snapshot_scope': {'wiki': 'forged'}}, ingestion_mode='current_snapshot')
    await router.update_datasource(1, payload, db=db)
    binding = {'config': snapshot_scope(['probe', 'feishu_sheet', settings]), 'wiki': 'a' * 64}
    assert ds.settings == {**settings, '_snapshot_scope': binding}
    for status in (409, 422):
        db.committed = False
        with pytest.raises(HTTPException) as exc:
            await router.update_datasource(1, payload, db=db)
        assert exc.value.status_code == status and not db.committed
        assert ds.settings['_snapshot_scope'] == binding


@pytest.mark.parametrize('mode', ['current_snapshot', 'incremental_upsert', None])
async def test_resave_cannot_silently_rekey_an_existing_source(monkeypatch, mode):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException

    ds = SimpleNamespace(table_name='market_probe', business_key_fields=['legacy_key'], settings={'original': True})
    db = FakeSession(None, ds)
    keys = ['family', 'category', 'position', 'detail', 'level']
    monkeypatch.setattr(router, '_resolve_ingestion_policy', AsyncMock(return_value=(
        'full_snapshot', 'incremental_upsert', 'mark_inactive', keys)))
    payload = router.DataSourceUpdateIn(ingestion_mode=mode, business_key_fields=keys)
    with pytest.raises(HTTPException) as exc:
        await router.update_datasource(1, payload, db=db)
    assert exc.value.status_code == 409 and not db.committed
    assert ds.business_key_fields == ['legacy_key'] and ds.settings == {'original': True}


async def test_create_datasource_returns_existing_record_on_table_conflict():
    existing = SimpleNamespace(
        id=9, table_name="ods_unique", table_label="已有来源", source_type="upload",
        schedule="手动触发", settings={"kept": True}, secrets_encrypted={}, is_active=False,
        ingestion_mode=None, sync_semantics=None, write_strategy=None, missing_row_strategy=None,
        business_key_fields=[], last_sync_at=None, last_status="pending", last_rows=None,
        last_message=None,
    )
    response = SimpleNamespace(status_code=None)
    db = FakeSession(None, existing)

    result = await router.create_datasource(body(), response, SimpleNamespace(), db)

    assert db.committed is True
    assert response.status_code == 200
    assert result.id == 9
    assert result.settings == {"kept": True}


async def test_create_datasource_returns_new_record_when_insert_succeeds():
    created = SimpleNamespace(
        id=10, table_name="ods_unique", table_label="唯一来源", source_type="http_api",
        schedule="", settings={}, secrets_encrypted={}, is_active=True,
        ingestion_mode=None, sync_semantics=None, write_strategy=None, missing_row_strategy=None,
        business_key_fields=[], last_sync_at=None, last_status="pending", last_rows=None,
        last_message=None,
    )
    response = SimpleNamespace(status_code=None)
    db = FakeSession(10, created)

    result = await router.create_datasource(body(), response, SimpleNamespace(), db)

    assert db.committed is True
    assert result.id == 10
