from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.core.db import get_session
from app.performance.auth_context import PerformanceAccessContext, get_performance_access_context
from app.performance.models import PerformanceWorkbenchEntry, PerformanceWorkbenchSetting
from app.performance.workbench_settings_router import (
    WorkbenchAnnouncementCreate,
    WorkbenchEntryCreate,
    WorkbenchEntryPatch,
    _announcement_or_404,
    _entry_or_404,
    consumer_router,
    get_workbench_announcement_feed,
    router,
)


def test_workbench_setting_payloads_trim_and_reject_unknown_fields():
    entry = WorkbenchEntryCreate(title=" 入口 ", link=" https://example.com ", icon=" ")
    announcement = WorkbenchAnnouncementCreate(title=" 公告 ", link=" /notice ")

    assert entry.title == "入口"
    assert entry.link == "https://example.com"
    assert entry.icon is None
    assert entry.visibility == "所有人"
    assert announcement.title == "公告"
    assert announcement.cycle_label == "所有周期"
    assert announcement.require_ack is False

    with pytest.raises(ValidationError):
        WorkbenchEntryCreate(title=" ", link="/entry")
    with pytest.raises(ValidationError):
        WorkbenchEntryCreate(title="入口", link="/entry", unknown="value")
    with pytest.raises(ValidationError):
        WorkbenchEntryPatch(title=" ")


@pytest.mark.asyncio
async def test_workbench_setting_missing_resources_return_stable_error():
    class Db:
        async def get(self, *_args):
            return None

    with pytest.raises(Exception) as entry_error:
        await _entry_or_404(Db(), 10)  # type: ignore[arg-type]
    with pytest.raises(Exception) as announcement_error:
        await _announcement_or_404(Db(), 11)  # type: ignore[arg-type]

    assert entry_error.value.status_code == 404
    assert entry_error.value.detail == "WORKBENCH_SETTING_NOT_FOUND"
    assert announcement_error.value.status_code == 404
    assert announcement_error.value.detail == "WORKBENCH_SETTING_NOT_FOUND"


def test_workbench_setting_models_have_expected_defaults():
    now = datetime.now(UTC)
    item = SimpleNamespace(
        id=1,
        title="入口",
        status="active",
        link="/entry",
        icon=None,
        visibility="所有人",
        display_order=0,
        created_at=now,
        updated_at=now,
    )


@pytest.mark.asyncio
async def test_workbench_announcement_feed_honors_global_switch():
    class Db:
        async def get(self, *_args):
            return SimpleNamespace(announcement_enabled=False)

        async def execute(self, *_args):
            raise AssertionError("disabled feed should not query announcements")

    result = await get_workbench_announcement_feed(cycle_ref=None, context=SimpleNamespace(), db=Db())

    assert result.announcement_enabled is False
    assert result.items == []


@pytest.mark.asyncio
async def test_workbench_announcement_feed_returns_configured_global_announcement():
    now = datetime.now(UTC)
    announcement = SimpleNamespace(
        id=7,
        title="绩效面谈指引",
        link="/performance/review",
        cycle_label="所有周期",
        cycle_ref=None,
        status="active",
        visibility="所有人",
        visibility_roles=[],
        title_en="",
        link_en="",
        description="",
        description_en="",
        image_id=None,
        image_en_id=None,
        require_ack=False,
        display_order=0,
        updated_at=now,
    )

    class Result:
        def scalars(self):
            return SimpleNamespace(all=lambda: [announcement])

    class Db:
        async def get(self, *_args):
            return None

        async def execute(self, statement):
            sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_workbench_announcements.status = 'active'" in sql
            assert "performance_workbench_announcements.cycle_ref IS NULL" in sql
            return Result()

    result = await get_workbench_announcement_feed(cycle_ref=None, context=SimpleNamespace(), db=Db())

    assert result.announcement_enabled is True
    assert result.items[0].title == "绩效面谈指引"
    assert result.items[0].link == "/performance/review"


def test_workbench_entry_feed_is_read_only_and_filters_for_authenticated_viewers():
    app = FastAPI()
    app.include_router(consumer_router)
    app.include_router(router)
    entries = PerformanceWorkbenchEntry.__table__
    settings = PerformanceWorkbenchSetting.__table__
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as connection:
        entries.create(connection)
        settings.create(connection)
        connection.execute(settings.insert().values(id=1, announcement_enabled=False))
        connection.execute(entries.insert(), [
            {"id": item_id, "title": f"入口 {item_id}", "link": link, "status": status,
             "visibility": visibility, "display_order": order, "icon": icon}
            for item_id, link, status, visibility, order, icon in [
                (1, " /local ", "active", "所有人", 2, None),
                (2, "https://example.com/help", "active", "所有人", 1, "help"),
                (3, "/inactive", "inactive", "所有人", 0, None),
                (4, "/restricted", "active", "指定角色", 0, None),
                (5, "data:text/html,example", "active", "所有人", 0, None),
                (6, "//example.com", "active", "所有人", 0, None),
                (7, "/second", "active", "所有人", 1, None),
                (8, " ", "active", "所有人", 0, None),
                (9, "http://[", "active", "所有人", 0, None),
            ]
        ])

    class Db:
        async def execute(self, statement):
            with engine.connect() as connection:
                return connection.execute(statement).freeze()()

    app.dependency_overrides[get_session] = Db
    path = "/performance/workbench/entries"
    with TestClient(app) as client:
        assert client.get(path).status_code == 401
        app.dependency_overrides[get_performance_access_context] = lambda: PerformanceAccessContext(
            subject_type="PORTAL_USER", subject_id=1, display_name="员工", account_type=None,
            portal_entry_permissions=("performance.app",), role_grants=(), permission_codes=(),
        )
        assert client.get("/performance/workbench-settings/entries").status_code == 403
        assert client.post(path).status_code == 405
        response = client.get(path)
    engine.dispose()

    assert response.status_code == 200
    assert response.json() == [
        {"id": 2, "title": "入口 2", "link": "https://example.com/help", "icon": "help"},
        {"id": 7, "title": "入口 7", "link": "/second", "icon": None},
        {"id": 1, "title": "入口 1", "link": "/local", "icon": None},
    ]
