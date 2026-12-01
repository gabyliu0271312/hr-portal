from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.performance import projects_router as review
from app.performance.auth_context import PerformanceAccessContext, get_performance_access_context
from app.performance.models import PerformanceProject, PerformanceResultOpening

router = APIRouter(prefix="/performance", tags=["performance-projects"])
MORE_REFERENCE_TAB = "reference-more_reference"
RecordId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def _not_found():
    return HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND")


def _tab_content(tab):
    return {
        **{key: tab[key] for key in (
            "key", "kind", "node_id", "node_name", "status", "form_schema", "answers",
            "reviewers", "visibility", "detail_mode", "expected_count", "evaluate_ratio", "okr", "okrs",
            "final_result_locked",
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
    try:
        reference = await review._task_performance_reference(
            task_id, context, db, opening_id=None if tab == MORE_REFERENCE_TAB else opening_id,
        )
        candidate = next((record for record in reference["records"] if record["opening_id"] == opening_id), None)
        if candidate is None:
            raise _not_found()
        opening = await db.get(PerformanceResultOpening, opening_id)
        if opening is None:
            raise _not_found()
        project = await db.get(PerformanceProject, opening.project_id)
        if project is None or project.cycle_ref != opening.cycle_ref:
            raise _not_found()
        state, _, snapshot_id = await review._published_result_binding(project, opening.employee_no, opening, db)
        member = next((row for row in state[3] if row.snapshot_id == snapshot_id and row.employee_no == opening.employee_no), None)
        if member is None:
            raise _not_found()
        detail = await review._project_member_detail(
            project, opening.employee_no, context, db, member.id, skip_scope=True,
            visibility_role="leader", view="drawer", tab=tab,
        )
        tabs = {item["key"]: item for item in detail["management_tabs"] if item["key"] != MORE_REFERENCE_TAB}
        default_tab = detail["default_active_tab"]
        active_tab = tab if tab in tabs or tab == MORE_REFERENCE_TAB else default_tab
        if active_tab != MORE_REFERENCE_TAB and not tabs[active_tab].get("content_loaded", True):
            detail = await review._project_member_detail(
                project, opening.employee_no, context, db, member.id, skip_scope=True,
                visibility_role="leader", view="drawer", tab=active_tab,
            )
            tabs = {item["key"]: item for item in detail["management_tabs"] if item["key"] != MORE_REFERENCE_TAB}
        more_title = reference.get("page_name") or "更多参考"
        return {
            "person": {key: detail["person"][key] for key in ("display_name", "profile_fields")},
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
