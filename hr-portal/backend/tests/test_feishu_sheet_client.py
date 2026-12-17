import httpx
import pytest

from app.datasources.beisen_client import FeishuSheetClient
from app.datasources.policy import SnapshotEvidence, require_snapshot_evidence, snapshot_scope


pytestmark = pytest.mark.asyncio


def make_client(chunk_size=1000):
    return FeishuSheetClient(
        {"FEISHU_ROW_CHUNK_SIZE": str(chunk_size)},
        {"FEISHU_APP_ID": "app", "FEISHU_APP_SECRET": "secret"},
    )


async def test_chunked_fetch_continues_after_short_and_empty_chunks(monkeypatch):
    client = make_client(chunk_size=2)
    requested = []
    responses = {
        "sheet!A1:D2": [["name"], ["first"]],
        "sheet!A3:D4": [],
        "sheet!A5:D5": [["last"]],
    }

    async def fake_fetch(_http, _spreadsheet, _token, read_range):
        requested.append(read_range)
        return responses[read_range]

    monkeypatch.setattr(client, "_fetch_value_range", fake_fetch)

    values = await client._fetch_values_chunked(None, "sheet-token", "token", "sheet!A1:D5")

    assert requested == ["sheet!A1:D2", "sheet!A3:D4", "sheet!A5:D5"]
    assert values == [["name"], ["first"], ["last"]]


async def test_chunked_fetch_splits_90221_range_in_order(monkeypatch):
    client = make_client(chunk_size=4)
    requested = []

    async def fake_fetch(_http, _spreadsheet, _token, read_range):
        requested.append(read_range)
        if read_range == "sheet!A1:D4":
            raise RuntimeError("飞书表格读取失败 (code=90221): too large")
        return [[read_range]]

    monkeypatch.setattr(client, "_fetch_value_range", fake_fetch)

    values = await client._fetch_values_chunked(None, "sheet-token", "token", "sheet!A1:D4")

    assert requested == ["sheet!A1:D4", "sheet!A1:D2", "sheet!A3:D4"]
    assert values == [["sheet!A1:D2"], ["sheet!A3:D4"]]


async def test_chunked_fetch_reports_single_row_90221(monkeypatch):
    client = make_client()

    async def fake_fetch(_http, _spreadsheet, _token, _read_range):
        raise RuntimeError("飞书表格读取失败 (code=90221): too large")

    monkeypatch.setattr(client, "_fetch_value_range", fake_fetch)

    with pytest.raises(RuntimeError, match=r"单行仍超过 10MB.*sheet!A1:D1"):
        await client._fetch_values_chunked(None, "sheet-token", "token", "sheet!A1:D1")


KEYS = {"employee_no": "工号"}


def sheet_response(area, values):
    return {
        "code": 0,
        "data": {
            "spreadsheetToken": "private-sheet-token", "revision": 18,
            "valueRange": {"range": area, "majorDimension": "ROWS", "revision": 18, "values": values},
        },
    }


@pytest.fixture
def sheet(monkeypatch):
    calls = []
    replies = {
        "s1!B3:D4": sheet_response("s1!B3:D4", [["地区", "工号", "备注"], ["北", "01"]]),
        "s1!B5:D6": sheet_response("s1!B5:D6", [[None, None, None], ["南", "02", None]]),
        "s1!C3:C4": sheet_response("s1!C3:C4", [["工号"], ["01"]]),
        "s1!C5:C6": sheet_response("s1!C5:C6", [[None], ["02"]]),
    }

    def respond(request):
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer private-access-token"
        if request.url.path == '/open-apis/wiki/v2/spaces/get_node':
            assert request.url.params['token'] == 'wiki-private'
            calls.append('wiki')
            return httpx.Response(200, json={'code': 0, 'data': {'node': replies['wiki']}})
        if request.url.path == '/open-apis/sheets/v3/spreadsheets/private-sheet-token/sheets/query':
            calls.append('grid')
            return httpx.Response(200, json=replies['grid'].pop(0))
        assert request.url.path.startswith("/open-apis/sheets/v2/spreadsheets/private-sheet-token/values/")
        area = request.url.path.split("/")[-1]
        calls.append(area)
        reply = replies[area]
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(200, json=reply)

    async def get_token(self):
        return "private-access-token"

    def make(**overrides):
        settings = {
            "FEISHU_SPREADSHEET_TOKEN": "private-sheet-token", "FEISHU_SHEET_ID": "s1",
            "FEISHU_RANGE": "B3:D6", "FEISHU_ROW_CHUNK_SIZE": 2, **overrides,
        }
        return FeishuSheetClient(settings, {"FEISHU_APP_ID": "app", "FEISHU_APP_SECRET": "secret"})

    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(FeishuSheetClient, "get_token", get_token)
    return make, replies, calls


@pytest.mark.parametrize('explicit_id', [True, False])
async def test_wiki_snapshot_resolves_again_and_stops_before_read_on_target_change(sheet, caplog, explicit_id):
    make, replies, calls = sheet
    caplog.set_level('INFO')
    replies['wiki'] = dict(node_token='wiki-private', obj_type='sheet', obj_token='private-sheet-token')
    settings = dict(FEISHU_SPREADSHEET_TOKEN='', FEISHU_SHEET_ID='s1' if explicit_id else '',
                    FEISHU_WIKI_URL_OR_TOKEN='wiki-private' if explicit_id else 'https://example.org/wiki/wiki-private?sheet=s1')
    binding = await make(**settings).snapshot_wiki_scope()
    assert len(binding) == 64 and calls == ['wiki']
    client = make(**settings)
    rows = await client.fetch(snapshot=True, key_fields=KEYS, wiki_scope=binding)
    assert calls[:2] == ['wiki', 'wiki'] and len(rows) == client.snapshot_evidence.expected_rows == 2
    assert client.settings['FEISHU_SPREADSHEET_TOKEN'] == ''
    calls.clear()
    replies['wiki']['obj_token'] = 'other-token'
    with pytest.raises(RuntimeError, match='变化'):
        await client.fetch(snapshot=True, key_fields=KEYS, wiki_scope=binding)
    assert client.snapshot_evidence is None and calls == ['wiki']
    replies['wiki']['node_token'] = 'other-node'
    with pytest.raises(RuntimeError, match='核验失败'):
        await client.fetch(snapshot=True, key_fields=KEYS, wiki_scope=binding)
    assert 'wiki-private' not in caplog.text and 'private-sheet-token' not in caplog.text


@pytest.mark.parametrize('settings', [
    {'FEISHU_SHEET_ID': ''}, {'FEISHU_RANGE': 'B1:D'}, {'FEISHU_SHEET_RANGE': 'other!B3:D6'},
    {'FEISHU_WIKI_URL_OR_TOKEN': 'https://example.org/wiki/wiki-private?sheet=other'},
    {'FEISHU_WIKI_URL_OR_TOKEN': 'https://example.org/wiki/wiki-private?sheet=s1&sheet=other'},
    {'FEISHU_TOKEN_URL': 'https://example.org/token'}, {'FEISHU_BASE_URL': 'https://example.org'},
])
async def test_wiki_binding_never_guesses_first_sheet_range_or_remote_host(sheet, settings):
    make, _, calls = sheet
    client = make(**{'FEISHU_SPREADSHEET_TOKEN': '', 'FEISHU_WIKI_URL_OR_TOKEN': 'wiki-private', **settings})
    with pytest.raises(RuntimeError, match='快照'):
        await client.snapshot_wiki_scope()
    assert not calls


def sheet_grid(rows=4, cols=6):
    return {'code': 0, 'data': {'sheets': [
        {'sheet_id': 'other', 'grid_properties': {'row_count': 2, 'column_count': 2}},
        {'sheet_id': 's1', 'grid_properties': {'row_count': rows, 'column_count': cols}},
    ]}}


def whole_columns(replies):
    replies['grid'] = [sheet_grid(), sheet_grid()]
    replies['wiki'] = dict(node_token='wiki-private', obj_type='sheet', obj_token='private-sheet-token')
    for area, values in {
        's1!B1:D2': [['地区', '工号', '备注'], ['北', '01']],
        's1!B3:D4': [[], ['南', '02', None]],
        's1!C1:C2': [['工号'], ['01']],
        's1!C3:C4': [[], ['02']],
    }.items():
        replies[area] = sheet_response(area, values)


@pytest.mark.parametrize('explicit_id', [True, False])
async def test_wiki_whole_columns_bind_scope_not_grid_size(sheet, explicit_id, caplog):
    make, replies, calls = sheet
    whole_columns(replies)
    caplog.set_level('INFO')
    link = 'https://example.org/wiki/wiki-private' + ('' if explicit_id else '?sheet=s1')
    settings = dict(FEISHU_SPREADSHEET_TOKEN='', FEISHU_SHEET_ID='s1' if explicit_id else '',
                    FEISHU_RANGE='B:D', FEISHU_WIKI_URL_OR_TOKEN=link)
    binding = await make(**settings).snapshot_wiki_scope()
    client = make(**settings)
    rows = await client.fetch(snapshot=True, key_fields=KEYS, wiki_scope=binding)
    assert calls == ['wiki', 'wiki', 'grid', 's1!B1:D2', 's1!B3:D4', 'grid', 's1!C1:C2', 's1!C3:C4']
    assert client.snapshot_evidence.expected_rows == 2
    assert [r['工号'] for r in rows] == ['01', '02'] and '备注' not in rows[0] and rows[1]['备注'] is None
    replies['grid'] = [sheet_grid(5), sheet_grid(5)]
    replies['s1!B5:D5'] = sheet_response('s1!B5:D5', [['东', '03']])
    replies['s1!C5:C5'] = sheet_response('s1!C5:C5', [['03']])
    rows = await client.fetch(snapshot=True, key_fields=KEYS, wiki_scope=binding)
    assert client.snapshot_evidence.expected_rows == len(rows) == 3
    assert 'private-sheet-token' not in caplog.text and 'wiki-private' not in caplog.text


@pytest.mark.parametrize('case', ['wrong_sheet', 'duplicate', 'missing', 'bool', 'header_only', 'oversized',
    'too_narrow', 'more', 'grow', 'shrink', 'width', 'truncated', 'key_revision', 'key_position'])
async def test_whole_columns_reject_unproven_grid_or_incomplete_read(sheet, case):
    make, replies, calls = sheet
    whole_columns(replies)
    grids = replies['grid']
    target = grids[0]['data']['sheets'][1]
    if case == 'wrong_sheet': target['sheet_id'] = 'unknown'
    if case == 'duplicate': grids[0]['data']['sheets'].append(target)
    if case == 'missing': target.pop('grid_properties')
    if case == 'bool': grids[0] = sheet_grid(True)
    if case == 'header_only': grids[0] = sheet_grid(1)
    if case == 'oversized': grids[0] = sheet_grid(1000001)
    if case == 'too_narrow': grids[0] = sheet_grid(4, 3)
    if case == 'more': grids[0]['data']['has_more'] = True
    if case == 'grow': grids[1] = sheet_grid(5)
    if case == 'shrink': grids[1] = sheet_grid(3)
    if case == 'width': grids[1] = sheet_grid(4, 7)
    if case == 'truncated': replies['s1!B3:D4']['data']['valueRange']['values'].pop()
    if case == 'key_revision': replies['s1!C3:C4']['data']['revision'] = 19
    if case == 'key_position': replies['s1!C3:C4']['data']['valueRange']['values'].reverse()
    client = make(FEISHU_RANGE='B:D')
    with pytest.raises(RuntimeError, match='快照'):
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert client.snapshot_evidence is None and calls[0] == 'grid'


async def test_snapshot_independent_keys_and_missing_vs_null(sheet, caplog):
    make, replies, calls = sheet
    client = make()
    caplog.set_level("INFO")
    rows = await client.fetch(snapshot=True, key_fields=KEYS)
    assert rows == [{"地区": "北", "工号": "01"}, {"地区": "南", "工号": "02", "备注": None}]
    assert calls == ["s1!B3:D4", "s1!B5:D6", "s1!C3:C4", "s1!C5:C6"]
    assert client.snapshot_evidence == SnapshotEvidence(2, 2, True, snapshot_scope(client.settings))
    require_snapshot_evidence("current_snapshot", rows, client.snapshot_evidence)
    assert "private-sheet-token" not in caplog.text
    replies["s1!C5:C6"]["data"]["valueRange"]["values"].reverse()
    with pytest.raises(RuntimeError, match="主键"):
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert client.snapshot_evidence is None


async def test_snapshot_split_both_reads_and_composite_key(sheet):
    make, replies, calls = sheet
    client = make(FEISHU_SHEET_ID="", FEISHU_SHEET_RANGE="s1!B3:D6", FEISHU_ROW_CHUNK_SIZE=4)
    replies["s1!B3:D6"] = replies["s1!C3:C6"] = {"code": 90221}
    replies["s1!B5:D6"]["data"]["valueRange"]["values"][1][1] = "01"
    replies["s1!C5:C6"]["data"]["valueRange"]["values"][1] = ["01"]
    replies["s1!B3:B6"] = sheet_response("s1!B3:B6", [["地区"], ["北"], [], ["南"]])
    await client.fetch(snapshot=True, key_fields={**KEYS, "地区": None})
    assert calls == ["s1!B3:D6", "s1!B3:D4", "s1!B5:D6", "s1!C3:C6", "s1!C3:C4", "s1!C5:C6", "s1!B3:B6"]
    assert client.snapshot_evidence.expected_rows == 2


async def test_snapshot_header_relative_to_offset_and_explicit_empty_tail(sheet):
    make, replies, _ = sheet
    client = make(FEISHU_HEADER_ROW="2", FEISHU_RANGE="Z8:AA11", FEISHU_ROW_CHUNK_SIZE=4)
    replies["s1!Z8:AA11"] = sheet_response("s1!Z8:AA11", [["说明"], ["地区", "employee_no"], ["北", 0], []])
    replies["s1!AA8:AA11"] = sheet_response("s1!AA8:AA11", [[], ["employee_no"], [0], []])
    assert await client.fetch(snapshot=True, key_fields=KEYS) == [{"地区": "北", "employee_no": 0}]
    assert client.snapshot_evidence.expected_rows == 1


@pytest.mark.parametrize("config", [
    {"FEISHU_SPREADSHEET_TOKEN": "", "FEISHU_WIKI_URL_OR_TOKEN": "wiki"},
    {"FEISHU_SHEET_ID": ""}, {"FEISHU_SHEET_RANGE": "s2!B3:D6"}, {"FEISHU_RANGE": ""},
    {"FEISHU_RANGE": "D:B"}, {"FEISHU_RANGE": "B0:D5"}, {"FEISHU_RANGE": "D3:B6"},
    {"FEISHU_HEADER_ROW": "oops"}, {"FEISHU_HEADER_ROW": 4},
])
async def test_snapshot_rejects_unbound_or_invalid_scope_before_request(sheet, config):
    make, _, calls = sheet
    client = make(**config)
    with pytest.raises(RuntimeError, match="快照"):
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert not calls and client.snapshot_evidence is None


@pytest.mark.parametrize("area,layer,patch", [
    ("s1!B3:D4", "data", {"spreadsheetToken": "other"}),
    ("s1!B3:D4", "range", {"range": "s2!B3:D4"}),
    ("s1!B5:D6", "range", {"range": "s1!B3:D4"}),
    ("s1!C3:C4", "data", {"spreadsheetToken": None}),
    ("s1!C5:C6", "range", {"range": "s1!C5:C5"}),
    ("s1!C3:C4", "range", {"majorDimension": "COLUMNS"}),
    ("s1!B3:D4", "data", {"revision": None}),
    ("s1!B5:D6", "range", {"revision": 19}),
    ("s1!B3:D4", "root", {"truncated": True}),
    ("s1!B5:D6", "data", {"hasMore": True}),
    ("s1!C5:C6", "range", {"partial": True}),
    ("s1!B3:D4", "range", {"values": [["地区", "工号", "备注"]]}),
    ("s1!B5:D6", "range", {"values": []}),
    ("s1!C5:C6", "range", {"values": [["02"]]}),
    ("s1!B5:D6", "range", {"values": [None, ["南", "02"]]}),
    ("s1!B3:D4", "range", {"values": [["地区", "工号"], ["北", "01"]]}),
    ("s1!B3:D4", "range", {"values": [["地区", "工号", " 工号 "], ["北", "01"]]}),
    ("s1!B3:D4", "range", {"values": [["地区", "工号", ""], ["北", "01"]]}),
    ("s1!B3:D4", "range", {"values": [["地区", "工号", "employee_no"], ["北", "01"]]}),
    ("s1!C3:C4", "range", {"values": [["姓名"], ["01"]]}),
    ("s1!C5:C6", "range", {"values": [[None], ["03"]]}),
    ("s1!B5:D6", "range", {"values": [["南", None], ["南", "02"]]}),
    ("s1!B5:D6", "range", {"values": [[], ["南", "02", 1, 2]]}),
])
async def test_snapshot_rejects_bad_chunk_without_evidence(sheet, area, layer, patch):
    make, replies, _ = sheet
    reply = replies[area]
    {"root": reply, "data": reply["data"], "range": reply["data"]["valueRange"]}[layer].update(patch)
    client = make()
    with pytest.raises(RuntimeError, match="快照"):
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert client.snapshot_evidence is None


@pytest.mark.parametrize("area", ["s1!B5:D6", "s1!C3:C4", "s1!C5:C6"])
async def test_snapshot_rejects_revision_change_across_reads(sheet, area):
    make, replies, _ = sheet
    data = replies[area]["data"]
    data["revision"] = data["valueRange"]["revision"] = 19
    client = make()
    with pytest.raises(RuntimeError, match="修订号"):
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert client.snapshot_evidence is None


@pytest.mark.parametrize("key", [None, "", "  ", "01", ["02"]])
async def test_snapshot_rejects_invalid_or_duplicate_business_key(sheet, key):
    make, replies, _ = sheet
    replies["s1!B5:D6"]["data"]["valueRange"]["values"][1][1] = key
    replies["s1!C5:C6"]["data"]["valueRange"]["values"][1] = [key]
    client = make()
    with pytest.raises(RuntimeError, match="主键"):
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert client.snapshot_evidence is None


async def test_snapshot_rejects_missing_key_config_blank_record_and_empty_batch(sheet):
    make, replies, _ = sheet
    with pytest.raises(RuntimeError, match="主键"):
        await make().fetch(snapshot=True)
    with pytest.raises(RuntimeError, match="主键"):
        await make().fetch(snapshot=True, key_fields={"unknown": None})
    with pytest.raises(RuntimeError, match="空行"):
        await make(FEISHU_SKIP_EMPTY_ROWS=False).fetch(snapshot=True, key_fields=KEYS)
    for reply in replies.values():
        reply["data"]["valueRange"]["values"][1] = []
    with pytest.raises(RuntimeError, match="快照为空"):
        await make().fetch(snapshot=True, key_fields=KEYS)


@pytest.mark.parametrize("failure", [{"code": 403, "msg": "private-cell"}, httpx.ReadError("private-cell")])
async def test_snapshot_sanitizes_upstream_failures(sheet, caplog, failure):
    make, replies, _ = sheet
    caplog.set_level("INFO")
    replies["s1!C3:C4"] = failure
    client = make()
    with pytest.raises(RuntimeError) as exc:
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert "private-" not in str(exc.value) + caplog.text
    assert client.snapshot_evidence is None


async def test_snapshot_rejects_single_row_90221_on_key_read(sheet):
    make, replies, _ = sheet
    replies["s1!C3:C4"] = replies["s1!C3:C3"] = {"code": 90221}
    client = make()
    with pytest.raises(RuntimeError, match="单行仍超过"):
        await client.fetch(snapshot=True, key_fields=KEYS)
    assert client.snapshot_evidence is None


async def test_normal_fetch_still_tolerates_sparse_response_and_resets_proof(sheet):
    make, replies, calls = sheet
    client = make()
    await client.fetch(snapshot=True, key_fields=KEYS)
    calls.clear()
    replies["s1!B3:D4"] = {"data": {"valueRange": {"values": [["工号"], ["01"]]}}}
    replies["s1!B5:D6"] = {"data": {"valueRange": {"values": []}}}
    assert await client.fetch() == [{"工号": "01"}]
    assert calls == ["s1!B3:D4", "s1!B5:D6"]
    assert client.snapshot_evidence is None
