from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.performance import reference_detail_router as detail
from app.performance.models import PerformanceProject, PerformanceResultOpening


@pytest.fixture
def reference(monkeypatch):
    record = {"opening_id": 21, "cycle_name": "历史周期", "start_at": "2025-01-01", "end_at": "2025-06-30",
              "ratings": [{"name": "绩效评级", "value": "良好"}], "detail": None}
    context = detail.review.PerformanceAccessContext("EMPLOYEE", 0, "查看人", None, (), (), (), effective_employee_no="MANAGER")
    opening = SimpleNamespace(id=21, project_id=3, cycle_ref="past", employee_no="E001")
    project = SimpleNamespace(id=3, cycle_ref="past")
    member = SimpleNamespace(id=31, snapshot_id=42, employee_no="E001")
    db = SimpleNamespace(get=AsyncMock(side_effect=lambda model, key: {
        (PerformanceResultOpening, 21): opening, (PerformanceProject, 3): project,
    }.get((model, key))))
    source = AsyncMock(return_value={"records": [record, {**record, "opening_id": 19}]})
    binding = AsyncMock(return_value=((None, None, None, [member]), [], 42))

    async def projection(*args, tab=None, **kwargs):
        return {
            "default_active_tab": "management-stage-1",
            "person": {"display_name": "成员", "profile_fields": [], "employee_no": "E001"},
            "draft_answers": {"never": "draft"},
            "management_tabs": [
                {"key": key, "node_name": "上级评估", "kind": "node", "node_id": key, "status": "completed",
                 "content_loaded": (tab or "management-stage-1") == key, "form_schema": [],
                 "answers": {"stage": key}, "reconsideration": {"private": "not public here"}, "can_remind": True}
                for key in ("management-stage-1", "management-stage-2")
            ],
        }

    member_detail = AsyncMock(side_effect=projection)
    monkeypatch.setattr(detail.review, "_task_performance_reference", source)
    monkeypatch.setattr(detail.review, "_published_result_binding", binding)
    monkeypatch.setattr(detail.review, "_project_member_detail", member_detail)
    return SimpleNamespace(db=db, context=context, project=project, source=source, binding=binding, member_detail=member_detail)


@pytest.mark.asyncio
@pytest.mark.parametrize("viewers", [("E001", "B"), ("A", "E001"), ("E001", "E001")])
async def test_historical_self_denied_before_loading_results(reference, monkeypatch, viewers):
    resolve = AsyncMock(return_value=viewers)
    monkeypatch.setattr("app.performance.self_exclusion.resolve_performance_viewers", resolve)
    db = reference.db
    opening = await db.get(PerformanceResultOpening, 21)
    db.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: [(opening, reference.project, None)]))
    records = await detail.review._performance_reference_records("now", "E001", db, reference.context)
    assert records == []
    resolve.assert_awaited_once_with(db, reference.context, "past")
    with pytest.raises(HTTPException) as denied:
        await detail.get_performance_reference_detail(10, 21, reference.context, db, None)
    assert denied.value.status_code == 404
    reference.binding.assert_not_awaited()
    reference.member_detail.assert_not_awaited()


@pytest.mark.asyncio
async def test_read_current_scope_can_open_history_without_historical_grant(reference):
    response = await detail.get_performance_reference_detail(10, 21, reference.context, reference.db, "management-stage-2")
    reference.source.assert_awaited_once_with(10, reference.context, reference.db, opening_id=21)
    reference.member_detail.assert_awaited_once_with(reference.project, "E001", reference.context, reference.db, 31,
                                                     skip_scope=True, visibility_role="leader", view="drawer", tab="management-stage-2")
    assert response["active_tab"] == "management-stage-2"
    assert [tab["label"] for tab in response["tabs"]] == ["上级评估", "上级评估", "更多参考"]
    assert response["section"]["tab"]["answers"] == {"stage": "management-stage-2"}
    assert not response["section"]["tab"]["can_remind"]
    assert "reconsideration" not in response["section"]["tab"]
    assert "draft_answers" not in response
    assert "employee_no" not in response["person"]


@pytest.mark.asyncio
async def test_history_records_and_unknown_tab_expose_only_requested_readonly_content(reference):
    history = await detail.get_performance_reference_detail(10, 21, reference.context, reference.db, detail.MORE_REFERENCE_TAB)
    assert history["section"]["kind"] == "more_reference"
    assert [row["opening_id"] for row in history["section"]["records"]] == ["19"]
    assert "detail" not in history["section"]["records"][0]
    fallback = await detail.get_performance_reference_detail(10, 21, reference.context, reference.db, "unknown")
    assert fallback["active_tab"] == "management-stage-1"
    assert fallback["section"]["tab"]["answers"] == {"stage": "management-stage-1"}


@pytest.mark.asyncio
@pytest.mark.parametrize("lost_access", [False, True])
async def test_denies_record_outside_current_reference_or_revoked_source(reference, lost_access):
    if lost_access:
        reference.source.side_effect = HTTPException(404, "TASK_NOT_FOUND")
    with pytest.raises(HTTPException) as error:
        await detail.get_performance_reference_detail(10, 97 if not lost_access else 21, reference.context, reference.db)
    assert (error.value.status_code, error.value.detail) == (404, "PERFORMANCE_REFERENCE_NOT_FOUND")
    reference.db.get.assert_not_awaited()
    reference.member_detail.assert_not_awaited()


@pytest.mark.asyncio
async def test_registered_api_is_read_only_and_revalidates_source(reference, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from app.core.config import settings
    from app.main import app

    monkeypatch.setitem(app.dependency_overrides, detail.get_performance_access_context, lambda: reference.context)
    monkeypatch.setitem(app.dependency_overrides, detail.get_session, lambda: reference.db)
    url = f"{settings.API_PREFIX}/performance/tasks/10/performance-reference/21"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        allowed = await client.get(url, params={"tab": detail.MORE_REFERENCE_TAB})
        assert allowed.status_code == 200, allowed.text
        assert allowed.headers["cache-control"] == "no-store"
        assert allowed.json()["section"]["kind"] == "more_reference"
        assert (await client.post(url)).status_code == 405
        reference.source.side_effect = HTTPException(404, "TASK_NOT_FOUND")
        denied = await client.get(url)
        assert denied.status_code == 404
        assert denied.json() == {"detail": "PERFORMANCE_REFERENCE_NOT_FOUND"}
    assert reference.source.await_count == 2
    reference.member_detail.assert_awaited_once()
