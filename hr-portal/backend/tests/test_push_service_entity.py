from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Request
from sqlalchemy import BigInteger, Column, Date, DateTime, MetaData, Numeric, String, Table

from app.core.secret_box import decrypt, encrypt
from app.data.dynamic_loader import _make_model_from_table
from app.data.models import DATA_TABLES, TableColumn
from app.datasources.sync_service import PERIOD_TABLES
from app.push import push_service
from app.push.models import PushTarget
from app.push.pg_hba import build_rules
from app.push.router import PushTargetIn, _build_integration_documentation, _normalize_query_parameters, _runtime_filters_from_request, _to_out, _validate_ip_whitelist_settings, create_push_target, expose_data, update_push_target
from app.reports.models import Report
from tests.entity_helpers import make_legacy_raw_model
from uvicorn import Config
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware


pytestmark = pytest.mark.asyncio


class FakeScalarResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None


class FakeResult:
    def __init__(self, value=None, rows=None):
        self.value = value
        self.rows = rows

    def scalar_one(self):
        return self.value

    def scalar_one_or_none(self):
        return self.value

    def one_or_none(self):
        return self.value

    def scalars(self):
        if self.rows is not None:
            return FakeScalarResult(self.rows)
        return FakeScalarResult([] if self.value is None else [self.value])

    def all(self):
        return list(self.rows or [])


class FakeSession:
    def __init__(self, *, results=(), get_obj=None, count_result=None, finebi_schemas=None):
        self.results = list(results)
        self.get_obj = get_obj
        self.count_result = count_result
        self.finebi_schemas = finebi_schemas
        self.executed = []
        self.commits = 0

    async def execute(self, statement, params=None):
        self.executed.append((statement, params))
        if self.finebi_schemas is not None and "FROM pg_namespace" in str(statement):
            return FakeResult(rows=self.finebi_schemas)
        if self.count_result is not None and str(statement).startswith("SELECT COUNT(*) FROM"):
            return FakeResult(self.count_result)
        result = self.results.pop(0) if self.results else None
        if isinstance(result, FakeResult):
            return result
        return FakeResult(result)

    async def get(self, model, obj_id):
        return self.get_obj

    async def commit(self):
        self.commits += 1


class FakeResponse:
    def raise_for_status(self):
        return None


class FakeAsyncClient:
    requests = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return None

    async def request(self, method, url, json=None, headers=None):
        self.__class__.requests.append(
            {"method": method, "url": url, "json": json, "headers": headers}
        )
        return FakeResponse()


def make_column(**overrides):
    data = {
        "table_name": "push_entity_table",
        "column_code": "employee_no",
        "column_label": "工号",
        "data_type": "string",
        "is_pk_part": False,
        "is_sensitive": False,
        
        "display_order": 10,
        "auto_discovered": True,
        "copy_from_last_month": False,
        "enum_options": None,
        "agg_role": "dimension",
        "is_computed": False,
        "formula_expr": None,
        "description": None,
        "created_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
        "updated_at": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    data.update(overrides)
    return TableColumn(**data)


def make_entity_model(table_name: str):
    table = Table(
        table_name,
        MetaData(),
        Column("id", BigInteger, primary_key=True),
        Column("pk_hash", String(64), nullable=False),
        Column("synced_at", DateTime(timezone=True)),
        Column("month", String),
        Column("employee_no", String),
        Column("amount", Numeric),
        Column("hire_date", Date),
        Column("settled_at", DateTime(timezone=True)),
    )
    return _make_model_from_table(table_name, table)


async def test_snapshot_view_type_conflicts_report_only_incompatible_columns():
    conflicts = push_service._snapshot_view_type_conflicts(
        {"岗位工资": "NUMERIC", "工号": "TEXT"},
        {"岗位工资": "text", "工号": "character varying"},
    )

    assert conflicts == [("岗位工资", "text", "NUMERIC")]


def make_row(model, **overrides):
    data = {
        "id": 1,
        "pk_hash": "pk1",
        "synced_at": datetime(2026, 6, 15, 8, 30, tzinfo=timezone.utc),
        "month": "202606",
        "employee_no": "E001",
        "amount": Decimal("1234.50"),
        "hire_date": date(2021, 1, 1),
        "settled_at": datetime(2026, 6, 15, 9, 0, tzinfo=timezone.utc),
    }
    data.update(overrides)
    return model(**data)


def register_table(table_name: str, model, *, period=False):
    old_model = DATA_TABLES.get(table_name)
    old_period = PERIOD_TABLES.get(table_name)
    DATA_TABLES[table_name] = model
    if period:
        PERIOD_TABLES[table_name] = {
            "period_col": "month",
            "offset_key": "MONTH_OFFSET",
            "period_source": "field",
        }
    else:
        PERIOD_TABLES.pop(table_name, None)
    return old_model, old_period


def restore_table(table_name: str, old_model, old_period):
    if old_model is None:
        DATA_TABLES.pop(table_name, None)
    else:
        DATA_TABLES[table_name] = old_model
    if old_period is None:
        PERIOD_TABLES.pop(table_name, None)
    else:
        PERIOD_TABLES[table_name] = old_period


def sql_texts(db: FakeSession) -> list[str]:
    return [str(statement) for statement, _ in db.executed]


async def _async_value(value):
    return value


async def test_load_source_rows_reads_entity_columns_and_keeps_native_values():
    table_name = "push_entity_source"
    model = make_entity_model(table_name)
    old_model, old_period = register_table(table_name, model, period=True)
    columns = [
        make_column(table_name=table_name, column_code="month", column_label="月份"),
        make_column(table_name=table_name, column_code="employee_no", column_label="工号"),
        make_column(table_name=table_name, column_code="amount", column_label="金额", data_type="number"),
        make_column(table_name=table_name, column_code="hire_date", column_label="入职日期", data_type="date"),
        make_column(table_name=table_name, column_code="settled_at", column_label="结算时间", data_type="datetime"),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),
            FakeResult(rows=[make_row(model)]),
        ]
    )

    try:
        rows = await push_service._load_source_rows(table_name, db, "202606")
    finally:
        restore_table(table_name, old_model, old_period)

    assert rows == [
        {
            "month": "202606",
            "employee_no": "E001",
            "amount": Decimal("1234.50"),
            "hire_date": date(2021, 1, 1),
            "settled_at": datetime(2026, 6, 15, 9, 0, tzinfo=timezone.utc),
        }
    ]
    compiled = "\n".join(sql_texts(db)).lower()
    assert "raw" not in compiled
    assert "jsonb" not in compiled
    assert "month" in compiled


async def test_execute_push_mapping_keeps_empty_mapping_as_same_rows():
    rows = [{"employee_no": "E001", "amount": Decimal("12.50")}]

    mapped = await push_service.execute_push_mapping(rows, [])

    assert mapped is rows
    assert mapped == [{"employee_no": "E001", "amount": Decimal("12.50")}]


async def test_execute_push_mapping_matches_legacy_payload_shape():
    rows = [{"employee_no": "E001", "amount": Decimal("12.50"), "untouched": "keep"}]
    mappings = [{"source": "amount", "target": "pay_amount"}]

    mapped = await push_service.execute_push_mapping(rows, mappings)

    assert mapped == [{"employee_no": "E001", "pay_amount": Decimal("12.50"), "untouched": "keep"}]
    assert mapped == [push_service.apply_field_mappings(rows[0], mappings)]


async def test_execute_push_mapping_blocks_lossy_legacy_shape_before_send():
    with pytest.raises(Exception) as exc_info:
        await push_service.execute_push_mapping(
            [{"employee_no": "E001"}],
            ["unsupported-legacy-shape"],
        )

    assert getattr(exc_info.value, "code", None).value == "MAPPING_LOSSY_WRITE_BLOCKED"


async def test_load_source_rows_rejects_legacy_raw_model():
    table_name = "push_legacy_raw"
    old_model, old_period = register_table(
        table_name,
        make_legacy_raw_model(table_name),
        period=False,
    )

    try:
        with pytest.raises(RuntimeError, match="不是实体列结构"):
            await push_service._load_source_rows(table_name, FakeSession())
    finally:
        restore_table(table_name, old_model, old_period)


async def test_push_http_converts_json_values_without_flattening_loader(monkeypatch):
    table_name = "push_http_entity"
    model = make_entity_model(table_name)
    old_model, old_period = register_table(table_name, model, period=False)
    columns = [
        make_column(table_name=table_name, column_code="employee_no", column_label="工号"),
        make_column(table_name=table_name, column_code="amount", column_label="金额", data_type="number"),
        make_column(table_name=table_name, column_code="hire_date", column_label="入职日期", data_type="date"),
        make_column(table_name=table_name, column_code="settled_at", column_label="结算时间", data_type="datetime"),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),
            FakeResult(rows=[make_row(model)]),
        ]
    )
    FakeAsyncClient.requests = []
    monkeypatch.setattr("httpx.AsyncClient", FakeAsyncClient)

    try:
        count, _ = await push_service.push_http(
            table_name,
            {"url": "https://example.test/hook", "batch_size": 10},
            {},
            [{"source": "amount", "target": "pay_amount"}],
            db,
        )
    finally:
        restore_table(table_name, old_model, old_period)

    assert count == 1
    sent = FakeAsyncClient.requests[0]["json"][0]
    assert sent["employee_no"] == "E001"
    assert sent["pay_amount"] == "1234.50"
    assert sent["hire_date"] == "2021-01-01"
    assert sent["settled_at"] == "2026-06-15T09:00:00+00:00"


async def test_api_expose_endpoint_returns_json_ready_rows():
    table_name = "push_api_entity"
    model = make_entity_model(table_name)
    old_model, old_period = register_table(table_name, model, period=False)
    columns = [
        make_column(table_name=table_name, column_code="employee_no", column_label="工号"),
        make_column(table_name=table_name, column_code="amount", column_label="金额", data_type="number"),
        make_column(table_name=table_name, column_code="hire_date", column_label="入职日期", data_type="date"),
    ]
    pt = PushTarget(
        id=9,
        source_table=table_name,
        name="API 暴露",
        push_type="api_expose",
        settings={"app_id": "app-1", "ip_whitelist": ["127.0.0.1"]},
        secrets_encrypted={"app_secret": encrypt("secret-1")},
        field_mappings=[{"source": "amount", "target": "pay_amount"}],
        is_active=True,
    )
    db = FakeSession(
        get_obj=pt,
        results=[
            FakeResult(rows=columns),
            FakeResult(rows=[make_row(model)]),
        ],
    )
    request = SimpleNamespace(
        headers={"X-App-Id": "app-1", "X-App-Secret": "secret-1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    try:
        rows = await expose_data(9, request, db)
    finally:
        restore_table(table_name, old_model, old_period)

    assert rows == [
        {
            "employee_no": "E001",
            "pay_amount": "1234.50",
            "hire_date": "2021-01-01",
        }
    ]


@pytest.mark.parametrize(
    "proxy_ip,peer_ip,forwarded_for,whitelist,app_secret,expected_ip,expected_status",
    [
        ("172.19.0.5", "172.19.0.5", "192.168.89.221", ["192.168.89.221"], "secret-1", "192.168.89.221", 200),
        ("172.20.0.5", "172.20.0.5", "192.168.89.221", ["192.168.89.221"], "secret-1", "192.168.89.221", 200),
        ("127.0.0.1", "172.19.0.5", "192.168.89.221", ["192.168.89.221"], "secret-1", "172.19.0.5", 403),
        ("172.19.0.5", "192.168.89.6", "192.168.89.221", ["192.168.89.221"], "secret-1", "192.168.89.6", 403),
        ("172.19.0.5", "172.19.0.5", "10.100.12.57", ["192.168.89.221"], "secret-1", "10.100.12.57", 403),
        ("172.19.0.5", "172.19.0.5", "192.168.89.221, 10.100.12.57", ["192.168.89.221"], "secret-1", "10.100.12.57", 403),
        ("172.19.0.5", "172.19.0.5", "192.168.89.221", [], "secret-1", "192.168.89.221", 403),
        ("172.19.0.5", "172.19.0.5", "192.168.89.221", ["192.168.89.221"], "wrong-secret", "192.168.89.221", 401),
    ],
)
async def test_api_expose_proxy_headers(
    monkeypatch, proxy_ip, peer_ip, forwarded_for, whitelist, app_secret, expected_ip, expected_status,
):
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", proxy_ip)
    config = Config("app.main:app", proxy_headers=True)
    pt = PushTarget(
        id=17,
        source_table="push_api_entity",
        push_type="api_expose",
        settings={"app_id": "app-1", "ip_whitelist": whitelist},
        secrets_encrypted={"app_secret": encrypt("secret-1")},
        field_mappings=[],
        is_active=True,
    )
    db = FakeSession(get_obj=pt)
    loaded = []

    async def load_rows(*args, **kwargs):
        loaded.append(True)
        return [{"amount": "1234.50"}]

    async def resolve_policy(*args, **kwargs):
        return {}

    async def map_rows(rows, *args, **kwargs):
        return rows

    monkeypatch.setattr(push_service, "_load_source_rows", load_rows)
    monkeypatch.setattr(push_service, "_resolve_push_mapping_policy", resolve_policy)
    monkeypatch.setattr(push_service, "execute_push_mapping", map_rows)

    async def app(scope, receive, send):
        request = Request(scope)
        assert request.client.host == expected_ip
        if expected_status == 200:
            assert await expose_data(17, request, db) == [{"amount": "1234.50"}]
        else:
            with pytest.raises(HTTPException) as exc_info:
                await expose_data(17, request, db)
            assert exc_info.value.status_code == expected_status

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/v1/push-targets/17/data",
        "query_string": b"",
        "scheme": "http",
        "client": (peer_ip, 41052),
        "headers": [
            (b"x-app-id", b"app-1"),
            (b"x-app-secret", app_secret.encode()),
            (b"x-forwarded-for", forwarded_for.encode()),
        ],
    }
    await ProxyHeadersMiddleware(app, trusted_hosts=config.forwarded_allow_ips)(scope, None, None)
    assert bool(loaded) is (expected_status == 200)


async def test_api_expose_proxy_deployment_configuration():
    portal = Path(__file__).resolve().parents[2]
    compose = (portal / "docker-compose.yml").read_text(encoding="utf-8")
    entrypoint = (portal / "backend/entrypoint.sh").read_text(encoding="utf-8")
    env_example = (portal / ".env.example").read_text(encoding="utf-8")
    assert "      FORWARDED_ALLOW_IPS: ${FORWARDED_ALLOW_IPS:-127.0.0.1}" in compose
    assert 'exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers "$@"' in entrypoint
    assert "FORWARDED_ALLOW_IPS=127.0.0.1" in env_example


async def test_api_expose_endpoint_rejects_inactive_target():
    pt = PushTarget(
        id=9,
        source_table="push_api_entity",
        name="API 暴露",
        push_type="api_expose",
        settings={"app_id": "app-1", "ip_whitelist": ["127.0.0.1"]},
        secrets_encrypted={"app_secret": encrypt("secret-1")},
        is_active=False,
    )
    db = FakeSession(get_obj=pt)
    request = SimpleNamespace(
        headers={"X-App-Id": "app-1", "X-App-Secret": "secret-1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    with pytest.raises(HTTPException) as exc_info:
        await expose_data(9, request, db)

    assert exc_info.value.status_code == 404
    assert db.executed == []


@pytest.mark.parametrize("settings", [
    {"app_id": "app-1"},
    {"app_id": "app-1", "ip_whitelist": []},
])
async def test_api_expose_endpoint_rejects_empty_ip_whitelist(settings):
    pt = PushTarget(
        id=9,
        source_table="push_api_entity",
        name="API 暴露",
        push_type="api_expose",
        settings=settings,
        secrets_encrypted={"app_secret": encrypt("secret-1")},
        is_active=True,
    )
    db = FakeSession(get_obj=pt)
    request = SimpleNamespace(
        headers={"X-App-Id": "app-1", "X-App-Secret": "secret-1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    with pytest.raises(HTTPException) as exc_info:
        await expose_data(9, request, db)

    assert exc_info.value.status_code == 403
    assert db.executed == []


async def test_api_expose_endpoint_skips_ip_check_when_disabled(monkeypatch):
    pt = PushTarget(
        id=9,
        source_table="push_api_entity",
        name="API 暴露",
        push_type="api_expose",
        settings={"app_id": "app-1", "ip_whitelist_enabled": False, "ip_whitelist": []},
        secrets_encrypted={"app_secret": encrypt("secret-1")},
        is_active=True,
    )
    db = FakeSession(get_obj=pt)
    monkeypatch.setattr(push_service, "_load_source_rows", lambda *args, **kwargs: _async_value([{"amount": "1234.50"}]))
    monkeypatch.setattr(push_service, "_resolve_push_mapping_policy", lambda *args, **kwargs: _async_value({}))
    monkeypatch.setattr(push_service, "execute_push_mapping", lambda rows, *args, **kwargs: _async_value(rows))
    request = SimpleNamespace(
        headers={"X-App-Id": "app-1", "X-App-Secret": "secret-1"},
        client=SimpleNamespace(host="203.0.113.10"),
    )

    assert await expose_data(9, request, db) == [{"amount": "1234.50"}]


async def test_pg_hba_omits_rules_when_ip_whitelist_is_disabled():
    target = SimpleNamespace(settings={
        "readonly_user": "readonly_target",
        "database": "hr_portal",
        "ip_whitelist_enabled": False,
        "ip_whitelist": ["10.0.0.1"],
    })

    assert "readonly_target" not in build_rules([target])


async def test_ip_whitelist_settings_validate_disabled_and_cidr_modes():
    _validate_ip_whitelist_settings("api_expose", {"ip_whitelist_enabled": False, "ip_whitelist": []})
    _validate_ip_whitelist_settings("api_expose", {"ip_whitelist_enabled": True, "ip_whitelist": ["10.0.0.0/24"]})
    with pytest.raises(HTTPException, match="至少配置一个"):
        _validate_ip_whitelist_settings("api_expose", {"ip_whitelist_enabled": True, "ip_whitelist": []})


class ReportPushSession(FakeSession):
    async def get(self, model, obj_id):
        if model is Report:
            return SimpleNamespace(id=obj_id, name="测试报表", owner_id=7)
        return self.get_obj

    async def flush(self):
        pass

    async def refresh(self, obj):
        pass


def feishu_push_target():
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    return PushTarget(
        id=18, source_table="report:3", source_type="report", source_id="3", source_label="测试报表",
        name="原配置", push_type="feishu_sheet", settings={"spreadsheet_token": "sheet-fixture", "sheet_id": "tab-fixture"},
        secrets_encrypted={"app_id": encrypt("app-fixture"), "app_secret": encrypt("old-fixture")},
        is_active=True, last_status="pending", created_at=now, updated_at=now,
    )


@pytest.mark.parametrize("secrets,expected_secret", [({}, "old-fixture"), ({"app_id": " ", "app_secret": "new-fixture"}, "new-fixture")])
async def test_feishu_report_push_update_preserves_unsubmitted_credentials_and_uses_saved_destination(monkeypatch, secrets, expected_secret):
    target = feishu_push_target()
    db = ReportPushSession(get_obj=target)
    old_app_id = target.secrets_encrypted["app_id"]
    result = await update_push_target(18, PushTargetIn(
        source_table="report:3", name="重命名", push_type="feishu_sheet", settings=target.settings, secrets=secrets,
    ), SimpleNamespace(id=7), db)
    assert result.settings["spreadsheet_token"] == "sheet-fixture"
    assert result.settings["sheet_id"] == "tab-fixture"
    assert "secrets" not in result.model_dump()
    assert "secrets_encrypted" not in result.model_dump()
    assert target.secrets_encrypted["app_id"] == old_app_id
    assert target.secrets_encrypted["app_secret"] != expected_secret
    assert decrypt(target.secrets_encrypted["app_secret"]) == expected_secret
    assert db.commits == 1

    async def token(base_url, token_url, app_id, app_secret):
        assert (app_id, app_secret) == ("app-fixture", expected_secret)
        return "tenant-fixture"

    writes = []

    async def put(base_url, tenant_token, spreadsheet_token, write_range, values):
        assert (tenant_token, spreadsheet_token) == ("tenant-fixture", "sheet-fixture")
        writes.append((write_range, values))

    monkeypatch.setattr(push_service, "_get_feishu_tenant_token", token)
    monkeypatch.setattr(push_service, "_put_feishu_values", put)
    monkeypatch.setattr(push_service, "_ensure_feishu_sheet_id", lambda *args: _async_value(args[-1]))
    monkeypatch.setattr(push_service, "_load_source_rows", lambda *args: _async_value([{"amount": 100}]))
    monkeypatch.setattr(push_service, "_load_source_columns_meta", lambda *args: _async_value((["amount"], {"amount": "金额"}, {})))
    monkeypatch.setattr(push_service, "_resolve_push_mapping_policy", lambda *args, **kwargs: _async_value({}))
    monkeypatch.setattr(push_service, "execute_push_mapping", lambda rows, *args, **kwargs: _async_value(rows))
    rows, _ = await push_service.execute_push(18, db)
    assert rows == 1
    assert writes == [("tab-fixture!A1:A1", [["金额"]]), ("tab-fixture!A2:A2", [[100]])]


@pytest.mark.parametrize("create", [False, True])
async def test_feishu_target_rejects_blank_destination_before_commit(create):
    target = feishu_push_target()
    db = ReportPushSession(get_obj=target)
    payload = PushTargetIn(source_table="report:3", name="不能保存", push_type="feishu_sheet", settings={"spreadsheet_token": " "})
    user = SimpleNamespace(id=7)
    with pytest.raises(HTTPException, match="Spreadsheet Token") as error:
        if create:
            await create_push_target(payload, user, db)
        else:
            await update_push_target(18, payload, user, db)
    assert error.value.status_code == 400
    assert db.commits == 0
    assert target.settings["spreadsheet_token"] == "sheet-fixture"


@pytest.mark.parametrize("restricted_id", [3, 4])
async def test_feishu_update_requires_edit_access_to_both_report_sources(restricted_id):
    class RestrictedSession(ReportPushSession):
        async def get(self, model, obj_id):
            if model is Report and obj_id == restricted_id:
                return SimpleNamespace(id=obj_id, owner_id=10)
            return await super().get(model, obj_id)

    target = feishu_push_target()
    db = RestrictedSession(get_obj=target)
    payload = PushTargetIn(
        source_table="report:4", name="迁移配置", push_type="feishu_sheet",
        settings=target.settings, secrets={"app_secret": "new-fixture"},
    )
    with pytest.raises(HTTPException) as error:
        await update_push_target(18, payload, SimpleNamespace(id=7), db)
    assert error.value.status_code == 403
    assert db.commits == 0
    assert decrypt(target.secrets_encrypted["app_secret"]) == "old-fixture"


async def test_api_expose_endpoint_rejects_ip_outside_whitelist():
    pt = PushTarget(
        id=9,
        source_table="push_api_entity",
        name="API 暴露",
        push_type="api_expose",
        settings={"app_id": "app-1", "ip_whitelist": ["10.0.0.1"]},
        secrets_encrypted={"app_secret": encrypt("secret-1")},
        is_active=True,
    )
    db = FakeSession(get_obj=pt)
    request = SimpleNamespace(
        headers={"X-App-Id": "app-1", "X-App-Secret": "secret-1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    with pytest.raises(HTTPException) as exc_info:
        await expose_data(9, request, db)

    assert exc_info.value.status_code == 403
    assert db.executed == []


async def test_push_target_out_resolves_physical_table_label():
    """Table source should return RegisteredTable.table_label instead of physical name."""
    pt = PushTarget(
        id=4,
        source_table="feishu_spreadsheet_fetch_test",
        source_type="table",
        source_id="feishu_spreadsheet_fetch_test",
        source_label="feishu_spreadsheet_fetch_test",
        name="table push",
        description=None,
        push_type="http_push",
        settings={},
        field_mappings=[],
        is_active=True,
        last_status="never",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db = FakeSession(results=[FakeResult(value="Feishu import test")])

    out = await _to_out(pt, db)

    assert out.source_type == "table"
    assert out.source_id == "feishu_spreadsheet_fetch_test"
    assert out.source_label == "Feishu import test"


async def test_push_target_out_falls_back_to_datasource_table_label():
    """If registered table label is physical, use datasource business label."""
    pt = PushTarget(
        id=5,
        source_table="feishu_spreadsheet_fetch_test",
        source_type="table",
        source_id="feishu_spreadsheet_fetch_test",
        source_label="feishu_spreadsheet_fetch_test",
        name="table push",
        description=None,
        push_type="http_push",
        settings={},
        field_mappings=[],
        is_active=True,
        last_status="never",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db = FakeSession(results=[
        FakeResult(value="feishu_spreadsheet_fetch_test"),
        FakeResult(value="Feishu import test"),
    ])

    out = await _to_out(pt, db)

    assert out.source_label == "Feishu import test"


async def test_push_target_out_normalizes_legacy_report_source_table():
    """生产历史数据：source_table=report:{id} 但 source_type 仍为 table 时，返回报表类型和中文名。"""
    pt = PushTarget(
        id=3,
        source_table="report:3",
        source_type="table",
        source_id="report:3",
        source_label="report:3",
        name="报表推送",
        push_type="http_push",
        settings={},
        secrets_encrypted={},
        field_mappings=[],
        is_active=True,
        last_status="pending",
        created_at=datetime(2026, 7, 9, tzinfo=timezone.utc),
        updated_at=datetime(2026, 7, 9, tzinfo=timezone.utc),
    )
    db = FakeSession(get_obj=SimpleNamespace(id=3, name="员工成本报表"))

    out = await _to_out(pt, db)

    assert out.source_type == "report"
    assert out.source_id == "3"
    assert out.source_label == "员工成本报表"


async def test_push_db_snapshot_uses_entity_columns_and_postgres_types(monkeypatch):
    monkeypatch.setattr("app.core.config.settings.DB_PUBLIC_HOST", "localhost")
    table_name = "push_db_entity"
    model = make_entity_model(table_name)
    old_model, old_period = register_table(table_name, model, period=True)
    columns = [
        make_column(table_name=table_name, column_code="month", column_label="月份"),
        make_column(table_name=table_name, column_code="employee_no", column_label="工号"),
        make_column(table_name=table_name, column_code="amount", column_label="金额", data_type="number"),
        make_column(table_name=table_name, column_code="hire_date", column_label="日期", data_type="date"),
        make_column(table_name=table_name, column_code="settled_at", column_label="日期", data_type="datetime"),
    ]
    db = FakeSession(
        results=[
            FakeResult(rows=columns),
        ] + [FakeResult()] * 30,
        count_result=3,
        finebi_schemas=["finebi_other_target"],
    )

    try:
        rows, message = await push_service.push_db_snapshot(
            table_name,
            {
                "_pt_id": "77",
                "readonly_user": "ro_push_db_entity",
                "period_ym": "202606",
            },
            {"readonly_password": "p'wd"},
            [],
            db,
        )
    finally:
        restore_table(table_name, old_model, old_period)

    assert rows == 3
    assert "finebi_push_db_entity_77.t_push_db_entity_77" in message
    full_sql = "\n".join(sql_texts(db))
    assert "raw" not in full_sql.lower()
    assert "jsonb" not in full_sql.lower()
    assert "DO $$" not in full_sql
    assert '"金额" NUMERIC' in full_sql
    assert '"日期" DATE' in full_sql
    assert '"日期_2" TIMESTAMPTZ' in full_sql
    assert 'SELECT id, synced_at, "month" AS "月份"' in full_sql
    assert '"amount" AS "金额"' in full_sql
    assert 'FROM public."push_db_entity" WHERE "month" = :period_ym' in full_sql
    assert 'ALTER ROLE "ro_push_db_entity" SET search_path TO "finebi_push_db_entity_77"' in full_sql
    assert 'REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA "finebi_other_target" FROM "ro_push_db_entity"' in full_sql
    assert 'postgresql://ro_push_db_entity:p%27wd@localhost' in message
    assert 'options=-csearch_path%3Dfinebi_push_db_entity_77' in message
    insert_calls = [
        params
        for sql, params in db.executed
        if str(sql).startswith("INSERT INTO")
    ]
    assert insert_calls == [{"period_ym": "202606"}]


async def test_minimal_query_parameter_configuration_is_normalized(monkeypatch):
    settings = {"query_parameters": [{"column": "salary.pay_month", "required": True}]}

    async def metadata(source_table, db):
        return [{
            "column": "salary.pay_month", "label": "发薪月", "data_type": "string",
            "format_spec": {"format_code": "YYYYMM", "pattern": r"^\d{6}$", "example": "202606"},
            "visible": True, "locked": False,
        }]

    monkeypatch.setattr("app.push.router._report_filter_metadata", metadata)
    await _normalize_query_parameters("report:8", settings, FakeSession())
    assert settings["query_parameters"] == [{
        "name": "period_ym", "label": "发薪月", "column": "salary.pay_month", "op": "eq",
        "pattern": r"^\d{6}$", "format_hint": "YYYYMM", "example": "202606", "required": True,
    }]


async def test_normalize_query_parameters_replaces_stale_format_contract(monkeypatch):
    settings = {"query_parameters": [{"column": "cost_period", "required": False}]}
    existing = [{
        "name": "cost_period", "label": "\u6210\u672c\u5f52\u5c5e\u5e74\u6708", "column": "cost_period", "op": "eq",
        "pattern": None, "format_hint": "\u4e0d\u9650", "example": "\u793a\u4f8b\u503c", "required": True,
    }]

    async def metadata(source_table, db):
        return [{
            "column": "cost_period", "label": "\u6210\u672c\u5f52\u5c5e\u5e74\u6708", "data_type": "string",
            "format_spec": {"format_code": "YYYYMM", "pattern": r"^\d{6}$", "example": "202606"},
            "visible": True, "locked": False,
        }]

    monkeypatch.setattr("app.push.router._query_parameter_metadata", metadata)
    await _normalize_query_parameters("dwd_any_asset", settings, FakeSession(), existing)
    assert settings["query_parameters"][0]["format_hint"] == "YYYYMM"
    assert settings["query_parameters"][0]["example"] == "202606"
    assert settings["query_parameters"][0]["pattern"] == r"^\d{6}$"
    assert settings["query_parameters"][0]["required"] is False


async def test_normalize_query_parameters_preserves_existing_contract(monkeypatch):
    settings = {"query_parameters": [{"column": "salary.pay_month", "required": False}]}
    existing = [{
        "name": "payroll_period", "label": "历史发薪月", "column": "salary.pay_month", "op": "eq",
        "pattern": r"^\d{6}$", "format_hint": "YYYYMM", "example": "202601", "required": True,
    }]

    async def metadata(source_table, db):
        return [{
            "column": "salary.pay_month", "label": "发薪月", "data_type": "string",
            "format_spec": {"format_code": "YYYYMM", "pattern": r"^\d{6}$", "example": "202606"},
            "visible": True, "locked": False,
        }]

    monkeypatch.setattr("app.push.router._report_filter_metadata", metadata)
    await _normalize_query_parameters("report:8", settings, FakeSession(), existing)
    assert settings["query_parameters"][0]["name"] == "payroll_period"
    assert settings["query_parameters"][0]["label"] == "历史发薪月"
    assert settings["query_parameters"][0]["required"] is False
    pt = PushTarget(
        id=17,
        source_table="report:8",
        name="月度成本入账表",
        push_type="api_expose",
        settings={
            "query_parameters": [{
                "name": "period_ym", "label": "月份", "column": "salary.pay_month",
                "op": "eq", "required": True, "pattern": r"^\d{6}$", "format_hint": "YYYYMM",
            }],
        },
    )

    async def metadata(source_table, db):
        return [{"column": "salary.pay_month", "visible": True, "locked": False}]

    monkeypatch.setattr("app.push.router._report_filter_metadata", metadata)
    valid = SimpleNamespace(query_params={"period_ym": "202606"})
    assert await _runtime_filters_from_request(pt, valid, FakeSession()) == [
        {"column": "salary.pay_month", "op": "eq", "value": "202606"}
    ]
    with pytest.raises(HTTPException) as missing:
        await _runtime_filters_from_request(pt, SimpleNamespace(query_params={}), FakeSession())
    assert missing.value.status_code == 400
    with pytest.raises(HTTPException) as malformed:
        await _runtime_filters_from_request(pt, SimpleNamespace(query_params={"period_ym": "2026-06"}), FakeSession())
    assert malformed.value.status_code == 400
    with pytest.raises(HTTPException) as unknown:
        await _runtime_filters_from_request(pt, SimpleNamespace(query_params={"period_ym": "202606", "all": "true"}), FakeSession())
    assert unknown.value.status_code == 400


async def test_period_asset_metadata_uses_registered_period_column():
    from app.push.router import _query_parameter_metadata

    metadata = await _query_parameter_metadata(
        "ads_cost_summary",
        FakeSession(results=[
            SimpleNamespace(is_period=True, period_col="cost_period"),
            FakeResult(rows=[
                SimpleNamespace(
                    column_code="cost_period", column_label="cost period", data_type="string",
                ),
                SimpleNamespace(
                    column_code="employee_no", column_label="employee no", data_type="string",
                ),
            ]),
        ]),
    )

    assert metadata[0]["format_spec"] == {
        "format_code": "YYYYMM", "pattern": r"^\d{6}$", "example": "202606",
    }
    assert metadata[1]["format_spec"] is None


async def test_asset_query_parameters_are_normalized_and_accepted(monkeypatch):
    async def metadata(source_table, db):
        assert source_table == "dwd_employee_cost"
        return [{
            "column": "cost_period", "label": "Cost period", "data_type": "string",
            "format_spec": {"format_code": "YYYYMM", "pattern": r"^\d{6}$", "example": "202606"},
            "visible": True, "locked": False,
        }]

    monkeypatch.setattr("app.push.router._query_parameter_metadata", metadata)
    settings = {"query_parameters": [{"column": "cost_period", "required": True}]}
    await _normalize_query_parameters("dwd_employee_cost", settings, FakeSession())
    assert settings["query_parameters"][0]["name"] == "cost_period"
    assert settings["query_parameters"][0]["pattern"] == r"^\d{6}$"

    pt = PushTarget(
        id=18,
        source_table="dwd_employee_cost",
        name="asset API",
        push_type="api_expose",
        settings=settings,
    )
    filters = await _runtime_filters_from_request(
        pt, SimpleNamespace(query_params={"cost_period": "202606"}), FakeSession()
    )
    assert filters == [{"column": "cost_period", "op": "eq", "value": "202606"}]
    with pytest.raises(HTTPException) as unknown:
        await _runtime_filters_from_request(
            pt, SimpleNamespace(query_params={"cost_period": "202606", "raw_sql": "1=1"}), FakeSession()
        )
    assert unknown.value.status_code == 400


async def test_integration_documentation_contains_ten_api_sections_without_credentials(monkeypatch):
    pt = PushTarget(
        id=17,
        source_table="push_api_entity",
        source_label="月度成本入账表",
        name="月度成本入账表",
        push_type="api_expose",
        settings={
            "app_id": "app-1",
            "query_parameters": [{
                "name": "period_ym", "label": "月份", "column": "pay_month",
                "required": True, "format_hint": "YYYYMM", "example": "202606",
            }],
        },
        secrets_encrypted={"app_secret": encrypt("real-secret")},
        field_mappings=[],
    )

    async def meta(source_table, db):
        return ["pay_month", "amount"], {"pay_month": "发薪月", "amount": "金额"}, {"pay_month": "string", "amount": "number"}

    monkeypatch.setattr("app.push.push_service._load_source_columns_meta", meta)
    monkeypatch.setattr("app.core.config.settings.PUBLIC_BASE_URL", "http://portal.example.test")
    content = await _build_integration_documentation(pt, FakeSession())
    for section in ("一、接口概览", "二、鉴权请求头", "三、查询参数", "四、cURL 调用示例", "五、Python 调用示例", "六、接口原始响应示例", "七、字段名称对照表", "八、业务阅读版响应示例", "九、返回状态说明", "十、接入与安全约定"):
        assert section in content
    assert "real-secret" not in content
    assert "app-1" not in content
    assert "http://portal.example.test/api/v1/push-targets/17/data?period_ym=202606" in content
    assert "由HRPortal管理员单独提供的AppID" in content
    assert "period_ym" in content
    assert "发薪月" in content


async def test_integration_documentation_replaces_stale_asset_format(monkeypatch):
    pt = PushTarget(
        id=19,
        source_table="dws_cost_summary",
        name="asset API",
        push_type="api_expose",
        settings={"query_parameters": [{
            "name": "cost_period", "label": "cost period", "column": "cost_period",
            "required": False, "format_hint": "unlimited", "example": "example",
        }]},
    )

    async def source_meta(source_table, db):
        return ["cost_period"], {"cost_period": "cost period"}, {"cost_period": "string"}

    async def parameter_meta(source_table, db):
        return [{
            "column": "cost_period", "label": "cost period", "data_type": "string",
            "format_spec": {"format_code": "YYYYMM", "pattern": r"^\d{6}$", "example": "202606"},
            "visible": True, "locked": False,
        }]

    monkeypatch.setattr("app.push.push_service._load_source_columns_meta", source_meta)
    monkeypatch.setattr("app.push.router._query_parameter_metadata", parameter_meta)
    monkeypatch.setattr("app.core.config.settings.PUBLIC_BASE_URL", "http://portal.example.test")
    content = await _build_integration_documentation(pt, FakeSession())

    assert "\u683c\u5f0f\uff1aYYYYMM" in content
    assert "\u793a\u4f8b\uff1a202606" in content
    assert "\u683c\u5f0f\uff1aunlimited" not in content


@pytest.mark.asyncio
async def test_database_documentation_distinguishes_realtime_and_snapshot(monkeypatch):
    from app.push.router import _build_integration_documentation

    async def meta(source_table, db):
        return ["employee_no", "amount"], {"employee_no": "工号", "amount": "金额"}, {"employee_no": "string", "amount": "number"}

    monkeypatch.setattr("app.push.push_service._load_source_columns_meta", meta)
    base = dict(
        id=18, source_table="employee_cost", name="数据库消费", settings={
            "host": "192.168.10.13", "port": 5432, "database": "hr_portal",
            "schema": "finebi_employee_cost_18", "view": "employee_cost",
            "readonly_user": "ro_employee_cost", "jdbc_url": "jdbc:postgresql://192.168.10.13:5432/hr_portal",
            "conn_url": "postgresql://ro_employee_cost:secret@192.168.10.13:5432/hr_portal",
            "schedule": "每天 02:00",
        }, secrets_encrypted={}, field_mappings=[], last_status="success", last_rows=12,
    )
    realtime = await _build_integration_documentation(PushTarget(**base, push_type="db_realtime"), FakeSession())
    snapshot = await _build_integration_documentation(PushTarget(**base, push_type="db_snapshot"), FakeSession())
    assert "查询时实时读取当前源数据" in realtime
    assert "无需执行同步" in realtime
    assert "pg_hba.conf" in realtime
    assert 'SELECT * FROM "finebi_employee_cost_18"."employee_cost" LIMIT 100;' in realtime
    assert "最近一次成功同步生成的数据库快照" in snapshot
    assert "每天 02:00" in snapshot
    assert "不是实时数据" in snapshot
    assert "secret" not in realtime
    assert "secret" not in snapshot



    pt = PushTarget(
        id=17, source_table="push_api_entity", name="API", push_type="api_expose",
        settings={"app_id": "app-1"}, secrets_encrypted={"app_secret": encrypt("secret-1")},
    )

    async def meta(source_table, db):
        return [], {}, {}

    monkeypatch.setattr("app.push.push_service._load_source_columns_meta", meta)
    monkeypatch.setattr("app.core.config.settings.PUBLIC_BASE_URL", "")
    with pytest.raises(HTTPException) as exc_info:
        await _build_integration_documentation(pt, FakeSession())
    assert exc_info.value.status_code == 503
    assert "PUBLIC_BASE_URL" in exc_info.value.detail


@pytest.mark.asyncio
async def test_normalize_push_report_sources_repairs_database_row(monkeypatch):
    from scripts.normalize_push_report_sources import normalize_push_report_sources

    pt = PushTarget(
        id=20,
        source_table="report:3",
        source_type="table",
        source_id="report:3",
        source_label="report:3",
        name="report push",
        push_type="http_push",
        settings={},
        secrets_encrypted={},
        field_mappings=[],
        is_active=True,
    )

    class ScalarResult:
        def __init__(self, rows):
            self._rows = rows

        def all(self):
            return self._rows

    class ExecuteResult:
        def scalars(self):
            return ScalarResult([pt])

    class FakeAsyncSession:
        committed = False
        rolled_back = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def execute(self, stmt):
            return ExecuteResult()

        async def get(self, model, ident):
            return SimpleNamespace(id=ident, name="employee cost report")

        async def commit(self):
            self.committed = True

        async def rollback(self):
            self.rolled_back = True

    session = FakeAsyncSession()
    monkeypatch.setattr("scripts.normalize_push_report_sources.AsyncSessionLocal", lambda: session)

    changes = await normalize_push_report_sources()

    assert len(changes) == 1
    assert changes[0].before == ("report:3", "table", "report:3", "report:3")
    assert changes[0].after == ("report:3", "report", "3", "employee cost report")
    assert pt.source_type == "report"
    assert pt.source_id == "3"
    assert pt.source_label == "employee cost report"
    assert session.committed is True
