"""绩效 OKR 参考内容数据源（飞书 OKR v1）接入测试。

使用内存数据库和模拟飞书接口。
"""
from unittest.mock import AsyncMock

import pytest

from tests.test_performance_projects import management_member_data as management_member_data

from app.core.config import settings
from app.integrations.feishu.feishu_client import FeishuClientError
from app.performance.okr_provider import (
    FeishuOkrProvider,
    OkrObjectiveView,
    OkrView,
    get_okr_provider,
    map_feishu_okr,
    map_feishu_okrs,
)


OKR_PAYLOAD = {
    "code": 0,
    "msg": "success",
    "data": {
        "total": 1,
        "okr_list": [
            {
                "id": "7072252816005349396", "permission": 1,
                "period_id": "6990181559036610092",
                "name": "2026 年度 OKR",
                "objective_list": [
                    {
                        "id": "7073360513731690515", "permission": 1,
                        "content": "提升交付效率",
                        "weight": 100,
                        "progress_rate": {"percent": 66.666, "status": "1"},
                        "kr_list": [
                            {"id": "kr-1", "content": "自动化覆盖率 60%", "weight": 50, "progress_rate": {"percent": 100, "status": "1"}},
                            {"id": "kr-2", "content": "平均交付周期 -20%", "kr_weight": 50, "progress_rate": {"percent": 33.3, "status": "2"}},
                        ],
                    }
                ],
            }
        ],
    },
}


@pytest.mark.parametrize("content,ids,names", [
    ("@同名 和 @同名", ["ou_1", "ou_2"], {"ou_1": "同名", "ou_2": "同名"}),
    ("@张三 和 @张三", ["ou_1"], {"ou_1": "张三"}),
    ("@张三 和 @未知", ["ou_1", "ou_2"], {"ou_1": "张三"}),
    ("@张三 和 @未知", ["ou_1"], {"ou_1": "张三"}),
    ("@张三丰", ["ou_1"], {"ou_1": "张三"}),
    ("复核@李四9", ["ou_1"], {"ou_1": "李四"}),
    ("@张三", ["ou_1", "not_an_open_id"], {"ou_1": "张三"}),
])
def test_ambiguous_or_unverified_mentions_keep_the_full_original_text(content, ids, names):
    from app.performance.okr_provider import _content_parts
    assert _content_parts({"content": content, "mentioned_user_list": [{"open_id": item} for item in ids]}, names) is None


@pytest.mark.asyncio
async def test_reference_enriches_okr_mentions_in_text_order_using_only_listed_same_app_ids():
    from copy import deepcopy
    payload = deepcopy(OKR_PAYLOAD)
    objective = payload["data"]["okr_list"][0]["objective_list"][0]
    objective.update(content="🚀跟 @张三、@李四 核对", mentioned_user_list=[{"open_id": "ou_2"}, {"open_id": "ou_1"}])
    objective["kr_list"][0].update(content="复核@李四。", mentioned_user_list=[{"open_id": "ou_2"}])
    client = _StubFeishuClient(payload)
    client.get_user_names = AsyncMock(return_value=[{'open_id': 'ou_2', 'name': '李四'}, {'open_id': 'ou_1', 'name': '张三'}])
    provider = FeishuOkrProvider(client, include_mentions=True)
    provider.resolve_open_id = AsyncMock(return_value="ou_owner")
    [view] = await provider.fetch_all(None, "434", user_token="viewer-token", period_ids=["6990181559036610092"])
    mapped = view.objectives[0]
    assert [(part.text, part.open_id) for part in mapped.content_parts] == [
        ("🚀跟 ", None), ("@张三", "ou_1"), ("、", None), ("@李四", "ou_2"), (" 核对", None),
    ]
    assert "".join(part.text for part in mapped.content_parts) == mapped.content
    assert [(part.text, part.open_id) for part in mapped.key_results[0].content_parts] == [("复核", None), ("@李四", "ou_2"), ("。", None)]
    client.get_user_names.assert_awaited_once_with(['ou_1', 'ou_2'])
    client.get_user_names.reset_mock()
    [cached] = await provider.fetch_all(None, '434', user_token='viewer-token', period_ids=['6990181559036610092'])
    assert cached == view and len(client.calls) == 2
    provider._include_mentions = False
    [plain] = await provider.fetch_all(None, "434", user_token="viewer-token", period_ids=["6990181559036610092"])
    assert plain.objectives[0].content_parts is None
    client.get_user_names.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["success", "other_account", "missing_scope", "bad_state"])
async def test_okr_profile_oauth_uses_current_session_and_never_returns_token_or_ticket(monkeypatch, scenario):
    import hashlib
    from http.cookies import SimpleCookie
    from urllib.parse import parse_qs, urlsplit

    import httpx
    from starlette.requests import Request
    from starlette.responses import Response
    from app.performance import okr_profile as profile

    origin = "https://performance.example.test"
    redirect = origin + profile.CALLBACK
    page = origin + "/performance/review/self-summary"
    for key, value in {"PERFORMANCE_OKR_PROVIDER": "feishu", "PERFORMANCE_OKR_PROFILE_REDIRECT_URI": redirect,
                       "PERFORMANCE_FEISHU_APP_ID": "cli_okr", "PERFORMANCE_FEISHU_APP_SECRET": "test-only"}.items():
        monkeypatch.setattr(settings, key, value)
    assert profile.profile_config() == (redirect, origin)
    assert profile.profile_page_url(page, origin) == page
    for wrong in (page + "?q=1", page + "#fragment", "https://other.example.test/performance/review", origin + "/outside"):
        with pytest.raises(Exception, match="OKR_PROFILE_URL_INVALID"):
            profile.profile_page_url(wrong, origin)
    start = Response()
    initial = Request({"type": "http", "headers": []})
    authorize_url = profile.start_profile_auth(initial, start, redirect, "session-1", "ou_viewer")["authorize_url"]
    params = parse_qs(urlsplit(authorize_url).query)
    assert params["scope"] == [profile.SCOPE] and params["code_challenge_method"] == ["S256"]
    cookie = SimpleCookie(start.headers["set-cookie"])
    assert cookie[profile.STATE_COOKIE]["httponly"] and cookie[profile.STATE_COOKIE]["secure"]
    request = Request({"type": "http", "headers": [(b"cookie", f"{profile.STATE_COOKIE}={cookie[profile.STATE_COOKIE].value}".encode())]})
    retry = Response()
    assert profile.start_profile_auth(request, retry, redirect, "session-1", "ou_viewer")["authorize_url"] == authorize_url
    assert "set-cookie" not in retry.headers
    requests = []
    def handle(outbound):
        requests.append(outbound.url.path)
        if outbound.url.path.endswith("/token"):
            assert b"code_verifier" in outbound.content
            return httpx.Response(200, json={"code": 0, "access_token": "private-access-token", "scope": "" if scenario == "missing_scope" else profile.SCOPE})
        assert outbound.headers["authorization"] == "Bearer private-access-token"
        if outbound.url.path.endswith("/user_info"):
            return httpx.Response(200, json={"code": 0, "data": {"open_id": "ou_other" if scenario == "other_account" else "ou_viewer"}})
        assert outbound.url.path.endswith("/jssdk/ticket/get")
        return httpx.Response(200, json={"code": 0, "data": {"ticket": "private-ticket", "expire_in": 7200}})
    client = httpx.AsyncClient
    monkeypatch.setattr(profile.httpx, "AsyncClient", lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs))
    result = await profile.complete_profile_auth(request, "temporary-code", "wrong" if scenario == "bad_state" else params["state"][0])
    assert len(requests) == {"bad_state": 0, "missing_scope": 1, "other_account": 2, "success": 3}[scenario]
    assert b"private-access-token" not in result.body and b"private-ticket" not in result.body
    cookies = result.headers.getlist("set-cookie")
    assert any(h.startswith(profile.STATE_COOKIE + "=") for h in cookies) == (scenario != "bad_state")
    grant = next((h for h in cookies if h.startswith(profile.GRANT_COOKIE + "=")), "")
    assert bool(grant) == (scenario == "success")
    if grant:
        signed_request = Request({"type": "http", "headers": [(b"cookie", grant.split(";", 1)[0].encode())]})
        assert profile.existing_profile_signature(signed_request, "session-2", "ou_viewer", page) is None
        assert profile.existing_profile_signature(signed_request, "session-1", "ou_changed_viewer", page) is None
        config = profile.existing_profile_signature(signed_request, "session-1", "ou_viewer", page)["config"]
        raw = f"jsapi_ticket=private-ticket&noncestr={config['nonceStr']}&timestamp={config['timestamp']}&url={page}"
        assert config["signature"] == hashlib.sha1(raw.encode()).hexdigest()
        assert config["openId"] == "ou_viewer" and config["jsApiList"] == ["user_profile"]


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [False, True])
async def test_profile_signing_preserves_task_authorization_and_rejects_identity_switch(monkeypatch, allowed):
    from types import SimpleNamespace
    from fastapi import HTTPException, Request, Response
    from app.performance import okr_router

    from app.performance.okr_profile import CALLBACK
    origin = "https://performance.example.test"
    for key, value in {"PERFORMANCE_OKR_PROVIDER": "feishu", "PERFORMANCE_OKR_PROFILE_REDIRECT_URI": origin + CALLBACK,
                       "PERFORMANCE_FEISHU_APP_ID": "cli_okr", "PERFORMANCE_FEISHU_APP_SECRET": "test-only"}.items():
        monkeypatch.setattr(settings, key, value)
    context = SimpleNamespace(subject_type="EMPLOYEE", effective_employee_no="VIEWER", switch_session_id=None if allowed else "switch")
    assert okr_router.task_profile_available(context) is allowed
    allowed_task = AsyncMock(side_effect=HTTPException(404, "TASK_NOT_FOUND"))
    monkeypatch.setattr(okr_router, "_authorized_task", allowed_task)
    viewer = AsyncMock()
    monkeypatch.setattr(okr_router, "resolve_performance_employee_no", viewer)
    with pytest.raises(HTTPException) as err:
        await okr_router.get_task_profile(17, okr_router.OkrProfileRequest(page_url=origin + "/performance/review"),
                                          Request({"type": "http", "headers": []}), Response(), context, None)
    assert err.value.status_code == (404 if allowed else 403)
    assert allowed_task.await_count == int(allowed)
    viewer.assert_not_awaited()


class _StubFeishuClient:
    """记录调用参数的假客户端。"""

    def __init__(self, payload=None, error: FeishuClientError | None = None):
        self.payload = payload
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    async def get_json(self, path: str, params: dict | None = None, *, user_token) -> dict:
        assert user_token == "viewer-token"
        self.calls.append((path, dict(params or {})))
        if self.error is not None:
            raise self.error
        return self.payload or {}


@pytest.fixture
def performance_app(monkeypatch):
    for key, value in dict(PERFORMANCE_FEISHU_ENABLED=True, PERFORMANCE_FEISHU_APP_ID='perf',
                           PERFORMANCE_FEISHU_APP_SECRET='test', FEISHU_APP_ID='portal', PERFORMANCE_OKR_PROVIDER='feishu',
                           PERFORMANCE_OKR_PROFILE_REDIRECT_URI='', PERFORMANCE_OKR_PERIOD_IDS='').items():
        monkeypatch.setattr(settings, key, value)


def bind_directory(db, roster_id, uid):
    from app.auth.performance_employee import DIRECTORY, _open_hash
    from datetime import UTC, datetime, timedelta
    db.conn.execute(DIRECTORY.insert().values(app_id=settings.PERFORMANCE_FEISHU_APP_ID, roster_id=roster_id,
        open_id_hash=_open_hash(uid), roster_binding='binding', verified_until=datetime.now(UTC) + timedelta(hours=1)))


@pytest.fixture
def employee_db(monkeypatch, performance_app):
    from types import SimpleNamespace
    from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine
    from app.performance import okr_provider
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import User

    roster = Table('roster', MetaData(), Column('id', Integer, primary_key=True), *(Column(k, String) for k in
        ('employee_no', 'corporate_email', 'mobile_phone', 'active_status')))
    monkeypatch.setattr(okr_provider, 'employee_roster_table', lambda: roster)
    with create_engine('sqlite://').begin() as conn:
        for table in (roster, okr_provider.DIRECTORY, User.__table__, PerformanceIdentityLink.__table__):
            table.create(conn)
        conn.execute(roster.insert().values(employee_no=' 434 ', corporate_email=' Person@Example.com ',
            mobile_phone='+8613800000000', active_status='在职'))
        yield SimpleNamespace(execute=AsyncMock(side_effect=conn.execute), conn=conn, roster=roster)


@pytest.mark.asyncio
@pytest.mark.parametrize('status,active,history,expected', [
    ('在职', ['ou_now'], ['ou_old','ou_now'], 'ou_now'),
    ('在职', [], ['ou_old'], None),
    ('在职', ['ou_a','ou_b'], [], None),
    ('离职', [], ['ou_old'], 'ou_old'),
    ('离职', [], ['ou_old','ou_other'], None),
    ('离职', ['ou_now'], ['ou_now'], None),
    ('未知', ['ou_now'], ['ou_old'], None),
])
async def test_employee_status_selects_only_safe_okr_identity(employee_db, status, active, history, expected):
    from types import SimpleNamespace
    employee_db.conn.execute(employee_db.roster.update().values(employee_no='434', active_status=status))
    async def lookup(payload):
        ids = history if payload['include_resigned'] else active
        return {'data': {'user_list': [{'user_id': uid, 'email': 'person@example.com', 'mobile': '13800000000'} for uid in ids]}}
    client = SimpleNamespace(resolve_user_ids=AsyncMock(side_effect=lookup), get_json=AsyncMock(return_value=OKR_PAYLOAD))
    result = await FeishuOkrProvider(client).fetch_all(employee_db, '434', user_token='viewer-token', period_ids=['6990181559036610092'])
    if expected:
        assert result and client.get_json.await_args.args[0] == f'/okr/v1/users/{expected}/okrs'
    else:
        client.get_json.assert_not_awaited()
    if status == '在职':
        client.resolve_user_ids.assert_awaited_once_with({'emails':['person@example.com'], 'mobiles':['13800000000'], 'include_resigned':False})
    if status == '未知':
        client.resolve_user_ids.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['owner', 'duplicate', 'recycled', 'unverified_history'])
async def test_okr_rejects_untrusted_contact_identity(employee_db, case):
    from types import SimpleNamespace
    roster = employee_db.roster
    conn = employee_db.conn
    if case == 'owner':
        conn.execute(roster.insert().values(id=2, employee_no='OTHER', active_status='在职'))
        bind_directory(employee_db, 2, 'ou_other')
    elif case == 'duplicate':
        conn.execute(roster.insert().values(employee_no='434', active_status='在职', corporate_email='other@example.com'))
    elif case == 'recycled':
        conn.execute(roster.insert().values(employee_no='OTHER', active_status='离职', mobile_phone='13800000000',
            corporate_email='person@example.com'))
    else:
        conn.execute(roster.update().values(active_status='离职'))
    async def lookup(payload):
        rows = [] if case == 'unverified_history' and not payload['include_resigned'] else [
            {'user_id': 'ou_other', 'mobile':'13800000000'}]
        return {'data': {'user_list': rows}}
    client = SimpleNamespace(resolve_user_ids=AsyncMock(side_effect=lookup), get_json=AsyncMock())
    assert await FeishuOkrProvider(client).fetch_all(employee_db, '434', user_token='viewer-token', period_ids=['6990181559036610092']) == []
    client.get_json.assert_not_awaited()
    if case in ('duplicate', 'recycled'):
        client.resolve_user_ids.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("identities,expected", [
    ([{"user_id": "ou_same", "email": "person@example.com"}, {"user_id": "ou_same", "mobile": "13800000000"}], "ou_same"),
    ([{"user_id": "ou_email"}], "ou_email"),
    ([{"user_id": "ou_mobile"}], "ou_mobile"),
    ([], None),
    ([{"user_id": "ou_a"}, {"user_id": "ou_b"}], None),
])
async def test_roster_identity_resolution_without_portal_account(employee_db, identities, expected):
    from types import SimpleNamespace
    client = SimpleNamespace(resolve_user_ids=AsyncMock(return_value={"code": 0, "data": {"user_list": identities}}))
    assert await FeishuOkrProvider(client).resolve_open_id(employee_db, "434") == expected
    client.resolve_user_ids.assert_awaited_once_with({"emails": ["person@example.com"], "mobiles": ["13800000000"], "include_resigned": False})


@pytest.mark.asyncio
async def test_contact_permission_denial_never_falls_back_to_another_identity(employee_db):
    from types import SimpleNamespace
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import User
    employee_db.conn.execute(User.__table__.insert().values(id=1, login_name='sample', display_name='test',
        password_hash='unused', is_active=True, feishu_user_id='ou_bound'))
    employee_db.conn.execute(PerformanceIdentityLink.__table__.insert().values(id=1, portal_user_id=1, employee_no='434', is_active=True))
    client = SimpleNamespace(resolve_user_ids=AsyncMock(side_effect=FeishuClientError("denied", 99991672)), get_json=AsyncMock())
    assert await FeishuOkrProvider(client).fetch_all(employee_db, "434", user_token="viewer-token", period_ids=["p"]) == []
    client.resolve_user_ids.assert_awaited_once()
    client.get_json.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_roster_identity_never_uses_portal_binding(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.performance import okr_provider
    from app.data.employee_roster_contract import EmployeeRosterContractError
    def missing(): raise EmployeeRosterContractError("not loaded")
    monkeypatch.setattr(okr_provider, "employee_roster_table", missing)
    client = SimpleNamespace(resolve_user_ids=AsyncMock())
    class Db:
        async def execute(self, query): return SimpleNamespace(scalar_one_or_none=lambda: "ou_bound")
    assert await FeishuOkrProvider(client).resolve_open_id(Db(), "434") is None
    client.resolve_user_ids.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("switched", [False, True])
async def test_roster_to_real_client_contact_and_okr_endpoints(monkeypatch, switched, employee_db):
    import httpx
    import contextlib
    from types import SimpleNamespace
    from app.integrations.feishu.feishu_client import FeishuClient, authorized_okr_read
    from app.identity_switch.service import SwitchCall, current_switch
    monkeypatch.setattr(settings, "FEISHU_NOTIFICATION_DELIVERY_ENABLED", False)
    requests = []
    def handle(request):
        import json
        requests.append(request)
        if "/auth/v3/" in request.url.path:
            assert json.loads(request.content) == {"app_id": "same-app", "app_secret": "secret"}
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "test-token", "expire": 7200})
        if request.url.path.endswith("batch_get_id"):
            assert request.headers["Authorization"] == "Bearer test-token"
            assert request.url.params["user_id_type"] == "open_id"
            assert json.loads(request.content) == {"emails": ["person@example.com"], "mobiles": ["13800000000"], "include_resigned": False}
            return httpx.Response(200, json={"code": 0, "data": {"user_list": [{"user_id": "ou_current_app"}]}})
        assert request.url.path.endswith("/users/ou_current_app/okrs")
        assert request.headers["Authorization"] == "Bearer viewer-token"
        assert request.url.params["period_ids"] == "6990181559036610092"
        return httpx.Response(200, json=OKR_PAYLOAD)
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    if switched:
        token = current_switch.set(SwitchCall("session", 7, "REVIEWER", "request", "/performance/okr/tasks/17/okr"))
        scope = authorized_okr_read("434", SimpleNamespace(switch_session_id="session", operator_user_id=7, effective_employee_no="REVIEWER"))
    else:
        token = None
        scope = contextlib.nullcontext()
    try:
        with scope:
            views = await FeishuOkrProvider(FeishuClient("same-app", "secret")).fetch_all(employee_db, "434", user_token="viewer-token", period_ids=["6990181559036610092"])
    finally:
        if token is not None: current_switch.reset(token)
    if switched:
        assert not views and not requests
    else:
        assert views[0].objectives[0].content == "提升交付效率"
        assert len(requests) == 3


@pytest.mark.asyncio
async def test_authorized_switch_okr_read_is_scoped_and_resets(monkeypatch):
    import httpx
    from types import SimpleNamespace
    from app.identity_switch.service import SwitchCall, current_switch
    from app.integrations.feishu.feishu_client import FeishuClient, authorized_okr_read, bind_okr_open_id, validate_okr_employee
    call = SwitchCall("session", 7, "REVIEWER", "request", "/performance/okr/tasks/17/okr")
    context = SimpleNamespace(switch_session_id="session", operator_user_id=7, effective_employee_no="REVIEWER")
    client = FeishuClient("app", "secret")
    monkeypatch.setattr(client, "_ensure_token", AsyncMock(return_value="token"))
    requests = []
    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {"user_list": [{"user_id": "ou_target"}]}})
    original = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    token = current_switch.set(call)
    try:
        with authorized_okr_read("TARGET", context):
            validate_okr_employee("TARGET")
            with pytest.raises(FeishuClientError): validate_okr_employee("OTHER")
            await client.resolve_user_ids({"emails": ["target@example.com"]})
            bind_okr_open_id("TARGET", "ou_target")
            with pytest.raises(FeishuClientError):
                await client.get_json("/okr/v1/users/ou_target/okrs", {"user_id_type": "open_id"}, user_token="viewer-token")
            for path in ["/contact/v3/users/ou_target", "/okr/v1/users/ou_other/okrs", "/okr/v1/users/ou_target/okrs?extra=1"]:
                with pytest.raises(FeishuClientError): await client.get_json(path, {"user_id_type": "open_id"})
            with pytest.raises(FeishuClientError): await client.send_text_to_user("ou_target", "blocked")
        with pytest.raises(FeishuClientError): await client.resolve_user_ids({})
        with pytest.raises(FeishuClientError): await client.get_json("/okr/v1/users/ou_target/okrs", {"user_id_type": "open_id"})
        with pytest.raises(FeishuClientError):
            with authorized_okr_read("TARGET", SimpleNamespace(switch_session_id="wrong")): pass
        assert len(requests) == 1
    finally:
        current_switch.reset(token)


@pytest.mark.asyncio
async def test_contact_resolution_does_not_bypass_identity_switch(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.identity_switch.service import current_switch
    from app.integrations.feishu.feishu_client import FeishuClient
    client = FeishuClient("app", "secret")
    token_fetch = AsyncMock()
    monkeypatch.setattr(client, "_ensure_token", token_fetch)
    handle = current_switch.set(SimpleNamespace())
    try:
        with pytest.raises(FeishuClientError): await client.resolve_user_ids({"emails": ["person@example.com"]})
        token_fetch.assert_not_awaited()
    finally:
        current_switch.reset(handle)


def test_official_okr_progress_and_current_kr_weight():
    import copy
    payload = copy.deepcopy(OKR_PAYLOAD)
    kr = payload["data"]["okr_list"][0]["objective_list"][0]["kr_list"][0]
    kr.update(weight=0, kr_weight=75, progress_rate={"status": "0", "percent": 10})
    mapped = map_feishu_okr(payload)
    assert mapped.objectives[0].key_results[0].weight == 75
    assert mapped.objectives[0].key_results[0].status == "normal"


class _BoundProvider(FeishuOkrProvider):
    """绕过数据库身份查询的 provider。"""

    def __init__(self, client, open_id: str | None):
        super().__init__(client=client)
        self._open_id = open_id

    async def resolve_open_id(self, db, employee_no: str) -> str | None:  # noqa: ANN001
        return self._open_id


def test_map_feishu_okr_normalizes_objectives_and_krs():
    view = map_feishu_okr(OKR_PAYLOAD)

    assert isinstance(view, OkrView)
    assert view.source == "feishu"
    assert view.period_label == "2026 年度 OKR"
    assert view.period_id == "6990181559036610092"
    assert len(view.objectives) == 1

    objective = view.objectives[0]
    assert isinstance(objective, OkrObjectiveView)
    assert objective.content == "提升交付效率"
    assert objective.percent == 66.67          # 两位小数
    assert objective.status == "risk"
    assert [kr.content for kr in objective.key_results] == ["自动化覆盖率 60%", "平均交付周期 -20%"]
    assert [kr.weight for kr in objective.key_results] == [50.0, 50.0]
    assert [kr.status for kr in objective.key_results] == ["risk", "extended"]
    assert [kr.percent for kr in objective.key_results] == [100.0, 33.3]


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"code": 0, "data": None},
        {"code": 0, "data": {"okr_list": []}},
        {"code": 0, "data": {"total": 0}},
        {"code": 1001004, "msg": "OKR data not found"},
    ],
)
def test_map_feishu_okr_returns_none_without_data(payload):
    assert map_feishu_okr(payload) is None


def test_map_feishu_okr_tolerates_missing_progress_and_kr_list():
    view = map_feishu_okr({"code": 0, "data": {"okr_list": [{"id": "1", "permission": 1, "objective_list": [{"id": "o", "permission": 1, "content": "O"}]}]}})

    assert view is not None
    assert view.period_label == ""
    objective = view.objectives[0]
    assert objective.percent is None
    assert objective.status is None
    assert objective.key_results == []


def test_get_okr_provider_respects_settings(monkeypatch, performance_app):
    monkeypatch.setattr(settings, "PERFORMANCE_OKR_PROVIDER", "none")
    assert get_okr_provider() is None

    monkeypatch.setattr(settings, "PERFORMANCE_OKR_PROVIDER", "feishu")
    provider = get_okr_provider()
    assert isinstance(provider, FeishuOkrProvider)

    monkeypatch.setattr(settings, "PERFORMANCE_OKR_PROVIDER", "unknown-source")
    assert get_okr_provider() is None


@pytest.mark.asyncio
async def test_provider_skips_when_employee_has_no_feishu_identity():
    client = _StubFeishuClient(payload=OKR_PAYLOAD)
    provider = _BoundProvider(client, open_id=None)

    assert await provider.fetch_all(None, "E001", user_token="viewer-token", period_ids=["p"]) == []
    assert client.calls == []          # 未绑定身份时不应发起任何请求


@pytest.mark.asyncio
async def test_provider_fetches_okr_by_open_id():
    client = _StubFeishuClient(payload=OKR_PAYLOAD)
    provider = _BoundProvider(client, open_id="ou_abc123")

    [view] = await provider.fetch_all(None, "E001", user_token="viewer-token", period_ids=["6990181559036610092"])

    assert view is not None
    assert view.objectives[0].content == "提升交付效率"
    path, params = client.calls[0]
    assert path == "/okr/v1/users/ou_abc123/okrs"
    assert params["user_id_type"] == "open_id"
    assert params["lang"] == "zh_cn"


@pytest.mark.asyncio
async def test_provider_degrades_to_empty_state_on_feishu_error():
    client = _StubFeishuClient(error=FeishuClientError("无权限", code=1001002))
    provider = _BoundProvider(client, open_id="ou_abc123")

    with pytest.raises(FeishuClientError):
        await provider.fetch_all(None, "E001", user_token="viewer-token", period_ids=["p"])
    assert len(client.calls) == 1


@pytest.mark.asyncio
async def test_task_reference_declares_okr_without_fetching_external_data(monkeypatch):
    from types import SimpleNamespace
    import app.performance.projects_router as projects_router

    async def template(*args):
        return {"content": [{"content_slot": "reference", "reference_kind": "more", "reference_value": "okr", "name": "OKR", "reference_settings": {"page_name": "我的 OKR"}}]}

    monkeypatch.setattr(projects_router, "_self_summary_template", template)
    task = SimpleNamespace(id=17, target_employee_no="E001")
    tabs = await projects_router._reference_tabs(task, SimpleNamespace(node_id="current", config={}), None, "ACTOR", None)
    assert len(tabs) == 1
    assert tabs[0]["kind"] == "okr"
    assert tabs[0]["task_id"] == 17
    assert tabs[0]["node_name"] == "我的 OKR"
    assert tabs[0]["okr"] is None


@pytest.mark.asyncio
async def test_task_okr_api_requires_authorized_task_and_configured_reference(monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.performance import okr_router, projects_router

    class Db:
        async def get(self, model, task_id):
            return SimpleNamespace(id=task_id, task_kind="evaluation", target_employee_no="E001") if task_id == 17 else None

    async def allowed(*args, **kwargs):
        return SimpleNamespace(id=17, cycle_ref="cycle-1", task_kind="evaluation", target_employee_no="E001"), SimpleNamespace(node_id="current")

    async def configured(*args):
        return {"content": [{"content_slot": "reference", "reference_kind": "more", "reference_value": "okr"}]}

    async def denied(*args, **kwargs):
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")

    async def fetched(db, employee_no, cycle_ref, context, **kwargs):
        assert employee_no == "E001"
        return {"okr": map_feishu_okr(OKR_PAYLOAD), "okrs": []}

    monkeypatch.setattr(projects_router, "_self_summary_task", allowed)
    monkeypatch.setattr(projects_router, "_self_summary_template", configured)
    monkeypatch.setattr(okr_router, "get_okr_provider", lambda: SimpleNamespace(name="feishu"))
    monkeypatch.setattr(okr_router, "cycle_okr_content", fetched)
    result = await okr_router.get_task_okr(17, context=object(), db=Db())
    assert result.okr.objectives[0].content == "提升交付效率"
    assert result.employee_no == "E001"

    monkeypatch.setattr(projects_router, "_self_summary_task", denied)
    with pytest.raises(HTTPException) as exc:
        await okr_router.get_task_okr(17, context=object(), db=Db())
    assert exc.value.status_code == 404

    monkeypatch.setattr(projects_router, "_self_summary_task", allowed)
    async def no_reference(*args):
        return {"content": []}
    monkeypatch.setattr(projects_router, "_self_summary_template", no_reference)
    with pytest.raises(HTTPException) as exc:
        await okr_router.get_task_okr(17, context=object(), db=Db())
    assert exc.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed,legacy,ids", [(True, False, [17]), (False, False, [17]), (True, True, [17]), (True, True, [17, 18])])
async def test_voluntary_okr_uses_current_setting_and_exact_task(allowed, legacy, ids):
    from types import SimpleNamespace
    from app.performance.okr_policy import task_okr_access_allowed
    from app.performance.models import PerformanceAuditEvent, PerformanceNodeTask
    task = SimpleNamespace(id=17, project_id=8, cycle_ref="C", node_snapshot_id=2, target_employee_no="E", handler_ref="R")
    node = SimpleNamespace(id=2, node_id="later", node_type="evaluation", node_order=2, config={"template": {"executor_role_code": "assessment.reviewer_360"}})
    first = SimpleNamespace(id=1, node_id="first", node_type="evaluation", node_order=1, config=node.config)
    project = SimpleNamespace(id=8, settings={"flow_settings": {"node_settings": {"first": {"invite": {"allow_voluntary_okr_access": allowed}}}}})
    event = SimpleNamespace(after_state={"project_id": 8, "node_id": "later", **({} if legacy else {"task_id": 17})})
    class Db:
        async def execute(self, query):
            entity = query.column_descriptions[0].get("entity")
            values = [event] if entity is PerformanceAuditEvent else ids if entity is PerformanceNodeTask else [first, node]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
    assert await task_okr_access_allowed(Db(), task, node, project) is (allowed and (not legacy or ids == [17]))


@pytest.mark.asyncio
@pytest.mark.parametrize("audit_task,audit_project,audit_node", [(18, 8, "later"), (17, 9, "later"), (17, 8, "other")])
async def test_unrelated_voluntary_audit_does_not_restrict_invited_task(audit_task, audit_project, audit_node):
    from types import SimpleNamespace
    from app.performance.okr_policy import task_okr_access_allowed
    task = SimpleNamespace(id=17, project_id=8, cycle_ref="C", target_employee_no="E", handler_ref="R")
    node = SimpleNamespace(node_id="later", config={"template": {"executor_role_code": "assessment.reviewer_360"}})
    event = SimpleNamespace(after_state={"project_id": audit_project, "node_id": audit_node, "task_id": audit_task})
    class Db:
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [event]))
    assert await task_okr_access_allowed(Db(), task, node, SimpleNamespace(id=8)) is True


@pytest.mark.asyncio
async def test_summary_default_okr_and_policy_denial_precedes_provider(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import okr_router, projects_router
    task = SimpleNamespace(id=17, cycle_ref="cycle-1", task_kind="work_summary", target_employee_no="E")
    class Db:
        async def get(self, model, key): return task
    monkeypatch.setattr(projects_router, "_self_summary_task", AsyncMock(return_value=(task, SimpleNamespace(node_type="work_summary"))))
    monkeypatch.setattr(projects_router, "_self_summary_template", AsyncMock(return_value={"content": []}))
    policy = AsyncMock(return_value=True)
    fetched = AsyncMock(return_value={"okr": None, "okrs": []})
    monkeypatch.setattr(okr_router, "task_okr_access_allowed", policy)
    monkeypatch.setattr(okr_router, "get_okr_provider", lambda: SimpleNamespace(name="feishu"))
    monkeypatch.setattr(okr_router, "cycle_okr_content", fetched)
    assert (await okr_router.get_task_okr(17, context=object(), db=Db())).enabled is True
    fetched.assert_awaited_once()
    fetched.reset_mock()
    policy.return_value = False
    with pytest.raises(HTTPException) as exc:
        await okr_router.get_task_okr(17, context=object(), db=Db())
    assert (exc.value.status_code, exc.value.detail) == (403, "OKR_REFERENCE_FORBIDDEN")
    fetched.assert_not_awaited()


def test_project_voluntary_okr_setting_roundtrip_default_and_validation():
    from app.performance.project_service import PerformanceProjectService, ProjectValidationError
    validate = PerformanceProjectService._validate_flow_settings
    def flow(invite): return {"node_settings": {"feedback": {"invite": invite}}, "node_times": {}}
    assert validate(flow({}))["node_settings"]["feedback"]["invite"]["allow_voluntary_okr_access"] is False
    saved = validate(flow({"allow_voluntary_evaluation": True, "allow_voluntary_okr_access": True}))
    assert validate(saved) == saved
    assert validate(flow({"allow_voluntary_evaluation": False}), saved)["node_settings"]["feedback"]["invite"]["allow_voluntary_okr_access"] is True
    for value in ["false", 1, None]:
        with pytest.raises(ProjectValidationError): validate(flow({"allow_voluntary_okr_access": value}))


def _period_payload(start, count, total=None):
    data = {"okr_list": [
        {**OKR_PAYLOAD["data"]["okr_list"][0], "id": f"okr-{i}", "period_id": f"period-{i}", "name": f"周期 {i}"}
        for i in range(start, start + count)
    ]}
    if total is not None:
        data["total"] = total
    return {"code": 0, "data": data}


def test_maps_every_period_and_keeps_legacy_first_period():
    payload = _period_payload(0, 3, 3)
    views = map_feishu_okrs(payload)
    assert [view.period_id for view in views] == ["period-0", "period-1", "period-2"]
    assert all(view.objectives[0].key_results[1].percent == 33.3 for view in views)
    assert map_feishu_okr(payload) == views[0]
    assert map_feishu_okrs({}) == []


@pytest.mark.asyncio
async def test_fetch_all_paginates_52_periods_and_resolves_identity_once():
    client = _StubFeishuClient()
    async def page(path, params, *, user_token):
        assert user_token == "viewer-token"
        client.calls.append((path, dict(params)))
        ids = params["period_ids"]
        return _period_payload(int(ids[0].split("-")[1]), len(ids), len(ids))
    client.get_json = page
    provider = FeishuOkrProvider(client)
    provider.resolve_open_id = AsyncMock(return_value="ou_same/app")
    periods = [f"period-{i}" for i in range(52)]
    views = await provider.fetch_all(None, "E001", user_token="viewer-token", period_ids=periods)
    assert [view.period_id for view in views] == periods
    assert [len(params["period_ids"]) for _, params in client.calls] == [10, 10, 10, 10, 10, 2]
    assert all(path == "/okr/v1/users/ou_same%2Fapp/okrs" for path, _ in client.calls)
    provider.resolve_open_id.assert_awaited_once_with(None, "E001")


@pytest.mark.asyncio
@pytest.mark.parametrize("later", [_period_payload(2, 0, 4), _period_payload(0, 2, 4), FeishuClientError("denied", 99991672)])
async def test_incomplete_pagination_never_returns_partial_content(later):
    client = _StubFeishuClient()
    client.get_json = AsyncMock(side_effect=[_period_payload(0, 2, 4), later])
    with pytest.raises(FeishuClientError):
        await _BoundProvider(client, "ou_same").fetch_all(None, "E001", user_token="viewer-token", period_ids=["period-0", "period-1"])
    assert client.get_json.await_count == 2


@pytest.mark.asyncio
async def test_out_of_cycle_hidden_and_empty_are_removed_before_default_and_mentions():
    from copy import deepcopy
    payload = _period_payload(0, 7, 7)
    rows = payload["data"]["okr_list"] = [deepcopy(row) for row in payload["data"]["okr_list"]]
    rows[1]["permission"] = 0
    rows[2].pop("permission")
    rows[3]["objective_list"] = []
    rows[4]["objective_list"][0]["permission"] = 0
    rows[5]["objective_list"].append({"permission": 0, "content": "@禁止", "mentioned_user_list": [{"open_id": "ou_secret"}]})
    rows[5]["objective_list"][0]["kr_list"][0]["permission"] = 0
    client = _StubFeishuClient(payload)
    client.get_user_names = AsyncMock()
    provider = FeishuOkrProvider(client, include_mentions=True)
    provider.resolve_open_id = AsyncMock(return_value="ou_owner")
    views = await provider.fetch_all(None, "E", user_token="viewer-token", period_ids=[f"period-{i}" for i in (1,2,3,4,6,5)])
    assert [view.period_id for view in views] == ["period-6", "period-5"]
    assert len(views[1].objectives) == 1 and len(views[1].objectives[0].key_results) == 1
    client.get_user_names.assert_not_awaited()


@pytest.mark.asyncio
async def test_no_token_no_periods_or_switch_never_falls_back_to_app():
    from app.integrations.feishu.feishu_client import FeishuClient
    client = FeishuClient("app", "secret")
    client._ensure_token = AsyncMock()
    provider = _BoundProvider(client, "ou_user")
    assert not await provider.fetch_all(None, "E", user_token=None, period_ids=["p"])
    assert not await provider.fetch_all(None, "E", user_token="t", period_ids=[])
    with pytest.raises(FeishuClientError):
        await client.get_json("/okr/v1/users/ou_user/okrs")
    client._ensure_token.assert_not_awaited()


@pytest.mark.asyncio
async def test_okr_schedule_warms_two_people_without_reading_bodies_and_rechecks_roster(employee_db, monkeypatch):
    from app.performance import okr_provider as okr
    from app.scheduler.handlers import get_handler
    from types import SimpleNamespace
    from collections import OrderedDict

    client = _StubFeishuClient()
    monkeypatch.setattr(okr, 'get_performance_feishu_client', lambda: client)
    monkeypatch.setattr(okr, '_warm_people', OrderedDict())
    monkeypatch.setattr(okr, '_identities', OrderedDict())
    clock = [1000]
    monkeypatch.setattr(okr, 'monotonic', lambda: clock[0])
    employee_db.conn.execute(employee_db.roster.insert().values(employee_no='435', corporate_email='other@example.com', active_status='在职'))
    client.get_json = AsyncMock(return_value={'data': {'items': []}})
    client.resolve_user_ids = AsyncMock(side_effect=[{'data': {'user_list': [
        {'user_id': 'ou_434', 'email': 'person@example.com'}, {'user_id': 'ou_435', 'email': 'other@example.com'}]}},
        {'data': {'user_list': [{'user_id': 'ou_434', 'mobile': '+8613800000000'}]}}])
    okr.queue_okr_people(['434', '435', '434'])
    client.resolve_user_ids.assert_not_called()
    run = get_handler('performance_okr_metadata')
    job = SimpleNamespace(enabled=True, business_id=0)
    count, _ = await run(job, employee_db, 'cron')
    assert count == 2 and client.resolve_user_ids.await_count == 2
    client.get_json.assert_awaited_once_with('/okr/v1/periods', {'page_size': 10})
    assert (await run(job, employee_db, 'cron'))[0] == 0
    provider = FeishuOkrProvider(client)
    client.get_json = AsyncMock(return_value=OKR_PAYLOAD)
    assert await provider.resolve_open_id(employee_db, '435') == 'ou_435'
    assert await provider.fetch_all(employee_db, '434', user_token='viewer', period_ids=['6990181559036610092'])
    assert client.resolve_user_ids.await_count == 2 and client.get_json.await_count == 1
    assert client.get_json.await_args.kwargs['user_token'] == 'viewer'
    client.resolve_user_ids.side_effect = FeishuClientError('denied', 99991672)
    employee_db.conn.execute(employee_db.roster.update().where(employee_db.roster.c.employee_no == '435').values(corporate_email='changed@example.com'))
    assert not await provider.resolve_open_id(employee_db, '435')
    clock[0] += 301
    assert not await provider.resolve_open_id(employee_db, '434')
    assert client.resolve_user_ids.await_count == 4


@pytest.mark.asyncio
async def test_okr_self_read_reuses_confirmed_viewer_and_never_reuses_body():
    provider = FeishuOkrProvider(_StubFeishuClient(OKR_PAYLOAD))
    provider.resolve_open_id = AsyncMock(side_effect=AssertionError('unexpected second contact lookup'))
    for _ in range(2):
        assert await provider.fetch_all(None, '434', user_token='viewer-token', period_ids=['6990181559036610092'],
                                        viewer_identity=('434', 'ou_434'))
    assert [call[0] for call in provider._client.calls] == ['/okr/v1/users/ou_434/okrs'] * 2


@pytest.mark.asyncio
async def test_okr_failed_period_warmup_does_not_keep_partial_directory(monkeypatch, performance_app):
    from app.performance import okr_provider as okr
    client = _StubFeishuClient()
    client.get_json = AsyncMock(side_effect=[{'data': {'items': [], 'has_more': True, 'page_token': 'second'}},
                                            FeishuClientError('failed')])
    monkeypatch.setattr(okr, '_period_cache', None)
    monkeypatch.setattr(okr, 'get_okr_provider', lambda: FeishuOkrProvider(client))
    await okr.warm_cycle_periods(object())
    assert client.get_json.await_count == 2 and okr._period_cache is None


@pytest.mark.asyncio
async def test_okr_overlapping_calls_only_share_identical_live_requests():
    import asyncio
    gate = asyncio.Event()
    calls = []
    async def get(path, params, *, user_token):
        calls.append(user_token)
        await gate.wait()
        return OKR_PAYLOAD
    client = _StubFeishuClient()
    client.get_json = get
    provider = _BoundProvider(client, 'ou_434')
    def read(token):
        return provider.fetch_all(None, '434', user_token=token, period_ids=['6990181559036610092'])
    pending = asyncio.gather(read('A'), read('A'), read('B'))
    await asyncio.sleep(0)
    gate.set()
    assert all(await pending)
    assert calls == ['A', 'B']
    assert await read('A') and calls == ['A', 'B', 'A']


@pytest.mark.asyncio
async def test_okr_hot_identity_ignores_portal_but_obeys_performance_directory(employee_db):
    from app.performance.models import PerformanceIdentityLink
    from app.users.models import User
    client = _StubFeishuClient()
    client.resolve_user_ids = AsyncMock(return_value={'data': {'user_list': [{'user_id': 'ou_bound'}]}})
    provider = FeishuOkrProvider(client)
    assert await provider.resolve_open_id(employee_db, '434') == 'ou_bound'
    employee_db.conn.execute(User.__table__.insert().values(id=1, login_name='other', display_name='other',
        password_hash='unused', is_active=True, feishu_user_id='ou_bound'))
    employee_db.conn.execute(PerformanceIdentityLink.__table__.insert().values(id=1, portal_user_id=1, employee_no='OTHER', is_active=True))
    assert await provider.resolve_open_id(employee_db, '434') == 'ou_bound'
    bind_directory(employee_db, 1, 'ou_replaced')
    assert not await provider.fetch_all(employee_db, '434', user_token='viewer-token', period_ids=['p'])
    assert not client.calls


@pytest.mark.asyncio
async def test_period_dates_shanghai_boundaries_pagination_and_cache():
    from datetime import date, datetime
    from types import SimpleNamespace
    from app.performance.okr_provider import _period_catalog, matching_periods, BEIJING
    def dt(value):
        return datetime.fromisoformat(value).replace(tzinfo=BEIJING)
    def period(key, start, end, status=0):
        return {"id": key, "status": status, "period_start_time": str(int(dt(start).timestamp()*1000)), "period_end_time": str(int(dt(end).timestamp()*1000))}
    cycle = SimpleNamespace(start_at=dt("2026-01-01"), end_at=dt("2026-12-31T23:59"))
    client = _StubFeishuClient()
    client.get_json = AsyncMock(side_effect=[
        {"data": {"has_more": True, "page_token": "next", "items": [
            period("future", "2027-01-01", "2027-02-28"), period("jan", "2026-01-01", "2026-02-28"),
            period("old", "2025-11-01", "2025-12-31"), period("sep", "2026-09-01", "2026-10-31"),
            {**period("year", "2026-01-01", "2026-12-31"), "name": "2026 年度 OKR"},
        ]}},
        {"data": {"has_more": False, "items": [period("nov", "2026-11-01", "2026-12-31"), period("hidden", "2026-12-01", "2026-12-31", 3), period("cross", "2026-12-01", "2027-01-01"), period("bad", "2026-12-01", "2026-12-31", 2)]}},
    ])
    periods = await _period_catalog(client)
    assert await _period_catalog(client) == periods and client.get_json.await_count == 2
    assert client.get_json.await_args.args[1]["page_token"] == "next"
    ids = matching_periods(periods, cycle, [], date(2026, 12, 15))
    assert ids == ["nov", "sep", "year", "jan"]
    assert [periods[key][2] for key in ids] == ["2026.11~2026.12", "2026.09~2026.10", "2026.01~2026.12", "2026.01~2026.02"]
    assert matching_periods(periods, cycle, [], date(2027, 3, 1)) == ids
    assert matching_periods(periods, cycle, [], date(2026, 8, 1)) == ["year", "jan"]
    assert matching_periods(periods, cycle, ["old", "nov"], date(2026, 12, 15)) == ["nov"]


@pytest.mark.asyncio
async def test_task_okr_login_session_rechecks_permission(monkeypatch, employee_db):
    import httpx
    from types import SimpleNamespace
    from fastapi import FastAPI, Request
    from datetime import datetime
    from app.auth import performance_feishu_oauth as oauth
    from app.core.jwt import create_performance_employee_token, decode_token_payload
    from app.performance import okr_router, okr_provider, okr_profile

    app = FastAPI()
    app.include_router(okr_router.router, prefix='/api/v1')
    cycle = SimpleNamespace(start_at=datetime(2020, 1, 1, tzinfo=okr_provider.BEIJING), end_at=datetime(2020, 12, 31, tzinfo=okr_provider.BEIJING))
    conn = employee_db.conn
    oauth.OKR_SESSIONS.create(conn)
    db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute), scalar=AsyncMock(side_effect=conn.scalar), commit=AsyncMock())
    claims = decode_token_payload(create_performance_employee_token(1, 'a' * 64))
    await oauth.retain_okr_grant(db, claims, 'V', 'ou_V', dict(access_token='viewer-only', scope=oauth.OKR_SCOPE, expires_in=3600))
    db.execute = AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: cycle))
    actor = SimpleNamespace(subject_type='EMPLOYEE', effective_employee_no='V', switch_session_id=None, feishu_employee_session=True)
    async def context(request: Request):
        request.state.performance_token_payload = claims if request.headers['authorization'] == 'Bearer first' else {**claims, 'jti': 'other'}
        return actor
    app.dependency_overrides[okr_router.get_session] = lambda: db
    app.dependency_overrides[okr_router.get_performance_access_context] = context
    monkeypatch.setattr(okr_router, '_authorized_task', AsyncMock(return_value=SimpleNamespace(target_employee_no='T', cycle_ref='c')))
    async def resolve(self, db, no):
        return 'ou_' + no
    monkeypatch.setattr(okr_provider.FeishuOkrProvider, 'resolve_open_id', resolve)
    client = _StubFeishuClient()
    monkeypatch.setattr(okr_provider, 'get_performance_feishu_client', lambda: client)
    async def get(path, params, *, user_token=None):
        if path == '/okr/v1/periods':
            assert not user_token
            return {'data': {'items': [
                {'id': 'period-0', 'status': 0, 'period_start_time': '1577808000000', 'period_end_time': '1582905600000'},
                {'id': 'empty', 'name': '第三月', 'status': 0, 'period_start_time': '1582992000000', 'period_end_time': '1585584000000'},
                {'id': 'outside', 'status': 0, 'period_start_time': '1609430400000', 'period_end_time': '1612022400000'},
            ]}}
        assert path == '/okr/v1/users/ou_T/okrs' and user_token == 'viewer-only'
        client.calls.append(path)
        payload = _period_payload(0, 1, 1)
        if len(client.calls) > 1:
            payload['data']['okr_list'][0]['permission'] = 0
        return payload
    client.get_json = get
    path = okr_profile.ROOT + '/tasks/17/okr?include_periods=true'
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://example.test', headers={'Authorization': 'Bearer first'}) as api:
        response = await api.get(path)
        assert response.headers['cache-control'] == 'no-store'
        assert 'viewer-only' not in response.text + str(response.headers) and 'okr_authorize_url' not in response.json()
        loaded = response.json()
        assert loaded['okr']['period_id'] == 'period-0' and loaded['okrs'] == [loaded['okr']]
        assert loaded['okr_periods'] == [
            {'period_id': 'empty', 'period_label': '2020.03~2020.03'},
            {'period_id': 'period-0', 'period_label': '2020.01~2020.02'},
        ]
        denied = (await api.get(path)).json()
        assert denied['okrs'] == [] and denied['okr'] is None and len(client.calls) == 2
        assert denied['okr_periods'] == loaded['okr_periods']
        assert (await api.get(path, headers={'Authorization': 'Bearer second'})).json()['okr_error'] == 'session_required'
        actor.effective_employee_no = 'other'
        assert (await api.get(path)).json()['okr_error'] == 'session_required' and len(client.calls) == 2
        actor.effective_employee_no = 'V'
        actor.feishu_employee_session = False
        assert (await api.get(path)).json()['okr_error'] == 'session_required'
        actor.feishu_employee_session = True
        client.get_json = AsyncMock(return_value={'data': {'total': 0, 'okr_list': []}})
        assert (await api.get(path)).json() == denied
        client.get_json = AsyncMock(side_effect=FeishuClientError('hidden', 1001002))
        assert (await api.get(path)).json() == denied
        client.get_json = AsyncMock(side_effect=FeishuClientError('scope', 99991679))
        assert (await api.get(path)).json()['okr_error'] == 'session_required'
        assert client.get_json.await_count == 1
        now = oauth.time.time()
        monkeypatch.setattr(oauth, 'time', SimpleNamespace(time=lambda: now + 3601))
        expired = (await api.get(path)).json()
        assert expired['okr_error'] == 'session_required' and expired['okrs'] == [] and client.get_json.await_count == 1


@pytest.fixture
def period_task_api(monkeypatch):
    from types import SimpleNamespace
    from app.performance import okr_router, projects_router
    task = SimpleNamespace(id=17, cycle_ref="cycle-1", task_kind="evaluation", target_employee_no="E001")
    node = SimpleNamespace(node_type="evaluation", node_id="current")
    db = SimpleNamespace(get=AsyncMock(return_value=task))
    auth = AsyncMock(return_value=(task, node))
    template = AsyncMock(return_value={"content": [{"content_slot": "reference", "reference_kind": "more", "reference_value": "okr"}]})
    policy = AsyncMock(return_value=True)
    views = map_feishu_okrs(_period_payload(0, 2))
    all_periods = AsyncMock(return_value=(views, {}))
    monkeypatch.setattr(projects_router, "_self_summary_task", auth)
    monkeypatch.setattr(projects_router, "_self_summary_template", template)
    monkeypatch.setattr(okr_router, "task_okr_access_allowed", policy)
    monkeypatch.setattr(okr_router, "get_okr_provider", lambda: SimpleNamespace(name="feishu"))
    from app.performance import okr_provider
    monkeypatch.setattr(okr_provider, "fetch_employee_okrs", all_periods)
    return SimpleNamespace(route=okr_router.get_task_okr, db=db, auth=auth, template=template, policy=policy, all_periods=all_periods, views=views)


@pytest.mark.asyncio
async def test_switched_task_okr_permission_scope_begins_only_after_authorization(period_task_api):
    from types import SimpleNamespace
    from app.identity_switch.service import SwitchCall, current_switch
    from app.integrations.feishu.feishu_client import validate_okr_employee
    data = period_task_api
    handle = current_switch.set(SwitchCall("session", 7, "REVIEWER", "request", "/performance/okr/tasks/17/okr"))
    context = SimpleNamespace(switch_session_id="session", operator_user_id=7, effective_employee_no="REVIEWER")
    try:
        result = await data.route(17, context=context, db=data.db, include_periods=True)
        assert not result.okrs and not result.okr
        data.all_periods.assert_not_awaited()
        with pytest.raises(FeishuClientError): validate_okr_employee("E001")
        data.auth.side_effect = __import__("fastapi").HTTPException(404, "TASK_NOT_FOUND")
        data.all_periods.reset_mock()
        with pytest.raises(__import__("fastapi").HTTPException): await data.route(17, context=context, db=data.db, include_periods=True)
        data.all_periods.assert_not_awaited()
    finally:
        current_switch.reset(handle)


@pytest.mark.asyncio
async def test_period_api_default_and_opt_in_response_contract(period_task_api):
    data = period_task_api
    legacy = await data.route(17, context=object(), db=data.db)
    assert legacy.okr == data.views[0] and legacy.okrs == []
    data.all_periods.assert_awaited_once()
    data.all_periods.reset_mock()
    result = await data.route(17, context=object(), db=data.db, include_periods=True)
    assert result.okr == data.views[0] and result.okrs == data.views
    assert result.employee_no == "E001" and result.enabled and result.source == "feishu"
    assert data.all_periods.await_args.kwargs["cycle_ref"] == "cycle-1"
    assert data.auth.await_count == data.policy.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["missing", "unauthorized", "unconfigured", "hidden_reference", "policy"])
async def test_period_api_denies_before_accessing_provider(period_task_api, monkeypatch, reason):
    from fastapi import HTTPException
    from app.performance import okr_router
    data = period_task_api
    provider = AsyncMock()
    monkeypatch.setattr(okr_router, "get_okr_provider", provider)
    if reason == "missing":
        data.db.get.return_value = None
    elif reason == "unauthorized":
        data.auth.side_effect = HTTPException(404, "TASK_NOT_FOUND")
    elif reason == "unconfigured":
        data.template.return_value = {"content": []}
    elif reason == "hidden_reference":
        data.template.return_value["content"][0]["settings"] = {"allowView": False}
    else:
        data.policy.return_value = False
    with pytest.raises(HTTPException) as error:
        await data.route(17, context=object(), db=data.db, include_periods=True)
    assert error.value.status_code == (403 if reason == "policy" else 404)
    provider.assert_not_called()
    data.all_periods.assert_not_awaited()


@pytest.mark.asyncio
async def test_period_api_empty_and_disabled_responses(period_task_api, monkeypatch):
    from app.performance import okr_router
    data = period_task_api
    data.all_periods.return_value = ([], {})
    result = await data.route(17, context=object(), db=data.db, include_periods=True)
    assert result.enabled and result.okr is None and result.okrs == []
    data.all_periods.reset_mock()
    monkeypatch.setattr(okr_router, "get_okr_provider", lambda: None)
    result = await data.route(17, context=object(), db=data.db, include_periods=True)
    assert not result.enabled and result.okr is None and result.okrs == []
    data.all_periods.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("period_count", [0, 2])
async def test_management_detail_loads_all_periods_only_when_configured(management_member_data, monkeypatch, period_count):
    from tests.test_performance_projects import context
    from app.performance import okr_provider
    data = management_member_data
    views = map_feishu_okrs(_period_payload(0, period_count))
    fetch = AsyncMock(return_value=(views, {}))
    monkeypatch.setattr(okr_provider, "fetch_employee_okrs", fetch)
    await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    fetch.assert_not_awaited()
    data.nodes[-1].config["template"]["content"].append({"content_slot": "reference", "reference_kind": "more", "reference_value": "okr"})
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert fetch.await_args.kwargs["cycle_ref"] == data.project.cycle_ref
    tab = detail["management_tabs"][-1]
    assert tab["kind"] == "okr" and tab["task_id"] is None
    assert tab["okr"] == (views[0] if views else None) and tab["okrs"] == views
    assert tab["status"] == ("completed" if views else "not_started")


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["forbidden", "outside_scope", "foreign_root"])
async def test_management_okr_denies_before_external_fetch(management_member_data, monkeypatch, reason):
    from fastapi import HTTPException
    from tests.test_performance_projects import context
    from app.performance import okr_provider
    data = management_member_data
    fetch = AsyncMock()
    monkeypatch.setattr(okr_provider, "fetch_employee_okrs", fetch)
    data.nodes[-1].config["template"]["content"].append({"content_slot": "reference", "reference_kind": "more", "reference_value": "okr"})
    if reason == "forbidden":
        monkeypatch.setattr(data.routes, "_project_data_scope", AsyncMock(side_effect=HTTPException(403)))
    elif reason == "outside_scope":
        monkeypatch.setattr(data.routes, "_project_data_scope", AsyncMock(return_value={"E2"}))
    with pytest.raises(HTTPException):
        await data.routes._project_member_detail(data.project, "E1", context(), data.db, 999 if reason == "foreign_root" else 1)
    fetch.assert_not_awaited()
