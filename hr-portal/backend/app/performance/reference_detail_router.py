from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.performance import projects_router as review
from app.performance.auth_context import PerformanceAccessContext, get_performance_access_context
from app.performance.management_scope import named_management_actor
from app.performance.models import PerformanceProject, PerformanceProjectMember, PerformanceResultOpening
from app.performance.subject_visibility_service import subject_read_batch

router = APIRouter(prefix="/performance", tags=["performance-projects"])
MORE_REFERENCE_TAB = review.MORE_REFERENCE_TAB
RecordId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def _not_found():
    return HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND")


def _tab_content(tab):
    return {
        **{key: tab[key] for key in (
            "key", "kind", "node_id", "node_name", "status", "form_schema", "answers",
            "reviewers", "visibility", "detail_mode", "expected_count", "evaluate_ratio", "okr", "okrs",
            "final_result_locked", "result_history",
        ) if key in tab},
        "employee_no": "",
        "can_remind": False,
        "content_loaded": True,
    }


@router.get("/tasks/{task_id}/performance-reference/{opening_id}")
async def get_performance_reference_detail(
    task_id: RecordId,
    opening_id: RecordId,
    context: Annotated[PerformanceAccessContext, Depends(get_performance_access_context)],
    db: Annotated[AsyncSession, Depends(get_session)],
    tab: Annotated[str | None, Query(max_length=128)] = None,
):
    return await _reference_detail(
        review._task_performance_reference(task_id, context, db, opening_id=None if tab == MORE_REFERENCE_TAB else opening_id),
        opening_id, context, db, tab,
    )


async def _management_performance_reference(project_id, member_id, context, db, *, opening_id=None):
    if context.management_role not in {"hrbp", "project_admin"}:
        raise _not_found()
    project = await review._get_project(db, project_id)
    member = await db.get(PerformanceProjectMember, member_id)
    if member is None:
        raise _not_found()
    with subject_read_batch(db):
        config = await review._project_member_detail(project, member.employee_no, context, db, member_id, reference_source_only=True)
        actor = await named_management_actor(context, project, db)
    reference = await review._performance_reference_summary(config, project.cycle_ref, member.employee_no, db, context, opening_id=opening_id)
    return reference, actor


@router.get("/projects/{project_id}/members/{member_id}/performance-reference")
async def get_management_performance_reference(
    project_id: RecordId,
    member_id: RecordId,
    context: Annotated[PerformanceAccessContext, Depends(get_performance_access_context)],
    db: Annotated[AsyncSession, Depends(get_session)],
):
    try:
        reference, _ = await _management_performance_reference(project_id, member_id, context, db)
        for record in reference["records"]:
            record["opening_id"] = str(record["opening_id"])
        return reference
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            raise _not_found() from None
        raise


@router.get("/projects/{project_id}/members/{member_id}/performance-reference/{opening_id}")
async def get_management_performance_reference_detail(
    project_id: RecordId,
    member_id: RecordId,
    opening_id: RecordId,
    context: Annotated[PerformanceAccessContext, Depends(get_performance_access_context)],
    db: Annotated[AsyncSession, Depends(get_session)],
    tab: Annotated[str | None, Query(max_length=128)] = None,
):
    return await _reference_detail(
        _management_performance_reference(project_id, member_id, context, db, opening_id=None if tab == MORE_REFERENCE_TAB else opening_id),
        opening_id, context, db, tab, management=True,
    )


async def _reference_detail(source, opening_id, context, db, tab, *, management=False):
    try:
        loaded = await source
        if management:
            reference, actor = loaded
            projection = {"published_reference_actor": actor}
        else:
            reference = loaded
            projection = {"skip_scope": True, "visibility_role": reference.get("_visibility_role", "leader")}
        candidate = next((record for record in reference["records"] if record["opening_id"] == opening_id), None)
        if candidate is None:
            raise _not_found()
        opening = await db.get(PerformanceResultOpening, opening_id)
        if opening is None:
            raise _not_found()
        project = await db.get(PerformanceProject, opening.project_id)
        if project is None or project.cycle_ref != opening.cycle_ref:
            raise _not_found()
        await review.require_other_employee(db, context, project.cycle_ref, opening.employee_no, "PERFORMANCE_REFERENCE_NOT_FOUND")
        state, _, snapshot_id = await review._published_result_binding(project, opening.employee_no, opening, db)
        member = next((row for row in state[3] if row.snapshot_id == snapshot_id and row.employee_no == opening.employee_no), None)
        if member is None:
            raise _not_found()
        detail = await review._project_member_detail(
            project, opening.employee_no, context, db, member.id, view="drawer", tab=tab, **projection,
        )
        tabs = {item["key"]: item for item in detail["management_tabs"] if item["key"] != MORE_REFERENCE_TAB}
        default_tab = detail["default_active_tab"]
        active_tab = tab if tab in tabs or tab == MORE_REFERENCE_TAB else default_tab
        if active_tab != MORE_REFERENCE_TAB and not tabs[active_tab].get("content_loaded", True):
            detail = await review._project_member_detail(
                project, opening.employee_no, context, db, member.id, view="drawer", tab=active_tab, **projection,
            )
            tabs = {item["key"]: item for item in detail["management_tabs"] if item["key"] != MORE_REFERENCE_TAB}
        more_title = reference.get("page_name") or "更多参考"
        return {
            "person": {key: detail["person"][key] for key in (
                "display_name", "profile_fields", "avatar_url", "avatar_fallback_text",
            ) if key in detail["person"]},
            "cycle_name": candidate["cycle_name"],
            "tabs": [{"key": item["key"], "label": item["node_name"]} for item in tabs.values()] + [
                {"key": MORE_REFERENCE_TAB, "label": more_title},
            ],
            "active_tab": active_tab,
            "section": {
                "kind": "more_reference", "title": reference.get("performance_title") or "绩效信息",
                "records": [{key: str(row[key]) if key == "opening_id" else row[key] for key in (
                    "opening_id", "cycle_name", "start_at", "end_at", "ratings",
                )} for row in reference["records"] if row["opening_id"] != opening_id],
            } if active_tab == MORE_REFERENCE_TAB else {
                "kind": "stage", "tab": _tab_content(tabs[active_tab]),
            },
        }
    except HTTPException as exc:
        if exc.status_code in (403, 404):
            raise _not_found() from None
        raise
