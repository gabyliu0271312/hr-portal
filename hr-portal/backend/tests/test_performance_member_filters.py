import json
from io import BytesIO
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy import Column, JSON, MetaData, Table
from sqlalchemy.dialects.postgresql import JSONB

from app.performance import projects_router as routes
from app.performance.member_columns_service import column_schema
from app.performance.member_filter_presets_model import PerformanceMemberFilterPreset
from app.performance.member_filters_service import (
    filter_member_rows, member_filter_options, parse_member_filters, sequence_identity, stage_filter_field, rating_filter_field, OPERATORS,
)
from app.performance.models import (
    PerformanceAuditEvent, PerformanceAuthorizationSnapshotPerson, PerformanceCycle, PerformanceFocusGroup, PerformanceNodeTask,
    PerformanceProjectMember, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceResultOpening, PerformanceSubjectVisibilitySetting,
)
from tests.test_performance_management_scope import context, scope_db, seed_matrix_ratings
from tests.test_performance_projects import management_member_data, context as legacy_context


def payload(*conditions, logic="and"):
    return json.dumps({"logic": logic, "conditions": [
        {"key": key, "op": op, "values": values} for key, op, values in conditions
    ]})


def row(no, **values):
    return SimpleNamespace(employee_no=no, display_name=no, project_id=1, project_name="项目一",
                           column_values={"name": no, **values}, filter_values={}, visible_profile_fields=[])


def schema():
    return column_schema([{"key": "rating:grade", "label": "评级"}],
                         ["department", "position_level", "hire_date", "direct_supervisor", "job_sequence"],
                         [{"node_id": "review", "name": "评估"}],
                         available_profile_fields={"department", "department_path", "position_level", "hire_date", "direct_supervisor", "job_sequence", "project_name"})


def test_service_and_or_include_exclude_and_date():
    items = [row("A", department="研发", position_level="P5", hire_date="2026-01-01"),
             row("B", department="产品", position_level="P6", hire_date="2025-01-01"),
             row("C", department="研发", position_level="P6", hire_date=None)]
    result = filter_member_rows(items, parse_member_filters(payload(
        ("department", "in", ["研发"]), ("position_level", "not_in", ["P6"]))), schema())
    assert [item.employee_no for item in result] == ["A"]
    result = filter_member_rows(items, parse_member_filters(payload(
        ("department", "eq", ["产品"]), ("hire_date", "eq", ["2026-01-01"]), logic="or")), schema())
    assert [item.employee_no for item in result] == ["A", "B"]
    result = filter_member_rows(items, parse_member_filters(payload(("hire_date", "ne", ["2026-01-01"]))), schema())
    assert [item.employee_no for item in result] == ["B"]
    assert filter_member_rows(items, parse_member_filters(payload()), schema()) is items


@pytest.mark.parametrize("raw", ["", "{", "[]", "null", '{}',
    '{"logic":"xor","conditions":[]}', '{"logic":"and","conditions":{},"other":0}',
    payload(("name", "contains", ["a"])), payload(("name", "in", [])),
    payload(("name", "eq", ["a", "b"])), payload(("name", "in", [1])),
    payload(("name", "in", ["a"] * 101)), payload(("a" * 257, "in", ["a"])),
    payload(("name", "in", ["a" * 1537])), payload(*[("name", "in", ["a"])] * 31),
    " " * 65537], ids=[f"invalid-{index}" for index in range(16)])
def test_parser_rejects_malformed_and_oversized_filters(raw):
    with pytest.raises(HTTPException) as error:
        parse_member_filters(raw)
    assert error.value.status_code == 422 and error.value.detail == "INVALID_MEMBER_FILTER"


@pytest.mark.parametrize("condition", [("unknown", "in", ["a"]), ("hrbp", "in", ["a"]),
                                       ("hire_date", "in", ["2026-02-30"]), ("hire_date", "in", ["20260101"])])
def test_service_rejects_unknown_forbidden_and_invalid_dates(condition):
    with pytest.raises(HTTPException) as error:
        filter_member_rows([], parse_member_filters(payload(condition)), schema())
    assert error.value.detail == "INVALID_MEMBER_FILTER"


@pytest.mark.parametrize("operator,expected", [("in", ["START", "MID", "END"]), ("not_in", ["BEFORE", "AFTER"])])
def test_date_range_is_inclusive_not_discrete_dates(operator, expected):
    items = [row(no, hire_date=value) for no, value in [
        ("BEFORE", "2026-01-31"), ("START", "2026-02-01"), ("MID", "2026-02-15"),
        ("END", "2026-02-28"), ("AFTER", "2026-03-01"), ("MISSING", None)]]
    result = filter_member_rows(items, parse_member_filters(payload(("hire_date", operator, ["2026-02-01", "2026-02-28"]))), schema())
    assert [item.employee_no for item in result] == expected


@pytest.mark.parametrize("values", [["2026-02-01"], ["2026-02-28", "2026-02-01"],
                                    ["2026-02-01", "2026-02-15", "2026-02-28"]])
def test_date_range_rejects_partial_reversed_or_extra_endpoints(values):
    with pytest.raises(HTTPException) as error:
        filter_member_rows([], parse_member_filters(payload(("hire_date", "in", values))), schema())
    assert error.value.status_code == 422 and error.value.detail == "INVALID_MEMBER_FILTER"


@pytest.mark.parametrize("op", ["in", "not_in", "eq", "ne"])
@pytest.mark.parametrize("value", [None, ""])
def test_null_values_never_match_positive_or_negative_conditions(op, value):
    assert filter_member_rows([row("A", position_level=value)], parse_member_filters(payload(
        ("position_level", op, ["P5"]))), schema()) == []


def test_fields_only_advertise_include_and_exclude_operators():
    fields = member_filter_options([], schema())["fields"]
    assert fields
    assert all([op["value"] for op in field["operators"]] == ["in", "not_in"] for field in fields)


def test_is_manager_field_exposed_with_static_options():
    fields = member_filter_options([row("A")], schema())["fields"]
    is_manager = next(field for field in fields if field["key"] == "is_manager")
    assert is_manager["kind"] == "select"
    assert is_manager["options"] == [{"value": "manager", "label": "是"}, {"value": "not_manager", "label": "否"}]
    assert [op["value"] for op in is_manager["operators"]] == ["in", "not_in"]


def test_filter_by_is_manager_uses_injected_values():
    items = [row("A"), row("B"), row("C")]
    items[0].filter_values = {"is_manager": "manager"}
    items[2].filter_values = {"is_manager": "not_manager"}
    result = filter_member_rows(items, parse_member_filters(payload(("is_manager", "in", ["manager"]))), schema())
    assert [item.employee_no for item in result] == ["A"]
    result = filter_member_rows(items, parse_member_filters(payload(("is_manager", "in", ["not_manager"]))), schema())
    assert [item.employee_no for item in result] == ["C"]
    result = filter_member_rows(items, parse_member_filters(payload(("is_manager", "not_in", ["not_manager"]))), schema())
    assert [item.employee_no for item in result] == ["A"]


@pytest.mark.asyncio
async def test_inject_is_manager_values_uses_manager_standard(monkeypatch):
    from app.performance import auth_rule_service, projects_router

    people = [
        SimpleNamespace(employee_no="E1", direct_supervisor_employee_no="L1", employee_type="正式", employment_status="在职"),
        SimpleNamespace(employee_no="E2", direct_supervisor_employee_no="L1", employee_type="正式", employment_status="离职"),
        SimpleNamespace(employee_no="E3", direct_supervisor_employee_no="L1", employee_type="派遣", employment_status="在职"),
        SimpleNamespace(employee_no="E4", direct_supervisor_employee_no=None, employee_type="正式", employment_status="在职"),
    ]
    db = AsyncMock()

    # 默认标准：有在职直属下级即管理者
    db.get.return_value = None
    monkeypatch.setattr(auth_rule_service, "load_rule_roster_people", AsyncMock(return_value=people))
    items = [SimpleNamespace(employee_no="L1", filter_values={}), SimpleNamespace(employee_no="E4", filter_values={})]
    await projects_router._inject_is_manager_values(db, items)
    assert items[0].filter_values["is_manager"] == "manager"
    assert items[1].filter_values["is_manager"] == "not_manager"

    # 标准二：仅指定人员类型的在职直属下级才算
    db.get.return_value = SimpleNamespace(manager_standard="specific_employee_type_underling", specific_employee_types=["派遣"])
    monkeypatch.setattr(auth_rule_service, "load_rule_roster_people", AsyncMock(return_value=people))
    items = [SimpleNamespace(employee_no="L1", filter_values={}), SimpleNamespace(employee_no="E4", filter_values={})]
    await projects_router._inject_is_manager_values(db, items)
    assert items[0].filter_values["is_manager"] == "manager"  # 有派遣在职下属 E3
    assert items[1].filter_values["is_manager"] == "not_manager"


def test_non_person_options_not_truncated_while_person_search_is_limited():
    items = [row(f"E{index:03}", department=f"部门{index:03}") for index in range(150)]
    departments = member_filter_options(items, schema(), key="department")["fields"][0]["options"]
    people = member_filter_options(items, schema(), key="name", keyword="E")["fields"][0]["options"]
    assert len(departments) == 150
    assert len(people) == 100
    assert len(member_filter_options(items, schema(), key="department", keyword="部门149")["fields"][0]["options"]) == 1


def test_hidden_row_field_never_matches_negative_or_leaks_options():
    items = [row("A", position_level="P5"), row("B")]
    items[1].position_level = "SECRET"
    items[1].filter_values = {"position_level": "SECRET"}
    filtered = filter_member_rows(items, parse_member_filters(payload(("position_level", "not_in", ["P6"]))), schema())
    assert [item.employee_no for item in filtered] == ["A"]
    options = member_filter_options(items, schema(), key="position_level")
    assert options["fields"][0]["options"] == [{"value": "P5", "label": "P5"}]


def test_people_require_search_and_use_ids_ratings_use_option_ids():
    item = row("E1", direct_supervisor="同名经理", **{"rating:grade": {"label": "优秀", "color": "blue"}})
    item.filter_values = {"direct_supervisor": {"value": "M1", "label": "同名经理"},
                          "rating:grade": {"value": "option-a", "label": "优秀", "color": "blue"}}
    fields = member_filter_options([item], schema())["fields"]
    assert all(not field["options"] for field in fields if field["kind"] == "person")
    assert member_filter_options([item], schema(), key="direct_supervisor", keyword="经理")["fields"][0]["options"] == [
        {"value": "M1", "label": "同名经理", "subLabel": "M1"}]
    assert member_filter_options([item], schema(), key="name", keyword="E1")["fields"][0]["options"][0]["value"] == "E1"
    assert member_filter_options([item], schema(), key="rating:grade")["fields"][0]["options"] == [
        {"value": "option-a", "label": "优秀", "color": "blue"}]
    assert filter_member_rows([item], parse_member_filters(payload(("rating:grade", "eq", ["option-a"]))), schema()) == [item]
    assert filter_member_rows([item], parse_member_filters(payload(("rating:grade", "eq", ["优秀"]))), schema()) == []


def test_department_descendants_use_path_boundary_and_options_ancestors():
    items = [row("A", department_path="集团/研发/平台"), row("B", department_path="集团/研发二部")]
    assert [item.employee_no for item in filter_member_rows(items, parse_member_filters(payload(
        ("department_path", "in", ["集团/研发"]))), schema())] == ["A"]
    options = member_filter_options(items, schema(), key="department_path")["fields"][0]["options"]
    assert {option["value"] for option in options} == {"集团", "集团/研发", "集团/研发/平台", "集团/研发二部"}


def test_project_ids_and_dynamic_stage_states():
    items = [row("A", project_name="项目一", **{"stage:review": "completed"}),
             row("B", project_name="同名项目", **{"stage:review": "overdue"})]
    items[1].project_id = 2
    assert [item.employee_no for item in filter_member_rows(items, parse_member_filters(payload(
        ("project_name", "eq", ["2"]), ("stage:review", "in", ["overdue", "pending"]))), schema())] == ["B"]
    assert {option["value"] for option in member_filter_options(items, schema(), key="project_name")["fields"][0]["options"]} == {"1", "2"}


def test_ambiguous_current_status_not_exposed_or_confused_with_snapshot():
    item = row("A")
    item.visible_profile_fields = ["employment_status"]
    item.employment_status = "在职"
    item.identity_status = {"live_employment_status": "离职"}
    assert "current_employment_status" not in {field["key"] for field in member_filter_options([item], schema())["fields"]}
    with pytest.raises(HTTPException):
        filter_member_rows([item], parse_member_filters(payload(("current_employment_status", "eq", ["离职"]))), schema())
    assert item.employment_status == "在职"


@pytest.mark.asyncio
async def test_real_member_rows_keep_snapshot_supervisor_ids_and_effective_rating_ids(management_member_data, monkeypatch):
    data = management_member_data
    data.project.name = "真实项目"
    data.members[0].direct_supervisor_employee_no = "M1"
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"activity_manager": ["direct_supervisor"], "hrbp": []}))
    monkeypatch.setattr(routes, "_snapshot_supervisor_names", AsyncMock(return_value={(7, "M1"): "冻结经理"}))
    monkeypatch.setattr(routes, "_matrix_node_schema", AsyncMock(return_value=[{"id": "final", "fields": [{
        "id": "grade", "type": "rating", "label": "最终评级", "options": [{"id": "grade-a", "label": "优秀", "color": "blue"}]
    }]}]))
    monkeypatch.setattr(routes, "_effective_project_results", AsyncMock(return_value={(7, "E1"): {"answers": {"grade": "grade-a"}}}))
    items, _columns = await routes._project_member_rows(data.project, None, None, None, None, legacy_context(), data.db)
    assert items[0].filter_values["direct_supervisor"] == {"value": "M1", "label": "冻结经理"}
    assert items[0].filter_values["rating:grade"] == {"value": "grade-a", "label": "优秀", "color": "blue"}
    assert "filter_values" not in items[0].model_dump()
    assert filter_member_rows(items, parse_member_filters(payload(("rating:grade", "eq", ["grade-a"]))), schema()) == [items[0]]


@pytest.mark.asyncio
@pytest.mark.parametrize("key,value,columns,task_nodes", [
    ("name", "E1", {"name"}, None),
    ("department", "org:集团/研发", {"department", "department_path"}, None),
    ("job_sequence_descendants", '["技术"]', {"job_family", "job_category", "job_sequence"}, None),
    ("direct_supervisor", "M1", {"direct_supervisor"}, None),
    ("stage:node-20", "completed", {"stage:node-20"}, [20]),
    ("rating:grade", "grade-a", {"rating:grade"}, []),
])
async def test_report_filter_projection_preserves_values_without_member_actions(management_member_data, monkeypatch, key, value, columns, task_nodes):
    from app.performance import member_reminders

    data = management_member_data
    data.members[0].organization_ref = "集团/研发"
    data.members[0].job_family, data.members[0].job_category = "技术", "研发"
    data.tasks[:] = [task for task in data.tasks if task.status == "completed"]
    data.members[0].direct_supervisor_employee_no = "M1"
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"activity_manager": ["department", "job_sequence", "direct_supervisor"]}))
    monkeypatch.setattr(routes, "_matrix_node_schema", AsyncMock(return_value=[{"id": "final", "fields": [{
        "id": "grade", "type": "rating", "label": "最终评级", "options": [{"id": "grade-a", "label": "优秀"}]
    }]}]))
    effective = AsyncMock(return_value={(7, "E1"): {"answers": {"grade": "grade-a"}}})
    monkeypatch.setattr(routes, "_effective_project_results", effective)
    for owner, method in [(routes, "_communication_progress_detail"), (routes, "_delegatable_stages"),
                          (routes, "_member_task_options"), (member_reminders, "preload_member_reminders"),
                          (member_reminders, "can_remind_member")]:
        monkeypatch.setattr(owner, method, AsyncMock(side_effect=AssertionError(method)))

    account = legacy_context()
    current_schema = await routes._project_member_column_schema(data.project, None, account, data.db)
    items, _ = await routes._project_member_rows(data.project, None, None, None, None, account, data.db, filter_keys={key})
    assert all(set(item.column_values) == columns for item in items)
    assert all(not isinstance(item, routes.ProjectMemberResponse) for item in items)
    member_query = next(query for query in data.db.queries if query.column_descriptions[0]["entity"] is PerformanceProjectMember)
    assert ("performance_project_members.shared_result_state" in str(member_query)) == (key == "rating:grade")
    assert [item.employee_no for item in filter_member_rows(items, parse_member_filters(payload((key, "in", [value]))), current_schema)] == ["E1"]
    task_queries = [query for query in data.db.queries if query.column_descriptions[0]["entity"] is PerformanceNodeTask]
    if task_nodes is None:
        assert task_queries == []
    else:
        assert len(task_queries) == 1
        assert task_queries[0].compile().params.get("node_snapshot_id_1", []) == task_nodes
    assert effective.await_count == int(key == "rating:grade")


@pytest.mark.asyncio
async def test_statistics_http_filter_respects_authorized_scope_and_returns_empty_result(management_member_data, monkeypatch):
    data = management_member_data
    data.members[0].position_level = data.members[1].position_level = "J6"
    data.members[0].organization_ref = "集团/研发"
    data.members[1].organization_ref = "集团/其他部门"
    monkeypatch.setattr(routes, "_report_project_scope", AsyncMock(return_value=(SimpleNamespace(id=7), [data.project], {1: {"E1"}})))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"hrbp": ["position_level"]}))
    rating = {"key": "a", "label": "A"}

    async def ratings(project, employees, db, **kwargs):
        return [rating], {employee: (0, 0, "", rating) for employee in employees}, []

    monkeypatch.setattr(routes, "_project_final_ratings", ratings)
    monkeypatch.setattr(routes, "_project_self_ratings", ratings)
    monkeypatch.setattr(routes, "_project_report_indicators", AsyncMock(return_value=[{"key": "rating:grade", "label": "评级"}]))
    member_page = AsyncMock(return_value=routes.ProjectMemberPage(items=[], total=0, page=1, page_size=50))
    monkeypatch.setattr(routes, "_report_member_page", member_page)
    monkeypatch.setattr(routes, "_communication_progress_detail", AsyncMock(side_effect=AssertionError("member list work")))
    original_execute = data.db.execute

    async def execute(query):
        result = await original_execute(query)
        if query.column_descriptions[0]["entity"] is PerformanceProjectMember and "employee_no_1" in query.compile().params:
            allowed = query.compile().params["employee_no_1"]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [row for row in result.scalars().all() if row.employee_no in allowed]))
        return result

    monkeypatch.setattr(data.db, "execute", execute)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: legacy_context()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        base = "/api/v1/performance/project-management"
        url = f"{base}/statistics"
        for condition, expected in [(None, 1), (("position_level", "in", ["J6"]), 1),
                                     (("position_level", "in", ["J7"]), 0), (("name", "in", ["E2"]), 0)]:
            params = {"cycle_id": 7, "dimension": "department"}
            if condition:
                params["filters"] = payload(condition)
            response = await client.get(url, params=params)
            assert response.status_code == 200, response.text
            assert response.json()["totalParticipants"] == expected
            assert response.json()["distribution"] == {"a": expected}
        invalid = await client.get(url, params={"cycle_id": 7, "filters": payload(("department", "in", ["org:集团/其他部门"]))})
        assert invalid.status_code == 422 and invalid.json()["detail"] == "INVALID_MEMBER_FILTER"

        matched = {"cycle_id": 7, "filters": payload(("position_level", "in", ["J6"]))}
        drilldown = await client.get(f"{url}/members", params={**matched, "rating_key": "a"})
        assert drilldown.status_code == 200, drilldown.text
        assert member_page.await_args.args[1:3] == ({1: {"E1"}}, {"E1"})
        for endpoint, extra in [("comparison", {"kind": "self-final"}), ("self-final-comparison", {})]:
            response = await client.get(f"{base}/{endpoint}", params={**matched, **extra})
            assert response.status_code == 200, response.text
            assert response.json()["total"] == 1
            response = await client.get(f"{base}/{endpoint}", params={**matched, **extra, "filters": payload(("name", "in", ["E2"]))})
            assert response.status_code == 200, response.text
            assert response.json()["total"] == 0


@pytest.fixture
def api(scope_db, monkeypatch):
    db = scope_db
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=schema()))
    monkeypatch.setattr(routes, "hydrate_project_member_rows", AsyncMock())
    visits = []

    async def member_rows(project, scope, keyword, sort_by, sort_order, actor, session, readonly=False, *, filter_keys=None, employee_nos=None):
        visits.append((project.id, scope))
        statement = routes.select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == routes._latest_member_snapshot_statement(project.id))
        if scope is not None:
            statement = statement.where(PerformanceProjectMember.employee_no.in_(scope))
        if employee_nos is not None:
            statement = statement.where(PerformanceProjectMember.employee_no.in_(employee_nos))
        if keyword:
            statement = statement.where(PerformanceProjectMember.employee_no.contains(keyword))
        members = db.session.execute(statement).scalars().all()
        return [routes.ProjectMemberResponse(id=member.id, root_review_id=member.id, project_id=project.id,
            employee_no=member.employee_no, display_name=member.display_name, project_name=project.name,
            column_values={"name": member.display_name, "position_level": "P5" if project.id == 1 else "P6", "project_name": project.name})
            for member in members], []

    monkeypatch.setattr(routes, "_project_member_rows", member_rows)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: context()
    return SimpleNamespace(app=app, db=db, visits=visits)


@pytest.mark.asyncio
@pytest.mark.parametrize("sort_key,sort_order", [("name", "asc"), ("name", "desc"), ("position_level", "desc")])
async def test_api_filters_before_pagination_and_count(api, sort_key, sort_order):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        url = "/api/v1/performance/project-management/cycles/1/members"
        params = {"filters": payload(("position_level", "eq", ["P6"])), "page_size": 1,
                  "sort_by": sort_key, "sort_order": sort_order}
        first = await client.get(url, params=params)
        second = await client.get(url, params={**params, "page": 2})
    assert first.status_code == second.status_code == 200, first.text
    assert first.json()["total"] == second.json()["total"] == 1
    assert [item["employee_no"] for item in first.json()["items"]] == ["VISIBLE2"]
    assert second.json()["items"] == []
    assert "filter_values" not in first.json()["items"][0]
    assert {project_id for project_id, scope in api.visits} == {1, 2}
    assert all(scope in ({"VISIBLE1"}, {"VISIBLE2"}) for project_id, scope in api.visits)


@pytest.mark.asyncio
async def test_api_export_reuses_filters_and_export_permission(api, monkeypatch):
    original_scope = routes._project_data_scope

    async def limited_scope(actor, project, db, function):
        if function == "performance.frontend.export-members" and project.id == 2:
            raise HTTPException(403, "DENIED")
        return await original_scope(actor, project, db, function)

    monkeypatch.setattr(routes, "_project_data_scope", limited_scope)
    url = "/api/v1/performance/project-management/cycles/1/members/export"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        excluded = await client.get(url, params={"filters": payload(("position_level", "eq", ["P6"]))})
        allowed = await client.get(url, params={"filters": payload(("position_level", "eq", ["P5"]))})
        role = api.db.session.get(routes.PerformanceRole, 1)
        role.function_permission_keys = ["performance.frontend.data-view"]
        api.db.session.flush()
        denied = await client.get(url, params={"filters": payload()})
    assert excluded.status_code == allowed.status_code == 200
    assert excluded.json()["total"] == 0
    assert [item["employee_no"] for item in allowed.json()["items"]] == ["VISIBLE1"]
    assert denied.status_code == 403 and denied.json()["detail"] == "PERFORMANCE_MEMBER_EXPORT_FORBIDDEN"


@pytest.mark.asyncio
async def test_management_workbooks_share_scope_and_export_only_formal_visible_records(api):
    from openpyxl import load_workbook

    role = api.db.session.get(routes.PerformanceRole, 1)
    role.function_permission_keys = [*role.function_permission_keys, "performance.frontend.export-details"]
    for project in (1, 2):
        api.db.session.get(PerformanceProjectMemberSnapshot, project * 10).source_snapshot_id = 1
    event_table = Table(PerformanceAuditEvent.__tablename__, MetaData(), *[
        Column(column.name, JSON() if isinstance(column.type, JSONB) else column.type,
               primary_key=column.primary_key, nullable=True) for column in PerformanceAuditEvent.__table__.columns
    ])
    event_table.create(api.db.session.connection())
    form = [{"id": "rating", "type": "custom", "name": "价值贡献", "items": [
        {"id": "note", "kind": "fill", "label": "做得好的"},
        {"id": "hidden", "kind": "fill", "label": "待改进的", "settings": {"allowView": False}},
    ]}]
    for node_id, node_type, name, config in (
        (1, "evaluation", "自评", {"executor_role_code": "assessment.reviewee", "content": form}),
        (2, "evaluation", "上级评估", {"executor_role_code": "assessment.line_manager", "content": form, "include_final_result": True}),
        (3, "calibration", "绩效校准", {}),
    ):
        api.db.insert(PerformanceProjectNodeSnapshot, id=node_id, project_id=1, node_id=str(node_id), node_type=node_type,
                      node_order=node_id, name=name, config={"template": config})
    when = datetime(2026, 12, 6, 2, tzinfo=UTC)
    for task_id, node, kind, status, answers, submitted in (
        (12, 1, "evaluation", "pending", {}, None),
        (13, 2, "evaluation", "completed", {"note": "<p>原始上级评估</p>", "hidden": "不可见"}, when),
        (14, 3, "calibration", "completed", {"note": "校准结果"}, when),
    ):
        api.db.insert(PerformanceNodeTask, id=task_id, project_id=1, cycle_ref="C1", member_snapshot_id=10,
                      target_employee_no="VISIBLE1", node_snapshot_id=node, task_kind=kind, status=status,
                      answers=answers, draft_answers={"note": "不可导出的草稿"}, submitted_at=submitted,
                      handler_ref="ADMIN", phase_id="")
    for event_id, project_id, before, after in (
        (1, 1, {"answers": {"note": "原始上级评估", "hidden": "不可见"}}, {"answers": {"note": "校准结果", "hidden": "也不可见"}}),
        (2, 1, {"answers": {}}, {"answers": {"note": "无历史基线"}}),
        (3, 2, {"answers": {"note": "跨项目"}}, {"answers": {"note": "不能导出"}}),
        (4, 1, {"answers": {}, "source_task_id": 13}, {"shared_result_state": {"answers": {"note": "从空白新增"}}}),
        (5, 1, {"answers": {"hidden": "未导出的值"}}, {"answers": {"note": "沿用旧评语", "hidden": "未导出的值"}}),
    ):
        api.db.session.execute(event_table.insert().values(id=event_id, event_at=when, cycle_ref="C1", employee_no="VISIBLE1",
            actor_type="EMPLOYEE", actor_ref="ADMIN", subject_type="PERFORMANCE_NODE_TASK", subject_ref="14",
            event_type="CALIBRATION_ADJUSTED", before_state=before,
            after_state={"project_id": project_id, "node_id": "3", **after}))
    api.db.session.flush()

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        url = "/api/v1/performance/project-management/cycles/1/members/workbook"
        responses = {}
        for kind in ("members", "assessment", "changes"):
            response = await client.post(url, json={"kind": kind, "filters": payload(("position_level", "eq", ["P5"])),
                                                   "sort_by": "name", "sort_order": "desc", "column_keys": ["position_level"]} if kind == "members" else
                                                  {"kind": kind, "project_id": 1})
            assert response.status_code == 200, response.text[:500]
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["content-disposition"].endswith(".xlsx")
            responses[kind] = load_workbook(BytesIO(response.content))
        unsliced = await client.post(url, json={"kind": "members", "sort_by": "name", "sort_order": "desc", "column_keys": ["position_level"]})
        assert unsliced.status_code == 200
        assert [row[1] for row in list(load_workbook(BytesIO(unsliced.content)).active.values)[1:]] == ["VISIBLE2", "VISIBLE1"]
        role.function_permission_keys = ["performance.frontend.data-view", "performance.frontend.export-members"]
        api.db.session.flush()
        for kind in ("assessment", "changes"):
            assert (await client.post(url, json={"kind": kind})).status_code == 403
        assert (await client.post(url, json={"kind": "members", "project_id": 3})).status_code == 404

    members = list(responses["members"].active.values)
    assert members[0] == ("姓名", "工号", "邮箱", "飞书用户 ID", "User ID", "岗级", "当前雇佣状态")
    assert members[1:] == [("VISIBLE1", "VISIBLE1", None, None, None, "P5", None)]
    evaluation = responses["assessment"]
    assert evaluation.sheetnames == ["填写工作总结", "自评", "上级评估", "结果沟通"]
    assert [sheet.max_column for sheet in evaluation] == [27, 33, 33, 27]
    assert evaluation["自评"]["T3"].value == "待完成"
    assert evaluation["自评"]["AB3"].value is None
    assert evaluation["上级评估"]["AB3"].value == "原始上级评估"
    assert evaluation["上级评估"]["AC3"].value is None
    changes = responses["changes"]
    assert changes.sheetnames == ["绩效结果变更总览", "绩效结果变更明细"]
    overview, detail = changes.worksheets
    assert (overview.max_column, detail.max_column) == (55, 39)
    assert detail.max_row == 4
    assert (detail["X3"].value, detail["AB3"].value, detail["AC3"].value) == ("绩效校准", None, "从空白新增")
    assert (detail["X4"].value, detail["AB4"].value, detail["AC4"].value) == ("绩效校准", "原始上级评估", "校准结果")
    assert overview["AL3"].value == "原始上级评估"
    assert detail["AD4"].value is None


@pytest.mark.parametrize(("source_task_id", "old", "new", "expected"), [
    pytest.param(4, {"note": "旧值"}, {"note": "=1+1"}, ("旧值", "=1+1"), id="edit"),
    pytest.param(4, {}, {"note": "=1+1"}, (None, "=1+1"), id="add"),
    pytest.param(4, {"note": "旧值"}, {}, ("旧值", None), id="clear"),
    pytest.param(None, {}, {"note": "首次终评"}, None, id="first-submission"),
    pytest.param(4, None, {"note": "不推断"}, None, id="missing-before"),
    pytest.param(4, {"note": "不推断"}, None, None, id="missing-after"),
    pytest.param(4, {}, {"hidden": "不可导出"}, None, id="hidden"),
    pytest.param(4, {"note": "按期交付"}, {"note": "按期交付", "other": "主动协作"}, (None, "主动协作"), id="same-label-add"),
    pytest.param(4, {"note": "原文"}, {"note": "修订", "other": "主动协作"}, ("1. 原文\n2. （空白）", "1. 修订\n2. 主动协作"), id="same-label-multiple-changes"),
])
def test_workbook_records_manager_changes_without_overview_and_writes_text_not_formula(source_task_id, old, new, expected):
    from openpyxl import load_workbook
    from app.performance.member_export_data import _changes_rows
    from app.performance.member_export_workbook import build_member_export_workbook

    when = datetime(2026, 12, 6, 2, tzinfo=UTC)
    node = SimpleNamespace(id=1, node_type="evaluation", node_order=1, config={"template": {
        "include_final_result": True, "executor_role_code": "assessment.line_manager",
    }})
    task = SimpleNamespace(id=5, node_snapshot_id=1, status="completed", submitted_at=when, answers={}, handler_ref="ADMIN")
    event = SimpleNamespace(id=1, event_at=when, before_state={"answers": old, "source_task_id": source_task_id},
                            after_state={"shared_result_state": {"answers": new, "source_task_id": 5}},
                            actor_type="EMPLOYEE", actor_ref="ADMIN")
    fields = {1: {"做得好的": [{"id": field, "type": "rich_text"} for field in ("note", "other")]}}
    data = {"overview": [], "detail": []}
    _changes_rows(data, ["员工"] + [None] * 18, [node], [task], None,
                  {("PERFORMANCE_NODE_TASK", 5): [event]}, fields, {}, 1)
    overview, detail = load_workbook(BytesIO(build_member_export_workbook("changes", data))).worksheets
    assert overview.max_row == 2
    if expected is None:
        assert detail.max_row == 2
    else:
        assert detail.max_row == 3
        assert (detail["AB3"].value, detail["AC3"].value) == expected
        if expected[1] == "=1+1":
            assert detail["AC3"].data_type == "s"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["projects/1/members", "project-management/cycles/1/members"])
async def test_exact_employee_query_runs_before_count_page_and_export(scope_db, monkeypatch, path):
    from app.performance import member_reminders

    db = scope_db
    db.session.connection().connection.driver_connection.create_collation("C", lambda a, b: (a > b) - (a < b))
    db.insert(PerformanceProjectMember, id=19, snapshot_id=10, employee_no="VISIBLE10",
              display_name="A", organization_ref="集团/A", position_level="P6")
    column_schema_data = schema()
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=column_schema_data))
    monkeypatch.setattr(routes, "_project_member_column_schema", AsyncMock(return_value=column_schema_data))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"hrbp": ["position_level"]}))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="ADMIN")))
    monkeypatch.setattr(routes, "hydrate_project_member_rows", AsyncMock())
    monkeypatch.setattr(member_reminders, "preload_member_reminders", AsyncMock())
    monkeypatch.setattr(member_reminders, "can_remind_member", AsyncMock(return_value=False))
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: context()
    url = f"/api/v1/performance/{path}"
    params = {"employee_no": "VISIBLE1", "keyword": "VISIBLE1", "page_size": 1}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        fuzzy = await client.get(url, params={"keyword": "VISIBLE1", "page_size": 1})
        assert fuzzy.status_code == 200 and fuzzy.json()["total"] == 2
        assert fuzzy.json()["items"][0]["employee_no"] == "VISIBLE10"
        exact = await client.get(url, params=params)
        assert exact.status_code == 200, exact.text
        assert exact.json()["total"] == 1
        assert [row["employee_no"] for row in exact.json()["items"]] == ["VISIBLE1"]
        assert exact.json()["columns"] == fuzzy.json()["columns"]
        page_two = await client.get(url, params={**params, "page": 2})
        assert page_two.json()["total"] == 1 and page_two.json()["items"] == []
        for endpoint in (url, url + "/export"):
            for extra in ({"employee_no": "OUTSIDE1"}, {"employee_no": "visible1"}, {"keyword": "VISIBLE10"},
                          {"filters": payload(("position_level", "in", ["P6"]))}):
                empty = await client.get(endpoint, params={**params, **extra})
                assert empty.status_code == 200, empty.text
                assert empty.json()["total"] == 0 and empty.json()["items"] == []
            match = await client.get(endpoint, params={**params, "filters": payload(("position_level", "in", ["P5"]))})
            assert match.status_code == 200, match.text
            assert [row["employee_no"] for row in match.json()["items"]] == ["VISIBLE1"]
        for invalid in ("", "x" * 129):
            assert (await client.get(url, params={"employee_no": invalid})).status_code == 422
        role = db.session.get(routes.PerformanceRole, 1)
        role.function_permission_keys = ["performance.frontend.data-view"]
        db.session.flush()
        denied = await client.get(url + "/export", params=params)
        assert denied.status_code == 403 and denied.json()["detail"] == "PERFORMANCE_MEMBER_EXPORT_FORBIDDEN"


@pytest.mark.asyncio
async def test_api_options_use_full_authorized_cycle_and_reject_invalid_filters(api):
    url = "/api/v1/performance/project-management/cycles/1/members"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        options = await client.get(url + "/filter-options", params={"key": "position_level"})
        people = await client.get(url + "/filter-options", params={"key": "name"})
        search = await client.get(url + "/filter-options", params={"key": "name", "keyword": "VISIBLE"})
        invalid = [await client.get(url, params={"filters": raw}) for raw in ("{", payload(("secret", "not_in", ["x"])), payload(("hire_date", "eq", ["bad"])))]
        unknown = await client.get(url + "/filter-options", params={"key": "unknown"})
    assert options.status_code == people.status_code == search.status_code == 200
    assert {option["value"] for option in options.json()["fields"][0]["options"]} == {"P5", "P6"}
    assert people.json()["fields"][0]["options"] == []
    assert {option["value"] for option in search.json()["fields"][0]["options"]} == {"VISIBLE1", "VISIBLE2"}
    assert all(response.status_code == 422 and response.json()["detail"] == "INVALID_MEMBER_FILTER" for response in [*invalid, unknown])


@pytest.mark.asyncio
async def test_filter_fields_only_preserves_scope_and_skips_member_rows(api, monkeypatch):
    from app.performance.member_filters_service import MANAGEMENT_MEMBER_FIELDS, member_filter_fields

    load_rows = AsyncMock(side_effect=AssertionError("field definitions must not hydrate member rows"))
    monkeypatch.setattr(routes, "_authorized_member_rows", load_rows)
    url = "/api/v1/performance/project-management/cycles/{cycle_id}/members/filter-options"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        response = await client.get(url.format(cycle_id=1), params={"fields_only": "true"})
        denied = await client.get(url.format(cycle_id=999), params={"fields_only": "true"})
    assert response.status_code == 200, response.text
    assert response.json()["fields"] == member_filter_fields({**schema(), "_management_filter_fields": MANAGEMENT_MEMBER_FIELDS})
    assert denied.status_code == 404
    load_rows.assert_not_awaited()


def test_rating_candidates_use_full_local_configuration_even_when_no_member_has_option():
    rating = {"key": "rating:grade", "label": "绩效评级", "options": [
        {"id": "grade-b", "code": "B", "label": "良好", "description": "达到要求", "color": "#b"},
        {"id": "grade-a", "code": "A", "label": "优秀", "color": "#a"},
        {"id": "grade-c", "label": "一般"},
    ]}
    current_schema = schema()
    current_schema["_filter_fields"] = [rating_filter_field(rating)]
    options = member_filter_options([], current_schema, key="rating:grade")["fields"][0]["options"]
    assert options == [
        {"value": "grade-b", "label": "B", "subLabel": "良好", "color": "#b"},
        {"value": "grade-a", "label": "A", "subLabel": "优秀", "color": "#a"},
        {"value": "grade-c", "label": "一般"},
    ]
    item = row("A", **{"rating:grade": {"value": "grade-a", "label": "A"}})
    assert member_filter_options([item], current_schema, key="rating:grade")["fields"][0]["options"] == options


@pytest.mark.parametrize("option, expected", [
    ({"id": "g", "code": "3星", "label": "符合预期", "description": "详细绩效说明"}, {"value": "g", "label": "3星", "subLabel": "符合预期"}),
    ({"id": "g", "code": "3星", "label": "其他标签", "name": "符合预期", "description": "详细绩效说明"}, {"value": "g", "label": "3星", "subLabel": "符合预期"}),
    ({"id": "g", "label": "3星", "name": "符合预期", "description": "详细绩效说明"}, {"value": "g", "label": "3星", "subLabel": "符合预期"}),
    ({"id": "g", "label": "3星", "description": "详细绩效说明"}, {"value": "g", "label": "3星"}),
])
def test_rating_candidate_suffix_is_grade_name_not_description(option, expected):
    current = rating_filter_field({"key": "rating:grade", "label": "绩效评级", "options": [option]})
    current_schema = schema()
    current_schema["_filter_fields"] = [current]
    assert member_filter_options([], current_schema, key="rating:grade")["fields"][0]["options"] == [expected]
    history = {**current, "key": "history_rating:2:grade", "group": ["历史周期绩效结果", "上年度"]}
    assert member_filter_options([], {"columns": [], "_filter_fields": [history]})["fields"][0]["options"] == [expected]


def test_historical_rating_filter_metadata_keeps_its_own_configuration():
    from app.performance.member_filters_service import member_filter_fields
    current = {"columns": [], "_filter_fields": [{
        "key": "history_rating:12:grade", "label": "历史评级", "kind": "select",
        "group": ["历史周期绩效结果", "Q4"], "operators": OPERATORS,
        "options": [{"value": "old-b", "label": "B", "color": "blue"}, {"value": "old-a", "label": "A"}],
    }]}
    fields = member_filter_options([], current)["fields"]
    assert {item["key"] for item in fields} == {"history_rating:12:grade", "is_manager"}
    field = next(item for item in fields if item["key"] == "history_rating:12:grade")
    assert field["key"] == "history_rating:12:grade"
    assert field["options"] == [{"value": "old-b", "label": "B", "color": "blue"}, {"value": "old-a", "label": "A"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("supplied_columns", [False, True])
async def test_rating_configuration_survives_real_project_column_schema(management_member_data, monkeypatch, supplied_columns):
    data = management_member_data
    configured = [{"id": "unused-z", "code": "Z", "label": "尚无人取得", "color": "#z"},
                  {"id": "used-a", "code": "A", "label": "优秀", "color": "#a"}]
    monkeypatch.setattr(routes, "_matrix_node_schema", AsyncMock(return_value=[{"id": "final", "fields": [
        {"id": "grade", "type": "rating", "label": "评级", "options": configured}]}]))
    kwargs = {"rating_columns": [{"key": "rating:grade", "label": "评级"}]} if supplied_columns else {}
    result = await routes._project_member_column_schema(data.project, None, legacy_context(), data.db, **kwargs)
    field = member_filter_options([], result, key="rating:grade")["fields"][0]
    assert [option["value"] for option in field["options"]] == ["unused-z", "used-a"]
    assert field["options"][0] == {"value": "unused-z", "label": "Z", "subLabel": "尚无人取得", "color": "#z"}


@pytest.mark.asyncio
async def test_authorized_project_rating_configuration_merge_preserves_order_without_mutating_cache(monkeypatch):
    from copy import deepcopy
    schemas = []
    for ids in (["b", "a"], ["a", "c"]):
        value = schema()
        value["_filter_fields"] = [rating_filter_field({"key": "rating:grade", "label": "评级",
            "options": [{"id": option_id, "label": option_id.upper()} for option_id in ids]})]
        schemas.append(value)
    before = deepcopy(schemas)
    monkeypatch.setattr(routes, "_project_member_column_schema", AsyncMock(side_effect=schemas))
    merged = await routes._management_member_schema(context(), SimpleNamespace(), authorized=[
        (SimpleNamespace(id=1), {"A"}), (SimpleNamespace(id=2), {"B"})])
    options = member_filter_options([], merged, key="rating:grade")["fields"][0]["options"]
    assert [option["value"] for option in options] == ["b", "a", "c"]
    assert schemas == before


def test_v2_groups_sequence_tree_and_boundary_matching():
    items = [row("A", job_family="技术", job_category="研发", job_sequence="后端"),
             row("B", job_family="技术二", job_category="研发", job_sequence="后端"),
             row("HIDDEN")]
    items[-1].filter_values = {"job_sequence": "SECRET"}
    fields = member_filter_options(items, schema())["fields"]
    by_key = {field["key"]: field for field in fields}
    assert by_key["rating:grade"]["group"] == ["当前周期绩效结果"]
    assert by_key["stage:review"]["group"] == ["环节状态"]
    assert by_key["stage:review"]["label"] == "评估"
    assert all(isinstance(field["group"], list) for field in fields)
    tree = by_key["job_sequence_descendants"]
    assert tree["kind"] == by_key["job_sequence"]["kind"] == "sequence"
    assert tree["label"] == "序列（筛选结果含子序列）"
    assert by_key["job_sequence"]["label"] == "序列（筛选结果不含子序列）"
    assert tree["options"][0]["children"][0] == {
        "value": sequence_identity(["技术", "研发"]), "label": "研发"}
    for key, selected in [("job_sequence_descendants", ["技术"]), ("job_sequence", ["技术", "研发"])]:
        selected_rows = filter_member_rows(items, parse_member_filters(payload((key, "in", [sequence_identity(selected)]))), schema())
        assert [item.employee_no for item in selected_rows] == ["A"]
        excluded = filter_member_rows(items, parse_member_filters(payload((key, "not_in", [sequence_identity(selected)]))), schema())
        assert [item.employee_no for item in excluded] == ["B"]
    assert filter_member_rows(items, parse_member_filters(payload(("job_sequence", "in", [sequence_identity(["技术"])]))), schema()) == []


def test_v2_person_avatar_and_hrbp_follow_visible_values():
    current = schema()
    current["columns"].append({"key": "hrbp", "label": "HRBP"})
    visible = row("A", hrbp="冻结HRBP")
    visible.avatar_url = "/avatar/a.png"
    visible.filter_values = {"hrbp": [{"value": "H1", "label": "冻结HRBP", "avatarUrl": "/avatar/h.png"}]}
    hidden = row("B", hrbp="花名册专用")
    assert member_filter_options([visible], current, key="name", keyword="A")["fields"][0]["options"][0]["avatarUrl"] == "/avatar/a.png"
    options = member_filter_options([visible, hidden], current, key="hrbp", keyword="HRBP")["fields"][0]["options"]
    assert options == [{"value": "H1", "label": "冻结HRBP", "avatarUrl": "/avatar/h.png", "subLabel": "H1"}]
    assert filter_member_rows([visible, hidden], parse_member_filters(payload(("hrbp", "not_in", ["OTHER"]))), current) == [visible]


@pytest.mark.parametrize("node_type", ["project_start", "project_end", "evaluation", "reviewer_360_invite", "reviewer_360_confirm", "result_reconsideration", "result_view", "result_communication"])
def test_v2_stage_fixed_candidates_original_name_and_invalid_state(node_type):
    node = SimpleNamespace(node_id="original", name="自定义状态", node_type=node_type)
    field = stage_filter_field(node)
    current = {"columns": [{"key": field["key"], "label": "自定义状态状态"}], "_filter_fields": [field]}
    result = member_filter_options([], current)["fields"][0]
    assert result["label"] == "自定义状态" and result["group"] == ["环节状态"]
    states = {option["value"] for option in result["options"]}
    labels = {"pending": "待完成", "completed": "已完成", "overdue": "已逾期", "not_started": "未开始"}
    assert all(option["label"] == labels[option["value"]] for option in result["options"])
    assert states == ({"not_started", "completed"} if node_type.startswith("project_") else {"pending", "overdue", "completed"} if node_type == "result_reconsideration" else {"not_started", "pending", "overdue", "completed"})
    with pytest.raises(HTTPException) as error:
        filter_member_rows([], parse_member_filters(payload((field["key"], "in", ["invented"]))), current)
    assert error.value.detail == "INVALID_MEMBER_FILTER"


def test_v2_360_rejection_and_reconsideration_without_not_started():
    from app.performance.assessment_roles import ROLE_REVIEWER_360
    node = SimpleNamespace(id=1, node_id="feedback", name="反馈", node_type="evaluation",
                           config={"template": {"executor_role_code": ROLE_REVIEWER_360}})
    field = stage_filter_field(node)
    assert {option["value"] for option in field["options"]} == {"not_started", "pending", "overdue", "completed", "rejected"}
    task = SimpleNamespace(node_snapshot_id=1, status="rejected", revoked_at=None)
    assert routes._member_stage_values([task], [node], SimpleNamespace()) == {"stage:feedback": "rejected"}
    appeal = SimpleNamespace(id=2, node_id="appeal", name="复议", node_type="result_reconsideration", config={})
    assert "not_started" not in {option["value"] for option in stage_filter_field(appeal)["options"]}
    assert routes._member_stage_values([], [appeal], SimpleNamespace()) == {}


@pytest.fixture
def preset_api(api):
    from app.performance.member_filter_presets_model import PerformanceMemberFilterPreset
    PerformanceMemberFilterPreset.__table__.create(api.db.session.get_bind())
    api.db.get_bind = api.db.session.get_bind
    api.db.commit = AsyncMock(side_effect=api.db.session.commit)
    return api


@pytest.mark.asyncio
async def test_v2_presets_create_list_duplicate_delete_and_role_actor_cycle_isolation(preset_api):
    from dataclasses import replace
    api = preset_api
    url = "/api/v1/performance/project-management/cycles/1/members/filter-presets"
    original_rows = routes._cycle_member_rows
    async def rows(*args, **kwargs):
        kwargs.pop("page", None)
        kwargs.pop("page_size", None)
        return await original_rows(*args, **kwargs)
    from unittest.mock import patch
    with patch.object(routes, "_cycle_member_rows", rows):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
            body = {"name": "已保存", "filters": json.loads(payload(("position_level", "in", ["P5"])))}
            created = await client.post(url, json=body)
            assert created.status_code == 200, created.text
            saved = created.json()
            assert isinstance(saved["id"], int) and saved["filters"] == body["filters"]
            assert (await client.get(url)).json() == {"items": [saved]}
            duplicate = await client.post(url, json=body)
            assert duplicate.status_code == 409 and duplicate.json()["detail"] == "MEMBER_FILTER_NAME_EXISTS"
            api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context("project_admin")
            assert (await client.get(url)).json() == {"items": []}
            assert (await client.delete(f"{url}/{saved['id']}")).status_code == 404
            api.db.insert(routes.PerformanceAuthorizationSnapshotPerson, id=99, snapshot_id=1, employee_no="OTHER", display_name="管理人")
            from app.performance.models import PerformanceHrbpPermission
            api.db.insert(PerformanceHrbpPermission, id=99, cycle_ref="C1", hrbp_employee_no="OTHER", scope=["集团/A"], invisible_people=["HIDDEN"])
            api.db.session.commit()
            api.app.dependency_overrides[routes.get_performance_access_context] = lambda: replace(context(), effective_employee_no="OTHER")
            assert (await client.get(url)).json() == {"items": []}
            assert (await client.delete(f"{url}/{saved['id']}")).status_code == 404
            api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context()
            assert (await client.get(url.replace("cycles/1", "cycles/2"))).status_code == 404
            removed = await client.delete(f"{url}/{saved['id']}")
            assert removed.status_code == 200, removed.text
            assert (await client.get(url)).json() == {"items": []}
            assert (await client.delete(f"{url}/{saved['id']}")).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    {"name": "", "filters": json.loads(payload(("position_level", "in", ["P5"])))},
    {"name": " " * 5, "filters": json.loads(payload())},
    {"name": "x" * 501, "filters": json.loads(payload())},
    {"name": "条件", "filters": json.loads(payload())},
    {"name": "条件", "filters": json.loads(payload(("secret", "in", ["x"])))},
    {"name": "条件", "filters": {"logic": "xor", "conditions": []}},
])
async def test_v2_preset_rejects_invalid_name_empty_filters_and_hidden_fields(preset_api, body, monkeypatch):
    api = preset_api
    original_rows = routes._cycle_member_rows
    async def rows(*args, **kwargs):
        kwargs.pop("page", None)
        kwargs.pop("page_size", None)
        return await original_rows(*args, **kwargs)
    monkeypatch.setattr(routes, "_cycle_member_rows", rows)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        response = await client.post("/api/v1/performance/project-management/cycles/1/members/filter-presets", json=body)
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.mark.asyncio
@pytest.mark.parametrize("dates", ["earlier", "same", "later", "current_missing"])
async def test_v2_history_reauthorizes_each_cycle_member_and_filters_before_pagination(api, monkeypatch, dates):
    from datetime import UTC, datetime
    from app.performance.models import PerformanceCycle, PerformanceHrbpPermission
    db = api.db
    cycle = db.session.get(PerformanceCycle, 2)
    cycle.start_at = datetime({"earlier": 2025, "same": 2026, "later": 2027, "current_missing": 2027}[dates], 1, 1, tzinfo=UTC)
    if dates == "current_missing":
        db.session.get(PerformanceCycle, 1).start_at = None
    original_schema = routes._management_member_schema
    async def configured_schema(*args, **kwargs):
        result = {**await original_schema(*args, **kwargs)}
        authorized = kwargs.get("authorized", [])
        historical = any(project.id == 3 for project, _scope in authorized)
        result["_filter_fields"] = [rating_filter_field({"key": "rating:grade", "label": "评级", "options": [
            {"id": "historic-local-b" if historical else "current-local-b", "code": "B", "label": "良好"},
            {"id": "historic-local-a" if historical else "current-local-a", "label": "历史优秀" if historical else "当前优秀"},
        ]})]
        return result
    monkeypatch.setattr(routes, "_management_member_schema", configured_schema)
    db.insert(PerformanceProjectMember, id=301, snapshot_id=30, employee_no="VISIBLE1", display_name="VISIBLE1", organization_ref="集团/A")
    db.insert(PerformanceProjectMember, id=302, snapshot_id=30, employee_no="VISIBLE2", display_name="VISIBLE2", organization_ref="集团/B")
    db.session.commit()
    original = routes._project_member_rows
    async def rows(project, *args, **kwargs):
        items, columns = await original(project, *args, **kwargs)
        if project.id == 3:
            for item in items:
                item.column_values["rating:grade"] = {"label": "历史优秀"}
                item.filter_values["rating:grade"] = {"value": "historic-local-a", "label": "历史优秀"}
        return items, columns
    monkeypatch.setattr(routes, "_project_member_rows", rows)
    url = "/api/v1/performance/project-management/cycles/1/members"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        denied = await client.get(url + "/filter-options")
        assert denied.status_code == 200, denied.text
        assert not any(field["key"].startswith("history_rating:") for field in denied.json()["fields"])
        db.insert(PerformanceHrbpPermission, id=99, cycle_ref="C2", hrbp_employee_no="ADMIN", scope=["集团/A"], invisible_people=[])
        db.session.commit()
        allowed = await client.get(url + "/filter-options", params={"key": "history_rating:2:grade"})
        assert allowed.status_code == 200, allowed.text
        assert allowed.json()["fields"][0]["group"] == ["历史周期绩效结果", "其他周期"]
        assert allowed.json()["fields"][0]["options"] == [
            {"value": "historic-local-b", "label": "B", "subLabel": "良好"},
            {"value": "historic-local-a", "label": "历史优秀"}]
        all_options = await client.get(url + "/filter-options")
        assert not any(field["key"].startswith("history_rating:1:") for field in all_options.json()["fields"])
        current_options = next(field for field in all_options.json()["fields"] if field["key"] == "rating:grade")["options"]
        assert [option["value"] for option in current_options] == ["current-local-b", "current-local-a"]
        positive = await client.get(url, params={"filters": payload(("history_rating:2:grade", "in", ["historic-local-a"])), "page_size": 1})
        negative = await client.get(url, params={"filters": payload(("history_rating:2:grade", "not_in", ["other"]))})
        assert positive.status_code == negative.status_code == 200
        assert positive.json()["total"] == 1
        assert [item["employee_no"] for item in positive.json()["items"]] == ["VISIBLE1"]
        assert [item["employee_no"] for item in negative.json()["items"]] == ["VISIBLE1"]
        assert "history_rating:2:grade" not in positive.json()["items"][0]["column_values"]
        role = db.session.get(routes.PerformanceRole, 1)
        role.function_permission_keys = []
        db.session.commit()
        assert (await client.get(url + "/filter-options", params={"key": "history_rating:2:grade"})).status_code == 403
    assert db.session.get(PerformanceProjectMember, 301).organization_ref == "集团/A"


@pytest.mark.asyncio
@pytest.mark.parametrize("blocked", ["closed", "no_rating", "different_actor"])
async def test_history_fields_never_bypass_project_configuration_or_actor_boundary(api, monkeypatch, blocked):
    from app.performance.models import PerformanceHrbpPermission
    db = api.db
    db.insert(PerformanceHrbpPermission, id=99, cycle_ref="C2", hrbp_employee_no="ADMIN", scope=["集团/A"], invisible_people=[])
    if blocked == "closed":
        db.session.get(routes.PerformanceProject, 3).status = "CLOSED"
    db.session.commit()
    if blocked != "no_rating":
        configured = schema()
        configured["_filter_fields"] = [rating_filter_field({"key": "rating:grade", "label": "评级", "options": [{"id": "local-a", "label": "A"}]})]
        monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=configured))
    else:
        configured = schema()
        configured["columns"] = [column for column in configured["columns"] if not column["key"].startswith("rating:")]
        monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=configured))
    if blocked == "different_actor":
        from app.performance.auth_context import TrustedPerformanceActor
        original = routes.resolve_trusted_performance_actor
        async def actor(db, ctx, **kwargs):
            if kwargs.get("cycle_ref") == "C2":
                return TrustedPerformanceActor("EMPLOYEE", "OTHER")
            return await original(db, ctx, **kwargs)
        monkeypatch.setattr(routes, "resolve_trusted_performance_actor", actor)
    url = "/api/v1/performance/project-management/cycles/1/members"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        options = await client.get(url + "/filter-options")
        assert options.status_code == 200, options.text
        assert not any(field["key"].startswith("history_rating:") for field in options.json()["fields"])
        requested = await client.get(url + "/filter-options", params={"key": "history_rating:2:grade"})
        assert requested.status_code == 422 and requested.json()["detail"] == "INVALID_MEMBER_FILTER"
        filtered = await client.get(url, params={"filters": payload(("history_rating:2:grade", "not_in", ["local-a"]))})
        assert filtered.status_code == 422 and filtered.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.mark.asyncio
async def test_v2_hrbp_legacy_display_respects_field_permission_without_feeding_filters(management_member_data, scope_db, monkeypatch):
    data = management_member_data
    data.members[0].hrbp_employee_no = "FROZEN-HR"
    from app.performance.subject_visibility_service import normalize_subject_visibility_rules, DEFAULT_SUBJECT_VISIBILITY_RULES, load_subject_visibility_rules
    from app.performance.models import PerformanceSubjectVisibilitySetting
    from sqlalchemy import Column, JSON, MetaData, Table
    table = Table(PerformanceSubjectVisibilitySetting.__tablename__, MetaData(), *[
        Column(column.name, JSON() if column.name == "rules" else column.type, primary_key=column.primary_key, nullable=True)
        for column in PerformanceSubjectVisibilitySetting.__table__.columns])
    table.create(scope_db.session.get_bind())
    scope_db.session.execute(table.insert().values(id=1, rules={"activity_manager": ["hrbp"], "hrbp": []}))
    scope_db.session.commit()
    original_get = data.db.get
    async def get(model, key):
        return await scope_db.get(model, key) if model is PerformanceSubjectVisibilitySetting else await original_get(model, key)
    monkeypatch.setattr(data.db, "get", get)
    monkeypatch.setattr(routes, "load_subject_visibility_rules", load_subject_visibility_rules)
    assert all("hrbp" not in fields for fields in DEFAULT_SUBJECT_VISIBILITY_RULES.values())
    assert normalize_subject_visibility_rules({"activity_manager": ["hrbp"]})["activity_manager"] == ["hrbp"]
    people = AsyncMock(return_value={"FROZEN-HR": SimpleNamespace(display_name="冻结HR")})
    monkeypatch.setattr(routes, "_delegation_snapshot_people", people)
    items, _ = await routes._project_member_rows(data.project, None, None, None, None, legacy_context(), data.db)
    assert "hrbp" not in items[0].filter_values
    assert items[0].column_values["hrbp"] == "冻结HR"
    monkeypatch.setattr(routes, "hydrate_project_member_rows", AsyncMock())
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: legacy_context()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        allowed_http = await client.get("/api/v1/performance/projects/1/members")
    assert allowed_http.status_code == 200, allowed_http.text
    assert allowed_http.json()["items"][0]["column_values"]["hrbp"] == "冻结HR"
    setting = scope_db.session.get(PerformanceSubjectVisibilitySetting, 1)
    setting.rules = {"activity_manager": [], "hrbp": []}
    scope_db.session.commit()
    items, _ = await routes._project_member_rows(data.project, None, None, None, None, legacy_context(), data.db)
    assert "hrbp" not in items[0].column_values and "hrbp" not in items[0].filter_values
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        denied_http = await client.get("/api/v1/performance/projects/1/members")
    assert denied_http.status_code == 200, denied_http.text
    assert "hrbp" not in denied_http.json()["items"][0]["column_values"]


def test_v2_filter_preset_migration_executes_upgrade_and_downgrade_on_sqlite(scope_db):
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect, text
    path = Path(__file__).parents[1] / "alembic" / "versions" / "0327_member_filter_presets.py"
    spec = importlib.util.spec_from_file_location("filter_preset_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    connection = scope_db.session.connection()
    with Operations.context(MigrationContext.configure(connection)):
        migration.upgrade()
        assert "performance_member_filter_presets" in inspect(connection).get_table_names()
        connection.execute(text("INSERT INTO performance_member_filter_presets (owner_type, owner_ref, cycle_id, management_role, name, filters) VALUES ('EMPLOYEE', 'ADMIN', 1, 'hrbp', '条件', '{}')"))
        assert connection.scalar(text("SELECT count(*) FROM performance_member_filter_presets")) == 1
        migration.downgrade()
        assert "performance_member_filter_presets" not in inspect(connection).get_table_names()
        assert connection.scalar(text("SELECT count(*) FROM performance_cycles")) == 2


@pytest.mark.asyncio
async def test_v2_saved_condition_is_revalidated_after_field_permission_revoked(preset_api, monkeypatch):
    api = preset_api
    original_rows = routes._cycle_member_rows
    async def rows(*args, **kwargs):
        kwargs.pop("page", None)
        kwargs.pop("page_size", None)
        return await original_rows(*args, **kwargs)
    monkeypatch.setattr(routes, "_cycle_member_rows", rows)
    url = "/api/v1/performance/project-management/cycles/1/members"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        created = await client.post(url + "/filter-presets", json={"name": "名" * 500, "filters": json.loads(payload(("position_level", "in", ["P5"])))})
        assert created.status_code == 200, created.text
        limited = schema()
        limited["columns"] = [column for column in limited["columns"] if column["key"] != "position_level"]
        monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=limited))
        saved = (await client.get(url + "/filter-presets")).json()["items"][0]
        response = await client.get(url, params={"filters": json.dumps(saved["filters"])})
        assert response.status_code == 422 and response.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.mark.asyncio
async def test_search_cycle_member_people_filters_and_maps(preset_api, monkeypatch):
    from app.performance.project_service import PerformanceProjectService

    api = preset_api
    url = "/api/v1/performance/project-management/cycles/1/members/search-people"
    api.db.session.connection().connection.driver_connection.create_collation('C', lambda a, b: (a > b) - (a < b))
    for i in range(65):
        api.db.insert(PerformanceProjectMember, id=1000+i, snapshot_id=10, employee_no=f'sam_{i:02}',
                      display_name='员工', organization_ref='集团/A/美术组')
    rules = {'hrbp': ['department']}
    monkeypatch.setattr(routes, 'load_subject_visibility_rules', AsyncMock(return_value=rules))
    monkeypatch.setattr(routes, 'hydrate_avatar_rows', AsyncMock())
    monkeypatch.setattr(routes, '_cycle_member_rows', AsyncMock(side_effect=AssertionError('不得构造成员业务行')))
    monkeypatch.setattr(PerformanceProjectService, '_cycle_snapshot_people', AsyncMock(side_effect=AssertionError('不得搜索完整周期快照')))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url='http://test') as client:
        result = await client.post(url, json={'keyword': 'SAM_64'})
        assert result.status_code == 200, result.text
        assert result.json() == [{'value': 'sam_64', 'label': '员工', 'sub_label': '集团/A/美术组', 'department': '集团/A/美术组', 'display_name': '员工'}]
        all_result = await client.post(url, json={'keyword': '美术组'})
        assert [item['value'] for item in all_result.json()] == [f'sam_{i:02}' for i in range(50)]
        for keyword in ('%', 'OUTSIDE', 'HIDDEN', 'OLD', 'VISIBLE3'):
            assert (await client.post(url, json={'keyword': keyword})).json() == []
        rules['hrbp'] = []
        assert (await client.post(url, json={'keyword': '美术组'})).json() == []
        assert (await client.post(url, json={'keyword': 'SAM_64'})).json()[0]['department'] is None


@pytest.mark.parametrize("op,expected", [("eq", ["LIVE"]), ("ne", ["LEFT"])])
def test_current_employment_status_requires_independent_known_live_value(op, expected):
    from app.performance.member_filters_service import CURRENT_EMPLOYMENT_FIELD
    current_schema = schema()
    current_schema["_filter_fields"] = [CURRENT_EMPLOYMENT_FIELD]
    items = [row("LIVE"), row("LEFT"), row("UNKNOWN"), row("MISSING"), row("FROZEN")]
    for item, value in zip(items, ["在职", "离职", "UNKNOWN", None]):
        item.filter_values["current_employment_status"] = value
    items[-1].employment_status = "在职"
    result = filter_member_rows(items, parse_member_filters(payload(("current_employment_status", op, ["在职"]))), current_schema)
    assert [item.employee_no for item in result] == expected
    with pytest.raises(HTTPException):
        filter_member_rows(items, parse_member_filters(payload(("current_employment_status", op, ["在职"]))), schema())


@pytest.mark.parametrize("op,values", [("in", ["在职"]), ("not_in", ["离职"]), ("eq", ["UNKNOWN"])])
def test_current_employment_status_rejects_uncontracted_operator_and_value(op, values):
    from app.performance.member_filters_service import CURRENT_EMPLOYMENT_FIELD
    current_schema = schema()
    current_schema["_filter_fields"] = [CURRENT_EMPLOYMENT_FIELD]
    with pytest.raises(HTTPException) as error:
        filter_member_rows([], parse_member_filters(payload(("current_employment_status", op, values))), current_schema)
    assert error.value.status_code == 422


def test_overview_filter_fields_are_strict_allowlist_and_no_hidden_current_status():
    from app.performance.member_filters_service import CURRENT_EMPLOYMENT_FIELD, OVERVIEW_FILTER_KEYS
    current_schema = schema()
    current_schema.update(_overview_filters=True, _filter_fields=[CURRENT_EMPLOYMENT_FIELD])
    fields = member_filter_options([], current_schema)["fields"]
    assert {field["key"] for field in fields} <= OVERVIEW_FILTER_KEYS
    assert {field["key"] for field in fields} == {"department_path", "is_manager", "current_employment_status"}
    for key in ("name", "position_level", "rating:grade", "stage:review", "unknown"):
        with pytest.raises(HTTPException) as error:
            filter_member_rows([], parse_member_filters(payload((key, "in", ["x"]))), current_schema)
        assert error.value.status_code == 422
    current_schema["_filter_fields"] = []
    assert "current_employment_status" not in {field["key"] for field in member_filter_options([], current_schema)["fields"]}


@pytest.mark.asyncio
async def test_member_search_hidden_department_hits_do_not_consume_visible_limit(scope_db, monkeypatch):
    from app.performance.member_service import search_visible_members
    db = scope_db
    db.session.connection().connection.driver_connection.create_collation('C', lambda a, b: (a > b) - (a < b))
    for i in range(52):
        db.insert(PerformanceProjectMember, id=2000+i, snapshot_id=10, employee_no=f'T{i:02}',
                  display_name=f'A{i:02}', organization_ref='target-department')
    project = db.session.get(routes.PerformanceProject, 1)
    monkeypatch.setattr(routes, 'load_subject_visibility_rules', AsyncMock(return_value={'leader': ['department'], 'other': []}))
    monkeypatch.setattr(routes, 'resolve_trusted_performance_actor', AsyncMock(return_value=SimpleNamespace(actor_ref='ADMIN')))
    async def visibility(ctx, proj, member, scope, actor, session):
        return 'leader' if member.employee_no == 'T51' else 'other'
    monkeypatch.setattr(routes, '_member_visibility_role', visibility)
    result = await search_visible_members(db, context(None), [(project, None)], 'target-department')
    assert [(item.value, item.department) for item in result] == [('T51', 'target-department')]


@pytest.mark.asyncio
async def test_search_people_rejects_original_scope_denial(preset_api, monkeypatch):
    monkeypatch.setattr(routes, "_cycle_member_scope", AsyncMock(side_effect=HTTPException(403, "PROJECT_DATA_FORBIDDEN")))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=preset_api.app), base_url="http://test") as client:
        response = await client.post("/api/v1/performance/project-management/cycles/1/members/search-people", json={"keyword": ""})
    assert response.status_code == 403

@pytest.mark.asyncio
async def test_generic_filter_options_whitelist_and_presets_are_scoped(preset_api):
    api = preset_api
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
        full = await client.get("/api/v1/performance/project-management/filter-options", params={"cycle_id": 1})
        overview = await client.get("/api/v1/performance/project-management/filter-options", params={"cycle_id": 1, "overview": "true"})
        assert full.status_code == overview.status_code == 200, full.text + overview.text
        full_keys = {field["key"] for field in full.json()["fields"]}
        overview_keys = {field["key"] for field in overview.json()["fields"]}
        assert "position_level" in full_keys
        assert overview_keys <= {"department_path", "hrbp", "is_manager", "current_employment_status"}
        assert "position_level" not in overview_keys
        invalid = await client.post("/api/v1/performance/filter-presets", params={"cycle_id": 1, "source": "management"},
                                    json={"name": "越权", "filters": json.loads(payload(("unknown", "in", ["a"])))})
        assert invalid.status_code == 422
        created = await client.post("/api/v1/performance/filter-presets", params={"cycle_id": 1, "source": "management"},
                                    json={"name": "管理员条件", "filters": json.loads(payload(("position_level", "in", ["P5"])))})
        assert created.status_code == 200, created.text
        listed = await client.get("/api/v1/performance/filter-presets", params={"cycle_id": 1, "source": "management"})
        assert [item["name"] for item in listed.json()["items"]] == ["管理员条件"]
        deleted = await client.delete(f"/api/v1/performance/filter-presets/{created.json()['id']}",
                                      params={"cycle_id": 1, "source": "management"})
        assert deleted.status_code == 200


@pytest.fixture
def management_filter_api(scope_db, monkeypatch):
    from app.performance import member_reminders

    db = scope_db
    metadata = MetaData()
    for model in (PerformanceSubjectVisibilitySetting, PerformanceResultOpening, PerformanceAuditEvent):
        Table(model.__tablename__, metadata, *[
            Column(column.name, JSON() if isinstance(column.type, JSONB) else column.type,
                   primary_key=column.primary_key, nullable=True) for column in model.__table__.columns
        ])
    metadata.create_all(db.session.get_bind())
    PerformanceMemberFilterPreset.__table__.create(db.session.get_bind())
    table = metadata.tables[PerformanceSubjectVisibilitySetting.__tablename__]
    db.session.execute(table.insert().values(id=1, rules={
        "hrbp": ["department", "direct_supervisor", "position_level"],
        "activity_manager": [],
        "leader": ["hire_date"],
    }))
    db.session.commit()
    db.get_bind = db.session.get_bind
    db.commit = AsyncMock(side_effect=db.session.commit)
    db.session.connection().connection.driver_connection.create_collation("C", lambda a, b: (a > b) - (a < b))
    monkeypatch.setattr(routes, "hydrate_avatar_rows", AsyncMock())
    monkeypatch.setattr(routes, "hydrate_project_member_rows", AsyncMock())
    monkeypatch.setattr(member_reminders, "preload_member_reminders", AsyncMock())
    monkeypatch.setattr(member_reminders, "can_remind_member", AsyncMock(return_value=False))
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: context()
    return SimpleNamespace(app=app, db=db)


@pytest.mark.asyncio
@pytest.mark.parametrize("sort_key,expected", [("name", "VISIBLE2"), ("completion", "VISIBLE1")])
async def test_filtered_management_page_builds_display_rows_only_for_the_selected_page(management_filter_api, monkeypatch, sort_key, expected):
    api = management_filter_api
    rows = AsyncMock(wraps=routes._project_member_rows)
    monkeypatch.setattr(routes, "_project_member_rows", rows)

    async def progress(_db, _project, employees, **_kwargs):
        return {employee: {"completion": "1/1" if employee == "VISIBLE1" else "0/1"} for employee in employees}

    monkeypatch.setattr(routes, "_communication_progress_detail", progress)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        filters = payload(("name", "in", ["VISIBLE1", "VISIBLE2", "OUTSIDE1"]))
        response = await client.get("project-management/cycles/1/members", params={
            "filters": filters, "page_size": 1, "sort_by": sort_key, "sort_order": "desc",
        })
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2
    item, = response.json()["items"]
    assert item["employee_no"] == expected and item["can_view_detail"]
    assert item["completion"] == ("1/1" if expected == "VISIBLE1" else "0/1")
    projection_calls = [call for call in rows.await_args_list if "filter_keys" in call.kwargs]
    display_call, = [call for call in rows.await_args_list if "filter_keys" not in call.kwargs]
    assert len(projection_calls) == 2 and all(call.kwargs["filter_keys"] == {"name", sort_key} for call in projection_calls)
    assert display_call.kwargs["employee_nos"] == {expected}
    assert display_call.args[1] == {expected}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["team", "focus"])
async def test_result_view_history_menu_preset_and_matrix_recheck_same_scope(management_filter_api, monkeypatch, kind):
    api = management_filter_api
    db = api.db
    api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context(None)
    seed_matrix_ratings(db, 1, ("current", "当前绩效", ("A",)))
    seed_matrix_ratings(db, 3, ("grade", "历史绩效", ("B", "C")))
    db.session.commit()
    history_allowed = True

    async def result_scope(requested_kind, cycle_id, _context, _db):
        assert requested_kind == kind
        if cycle_id == 2 and not history_allowed:
            raise HTTPException(403, "RESULT_VIEW_FORBIDDEN")
        project_id = 1 if cycle_id == 1 else 3
        return SimpleNamespace(cycle=db.session.get(PerformanceCycle, cycle_id),
            projects=[db.session.get(routes.PerformanceProject, project_id)], scopes={project_id: {"VISIBLE1"}})

    async def rows(*args, **kwargs):
        if args[0][0][0].id == 3:
            return [row("VISIBLE1", **{"rating:grade": "B"})], [], 1
        return await load_current(*args, **kwargs)

    load_current = routes._authorized_member_rows
    rows_spy = AsyncMock(side_effect=rows)
    monkeypatch.setattr(routes, "_result_view_scope", result_scope)
    monkeypatch.setattr(routes, "_authorized_member_rows", rows_spy)
    history_key = "history_rating:2:grade"
    filters = payload((history_key, "in", ["B"]))
    params = {"cycle_id": 1}
    options = f"result-views/{kind}/filter-options"
    preset_scope = {**params, "source": "result", "result_kind": kind}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        metadata = await client.get(options, params={**params, "fields_only": True})
        assert metadata.status_code == 200, metadata.text
        history = next(field for field in metadata.json()["fields"] if field["key"] == history_key)
        candidates = await client.get(options, params={**params, "key": history_key})
        assert candidates.status_code == 200 and candidates.json() == {"fields": [history]}
        assert [option["value"] for option in history["options"]] == ["B", "C"]
        rows_spy.assert_not_awaited()
        overview = await client.get(options, params={**params, "overview": True, "fields_only": True})
        assert overview.status_code == 200 and all(not field["key"].startswith("history_rating:") for field in overview.json()["fields"])
        preset = await client.post("filter-presets", params=preset_scope, json={"name": "历史绩效", "filters": json.loads(filters)})
        assert preset.status_code == 200, preset.text
        assert (await client.get("filter-presets", params=preset_scope)).json() == {"items": [preset.json()]}
        matrix_url = f"result-views/{kind}/matrix"
        matrix = await client.get(matrix_url, params={**params, "filters": filters})
        assert matrix.status_code == 200 and matrix.json()["total"] == 1, matrix.text
        history_allowed = False
        denied = await client.get(options, params={**params, "key": history_key})
        assert denied.status_code == 422 and denied.json()["detail"] == "INVALID_MEMBER_FILTER"
        assert (await client.get("filter-presets", params=preset_scope)).json() == {"items": []}
        denied = await client.get(matrix_url, params={**params, "filters": payload((history_key, "not_in", ["C"]))})
        assert denied.status_code == 422 and denied.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["project-management/filter-options", "project-management/cycles/1/members/filter-options"])
async def test_management_supervisor_options_use_role_and_exact_selected_ids(management_filter_api, path):
    api = management_filter_api
    db = api.db
    for member_id, supervisor_id in ((10, "M1"), (20, "M10"), (11, "M11")):
        db.session.get(PerformanceProjectMember, member_id).direct_supervisor_employee_no = supervisor_id
    for snapshot_id in (10, 20):
        db.session.get(PerformanceProjectMemberSnapshot, snapshot_id).source_snapshot_id = 1
    for idx, supervisor_id in enumerate(("M1", "M10", "M11"), 2):
        db.insert(PerformanceAuthorizationSnapshotPerson, id=idx, snapshot_id=1,
                  employee_no=supervisor_id, display_name="同名上级" if idx < 4 else "范围外上级")
    db.session.commit()
    params = {"cycle_id": 1} if path == "project-management/filter-options" else {}
    select = {"key": "direct_supervisor", "selected_values": ["M1", "M10", "M11", "MISSING", "M1"]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        metadata = await client.get(path, params={**params, "fields_only": True})
        assert metadata.status_code == 200, metadata.text
        by_key = {field["key"]: field for field in metadata.json()["fields"]}
        assert by_key["direct_supervisor"]["resolve_selected"] is True
        assert "hire_date" not in by_key
        no_search = await client.get(path, params={**params, "key": "direct_supervisor"})
        assert no_search.status_code == 200 and no_search.json()["fields"][0]["options"] == []
        search = await client.get(path, params={**params, "key": "direct_supervisor", "keyword": "同名"})
        assert search.status_code == 200
        assert {option["value"] for option in search.json()["fields"][0]["options"]} == {"M1", "M10"}
        exact = await client.get(path, params={**params, **select})
        assert exact.status_code == 200, exact.text
        assert [(option["value"], option["label"]) for option in exact.json()["fields"][0]["options"]] == [
            ("M1", "同名上级"), ("M10", "同名上级"),
        ]
        single = await client.get(path, params={**params, **select, "selected_values": ["M1"]})
        assert single.status_code == 200
        assert [option["value"] for option in single.json()["fields"][0]["options"]] == ["M1"]
        for invalid in ({"key": "department"}, {"keyword": ""}, {"fields_only": True},
                        {"selected_values": [" "]}, {"selected_values": ["M" * 129]},
                        {"selected_values": ["M1"] * 51}):
            rejected = await client.get(path, params={**params, **select, **invalid})
            assert rejected.status_code == 422 and rejected.json()["detail"] == "INVALID_MEMBER_FILTER"
        if params:
            overview = await client.get(path, params={**params, **select, "overview": True})
            assert overview.status_code == 422 and overview.json()["detail"] == "INVALID_MEMBER_FILTER"
        api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context("project_admin")
        denied = await client.get(path, params={**params, **select})
        assert denied.status_code == 422 and denied.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["project-management/filter-options", "project-management/cycles/1/members/filter-options"])
async def test_management_name_options_resolve_only_exact_ids_in_member_scope(management_filter_api, path):
    api = management_filter_api
    for member_id in (10, 20):
        api.db.session.get(PerformanceProjectMember, member_id).display_name = "同名成员"
    api.db.session.commit()
    params = {"cycle_id": 1, "member_list": True} if path == "project-management/filter-options" else {}
    selection = {"key": "name", "selected_values": ["VISIBLE1", "VISIBLE", "OUTSIDE1", "HIDDEN", "GLOBAL_HIDDEN", "VISIBLE3"]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        metadata = await client.get(path, params={**params, "fields_only": True})
        assert metadata.status_code == 200, metadata.text
        person = next(field for field in metadata.json()["fields"] if field["key"] == "name")
        assert person["resolve_selected"] is True and person["options"] == []
        exact = await client.get(path, params={**params, **selection})
        assert exact.status_code == 200, exact.text
        assert [(option["value"], option["label"]) for option in exact.json()["fields"][0]["options"]] == [("VISIBLE1", "同名成员")]
        if params:
            selected_project = await client.get(path, params={**params, **selection, "project_id": 2})
            assert selected_project.status_code == 200, selected_project.text
            assert selected_project.json()["fields"][0]["options"] == []
            overview = await client.get(path, params={**params, **selection, "overview": True})
            assert overview.status_code == 422 and overview.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.fixture
def management_department_api(management_filter_api):
    api = management_filter_api
    db = api.db
    for member_id, leaf in ((10, "研发"), (20, "研发二部"), (11, "范围外"), (12, "隐藏部门")):
        member = db.session.get(PerformanceProjectMember, member_id)
        parent = "B" if member_id == 11 else "A"
        member.organization_ref = f"集团/{parent}/{leaf}"
        member.company_org, member.department_2, member.department_3 = "集团", parent, leaf
    for idx, (employee, branch, leaf) in enumerate([
        ("SUB", "研发", "一组"), ("OTHER", "市场", "研发"), ("UNIQUE", None, "财务"),
    ], 50):
        path = "/".join(part for part in ("集团", "A", branch, leaf) if part)
        db.insert(PerformanceProjectMember, id=idx, snapshot_id=10, employee_no=employee,
                  display_name=employee, organization_ref=path, company_org="集团", department_2="A",
                  department_3=branch or leaf, department_4=leaf if branch else None)
    db.session.commit()
    return api


@pytest.mark.asyncio
async def test_management_department_candidates_share_tree_but_match_distinct_path_semantics(management_department_api):
    api = management_department_api
    path = "集团/A/研发"

    def tree(nodes):
        return {node["value"]: tree(node.get("children", [])) for node in nodes}

    expected = {"集团": {"集团/A": {
        "集团/A/市场": {"集团/A/市场/研发": {}}, "集团/A/研发": {"集团/A/研发/一组": {}},
        "集团/A/研发二部": {}, "集团/A/财务": {},
    }}}

    def prefixed(nodes):
        return {f"org:{value}": prefixed(children) for value, children in nodes.items()}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        for key, expected_tree in (("department", prefixed(expected)), ("department_path", expected)):
            response = await client.get("project-management/filter-options", params={"cycle_id": 1, "key": key})
            assert response.status_code == 200, response.text
            field = response.json()["fields"][0]
            assert field["kind"] == "organization"
            assert field.get("value_format") == ("department_path" if key == "department" else None)
            assert tree(field["options"]) == expected_tree
        for raw, employees in (
            (payload(("department_path", "in", [path])), {"VISIBLE1", "SUB"}),
            (payload(("department", "in", [f"org:{path}"])), {"VISIBLE1"}),
            (payload(("department_path", "in", [path]), ("department", "in", [f"org:{path}"])), {"VISIBLE1"}),
            (payload(("department", "in", ["org:集团/A/市场/研发"])), {"OTHER"}),
            (payload(("department", "in", ["org:集团/A/隐藏部门", "org:集团/B/范围外"])), set()),
        ):
            for endpoint in ("project-management/cycles/1/members", "project-management/cycles/1/members/export"):
                matching = await client.get(endpoint, params={"filters": raw})
                assert matching.status_code == 200, matching.text
                assert matching.json()["total"] == len(employees)
                assert {item["employee_no"] for item in matching.json()["items"]} == employees
        raw = payload(("department", "not_in", [f"org:{path}"]))
        api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context("project_admin")
        hidden = await client.get("project-management/cycles/1/members", params={"filters": raw})
        assert hidden.status_code == 422 and hidden.json()["detail"] == "INVALID_MEMBER_FILTER"


@pytest.mark.asyncio
async def test_management_presets_and_configured_candidates_do_not_build_member_rows(management_department_api, monkeypatch):
    api = management_department_api
    params = {"cycle_id": 1, "source": "management"}
    monkeypatch.setattr(routes, "_authorized_member_rows", AsyncMock(side_effect=AssertionError("不应组装成员行")))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        assert (await client.get("filter-presets", params=params)).json() == {"items": []}
        assert (await client.get("filter-presets", params={**params, "project_id": 999})).status_code in {403, 404}
        body = {"name": "精确部门", "filters": json.loads(payload(("department", "in", ["org:集团/A/研发"])))}
        saved = await client.post("filter-presets", params=params, json=body)
        assert saved.status_code == 200, saved.text
        assert (await client.get("filter-presets", params=params)).json() == {"items": [saved.json()]}
        for key in ("is_manager", "current_employment_status", "calibration_result_changed", "name"):
            response = await client.get("project-management/filter-options", params={"cycle_id": 1, "key": key})
            assert response.status_code == 200, response.text
            field, = response.json()["fields"]
            assert field["key"] == key and bool(field["options"]) == (key != "name")
        api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context("project_admin")
        assert (await client.get("filter-presets", params=params)).json() == {"items": []}


@pytest.mark.asyncio
async def test_warm_member_candidates_match_existing_options_without_building_member_rows(management_department_api, monkeypatch):
    api = management_department_api
    visibility = api.db.session.get(PerformanceSubjectVisibilitySetting, 1)
    visibility.rules = {**visibility.rules, "hrbp": [*visibility.rules["hrbp"], "job_sequence"]}
    for member_id, label in ((10, "公开"), (20, "另一项目"), (11, "范围外"), (12, "隐藏"), (100, "旧快照")):
        member = api.db.session.get(PerformanceProjectMember, member_id)
        member.position_level, member.job_family, member.job_category = label, "技术", label
    api.db.session.commit()
    params = {"cycle_id": 1, "project_id": 1}
    url = "project-management/filter-options"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        existing = {}
        for key in ("department", "department_path", "position_level", "job_sequence", "job_sequence_descendants"):
            response = await client.get(url, params={**params, "key": key})
            assert response.status_code == 200, response.text
            existing[key] = response.json()["fields"][0]
        assert existing["position_level"]["options"] == [{"value": "公开", "label": "公开"}]
        assert existing["job_sequence"]["options"][0]["children"] == [{"value": '["技术","公开"]', "label": "公开"}]
        monkeypatch.setattr(routes, "_authorized_member_rows", AsyncMock(side_effect=AssertionError("候选不应读取完整成员行")))
        warm = {**params, "member_list": True, "warm_candidates": True}
        response = await client.get(url, params=warm)
        assert response.status_code == 200, response.text
        assert {field["key"]: field for field in response.json()["fields"]} == existing
        single = await client.get(url, params={**params, "member_list": True, "key": "position_level"})
        assert single.json()["fields"] == [existing["position_level"]]
        for invalid in ({"member_list": False}, {"overview": True}, {"fields_only": True}, {"keyword": "a"}, {"key": "name"}):
            assert (await client.get(url, params={**warm, **invalid})).status_code == 422
        assert (await client.get(url, params={**warm, "project_id": 999})).status_code in {403, 404}


@pytest.mark.asyncio
async def test_management_legacy_department_presets_convert_only_unique_visible_paths(management_department_api):
    api = management_department_api
    db = api.db
    originals = {1: "财务", 2: "研发", 3: "隐藏部门"}
    for preset_id, leaf in originals.items():
        db.session.add(PerformanceMemberFilterPreset(id=preset_id, owner_type="EMPLOYEE", owner_ref="ADMIN",
                       cycle_id=1, management_role="hrbp", name=leaf,
                       filters=json.loads(payload(("department", "in", [leaf])))))
    db.session.commit()
    params = {"cycle_id": 1, "source": "management"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        listed = await client.get("filter-presets", params=params)
        assert listed.status_code == 200, listed.text
        by_id = {item["id"]: item["filters"] for item in listed.json()["items"]}
        assert by_id == {idx: json.loads(payload(("department", "in", [name]))) for idx, name in
                         {1: "org:集团/A/财务", 2: "研发", 3: "隐藏部门"}.items()}
        for idx in originals:
            applied = await client.get("project-management/cycles/1/members", params={"filters": json.dumps(by_id[idx])})
            if idx == 1:
                assert applied.status_code == 200
                assert [item["employee_no"] for item in applied.json()["items"]] == ["UNIQUE"]
            else:
                assert applied.status_code == 422 and applied.json()["detail"] == "INVALID_MEMBER_FILTER"
    db.session.expire_all()
    assert {idx: db.session.get(PerformanceMemberFilterPreset, idx).filters["conditions"][0]["values"][0]
            for idx in originals} == originals


@pytest.mark.asyncio
async def test_management_previous_level_uses_strictly_previous_member_snapshots_without_results(management_filter_api):
    api = management_filter_api
    db = api.db
    previous_start = datetime(2025, 10, 1, tzinfo=UTC)
    db.session.get(PerformanceCycle, 2).start_at = previous_start
    for cycle_id, ref, start in (
        (3, "OLD", datetime(2025, 1, 1, tzinfo=UTC)), (4, "SAME", datetime(2026, 1, 1, tzinfo=UTC)),
        (5, "FUTURE", datetime(2027, 1, 1, tzinfo=UTC)), (6, "PREV", previous_start),
    ):
        db.insert(PerformanceCycle, id=cycle_id, cycle_ref=ref, name=ref, start_at=start)
    for project_id, ref in ((4, "OLD"), (5, "SAME"), (6, "FUTURE"), (7, "PREV"), (8, "PREV")):
        db.insert(routes.PerformanceProject, id=project_id, cycle_ref=ref, project_ref=f"P{project_id}", name=ref, status="STARTED")
    for snapshot_id, project_id, ref, version in (
        (40, 4, "OLD", 1), (50, 5, "SAME", 1), (60, 6, "FUTURE", 1),
        (70, 7, "PREV", 1), (71, 7, "PREV", 2), (80, 8, "PREV", 1),
    ):
        db.insert(PerformanceProjectMemberSnapshot, id=snapshot_id, project_id=project_id, cycle_ref=ref, snapshot_version=version)
    for snapshot_id, levels in (
        (10, {"MISSING": "P5", "EMPTY": "P5", "CONFLICT": "P5"}),
        (30, {"MISSING": "TIED_CYCLE"}), (40, {"MISSING": "OLDER_CYCLE"}),
        (50, {"VISIBLE1": "SAME_START"}), (60, {"VISIBLE2": "FUTURE"}),
        (70, {"VISIBLE1": "SUPERSEDED", "MISSING": "REMOVED"}),
        (71, {"VISIBLE1": "P6", "VISIBLE2": "P7", "EMPTY": "", "CONFLICT": "P8", "HIDDEN": "HIDDEN_LEVEL"}),
        (80, {"VISIBLE1": "P6", "CONFLICT": "P9", "OUTSIDE1": "OUTSIDE_LEVEL"}),
    ):
        for index, (employee, level) in enumerate(levels.items()):
            db.insert(PerformanceProjectMember, id=snapshot_id * 100 + index, snapshot_id=snapshot_id,
                      employee_no=employee, display_name=employee, position_level=level, organization_ref="集团/A")
    for opening_id, employee in enumerate(("VISIBLE1", "MISSING"), 1):
        db.session.execute(PerformanceResultOpening.__table__.insert().values(
            id=opening_id, project_id=7, cycle_ref="PREV", employee_no=employee, published_position_level="RESULT_ONLY",
            result_version={}, opened_at=previous_start, opened_by_type="EMPLOYEE", opened_by_ref="ADMIN",
        ))
    db.session.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        cycle_members = "project-management/cycles/1/members"
        members = await client.get(cycle_members)
        assert members.status_code == 200, members.text
        assert {item["employee_no"]: item["column_values"]["previous_position_level"] for item in members.json()["items"]} == {
            "VISIBLE1": "P6", "VISIBLE2": "P7", "MISSING": None, "EMPTY": None, "CONFLICT": None,
        }
        params = {"cycle_id": 1, "key": "previous_position_level", "member_list": True}
        for scope, expected in (({}, ["P6", "P7"]), ({"project_id": 2}, ["P7"])):
            options = await client.get("project-management/filter-options", params={**params, **scope})
            assert options.status_code == 200, options.text
            assert [option["value"] for option in options.json()["fields"][0]["options"]] == expected
        denied = await client.get("project-management/filter-options", params={**params, "project_id": 7})
        assert denied.status_code == 404
        for endpoint in (cycle_members, f"{cycle_members}/export", "projects/2/members", "projects/2/members/export"):
            for op, levels, expected in (
                ("in", ["P7"], ["VISIBLE2"]), ("not_in", ["P6"], ["VISIBLE2"]),
                ("in", ["HIDDEN_LEVEL", "OUTSIDE_LEVEL", "RESULT_ONLY"], []),
            ):
                response = await client.get(endpoint, params={"filters": payload(("previous_position_level", op, levels))})
                assert response.status_code == 200, response.text
                assert [item["employee_no"] for item in response.json()["items"]] == expected


async def reminder_matches(api, filters):
    actor = api.app.dependency_overrides[routes.get_performance_access_context]()
    projects = await routes._managed_completion_projects(1, actor, api.db)
    matches = await routes._filter_reminder_projects(1, projects, actor, api.db, filters)
    return sorted(no for _, scope in matches for no in scope)


@pytest.mark.asyncio
async def test_management_supervisor_filter_matches_members_reminder_and_batch(management_filter_api, monkeypatch):
    from app.integrations.feishu import notification_service
    from app.performance import batch_reminders as batch

    api = management_filter_api
    db = api.db
    db.session.get(PerformanceProjectMemberSnapshot, 10).source_snapshot_id = 1
    db.insert(PerformanceAuthorizationSnapshotPerson, id=2, snapshot_id=1, employee_no="TOP", display_name="上级")
    db.insert(PerformanceProjectNodeSnapshot, id=1, project_id=1, node_type="work_summary", config={})
    for i in range(1, 30):
        no = f"E{i:02}"
        leader = "TOP" if i <= 8 or i == 29 else "E01"
        db.insert(PerformanceAuthorizationSnapshotPerson, id=100+i, snapshot_id=1, employee_no=no,
                  display_name=no, direct_supervisor_employee_no=leader, employment_status="在职")
        db.insert(PerformanceProjectMember, id=100+i, snapshot_id=10, employee_no=no, display_name=no,
                  direct_supervisor_employee_no=leader, organization_ref="集团/B" if i == 29 else "集团/A")
        db.insert(PerformanceNodeTask, id=i, project_id=1, cycle_ref="C1", member_snapshot_id=10,
                  node_snapshot_id=1, target_employee_no=no, handler_ref=no, task_kind="work_summary", status="pending")
    db.session.commit()
    monkeypatch.setattr(notification_service, "_global_delivery_mode", AsyncMock(return_value="blocked"))
    monkeypatch.setattr(routes, "hydrate_task_people_rows", AsyncMock())
    monkeypatch.setattr(routes, "hydrate_avatar_bindings", AsyncMock())
    monkeypatch.setattr(batch, "load_owner", AsyncMock(return_value=context()))
    rows = AsyncMock(wraps=routes._project_member_rows)
    monkeypatch.setattr(routes, "_project_member_rows", rows)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/project-management/") as client:
        for key, count in (("supervisors", 28), ("direct_supervisor", 8)):
            filters = payload((key, "in", ["TOP"]))
            options = await client.get("filter-options", params={"cycle_id": 1, "key": key, "keyword": "上级"})
            assert [o["value"] for o in options.json()["fields"][0]["options"]] == ["TOP"]
            members = await client.get("cycles/1/members", params={"filters": filters})
            expected = {f"E{i:02}" for i in range(1, count + 1)}
            assert {row["employee_no"] for row in members.json()["items"]} == expected
            rows.reset_mock()
            params = {"cycle_id": 1, "node_key": "work-summary", "filters": filters}
            listing = await client.get("reminder-people", params=params)
            assert listing.status_code == 200, listing.text
            assert listing.json()["total"] == listing.json()["selectable_count"] == count
            assert {row["employee_no"] for row in listing.json()["items"]} == expected
            assert rows.await_count and all(call.kwargs["filter_keys"] == {key} for call in rows.await_args_list)
            selection = {"filters": filters, "is_select_all": True, "selected_task_ids": [], "deselected_task_ids": [1]}
            job = SimpleNamespace(payload={"owner": {}, "projects": [{"project_id": 1, "snapshot_id": 10, "employee_nos": None}],
                "request": {"cycle_id": 1, "node_key": "work-summary", "selection": selection}})
            _, eligible = await batch.eligible_rows(job, db)
            assert {row["task_id"] for row in eligible} == set(range(2, count + 1))
            selection.update(is_select_all=False, selected_task_ids=[2, 28, 29], deselected_task_ids=[])
            _, eligible = await batch.eligible_rows(job, db)
            assert {row["task_id"] for row in eligible} == {2, 28} & set(range(1, count + 1))
        db.session.get(routes.PerformanceRole, 1).function_permission_keys = ["performance.frontend.progress"]
        db.session.commit()
        assert (await client.get("reminder-people", params=params)).status_code == 403
        with pytest.raises(HTTPException) as denied:
            await batch.eligible_rows(job, db)
        assert denied.value.status_code == 403


@pytest.mark.asyncio
async def test_management_expanded_people_and_status_use_scope_not_hrbp_column(management_filter_api, monkeypatch):
    api = management_filter_api
    db = api.db
    for snapshot_id in (10, 20):
        db.session.get(PerformanceProjectMemberSnapshot, snapshot_id).source_snapshot_id = 1
    from app.performance.models import PerformanceHrbpPermission, PerformanceOtherPermissionSetting

    for member_id, supervisor, hrbp in ((10, "DIRECT", None), (20, "TOP", "ROSTER"), (11, "SECRET", "HR1")):
        member = db.session.get(PerformanceProjectMember, member_id)
        member.direct_supervisor_employee_no = supervisor
        member.hrbp_employee_no = hrbp
        member.employee_type = "正式" if member_id == 10 else "实习"
    db.session.get(PerformanceProjectMember, 20).organization_ref = "集团/A/其他部门"
    db.session.get(PerformanceProjectMember, 13).organization_ref = "集团/A/全局排除"
    for index, (cycle_ref, employee_no, scope, hidden) in enumerate([
        ("C1", "HR1", ["集团/A/子部门"], []),
        ("C1", "HR2", ["集团/A"], ["VISIBLE2"]),
        ("C1", "HR3", ["集团/B"], []),
        ("C2", "OTHER-CYCLE", ["集团/A"], []),
        ("C1", "PREFIX", ["集团/A/子"], []),
        ("C1", "GLOBAL", ["集团/A/全局排除"], []),
    ], 2):
        db.insert(PerformanceHrbpPermission, id=index, cycle_ref=cycle_ref, hrbp_employee_no=employee_no, scope=scope, invisible_people=hidden)
    db.session.add(PerformanceOtherPermissionSetting(id=1, hrbp_invisible_people=["GLOBAL_HIDDEN"]))
    for index, (no, label, supervisor, live) in enumerate([
        ("DIRECT", "直属", "TOP", None), ("TOP", "隔级", "DIRECT", None), ("SECRET", "隐藏上级", None, None),
        ("HR1", "人事甲", None, None), ("HR2", "人事乙", None, None), ("HR3", "范围外人事", None, None),
        ("VISIBLE1", "成员甲", None, "离职"), ("VISIBLE2", "成员乙", None, "在职"), ("OUTSIDE1", "范围外", None, "离职"),
    ], 10):
        db.insert(PerformanceAuthorizationSnapshotPerson, id=index, snapshot_id=1, employee_no=no,
                  display_name=label, direct_supervisor_employee_no=supervisor, employment_status="在职", live_employment_status=live)
    db.session.get(PerformanceSubjectVisibilitySetting, 1).rules = {
        "hrbp": ["department", "direct_supervisor", "employee_type"], "leader": [],
    }
    db.session.commit()
    completion = AsyncMock(return_value=[])
    department = AsyncMock(return_value={"groups": []})
    monkeypatch.setattr(routes, "_project_completion_nodes", completion)
    monkeypatch.setattr(routes, "_department_completion_rows", department)
    monkeypatch.setattr(routes, "resolve_frontend_access", AsyncMock(return_value=SimpleNamespace(cycles=[db.session.get(PerformanceCycle, 1)])))
    monkeypatch.setattr(routes, "_opening_project_members", AsyncMock(return_value=[]))
    monkeypatch.setattr(routes, "_result_opening_candidates", AsyncMock(return_value=([], {})))
    params = {"cycle_id": 1}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        for scene in ({"member_list": True}, {}, {"overview": True}):
            fields = await client.get("project-management/filter-options", params={**params, **scene, "fields_only": True})
            assert fields.status_code == 200, fields.text
            keys = {field["key"] for field in fields.json()["fields"]}
            assert {"hrbp", "current_employment_status"} <= keys
            assert ("supervisors" in keys) is ("overview" not in scene)
            candidates = await client.get("project-management/filter-options", params={**params, **scene, "key": "hrbp", "selected_values": ["HR1", "HR2", "HR3", "ROSTER", "OTHER-CYCLE", "PREFIX"]})
            assert candidates.status_code == 200, candidates.text
            assert {option["value"] for option in candidates.json()["fields"][0]["options"]} == {"HR1", "HR2"}
            search = await client.get("project-management/filter-options", params={**params, **scene, "key": "hrbp", "keyword": "人事"})
            assert search.status_code == 200, search.text
            assert {(option["value"], option["label"]) for option in search.json()["fields"][0]["options"]} == {("HR1", "人事甲"), ("HR2", "人事乙")}
        preset_url = "filter-presets"
        preset_params = {**params, "source": "management", "member_list": True}
        preset_filters = json.loads(payload(("hrbp", "in", ["HR1", "HR2"])))
        created = await client.post(preset_url, params=preset_params, json={"name": "两位HRBP", "filters": preset_filters})
        assert created.status_code == 200, created.text
        saved = await client.get(preset_url, params=preset_params)
        assert saved.status_code == 200, saved.text
        assert saved.json()["items"][0]["filters"] == preset_filters
        ancestor = await client.get("project-management/filter-options", params={**params, "member_list": True, "key": "supervisors", "keyword": "隔级"})
        assert ancestor.status_code == 200, ancestor.text
        assert [option["value"] for option in ancestor.json()["fields"][0]["options"]] == ["TOP"]
        selected_ancestor = await client.get("project-management/filter-options", params={**params, "member_list": True, "key": "supervisors", "selected_values": ["TOP", "TO", "SECRET"]})
        assert selected_ancestor.status_code == 200, selected_ancestor.text
        assert [(option["value"], option["label"]) for option in selected_ancestor.json()["fields"][0]["options"]] == [("TOP", "隔级")]
        for key, op, values, expected in (
            ("hrbp", "in", ["HR1", "HR3"], ["VISIBLE1"]),
            ("hrbp", "in", ["HR2"], ["VISIBLE1"]),
            ("hrbp", "not_in", ["HR2"], ["VISIBLE2"]),
            ("hrbp", "in", ["ROSTER", "OTHER-CYCLE", "PREFIX"], []),
            ("direct_supervisor", "in", ["TOP"], ["VISIBLE2"]),
            ("supervisors", "in", ["TOP"], ["VISIBLE1", "VISIBLE2"]),
            ("current_employment_status", "eq", ["离职"], ["VISIBLE1"]),
            ("employee_type", "in", ["正式", "实习"], ["VISIBLE1", "VISIBLE2"]),
        ):
            assert await reminder_matches(api, payload((key, op, values))) == expected
            for suffix in ("", "/export"):
                response = await client.get(f"project-management/cycles/1/members{suffix}", params={"filters": payload((key, op, values))})
                assert response.status_code == 200, response.text
                assert [item["employee_no"] for item in response.json()["items"]] == expected
                assert all("hrbp" not in item["column_values"] and "filter_values" not in item for item in response.json()["items"])
        from io import BytesIO
        from openpyxl import load_workbook

        book = await client.post("project-management/cycles/1/members/workbook", json={"kind": "members", "filters": json.dumps(preset_filters), "column_keys": ["name"]})
        assert book.status_code == 200, book.text
        assert [row[1] for row in list(load_workbook(BytesIO(book.content)).active.values)[1:]] == ["VISIBLE1"]
        api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context("project_admin")
        hidden = await client.get("project-management/filter-options", params={**params, "member_list": True, "key": "hrbp", "selected_values": ["GLOBAL"]})
        assert hidden.status_code == 200 and hidden.json()["fields"][0]["options"] == []
        api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context()
        overview_filter = payload(("hrbp", "in", ["HR1"]), ("current_employment_status", "eq", ["离职"]))
        overview = await client.get("project-management/overview", params={**params, "filters": overview_filter})
        assert overview.status_code == 200, overview.text
        assert completion.await_args.kwargs["scopes"] == {1: {"VISIBLE1"}, 2: set()}
        departments = await client.get("project-management/department-completion", params={**params, "filters": overview_filter})
        assert departments.status_code == 200, departments.text
        assert [(project.id, scope) for project, scope in department.await_args.args[0]] == [(1, {"VISIBLE1"}), (2, set())]
        db.session.delete(db.session.get(PerformanceHrbpPermission, 2))
        db.session.commit()
        selected = await client.get("project-management/filter-options", params={**params, "member_list": True, "key": "hrbp", "selected_values": ["HR1", "HR2"]})
        assert selected.status_code == 200, selected.text
        assert [option["value"] for option in selected.json()["fields"][0]["options"]] == ["HR2"]
        revoked = await client.get("project-management/cycles/1/members", params={"filters": payload(("hrbp", "in", ["HR1"]))})
        assert revoked.status_code == 200 and revoked.json()["items"] == []
        db.session.get(routes.PerformanceRole, 1).function_permission_keys = ["performance.frontend.progress"]
        db.session.commit()
        for endpoint in ("overview", "department-completion"):
            denied = await client.get(f"project-management/{endpoint}", params={**params, "filters": overview_filter})
            assert denied.status_code == 403 and denied.json()["detail"] == "PROJECT_DATA_FORBIDDEN"


@pytest.mark.asyncio
async def test_management_group_choices_revalidate_view_permission_and_project(management_filter_api):
    from dataclasses import replace

    api = management_filter_api
    db = api.db
    api.app.dependency_overrides[routes.get_performance_access_context] = lambda: replace(context(), permission_codes=())
    definitions = [
        (1, "可见", 1, [], ["VISIBLE1", "OUTSIDE1"], "semester", []),
        (2, "关注", 0, ["ADMIN"], ["VISIBLE2"], "project", ["2"]),
        (3, "不可见", 0, ["OTHER"], ["VISIBLE1"], "semester", []),
        (4, "没有绩效查看范围", 1, [], ["HIDDEN", "OUTSIDE1"], "semester", []),
        (5, "关联其他项目", 1, [], ["VISIBLE1"], "project", ["2"]),
    ]
    for group_id, name, view, followers, employees, tab, project_ids in definitions:
        db.insert(PerformanceFocusGroup, id=group_id, cycle_ref="C1", name=name, view_permission=view,
                  followee_user_ids=followers, employee_nos=employees, tab=tab, activity_ids=project_ids)
    db.session.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        options = "project-management/filter-options"
        params = {"cycle_id": 1, "member_list": True, "key": "people_group"}
        for project, expected in ((None, {"1", "2"}), (1, {"1"}), (2, {"2"})):
            response = await client.get(options, params={**params, **({"project_id": project} if project else {})})
            assert response.status_code == 200, response.text
            assert {option["value"] for option in response.json()["fields"][0]["options"]} == expected
        shared = await client.get(options, params={"cycle_id": 1, "key": "people_group"})
        assert shared.status_code == 200, shared.text
        assert {option["value"] for option in shared.json()["fields"][0]["options"]} == {"1", "2"}
        assert (await client.get(options, params={"cycle_id": 1, "overview": True, "key": "people_group"})).status_code == 422
        members = "project-management/cycles/1/members"
        included = await client.get(members, params={"filters": payload(("people_group", "in", ["1", "2"]))})
        assert included.status_code == 200, included.text
        assert [item["employee_no"] for item in included.json()["items"]] == ["VISIBLE1", "VISIBLE2"]
        assert await reminder_matches(api, payload(("people_group", "in", ["1", "2"]))) == ["VISIBLE1", "VISIBLE2"]
        for group_id in ("3", "4", "5", "999"):
            with pytest.raises(HTTPException) as rejected:
                await reminder_matches(api, payload(("people_group", "not_in", [group_id])))
            assert rejected.value.status_code == 422
            invalid = await client.get(members, params={"filters": payload(("people_group", "not_in", [group_id]))})
            assert invalid.status_code == 422 and invalid.json()["detail"] == "INVALID_MEMBER_FILTER"
        preset_params = {"cycle_id": 1, "member_list": True, "source": "management"}
        preset = await client.post("filter-presets", params=preset_params,
                                   json={"name": "只看分组", "filters": json.loads(payload(("people_group", "in", ["1"])))})
        assert preset.status_code == 200, preset.text
        shared_preset_params = {"cycle_id": 1, "source": "management"}
        assert (await client.get("filter-presets", params=shared_preset_params)).json() == {"items": [preset.json()]}
        db.session.get(PerformanceFocusGroup, 1).view_permission = 0
        db.session.get(PerformanceFocusGroup, 2).followee_user_ids = []
        db.session.commit()
        revoked = await client.get("filter-presets", params=preset_params)
        assert revoked.status_code == 200 and revoked.json()["items"] == []
        legacy = await client.get(members + "/filter-presets")
        assert legacy.status_code == 200 and legacy.json()["items"] == []
        metadata = await client.get(options, params={"cycle_id": 1, "member_list": True, "fields_only": True})
        assert metadata.status_code == 200 and "people_group" not in {field["key"] for field in metadata.json()["fields"]}


@pytest.mark.asyncio
@pytest.mark.parametrize(("baseline", "end_answers", "changed"), [
    ({"grade": "B"}, {"grade": "C"}, ["VISIBLE2"]), ({}, {"grade": "C"}, ["VISIBLE2"]),
    (None, {"grade": "C"}, []), ({}, {"note": "<p><br></p>"}, []),
    ({"grade": "<B>"}, {"grade": "<A>"}, ["VISIBLE2"]),
    ({"historical_note": ["同意"]}, {"historical_note": ["同意", "&lt;p&gt;&lt;br&gt;&lt;/p&gt;"]}, []),
])
async def test_management_member_calibration_filters_net_formal_results(management_filter_api, monkeypatch, baseline, end_answers, changed):
    api = management_filter_api
    for project_id, employee, start, final_answers in (
        (1, "VISIBLE1", {"grade": "B"}, {"grade": "B"}), (2, "VISIBLE2", baseline, end_answers),
    ):
        api.db.insert(PerformanceProjectNodeSnapshot, id=100 + project_id, project_id=project_id, node_id="final",
                      name="终评", node_type="evaluation", node_order=0, config={"template": {
                          "include_final_result": True, "content": [{"id": "result", "type": "custom", "items": [
                              {"id": "grade", "kind": "rating", "options": [{"id": item} for item in ("A", "B", "C", "<A>", "<B>")]},
                              {"id": "note", "kind": "fill"},
                          ]}],
                      }})
        api.db.insert(PerformanceNodeTask, id=100 + project_id, project_id=project_id, cycle_ref="C1",
                      member_snapshot_id=project_id * 10, node_snapshot_id=100 + project_id, target_employee_no=employee,
                      task_kind="evaluation", status="completed", submitted_at=datetime(2026, 1, 1, tzinfo=UTC),
                      answers={"grade": "B" if project_id == 1 else "C"})
        for phase, before, after in ((1, start, {"grade": "A"}), (2, {"grade": "A"}, final_answers)):
            identity = project_id * 10 + phase
            timestamp = datetime(2026, 1, phase, tzinfo=UTC)
            api.db.insert(PerformanceProjectNodeSnapshot, id=identity, project_id=project_id, node_id=f"N{phase}",
                          name="校准", node_type="calibration", node_order=phase, config={})
            api.db.insert(PerformanceNodeTask, id=identity, project_id=project_id, cycle_ref="C1", member_snapshot_id=project_id * 10,
                          node_snapshot_id=identity, target_employee_no=employee, task_kind="calibration", phase_id=f"P{phase}",
                          status="completed", submitted_at=timestamp)
            api.db.session.add(PerformanceAuditEvent(id=identity, cycle_ref="C1", employee_no=employee, event_type="CALIBRATION_ADJUSTED",
                subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(identity), actor_type="EMPLOYEE", actor_ref="ADMIN", event_at=timestamp,
                before_state={"answers": before} if before is not None else {},
                after_state={"shared_result_state": {"answers": after, "submitted_at": timestamp.isoformat()}}))
    api.db.session.commit()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test/api/v1/performance/") as client:
        for op, answer, expected in (("eq", "no", ["VISIBLE1"]), ("eq", "yes", changed), ("ne", "no", changed)):
            filters = payload(("calibration_result_changed", op, [answer]))
            assert await reminder_matches(api, filters) == expected
            for suffix in ("", "/export"):
                response = await client.get(f"project-management/cycles/1/members{suffix}", params={"filters": filters})
                assert response.status_code == 200, response.text
                assert [item["employee_no"] for item in response.json()["items"]] == expected
        absent = await client.get("project-management/filter-options", params={"cycle_id": 1, "overview": True, "key": "calibration_result_changed"})
        assert absent.status_code == 422

        api.app.dependency_overrides[routes.get_performance_access_context] = lambda: context("project_admin", project=2)
        rows = AsyncMock(wraps=routes._project_member_rows)
        monkeypatch.setattr(routes, "_project_member_rows", rows)
        url = "project-management/matrix"
        params = {"cycle_id": 1, "project_id": 2, "management_role": "project_admin",
                  "filters": payload(("calibration_result_changed", "eq", ["yes"]))}
        matrix = await client.get(url, params=params)
        assert matrix.status_code == 200, matrix.text
        rows.assert_awaited_once()
        assert rows.await_args.kwargs.get("filter_keys") == {"calibration_result_changed"}
        assert matrix.json()["total"] == matrix.json()["completed_count"] == len(changed)
        if changed:
            rows.reset_mock()
            cell = matrix.json()["completed_rows"][0]["cells"]["C"]
            drilldown = await client.get(f"{url}/members", params={**params, "matrix_level": "P5", "matrix_rating": "C"})
            assert drilldown.status_code == 200, drilldown.text
            assert rows.await_args_list[0].kwargs.get("filter_keys") == {"calibration_result_changed"}
            assert drilldown.json()["total"] == cell["count"] == 1
            assert [item["employee_no"] for item in drilldown.json()["items"]] == changed
