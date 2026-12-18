"""人员组成员筛选契约与匹配口径（REA emp_list filters）。"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.performance.focus_group_members_router import (
    _matches_category,
    _matches_department,
    _parse_member_filters,
)


@pytest.mark.asyncio
async def test_rule_members_round_trip_keeps_switched_targets_hidden(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock
    from app.performance import focus_group_members_router as routes
    from app.performance.auth_context import PerformanceAccessContext

    group = SimpleNamespace(id=1, tab="semester", scope_setting_mode=0, employee_nos=["A", "B", "C", "D"])
    context = PerformanceAccessContext("PORTAL_USER", 2, "B", None, (), (), ("performance.cycles.manage",),
                                       effective_employee_no="B", operator_user_id=1, switch_session_id="switch")
    db = AsyncMock()
    monkeypatch.setattr(routes, "_cycle", AsyncMock(return_value=SimpleNamespace(cycle_ref="C1")))
    monkeypatch.setattr(routes, "_group", AsyncMock(return_value=group))
    monkeypatch.setattr(routes, "excluded_employee_nos", AsyncMock(return_value=frozenset({"A", "B"})))
    monkeypatch.setattr(routes, "_snapshot_people", AsyncMock(return_value=[]))
    monkeypatch.setattr(routes, "_member_added_by", AsyncMock(return_value={}))
    audit = Mock()
    monkeypatch.setattr(routes, "_audit_member_update", audit)
    payload = routes.FocusGroupMembersPayload(employee_nos=["D"])
    saved = await routes.update_focus_group_members(1, 1, payload, context, db)
    assert group.employee_nos == ["A", "B", "D"] and saved["employee_nos"] == ["D"]
    for target in ("A", "B"):
        with pytest.raises(HTTPException) as error:
            await routes.remove_focus_group_member(1, 1, target, context, db)
        assert error.value.status_code == 403
    db.commit.assert_awaited_once()
    audit.assert_called_once()


@pytest.mark.asyncio
async def test_filter_people_use_only_roles_of_visible_group_members(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from app.performance import focus_group_members_router as routes

    group = SimpleNamespace(employee_nos=["A", "B", "C"])
    people = [SimpleNamespace(employee_no=no, display_name="name" + no, direct_supervisor_employee_no=leader,
                              portal_user_id=i) for i, (no, leader) in enumerate([("A", "D"), ("B", "D"), ("C", "B"), ("D", "D")], 1)]
    monkeypatch.setattr(routes, "_cycle", AsyncMock(return_value=SimpleNamespace(cycle_ref="cycle")))
    monkeypatch.setattr(routes, "_group", AsyncMock(return_value=group))
    monkeypatch.setattr(routes, "_visible_nos", AsyncMock(return_value={"C", "D"}))
    monkeypatch.setattr(routes, "_snapshot_people", AsyncMock(return_value=people))
    monkeypatch.setattr(routes, "hydrate_avatar_rows", AsyncMock())
    added = {"A": {"added_by_type": "EMPLOYEE", "added_by_ref": "D"},
             "C": {"added_by_type": routes.SUBJECT_TYPE_PORTAL_USER, "added_by_ref": "1"}}
    monkeypatch.setattr(routes, "_member_added_by", AsyncMock(return_value=added))
    for field, expected in [("leaderIds", "B"), ("operator_ids", "A")]:
        result = await routes.search_focus_group_filter_people(1, 1, field, "name", object(), AsyncMock())
        assert [row["value"] for row in result] == [expected]
    monkeypatch.setattr(routes, "_members", lambda *args, **kwargs: {"people": [{"value": "C"}]})
    for value, count in [("1", 0), ("A", 1)]:
        result = await routes.get_focus_group_members(1, 1, object(), AsyncMock(), filters='{"operator_ids":["' + value + '"]}')
        assert result["total"] == count
    monkeypatch.setattr(routes, "_visible_nos", AsyncMock(return_value={"D"}))
    assert await routes.search_focus_group_filter_people(1, 1, "leaderIds", "name", object(), AsyncMock()) == []
    monkeypatch.setattr(routes, "_visible_nos", AsyncMock(side_effect=HTTPException(403)))
    with pytest.raises(HTTPException) as exc:
        await routes.search_focus_group_filter_people(1, 1, "operator_ids", "name", object(), AsyncMock())
    assert exc.value.status_code == 403


def test_parse_member_filters_accepts_measured_contract():
    raw = (
        '{"leaderIds":["E1"],"departmentIds":["技术中台/效率工具组"],'
        '"categoryIds":["研发类/客户端"],"operator_ids":["E2"],'
        '"start_time":1793462400000,"end_time":1794758399999}'
    )
    assert _parse_member_filters(raw) == {
        "leaderIds": ["E1"],
        "departmentIds": ["技术中台/效率工具组"],
        "categoryIds": ["研发类/客户端"],
        "operator_ids": ["E2"],
        "start_time": 1793462400000,
        "end_time": 1794758399999,
    }


@pytest.mark.parametrize("raw", [
    '{"unknown":["E1"]}',
    '{"leaderIds":"E1"}',
    '{"start_time":true}',
    '{"start_time":-1}',
    '{"departmentIds":[""]}',
])
def test_parse_member_filters_rejects_invalid(raw):
    with pytest.raises(HTTPException) as error:
        _parse_member_filters(raw)
    assert error.value.status_code == 422


def test_parse_member_filters_empty_is_none_effect():
    assert _parse_member_filters(None) == {}
    assert _parse_member_filters("{}") == {}


def test_department_matches_parent_path():
    person = {"organization_ref": "技术中台/效率工具组"}
    assert _matches_department(person, ["技术中台"])
    assert _matches_department(person, ["技术中台/效率工具组"])
    assert not _matches_department(person, ["技术中台/运维中心"])
    assert not _matches_department({"organization_ref": None}, ["技术中台"])


def test_category_matches_family_or_leaf():
    person = {"job_family": "研发类", "job_category": "客户端"}
    assert _matches_category(person, ["研发类"])
    assert _matches_category(person, ["研发类/客户端"])
    assert not _matches_category(person, ["研发类/服务端"])
    assert not _matches_category(person, ["产品类"])
