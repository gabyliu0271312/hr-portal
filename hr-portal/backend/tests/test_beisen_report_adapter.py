import httpx
import pytest

from app.datasources.beisen_client import BeisenApiClient, BeisenReportClient, FeishuBitableClient, HttpGenericClient
from app.datasources.policy import SnapshotEvidence, snapshot_scope
from app.ucp.beisen_report_adapter import beisen_report_pull_adapter


@pytest.mark.asyncio
async def test_beisen_trusted_ip_error_is_exposed(monkeypatch):
    class Client:
        def __init__(self, *_args, **_kwargs):
            pass

        async def get_grid_data(self, **_kwargs):
            request = httpx.Request("GET", "https://openapi.italent.cn/Ocean/api/v2/Reports/GridData")
            response = httpx.Response(403, request=request, text="\u5f53\u524d\u4f01\u4e1a\u5df2\u8bbe\u7f6eOpenAPI\u8c03\u7528\u53d7\u4fe1IP")
            raise httpx.HTTPStatusError("forbidden", request=request, response=response)

    monkeypatch.setattr("app.ucp.beisen_report_adapter.BeisenReportClient", Client)

    result = await beisen_report_pull_adapter(
        {"object_config": {"report_id": "report-1"}},
        {"BEISEN_APP_KEY": "key", "BEISEN_APP_SECRET": "secret"},
        db=None,
    )

    assert result.status == "failed"
    assert result.error_code == "BEISEN_TRUSTED_IP_REQUIRED"


@pytest.fixture
def pages(monkeypatch):
    from unittest.mock import AsyncMock

    responses = []

    def handle(request):
        if request.method == "POST" and request.url.path.endswith("/internal"):
            return httpx.Response(200, json={"tenant_access_token": "mock"})
        return httpx.Response(200, json=responses.pop(0))

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handle), **kw))
    monkeypatch.setattr("app.datasources.beisen_client._get_token", AsyncMock(return_value="mock"))
    monkeypatch.setattr("asyncio.sleep", AsyncMock())
    return responses


def report_client():
    return BeisenReportClient(
        {"BEISEN_TOKEN_URL": "https://test/token", "BEISEN_DATA_URL": "https://test/grid", "BEISEN_REPORT_ID": "r1"},
        {"BEISEN_APP_KEY": "key", "BEISEN_APP_SECRET": "secret"},
    )


@pytest.mark.asyncio
async def test_master_report_checks_header_subset_and_returns_untouched_rows(pages):
    credential = {'app_id': 'k', 'app_secret': 's'}
    params = {'object_config': {'report_id': 'r1'}, 'connection_config': {
        'BEISEN_TOKEN_URL': 'https://test/token', 'BEISEN_HEADER_URL': 'https://test/header',
        'BEISEN_DATA_URL': 'https://test/data',
    }}
    key = {'id': 'staff_no', 'title': '工号', 'dataType': 'string'}
    other = {'id': 'other', 'title': '可选'}
    expected = report_client().report_fields({'data': {'columns': [key]}})
    rows = [{'staff_no': '0001', 'other': None}, {'staff_no': '0002'}]
    grid = {'data': {'datas': rows, 'total': 2}}
    pages.extend([{'data': {'columns': [other, key]}}, grid])
    result = await beisen_report_pull_adapter(params, credential, None, raw_records=True, expected_fields=expected)
    assert result.status == 'success' and result.data == rows and result.snapshot_evidence is not None
    for columns in ([], [other], [key, key], [dict(key, id='new')], [dict(key, title='替换')],
                    [dict(key, dataType='number')], [dict(key, isSensitive=True)]):
        pages.extend([{'data': {'columns': columns}}, grid])
        result = await beisen_report_pull_adapter(params, credential, None, raw_records=True, expected_fields=expected)
        assert result.status == 'failed' and not result.data and pages.pop() == grid
    for change in ({'columns': [other]}, {'reportId': 'other'}):
        pages.extend([{'data': {'columns': [key]}}, {'data': {**grid['data'], **change}}])
        result = await beisen_report_pull_adapter(params, credential, None, raw_records=True, expected_fields=expected)
        assert result.status == 'failed' and not result.data
    pages.extend([{'data': {'columns': []}}, grid])
    legacy = await beisen_report_pull_adapter(params, credential, None, raw_records=True)
    assert legacy.status == 'success' and legacy.data == rows


@pytest.mark.asyncio
async def test_report_evidence_bound_to_request_and_reset_on_incomplete_retry(pages):
    client = report_client()
    pages.extend([
        {"data": {"totalRecords": "2", "page": 1, "datas": [{"id": 1}]}},
        {"data": {"totalRecords": 2, "page": 2, "datas": [{"id": 2}]}},
        {"data": {"totalRecords": 2, "hasMore": False, "datas": [{"id": 1}]}},
    ])
    assert await client.get_grid_data(page_size=1) == [{"id": 1}, {"id": 2}]
    assert client.snapshot_evidence == SnapshotEvidence(2, 2, True, snapshot_scope(client.settings))
    assert await client.get_grid_data() == [{"id": 1}]
    assert client.snapshot_evidence is None


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [
    {"page": 1}, {"page": 3}, {"total": 3}, {"total": None}, {"hasMore": True}, {"totalPages": 3},
    {"snapshotId": "other"}, {"filterHash": "other"}, {"truncated": True}, {"reportId": "r2"}, {"datas": [None]}, {"datas": [{"id": 2}, {"id": 2}]},
])
async def test_report_does_not_certify_inconsistent_pages_even_with_matching_count(pages, override):
    pages.extend([
        {"data": {"total": 2, "datas": [{"id": 1}]}},
        {"data": {"total": 2, "datas": [{"id": 2}], **override}},
    ])
    client = report_client()
    assert len(await client.get_grid_data(page_size=1)) == 2
    assert client.snapshot_evidence is None


@pytest.mark.asyncio
async def test_report_first_nonempty_batch_without_total_or_recovered_from_overlap_has_no_proof(pages):
    pages.extend([
        {"data": {"hasMore": False, "datas": [{"id": 1}]}},
        {"data": {"total": 2, "datas": [{"id": 1}]}},
        {"data": {"total": 2, "datas": [{"id": 1}]}},
        {"data": {"total": 2, "datas": []}},
        {"data": {"total": 2, "datas": [{"id": 2}]}},
    ])
    client = report_client()
    assert len(await client.get_grid_data()) == 1
    assert client.snapshot_evidence is None
    assert len(await client.get_grid_data(page_size=1)) == 2
    assert client.snapshot_evidence is None


@pytest.mark.asyncio
@pytest.mark.parametrize("start, valid", [(1, True), (2, False)])
async def test_api_first_page_and_filtered_scope(pages, start, valid):
    settings = {"BEISEN_API_TOKEN_URL": "https://test/token", "BEISEN_API_DATA_URL": "https://test/api",
                "BEISEN_API_BODY_TEMPLATE": {"pageIndex": start, "pageSize": 1, "company": "A"}}
    client = BeisenApiClient(settings, {"BEISEN_API_APP_KEY": "key", "BEISEN_API_APP_SECRET": "secret"})
    pages.extend([{"data": {"total": 2, "items": [{"id": i}], "hasMore": i == 1}} for i in (1, 2)])
    assert len(await client.fetch()) == 2
    assert client.snapshot_evidence == (SnapshotEvidence(2, 2, True, snapshot_scope(settings)) if valid else None)
    pages.append({"data": {"total": 1, "items": [None, {"id": 1}]}})
    assert await client.fetch() == [{"id": 1}]
    assert client.snapshot_evidence is None


@pytest.mark.asyncio
@pytest.mark.parametrize("limit, second_id, valid", [(1, "b", False), (2, "a", False), (2, "b", True)])
async def test_bitable_cap_and_duplicate_record_never_prove_completeness(pages, limit, second_id, valid):
    settings = {"FEISHU_BITABLE_APP_TOKEN": "app", "FEISHU_BITABLE_TABLE_ID": "table",
                "FEISHU_BITABLE_MAX_RECORDS": limit, "FEISHU_BITABLE_PAGE_SIZE": 1}
    client = FeishuBitableClient(settings, {"FEISHU_APP_ID": "id", "FEISHU_APP_SECRET": "secret"})
    pages.extend([{"data": {"total": 2, "items": [{"record_id": key, "fields": {"id": i}}],
                            "has_more": i == 1, "page_token": "next" if i == 1 else None}}
                  for i, key in enumerate(("a", second_id), 1)])
    assert len(await client.fetch()) == limit
    assert client.snapshot_evidence == (SnapshotEvidence(2, 2, True, snapshot_scope(settings)) if valid else None)


@pytest.mark.asyncio
async def test_sheet_changed_credentials_do_not_reuse_cached_token(monkeypatch, pages):
    from app.datasources.beisen_client import FeishuSheetClient

    monkeypatch.setattr('app.datasources.beisen_client._token_store', {})
    settings = {'FEISHU_SPREADSHEET_TOKEN': 'sheet', 'FEISHU_TOKEN_URL': 'https://test/token'}
    pages.extend([{'tenant_access_token': 'first'}, {'tenant_access_token': 'second'}])
    for secret, expected in [('a', 'first'), ('a', 'first'), ('b', 'second')]:
        client = FeishuSheetClient(settings, {'FEISHU_APP_ID': 'app', 'FEISHU_APP_SECRET': secret})
        assert await client.get_token() == expected


def test_sheet_short_row_is_not_an_explicit_clear():
    from app.datasources.beisen_client import FeishuSheetClient

    sheet = FeishuSheetClient({}, {})
    assert sheet._values_to_rows([['id', 'active'], [1], [2, None], [3, False]]) == [
        {'id': 1}, {'id': 2, 'active': None}, {'id': 3, 'active': False},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize('meta, valid', [({}, True), ({'page': 2}, False), ({'hasMore': True}, False), ({'nextCursor': 'more'}, False),
                                         ({'truncated': True}, False), ({'total': 2}, False)])
async def test_http_requires_consistent_first_and_last_page(pages, meta, valid):
    pages.append({'data': {'items': [{'id': 1}], 'total': 1, 'page': 1, 'hasMore': False, **meta}})
    client = HttpGenericClient({'HTTP_BASE_URL': 'https://test/api'}, {})
    assert await client.fetch() == [{'id': 1}]
    assert (client.snapshot_evidence is not None) == valid


@pytest.mark.asyncio
async def test_generic_http_one_response_is_not_proof(pages):
    pages.append({"items": [{"id": 1}], "total": 1})
    client = HttpGenericClient({"HTTP_BASE_URL": "https://test/api"}, {})
    assert await client.fetch() == [{"id": 1}]
    assert client.snapshot_evidence is None
