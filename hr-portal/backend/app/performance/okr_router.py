"""绩效 OKR 参考内容接口：只允许通过已有任务读取被评估人 OKR。"""
from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.identity_switch.service import current_switch
from app.integrations.feishu.feishu_client import FeishuClientError, authorized_okr_read
from app.performance.auth_context import (
    PerformanceAccessContext, PerformanceIdentityMappingNotFound, get_performance_access_context,
    performance_admin_preview_enabled, resolve_performance_employee_no,
)
from app.performance.models import PerformanceNodeTask
from app.performance.okr_provider import FeishuOkrProvider, OkrView, fetch_employee_okr, fetch_employee_okrs, get_okr_provider
from app.performance.okr_policy import task_okr_access_allowed
from app.performance.okr_profile import (
    NO_STORE, OPEN_ID, complete_profile_auth, existing_profile_signature, profile_config,
    profile_page_url, profile_session_key, start_profile_auth,
)


router = APIRouter(prefix="/performance/okr", tags=["performance-okr"])


class EmployeeOkrResponse(BaseModel):
    enabled: bool
    source: str | None = None
    employee_no: str
    okr: OkrView | None = None
    okrs: list[OkrView] = Field(default_factory=list)


def task_profile_available(context) -> bool:
    return bool(profile_config() and context is not None and current_switch.get() is None
                and not getattr(context, "switch_session_id", None)
                and context.subject_type != "SYSTEM_ACCOUNT" and not performance_admin_preview_enabled(context))


async def _authorized_task(task_id, context, db):
    task = await db.get(PerformanceNodeTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    from app.performance.projects_router import _reference_is_viewable, _self_summary_task, _self_summary_template
    try:
        task, node = await _self_summary_task(
            task_id,
            context,
            db,
            task_kind="work_summary" if task.task_kind == "work_summary" else "evaluation",
        )
    except PerformanceIdentityMappingNotFound:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND") from None
    template = await _self_summary_template(task, node, db)
    if getattr(node, "node_type", None) != "work_summary" and not any(
        _reference_is_viewable(content)
        and content.get("reference_kind") == "more"
        and str(content.get("reference_value") or "").strip() == "okr"
        for content in template.get("content") or []
    ):
        raise HTTPException(status_code=404, detail="OKR_REFERENCE_NOT_CONFIGURED")
    if not await task_okr_access_allowed(db, task, node):
        raise HTTPException(status_code=403, detail="OKR_REFERENCE_FORBIDDEN")
    return task


@router.get("/tasks/{task_id}/okr", response_model=EmployeeOkrResponse)
async def get_task_okr(
    task_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    include_periods: bool = False,
) -> EmployeeOkrResponse:
    task = await _authorized_task(task_id, context, db)
    provider = get_okr_provider()
    if provider is None:
        return EmployeeOkrResponse(enabled=False, employee_no=task.target_employee_no)
    opts = {"include_mentions": True} if task_profile_available(context) else {}
    with authorized_okr_read(task.target_employee_no, context):
        if include_periods:
            okrs = await fetch_employee_okrs(db, task.target_employee_no, **opts)
            return EmployeeOkrResponse(
                enabled=True,
                source=provider.name,
                employee_no=task.target_employee_no,
                okr=okrs[0] if okrs else None,
                okrs=okrs,
            )
        return EmployeeOkrResponse(
            enabled=True,
            source=provider.name,
            employee_no=task.target_employee_no,
            okr=await fetch_employee_okr(db, task.target_employee_no, **opts),
        )


class OkrProfileRequest(BaseModel):
    page_url: str = Field(max_length=1024)
    reauthorize: bool = False


@router.post("/tasks/{task_id}/profile")
async def get_task_profile(
    task_id: int,
    payload: OkrProfileRequest,
    request: Request,
    response: Response,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    config = profile_config()
    if config is None or not task_profile_available(context):
        raise HTTPException(403, "OKR_PROFILE_UNAVAILABLE")
    await _authorized_task(task_id, context, db)
    redirect_uri, origin = config
    url = profile_page_url(payload.page_url, origin)
    session = profile_session_key(request)
    response.headers.update(NO_STORE)
    try:
        employee_no = await resolve_performance_employee_no(db, context)
        viewer = await FeishuOkrProvider().resolve_open_id(db, employee_no) if employee_no else None
    except (PerformanceIdentityMappingNotFound, FeishuClientError, httpx.HTTPError):
        viewer = None
    if not viewer or not OPEN_ID.fullmatch(viewer):
        raise HTTPException(403, "OKR_PROFILE_VIEWER_UNAVAILABLE")
    if not payload.reauthorize:
        signature = existing_profile_signature(request, session, viewer, url)
        if signature:
            return signature
    return start_profile_auth(request, response, redirect_uri, session, viewer)


@router.get("/profile/callback", response_class=HTMLResponse)
async def okr_profile_callback(request: Request, code: str = Query("", max_length=1024), state: str = Query("", max_length=128)):
    return await complete_profile_auth(request, code, state)
