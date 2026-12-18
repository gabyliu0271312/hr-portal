"""Performance project configuration API."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, date, timedelta
import json
import math
from time import perf_counter
from typing import Annotated, Callable, Literal
from types import SimpleNamespace
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, File, Header, HTTPException, Path, Query, Response, UploadFile, status
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr
from app.performance.project_administrators import confirmed_project_administrator
from app.performance.history_archive import HISTORY_CYCLE_REF, is_history, readable_projects
from sqlalchemy import and_, delete, func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.core.db import get_session
from app.core.request_trace import trace_stage
from app.performance.okr_profile import okr_http_scope
from app.performance.okr_provider import cycle_okr_content, queue_okr_people
from app.performance.auth_context import PerformanceAccessContext, PerformanceIdentityMappingNotFound, TrustedPerformanceActor, get_performance_access_context, project_settings_context, performance_admin_preview_enabled, require_performance_permission, resolve_trusted_performance_actor
from app.performance.authorization_service import AuditEventInput, ObjectAuthorizationRequest, PerformanceAuditService, PerformanceObjectAuthorizationDenied, PerformanceObjectAuthorizationService
from app.performance.assessment_roles import MANAGER_ROLE_CODES, ROLE_DOTTED_MANAGER, ROLE_LINE_MANAGER, ROLE_METRIC_EVALUATOR, ROLE_PROJECT_MANAGER, ROLE_REVIEWEE, ROLE_REVIEWER_360, node_role_code
from app.performance.calibration_service import calibration_task_scope, calibration_phase_window, distribution_summary, CalibrationConflict, extend_calibration_member
from app.performance.cycle_service import PerformanceCycleService, normalize_cycle_datetime
from app.performance.models import PerformanceReportNote, PerformanceAuditEvent, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceCycle, PerformanceCycleProjectManager, PerformanceHrbpPermission, PerformanceNodeTask, PerformanceNodeTaskAuthorization, PerformanceOtherPermissionSetting, PerformanceOtherSetting, PerformanceProject, PerformanceProjectMember, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceResultOpening, PerformanceResultReconsideration, PerformanceRole, PerformanceRoleAssignment, PerformanceTemplate, PerformanceTemplateWorkflow, AUTHORIZATION_SNAPSHOT_STATUS_LOCKED, PROJECT_STATUS_STARTED
from app.integrations.feishu.models import FeishuNotificationLog
from app.integrations.feishu.notification_service import send_formal_performance_notification as send_notification
from app.integrations.feishu.receiver_resolver import deliverable_performance_employees, performance_notification_config
from app.integrations.feishu.schemas import CardButtonConfig, MessageConfig
from app.users.models import User
from app.performance.self_summary_service import build_self_summary_schema, hydrate_self_summary_template, iter_self_summary_field_instances, project_reference_content, project_result_view_contents, result_view_content_sources, project_self_summary_answers, resolve_self_summary_content, sanitize_self_summary_answers, self_summary_field_requires_value, self_summary_instance_unknown, self_summary_value_empty
from app.performance.self_exclusion import excluded_employee_nos, require_other_employee, task_visible, visible_project_settings, visible_task_rows
from app.performance.subject_visibility_service import load_subject_visibility_rules, mask_profile_values, resolve_subject_visibility_role, subject_profile_items, subject_read_batch
from app.data.employee_roster_contract import ORGANIZATION_FIELDS, format_job_sequence, organization_leaf, organization_path
from app.performance.executor_config import normalize_executor_config
from app.performance.project_service import PerformanceProjectService, ProjectValidationError, _parse_time, _resolve_node_handlers
from app.performance.navigation_service import cycle_payload, project_payload, resolve_frontend_access, review_node_category
from app.performance.calibration_workspace_service import management_progress as calibration_management_progress, workbench_completion
from app.performance.task_authorization_service import effective_handlers, task_handler_condition
from app.performance.member_identity_service import (
    PersonAvatarFields, creator_avatar_key, hydrate_avatar_bindings, hydrate_avatar_rows, hydrate_member_identities,
    hydrate_project_member_avatars, hydrate_project_member_rows, hydrate_task_people_rows,
)
from app.performance import shared_result_service as shared_results
from app.performance import comparison_service
from app.performance.batch_reminders import ReminderRequest
from app.performance.comparison_schema import ComparisonPreviewPayload
from app.performance.models import PROJECT_STATUS_DRAFT, SCOPE_TYPE_GLOBAL
from app.performance.seed import PERFORMANCE_ADMIN_ROLE_CODE
from app.performance.reviewer_360_import import (
    MAX_UPLOAD_BYTES as DEFAULT_INVITE_MAX_UPLOAD_BYTES,
    DefaultInviteImportError,
    build_default_invite_template,
    parse_default_invite_file,
)

router = APIRouter(prefix="/performance", tags=["performance-projects"])


def _is_admin_preview(context: PerformanceAccessContext) -> bool:
    return performance_admin_preview_enabled(context)


def _ceil_int(value: float) -> int:
    return int(math.ceil(value))


def _floor_int(value: float) -> int:
    return int(math.floor(value))


class ReconsiderationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=30000)
    version: int | None = Field(default=None, ge=1)


class ReconsiderationEditPayload(ReconsiderationPayload):
    version: int = Field(ge=1)


class ReconsiderationWithdrawPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


async def _reconsideration_actor(db, context, project_id):
    project = await _get_project(db, project_id)
    try:
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    except PerformanceIdentityMappingNotFound:
        raise HTTPException(404, "RESULT_NOT_FOUND") from None
    if actor.actor_type != "EMPLOYEE":
        raise HTTPException(404, "RESULT_NOT_FOUND")
    return actor


@router.get("/projects/{project_id}/result-reconsiderations")
async def get_reconsideration(project_id: int, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    from app.performance.reconsideration_service import read_status
    actor = await _reconsideration_actor(db, context, project_id)
    return await read_status(db, project_id, actor.actor_ref)


@router.post("/projects/{project_id}/result-reconsiderations", status_code=201)
async def create_reconsideration(project_id: int, payload: ReconsiderationPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    from app.performance.reconsideration_service import submit_reconsideration
    actor = await _reconsideration_actor(db, context, project_id)
    return await submit_reconsideration(db, project_id, actor.actor_ref, payload.reason, actor, payload.version, context=context)


@router.patch("/projects/{project_id}/result-reconsiderations")
async def update_reconsideration(project_id: int, payload: ReconsiderationEditPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    from app.performance.reconsideration_service import edit_reconsideration
    actor = await _reconsideration_actor(db, context, project_id)
    return await edit_reconsideration(db, project_id, actor.actor_ref, payload.reason, payload.version, actor)


@router.post("/projects/{project_id}/result-reconsiderations/withdraw")
async def withdraw_reconsideration(project_id: int, payload: ReconsiderationWithdrawPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    from app.performance.reconsideration_service import withdraw_reconsideration as withdraw
    actor = await _reconsideration_actor(db, context, project_id)
    return await withdraw(db, project_id, actor.actor_ref, payload.version, actor)


class ComparisonReasonPayload(BaseModel):
    rule_id: str = Field(min_length=1, max_length=64)
    diff_reason: str | None = Field(default=None, max_length=20000)
    comparison_context: str | None = Field(default=None, max_length=128)


class SelfSummaryAnswersPayload(BaseModel):
    answers: dict = Field(default_factory=dict)
    version: int | None = Field(default=None, ge=1)
    result_version: int | None = Field(default=None, ge=0)
    reviewer_360_version: str | None = Field(default=None, max_length=64)
    diff_reason: str | None = Field(default=None, max_length=20000)
    comparison_context: str | None = Field(default=None, max_length=128)
    comparison_reasons: list[ComparisonReasonPayload] | None = None


class TaskDraftVersionPayload(BaseModel):
    version: int = Field(ge=1)


class ResultOpeningBatchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_nos: list[str] = Field(min_length=1, max_length=500)


class ProjectRatingColumn(BaseModel):
    key: str
    label: str


class ProjectRatingValue(BaseModel):
    label: str
    color: str | None = None
    foreground: str | None = None


class ResultOpeningPerson(PersonAvatarFields):
    employee_no: str
    display_name: str
    identity_status: dict | None = None
    project_id: int
    project_name: str
    can_open: bool
    unavailable_reason: str | None = None
    ratings: dict[str, ProjectRatingValue | None] = Field(default_factory=dict)
    completion: str = "0/0"
    direct_supervisor: str | None = None
    hrbp: str | None = None
    job_sequence: str | None = None
    hire_date: str | None = None
    department: str | None = None
    organization_path: str | None = None
    previous_position_level: str | None = None
    employee_type: str | None = None
    visible_profile_fields: list[str] = Field(default_factory=list)


class ResultOpeningPeoplePage(BaseModel):
    items: list[ResultOpeningPerson]
    total: int
    page: int
    page_size: int
    rating_columns: list[ProjectRatingColumn] = Field(default_factory=list)
    manual_opening_enabled: bool = True


class ResultOpeningBatchResponse(BaseModel):
    accepted_employee_nos: list[str]
    skipped_employee_nos: list[str]
    skipped_reasons: dict[str, str]
    notification_status: Literal["queued", "not_requested", "preview_only"] = "not_requested"
    manual_opening_enabled: bool = True


class ReminderTasksPayload(BaseModel):
    node_id: str = Field(min_length=1, max_length=128)
    task_ids: list[int] = Field(min_length=1, max_length=500)


class CycleReminderTasksPayload(BaseModel):
    cycle_id: int = Field(ge=1)
    node_key: str = Field(min_length=1, max_length=64)
    department: str | None = Field(default=None, max_length=256)
    skip_recently_reminded: bool = False
    result_kind: Literal["team"] | None = None
    task_ids: list[int] = Field(min_length=1, max_length=500)


class PerformanceTaskAuthorizationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["AUTHORIZE", "TRANSFER"]
    recipient_employee_no: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=1000)
    idempotency_key: str | None = Field(default=None, max_length=64)
    batch_key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    source_authorization_id: int | None = Field(default=None, ge=1)
    source_rule_id: str | None = Field(default=None, min_length=1, max_length=128)
    no_origin_reviewer_authorize: bool | None = None
    scope_mode: Literal["PARTIAL", "ALL"] = "ALL"
    scope_kind: Literal["DIRECT_SUBORDINATES", "DEPARTMENT", "PEOPLE"] = "PEOPLE"
    selected_employee_nos: list[str] = Field(default_factory=list, max_length=1000)
    department_paths: list[str] = Field(default_factory=list, max_length=100)
    distribution_mode: Literal["INHERIT", "NONE"] = "INHERIT"
    allow_reauthorize: bool = False
    notify_original: bool = False


async def _task_delegations(db: AsyncSession, task_id: int) -> list[PerformanceNodeTaskAuthorization]:
    return list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.task_id == task_id,
        PerformanceNodeTaskAuthorization.status == "ACTIVE",
    ).order_by(PerformanceNodeTaskAuthorization.created_at, PerformanceNodeTaskAuthorization.id))).scalars().all())


async def _task_handlers(db: AsyncSession, task: PerformanceNodeTask) -> set[str]:
    if getattr(task, "revoked_at", None) is not None:
        return set()
    return effective_handlers(task.handler_ref, await _task_delegations(db, task.id))


async def _task_handler_allowed(db: AsyncSession, task: PerformanceNodeTask, actor_ref: str) -> bool:
    return str(actor_ref) in await _task_handlers(db, task)


async def _task_edit_allowed(db: AsyncSession, task: PerformanceNodeTask, actor_ref: str) -> bool:
    if getattr(task, "revoked_at", None) is not None:
        return False
    active = await _task_delegations(db, task.id)
    transfers = [item for item in active if item.authorization_type == "TRANSFER"]
    if not transfers and str(task.handler_ref) == str(actor_ref):
        return True
    return any(item.recipient_employee_no == str(actor_ref) and not item.read_only for item in active)


async def _self_summary_task(task_id: int, actor: PerformanceAccessContext, db: AsyncSession, task_kind: str = "work_summary", target_employee_no: str | None = None) -> tuple[PerformanceNodeTask, PerformanceProjectNodeSnapshot]:
    row = (await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot).join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id).where(PerformanceNodeTask.id == task_id))).first()
    if not row or row[0].cycle_ref == HISTORY_CYCLE_REF:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    try:
        trusted = await resolve_trusted_performance_actor(db, actor, cycle_ref=None if row[0].task_kind == "result_reconsideration" else row[0].cycle_ref, require_employee_identity=True)
    except PerformanceIdentityMappingNotFound:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND") from None
    excluded = await excluded_employee_nos(db, actor, row[0].cycle_ref)
    if not task_visible(row[0], row[1], trusted.actor_ref, excluded) or not await _task_handler_allowed(db, row[0], trusted.actor_ref):
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    allowed_kinds = {"evaluation", "calibration", "result_communication", "result_reconsideration", "reviewer_360_invite", "reviewer_360_confirm"} if task_kind == "evaluation" else {task_kind}
    if row[0].task_kind == "result_reconsideration":
        from app.performance.reconsideration_service import reconsideration_for_task
        await reconsideration_for_task(db, row[0])
    if row[0].task_kind not in allowed_kinds:
        raise HTTPException(status_code=422, detail="TASK_TYPE_NOT_SUPPORTED")
    if target_employee_no and target_employee_no != row[0].target_employee_no:
        target_query = select(PerformanceNodeTask, PerformanceProjectNodeSnapshot).join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id).where(
            PerformanceNodeTask.node_snapshot_id == row[0].node_snapshot_id,
            PerformanceNodeTask.target_employee_no == target_employee_no,
            PerformanceNodeTask.task_kind == row[0].task_kind,
            PerformanceNodeTask.project_id == row[0].project_id,
            PerformanceNodeTask.member_snapshot_id == row[0].member_snapshot_id,
            PerformanceNodeTask.phase_id == (getattr(row[0], "phase_id", "") or ""),
        )
        target_rows = (await db.execute(target_query)).all()
        row = None
        for candidate in target_rows:
            if task_visible(candidate[0], candidate[1], trusted.actor_ref, excluded) and await _task_handler_allowed(db, candidate[0], trusted.actor_ref):
                row = candidate
                break
        if not row:
            raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    if row[0].task_kind == "calibration":
        if not calibration_task_scope(row[0], row[1]):
            raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
        try:
            await PerformanceObjectAuthorizationService(db).authorize(ObjectAuthorizationRequest(cycle_ref=row[0].cycle_ref, employee_no=row[0].target_employee_no, actor_type="EMPLOYEE", actor_ref=trusted.actor_ref, action="CALIBRATE", cycle_status="ACTIVE", node_status="OPEN", record_status="DRAFT", project_id=row[0].project_id, node_id=row[1].node_id, phase_id=row[0].phase_id))
        except PerformanceObjectAuthorizationDenied:
            raise HTTPException(status_code=404, detail="TASK_NOT_FOUND") from None
    if actor.management_role:
        project = await _get_project(db, row[0].project_id)
        scope = await _project_data_scope(actor, project, db, "performance.frontend.data-view")
        if scope is not None and row[0].target_employee_no not in scope:
            raise HTTPException(404, "TASK_NOT_FOUND")
    return row[0], row[1]


def _node_timing(project: PerformanceProject | None, node: PerformanceProjectNodeSnapshot) -> dict | None:
    configured = (((project.settings or {}).get("flow_settings") or {}).get("node_times") or {}) if project else {}
    if node.node_id in configured:
        return configured[node.node_id] or {}
    return (node.config or {}).get("time")


def _task_window(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, project: PerformanceProject | None) -> tuple[datetime | None, datetime | None]:
    if getattr(task, "task_kind", None) == "result_reconsideration":
        return task.available_at, task.due_at
    if getattr(task, "task_kind", None) == "calibration":
        flow = ((project.settings or {}).get("flow_settings") or {}) if project else {}
        phase = calibration_phase_window(flow, node, task.phase_id)
        if phase is not None:
            return _parse_time(phase.get("start_at")), _parse_time(phase.get("end_at"))
        return task.available_at, task.due_at
    timing = _node_timing(project, node)
    if timing is None:
        return task.available_at, task.due_at
    return _parse_time(timing.get("start_at")), _parse_time(timing.get("end_at") or timing.get("appeal_deadline"))


def _task_is_available(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, project: PerformanceProject | None, now: datetime | None = None) -> bool:
    available_at, _ = _task_window(task, node, project)
    return available_at is None or (now or datetime.now(UTC)) >= available_at


def _self_summary_state(task: PerformanceNodeTask, available_at: datetime | None, due_at: datetime | None, overdue_allowed: bool = True) -> tuple[bool, bool]:
    now = datetime.now(UTC)
    if available_at is not None and now < available_at:
        return False, False
    overdue = due_at is not None and now > due_at
    submitted = _task_completed(task)
    if overdue and (submitted or not overdue_allowed):
        return False, False
    return True, True


async def _task_overdue_submission_allowed(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, db: AsyncSession) -> bool:
    if getattr(task, "task_kind", None) in {"calibration", "result_reconsideration"}:
        return False
    return await _overdue_submission_allowed(task, node, db)


async def _overdue_submission_allowed(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, db: AsyncSession) -> bool:
    cycle_ref = getattr(task, "cycle_ref", None)
    if not cycle_ref:
        return True
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref))
    if cycle is None:
        return True
    global_setting = await db.get(PerformanceOtherSetting, 1)
    return _overdue_submission_policy(cycle, node, global_setting)


def _overdue_submission_policy(cycle, node, global_setting):
    if global_setting is not None and not getattr(global_setting, "overdue_single_submission_enabled", True):
        return False
    if global_setting is not None and global_setting.cycle_overdue_submission_override_enabled and not getattr(cycle, "overdue_submission_enabled", True):
        scope = getattr(cycle, "overdue_submission_scope", "EVALUATION")
        scope_matches = scope == "ALL" or (scope == "EVALUATION" and getattr(node, "node_type", None) == "evaluation")
        if scope_matches:
            return False
    return True


async def _self_summary_template(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, db: AsyncSession) -> dict:
    template = (node.config or {}).get("template") or {}
    if getattr(node, "node_type", None) == "result_reconsideration":
        return template
    reviewer_bindings = getattr(node, "node_type", None) in {"reviewer_360_invite", "reviewer_360_confirm"} and bool(template.get("content_bindings"))
    if ("template" not in (node.config or {}) or reviewer_bindings) and getattr(node, "node_type", None) != "calibration":
        project = await db.get(PerformanceProject, task.project_id)
        template_id = (project.settings or {}).get("template_id") if project else None
        workflow = await db.get(PerformanceTemplateWorkflow, int(template_id)) if template_id else None
        current_node = next((item for item in (workflow.nodes if workflow else []) if item.get("node_id") == node.node_id), None)
        template = resolve_self_summary_content(template if reviewer_bindings else current_node or template, list((workflow.content_library if workflow else []) or []))
    return await hydrate_self_summary_template(template, db)


async def _reference_template(task: PerformanceNodeTask | None, node: PerformanceProjectNodeSnapshot, project: PerformanceProject, db: AsyncSession) -> dict:
    if task is not None:
        return await _self_summary_template(task, node, db)
    template = await _reference_template_metadata(task, node, project, db)
    return await hydrate_self_summary_template(template, db)


async def _reference_template_metadata(task, node, project, db):
    template = (node.config or {}).get("template") or {}
    if (task is not None and "template" not in (node.config or {}) and node.node_type != "calibration"
            or task is None and not template.get("content")):
        template_id = (project.settings or {}).get("template_id")
        workflow = await db.get(PerformanceTemplateWorkflow, int(template_id)) if template_id else None
        current_node = next((item for item in (workflow.nodes if workflow else []) if item.get("node_id") == node.node_id), None)
        template = resolve_self_summary_content(current_node or template, list((workflow.content_library if workflow else []) or []))
    return template


_DEFAULT_REMINDER_NODE_TYPES = {"work_summary", "evaluation", "result_communication", "result_view"}


def _reminder_task_pending(task, node, project):
    return task.status == "pending" and not _task_completed(task) and _task_is_available(task, node, project)


def _reference_status(task: PerformanceNodeTask | None, node: PerformanceProjectNodeSnapshot, project: PerformanceProject) -> str:
    if task is not None and _task_completed(task):
        return "completed"
    if task is not None:
        available_at, due_at = _task_window(task, node, project)
    else:
        timing = _node_timing(project, node) or {}
        available_at = _parse_time(timing.get("start_at"))
        due_at = _parse_time(timing.get("end_at") or timing.get("appeal_deadline"))
    now = datetime.now(UTC)
    if available_at is not None and now < available_at:
        return "not_started"
    if due_at is not None and now > due_at:
        return "overdue"
    return "pending"


def _task_content_page_name(node: PerformanceProjectNodeSnapshot) -> str:
    template = (node.config or {}).get("template") or {}
    return template.get("content_page_name") or node.name


MORE_REFERENCE_TAB = "reference-more_reference"


def _more_reference_config(content):
    if (content.get("content_slot") != "reference" or content.get("reference_kind") != "more"
            or content.get("reference_value") != "more_reference" or (content.get("settings") or {}).get("allowView") is False):
        return None
    settings = content.get("reference_settings") or {}
    configured_units = settings.get("more_reference_units") or {}
    units = {}
    for key in ("performance", "transaction", "import"):
        unit = configured_units.get(key)
        if isinstance(unit, dict):
            units[key] = {"name": unit["name"]} if isinstance(unit.get("name"), str) else {}
            if "viewable" in unit:
                units[key]["viewable"] = unit["viewable"] is True
    return settings.get("page_name") or content.get("name") or "更多参考", units


def _snapshot_more_reference(node):
    template = (node.config or {}).get("template") or {}
    for content in template.get("content") or []:
        config = _more_reference_config(content)
        if config is not None:
            return config
    return None


def _performance_reference_source_matches(task, node, project, units):
    return (
        task is not None and (units.get("performance") or {}).get("viewable", True) is True
        and task.revoked_at is None and project is not None and project.status == PROJECT_STATUS_STARTED
        and node.id == task.node_snapshot_id and node.project_id == project.id
        and task.project_id == project.id and task.cycle_ref == project.cycle_ref
    )


def _can_read_performance_reference(task, node, project, actor, context, units):
    return (
        actor is not None and context is not None
        and _performance_reference_source_matches(task, node, project, units)
        and task.task_kind == node.node_type
        and (task.task_kind == "result_communication" or (
            task.task_kind == "evaluation" and str(actor.actor_ref) == str(task.handler_ref)
            and node_role_code({**((node.config or {}).get("template") or {}), "node_type": node.node_type}) == ROLE_LINE_MANAGER
        ))
        and not context.management_role and actor.actor_type == "EMPLOYEE"
        and str(actor.actor_ref) != task.target_employee_no
        and _task_is_available(task, node, project)
    )


def _calibration_performance_reference_source(task, node, project, units):
    return (task.task_kind == "calibration" and node.node_type == "calibration"
            and _performance_reference_source_matches(task, node, project, units))


def _more_reference_tab(config, employee_no, *, history_task_id=None):
    title, units = config
    return {
        "key": MORE_REFERENCE_TAB, "kind": "more_reference", "node_id": "", "node_name": title,
        "more_reference_units": units, "task_id": history_task_id, "employee_no": employee_no,
        **({"performance_title": (units.get("performance") or {}).get("name") or "绩效信息"} if history_task_id is not None else {}),
        "status": "completed", "form_schema": [], "answers": {}, "can_remind": False, "content_loaded": True,
    }


def _reference_is_viewable(content):
    return content is not None and content.get("content_slot") == "reference" and (content.get("settings") or {}).get("allowView") is not False


def _viewable_node_reference(template, node_id):
    return next((item for item in template.get("content") or []
                 if _reference_is_viewable(item) and item.get("reference_kind") == "node"
                 and str(item.get("reference_value") or "").strip() == node_id), None)


async def _reference_tabs(
    task: PerformanceNodeTask,
    node: PerformanceProjectNodeSnapshot,
    project: PerformanceProject,
    actor_ref: str,
    db: AsyncSession,
    *,
    view=None,
    tab=None,
    context=None,
    history_actor=None,
) -> list[dict]:
    template = await _self_summary_template(task, node, db)
    more_reference = _snapshot_more_reference(node)
    references = []
    order = []
    seen_node_ids: set[str] = set()
    has_okr_reference = False
    okr_reference_name = "OKR"
    for content in template.get("content") or []:
        if not _reference_is_viewable(content):
            continue
        if more_reference is not None and _more_reference_config(content) is not None:
            if MORE_REFERENCE_TAB not in order:
                order.append(MORE_REFERENCE_TAB)
            continue
        if content.get("reference_kind") == "more" and str(content.get("reference_value") or "").strip() == "okr":
            if not has_okr_reference:
                order.append("reference-okr")
                okr_reference_name = str((content.get("reference_settings") or {}).get("page_name") or content.get("name") or "OKR").strip() or "OKR"
            has_okr_reference = True
            continue
        if content.get("reference_kind") != "node":
            continue
        reference_node_id = str(content.get("reference_value") or "").strip()
        if not reference_node_id or reference_node_id in seen_node_ids or reference_node_id == node.node_id:
            continue
        seen_node_ids.add(reference_node_id)
        references.append(reference_node_id)
        order.append(f"reference-{reference_node_id}")
    if not has_okr_reference and getattr(node, "node_type", None) == "work_summary":
        has_okr_reference = True
        order.append("reference-okr")

    result = await _node_reference_tabs(task, node, project, actor_ref, db, template, references, context=context, view=view, tab=tab) if references else []
    if has_okr_reference:
        from app.performance.okr_policy import task_okr_access_allowed
        has_okr_reference = await task_okr_access_allowed(db, task, node, project)
    if has_okr_reference:
        okr_loaded = view == "drawer" and tab == "reference-okr"
        okr_content = {"okr": None}
        if okr_loaded:
            from app.performance.okr_router import task_profile_available
            okr_content = await cycle_okr_content(db, task.target_employee_no, task.cycle_ref, context,
                                                  include_mentions=task_profile_available(context))
        result.append({
            "key": "reference-okr",
            "kind": "okr",
            "node_id": "",
            "node_name": okr_reference_name,
            "task_id": task.id,
            "employee_no": task.target_employee_no,
            "status": "not_started",
            "submitted_at": None,
            "form_schema": [],
            "answers": {},
            "can_remind": False,
            **okr_content,
            **({"content_loaded": okr_loaded} if view == "drawer" else {}),
        })
    if more_reference is not None:
        has_source = _can_read_performance_reference(task, node, project, history_actor, context, more_reference[1]) or (
            view == "drawer" and _calibration_performance_reference_source(task, node, project, more_reference[1])
        )
        result.append(_more_reference_tab(more_reference, task.target_employee_no, history_task_id=task.id if has_source else None))
    by_key = {tab["key"]: tab for tab in result}
    return [by_key[key] for key in order if key in by_key]


def _reviewer_360_relationship(employee_no, reviewer_no, people):
    target, reviewer = people.get(employee_no), people.get(reviewer_no)
    if target is None or reviewer is None or employee_no == reviewer_no:
        return None
    manager = getattr(target, "direct_supervisor_employee_no", None)
    if manager == reviewer_no:
        return "直属上级"
    visited = {employee_no}
    while manager and manager not in visited:
        if manager == reviewer_no:
            return "隔级上级"
        visited.add(manager)
        manager = getattr(people.get(manager), "direct_supervisor_employee_no", None)
    reviewer_manager = getattr(reviewer, "direct_supervisor_employee_no", None)
    if reviewer_manager == employee_no:
        return "直属下级"
    target_manager = getattr(target, "direct_supervisor_employee_no", None)
    if target_manager and reviewer_manager:
        return "相同上级同事" if target_manager == reviewer_manager else "不同上级同事"
    return None


def _reviewer_360_source(task, event, employee_no, people):
    if getattr(task, "source_type", None) == "VOLUNTARY":
        return "自愿评估"
    if event is None or getattr(event, "event_type", None) in {"REVIEWER_360_REVOKED", "REVIEWER_360_VOLUNTARY_GIVEUP"}:
        return None
    after = event.after_state or {}
    source = after.get("source_type")
    if source == "DEFAULT":
        return "系统默认邀请"
    if source == "VOLUNTARY":
        return "自愿评估"
    inviter_type = after.get("assigned_by_type")
    inviter = str(after.get("assigned_by_ref") or "")
    if inviter_type == "EMPLOYEE" and inviter:
        if inviter == employee_no:
            return "自己邀请"
        if _reviewer_360_relationship(employee_no, inviter, people) in {"直属上级", "隔级上级"}:
            return "上级邀请"
        return "HRBP或其他人邀请"
    if inviter_type and inviter:
        return "HRBP或其他人邀请"
    return None


def _scoped_reference_tasks(project, snapshot_id, employee_no, node, tasks):
    return [task for task in tasks if task.project_id == project.id
            and task.cycle_ref == project.cycle_ref and task.member_snapshot_id == snapshot_id
            and task.target_employee_no == employee_no and task.node_snapshot_id == node.id
            and task.task_kind == node.node_type and getattr(task, "revoked_at", None) is None]


def _reference_source_query(project, snapshot_id, employee_no, node):
    return select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == snapshot_id,
        PerformanceNodeTask.target_employee_no == employee_no,
        PerformanceNodeTask.node_snapshot_id == node.id,
        PerformanceNodeTask.task_kind == node.node_type,
        PerformanceNodeTask.revoked_at.is_(None),
    ).order_by(PerformanceNodeTask.id)


async def _reference_source_tasks(project, snapshot_id, employee_no, node, db):
    rows = (await db.execute(_reference_source_query(project, snapshot_id, employee_no, node))).scalars().all()
    return _scoped_reference_tasks(project, snapshot_id, employee_no, node, rows)


async def _reference_source_task(project, snapshot_id, employee_no, node, db):
    statement = _reference_source_query(project, snapshot_id, employee_no, node).with_only_columns(
        PerformanceNodeTask.id, PerformanceNodeTask.project_id,
    ).limit(1)
    return (await db.execute(statement)).first()


def _is_reviewer_360_reference(template):
    return node_role_code(template) == ROLE_REVIEWER_360 or template.get("executor_label") == "360°评估人"


async def _reviewer_360_reference_projection(project, node, source_task, relation, db, *, content_loaded=True):
    if not _reference_is_viewable(relation):
        return {}, []
    frozen = (node.config or {}).get("template")
    if source_task is None and isinstance(frozen, dict) and "content" in frozen and not frozen["content"]:
        return frozen, []
    load_template = _reference_template if content_loaded else _reference_template_metadata
    template = await load_template(source_task, node, project, db)
    schema, _ = project_reference_content(template, relation, {})
    return template, schema


def _reference_has_answers(schema):
    return any(section.get("fields") for section in schema)


async def _reviewer_360_reference(project, snapshot_id, employee_no, node, tasks, relation, db, *, content_loaded=True, names=None, viewer_ref=None):
    payload = {"kind": "reviewer_360", "reviewers": [], "expected_count": 0}
    tasks = _scoped_reference_tasks(project, snapshot_id, employee_no, node, tasks)
    template, schema = await _reviewer_360_reference_projection(project, node, next(iter(tasks), None), relation, db, content_loaded=content_loaded)
    if not _reference_has_answers(schema):
        if schema:
            payload["form_schema"] = schema if content_loaded else []
        return payload
    payload["expected_count"] = len(tasks)
    completed = [task for task in tasks if task.status == "completed" and task.submitted_at is not None]
    if not content_loaded:
        return payload
    from app.performance.reviewer_360_policy_service import project_reviewer_360_visibility
    policy = await project_reviewer_360_visibility(project, snapshot_id, employee_no, node, completed, viewer_ref, db)
    if policy["visibility"] != "named":
        from secrets import SystemRandom
        allowed = list(policy["tasks"])
        SystemRandom().shuffle(allowed)
        payload.pop("expected_count", None)
        payload["visibility"] = policy["visibility"]
        payload["detail_mode"] = policy.get("detail_mode", "hidden" if policy["visibility"] == "hidden" else "all")
        for index, task in enumerate(allowed):
            schema, answers = project_reference_content(template, relation, task.answers or {})
            if schema:
                descriptions = policy["description_values"].get(task.id, {})
                reviewer = {"display_name": "匿名评估人"}
                reviewer.update({key: value for key, value in descriptions.items() if value and policy["description_allowed"].get(task.id, {}).get(key)})
                payload["reviewers"].append({"display_key": f"anonymous-{index + 1}", "reviewer": reviewer, "form_schema": schema, "answers": answers})
        return payload
    if not tasks:
        payload["evaluate_ratio"] = _evaluate_ratio_payload({}, {})
        return payload
    snapshot_people = (await db.execute(select(PerformanceAuthorizationSnapshotPerson).join(
        PerformanceProjectMemberSnapshot,
        PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
    ).where(
        PerformanceProjectMemberSnapshot.id == snapshot_id,
        PerformanceProjectMemberSnapshot.project_id == project.id,
        PerformanceProjectMemberSnapshot.cycle_ref == project.cycle_ref,
    ))).scalars().all()
    people = {person.employee_no: person for person in snapshot_people}
    names = names if names is not None else {key: person.display_name for key, person in people.items()}
    progress = {}
    for task in tasks:
        reviewer_no = str(task.handler_ref)
        progress[reviewer_no] = progress.get(reviewer_no, False) or (task.status == "completed" and task.submitted_at is not None)
    avatar_bindings = []
    payload["evaluate_ratio"] = _evaluate_ratio_payload(progress, {
        no: {"name": names.get(no) or person.display_name, "dimission": (getattr(person, "live_employment_status", None) or getattr(person, "employment_status", None)) == "离职"}
        for no, person in people.items()
    }, avatar_bindings=avatar_bindings)
    if not completed:
        await hydrate_avatar_bindings(db, avatar_bindings)
        return payload
    events = (await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == project.cycle_ref,
        PerformanceAuditEvent.employee_no == employee_no,
        PerformanceAuditEvent.subject_ref.in_([str(task.handler_ref) for task in completed]),
        PerformanceAuditEvent.event_type.in_(["REVIEWER_360_INVITED", "REVIEWER_360_VOLUNTEERED", "REVIEWER_360_REVOKED", "REVIEWER_360_VOLUNTARY_GIVEUP"]),
    ).order_by(PerformanceAuditEvent.event_at, PerformanceAuditEvent.id))).scalars().all()
    sources = {}
    for event in sorted(events, key=lambda item: (item.event_at, item.id)):
        after = event.after_state or {}
        if str(after.get("project_id")) != str(project.id) or after.get("node_id") != node.node_id:
            continue
        sources[str(event.subject_ref)] = event
    for task in completed:
        schema, answers = project_reference_content(template, relation, task.answers or {})
        if schema:
            reviewer_no = str(task.handler_ref)
            person = people.get(reviewer_no)
            reviewer = {"employee_no": reviewer_no, "display_name": names.get(reviewer_no) or reviewer_no}
            metadata = {
                "relationship": _reviewer_360_relationship(employee_no, reviewer_no, people),
                "department": organization_leaf(person) if person is not None else None,
                "job_sequence": format_job_sequence(getattr(person, "job_family", None), getattr(person, "job_category", None)),
                "source_label": _reviewer_360_source(task, sources.get(reviewer_no), employee_no, people),
            }
            reviewer.update({key: value for key, value in metadata.items() if value})
            if person is not None:
                avatar_bindings.append((reviewer, reviewer_no, ""))
            payload["reviewers"].append({
                "task_id": task.id, "reviewer": reviewer,
                "form_schema": schema, "answers": answers,
            })
    await hydrate_avatar_bindings(db, avatar_bindings)
    return payload


async def _reference_task_can_fill(task, node, project, context, db):
    if (context is None or getattr(task, "revoked_at", None) is not None
            or task.status != "pending" or _task_completed(task) or _calibration_completed(task)):
        return False
    overdue_allowed = await _task_overdue_submission_allowed(task, node, db)
    editable, submit_allowed = _self_summary_state(task, *_task_window(task, node, project), overdue_allowed)
    if not editable or not submit_allowed or await _final_result_locked(task, node, db):
        return False
    if task.task_kind in {"reviewer_360_invite", "reviewer_360_confirm"}:
        from app.performance.reviewer_360_task_service import previous_ready
        if not await previous_ready(db, task, node):
            return False
    try:
        await _self_summary_task(task.id, context, db, task.task_kind)
        actor = await resolve_trusted_performance_actor(db, context,
            cycle_ref=None if task.task_kind == "result_reconsideration" else task.cycle_ref,
            require_employee_identity=True)
    except PerformanceIdentityMappingNotFound:
        return False
    except HTTPException as exc:
        if exc.status_code in {403, 404, 422}:
            return False
        raise
    return actor.actor_type == "EMPLOYEE" and await _task_edit_allowed(db, task, actor.actor_ref)


async def _node_reference_tabs(
    task: PerformanceNodeTask,
    node: PerformanceProjectNodeSnapshot,
    project: PerformanceProject,
    actor_ref: str,
    db: AsyncSession,
    template: dict,
    references: list[str],
    *,
    view=None,
    tab=None,
    context=None,
) -> list[dict]:
    """引用其他环节内容的参考页签。"""
    node_rows = (await db.execute(
        select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
            PerformanceProjectNodeSnapshot.node_id.in_(references),
        )
    )).scalars().all()
    nodes_by_id = {item.node_id: item for item in node_rows}
    from app.performance.member_reminders import can_remind_member

    result: list[dict] = []
    for reference_node_id in references:
        reference_node = nodes_by_id.get(reference_node_id)
        if reference_node is None:
            continue
        source_task = await _reference_source_tasks(project, task.member_snapshot_id, task.target_employee_no, reference_node, db)
        source = next((item for item in source_task if _task_completed(item)), None) or (source_task[0] if source_task else None)
        status = _reference_status(source, reference_node, project)
        completed = status == "completed"
        relation = _viewable_node_reference(template, reference_node_id) or {}
        content_loaded = view != "drawer" or tab == f"reference-{reference_node.node_id}"
        reference_template = (reference_node.config or {}).get("template") or {}
        reviewer_reference = _is_reviewer_360_reference(reference_template)
        if view == "edit" and tab != f"reference-{reference_node.node_id}":
            result.append({
                "key": f"reference-{reference_node.node_id}", "node_id": reference_node.node_id,
                "node_name": (relation.get("reference_settings") or {}).get("page_name") or reference_node.name,
                "kind": "reviewer_360" if reviewer_reference else "node", "content_loaded": False,
                "task_id": source.id if source and not reviewer_reference else None,
                "employee_no": task.target_employee_no, "status": status, "form_schema": [], "answers": {}, "can_remind": False,
            })
            continue
        if reviewer_reference:
            deadline = _task_window(source, reference_node, project)[1] if source else _parse_time((_node_timing(project, reference_node) or {}).get("end_at"))
            feedback = await _reviewer_360_reference(project, task.member_snapshot_id, task.target_employee_no, reference_node, source_task, relation, db, content_loaded=content_loaded, viewer_ref=actor_ref)
            result.append({
                "key": f"reference-{reference_node.node_id}", "node_id": reference_node.node_id,
                "node_name": (relation.get("reference_settings") or {}).get("page_name") or reference_node.name,
                "task_id": None, "task_kind": None, "project_id": project.id, "phase_id": None,
                "employee_no": task.target_employee_no, "status": status, "deadline_at": deadline,
                "submitted_at": None, "form_schema": [], "answers": {}, "can_fill": False,
                "can_remind": bool(source_task and context is not None and await can_remind_member(
                    project, task.target_employee_no, context, db, source_task_id=task.id,
                    node_id=reference_node.node_id, target_kind="reviewer_360")),
                "content_loaded": content_loaded,
                **feedback,
            })
            continue
        can_fill, can_remind = False, False
        from_calibration_result = task.task_kind == "calibration" and reference_template.get("include_final_result")
        for candidate in (() if from_calibration_result else source_task):
            if await _reference_task_can_fill(candidate, reference_node, project, context, db):
                source, can_fill = candidate, True
                break
        if not can_fill and context is not None:
            for candidate in source_task:
                if (_task_completed(candidate) or _calibration_completed(candidate)
                        or await _final_result_locked(candidate, reference_node, db)):
                    continue
                if await can_remind_member(project, candidate.target_employee_no, context, db,
                        source_task_id=task.id, node_id=reference_node.node_id, task_id=candidate.id):
                    source, can_remind = candidate, True
                    break
        status = _reference_status(source, reference_node, project)
        completed = status == "completed"
        final_locked = source is not None and await _final_result_locked(source, reference_node, db)
        if content_loaded and source is not None and (completed or final_locked):
            _, visible_answers = await _task_visible_content(source, reference_node, db)
            source_template = await _self_summary_template(source, reference_node, db)
            schema, visible_answers = project_reference_content(source_template, relation, visible_answers)
        else:
            schema, visible_answers = [], {}
        # 参考内容展示名优先使用引用视图自身的页面名称（reference_settings.page_name），
        # 未配置时回退到来源环节名称，与配置态保持一致。
        if content_loaded and source is not None and (completed or final_locked):
            _, comparison = await comparison_service.evaluate_task(db, source, reference_node, project, viewer_template=template, include_history=True)
        else:
            comparison = None
        reference_page_name = str((relation.get("reference_settings") or {}).get("page_name") or "").strip()
        history = await _final_result_history(
            project, task.member_snapshot_id, task.target_employee_no, schema, db, final_node_id=reference_node.id,
        ) if reference_template.get("include_final_result") else []
        result.append({
            "comparison": comparison,
            **({"result_history": history} if history else {}),
            "key": f"reference-{reference_node.node_id}",
            "node_id": reference_node.node_id,
            "node_name": reference_page_name or reference_node.name,
            "task_id": source.id if source is not None else None,
            "task_kind": source.task_kind if source is not None else None,
            "project_id": source.project_id if source is not None else project.id,
            "phase_id": getattr(source, "phase_id", None),
            "employee_no": source.target_employee_no if source is not None else task.target_employee_no,
            "status": status,
            "submitted_at": source.submitted_at if completed and source is not None else None,
            "final_result_locked": final_locked,
            "form_schema": schema,
            "answers": visible_answers,
            "content_loaded": content_loaded,
            "can_fill": can_fill,
            "can_remind": can_remind,
        })
    return result


async def _effective_member_result(project_id, cycle_ref, snapshot_id, employee_no, db, *, nodes=None, tasks=None, before_calibration=None, member=None, include_final_node=False):
    from app.performance.result_service import resolve_effective_result
    if nodes is None:
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project_id,
        ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    if tasks is None:
        tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project_id,
            PerformanceNodeTask.cycle_ref == cycle_ref,
            PerformanceNodeTask.member_snapshot_id == snapshot_id,
            PerformanceNodeTask.target_employee_no == employee_no,
            PerformanceNodeTask.revoked_at.is_(None),
        ).order_by(PerformanceNodeTask.id))).scalars().all())
    tasks = [item for item in tasks if getattr(item, "project_id", project_id) == project_id and getattr(item, "cycle_ref", cycle_ref) == cycle_ref
             and getattr(item, "member_snapshot_id", snapshot_id) == snapshot_id and getattr(item, "target_employee_no", employee_no) == employee_no
             and getattr(item, "revoked_at", None) is None]
    appeal = None
    shared_state = None
    if member is None and hasattr(db, "scalar"):
        member = await db.scalar(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == snapshot_id,
            PerformanceProjectMember.employee_no == employee_no,
        ))
    if member is not None:
        shared_state = getattr(member, "shared_result_state", None)
    if before_calibration is None and any(getattr(item, "task_kind", None) == "result_reconsideration" for item in tasks):
        appeal = await db.scalar(select(PerformanceResultReconsideration).where(
            PerformanceResultReconsideration.project_id == project_id,
            PerformanceResultReconsideration.member_snapshot_id == snapshot_id,
            PerformanceResultReconsideration.employee_no == employee_no,
            PerformanceResultReconsideration.withdrawn_at.is_(None),
        ))
    result = resolve_effective_result(nodes, tasks, appeal, before_calibration=before_calibration, shared_state=shared_state)
    if include_final_node:
        result["final_node"] = _final_result_snapshot(nodes)
    return result


async def _effective_project_results(project, nodes, tasks, db, *, members=None, require_final=False, include_appeal=False):
    from app.performance.result_service import resolve_effective_result
    if not require_final and not any(((node.config or {}).get("template") or {}).get("include_final_result") for node in nodes):
        return {}
    grouped = {}
    for task in tasks:
        if getattr(task, "project_id", project.id) == project.id and getattr(task, "cycle_ref", project.cycle_ref) == project.cycle_ref and getattr(task, "revoked_at", None) is None:
            grouped.setdefault((task.member_snapshot_id, task.target_employee_no), []).append(task)
    appeals = {}
    appeal_keys = {key for key, values in grouped.items() if any(getattr(task, "task_kind", None) == "result_reconsideration" for task in values)}
    if appeal_keys:
        rows = list((await db.execute(select(PerformanceResultReconsideration).where(
            PerformanceResultReconsideration.project_id == project.id,
            tuple_(PerformanceResultReconsideration.member_snapshot_id, PerformanceResultReconsideration.employee_no).in_(sorted(appeal_keys)),
            PerformanceResultReconsideration.withdrawn_at.is_(None),
        ))).scalars().all())
        appeals = {(row.member_snapshot_id, row.employee_no): row for row in rows}
    if members is None:
        members = list((await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id.in_({key[0] for key in grouped}),
            PerformanceProjectMember.employee_no.in_({key[1] for key in grouped}),
        ))).scalars().all()) if grouped and any(isinstance(task, PerformanceNodeTask) for task in tasks) else []
    states = {(member.snapshot_id, member.employee_no): getattr(member, "shared_result_state", None) for member in members}
    result = {key: resolve_effective_result(nodes, values, appeals.get(key), shared_state=states.get(key)) for key, values in grouped.items()}
    if include_appeal:
        for key, appeal in appeals.items():
            result[key]["appeal"] = appeal
    return result


async def _final_result_locked(task, node, db):
    if not ((node.config or {}).get("template") or {}).get("include_final_result"):
        return False
    return bool(await db.scalar(select(PerformanceNodeTask.id).where(
        PerformanceNodeTask.project_id == task.project_id,
        PerformanceNodeTask.cycle_ref == task.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id,
        PerformanceNodeTask.target_employee_no == task.target_employee_no,
        PerformanceNodeTask.task_kind == "calibration",
        PerformanceNodeTask.revoked_at.is_(None),
        PerformanceNodeTask.calibration_completed_at.is_not(None),
    ).limit(1)))


def _calibration_source_projection(schema, source_schema, answers):
    source_sections = {section["id"]: section for section in source_schema}
    for section in schema:
        source = source_sections.get(section["id"])
        if source is None or bool(section.get("allow_multiple")) != bool(source.get("allow_multiple")):
            if section["fields"]:
                raise HTTPException(409, "CALIBRATION_SOURCE_CONFLICT")
            continue
        source_fields = {field["id"]: field for field in source["fields"]}
        for field in section["fields"]:
            other = source_fields.get(field["id"])
            if other is None or any(field.get(key) != other.get(key) for key in ("type", "allow_unknown")) or {str(option["id"]) for option in field.get("options") or []} != {str(option["id"]) for option in other.get("options") or []}:
                raise HTTPException(409, "CALIBRATION_SOURCE_CONFLICT")
    projected = project_self_summary_answers(schema, answers, include_readonly=True)
    for section in schema:
        for field in section["fields"]:
            if field["id"] in answers and answers[field["id"]] in (None, ""):
                projected[field["id"]] = answers[field["id"]]
    return projected


async def _calibration_source_answers(task, node, schema, db, *, result_context=None):
    phases = ((node.config or {}).get("calibration") or {}).get("phases") or []
    phase_ids = [phase["phase_id"] for phase in phases]
    if task.phase_id not in phase_ids:
        raise HTTPException(409, "CALIBRATION_SOURCE_NOT_READY")
    if result_context is None:
        tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == task.project_id,
            PerformanceNodeTask.cycle_ref == task.cycle_ref,
            PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id,
            PerformanceNodeTask.target_employee_no == task.target_employee_no,
            PerformanceNodeTask.revoked_at.is_(None),
        ).order_by(PerformanceNodeTask.id))).scalars().all())
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == task.project_id,
        ))).scalars().all())
        result = await _effective_member_result(task.project_id, task.cycle_ref, task.member_snapshot_id,
            task.target_employee_no, db, nodes=nodes, tasks=tasks, before_calibration=(node.id, task.phase_id))
    else:
        from app.performance.result_service import resolve_effective_result
        nodes, grouped, members = result_context
        key = (task.member_snapshot_id, task.target_employee_no)
        result = resolve_effective_result(nodes, grouped.get(key, []), before_calibration=(node.id, task.phase_id),
            shared_state=getattr(members.get(key), "shared_result_state", None))
    final = _final_result_snapshot(nodes)
    if final is None:
        raise HTTPException(409, "CALIBRATION_SOURCE_CONFLICT")
    source_schema = build_self_summary_schema((final.config or {}).get("template") or {})
    return result["source_tasks"], _calibration_source_projection(schema, source_schema, result["answers"])


async def _calibration_answers(task, node, schema, db, *, submission_sources=None, result_context=None):
    source_options = {"result_context": result_context} if result_context is not None else {}
    current = project_self_summary_answers(schema, task.answers or {}, include_readonly=True)
    for section in schema:
        for field in section["fields"]:
            if field["id"] in (task.answers or {}) and (task.answers[field["id"]] is None or task.answers[field["id"]] == ""):
                current[field["id"]] = task.answers[field["id"]]
    saved = task.submitted_at is not None or task.answer_version > 1 and bool(task.answers)
    missing_readonly = {field["id"] for section in schema for field in section["fields"] if field.get("readonly") and field["id"] not in (task.answers or {})}
    if saved and not missing_readonly:
        if submission_sources is not None:
            if task.status == "completed" and task.submitted_at is not None:
                submission_sources.append(task)
            else:
                try:
                    sources, _ = await _calibration_source_answers(task, node, schema, db, **source_options)
                except HTTPException as error:
                    if error.status_code != 409 or error.detail not in {"CALIBRATION_SOURCE_NOT_READY", "CALIBRATION_SOURCE_CONFLICT"}:
                        raise
                else:
                    submission_sources.extend(sources)
        return current
    sources, sourced = await _calibration_source_answers(task, node, schema, db, **source_options)
    if submission_sources is not None:
        submission_sources.extend([task] if task.status == "completed" and task.submitted_at is not None else sources)
    return {**{key: value for key, value in sourced.items() if key in missing_readonly}, **current} if saved else {**sourced, **current}


async def _calibration_answer_submissions(task, sources, db):
    sources = sorted({candidate.id: candidate for candidate in sources}.values(), key=lambda candidate: candidate.id)
    if not sources or any(candidate.status != "completed" or candidate.submitted_at is None for candidate in sources):
        return []
    events = list((await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == task.cycle_ref,
        PerformanceAuditEvent.employee_no == task.target_employee_no,
        PerformanceAuditEvent.subject_type == "PERFORMANCE_NODE_TASK",
        PerformanceAuditEvent.subject_ref.in_([str(candidate.id) for candidate in sources]),
        PerformanceAuditEvent.event_type.in_(["PERFORMANCE_TASK_SUBMITTED", "CALIBRATION_ADJUSTED"]),
    ).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc()))).scalars().all())
    by_task = {}
    for event in events:
        by_task.setdefault(str(event.subject_ref), event)
    actors = []
    for source in sources:
        event = by_task.get(str(source.id))
        actor_ref = source.handler_ref if event is None else None
        if event is not None:
            expected = "CALIBRATION_ADJUSTED" if source.task_kind == "calibration" else "PERFORMANCE_TASK_SUBMITTED"
            after = event.after_state or {}
            if event.event_type != expected or after.get("project_id", task.project_id) != task.project_id:
                continue
            switch = after.get("identity_switch") or {}
            if event.actor_type == "EMPLOYEE":
                actor_ref = event.actor_ref
            elif switch.get("business_actor_type") == "EMPLOYEE":
                actor_ref = switch.get("business_actor_ref")
        if actor_ref:
            actors.append((str(actor_ref), source.submitted_at))
    if not actors:
        return []
    people = list((await db.execute(select(PerformanceAuthorizationSnapshotPerson).join(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
    ).where(
        PerformanceProjectMemberSnapshot.id == task.member_snapshot_id,
        PerformanceProjectMemberSnapshot.project_id == task.project_id,
        PerformanceAuthorizationSnapshotPerson.employee_no.in_([actor_ref for actor_ref, _ in actors]),
    ))).scalars().all())
    names = {person.employee_no: person.display_name for person in people if person.display_name and person.display_name.strip()}
    return [{"display_name": names[actor_ref], "submitted_at": submitted_at} for actor_ref, submitted_at in dict.fromkeys(actors) if actor_ref in names]


def _has_formal_result(result):
    return bool(result["source_tasks"] or (result.get("shared_state") or {}).get("submitted_at"))


async def _shared_answer_submissions(task, result, db):
    state = result.get("shared_state")
    if not state or not state.get("source_actor_ref"):
        sources = result.get("source_tasks") or []
        if not sources:
            return []
        latest = max(sources, key=lambda candidate: (candidate.submitted_at, candidate.id))
        return await _calibration_answer_submissions(task, [latest], db)
    if state.get("source_actor_type") != "EMPLOYEE" or not state.get("submitted_at"):
        return []
    person = await db.scalar(select(PerformanceAuthorizationSnapshotPerson).join(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
    ).where(PerformanceProjectMemberSnapshot.id == task.member_snapshot_id,
            PerformanceProjectMemberSnapshot.project_id == task.project_id,
            PerformanceAuthorizationSnapshotPerson.employee_no == state["source_actor_ref"]))
    return [{"display_name": person.display_name, "submitted_at": state["submitted_at"]}] if person and getattr(person, "display_name", None) else []


async def _task_visible_content(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, db: AsyncSession, *, filling: bool = False, submission_sources=None, result_context=None, template=None) -> tuple[list[dict], dict]:
    result_options = {}
    if result_context is not None:
        context_nodes, context_tasks, context_member = result_context
        result_options = {"nodes": context_nodes, "tasks": context_tasks, "member": context_member}
    if getattr(task, "task_kind", None) == "result_reconsideration":
        from app.performance.reconsideration_service import reconsideration_for_task
        from app.performance.reconsideration_result_service import task_result, submitted_answers
        appeal = await reconsideration_for_task(db, task)
        schema, _baseline = task_result(appeal, node, filling=filling)
        return schema, submitted_answers(appeal.result_snapshot, task.answers)
    template = template if template is not None else await _self_summary_template(task, node, db)
    schema = build_self_summary_schema(template, include_prompts=True, filling=filling)
    if getattr(task, "task_kind", None) in {"reviewer_360_invite", "reviewer_360_confirm"}:
        from app.performance import reviewer_360_task_service as reviewer_tasks
        project = await db.get(PerformanceProject, task.project_id)
        roster = await reviewer_tasks.roster(db, task, node, project, editable=filling, snapshot=task.submitted_at is not None and not filling)
        return [reviewer_tasks.schema_section(roster), *schema], project_self_summary_answers(schema, task.answers or {})
    result = None
    if isinstance(task, PerformanceNodeTask) and shared_results.participates(task, node):
        result = await _effective_member_result(task.project_id, task.cycle_ref, task.member_snapshot_id, task.target_employee_no, db, **result_options)
        if result.get("shared_state") is not None:
            if submission_sources is not None:
                submission_sources.extend(result["source_tasks"])
            return schema, _calibration_source_projection(schema, schema, result["answers"])
    if getattr(node, "node_type", None) == "calibration":
        calibration_options = {}
        if result_context is not None:
            calibration_options["result_context"] = (context_nodes, {(task.member_snapshot_id, task.target_employee_no): context_tasks}, {(task.member_snapshot_id, task.target_employee_no): context_member})
        return schema, await _calibration_answers(task, node, schema, db, submission_sources=submission_sources, **calibration_options)
    if ((node.config or {}).get("template") or {}).get("include_final_result"):
        if result is None:
            result = await _effective_member_result(task.project_id, task.cycle_ref, task.member_snapshot_id, task.target_employee_no, db, **result_options)
        if result["calibrated"] or result["source_kind"] == "result_reconsideration":
            return schema, _calibration_source_projection(schema, schema, result["answers"])
    answers = project_self_summary_answers(schema, task.answers or {})
    readonly_sections = [section for section in schema if any(field.get("readonly") for field in section["fields"])]
    if not readonly_sections or node.node_type != "evaluation":
        return schema, answers
    sources = (await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == task.project_id,
        PerformanceProjectNodeSnapshot.node_type == "work_summary",
    ))).scalars().all()
    if len(sources) != 1:
        return schema, answers
    source_node = sources[0]
    candidates = (await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == task.project_id,
        PerformanceNodeTask.cycle_ref == task.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id,
        PerformanceNodeTask.node_snapshot_id == source_node.id,
        PerformanceNodeTask.target_employee_no == task.target_employee_no,
        PerformanceNodeTask.task_kind == "work_summary",
    ))).scalars().all()
    if len(candidates) != 1 or candidates[0].status != "completed" or candidates[0].submitted_at is None:
        return schema, answers
    source_task = candidates[0]
    source_schema = build_self_summary_schema(await _self_summary_template(source_task, source_node, db))
    source_by_id = {section["id"]: section for section in source_schema}
    for section in readonly_sections:
        source_section = source_by_id.get(section["id"])
        if source_section is None:
            continue
        source_fields = {field["id"]: field for field in source_section["fields"] if not field.get("readonly")}
        for field in section["fields"]:
            source_field = source_fields.get(field["id"])
            if not field.get("readonly") or source_field is None or source_field["type"] != field["type"]:
                continue
            if bool(section.get("allow_multiple")) != bool(source_section.get("allow_multiple")):
                continue
            if {str(option["id"]) for option in field.get("options") or []} != {str(option["id"]) for option in source_field.get("options") or []}:
                continue
            source_answers = project_self_summary_answers([{**section, "fields": [field]}], source_task.answers or {}, include_readonly=True)
            answers.update(source_answers)
    return schema, answers


async def _template_task_detail(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, context: PerformanceAccessContext, db: AsyncSession, *, view=None, tab=None, defer_references=False):
    project = await db.get(PerformanceProject, task.project_id)
    available_at, due_at = _task_window(task, node, project)
    reviewer_task = task.task_kind in {"reviewer_360_invite", "reviewer_360_confirm"}
    if reviewer_task and (project is None or project.status != PROJECT_STATUS_STARTED or project.cycle_ref != task.cycle_ref):
        raise HTTPException(404, "PROJECT_NOT_FOUND")
    overdue_allowed = await _task_overdue_submission_allowed(task, node, db)
    editable, submit_allowed = _self_summary_state(task, available_at, due_at, overdue_allowed)
    final_result_locked = await _final_result_locked(task, node, db)
    if final_result_locked:
        editable, submit_allowed = False, False
    submission_sources = []
    content_options = {"submission_sources": submission_sources} if task.task_kind == "calibration" else {}
    current_template = (node.config or {}).get("template") or {}
    current_role_code = node_role_code({"node_type": getattr(node, "node_type", task.task_kind), **current_template})
    manager_evaluation = task.task_kind == "evaluation" and current_role_code in MANAGER_ROLE_CODES
    locked_manager_evaluation = final_result_locked and manager_evaluation
    manager_read_body = manager_evaluation and (view == "drawer" or locked_manager_evaluation)
    if reviewer_task:
        from app.performance.reviewer_360_task_service import previous_ready
        if not await previous_ready(db, task, node):
            editable, submit_allowed = False, False
    if view == "draft-check":
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=None if task.task_kind == "result_reconsideration" else task.cycle_ref, require_employee_identity=True)
        actor_ref = str(actor.actor_ref)
        if not await _task_edit_allowed(db, task, actor_ref):
            editable, submit_allowed = False, False
        has_draft = False
        if editable and submit_allowed:
            if shared_results.participates(task, node):
                has_draft = (shared_results.private_draft(task, actor_ref) or {}).get("answers") is not None
            else:
                has_draft = task.draft_answers is not None
            if not has_draft and ((task.comparison_state or {}).get("actor_drafts") or {}).get(actor_ref):
                _, answers = await _task_visible_content(task, node, db, filling=True)
                _, comparison = await comparison_service.evaluate_task(db, task, node, project, answers, include_history=True)
                draft = comparison_service.actor_draft_projection(task, actor_ref, comparison)
                has_draft = bool(draft["draft_comparison_reasons"]) or draft["draft_diff_reason"] is not None
        return {"task_id": task.id, "task_kind": task.task_kind, "version": task.answer_version, "has_draft": has_draft,
                "editable": editable, "submit_allowed": submit_allowed, "final_result_locked": final_result_locked}
    if reviewer_task:
        schema = build_self_summary_schema(await _self_summary_template(task, node, db), include_prompts=True, filling=editable and submit_allowed and (task.submitted_at is None or view == "edit"))
        answers = project_self_summary_answers(schema, task.answers or {})
    else:
        schema, answers = ([], {}) if manager_read_body else await _task_visible_content(task, node, db, filling=editable and submit_allowed, **content_options)
    effective = None
    calibration_final = None
    if task.task_kind == "calibration":
        effective = await _effective_member_result(task.project_id, task.cycle_ref, task.member_snapshot_id, task.target_employee_no, db, include_final_node=True)
        calibration_final = effective.get("final_node")
        if effective["calibrated"] or effective["source_kind"] == "result_reconsideration":
            answers = _calibration_source_projection(schema, schema, effective["answers"])
            submission_sources = effective["source_tasks"]
    answer_submissions = await _calibration_answer_submissions(task, submission_sources, db) if task.task_kind == "calibration" else []
    member = await db.scalar(select(PerformanceProjectMember).where(
        PerformanceProjectMember.snapshot_id == task.member_snapshot_id,
        PerformanceProjectMember.employee_no == task.target_employee_no,
    ))
    supervisor_names = await _snapshot_supervisor_names(db, [member]) if member else {}
    direct_supervisor_name = supervisor_names.get(
        (member.snapshot_id, getattr(member, "direct_supervisor_employee_no", None))
    ) if member else None
    try:
        actor = await resolve_trusted_performance_actor(db, context)
        actor_ref = str(actor.actor_ref)
    except (AttributeError, AssertionError, IndexError):
        actor_ref = str(getattr(task, "handler_ref", context.subject_id))
        actor = SimpleNamespace(actor_type=context.subject_type, actor_ref=actor_ref)
    if isinstance(task, PerformanceNodeTask) and not await _task_edit_allowed(db, task, actor_ref):
        editable, submit_allowed = False, False
    can_giveup = False
    if (
        isinstance(task, PerformanceNodeTask)
        and task.task_kind == "evaluation"
        and node_role_code({"node_type": getattr(node, "node_type", task.task_kind), **((node.config or {}).get("template") or {})}) == ROLE_REVIEWER_360
        and not (task.submitted_at is not None or task.status == "completed")
        and getattr(task, "revoked_at", None) is None
    ):
        can_giveup = getattr(task, "source_type", None) == "VOLUNTARY"
    visibility_role = await resolve_subject_visibility_role(db, context, actor_ref, member, node, project)
    visible_fields = (await load_subject_visibility_rules(db))[visibility_role]
    reconsideration_reason = None
    show_result_and_modify = None
    keep_result = None
    reconsideration_closed = False
    if getattr(task, "task_kind", None) == "result_reconsideration":
        from app.performance.reconsideration_service import reconsideration_for_task
        appeal = await reconsideration_for_task(db, task)
        reconsideration_reason = appeal.reason
        reconsideration_closed = not editable
        template = ((node.config or {}).get("template") or {})
        show_result_and_modify = bool(template.get("show_result_and_modify", True))
        keep_result = ((getattr(task, "draft_answers", None) or {}).get("keep_result") or (task.answers or {}).get("keep_result") or "change") if show_result_and_modify else "keep"
    management_detail = None
    if manager_evaluation and task.submitted_at is not None:
        answer_submissions = await _calibration_answer_submissions(task, [task], db)
    deferred_edit = view == "edit" and (defer_references or bool(tab))
    needs_management_detail = (
        manager_evaluation and (not deferred_edit or final_result_locked)
        or view == "drawer" and task.task_kind in {"result_communication", "result_reconsideration"}
    )
    if member is not None and needs_management_detail:
        # 评估人（handler）视角：复用被评估人管理详情（management_tabs/stage_views），
        # 成员已由 _self_summary_task 的 handler 授权保证可见，跳过管理范围检查；
        # 可见性沿用本环节 resolve_subject_visibility_role 的结果（leader 等）。
        management_detail = await _project_member_detail(
            project, task.target_employee_no, context, db,
            root_review_id=member.id, skip_scope=True, visibility_role=visibility_role,
            reference_node_id=node.node_id, source_task_id=task.id,
            **({"task_drawer_source": task} if (
                view == "drawer" and task.task_kind == "result_communication"
                or manager_read_body and current_template.get("include_final_result")
            ) else {}),
            **({"view": "drawer", "tab": tab if view == "drawer" else None, "keep_configured_360": manager_evaluation}
               if view == "drawer" or locked_manager_evaluation else {}),
        )
    locked_tab = next((item for item in (management_detail or {}).get("management_tabs", []) if item["node_id"] == node.node_id), None) if locked_manager_evaluation else None
    reconsideration_detail = None
    if task.task_kind == "result_reconsideration":
        if management_detail is not None:
            reconsideration_detail = next((item.get("reconsideration") for item in management_detail.get("management_tabs", []) if item["node_id"] == node.node_id), None)
        elif member is not None:
            from app.performance.reconsideration_service import reconsideration_tasks
            related = await reconsideration_tasks(db, appeal)
            reconsideration_detail, _ = await _reconsideration_detail(project, member, node, related, context, actor, db, source_task_id=task.id)
        if reconsideration_detail is not None:
            answer_submissions = [{"display_name": reconsideration_detail["submitted_by"], "submitted_at": reconsideration_detail["submitted_at"]}] if reconsideration_detail["submitted_by"] and reconsideration_detail["submitted_at"] else []
    if manager_read_body:
        if management_detail is None:
            schema, answers = await _task_visible_content(task, node, db, filling=editable and submit_allowed)
        else:
            schema, answers = management_detail["form_schema"], management_detail["answers"]
    reviewer_360 = None
    if reviewer_task:
        from app.performance import reviewer_360_task_service as reviewer_tasks
        reviewer_360 = await reviewer_tasks.roster(db, task, node, project, editable=editable and (task.submitted_at is None or view == "edit"), snapshot=task.submitted_at is not None and view != "edit", actor_ref=actor_ref)
        schema = [reviewer_tasks.schema_section(reviewer_360), *[section for section in schema if section.get("id") != "reviewer-360"]]
        answer_submissions = await reviewer_tasks.submissions(db, task, node)
    shared = isinstance(task, PerformanceNodeTask) and shared_results.participates(task, node)
    shared_state = getattr(member, "shared_result_state", None) if shared and member is not None else None
    draft_entry = shared_results.private_draft(task, actor_ref) if shared else None
    visible_draft = (draft_entry or {}).get("answers") if shared else getattr(task, "draft_answers", None)
    if shared:
        if effective is None:
            effective = await _effective_member_result(task.project_id, task.cycle_ref, task.member_snapshot_id, task.target_employee_no, db)
        answer_submissions = await _shared_answer_submissions(task, effective, db)
    calibration_result = None
    if calibration_final is not None:
        submitted = bool(effective["source_tasks"] or task.submitted_at or (effective.get("shared_state") or {}).get("submitted_at"))
        reminder_task_id = None
        if view == "drawer" and not submitted and project is not None:
            from app.performance.member_reminders import calibration_result_reminder_task_id
            reminder_task_id = await calibration_result_reminder_task_id(project, task, calibration_final, context, db)
        calibration_result = {
            "node_id": calibration_final.node_id,
            "node_name": calibration_final.name,
            "content_page_name": _task_content_page_name(calibration_final),
            "submitted": submitted,
            **({"status": "completed" if submitted else _reference_status(None, calibration_final, project),
                "task_id": reminder_task_id} if view == "drawer" else {}),
            "can_remind": reminder_task_id is not None,
        }
    if locked_tab is not None:
        comparison = locked_tab.get("comparison")
        answer_submissions = locked_tab.get("answer_submissions", [])
    elif isinstance(task, PerformanceNodeTask):
        comparison_answers = None if final_result_locked else visible_draft if visible_draft is not None else answers
        _, comparison = await comparison_service.evaluate_task(db, task, node, project, comparison_answers, include_history=True)
    else:
        comparison = None
    result_history = []
    result_node = calibration_final if task.task_kind == "calibration" else node if task.task_kind == "evaluation" and current_template.get("include_final_result") else None
    if locked_tab is not None:
        result_history = locked_tab.get("result_history", [])
    elif (result_node is not None and member is not None and project is not None and project.cycle_ref == task.cycle_ref
          and (management_detail is None or not manager_read_body) and current_role_code != ROLE_REVIEWER_360):
        result_history = await _final_result_history(
            project, task.member_snapshot_id, task.target_employee_no, schema, db, final_node_id=result_node.id,
        )
    draft_comparison = comparison_service.actor_draft_projection(task, actor_ref, None if final_result_locked else comparison)
    reference_tabs = [] if management_detail is not None and view == "drawer" else await _reference_tabs(
        task, node, project, actor_ref, db, context=context,
        **({"history_actor": actor} if member is not None else {}),
        **({"view": view, "tab": tab} if view == "drawer" or deferred_edit else {}),
    )
    if current_role_code == ROLE_LINE_MANAGER and task.task_kind == "evaluation" and project is not None:
        visible_feedback = [item for item in [*reference_tabs, *(management_detail or {}).get("management_tabs", [])]
                            if item.get("kind") == "reviewer_360" and item.get("evaluate_ratio") is not None]
        if visible_feedback:
            from app.performance.review_360_invites_router import authorize_manager_roster

            try:
                roster_node = await authorize_manager_roster(db, context, task, node, project)
            except HTTPException as exc:
                if exc.status_code not in {403, 404, 409}:
                    raise
            else:
                for item in visible_feedback:
                    if item["node_id"] == roster_node.node_id:
                        item["manager_roster_task_id"] = task.id
    payload = {
        "comparison": comparison,
        **({"reviewer_360": reviewer_360} if reviewer_task else {}),
        **draft_comparison,
        "result_version": (shared_state or {}).get("revision", 0) if shared else None,
        "draft_base_result_version": (draft_entry or {}).get("base_result_version") if shared and not final_result_locked else None,
        "reconsideration_reason": reconsideration_reason,
        "reconsideration_closed": reconsideration_closed,
        **({"reconsideration": reconsideration_detail} if task.task_kind == "result_reconsideration" else {}),
        "show_result_and_modify": show_result_and_modify,
        "keep_result": keep_result,
        "task_id": task.id,
        "project_id": task.project_id,
        "node_id": node.node_id,
        "return_view": "node" if task.task_kind == "work_summary" or node_role_code({"node_type": getattr(node, "node_type", task.task_kind), **((node.config or {}).get("template") or {})}) == ROLE_REVIEWEE else "drawer",
        "task_kind": task.task_kind,
        "executor_role_code": ((node.config or {}).get("template") or {}).get("executor_role_code"),
        "phase_id": getattr(task, "phase_id", "") or None,
        "entry_mode": _task_entry_mode(task),
        "node_name": node.name,
        "content_page_name": _task_content_page_name(node),
        **({"calibration_result": calibration_result} if calibration_result is not None else {}),
        **({"result_history": result_history} if result_history else {}),
        "deadline_at": due_at,
        "submitted_at": task.submitted_at,
        "editable": editable,
        "submit_allowed": submit_allowed,
        "final_result_locked": final_result_locked,
        "submission_count": 1 if task.submitted_at else 0,
        "version": task.answer_version,
        "can_giveup": can_giveup,
        "person": {
            "employee_no": task.target_employee_no,
            "display_name": member.display_name if member else task.target_employee_no,
            "department": organization_leaf(member) if member and "department" in visible_fields else None,
            "direct_supervisor_name": direct_supervisor_name if "direct_supervisor" in visible_fields else None,
            "visibility_role": visibility_role,
            "profile_fields": subject_profile_items(
                member,
                visible_fields,
                direct_supervisor_name=direct_supervisor_name,
            ),
        },
        "form_schema": schema,
        "answers": answers,
        **({"answer_submissions": answer_submissions} if shared or reviewer_task or task.task_kind in {"calibration", "result_reconsideration"} or manager_evaluation else {}),
        "has_draft": not final_result_locked and (visible_draft is not None or bool(draft_comparison["draft_comparison_reasons"]) or draft_comparison["draft_diff_reason"] is not None),
        "draft_answers": {} if final_result_locked else ({key: deepcopy(value) for key, value in (visible_draft or {}).items() if key == "keep_result" or any(field["id"] == key for section in schema for field in section.get("fields") or [])} if task.task_kind == "result_reconsideration" else project_self_summary_answers(schema, visible_draft or {})),
        "prompts": comparison_service.comparison_prompts(comparison),
        "calibration_notice": "绩效校准人修改评估内容后会产生修改记录" if task.task_kind == "calibration" else None,
        "reference_tabs": reference_tabs,
        **({
            key: management_detail[key]
            for key in ("management_tabs", "default_active_tab", "stage_views", "root_review_id", "opened_at", "opened_by", "opening_method", "cycle")
            if management_detail is not None and key in management_detail
        }),
    }
    avatar_bindings = []
    if management_detail is not None:
        payload["person"].update({k: v for k, v in management_detail.get("person", {}).items()
                                  if k in {"avatar_url", "avatar_fallback_text"}})
    elif member is not None:
        avatar_bindings.append((payload["person"], task.target_employee_no, ""))
    if reviewer_360 is not None:
        avatar_bindings.extend((person, person.get("employee_no"), "") for person in reviewer_360.get("items", ()))
    await hydrate_avatar_bindings(db, avatar_bindings)
    return payload


@router.get("/tasks/{task_id}/self-summary", dependencies=[Depends(okr_http_scope)])
async def get_self_summary(task_id: int, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None), view: Literal["draft-check"] | None = None):
    task_args = (task_id, context, db)
    if employee_no:
        task_args = (*task_args, "work_summary", employee_no)
    task, node = await _self_summary_task(*task_args)
    return await _template_task_detail(task, node, context, db, **({"view": view} if view else {}))


def _set_review_server_timing(response, **durations):
    if response is not None:
        response.headers["Server-Timing"] = ", ".join(f"{name};dur={elapsed * 1000:.1f}" for name, elapsed in durations.items())


@router.get("/tasks/{task_id}/template-task", dependencies=[Depends(okr_http_scope)])
async def get_template_task(task_id: int, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None), view: Literal["drawer", "edit", "draft-check"] | None = None, tab: str | None = Query(default=None, max_length=128), response: Response = None, defer_references: bool = False):
    started = perf_counter()
    task_args = (task_id, context, db, "evaluation")
    if employee_no:
        task_args = (*task_args, employee_no)
    task, node = await _self_summary_task(*task_args)
    authorized = perf_counter()
    detail = await _template_task_detail(task, node, context, db,
        **({"view": view, "tab": tab if isinstance(tab, str) else None} if view else {}),
        **({"defer_references": True} if view == "edit" and defer_references else {}))
    if view == "drawer" and isinstance(task, PerformanceNodeTask) and task.task_kind == "calibration":
        from app.performance.calibration_workspace_service import visible_adjusters

        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=task.cycle_ref, require_employee_identity=True)
        detail["calibration_adjusters"] = await visible_adjusters(db, task, node, str(actor.actor_ref)) if actor.actor_type == "EMPLOYEE" else []
    _set_review_server_timing(response, review_task_access=authorized - started, review_task_detail=perf_counter() - authorized)
    return detail


async def _lock_task_context(db, task, node, *, validate: bool = True):
    if isinstance(task, PerformanceNodeTask) and getattr(task, "cycle_ref", None):
        await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == task.cycle_ref).with_for_update().execution_options(populate_existing=True))
    project = await db.scalar(select(PerformanceProject).where(PerformanceProject.id == task.project_id).with_for_update().execution_options(populate_existing=True))
    await db.refresh(node)
    if task.task_kind == "result_reconsideration":
        from app.performance.reconsideration_service import reconsideration_for_task
        await db.refresh(task)
        await reconsideration_for_task(db, task, lock=True)
    await db.refresh(task, with_for_update=True)
    trace_stage("authorize")
    if validate and (getattr(task, "revoked_at", None) is not None or task.task_kind == "calibration" and not calibration_task_scope(task, node)):
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    return project


async def _shared_write_context(db, task, node):
    from app.performance.result_service import resolve_effective_result
    member = await shared_results.member_for_task(db, task)
    if member is None:
        raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND")
    state = getattr(member, "shared_result_state", None)
    if state is not None:
        return member, deepcopy(state)
    tasks = list((await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == task.project_id, PerformanceNodeTask.cycle_ref == task.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id,
        PerformanceNodeTask.target_employee_no == task.target_employee_no,
        PerformanceNodeTask.revoked_at.is_(None),
    ))).scalars().all())
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == task.project_id,
    ))).scalars().all())
    result = resolve_effective_result(nodes, tasks)
    checkpoints = {}
    for candidate in nodes:
        if candidate.node_type != "calibration":
            continue
        for phase in ((candidate.config or {}).get("calibration") or {}).get("phases") or []:
            previous = resolve_effective_result(nodes, tasks, before_calibration=(candidate.id, phase["phase_id"]))
            checkpoints[f"{candidate.id}:{phase['phase_id']}"] = shared_results.bootstrap(previous)
    return member, shared_results.bootstrap(result, checkpoints)


@router.post("/tasks/{task_id}/comparison/preview")
async def preview_task_comparison(task_id: int, payload: ComparisonPreviewPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None)):
    task, node = await _self_summary_task(task_id, context, db, "evaluation", employee_no)
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=task.cycle_ref, require_employee_identity=True)
    if not await _task_edit_allowed(db, task, actor.actor_ref):
        raise HTTPException(403, "TASK_AUTHORIZATION_READ_ONLY")
    if payload.version is not None and payload.version != task.answer_version:
        raise HTTPException(409, "VERSION_CONFLICT")
    project = await db.get(PerformanceProject, task.project_id)
    schema = build_self_summary_schema(await _self_summary_template(task, node, db))
    if shared_results.participates(task, node):
        member = await db.scalar(select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == task.member_snapshot_id, PerformanceProjectMember.employee_no == task.target_employee_no))
        state = getattr(member, "shared_result_state", None) or {}
        shared_results.require_revision(payload.result_version, state.get("revision", 0))
        answers = shared_results.merge_writable(schema, state.get("answers", {}), sanitize_self_summary_answers(schema, {**state.get("answers", {}), **payload.answers}))
    else:
        answers = sanitize_self_summary_answers(schema, payload.answers)
    _, comparison = await comparison_service.evaluate_task(db, task, node, project, answers)
    return {"comparison": comparison, "prompts": comparison_service.comparison_prompts(comparison)}


async def _prepare_task_comparison(db, task, node, project, answers, payload):
    internal, projected = await comparison_service.evaluate_task(db, task, node, project, answers)
    state = comparison_service.validate_submission(internal, projected, payload.diff_reason, payload.comparison_context, payload.comparison_reasons)
    if internal is not None:
        before = deepcopy(getattr(task, "comparison_state", None))
        task.comparison_state = comparison_service.merge_submission_state(before, state) if "groups" in state else {**state, **({"actor_drafts": deepcopy(before["actor_drafts"])} if before and before.get("actor_drafts") else {})}
        saved = {str(group["rule_id"]): group for group in comparison_service._grouped(state)}
        for result in (internal, projected):
            for group in comparison_service._grouped(result):
                group["reason"] = saved[str(group["rule_id"])]["reason"]
            if result is not None and "reason" in state:
                result["reason"] = state["reason"]
        return internal, projected, before
    return None, None, None


async def _enqueue_task_comparison(db, task, node, project, actor, comparison):
    if comparison is not None:
        from app.performance import comparison_notification_service
        formal, _ = await comparison_service.evaluate_task(db, task, node, project, all_formal=True)
        if formal is not None:
            requested = {str(group["rule_id"]): group for group in comparison_service._grouped(comparison)}
            formal_groups = comparison_service._grouped(formal)
            for group in formal_groups:
                local = requested.get(str(group["rule_id"]), comparison if "groups" not in comparison else {})
                group["reason"] = local.get("reason")
                previous_signature = local.get("previous_rating_signature")
                previous_sequence = local.get("event_sequence", 0) - (local.get("rating_signature") != previous_signature)
                group["previous_rating_signature"] = previous_signature
                group["event_sequence"] = previous_sequence + (group["rating_signature"] != previous_signature)
            stored = deepcopy(task.comparison_state)
            if len(formal_groups) == 1 and "groups" not in stored:
                group = formal_groups[0]
                stored.update(rating_signature=group["rating_signature"], previous_rating_signature=group["previous_rating_signature"], event_sequence=group["event_sequence"])
            else:
                saved = comparison_service._stored_groups(stored)
                for group in formal_groups:
                    saved[str(group["rule_id"])] = {**saved.get(str(group["rule_id"]), {}), "rating_signature": group["rating_signature"],
                                                     "previous_rating_signature": group["previous_rating_signature"], "event_sequence": group["event_sequence"]}
                stored["groups"] = saved
            task.comparison_state = stored
            for group in formal_groups:
                await comparison_notification_service.enqueue_notifications(db, task, node, project, actor, group)


async def _save_shared_task(task, node, payload, submit, actor, project, schema, db, *, context=None):
    member, state = await _shared_write_context(db, task, node)
    revision = state["revision"]
    draft = shared_results.private_draft(task, actor.actor_ref)
    if submit:
        shared_results.require_revision(payload.result_version, revision)
        if draft is not None and draft["base_result_version"] != revision:
            raise HTTPException(409, "SHARED_RESULT_VERSION_CONFLICT")
    else:
        if draft is None:
            shared_results.require_revision(payload.result_version, revision)
        elif payload.result_version != draft["base_result_version"]:
            raise HTTPException(409, "SHARED_RESULT_VERSION_CONFLICT")
    base = draft["answers"] if draft is not None and not submit else state["answers"]
    incoming = {**base, **payload.answers}
    sanitized = sanitize_self_summary_answers(schema, incoming)
    answers = shared_results.merge_writable(schema, state["answers"], sanitized)
    before_result, before_final = None, None
    first_submission = task.submitted_at is None if project is not None else False
    if submit:
        if project is not None and context is not None:
            from app.performance.notification_results import capture_final_result, capture_result
            before_result = await capture_result(db, project, task, context)
            before_final = await capture_final_result(db, project, task, node, actor=actor)
        for section, field, index, value in iter_self_summary_field_instances(schema, answers):
            if self_summary_instance_unknown(section, answers, index):
                continue
            if self_summary_field_requires_value(field, value) and self_summary_value_empty(field, value):
                raise HTTPException(400, {"code": "VALIDATION_FAILED", "field_id": field["id"]})
        comparison, projected_comparison, before_comparison = await _prepare_task_comparison(db, task, node, project, answers, payload)
        before = deepcopy(state)
        if comparison is not None:
            before["comparison"] = before_comparison
        state = shared_results.submit_result(member, task, node, schema, sanitized, actor, state)
        task.answers = _calibration_source_projection(schema, schema, state["answers"])
        task.submitted_at = datetime.fromisoformat(state["submitted_at"])
        task.completed_at = task.submitted_at
        task.status = "completed"
        comparison_service.set_actor_draft(task, actor.actor_ref, None)
        shared_results.set_private_draft(task, actor.actor_ref, None, revision)
        if task.task_kind == "calibration":
            finals = list((await db.execute(select(PerformanceNodeTask).join(
                PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
            ).where(PerformanceNodeTask.project_id == task.project_id,
                    PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id,
                    PerformanceNodeTask.target_employee_no == task.target_employee_no,
                    PerformanceNodeTask.revoked_at.is_(None), PerformanceNodeTask.task_kind == "evaluation",
                    PerformanceProjectNodeSnapshot.config["template"]["include_final_result"].as_boolean().is_(True),
            ))).scalars().all())
            for final_task in finals:
                final_task.status = "completed"
        event = "CALIBRATION_ADJUSTED" if task.task_kind == "calibration" else "PERFORMANCE_TASK_SUBMITTED"
    else:
        before = {"answers": (draft or {}).get("answers")}
        if {"diff_reason", "comparison_reasons"} & payload.model_fields_set:
            _, draft_comparison = await comparison_service.evaluate_task(db, task, node, project, answers)
            comparison_service.set_actor_draft(task, actor.actor_ref, payload.diff_reason, payload.comparison_context,
                comparison_reasons=payload.comparison_reasons, comparison=draft_comparison)
        base_revision = draft["base_result_version"] if draft is not None else revision
        shared_results.set_private_draft(task, actor.actor_ref, answers, base_revision)
        member.shared_result_state = state
        event = "CALIBRATION_DRAFT_SAVED" if task.task_kind == "calibration" else "PERFORMANCE_TASK_DRAFT_SAVED"
    task.answer_version += 1
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type=event, cycle_ref=task.cycle_ref, employee_no=task.target_employee_no,
        actor_type=actor.actor_type, actor_ref=actor.actor_ref, subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id),
        before_state=before, after_state={"project_id": task.project_id, "node_id": node.node_id,
            "phase_id": task.phase_id, "result_version": state["revision"],
            **({"shared_result_state": state, "comparison": task.comparison_state} if submit else {"draft_base_result_version": base_revision})},
    ))
    if submit:
        await _enqueue_task_comparison(db, task, node, project, actor, comparison)
    if submit and project is not None:
        if context is not None:
            from app.performance.notification_results import enqueue_final_result_change, enqueue_result_change
            await enqueue_result_change(db, project, task, context, before_result)
            await enqueue_final_result_change(db, project, task, node, actor, before_final)
            if task.task_kind == "calibration":
                from app.performance.notification_delegation import enqueue_calibration_result_change
                await enqueue_calibration_result_change(db, project, node, task, actor,
                    before["answers"], state["answers"], state["revision"])
            elif first_submission and _result_reference_kind(node) == "reviewer_360":
                from app.performance.notification_people import enqueue_late_feedback
                await enqueue_late_feedback(db, task, node, project, first_submission=True, actor_ref=actor.actor_ref)
        await _sync_automatic_openings(db, project)
    await db.commit()
    current_draft = shared_results.private_draft(task, actor.actor_ref)
    if not submit:
        _, projected_comparison = await comparison_service.evaluate_task(db, task, node, project, answers)
    return {"comparison": projected_comparison,
            **comparison_service.actor_draft_projection(task, actor.actor_ref, projected_comparison),
            "answers": _calibration_source_projection(schema, schema, state["answers"]),
            "has_draft": current_draft is not None, "draft_answers": project_self_summary_answers(schema, (current_draft or {}).get("answers") or {}),
            "version": task.answer_version, "result_version": state["revision"],
            "draft_base_result_version": (current_draft or {}).get("base_result_version"),
            "submitted_at": task.submitted_at, "editable": True, "submit_allowed": True,
            "answer_submissions": await _shared_answer_submissions(task, {"shared_state": state}, db)}


def _changed_answer_field_ids(writable_ids, before, after):
    missing = object()
    return sorted(key for key in writable_ids if before.get(key, missing) != after.get(key, missing))


async def _save_self_summary(task_id: int, payload: SelfSummaryAnswersPayload, submit: bool, context: PerformanceAccessContext, db: AsyncSession, task_kind: str = "work_summary", target_employee_no: str | None = None):
    task, node = await _self_summary_task(task_id, context, db, task_kind, target_employee_no)
    shared_tasks = []
    actor = SimpleNamespace(actor_type="EMPLOYEE" if context.effective_employee_no else context.subject_type, actor_ref=context.effective_employee_no or str(context.subject_id))
    if isinstance(task, PerformanceNodeTask):
        trusted = await resolve_trusted_performance_actor(db, context, cycle_ref=None if task.task_kind == "result_reconsideration" else task.cycle_ref, require_employee_identity=True)
        actor = trusted
        await _lock_task_context(db, task, node)
        if not await _task_edit_allowed(db, task, trusted.actor_ref):
            raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_READ_ONLY")
    if getattr(task, "task_kind", None) == "result_reconsideration":
        from app.performance.reconsideration_service import reconsideration_for_task, reconsideration_tasks
        appeal = await reconsideration_for_task(db, task, lock=True)
        shared_tasks = await reconsideration_tasks(db, appeal, lock=True)
    project = await db.get(PerformanceProject, task.project_id)
    if await _final_result_locked(task, node, db):
        raise HTTPException(409, "FINAL_RESULT_CALIBRATED")
    available_at, due_at = _task_window(task, node, project)
    overdue_allowed = await _task_overdue_submission_allowed(task, node, db)
    editable, submit_allowed = _self_summary_state(task, available_at, due_at, overdue_allowed)
    if not editable or (submit and not submit_allowed):
        raise HTTPException(status_code=409, detail="SUBMISSION_NOT_ALLOWED")
    if getattr(task, "task_kind", None) == "result_reconsideration" and payload.version is None:
        raise HTTPException(status_code=409, detail="VERSION_REQUIRED")
    if payload.version is not None and payload.version != task.answer_version:
        raise HTTPException(status_code=409, detail="VERSION_CONFLICT")
    if getattr(task, "task_kind", None) in {"reviewer_360_invite", "reviewer_360_confirm"}:
        from app.performance.reviewer_360_task_service import save_task
        return await save_task(db, task, node, project, actor, payload, submit)
    template = await _self_summary_template(task, node, db)
    reconsideration = getattr(task, "task_kind", None) == "result_reconsideration"
    if reconsideration:
        from app.performance.reconsideration_result_service import baseline_schema, prepare_decision
        schema = baseline_schema(appeal.result_snapshot)
    else:
        schema = build_self_summary_schema(template)
    if isinstance(task, PerformanceNodeTask) and shared_results.participates(task, node):
        return await _save_shared_task(task, node, payload, submit, actor, project, schema, db, context=context)
    current_draft = getattr(task, "draft_answers", None)
    calibration = getattr(task, "task_kind", None) == "calibration"
    trusted_answers = await _calibration_answers(task, node, schema, db) if calibration else task.answers or {}
    incoming_answers = ({**trusted_answers, **payload.answers} if calibration else payload.answers) if submit else {**(current_draft if current_draft is not None else trusted_answers), **payload.answers}
    answers = prepare_decision(appeal.result_snapshot, trusted_answers, current_draft, payload.answers, template.get("show_result_and_modify", True), submit) if reconsideration else sanitize_self_summary_answers(schema, incoming_answers)
    if calibration:
        answers = project_self_summary_answers(schema, answers)
    if not submit and {"diff_reason", "comparison_reasons"} & payload.model_fields_set:
        _, draft_comparison = await comparison_service.evaluate_task(db, task, node, project, answers)
        comparison_service.set_actor_draft(task, actor.actor_ref, payload.diff_reason, payload.comparison_context,
            comparison_reasons=payload.comparison_reasons, comparison=draft_comparison)
    if submit and not reconsideration:
        for section, field, index, value in iter_self_summary_field_instances(schema, answers):
            if self_summary_instance_unknown(section, answers, index):
                continue
            if self_summary_field_requires_value(field, value) and self_summary_value_empty(field, value):
                raise HTTPException(status_code=400, detail={"code": "VALIDATION_FAILED", "field_id": field["id"]})
    writable_ids = {field["id"] for section in schema for field in section["fields"] if not field.get("readonly")}
    if submit and calibration:
        _calibration_source_projection(schema, schema, {**{key: value for key, value in trusted_answers.items() if key not in writable_ids}, **answers})
    comparison, projected_comparison, before_comparison = (None, None, None)
    if submit and isinstance(task, PerformanceNodeTask):
        comparison, projected_comparison, before_comparison = await _prepare_task_comparison(db, task, node, project, answers, payload)
    before_result, before_final = None, None
    notify_submission = submit and project is not None and isinstance(task, PerformanceNodeTask)
    first_submission = notify_submission and task.submitted_at is None
    if notify_submission:
        from app.performance.notification_results import capture_final_result, capture_result
        if not reconsideration:
            before_result = await capture_result(db, project, task, context)
        before_final = await capture_final_result(db, project, task, node, actor=actor)
    before_answers = dict((task.answers if submit else current_draft) or {})
    if submit:
        task.answers = answers if reconsideration else {**{key: value for key, value in trusted_answers.items() if key not in writable_ids}, **answers}
        task.draft_answers = None
    else:
        if calibration:
            task.answers = trusted_answers
        task.draft_answers = answers if answers != (task.answers or {} if reconsideration else project_self_summary_answers(schema, task.answers or {})) else None
    if getattr(task, "task_kind", None) == "calibration":
        PerformanceAuditService(db).append_event(AuditEventInput(event_type="CALIBRATION_ADJUSTED" if submit else "CALIBRATION_DRAFT_SAVED", cycle_ref=task.cycle_ref, employee_no=task.target_employee_no, actor_type=actor.actor_type, actor_ref=actor.actor_ref, subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id), before_state={"answers": before_answers}, after_state={"answers": task.answers if submit else task.draft_answers, "project_id": task.project_id, "node_id": node.node_id, "phase_id": task.phase_id}))
    if isinstance(task, PerformanceNodeTask) and task.task_kind != "calibration":
        key_work_change = {}
        if (notify_submission and not first_submission and task.task_kind == node.node_type == "work_summary"
                and project.status == PROJECT_STATUS_STARTED and (node.config or {}).get("template")):
            from app.performance.member_export_data import key_work_changed
            if key_work_changed(schema, before_answers, task.answers):
                key_work_change = {"key_work_changed": True}
        PerformanceAuditService(db).append_event(AuditEventInput(
            event_type="PERFORMANCE_TASK_SUBMITTED" if submit else "PERFORMANCE_TASK_DRAFT_SAVED",
            cycle_ref=task.cycle_ref, employee_no=task.target_employee_no,
            actor_type=actor.actor_type, actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id),
            before_state={"version": task.answer_version, **({"comparison": before_comparison} if comparison is not None else {})},
            after_state={"project_id": task.project_id, "node_id": node.node_id, "version": task.answer_version + 1, **key_work_change,
                         **({"changed_field_ids": _changed_answer_field_ids(writable_ids, before_answers, task.answers)} if submit and not reconsideration else {}),
                         **({"comparison": task.comparison_state} if comparison is not None else {})},
        ))
    task.answer_version += 1
    if submit:
        comparison_service.set_actor_draft(task, actor.actor_ref, None)
        task.submitted_at = datetime.now(UTC)
        task.status = "completed"
        task.completed_at = task.submitted_at
        if reconsideration:
            from app.performance.reconsideration_result_service import effective_result, result_adjustments, submitted_answers
            from fastapi.encoders import jsonable_encoder
            previous_closed = appeal.closed_at is not None
            previous_answers = submitted_answers(appeal.result_snapshot, before_answers)
            previous_result = deepcopy(getattr(appeal, "effective_result", None) or appeal.result_snapshot.get("source_result"))
            appeal.effective_result = effective_result(appeal.result_snapshot, task.answers)
            appeal.closed_at = task.submitted_at
            appeal.closed_by_type, appeal.closed_by_ref = actor.actor_type, str(actor.actor_ref)
            appeal.version += 1
            PerformanceAuditService(db).append_event(AuditEventInput(
                event_type="PERFORMANCE_RECONSIDERATION_CLOSED", cycle_ref=task.cycle_ref,
                employee_no=task.target_employee_no, actor_type=actor.actor_type, actor_ref=actor.actor_ref,
                subject_type="PERFORMANCE_RECONSIDERATION", subject_ref=str(appeal.id),
                before_state={"result": previous_result, "answers": previous_answers},
                after_state={"decision": task.answers["keep_result"], "result": appeal.effective_result,
                    "answers": task.answers, "project_id": task.project_id, "node_id": node.node_id,
                    "task_id": task.id, "submitted_at": task.submitted_at.isoformat(),
                    "display_name": context.display_name or str(actor.actor_ref),
                    "adjustments": jsonable_encoder(result_adjustments(schema, previous_answers, task.answers))},
            ))
        elif project is not None:
            if notify_submission:
                from app.performance.notification_results import enqueue_final_result_change, enqueue_result_change
                await enqueue_result_change(db, project, task, context, before_result)
                await enqueue_final_result_change(db, project, task, node, actor, before_final)
                if calibration:
                    from app.performance.notification_delegation import enqueue_calibration_result_change
                    await enqueue_calibration_result_change(db, project, node, task, actor,
                        trusted_answers, task.answers, task.answer_version)
                elif first_submission and _result_reference_kind(node) == "reviewer_360":
                    from app.performance.notification_people import enqueue_late_feedback
                    await enqueue_late_feedback(db, task, node, project, first_submission=True, actor_ref=actor.actor_ref)
            await _sync_automatic_openings(db, project)
    if submit:
        await _enqueue_task_comparison(db, task, node, project, actor, comparison)
    for shared in shared_tasks:
        if shared.id == task.id:
            continue
        shared.answers = dict(task.answers or {})
        shared.draft_answers = task.draft_answers
        shared.answer_version = task.answer_version
        shared.submitted_at = task.submitted_at
        shared.completed_at = task.completed_at
        shared.status = task.status
    if submit and reconsideration and project is not None:
        from app.performance.notification_results import enqueue_final_result_change, enqueue_reconsideration_decision
        await enqueue_final_result_change(db, project, task, node, actor, before_final)
        await enqueue_reconsideration_decision(db, project, task, appeal, shared_tasks, actor, context,
            previous_closed=previous_closed, previous_answers=previous_answers)
    await db.commit()
    editable, submit_allowed = _self_summary_state(task, available_at, due_at, overdue_allowed)
    if not submit:
        _, projected_comparison = await comparison_service.evaluate_task(db, task, node, project, answers)
    return {**comparison_service.actor_draft_projection(task, actor.actor_ref, projected_comparison), "comparison": projected_comparison, "answers": task.answers if reconsideration else project_self_summary_answers(schema, task.answers, include_readonly=calibration), "has_draft": task.draft_answers is not None or bool(comparison_service.actor_draft_projection(task, actor.actor_ref, projected_comparison)["draft_comparison_reasons"]) or comparison_service.actor_draft_projection(task, actor.actor_ref, projected_comparison)["draft_diff_reason"] is not None, "version": task.answer_version, "submitted_at": task.submitted_at, "editable": editable, "submit_allowed": submit_allowed, "reconsideration_closed": reconsideration and not editable}


@router.patch("/tasks/{task_id}/self-summary/draft")
async def save_self_summary_draft(task_id: int, payload: SelfSummaryAnswersPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None)):
    return await _save_self_summary(task_id, payload, False, context, db, target_employee_no=employee_no)


@router.post("/tasks/{task_id}/self-summary/submit")
async def submit_self_summary(task_id: int, payload: SelfSummaryAnswersPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None)):
    return await _save_self_summary(task_id, payload, True, context, db, target_employee_no=employee_no)


@router.patch("/tasks/{task_id}/template-task/draft")
async def save_template_task_draft(task_id: int, payload: SelfSummaryAnswersPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None)):
    return await _save_self_summary(task_id, payload, False, context, db, "evaluation", employee_no)


@router.post("/tasks/{task_id}/template-task/submit")
async def submit_template_task(task_id: int, payload: SelfSummaryAnswersPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None)):
    return await _save_self_summary(task_id, payload, True, context, db, "evaluation", employee_no)


@router.delete("/tasks/{task_id}/self-summary/draft")
async def discard_self_summary_draft(task_id: int, payload: TaskDraftVersionPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None)):
    return await _discard_task_draft(task_id, payload, context, db, "work_summary", employee_no)


@router.delete("/tasks/{task_id}/template-task/draft")
async def discard_template_task_draft(task_id: int, payload: TaskDraftVersionPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), employee_no: str | None = Query(default=None)):
    return await _discard_task_draft(task_id, payload, context, db, "evaluation", employee_no)


async def _discard_task_draft(task_id: int, payload: TaskDraftVersionPayload, context: PerformanceAccessContext, db: AsyncSession, task_kind: str, employee_no: str | None):
    task, node = await _self_summary_task(task_id, context, db, task_kind, employee_no)
    shared_tasks = []
    actor = SimpleNamespace(actor_type="EMPLOYEE" if context.effective_employee_no else context.subject_type, actor_ref=context.effective_employee_no or str(context.subject_id))
    if isinstance(task, PerformanceNodeTask):
        trusted = await resolve_trusted_performance_actor(db, context, cycle_ref=None if task.task_kind == "result_reconsideration" else task.cycle_ref, require_employee_identity=True)
        actor = trusted
        await _lock_task_context(db, task, node)
        if not await _task_edit_allowed(db, task, trusted.actor_ref):
            raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_READ_ONLY")
    if getattr(task, "task_kind", None) == "result_reconsideration":
        from app.performance.reconsideration_service import reconsideration_for_task, reconsideration_tasks
        appeal = await reconsideration_for_task(db, task, lock=True)
        shared_tasks = await reconsideration_tasks(db, appeal, lock=True)
    project = await db.get(PerformanceProject, task.project_id)
    if await _final_result_locked(task, node, db):
        raise HTTPException(409, "FINAL_RESULT_CALIBRATED")
    available_at, due_at = _task_window(task, node, project)
    overdue_allowed = await _task_overdue_submission_allowed(task, node, db)
    editable, submit_allowed = _self_summary_state(task, available_at, due_at, overdue_allowed)
    if getattr(task, "task_kind", None) in {"reviewer_360_invite", "reviewer_360_confirm"}:
        from app.performance.reviewer_360_task_service import previous_ready
        editable = editable and await previous_ready(db, task, node)
        submit_allowed = submit_allowed and editable
    if not editable or not submit_allowed:
        raise HTTPException(status_code=409, detail="SUBMISSION_NOT_ALLOWED")
    if payload.version != task.answer_version:
        raise HTTPException(status_code=409, detail="VERSION_CONFLICT")
    comparison_service.set_actor_draft(task, actor.actor_ref, None)
    if isinstance(task, PerformanceNodeTask) and shared_results.participates(task, node):
        member = await shared_results.member_for_task(db, task)
        state = getattr(member, "shared_result_state", None) or {"revision": 0}
        shared_results.set_private_draft(task, actor.actor_ref, None, state.get("revision", 0))
        task.answer_version += 1
        await db.commit()
        return {"version": task.answer_version, "result_version": state.get("revision", 0), "has_draft": False}
    if task.task_kind == "calibration" and getattr(task, "draft_answers", None) is not None:
        PerformanceAuditService(db).append_event(AuditEventInput(event_type="CALIBRATION_DRAFT_DISCARDED", cycle_ref=task.cycle_ref, employee_no=task.target_employee_no, actor_type=actor.actor_type, actor_ref=actor.actor_ref, subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id), before_state={"draft_answers": task.draft_answers}, after_state={"draft_answers": None, "project_id": task.project_id, "node_id": node.node_id, "phase_id": task.phase_id}))
    task.draft_answers = None
    task.answer_version += 1
    for shared in shared_tasks:
        shared.draft_answers = None
        shared.answer_version = task.answer_version
    await db.commit()
    return {"version": task.answer_version, "has_draft": False}


class CalibrationCompletionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str = Field(min_length=1, max_length=128)
    phase_id: str | None = Field(default=None, max_length=96)
    scope_key: str | None = Field(default=None, min_length=1, max_length=128)


class CalibrationCompletionConfirmPayload(CalibrationCompletionPayload):
    scope_version: str = Field(min_length=1, max_length=128)


class CalibrationTaskConfirmPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_key: str = Field(min_length=1, max_length=128)


@router.get("/review/calibration-tasks")
async def review_calibration_tasks(cycle_id: int = Query(..., ge=1), context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    from app.performance.calibration_workspace_service import list_scopes
    result = await list_scopes(db, cycle_id, context)
    members = []
    for task in result["tasks"]:
        rule = task["rule"]
        if task["history_ambiguous"] or not rule or rule.get("scope") == "PROJECT_ALL":
            continue
        employee_nos = {value for group in rule.get("scope_groups") or [] for condition in group.get("conditions") or []
                        if condition.get("field") == "employee" for value in condition.get("values") or []}
        members.extend(person for person in task["people_options"] if person["employee_no"] in employee_nos)
    await hydrate_avatar_rows(db, members)
    return result


@router.post("/projects/{project_id}/calibration-completion/preview")
async def preview_calibration_completion(project_id: int, payload: CalibrationCompletionPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    from app.performance.calibration_completion_service import preview_completion
    return await preview_completion(db, project_id, payload, context)


@router.get("/projects/{project_id}/calibration-completion/missing-results")
async def calibration_missing_results(
    project_id: int,
    node_id: str = Query(..., min_length=1, max_length=128),
    scope_key: str = Query(..., min_length=1, max_length=128),
    phase_id: str | None = Query(default=None, max_length=96),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.calibration_completion_service import missing_results
    return await missing_results(db, project_id, node_id, phase_id, scope_key, context)


@router.post("/projects/{project_id}/calibration-completion/confirm")
async def confirm_calibration_completion(project_id: int, payload: CalibrationTaskConfirmPayload | CalibrationCompletionConfirmPayload, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    from app.performance.calibration_completion_service import confirm_completion
    return await confirm_completion(db, project_id, payload, context)


class EvaluatorPreviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: int | None = Field(default=None, ge=1)
    evaluator_rules: dict = Field(default_factory=lambda: {"groups": []})
    scope_rules: dict = Field(default_factory=lambda: {"groups": []})
    group_index: int | None = Field(default=None, ge=0)
    list_kind: Literal["matched", "task", "report_only"] = "matched"


class EvaluatorPreviewPerson(PersonAvatarFields):
    employee_no: str
    display_name: str
    direct_supervisor: str | None = None
    company_org: str | None = None
    department: str | None = None
    department_2: str | None = None
    department_3: str | None = None
    job_family: str | None = None
    job_category: str | None = None
    standard_position: str | None = None
    employment_status: str | None = None
    live_employment_status: str | None = None
    status: str
    report_only: bool = False


class EvaluatorPreviewResponse(BaseModel):
    matched_count: int
    task_generation_count: int
    report_count: int
    report_only_count: int
    group_counts: list[int]


class EvaluatorPreviewPeoplePage(BaseModel):
    items: list[EvaluatorPreviewPerson]
    total: int
    page: int
    page_size: int


class CalibrationOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operation: Literal["add_rule", "delete_rule", "add_phase", "delete_phase"]
    node_id: str = Field(min_length=1, max_length=128)
    phase_id: str = Field(min_length=1, max_length=96)
    rule_id: str | None = Field(default=None, max_length=96)


class ProjectPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    administrator_employee_nos: list[str] = Field(default_factory=list, max_length=50)
    administrators: list[str] = Field(default_factory=list, max_length=50)
    data_managers: list[Literal["PROJECT_ADMIN", "HRBP"]] | None = Field(default=None, min_length=1)
    scope_limited: bool | None = None
    scope_employee_nos: list[str] | None = Field(default=None, max_length=5000)
    scope_rules: dict | None = None
    template_id: int | None = Field(default=None, ge=1)
    start_at: datetime | None = None
    end_at: datetime | None = None
    evaluator_rules: dict | None = None
    flow_settings: dict | None = None


class CalibrationRulePreviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project: ProjectPayload
    rule: dict


class ProjectPatchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    administrator_employee_nos: list[str] = Field(default_factory=list, max_length=50)
    unresolved_administrators: list[str] = Field(default_factory=list, max_length=50)
    administrators: list[str] | None = Field(default=None, max_length=50)
    data_managers: list[Literal["PROJECT_ADMIN", "HRBP"]] | None = Field(default=None, min_length=1)
    scope_limited: bool | None = None
    scope_employee_nos: list[str] | None = Field(default=None, max_length=5000)
    scope_rules: dict | None = None
    template_id: int | None = Field(default=None, ge=1)
    start_at: datetime | None = None
    end_at: datetime | None = None
    evaluator_rules: dict | None = None
    flow_settings: dict | None = None
    configuration_completed: bool | None = None
    calibration_operations: list[CalibrationOperation] = Field(default_factory=list, max_length=500)
    calibration_base_digest: str | None = Field(default=None, max_length=128)
    notify_calibrators: bool = False


class ProjectCopyPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_cycle_id: int | None = Field(default=None, ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=500)
    administrator_employee_nos: list[str] = Field(default_factory=list, max_length=50)
    unresolved_administrators: list[str] = Field(default_factory=list, max_length=50)
    administrators: list[str] | None = Field(default=None, max_length=50)
    data_managers: list[Literal["PROJECT_ADMIN", "HRBP"]] | None = Field(default=None, min_length=1)
    scope_limited: bool | None = None
    scope_rules: dict | None = None


class ProjectWorkflowNodesBackfillPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_times: dict[str, dict] = Field(default_factory=dict, max_length=100)


class ProjectResponse(BaseModel):
    can_manage_access: bool = False
    id: int
    project_ref: str
    cycle_ref: str
    name: str
    description: str | None
    administrators: list[str]
    administrator_employee_nos: list[str]
    unresolved_administrators: list[str]
    data_managers: list[Literal["PROJECT_ADMIN", "HRBP"]] = Field(default_factory=lambda: ["HRBP"])
    scope_limited: bool = False
    scope_employee_nos: list[str] = Field(default_factory=list)
    scope_rules: dict = Field(default_factory=lambda: {"groups": []})
    status: str
    evaluated_count: int
    configuration_completed: bool = False
    template_id: int | None = None
    start_at: str | None = None
    end_at: str | None = None
    evaluator_rules: dict = Field(default_factory=lambda: {"groups": []})
    flow_settings: dict = Field(default_factory=lambda: {"node_settings": {}})
    calibration_base_digest: str | None = None
    editing_policy: dict = Field(default_factory=dict)
    calibration_change_result: dict | None = None


class ProjectPage(BaseModel):
    items: list[ProjectResponse]
    total: int
    page: int
    page_size: int


class ProjectMemberResponse(PersonAvatarFields):
    retain_null_avatar_url = True
    _reviewer_avatar_bindings: list = PrivateAttr(default_factory=list)
    filter_values: dict[str, object] = Field(default_factory=dict, exclude=True)
    column_values: dict[str, object] = Field(default_factory=dict)
    project_name: str | None = None
    previous_position_level: str | None = None
    current_employment_status: str | None = None
    id: int
    root_review_id: int
    project_id: int
    can_view_detail: bool = False
    rating_columns: list[ProjectRatingColumn] = Field(default_factory=list)
    ratings: dict[str, ProjectRatingValue | None] = Field(default_factory=dict)
    employee_no: str
    display_name: str
    company_org: str | None = None
    department_path: str | None = None
    department_2: str | None = None
    department_3: str | None = None
    department_4: str | None = None
    department_5: str | None = None
    rating: str | None = None
    rating_tone: str | None = None
    completion: str | None = None
    direct_supervisor: str | None = None
    job_family: str | None = None
    job_category: str | None = None
    standard_position: str | None = None
    job_sequence: str | None = None
    position_level: str | None = None
    hire_date: str | None = None
    department: str | None = None
    employee_type: str | None = None
    employment_status: str | None = None
    visible_profile_fields: list[str] = Field(default_factory=list)
    task_id: int | None = None
    can_authorize: bool = False
    can_remind: bool = False
    task_map: list[ProjectMemberTaskOption] = Field(default_factory=list)
    evaluate_ratio: dict[str, object] | None = None
    identity_status: dict | None = None


class ProjectMemberTaskOption(PersonAvatarFields):
    task_id: int
    stage_key: str
    stage_id: str | None = None
    stage_label: str
    role_key: str | None = None
    role_label: str | None = None
    handler_ref: str
    handler_name: str | None = None
    can_authorize: bool = False


class ProjectMemberPage(BaseModel):
    columns: list[dict] = Field(default_factory=list)
    allowed_column_keys: list[str] = Field(default_factory=list)
    default_column_keys: list[str] = Field(default_factory=list)
    locked_column_keys: list[str] = Field(default_factory=list)
    sort_keys: list[str] = Field(default_factory=list)
    items: list[ProjectMemberResponse]
    total: int
    page: int
    page_size: int
    rating_columns: list[ProjectRatingColumn] = Field(default_factory=list)


class MatrixPersonResponse(PersonAvatarFields):
    employee_no: str
    display_name: str
    bu: str | None = None
    identity_status: dict | None = None
    employment_status: str | None = None
    can_view_detail: bool = False
    project_id: int | None = None
    root_review_id: int | None = None


class MatrixRatingResponse(BaseModel):
    key: str
    label: str
    color: str | None = None


class MatrixCellResponse(BaseModel):
    count: int
    people: list[MatrixPersonResponse]


class MatrixRowResponse(BaseModel):
    level: str
    total: int
    cells: dict[str, MatrixCellResponse]


class ReportIndicatorResponse(BaseModel):
    key: str
    label: str


class ProjectMatrixResponse(BaseModel):
    source: str
    dimension: str
    display_modes: list[str]
    total: int
    completed_count: int
    pending_count: int
    ratings: list[MatrixRatingResponse]
    pending_rows: list[MatrixRowResponse]
    completed_rows: list[MatrixRowResponse]
    indicators: list[ReportIndicatorResponse] = Field(default_factory=list)
    indicatorKey: str | None = None
    indicatorLabel: str | None = None


class ProjectStatisticsRowResponse(BaseModel):
    id: str
    name: str
    counts: dict[str, int]
    heatLevels: dict[str, int] = {}
    children: list["ProjectStatisticsRowResponse"] = []


class ProjectStatisticsReportResponse(BaseModel):
    source: str
    indicators: list[ReportIndicatorResponse] = []
    indicatorKey: str | None = None
    indicatorLabel: str | None = None
    dimension: str
    rowLabel: str
    showSummary: bool
    totalParticipants: int
    ratings: list[MatrixRatingResponse]
    distribution: dict[str, int]
    heatLevels: dict[str, int] = {}
    departments: list[ProjectStatisticsRowResponse]


class ProjectSelfFinalComparisonResponse(BaseModel):
    source: str
    total: int
    ratings: list[MatrixRatingResponse]
    counts: list[list[int]]
    heatLevels: list[list[int]]
    xRatings: list[MatrixRatingResponse] = []
    yRatings: list[MatrixRatingResponse] = []
    xOptions: list[ReportIndicatorResponse] = []
    yOptions: list[ReportIndicatorResponse] = []
    xKey: str | None = None
    yKey: str | None = None
    xLabel: str | None = None
    yLabel: str | None = None
    historyCycles: list[dict] = []
    historyCycleId: int | None = None
    emptyReason: str | None = None


def _matrix_level(value: object) -> str:
    text = str(value or "").strip()
    return text or "--"


def _matrix_level_sort_key(level: str) -> tuple[int, int, str]:
    if level == "--":
        return (2, 0, "")
    if level[:1] in {"J", "P", "M"} and level[1:].isdigit():
        return (0, -int(level[1:]), level)
    return (1, 0, level)


def _matrix_rating_value(value: object, options: list[dict]) -> dict | None:
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("id") or value.get("value") or value.get("option_id") or value.get("label")
    if value is None or not str(value).strip():
        return None
    text = str(value).strip()
    return (next((option for option in options if text == str(option.get("id"))), None)
            or next((option for option in options if text == str(option.get("label"))), None))


def _task_rating_metadata(schema: list[dict], *, include_readonly=False) -> list[dict]:
    metadata = []
    seen_keys: set[str] = set()
    for section in schema:
        for field in section.get("fields", []):
            if field.get("type") != "rating" or (field.get("readonly") and not include_readonly):
                continue
            answer_key = str(field.get("id") or "")
            if not answer_key:
                continue
            column_key = answer_key
            if column_key in seen_keys:
                column_key = f"{section.get('id') or 'rating'}:{answer_key}"
            seen_keys.add(column_key)
            metadata.append({
                "key": f"rating:{column_key}",
                "answer_key": answer_key,
                "label": field.get("label") or section.get("name") or "绩效评级",
                "options": [dict(option) for option in field.get("options", [])],
            })
    return metadata


def _rating_values_from_answers(answers: dict, metadata: list[dict]) -> dict[str, dict | None]:
    values = {}
    for item in metadata:
        option = _matrix_rating_value(answers.get(item["answer_key"]), item["options"])
        values[item["key"]] = None if option is None else {
            "label": str(option.get("code") or option.get("label") or option.get("id")),
            "color": option.get("color"),
            "foreground": option.get("foreground"),
        }
    return values


def _task_rating_values(task: PerformanceNodeTask, metadata: list[dict]) -> dict[str, dict | None]:
    if task is None or getattr(task, "submitted_at", None) is None:
        return {item["key"]: None for item in metadata}
    return _rating_values_from_answers(getattr(task, "answers", None) or {}, metadata)


def _tenure_bucket(value: object, as_of: date) -> str:
    if value is None or str(value).strip() == "":
        return "入职日期缺失"
    if isinstance(value, datetime):
        hire_date = value.date()
    elif isinstance(value, date):
        hire_date = value
    else:
        try:
            hire_date = date.fromisoformat(str(value)[:10])
        except (TypeError, ValueError):
            return "入职日期缺失"
    months = (as_of.year - hire_date.year) * 12 + as_of.month - hire_date.month
    if as_of.day < hire_date.day:
        months -= 1
    if months >= 36:
        return "3年以上"
    if months >= 12:
        return "1-3年内（不含3年）"
    if months >= 6:
        return "6个月-1年（不含1年）"
    if months >= 3:
        return "3-6个月（不含6个月）"
    return "入职未满3个月"


_TENURE_BUCKET_LABELS = {
    "入职未满3个月": "入职未满3个月",
    "3-6个月（不含6个月）": "3~6个月",
    "6个月-1年（不含1年）": "6个月~1年",
    "1-3年内（不含3年）": "1~3年内",
    "3年以上": "3年以上",
    "入职日期缺失": "--",
}
_TENURE_BUCKET_ORDER = {bucket: index for index, bucket in enumerate(_TENURE_BUCKET_LABELS)}


def _tenure_sort_key(value: str) -> tuple[int, str]:
    return (_TENURE_BUCKET_ORDER.get(value, 6), value)


async def _matrix_node_schema(node: PerformanceProjectNodeSnapshot, project: PerformanceProject, db: AsyncSession) -> list[dict]:
    template = (node.config or {}).get("template") or {}
    if not template.get("content"):
        template_id = (project.settings or {}).get("template_id")
        workflow = await db.get(PerformanceTemplateWorkflow, int(template_id)) if template_id else None
        current_node = next((item for item in (workflow.nodes if workflow else []) if str(item.get("node_id")) == str(node.node_id)), None)
        template = resolve_self_summary_content(current_node or template, list((workflow.content_library if workflow else []) or []))
    return build_self_summary_schema(await hydrate_self_summary_template(template, db))


def _matrix_person(member: PerformanceProjectMember, project_id: int, root_review_id: int | None = None) -> dict:
    return {
        "employee_no": member.employee_no,
        "display_name": member.display_name,
        "bu": (getattr(member, "bu", None) or "").strip() or None,
        "employment_status": member.employment_status,
        "can_view_detail": True,
        "project_id": project_id,
        "root_review_id": getattr(member, "id", None) if root_review_id is None else root_review_id,
    }


def _matrix_rows(level_people: dict[str, dict[str, list[dict]]], ratings: list[dict]) -> list[dict]:
    rows = []
    for level in sorted(level_people, key=_matrix_level_sort_key):
        grouped = level_people[level]
        cells = {
            rating["key"]: {"count": len(grouped.get(rating["key"], [])), "people": grouped.get(rating["key"], [])}
            for rating in ratings
        }
        rows.append({"level": level, "total": sum(cell["count"] for cell in cells.values()), "cells": cells})
    return rows


def _report_self_node(node) -> bool:
    template = (node.config or {}).get("template") or {}
    return node.node_type == "work_summary" or (
        node.node_type == "evaluation" and node_role_code(template) == ROLE_REVIEWEE
    )


async def _project_report_indicators(project, db, *, self_only=False, matrix_mode=None, nodes=None) -> list[dict]:
    if nodes is None:
        nodes = await _matrix_project_nodes(project, db)
    indicators = []
    seen = set()
    for node in nodes:
        template = (node.config or {}).get("template") or {}
        if self_only and not _report_self_node(node):
            continue
        if not self_only and not template.get("include_final_result"):
            continue
        legacy = bool(matrix_mode and not template.get("content"))
        if legacy and matrix_mode == "frozen":
            continue
        schema = build_self_summary_schema(template) if matrix_mode and not legacy else await _matrix_node_schema(node, project, db)
        for section in schema:
            for field in section.get("fields", []):
                if field.get("type") != "rating" or not field.get("id"):
                    continue
                key = f"self:{node.node_id}:rating:{field['id']}" if self_only else f"rating:{field['id']}"
                if (key, legacy) in seen:
                    continue
                seen.add((key, legacy))
                indicator = {"key": key, "label": field.get("label") or section.get("name") or "绩效评级"}
                if legacy:
                    indicator["legacy"] = True
                indicators.append(indicator)
    return indicators


async def _matrix_project_nodes(project, db):
    return list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())


async def _matrix_indicator_selection(projects, nodes_by_project, db, indicator_key, *, reject_conflicts=False, calibration_default=False):
    indicators, conflicts, defaults, calibration_indicators = [], set(), [], []
    legacy_keys = set()
    for project in projects:
        project_indicators = await _project_report_indicators(
            project, db, nodes=nodes_by_project[project.id],
            matrix_mode="legacy" if calibration_default and indicator_key is None else "frozen",
        )
        if calibration_default and indicator_key is None:
            _merge_report_indicators(calibration_indicators, project_indicators)
            legacy_keys.update(item["key"] for item in project_indicators if item.get("legacy"))
        frozen = [item for item in project_indicators if not item.get("legacy")]
        defaults.append(next(iter(frozen), None))
        _merge_report_indicators(indicators, frozen, conflicts=conflicts)
    options = {item["key"]: item for item in indicators if item["key"] not in conflicts}
    selected = None
    calculation_key = indicator_key
    default_label = None
    if indicator_key is not None:
        if (reject_conflicts and indicator_key in conflicts) or (calibration_default and conflicts):
            raise HTTPException(409, "INDICATOR_SEMANTICS_CONFLICT")
        selected = options.get(indicator_key)
        if selected is None:
            raise HTTPException(422, "INVALID_INDICATOR_KEY")
    elif calibration_indicators:
        legacy_default = calibration_indicators[0]
        calculation_key = legacy_default["key"]
        if calculation_key not in legacy_keys:
            selected = options.get(calculation_key)
        default_label = legacy_default["label"] if options else None
    elif defaults and defaults[0] is not None and all(item == defaults[0] for item in defaults):
        selected = options.get(defaults[0]["key"])
    if default_label is None and options and not calibration_default:
        default_label = "各项目默认"
    return {
        "indicators": list(options.values()),
        "indicatorKey": selected["key"] if selected else None,
        "indicatorLabel": selected["label"] if selected else default_label,
    }, calculation_key


async def _project_final_ratings(project, employee_nos, db, *, member_snapshot_id=None, indicator_key=None, nodes=None, frozen_indicator=False):
    project_id = project.id
    if nodes is None:
        nodes = await _matrix_project_nodes(project, db)
    final_nodes = [
        node for node in nodes
        if bool(((node.config or {}).get("template") or {}).get("include_final_result"))
    ]
    task_statement = select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project_id,
        PerformanceNodeTask.node_snapshot_id.in_([node.id for node in nodes]) if final_nodes else False,
        PerformanceNodeTask.target_employee_no.in_(employee_nos),
        PerformanceNodeTask.revoked_at.is_(None),
    )
    if member_snapshot_id is not None:
        task_statement = task_statement.where(PerformanceNodeTask.member_snapshot_id == member_snapshot_id)
    tasks = list((await db.execute(task_statement.order_by(PerformanceNodeTask.id))).scalars().all())
    effective_results = await _effective_project_results(project, nodes, tasks, db)

    ratings: list[dict] = []
    rating_scales = []
    final_values: dict[str, tuple[int, int, str, dict]] = {}
    for node in final_nodes:
        if frozen_indicator and not ((node.config or {}).get("template") or {}).get("content"):
            continue
        schema = await _matrix_node_schema(node, project, db)
        rating_fields = [field for section in schema for field in section.get("fields", []) if field.get("type") == "rating"]
        if not rating_fields:
            continue
        field = next((field for field in rating_fields if f"rating:{field.get('id')}" == indicator_key), None) if indicator_key else rating_fields[0]
        if field is None:
            continue
        options = [dict(option) for option in field.get("options", [])]
        if options:
            rating_scales.append([(option.get("id"), option.get("label"), option.get("color"), option.get("code")) for option in options])
        for option in options:
            normalized = {"key": str(option.get("id")), "label": str(option.get("code") or option.get("label") or option.get("id")), "color": option.get("color")}
            if not any(item["key"] == normalized["key"] for item in ratings):
                ratings.append(normalized)
        for (_snapshot_id, employee_no), effective in effective_results.items():
            task = effective["source_task"]
            if task is None or employee_no not in employee_nos:
                continue
            option = _matrix_rating_value(effective["answers"].get(field.get("id")), options)
            if option is None:
                continue
            normalized = {"key": str(option.get("id")), "label": str(option.get("code") or option.get("label") or option.get("id")), "color": option.get("color")}
            if not any(item["key"] == normalized["key"] for item in ratings):
                ratings.append(normalized)
            submitted_key = task.submitted_at.isoformat() if hasattr(task.submitted_at, "isoformat") else str(task.submitted_at)
            candidate = (node.node_order, task.id, submitted_key, normalized)
            previous = final_values.get(task.target_employee_no)
            if previous is None or candidate[:3] > previous[:3]:
                final_values[task.target_employee_no] = candidate
    return ratings, final_values, rating_scales


def _rating_scale_without_colors(scale):
    return [(option_id, label, code) for option_id, label, _color, code in scale]


def _merge_project_rating_scales(previous_scale, scales, *, ignore_cross_project_color=False):
    for index, scale in enumerate(scales):
        if previous_scale is not None and scale != previous_scale:
            if (not ignore_cross_project_color or index != 0
                    or _rating_scale_without_colors(scale) != _rating_scale_without_colors(previous_scale)):
                raise HTTPException(409, "RATING_SCALE_CONFLICT")
        previous_scale = scale
    return previous_scale


async def _project_self_ratings(project, employee_nos, db, *, member_snapshot_id=None, indicator_key=None):
    """采集自评环节（work_summary 节点）的评级：每成员取本人最新已提交的自评评级值。

    返回 (self_ratings, self_values, self_scales)：
    - self_ratings: 全量档位（含评估题配置与实提交档位）
    - self_values: {employee_no: (node_order, task_id, submitted_key, normalized_option)}
    - self_scales: 每项目节点评估题的 (id, label, color, code) 列表
    """
    project_id = project.id
    nodes = list((await db.execute(
        select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project_id,
        ).order_by(PerformanceProjectNodeSnapshot.node_order)
    )).scalars().all())
    nodes = [node for node in nodes if _report_self_node(node)]
    task_statement = select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project_id,
        PerformanceNodeTask.node_snapshot_id.in_([node.id for node in nodes]) if nodes else False,
        PerformanceNodeTask.target_employee_no.in_(employee_nos),
        PerformanceNodeTask.revoked_at.is_(None),
    )
    if member_snapshot_id is not None:
        task_statement = task_statement.where(PerformanceNodeTask.member_snapshot_id == member_snapshot_id)
    tasks = list((await db.execute(task_statement.order_by(PerformanceNodeTask.id))).scalars().all())
    tasks_by_node: dict[int, list[PerformanceNodeTask]] = {}
    for task in tasks:
        tasks_by_node.setdefault(task.node_snapshot_id, []).append(task)

    self_ratings: list[dict] = []
    self_scales = []
    self_values: dict[str, tuple[int, int, str, dict]] = {}
    for node in nodes:
        schema = await _matrix_node_schema(node, project, db)
        rating_fields = [field for section in schema for field in section.get("fields", []) if field.get("type") == "rating"]
        if not rating_fields:
            continue
        field = next((field for field in rating_fields if f"self:{node.node_id}:rating:{field.get('id')}" == indicator_key), None) if indicator_key else rating_fields[0]
        if field is None:
            continue
        options = [dict(option) for option in field.get("options", [])]
        if options:
            self_scales.append([(option.get("id"), option.get("label"), option.get("color"), option.get("code")) for option in options])
        for option in options:
            normalized = {"key": str(option.get("id")), "label": str(option.get("code") or option.get("label") or option.get("id")), "color": option.get("color")}
            if not any(item["key"] == normalized["key"] for item in self_ratings):
                self_ratings.append(normalized)
        for task in tasks_by_node.get(node.id, []):
            if (task.submitted_at is None or getattr(task, "revoked_at", None) is not None
                    or getattr(task, "status", None) != "completed" or task.target_employee_no not in employee_nos
                    or str(getattr(task, "handler_ref", task.target_employee_no)) != str(task.target_employee_no)):
                continue
            option = _matrix_rating_value((task.answers or {}).get(field.get("id")), options)
            if option is None:
                continue
            normalized = {"key": str(option.get("id")), "label": str(option.get("code") or option.get("label") or option.get("id")), "color": option.get("color")}
            if not any(item["key"] == normalized["key"] for item in self_ratings):
                self_ratings.append(normalized)
            submitted_key = task.submitted_at.isoformat() if hasattr(task.submitted_at, "isoformat") else str(task.submitted_at)
            candidate = (node.node_order, task.id, submitted_key, normalized)
            previous = self_values.get(task.target_employee_no)
            if previous is None or candidate[:3] > previous[:3]:
                self_values[task.target_employee_no] = candidate
    return self_ratings, self_values, self_scales


async def _single_project_matrix_filtered_scope(project, scope, context, db, filters):
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
    (_, _, scopes), _, _ = await _filtered_authorized_scope(
        (cycle, [project], {project.id: scope}), context, db, filters, management_mode="members",
    )
    return scopes[project.id]


@router.get("/projects/{project_id}/matrix", response_model=ProjectMatrixResponse)
async def project_matrix(
    project_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    indicator_key: str | None = None,
):
    project = await _get_project(db, project_id)
    scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
    if filters is not None:
        scope = await _single_project_matrix_filtered_scope(project, scope, context, db, filters)

    snapshot_id = _latest_member_snapshot_statement(project_id)
    members = list((await db.execute(
        select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == snapshot_id)
    )).scalars().all())
    if scope is not None:
        members = [member for member in members if member.employee_no in scope]
    nodes = await _matrix_project_nodes(project, db)
    metadata, calculation_key = await _matrix_indicator_selection([project], {project.id: nodes}, db, indicator_key, reject_conflicts=True)
    levels = {
        member.employee_no: _matrix_level(member.position_level)
        for member in members
    }
    people = {member.employee_no: _matrix_person(member, project.id, getattr(member, "id", None)) for member in members}
    await hydrate_member_identities(db, [(people[member.employee_no], project.id, member.snapshot_id) for member in members],
                                    context=context, verified_view_keys={(project.id, member.snapshot_id, member.employee_no) for member in members})
    await hydrate_avatar_rows(db, people.values())
    ratings, final_values, _ = await _project_final_ratings(
        project, set(people), db, nodes=nodes, indicator_key=calculation_key, frozen_indicator=indicator_key is not None,
    )

    pending_groups: dict[str, list[dict]] = {}
    completed_groups: dict[str, dict[str, list[dict]]] = {level: {} for level in set(levels.values())}
    for employee_no, person in people.items():
        level = levels[employee_no]
        selected = final_values.get(employee_no)
        if selected is None:
            pending_groups.setdefault(level, []).append(person)
            continue
        rating_key = selected[3]["key"]
        completed_groups.setdefault(level, {}).setdefault(rating_key, []).append(person)

    pending_rows = [
        {"level": level, "total": len(items), "cells": {"pending": {"count": len(items), "people": sorted(items, key=lambda item: item["display_name"])}}}
        for level, items in sorted(pending_groups.items(), key=lambda item: _matrix_level_sort_key(item[0]))
    ]
    return ProjectMatrixResponse(
        source="template_final_result",
        dimension="rating",
        display_modes=["name", "count"],
        total=len(members),
        completed_count=len(final_values),
        pending_count=len(members) - len(final_values),
        ratings=[MatrixRatingResponse(**rating) for rating in ratings],
        pending_rows=[MatrixRowResponse(**row) for row in pending_rows],
        completed_rows=[MatrixRowResponse(**row) for row in _matrix_rows(completed_groups, ratings)],
        **metadata,
    )


async def _matrix_drilldown_scope(project, scope, level, rating_key, db, bu=None, *, indicator_key=None):
    snapshot_id = _latest_member_snapshot_statement(project.id)
    statement = select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == snapshot_id)
    if scope is not None:
        statement = statement.where(PerformanceProjectMember.employee_no.in_(scope))
    members = list((await db.execute(statement)).scalars().all())
    rating_kwargs = {}
    if indicator_key is not None:
        nodes = await _matrix_project_nodes(project, db)
        await _matrix_indicator_selection([project], {project.id: nodes}, db, indicator_key, reject_conflicts=True)
        rating_kwargs = {"indicator_key": indicator_key, "nodes": nodes, "frozen_indicator": True}
    _, final_values, _ = await _project_final_ratings(project, {member.employee_no for member in members}, db, **rating_kwargs)
    return {
        member.employee_no for member in members
        if _matrix_level(member.position_level) == level
        and (bu is None or (getattr(member, "bu", None) or "").strip() == bu.strip())
        and final_values.get(member.employee_no)
        and final_values[member.employee_no][3]["key"] == rating_key
    }


def _result_view_snapshot(nodes: list[PerformanceProjectNodeSnapshot]) -> PerformanceProjectNodeSnapshot | None:
    return next((node for node in nodes if node.node_type == "result_view"), None)


def _final_result_snapshot(nodes: list[PerformanceProjectNodeSnapshot]) -> PerformanceProjectNodeSnapshot | None:
    marked = [node for node in nodes if bool(((node.config or {}).get("template") or {}).get("include_final_result"))]
    return marked[0] if len(marked) == 1 else None


def _result_opening_config(project: PerformanceProject, view: PerformanceProjectNodeSnapshot) -> dict:
    return (((project.settings or {}).get("flow_settings") or {}).get("node_settings") or {}).get(view.node_id, {}).get("result_view") or {}


def _result_ready(tasks: list[PerformanceNodeTask], schema: list[dict]) -> bool:
    if not tasks or not all(task.status == "completed" and task.submitted_at is not None for task in tasks):
        return False
    fields = [field for section in schema for field in section.get("fields", []) if field.get("type") == "rating"]
    if not fields:
        return False
    for task in tasks:
        for field in fields:
            options = field.get("options") or []
            answer = (task.answers or {}).get(field["id"])
            if not options or _matrix_rating_value(answer, options) is None:
                return False
    return True


async def _opening_state(project: PerformanceProject, db: AsyncSession, *, include_history=False, member_snapshot_id=None, employee_no=None):
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    view = _result_view_snapshot(nodes)
    final = _final_result_snapshot(nodes)
    if view is None or final is None:
        return None
    snapshot_id = member_snapshot_id if member_snapshot_id is not None else await db.scalar(select(_latest_member_snapshot_statement(project.id)))
    if snapshot_id is None:
        return None
    member_statement = select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == snapshot_id)
    task_statement = select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == snapshot_id,
        PerformanceNodeTask.node_snapshot_id.in_([node.id for node in nodes]),
    )
    if employee_no is not None:
        member_statement = member_statement.where(PerformanceProjectMember.employee_no == employee_no)
        task_statement = task_statement.where(PerformanceNodeTask.target_employee_no == employee_no)
    members = list((await db.execute(member_statement)).scalars().all())
    tasks = list((await db.execute(task_statement)).scalars().all())
    if not include_history:
        tasks = [task for task in tasks if getattr(task, "revoked_at", None) is None]
    previous_index = nodes.index(view) - 1
    previous = nodes[previous_index] if previous_index >= 0 else None
    schema = await _matrix_node_schema(final, project, db)
    final._effective_results = await _effective_project_results(project, nodes, tasks, db, members=members)
    final._effective_results_by_employee = {employee: result for (_snapshot, employee), result in final._effective_results.items()}
    return view, final, previous, members, tasks, schema


def _member_result_ready(employee_no: str, final: PerformanceProjectNodeSnapshot, tasks: list[PerformanceNodeTask], schema: list[dict]) -> bool:
    effective_results = getattr(final, "_effective_results", None)
    if effective_results is not None:
        indexed = getattr(final, "_effective_results_by_employee", None)
        results = ([indexed[employee_no]] if employee_no in indexed else []) if indexed is not None else [result for (snapshot_id, employee), result in effective_results.items() if employee == employee_no]
        if len(results) != 1 or results[0]["source_task"] is None:
            return False
        source = results[0]["source_task"]
        return _result_ready([SimpleNamespace(status="completed", submitted_at=source.submitted_at, answers=results[0]["answers"])], schema)
    return _result_ready([task for task in tasks if task.target_employee_no == employee_no and task.node_snapshot_id == final.id], schema)


def _calibration_completed(task, node=None):
    from app.performance.calibration_workspace_service import responsibility_completed
    return responsibility_completed(task, node)


def _previous_finished(employee_no: str, previous: PerformanceProjectNodeSnapshot | None, tasks: list[PerformanceNodeTask]) -> bool:
    if previous is None or previous.node_type in {"project_start", "project_end"}:
        return True
    related = [task for task in tasks if task.target_employee_no == employee_no and task.node_snapshot_id == previous.id and getattr(task, "revoked_at", None) is None]
    if previous.node_type == "calibration":
        from app.performance.calibration_service import calibration_skipped_for_self
        return all(_calibration_completed(task, previous) for task in related) if related else calibration_skipped_for_self(previous, employee_no)
    return not related or any(task.status == "completed" and task.submitted_at is not None for task in related)


async def _open_result(db: AsyncSession, project: PerformanceProject, employee_no: str, *, actor_type: str, actor_ref: str, tasks: list[PerformanceNodeTask], final: PerformanceProjectNodeSnapshot, member: PerformanceProjectMember, view=None):
    version = {str(task.id): task.answer_version for task in tasks if task.target_employee_no == employee_no and task.node_snapshot_id == final.id}
    statement = pg_insert(PerformanceResultOpening).values(
        project_id=project.id, cycle_ref=project.cycle_ref, employee_no=employee_no,
        opened_at=datetime.now(UTC), opened_by_type=actor_type, opened_by_ref=actor_ref, result_version=version,
        published_position_level=getattr(member, "position_level", None),
    ).on_conflict_do_nothing(index_elements=["project_id", "employee_no"]).returning(PerformanceResultOpening.id)
    opened_id = await db.scalar(statement)
    if opened_id is not None:
        PerformanceAuditService(db).append_event(AuditEventInput(
            event_type="PERFORMANCE_RESULT_OPENED", cycle_ref=project.cycle_ref, employee_no=employee_no,
            actor_type=actor_type, actor_ref=actor_ref, subject_type="PERFORMANCE_RESULT_OPENING",
            subject_ref=str(opened_id), after_state={"project_id": project.id, "result_version": version, "published_position_level": getattr(member, "position_level", None)},
        ))
        from app.performance.notification_results import enqueue_opening
        await enqueue_opening(db, project, employee_no, opened_id, view=view)
    return opened_id is not None


async def _sync_automatic_openings(db: AsyncSession, project: PerformanceProject, *, now: datetime | None = None) -> int:
    if project.status != PROJECT_STATUS_STARTED:
        return 0
    settings = ((project.settings or {}).get("flow_settings") or {}).get("node_settings") or {}
    if not any(((item or {}).get("result_view") or {}).get("automatic_enabled") for item in settings.values()):
        return 0
    state = await _opening_state(project, db)
    if state is None:
        return 0
    view, final, previous, members, tasks, schema = state
    config = _result_opening_config(project, view)
    if not config.get("automatic_enabled"):
        return 0
    if config.get("automatic_rule") != "PREVIOUS_IMMEDIATE":
        start_at = _parse_time((_node_timing(project, view) or {}).get("start_at"))
        if start_at is None or (now or datetime.now(UTC)) < start_at:
            return 0
    grouped = {}
    for task in tasks:
        grouped.setdefault(task.target_employee_no, []).append(task)
    opened = 0
    for member in members:
        member_tasks = grouped.get(member.employee_no, [])
        if not _previous_finished(member.employee_no, previous, member_tasks) or not _member_result_ready(member.employee_no, final, member_tasks, schema):
            continue
        opened += int(await _open_result(db, project, member.employee_no, actor_type="SYSTEM", actor_ref="automatic", tasks=member_tasks, final=final, member=member, view=view))
    return opened


def _result_opening_scope(context: PerformanceAccessContext, grants: list[tuple[PerformanceRole, PerformanceRoleAssignment]], project: PerformanceProject, member: PerformanceProjectMember) -> bool:
    for role, assignment in grants:
        if getattr(assignment, "project_ref", project.project_ref) != project.project_ref:
            continue
        employee_nos = getattr(assignment, "employee_nos", None)
        if employee_nos is not None and member.employee_no not in employee_nos:
            continue
        if getattr(member, "employee_no", None) in getattr(assignment, "invisible_people", ()):
            continue
        if role.is_active and "performance.frontend.result-open" in (role.function_permission_keys or []):
            if assignment.scope_type == "GLOBAL":
                return True
            if assignment.scope_type == "PROJECT" and assignment.scope_ref == project.project_ref:
                return True
            if assignment.scope_type == "ORG" and _organization_in_scope(member.organization_ref, [assignment.scope_ref]):
                return True
    return False


async def _opening_role_grants(db: AsyncSession, context: PerformanceAccessContext) -> list[tuple[PerformanceRole, PerformanceRoleAssignment]]:
    now = datetime.now(UTC)
    assignment = PerformanceRoleAssignment
    subject = and_(assignment.subject_type == context.subject_type, assignment.subject_id == context.subject_id) if context.subject_type != "EMPLOYEE" else False
    if context.feishu_employee_session and context.employee_grant_subject_id is not None and context.effective_employee_no:
        subject = or_(subject, and_(assignment.subject_type == "EMPLOYEE", assignment.subject_id == context.employee_grant_subject_id,
                                   assignment.subject_employee_no == context.effective_employee_no))
    grants = list((await db.execute(select(PerformanceRole, PerformanceRoleAssignment).join(
        PerformanceRoleAssignment, PerformanceRoleAssignment.role_id == PerformanceRole.id,
    ).where(
        subject,
        PerformanceRoleAssignment.is_active.is_(True),
        PerformanceRole.is_active.is_(True),
        PerformanceRole.role_type == "MANAGEMENT",
        or_(PerformanceRoleAssignment.starts_at.is_(None), PerformanceRoleAssignment.starts_at <= now),
        or_(PerformanceRoleAssignment.ends_at.is_(None), PerformanceRoleAssignment.ends_at > now),
    ))).all())
    existing = {(role.code, assignment.scope_type, assignment.scope_ref) for role, assignment in grants}
    rule_codes = {grant.code for grant in context.role_grants if grant.code.startswith("custom.")
                  and getattr(grant, "source", "assignment") == "rule"
                  and grant.scope_type == "GLOBAL" and grant.scope_ref == "GLOBAL"
                  and (grant.code, grant.scope_type, grant.scope_ref) not in existing}
    if rule_codes:
        from app.performance.auth_rule_service import matching_roles
        from app.performance.auth_context import resolve_performance_employee_no, PerformanceIdentityMappingConflict
        try:
            employee_no = await resolve_performance_employee_no(db, context)
        except PerformanceIdentityMappingConflict:
            employee_no = None
        try:
            current_roles = await matching_roles(db, employee_no)
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            current_roles = []
        rule_codes.intersection_update(code for _, code in current_roles)
    if rule_codes:
        roles = (await db.execute(select(PerformanceRole).where(
            PerformanceRole.code.in_(rule_codes), PerformanceRole.is_active.is_(True),
            PerformanceRole.is_system.is_(False), PerformanceRole.role_type == "MANAGEMENT",
        ))).scalars().all()
        grants.extend((role, PerformanceRoleAssignment(subject_type=context.subject_type, subject_id=context.subject_id,
            role_id=role.id, scope_type="GLOBAL", scope_ref="GLOBAL", is_active=True)) for role in roles)
    return grants


async def _opening_access_grants(db: AsyncSession, context: PerformanceAccessContext, projects: list[PerformanceProject]) -> list[tuple[PerformanceRole, PerformanceRoleAssignment]]:
    """Combine explicit scoped assignments with configured project-admin/HRBP identities."""
    if context.management_role:
        grants = []
        for project in projects:
            if context.management_project_id is not None and project.id != context.management_project_id:
                continue
            try:
                scope = await _project_data_scope(context, project, db, "performance.frontend.result-open")
            except HTTPException as exc:
                if exc.status_code == 403:
                    continue
                raise
            grants.append((SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"]),
                SimpleNamespace(scope_type="PROJECT", scope_ref=project.project_ref, project_ref=project.project_ref, employee_nos=scope)))
        return grants
    grants = [(role, assignment) for role, assignment in await _opening_role_grants(db, context)
              if getattr(role, "code", None) not in {"performance.project_admin", "performance.hrbp"}]
    if not projects:
        return grants
    roles = list((await db.execute(select(PerformanceRole).where(
        PerformanceRole.code.in_(("performance.project_admin", "performance.hrbp")),
        PerformanceRole.role_type == "MANAGEMENT",
        PerformanceRole.is_active.is_(True),
    ))).scalars().all())
    result_open_roles = {role.code: role for role in roles if role.is_active and "performance.frontend.result-open" in (role.function_permission_keys or [])}
    if not result_open_roles:
        return grants
    for project in projects:
        try:
            actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
        except PerformanceIdentityMappingNotFound:
            continue
        selected = (project.settings or {}).get("data_managers", ["HRBP"])
        role = result_open_roles.get("performance.project_admin")
        if "PROJECT_ADMIN" in selected and role and actor.actor_type == "EMPLOYEE" and await confirmed_project_administrator(db, project, actor.actor_ref, cycle_identity_verified=not context.effective_employee_no):
            grants.append((role, SimpleNamespace(scope_type="PROJECT", scope_ref=project.project_ref, project_ref=project.project_ref)))
        role = result_open_roles.get("performance.hrbp")
        if "HRBP" in selected and role and actor.actor_type == "EMPLOYEE":
            permissions = await _person_hrbp_permissions(db, actor.actor_ref, project.cycle_ref)
            global_invisible = await _global_hrbp_invisible_people(db, scopes=[scope for permission in permissions for scope in (permission.scope or [])]) if permissions else set()
            for permission in permissions:
                for scope in (permission.scope or []):
                    grants.append((role, SimpleNamespace(scope_type="ORG", scope_ref=scope, project_ref=project.project_ref,
                        invisible_people=set(permission.invisible_people or []) | global_invisible)))
    return grants


async def _visible_opening_members(db, cycle_id, context):
    rows = await _opening_project_members(db, cycle_id)
    if not rows:
        return []
    excluded = await excluded_employee_nos(db, context, rows[0][0].cycle_ref)
    return [(project, member) for project, member in rows if member.employee_no not in excluded]


async def _opening_project_members(db: AsyncSession, cycle_id: int) -> list[tuple[PerformanceProject, PerformanceProjectMember]]:
    cycle = await _get_cycle(db, cycle_id)
    projects = list((await db.execute(select(PerformanceProject).where(
        PerformanceProject.cycle_ref == cycle.cycle_ref,
        PerformanceProject.status == PROJECT_STATUS_STARTED,
    ))).scalars().all())
    rows: list[tuple[PerformanceProject, PerformanceProjectMember]] = []
    for project in projects:
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        if snapshot_id is None:
            continue
        members = (await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == snapshot_id,
        ))).scalars().all()
        rows.extend((project, member) for member in members)
    return rows


def _manual_openable(project: PerformanceProject, member: PerformanceProjectMember, state, now: datetime) -> str | None:
    if state is None:
        return "RESULT_NOT_READY"
    view, final, _previous, _members, tasks, schema = state
    if view is None or final is None:
        return "RESULT_NOT_READY"
    if not _result_opening_config(project, view).get("manual_enabled"):
        return "MANUAL_OPENING_DISABLED"
    start_at = _parse_time((_node_timing(project, view) or {}).get("start_at"))
    if start_at is None or now < start_at:
        return "RESULT_VIEW_NOT_STARTED"
    if not _member_result_ready(member.employee_no, final, tasks, schema):
        return "RESULT_NOT_READY"
    return None


async def _result_opening_employment_statuses(rows, db):
    snapshot_ids = {member.snapshot_id for _project, member in rows}
    employee_nos = {member.employee_no for _project, member in rows}
    if not rows:
        return {}
    people = (await db.execute(
        select(PerformanceProjectMemberSnapshot.id, PerformanceAuthorizationSnapshotPerson.employee_no,
               PerformanceAuthorizationSnapshotPerson.live_employment_status, PerformanceAuthorizationSnapshotPerson.employment_status)
        .join(PerformanceAuthorizationSnapshotPerson, PerformanceAuthorizationSnapshotPerson.snapshot_id == PerformanceProjectMemberSnapshot.source_snapshot_id)
        .where(PerformanceProjectMemberSnapshot.id.in_(snapshot_ids), PerformanceAuthorizationSnapshotPerson.employee_no.in_(employee_nos))
    )).all()
    return {(snapshot_id, employee_no): live_status or status for snapshot_id, employee_no, live_status, status in people}


async def _result_opening_candidates(
    rows: list[tuple[PerformanceProject, PerformanceProjectMember]],
    grants: list[tuple[PerformanceRole, PerformanceRoleAssignment]],
    db: AsyncSession,
    *,
    now: datetime | None = None,
    states: dict | None = None,
    manual_opening_enabled: bool | None = None,
) -> tuple[list[tuple[PerformanceProject, PerformanceProjectMember]], dict[tuple[int, str], str]]:
    """Resolve result-opening qualification once for GET, POST, and overview counts."""
    if not rows:
        return [], {}
    if manual_opening_enabled is None:
        manual_opening_enabled = await PerformanceProjectService.manual_result_opening_enabled(db)
    current = now or datetime.now(UTC)
    projects = {project.id: project for project, _member in rows}
    memberships = {}
    for project, member in rows:
        memberships.setdefault(member.employee_no, set()).add(project.id)
    if states is None:
        states = {}
    opened = set((await db.execute(select(PerformanceResultOpening.project_id, PerformanceResultOpening.employee_no).where(
        PerformanceResultOpening.project_id.in_(list(projects)),
    ))).all()) if projects else set()
    statuses = await _result_opening_employment_statuses(rows, db)
    candidate_projects = {project.id: project for project, member in rows
                          if (project.id, member.employee_no) not in opened
                          and _result_opening_scope(None, grants, project, member)
                          and len(memberships[member.employee_no]) == 1
                          and (statuses.get((member.snapshot_id, member.employee_no)) or getattr(member, "employment_status", None)) == "在职"}
    for project_id, project in candidate_projects.items():
        if project_id not in states:
            states[project_id] = await _opening_state(project, db)
    eligible = []
    reasons: dict[tuple[int, str], str] = {}
    for project, member in rows:
        key = (project.id, member.employee_no)
        if key in opened:
            reasons[key] = "ALREADY_OPENED"
            continue
        if not _result_opening_scope(None, grants, project, member):
            reasons[key] = "RESULT_OPEN_FORBIDDEN"
            continue
        if len(memberships[member.employee_no]) > 1:
            reasons[key] = "MULTIPLE_PROJECT_MEMBERSHIPS"
            continue
        if (statuses.get((member.snapshot_id, member.employee_no)) or getattr(member, "employment_status", None)) != "在职":
            reasons[key] = "EMPLOYEE_NOT_ACTIVE"
            continue
        reason = _manual_openable(project, member, states[project.id], current)
        if reason:
            reasons[key] = reason
            continue
        if not manual_opening_enabled:
            reasons[key] = "ORG_MANUAL_OPENING_DISABLED"
            continue
        eligible.append((project, member))
    return eligible, reasons


async def _result_opening_rows(rows, states, context, db):
    if not rows:
        return [], []
    visibility_rules = await load_subject_visibility_rules(db)
    grouped = {}
    for project, member in rows:
        grouped.setdefault(project.id, (project, []))[1].append(member)
    items = []
    rating_columns = {}
    for project, members in grouped.values():
        state = states.get(project.id)
        view, final, _previous, _members, tasks, schema = state if state is not None else (None, None, None, [], [], [])
        metadata = _task_rating_metadata(schema) if final is not None else []
        for column in metadata:
            rating_columns.setdefault(column["key"], {"key": column["key"], "label": column["label"]})
        employee_nos = {member.employee_no for member in members}
        snapshot_ids = {member.snapshot_id for member in members}
        related_nos = {getattr(member, field, None) for member in members for field in ("direct_supervisor_employee_no", "hrbp_employee_no")} - {None, ""}
        names = {}
        if related_nos:
            people = (await db.execute(
                select(PerformanceProjectMemberSnapshot.id, PerformanceAuthorizationSnapshotPerson.employee_no, PerformanceAuthorizationSnapshotPerson.display_name)
                .join(PerformanceAuthorizationSnapshotPerson, PerformanceAuthorizationSnapshotPerson.snapshot_id == PerformanceProjectMemberSnapshot.source_snapshot_id)
                .where(PerformanceProjectMemberSnapshot.id.in_(snapshot_ids), PerformanceAuthorizationSnapshotPerson.employee_no.in_(related_nos))
            )).all()
            names = {(snapshot_id, employee_no): name for snapshot_id, employee_no, name in people}
        progress = await _communication_progress(db, project, employee_nos)
        previous_levels = await _previous_published_position_levels(db, project, employee_nos)
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
        latest = {}
        for task in tasks:
            if (final is None or task.node_snapshot_id != final.id or task.target_employee_no not in employee_nos
                or task.member_snapshot_id not in snapshot_ids or getattr(task, "revoked_at", None) is not None
                or task.submitted_at is None):
                continue
            key = (task.member_snapshot_id, task.target_employee_no)
            if key not in latest or (task.submitted_at, task.id) > (latest[key].submitted_at, latest[key].id):
                latest[key] = task
        for member in members:
            role = await resolve_subject_visibility_role(db, context, str(actor.actor_ref), member, view, project)
            visible_fields = visibility_rules[role]
            hire_date = getattr(member, "hire_date", None)
            values = mask_profile_values({
                "direct_supervisor": names.get((member.snapshot_id, getattr(member, "direct_supervisor_employee_no", None))),
                "job_sequence": format_job_sequence(getattr(member, "job_family", None), getattr(member, "job_category", None)),
                "hire_date": hire_date.isoformat() if hire_date else None,
                "department": organization_leaf(member),
                "employee_type": getattr(member, "employee_type", None),
            }, visible_fields)
            items.append(ResultOpeningPerson(
                employee_no=member.employee_no, display_name=member.display_name, project_id=project.id,
                project_name=project.name, can_open=True,
                ratings=_task_rating_values(latest.get((member.snapshot_id, member.employee_no)), metadata),
                completion=progress.get(member.employee_no, "0/0"),
                hrbp=names.get((member.snapshot_id, getattr(member, "hrbp_employee_no", None))),
                organization_path=(organization_path(member) or member.organization_ref) if "department" in visible_fields else None,
                previous_position_level=previous_levels.get(member.employee_no) if "position_level" in visible_fields else None,
                visible_profile_fields=visible_fields, **values,
            ))
    return items, list(rating_columns.values())


@router.get("/cycles/{cycle_id}/result-opening/people", response_model=ResultOpeningPeoplePage)
async def result_opening_people(
    cycle_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=100),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    employee_no: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
):
    rows = await _visible_opening_members(db, cycle_id, context)
    if context.management_role:
        from app.performance.management_scope import management_projects
        permitted = await management_projects(cycle_id, context, db, ("performance.frontend.result-open",))
        scopes = {project.id: scope for project, scope in permitted}
        rows = [(project, member) for project, member in rows if project.id in scopes
                and (scopes[project.id] is None or member.employee_no in scopes[project.id])]
    projects = list({project.id: project for project, _member in rows}.values())
    grants = await _opening_access_grants(db, context, projects)
    if not any(role.is_active and "performance.frontend.result-open" in (role.function_permission_keys or []) for role, _ in grants):
        raise HTTPException(status_code=403, detail="RESULT_OPEN_FORBIDDEN")
    states = {}
    manual_opening_enabled = await PerformanceProjectService.manual_result_opening_enabled(db)
    _eligible, reasons = await _result_opening_candidates(rows, grants, db, states=states, manual_opening_enabled=manual_opening_enabled)
    filtered = [(project, member) for project, member in rows
                if reasons.get((project.id, member.employee_no)) not in {"ALREADY_OPENED", "RESULT_OPEN_FORBIDDEN"}
                and (employee_no is None or member.employee_no == employee_no)
                and (not keyword or keyword.casefold() in f"{member.display_name} {member.employee_no}".casefold())]
    total = len(filtered)
    rating_columns = []
    for project_id in dict.fromkeys(project.id for project, _member in filtered):
        if project_id not in states:
            states[project_id] = await _opening_state(next(project for project, _member in filtered if project.id == project_id), db)
        state = states[project_id]
        if state is not None and state[1] is not None:
            for item in _task_rating_metadata(state[5]):
                column = {"key": item["key"], "label": item["label"]}
                if column not in rating_columns:
                    rating_columns.append(column)
    filtered.sort(key=lambda row: (row[1].display_name, row[1].employee_no))
    selected = filtered[(page - 1) * page_size:page * page_size]
    items, _page_columns = await _result_opening_rows(selected, states, context, db)
    snapshots = {(project.id, member.employee_no): member.snapshot_id for project, member in selected}
    await hydrate_member_identities(db, [(item, item.project_id, snapshots.get((item.project_id, item.employee_no))) for item in items], context=context)
    await hydrate_avatar_rows(db, items)
    for item in items:
        item.unavailable_reason = reasons.get((item.project_id, item.employee_no))
        item.can_open = item.unavailable_reason is None
    items.sort(key=lambda item: (item.display_name, item.employee_no))
    return ResultOpeningPeoplePage(items=items, total=total, page=page, page_size=page_size, rating_columns=rating_columns,
                                   manual_opening_enabled=manual_opening_enabled)


@router.post("/cycles/{cycle_id}/result-opening/open", response_model=ResultOpeningBatchResponse)
async def open_cycle_results(
    cycle_id: int,
    payload: ResultOpeningBatchPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    rows = await _visible_opening_members(db, cycle_id, context)
    if context.management_role:
        from app.performance.management_scope import management_projects
        permitted = await management_projects(cycle_id, context, db, ("performance.frontend.result-open",))
        scopes = {project.id: scope for project, scope in permitted}
        rows = [(project, member) for project, member in rows if project.id in scopes
                and (scopes[project.id] is None or member.employee_no in scopes[project.id])]
    projects = list({project.id: project for project, _member in rows}.values())
    grants = await _opening_access_grants(db, context, projects)
    if not any(role.is_active and "performance.frontend.result-open" in (role.function_permission_keys or []) for role, _ in grants):
        raise HTTPException(status_code=403, detail="RESULT_OPEN_FORBIDDEN")
    manual_opening_enabled = await PerformanceProjectService.manual_result_opening_enabled(db)
    eligible, reasons = await _result_opening_candidates(rows, grants, db, manual_opening_enabled=manual_opening_enabled)
    eligible_keys = {(project.id, member.employee_no) for project, member in eligible}
    selected = list(dict.fromkeys(payload.employee_nos))
    matched: dict[str, tuple[PerformanceProject, PerformanceProjectMember]] = {}
    duplicates: set[str] = set()
    for project, member in rows:
        if member.employee_no in matched:
            duplicates.add(member.employee_no)
        matched[member.employee_no] = project, member
    actor = await resolve_trusted_performance_actor(db, context)
    accepted: list[str] = []
    skipped: dict[str, str] = {}
    states = {}
    for employee_no in selected:
        if not employee_no or len(employee_no) > 64:
            skipped[employee_no] = "PERSON_NOT_FOUND"
            continue
        if employee_no in duplicates:
            skipped[employee_no] = "MULTIPLE_PROJECT_MEMBERSHIPS"
            continue
        item = matched.get(employee_no)
        if item is None:
            skipped[employee_no] = "PERSON_NOT_FOUND"
            continue
        project, member = item
        if (project.id, employee_no) not in eligible_keys:
            skipped[employee_no] = reasons.get((project.id, employee_no), "RESULT_NOT_READY")
            continue
        if not _result_opening_scope(context, grants, project, member):
            skipped[employee_no] = "RESULT_OPEN_FORBIDDEN"
            continue
        if project.id not in states:
            states[project.id] = await _opening_state(project, db)
        reason = _manual_openable(project, member, states[project.id], datetime.now(UTC))
        if reason:
            skipped[employee_no] = reason
            continue
        view, final, _, _, tasks, _ = states[project.id]
        if await _open_result(db, project, employee_no, actor_type=actor.actor_type, actor_ref=actor.actor_ref, tasks=tasks, final=final, member=member, view=view):
            accepted.append(employee_no)
        else:
            skipped[employee_no] = "ALREADY_OPENED"
    await db.commit()
    notification_status = "queued" if accepted else "not_requested"
    return ResultOpeningBatchResponse(accepted_employee_nos=accepted, skipped_employee_nos=[employee_no for employee_no in selected if employee_no in skipped], skipped_reasons=skipped, notification_status=notification_status, manual_opening_enabled=manual_opening_enabled)


def _result_reference_kind(source):
    template = (source.config or {}).get("template") or {}
    return "reviewer_360" if (source.node_type == "evaluation" and (
        node_role_code(template) == ROLE_REVIEWER_360 or template.get("executor_label") == "360°评估人"
    )) else "node"


async def _normalize_result_region_kinds(result, project, db):
    if not isinstance(result, dict) or not isinstance(result.get("regions"), list):
        return result
    if not any(region.get("kind") == "reference" and region.get("reference_kind") in {None, "node"}
               for region in result["regions"]):
        return result
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ))).scalars().all())
    nodes = [node for node in nodes if node.project_id == project.id]
    views = [node for node in nodes if node.node_type == "result_view"]
    if len(views) != 1:
        return result
    view = views[0]
    relations = [content for content in ((view.config or {}).get("template") or {}).get("content") or []
                 if content.get("content_slot") == "reference" and content.get("reference_kind") == "node"]
    if not relations:
        return result
    source_by_id = {source.node_id: source for source in nodes}
    kind_by_region_key = {}
    for relation in relations:
        relation_id = str(relation.get("content_id") or relation.get("id") or "")
        if not relation_id or sum(str(item.get("content_id") or item.get("id") or "") == relation_id for item in relations) != 1:
            continue
        source = source_by_id.get(str(relation.get("reference_value") or ""))
        if (source is not None and "template" in (source.config or {})
                and _result_reference_kind(source) == "reviewer_360"):
            kind_by_region_key[f"reference:{relation_id}"] = "reviewer_360"
    if not kind_by_region_key:
        return result
    normalized = deepcopy(result)
    normalized["regions"] = [
        {**region, "reference_kind": kind_by_region_key.get(region.get("key"), region.get("reference_kind"))}
        if (region.get("kind") == "reference" and region.get("reference_kind") in {None, "node"}
            and region.get("key") in kind_by_region_key) else region
        for region in normalized["regions"]
    ]
    return normalized


async def _employee_result_regions(project, view, final_tasks, contents, employee_no, context, db, *, include_external_references=True):
    template = (view.config or {}).get("template") or {}
    title = _task_content_page_name(view)
    regions = [{"key": "result", "kind": "result", "title": title, "contents": contents}]
    snapshot_id = final_tasks[0].member_snapshot_id
    relations = [content for content in template.get("content") or [] if content.get("content_slot") == "reference"]
    for relation in relations:
        relation_id = str(relation.get("content_id") or relation.get("id") or "")
        if not relation_id or (relation.get("settings") or {}).get("allowView") is False or any(region["key"] == f"reference:{relation_id}" for region in regions):
            continue
        page_name = (relation.get("reference_settings") or {}).get("page_name")
        region = {"key": f"reference:{relation_id}", "kind": "reference", "title": page_name or relation.get("name") or "参考内容", "contents": [], "status": "unavailable"}
        more_reference = _more_reference_config(relation)
        if more_reference is not None:
            if not any(item.get("reference_kind") == "more_reference" for item in regions):
                region.update(reference_kind="more_reference", title=more_reference[0], more_reference_units=more_reference[1])
                regions.append(region)
            continue
        regions.append(region)
        if relation.get("reference_kind") == "more" and relation.get("reference_value") == "okr":
            if not include_external_references:
                continue
            okr_content = await cycle_okr_content(db, employee_no, project.cycle_ref, context)
            region.update(reference_kind="okr", title=page_name or relation.get("name") or "OKR",
                          status="completed" if okr_content["okr"] else "not_started", **okr_content)
            continue
        if relation.get("reference_kind") != "node":
            continue
        region["reference_kind"] = "node"
        source = await db.scalar(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
            PerformanceProjectNodeSnapshot.node_id == str(relation.get("reference_value") or ""),
        ))
        if source is None or source.node_type not in {"work_summary", "evaluation", "calibration", "result_communication", "result_reconsideration"}:
            continue
        region["title"] = page_name or source.name
        source_template = (source.config or {}).get("template") or {}
        if "template" not in (source.config or {}) or getattr(source, "project_id", project.id) != project.id:
            continue
        reviewer_360 = _result_reference_kind(source) == "reviewer_360"
        if reviewer_360:
            region["reference_kind"] = "reviewer_360"
        tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project.id,
            PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id == snapshot_id,
            PerformanceNodeTask.target_employee_no == employee_no,
            PerformanceNodeTask.node_snapshot_id == source.id,
            PerformanceNodeTask.status == "completed",
            PerformanceNodeTask.submitted_at.is_not(None),
            PerformanceNodeTask.revoked_at.is_(None),
        ).order_by(PerformanceNodeTask.id))).scalars().all())
        tasks = [task for task in tasks if (
            task.project_id == project.id and task.cycle_ref == project.cycle_ref and task.member_snapshot_id == snapshot_id
            and task.target_employee_no == employee_no and task.node_snapshot_id == source.id
            and task.status == "completed" and task.submitted_at is not None and getattr(task, "revoked_at", None) is None
        )]
        handler_names = {}
        reviewer_policy = {"visibility": "named", "tasks": tasks, "description_allowed": {}, "description_values": {}}
        if reviewer_360:
            from app.performance.reviewer_360_policy_service import project_reviewer_360_visibility
            reviewer_policy = await project_reviewer_360_visibility(project, snapshot_id, employee_no, source, tasks, employee_no, db)
            tasks = list(reviewer_policy.get("tasks") or [])
            if reviewer_policy["visibility"] != "named":
                from secrets import SystemRandom
                SystemRandom().shuffle(tasks)
                region.update(visibility=reviewer_policy["visibility"], detail_mode=reviewer_policy.get("detail_mode", "hidden" if not tasks else "all"))
        if reviewer_360 and tasks and reviewer_policy.get("visibility") == "named":
            rows = (await db.execute(select(
                PerformanceAuthorizationSnapshotPerson.employee_no, PerformanceAuthorizationSnapshotPerson.display_name,
            ).join(PerformanceProjectMemberSnapshot,
                PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
            ).where(
                PerformanceProjectMemberSnapshot.id == snapshot_id,
                PerformanceProjectMemberSnapshot.project_id == project.id,
                PerformanceProjectMemberSnapshot.cycle_ref == project.cycle_ref,
                PerformanceAuthorizationSnapshotPerson.employee_no.in_([task.handler_ref for task in tasks]),
            ))).all()
            handler_names = dict(rows)
        for task in tasks:
            if reviewer_360:
                hydrated = await _self_summary_template(task, source, db)
                schema, answers = project_reference_content(hydrated, relation, task.answers or {})
            else:
                _, answers = await _task_visible_content(task, source, db)
                schema, answers = project_reference_content(await _self_summary_template(task, source, db), relation, answers)
            if schema:
                content = {"form_schema": schema, "answers": answers}
                if reviewer_360:
                    if reviewer_policy.get("visibility") == "named":
                        content["task_id"] = task.id
                        content["reviewer"] = {"employee_no": str(task.handler_ref), "display_name": handler_names.get(str(task.handler_ref)) or str(task.handler_ref)}
                    else:
                        content["display_key"] = f"anonymous-{len(region['contents']) + 1}"
                        content["reviewer"] = {"display_name": "匿名评估人"}

                if not reviewer_360:
                    content["task_id"] = task.id
                region["contents"].append(content)
        region["status"] = "completed" if region["contents"] else "not_started"
    by_key = {region["key"]: region for region in regions}
    order = list(dict.fromkeys(template.get("content_region_order") or []))
    order.extend(region["key"] for region in regions if region["key"] not in order)
    return [by_key[key] for key in order if key in by_key]


@router.get("/workbench/projects/{project_id}/results", dependencies=[Depends(okr_http_scope)])
async def read_my_project_results(
    project_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    try:
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    except PerformanceIdentityMappingNotFound:
        raise HTTPException(status_code=404, detail="RESULT_NOT_FOUND") from None
    if actor.actor_type != "EMPLOYEE":
        raise HTTPException(status_code=404, detail="RESULT_NOT_FOUND")
    if is_history(project) and project.id not in (await resolve_frontend_access(db, context)).member_project_ids:
        raise HTTPException(404, "RESULT_NOT_FOUND")
    appeal = await db.scalar(select(PerformanceResultReconsideration).where(
        PerformanceResultReconsideration.project_id == project_id,
        PerformanceResultReconsideration.employee_no == actor.actor_ref,
        PerformanceResultReconsideration.withdrawn_at.is_(None),
    ))
    if appeal is not None and getattr(appeal, "closed_at", None) is not None and getattr(appeal, "effective_result", None) is not None:
        opening = await db.scalar(select(PerformanceResultOpening).where(
            PerformanceResultOpening.project_id == project_id,
            PerformanceResultOpening.employee_no == actor.actor_ref,
        ))
        if (opening is None or (appeal.result_snapshot or {}).get("opening_id") != opening.id
                or (appeal.result_snapshot or {}).get("member_snapshot_id") != appeal.member_snapshot_id
                or appeal.effective_result.get("project_id") != project.id
                or appeal.effective_result.get("employee_no") != actor.actor_ref):
            raise HTTPException(404, "RESULT_NOT_FOUND")
        from copy import deepcopy
        result = await _normalize_result_region_kinds(deepcopy(appeal.effective_result), project, db)
        config = ((project.settings or {}).get("anonymous_360_snapshot") or {}).get("config") or {}
        if config.get("enable"):
            from secrets import SystemRandom
            from app.performance.reviewer_360_policy_service import project_reviewer_360_visibility
            for region in result.get("regions") or []:
                if region.get("reference_kind") != "reviewer_360":
                    continue
                if region.get("visibility") in {"anonymous", "hidden"}:
                    continue
                entries = region.get("contents") or []
                task_ids = [entry["task_id"] for entry in entries if entry.get("task_id") is not None]
                source_tasks = list((await db.execute(select(PerformanceNodeTask).where(
                    PerformanceNodeTask.id.in_(task_ids), PerformanceNodeTask.project_id == project.id,
                    PerformanceNodeTask.cycle_ref == project.cycle_ref,
                    PerformanceNodeTask.member_snapshot_id == appeal.member_snapshot_id,
                    PerformanceNodeTask.target_employee_no == actor.actor_ref,
                    PerformanceNodeTask.revoked_at.is_(None),
                ))).scalars().all()) if task_ids else []
                source_nodes = {task.node_snapshot_id for task in source_tasks}
                if len(source_nodes) != 1:
                    region.update(contents=[], visibility="hidden", detail_mode="hidden")
                    continue
                node = await db.get(PerformanceProjectNodeSnapshot, next(iter(source_nodes)))
                policy = await project_reviewer_360_visibility(project, appeal.member_snapshot_id, actor.actor_ref, node, source_tasks, actor.actor_ref, db)
                if policy["visibility"] == "named":
                    continue
                allowed_ids = {task.id for task in policy["tasks"]}
                projected = [{"form_schema": entry["form_schema"], "answers": entry["answers"], "reviewer": {"display_name": "匿名评估人"}} for entry in entries if entry.get("task_id") in allowed_ids]
                SystemRandom().shuffle(projected)
                region.update(contents=[{**entry, "display_key": f"anonymous-{index + 1}"} for index, entry in enumerate(projected)], visibility=policy["visibility"], detail_mode=policy.get("detail_mode", "all"))
    else:
        result, _opening, _snapshot_id, _final_template = await _published_employee_result(project, actor.actor_ref, context, db)
    await hydrate_avatar_rows(db, (
        entry["reviewer"] for region in result.get("regions") or []
        if region.get("reference_kind") == "reviewer_360" and region.get("visibility") in {None, "named"}
        for entry in region.get("contents") or [] if entry.get("task_id") is not None and entry.get("reviewer")
    ))
    return result


async def _published_employee_result(project, employee_no, context, db, *, lock=False, include_external_references=True):
    opening_statement = select(PerformanceResultOpening).where(
        PerformanceResultOpening.project_id == project.id,
        PerformanceResultOpening.employee_no == employee_no,
    )
    opening = await db.scalar(opening_statement.with_for_update() if lock else opening_statement)
    if opening is None:
        raise HTTPException(status_code=404, detail="RESULT_NOT_FOUND")
    state, bound_tasks, snapshot_id = await _published_result_binding(project, employee_no, opening, db, lock=lock)
    view, final, _previous, members, tasks, schema = state
    final_tasks = bound_tasks
    effective = await _effective_member_result(project.id, project.cycle_ref, snapshot_id, employee_no, db)
    source = effective["source_task"]
    projected_tasks = [SimpleNamespace(id=source.id, target_employee_no=employee_no, status="completed",
        submitted_at=source.submitted_at, answers=effective["answers"])] if source is not None else []
    final_template = (final.config or {}).get("template") or {}
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    source_templates = [
        {**((node.config or {}).get("template") or {}), "node_type": node.node_type,
         "order": getattr(node, "node_order", 0), "_source_snapshot_id": node.id}
        for node in nodes if node.id != final.id and getattr(node, "project_id", project.id) == project.id
        and "template" in (node.config or {})
    ]
    sources = result_view_content_sources([{**final_template, "include_final_result": True}, *source_templates])
    view_template = (view.config or {}).get("template") or {}
    view_ids = {str(content.get("content_id") or content.get("id") or "")
                for content in view_template.get("content") or [] if content.get("content_slot") == "view"}
    view_ids.update(str(value) for value in (view_template.get("content_bindings") or {}).get("view") or [])
    source_nodes = {template["_source_snapshot_id"] for content_id, (template, _) in sources.items()
                    if content_id in view_ids and "_source_snapshot_id" in template}
    source_tasks = []
    if source_nodes:
        source_tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project.id,
            PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id == snapshot_id,
            PerformanceNodeTask.target_employee_no == employee_no,
            PerformanceNodeTask.node_snapshot_id.in_(source_nodes),
            PerformanceNodeTask.status == "completed",
            PerformanceNodeTask.submitted_at.is_not(None),
            PerformanceNodeTask.revoked_at.is_(None),
        ).order_by(PerformanceNodeTask.id))).scalars().all())
        source_tasks = [task for task in source_tasks if task.project_id == project.id
                        and task.cycle_ref == project.cycle_ref and task.member_snapshot_id == snapshot_id
                        and task.target_employee_no == employee_no and task.node_snapshot_id in source_nodes
                        and task.status == "completed" and task.submitted_at is not None
                        and getattr(task, "revoked_at", None) is None]
    source_tasks_by_content = {
        content_id: [task for task in source_tasks if task.node_snapshot_id == template["_source_snapshot_id"]]
        for content_id, (template, _) in sources.items() if "_source_snapshot_id" in template
    }
    contents = project_result_view_contents(
        view_template, final_template, projected_tasks, employee_no=employee_no,
        source_templates=source_templates, source_tasks_by_content=source_tasks_by_content,
    )
    results = []
    for content in contents:
        for section in content["form_schema"]:
            for field in section.get("fields") or []:
                if field.get("type") != "rating":
                    continue
                option = _matrix_rating_value(content["answers"].get(field["id"]), field.get("options") or [])
                if option is not None:
                    results.append({"task_id": content["task_id"], "field_id": field["id"], "option_id": str(option["id"]), "label": str(option.get("label") or "")})
    result_region_options = {} if include_external_references else {"include_external_references": False}
    regions = await _employee_result_regions(project, view, final_tasks, contents, employee_no, context, db, **result_region_options)
    result = {"project_id": project.id, "employee_no": employee_no, "results": results, "contents": contents, "content_page_name": _task_content_page_name(view), "regions": regions}
    return result, opening, snapshot_id, (final.config or {}).get("template") or {}


async def _published_result_binding(project, employee_no, opening, db, *, lock=False):
    version = opening.result_version or {}
    statement = select(PerformanceNodeTask).join(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceNodeTask.member_snapshot_id,
    ).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref,
        PerformanceNodeTask.target_employee_no == employee_no,
        PerformanceProjectMemberSnapshot.project_id == project.id,
        PerformanceProjectMemberSnapshot.cycle_ref == project.cycle_ref,
    )
    if version:
        statement = statement.where(PerformanceNodeTask.id.in_([int(key) for key in version if str(key).isdigit()]))
    else:
        statement = statement.join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
            PerformanceProjectNodeSnapshot.config["template"]["include_final_result"].as_boolean().is_(True),
        )
    ordered_tasks = statement.order_by(PerformanceNodeTask.id)
    if lock:
        ordered_tasks = ordered_tasks.with_for_update(of=PerformanceNodeTask).execution_options(populate_existing=True)
    bound_tasks = list((await db.execute(ordered_tasks)).scalars().all())
    snapshot_ids = {task.member_snapshot_id for task in bound_tasks}
    if ((version and {str(task.id) for task in bound_tasks} != set(version)) or len(snapshot_ids) != 1 or None in snapshot_ids
            or any(task.project_id != project.id or task.cycle_ref != project.cycle_ref or task.target_employee_no != employee_no for task in bound_tasks)):
        raise HTTPException(status_code=404, detail="RESULT_NOT_FOUND")
    snapshot_id = next(iter(snapshot_ids))
    state = await _opening_state(project, db, include_history=True, member_snapshot_id=snapshot_id, employee_no=employee_no)
    if state is None:
        raise HTTPException(status_code=404, detail="RESULT_NOT_FOUND")
    _view, final, _previous, members, _tasks, _schema = state
    if (not any(member.employee_no == employee_no for member in members)
            or any(task.node_snapshot_id != final.id for task in bound_tasks)
            or (not version and any(task.status != "completed" or task.submitted_at is None or getattr(task, "revoked_at", None) is not None for task in bound_tasks))):
        raise HTTPException(status_code=404, detail="RESULT_NOT_FOUND")
    return state, bound_tasks, snapshot_id


@router.get("/tasks/{task_id}/performance-reference")
async def get_task_performance_reference(
    task_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    return await _task_performance_reference(task_id, context, db, include_ongoing=True)


async def _task_performance_reference(task_id, context, db, *, opening_id=None, include_ongoing=False):
    task, node = await _self_summary_task(task_id, context, db, "evaluation")
    project = await db.get(PerformanceProject, task.project_id)
    reference = _snapshot_more_reference(node)
    if reference is None:
        raise HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND")
    if task.task_kind == "calibration":
        if (context.management_role or not _calibration_performance_reference_source(task, node, project, reference[1])
                or not _task_is_available(task, node, project)):
            raise HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND")
    else:
        try:
            actor = await resolve_trusted_performance_actor(db, context, cycle_ref=task.cycle_ref, require_employee_identity=True)
        except PerformanceIdentityMappingNotFound:
            raise HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND") from None
        if not _can_read_performance_reference(task, node, project, actor, context, reference[1]):
            raise HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND")
    member = await db.scalar(select(PerformanceProjectMember).join(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceProjectMember.snapshot_id,
    ).where(
        PerformanceProjectMemberSnapshot.project_id == project.id,
        PerformanceProjectMemberSnapshot.cycle_ref == task.cycle_ref,
        PerformanceProjectMember.snapshot_id == task.member_snapshot_id,
        PerformanceProjectMember.employee_no == task.target_employee_no,
    ))
    if member is None:
        raise HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND")
    summary = await _performance_reference_summary(reference, project, task.target_employee_no, db, context,
        opening_id=opening_id, include_current=task.task_kind != "calibration")
    if not include_ongoing:
        if task.task_kind == "calibration":
            summary["_visibility_role"] = "adjuster"
        else:
            summary["_source_task"] = task
            if task.task_kind == "result_communication":
                summary["_visibility_role"] = await resolve_subject_visibility_role(db, context, str(actor.actor_ref), member, node, project)
    if not include_ongoing and opening_id is not None:
        return summary
    if task.task_kind == "evaluation":
        summary["ongoing_records"] = await _ongoing_performance_references(task, actor, context, db)
    else:
        summary["ongoing_records"] = await _current_ongoing_reference(project, task.target_employee_no, db, task)
    return summary


def _unopened_result(project_id, cycle_ref, employee_no):
    return ~select(PerformanceResultOpening.id).where(
        PerformanceResultOpening.project_id == project_id,
        PerformanceResultOpening.cycle_ref == cycle_ref,
        PerformanceResultOpening.employee_no == employee_no,
        PerformanceResultOpening.opened_at <= datetime.now(UTC),
    ).exists()


async def _current_ongoing_reference(project, employee_no, db, task=None):
    if project.status != PROJECT_STATUS_STARTED:
        return []
    cycle = await db.scalar(select(PerformanceCycle).where(
        PerformanceCycle.cycle_ref == project.cycle_ref,
        _unopened_result(project.id, project.cycle_ref, employee_no),
    ))
    return [_ongoing_performance_reference_record(cycle, task)] if cycle is not None else []


async def _ongoing_performance_references(source, actor, context, db):
    latest_snapshot = select(func.max(PerformanceProjectMemberSnapshot.id)).where(
        PerformanceProjectMemberSnapshot.project_id == PerformanceProject.id,
    ).correlate(PerformanceProject).scalar_subquery()
    statement = select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject, PerformanceCycle).select_from(PerformanceNodeTask).options(load_only(
        PerformanceNodeTask.id, PerformanceNodeTask.node_snapshot_id, PerformanceNodeTask.project_id,
        PerformanceNodeTask.cycle_ref, PerformanceNodeTask.handler_ref, PerformanceNodeTask.target_employee_no,
        PerformanceNodeTask.member_snapshot_id, PerformanceNodeTask.task_kind, PerformanceNodeTask.status, PerformanceNodeTask.submitted_at,
        PerformanceNodeTask.revoked_at, PerformanceNodeTask.available_at, PerformanceNodeTask.due_at,
    )).join(
        PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id,
    ).join(
        PerformanceCycle, PerformanceCycle.cycle_ref == PerformanceProject.cycle_ref,
    ).join(
        PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
    ).join(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceNodeTask.member_snapshot_id,
    ).join(
        PerformanceProjectMember, and_(PerformanceProjectMember.snapshot_id == PerformanceProjectMemberSnapshot.id,
                                        PerformanceProjectMember.employee_no == PerformanceNodeTask.target_employee_no),
    ).where(
        PerformanceProject.status == PROJECT_STATUS_STARTED,
        PerformanceProject.cycle_ref == PerformanceNodeTask.cycle_ref,
        PerformanceProjectMemberSnapshot.project_id == PerformanceProject.id,
        PerformanceProjectMemberSnapshot.cycle_ref == PerformanceProject.cycle_ref,
        or_(PerformanceNodeTask.id == source.id, PerformanceProjectMemberSnapshot.id == latest_snapshot),
        PerformanceProjectNodeSnapshot.node_type == "evaluation",
        PerformanceNodeTask.target_employee_no == source.target_employee_no,
        PerformanceNodeTask.task_kind == "evaluation",
        PerformanceNodeTask.revoked_at.is_(None),
        _unopened_result(PerformanceProject.id, PerformanceProject.cycle_ref, source.target_employee_no),
        PerformanceNodeTask.handler_ref == str(actor.actor_ref),
        task_handler_condition(str(actor.actor_ref)),
    ).order_by((PerformanceNodeTask.id == source.id).desc(), PerformanceCycle.start_at.desc(),
               PerformanceCycle.id.desc(), PerformanceNodeTask.id.desc())
    records = []
    actors = {source.cycle_ref: actor}
    seen = set()
    for task, node, project, cycle in (await db.execute(statement)).all():
        if cycle.id in seen:
            continue
        if cycle.cycle_ref not in actors:
            try:
                excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
                actors[cycle.cycle_ref] = None if task.target_employee_no in excluded else await resolve_trusted_performance_actor(
                    db, context, cycle_ref=cycle.cycle_ref, require_employee_identity=True,
                )
            except (PerformanceIdentityMappingNotFound, HTTPException) as exc:
                if isinstance(exc, HTTPException) and exc.status_code != 403:
                    raise
                actors[cycle.cycle_ref] = None
        config = _snapshot_more_reference(node)
        if config is None or not _can_read_performance_reference(task, node, project, actors[cycle.cycle_ref], context, config[1]):
            continue
        seen.add(cycle.id)
        records.append(_ongoing_performance_reference_record(cycle, task))
    return records


def _ongoing_performance_reference_record(cycle, task):
    return {"key": f"cycle:{cycle.id}", "cycle_name": cycle.name, "start_at": cycle.start_at, "end_at": cycle.end_at,
            "status_label": "进行中", **({"read_task_id": str(task.id)} if task else {})}


async def _performance_reference_summary(reference, project, employee_no, db, context, *, opening_id=None, team=False, include_current=True):
    return {
        "page_name": reference[0], "performance_title": (reference[1].get("performance") or {}).get("name") or "绩效信息",
        "records": await _performance_reference_records(project.cycle_ref, employee_no, db, context, opening_id=opening_id, project_id=project.id if include_current else None, team=team),
    }


async def _performance_reference_records(cycle_ref, employee_no, db, context, *, opening_id=None, project_id=None, team=False):
    current_end = select(PerformanceCycle.end_at).where(PerformanceCycle.cycle_ref == cycle_ref).scalar_subquery()
    statement = select(PerformanceResultOpening, PerformanceProject, PerformanceCycle).join(
        PerformanceProject, PerformanceProject.id == PerformanceResultOpening.project_id,
    ).join(PerformanceCycle, PerformanceCycle.cycle_ref == PerformanceProject.cycle_ref).where(
        PerformanceResultOpening.employee_no == employee_no,
        PerformanceResultOpening.cycle_ref == PerformanceProject.cycle_ref,
        PerformanceResultOpening.opened_at <= datetime.now(UTC),
        PerformanceProject.status.in_([PROJECT_STATUS_STARTED, "ARCHIVED"]),
        or_(PerformanceCycle.end_at < current_end, PerformanceProject.id == project_id),
    )
    if opening_id is not None:
        statement = statement.where(PerformanceResultOpening.id == opening_id)
    candidates = (await db.execute(statement.order_by(
        PerformanceCycle.end_at.desc(), PerformanceCycle.id.desc(), PerformanceResultOpening.id.desc(),
    ))).all()
    records, allowed = [], {}
    for opening, project, cycle in candidates:
        if project.cycle_ref not in allowed:
            try:
                allowed[project.cycle_ref] = employee_no not in await excluded_employee_nos(db, context, project.cycle_ref)
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                allowed[project.cycle_ref] = False
        if not allowed[project.cycle_ref]:
            continue
        if team and project.id != project_id:
            from app.performance.result_view_scope import resolve_result_view_scope
            try:
                scope = await resolve_result_view_scope(db, context, cycle_id=cycle.id, kind="team", project_id=project.id, employee_no=employee_no)
            except PerformanceIdentityMappingNotFound:
                continue
            except HTTPException as exc:
                if exc.status_code not in (403, 404):
                    raise
                continue
            if employee_no not in scope.scopes.get(project.id, set()):
                continue
        try:
            state, _, snapshot_id = await _published_result_binding(project, employee_no, opening, db)
        except HTTPException as exc:
            if (exc.status_code, exc.detail) not in {(404, "RESULT_NOT_FOUND"), (409, "CALIBRATION_SOURCE_CONFLICT")}:
                raise
            continue
        view, final, _, _, _, _ = state
        effective = final._effective_results.get((snapshot_id, employee_no))
        if not effective or effective["source_task"] is None:
            continue
        if effective["source_kind"] == "result_reconsideration":
            appeal = await db.scalar(select(PerformanceResultReconsideration).where(
                PerformanceResultReconsideration.project_id == project.id,
                PerformanceResultReconsideration.member_snapshot_id == snapshot_id,
                PerformanceResultReconsideration.employee_no == employee_no,
                PerformanceResultReconsideration.withdrawn_at.is_(None),
            ))
            if appeal is None or (appeal.result_snapshot or {}).get("opening_id") != opening.id:
                continue
        source = effective["source_task"]
        contents = project_result_view_contents(
            (view.config or {}).get("template") or {}, (final.config or {}).get("template") or {},
            [SimpleNamespace(id=source.id, target_employee_no=employee_no, status="completed",
                             submitted_at=source.submitted_at, answers=effective["answers"])], employee_no=employee_no,
        )
        ratings = []
        for content in contents:
            for section in content["form_schema"]:
                for field in section.get("fields") or []:
                    if field.get("type") == "rating":
                        option = _matrix_rating_value(content["answers"].get(field["id"]), field.get("options") or [])
                        if option is not None and option.get("label"):
                            ratings.append({"name": field["label"], "value": str(option["label"]),
                                            **{key: option[key] for key in ("code", "color")
                                               if isinstance(option.get(key), str) and option[key]}})
        if not ratings and project.id != project_id:
            continue
        records.append({"opening_id": opening.id, "cycle_name": cycle.name, "start_at": cycle.start_at,
                        "end_at": cycle.end_at, "ratings": ratings})
    return records


def _latest_member_snapshot_statement(project_id: int):
    latest_snapshot = (
        select(func.max(PerformanceProjectMemberSnapshot.id))
        .where(PerformanceProjectMemberSnapshot.project_id == project_id)
        .scalar_subquery()
    )
    return latest_snapshot


_MEMBER_SNAPSHOT_ATTRS = {
    "company_org", "department_2", "department_3", "department_4", "department_5", "employment_status",
    "employee_type", "job_family", "job_category", "standard_position", "position_level",
}
_MEMBER_SNAPSHOT_FIELDS = _MEMBER_SNAPSHOT_ATTRS | {"department", "job_sequence", "hire_date"}
_MEMBER_MASKED_FIELDS = (_MEMBER_SNAPSHOT_FIELDS - {"standard_position"}) | {"direct_supervisor"}


def _member_snapshot_values(member, keys):
    values = {key: getattr(member, key) for key in keys & _MEMBER_SNAPSHOT_ATTRS}
    if "department" in keys:
        values["department"] = organization_leaf(member)
    if "job_sequence" in keys:
        values["job_sequence"] = format_job_sequence(member.job_family, member.job_category)
    if "hire_date" in keys:
        values["hire_date"] = member.hire_date.isoformat() if member.hire_date else None
    return values


async def _delegation_snapshot_people(db, snapshot_id, cache):
    if snapshot_id is None:
        return {}
    if snapshot_id not in cache:
        snapshot = await db.get(PerformanceProjectMemberSnapshot, snapshot_id)
        people = list((await db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
        ))).scalars().all()) if snapshot is not None else []
        cache[snapshot_id] = {person.employee_no: person for person in people}
    return cache[snapshot_id]


def _manager_delegation_roles(member, handler_ref, levels, people):
    manager = getattr(member, "direct_supervisor_employee_no", None)
    visited = {getattr(member, "employee_no", None)}
    depth = 0
    while manager and manager not in visited:
        visited.add(manager)
        level, label = (("DIRECT_MANAGER", "直属上级"), ("LEVEL_1_MANAGER", "隔 1 级上级"), ("LEVEL_2_MANAGER", "隔 2 级上级"), ("LEVEL_3_MANAGER_PLUS", "隔 3 级上级及以上"))[min(depth, 3)]
        if level in levels and str(handler_ref) == str(manager):
            return [("DIRECT_SUPERVISOR" if depth == 0 else level, label)]
        manager = getattr(people.get(manager), "direct_supervisor_employee_no", None)
        depth += 1
    return []


async def _member_task_options(
    member: PerformanceProjectMember,
    tasks: list[PerformanceNodeTask],
    stages: dict[int, dict],
    active_by_task: dict[int, list[PerformanceNodeTaskAuthorization]] | None,
    progress_scope: set[str] | None,
    project: PerformanceProject,
    context: PerformanceAccessContext,
    actor_ref: str,
    db: AsyncSession,
    people_cache: dict | None = None,
    *,
    management_only: bool = False,
) -> list[ProjectMemberTaskOption]:
    cache = people_cache if people_cache is not None else {}
    people = await _delegation_snapshot_people(db, getattr(member, "snapshot_id", None), cache)
    reconsideration_nodes = {node_id for node_id, stage in stages.items() if stage["node"].node_type == "result_reconsideration"}
    if reconsideration_nodes and getattr(member, "snapshot_id", None) is not None and getattr(project, "id", None) is not None:
        appeal_key = ("appeals", project.id, member.snapshot_id)
        if appeal_key not in cache:
            appeals = list((await db.execute(select(PerformanceResultReconsideration).where(
                PerformanceResultReconsideration.project_id == project.id,
                PerformanceResultReconsideration.member_snapshot_id == member.snapshot_id,
                PerformanceResultReconsideration.node_snapshot_id.in_(reconsideration_nodes),
                PerformanceResultReconsideration.withdrawn_at.is_(None),
            ))).scalars().all())
            cache[appeal_key] = {appeal.employee_no: appeal for appeal in appeals if isinstance(appeal, PerformanceResultReconsideration)}
        appeal = cache[appeal_key].get(getattr(member, "employee_no", None))
        if appeal is not None and not any(task.node_snapshot_id == appeal.node_snapshot_id for task in tasks):
            row = await _virtual_reconsideration_task(db, project.id, -appeal.id)
            if row is not None:
                tasks = [*tasks, row[0]]
    options: list[ProjectMemberTaskOption] = []
    for task in tasks:
        if task.node_snapshot_id not in stages or getattr(task, "revoked_at", None) is not None:
            continue
        stage = stages[task.node_snapshot_id]
        node = stage["node"]
        template = (node.config or {}).get("template") or {}
        executor_config = template.get("executor_config")
        role_candidates: list[tuple[str, str]] = []
        if executor_config is not None or node.node_type == "result_reconsideration":
            roles = executor_config.get("roles", []) if isinstance(executor_config, dict) and executor_config.get("mode") == "MULTI_ROLE" else normalize_executor_config(executor_config)["roles"]
            for role in roles:
                role_type = role.get("type")
                if role_type == "REAL_LINE_MANAGER":
                    role_candidates.extend(_manager_delegation_roles(member, task.handler_ref, set(role.get("levels") or []), people))
                elif role_type == "SPECIFIED_PERSON" and any(str(person["employee_no"]) == str(task.handler_ref) for person in role["people"]):
                    role_candidates.append(("SPECIFIED_PERSON", "指定人员"))
            if node.node_type == "result_reconsideration" and not role_candidates:
                from app.performance.reconsideration_service import _fallback_employee_nos

                handler = str(task.handler_ref or "")
                if handler in _fallback_employee_nos(project, node) and handler in people:
                    role_candidates.append(("SPECIFIED_PERSON", "指定人员"))
                elif handler and any(role.get("type") == "HRBP" for role in roles):
                    role_candidates.append(("HRBP", "HRBP"))
        else:
            role_code = node_role_code(template)
            types = set(template.get("executor_types") or [])
            if role_code == ROLE_LINE_MANAGER:
                role_candidates.extend(_manager_delegation_roles(member, task.handler_ref, types or {"DIRECT_MANAGER"}, people))
            if role_code == ROLE_PROJECT_MANAGER and str(task.handler_ref) == str(getattr(member, "project_manager_employee_no", None)):
                role_candidates.append(("PROJECT_MANAGER", "直属项目上级"))
            if role_code in {ROLE_DOTTED_MANAGER, ROLE_METRIC_EVALUATOR} and str(task.handler_ref or "").strip():
                role_candidates.append(("DOTTED_MANAGER" if role_code == ROLE_DOTTED_MANAGER else "METRIC_EVALUATOR", "虚线上级" if role_code == ROLE_DOTTED_MANAGER else "指标评价人"))
            if role_code is None and "HRBP" in types and str(task.handler_ref or "").strip():
                role_candidates.append(("HRBP", "HRBP"))
            if role_code is None and "SPECIFIED_PERSON" in types and any(
                role.get("type") == "SPECIFIED_PERSON" and any(str(person.get("employee_no")) == str(task.handler_ref) for person in role.get("people") or [])
                for role in (template.get("executor_config") or {}).get("roles") or []
            ):
                role_candidates.append(("SPECIFIED_PERSON", "指定人员"))
        if not role_candidates and not str(task.handler_ref or "").strip():
            role_candidates.append(("SPECIFIED_PERSON", "指定人员"))
        can_authorize = bool(role_candidates) and (not management_only or progress_scope is None or task.target_employee_no in progress_scope) and await _authorize_task_delegation(task, node, project, context, actor_ref, db, active_by_task, progress_scope)
        for role_key, role_label in role_candidates:
            handler_name = getattr(people.get(str(task.handler_ref)), "display_name", None)
            if not handler_name:
                handler_name = next((person.get("display_name") for role in ((executor_config or {}).get("roles") or []) for person in role.get("people") or [] if str(person.get("employee_no")) == str(task.handler_ref)), None)
            options.append(ProjectMemberTaskOption(
                task_id=task.id,
                stage_key=stage["key"],
                stage_id=getattr(node, "node_id", None),
                stage_label=str(getattr(node, "name", None) or stage["label"]),
                role_key=role_key,
                role_label=role_label,
                handler_ref=str(task.handler_ref or ""),
                handler_name=handler_name,
                can_authorize=can_authorize,
            ))
    return options


async def _task_authorization_members(project, scope, context, db, keyword, page, page_size, sort_by, sort_order, *, employee_no=None):
    if sort_by not in (None, "name"):
        raise HTTPException(status_code=403, detail="PROJECT_DATA_FORBIDDEN")
    snapshot_id = _latest_member_snapshot_statement(project.id)
    statement = select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == snapshot_id)
    if scope is not None:
        statement = statement.where(PerformanceProjectMember.employee_no.in_(scope))
    if employee_no is not None:
        statement = statement.where(PerformanceProjectMember.employee_no == employee_no)
    if isinstance(keyword, str) and keyword.strip():
        pattern = f"%{keyword.strip()}%"
        statement = statement.where(or_(PerformanceProjectMember.display_name.ilike(pattern), PerformanceProjectMember.employee_no.ilike(pattern)))
    total = await db.scalar(select(func.count()).select_from(statement.subquery()))
    name_order = PerformanceProjectMember.display_name.desc() if sort_order == "desc" else PerformanceProjectMember.display_name.asc()
    members = list((await db.execute(statement.order_by(name_order, PerformanceProjectMember.id).offset((page - 1) * page_size).limit(page_size))).scalars().all())
    stages = await _delegatable_stages(db, project)
    tasks = list((await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.member_snapshot_id == snapshot_id,
        PerformanceNodeTask.target_employee_no.in_([member.employee_no for member in members]),
        PerformanceNodeTask.revoked_at.is_(None),
    ))).scalars().all())
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    items = []
    people_cache = {}
    for member in members:
        options = await _member_task_options(member, [task for task in tasks if task.target_employee_no == member.employee_no], stages, None, scope, project, context, actor.actor_ref, db, people_cache)
        items.append(ProjectMemberResponse(
            id=member.id, root_review_id=member.id, project_id=project.id,
            employee_no=member.employee_no, display_name=member.display_name,
            task_id=next((option.task_id for option in options if option.can_authorize), None),
            can_authorize=any(option.can_authorize for option in options), task_map=options,
        ))
    await hydrate_member_identities(db, [(item, project.id, member.snapshot_id) for item, member in zip(items, members)], context=context)
    await hydrate_project_member_avatars(db, items)
    return ProjectMemberPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/projects/{project_id}/members/export", response_model=ProjectMemberPage)
async def export_project_members(
    project_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    sort_by: str | None = Query(default=None, max_length=256),
    sort_order: str | None = Query(default=None, pattern="^(asc|desc)$"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
):
    _enable_member_read_reuse(db)
    project = await _get_project(db, project_id)
    view_scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
    try:
        export_scope = await _project_data_scope(context, project, db, "performance.frontend.export-members")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        raise HTTPException(status_code=403, detail="PERFORMANCE_MEMBER_EXPORT_FORBIDDEN") from None
    scope = export_scope if view_scope is None else view_scope if export_scope is None else view_scope & export_scope
    schema = await _management_member_schema(context, db, project=project, scope=scope)
    exact = {"employee_nos": {employee_no}} if employee_no is not None else {}
    items, rating_columns = await _project_member_rows(project, scope, keyword, sort_by, sort_order, context, db, **exact)
    if filters is not None:
        cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
        items, _ = await _apply_member_filters(items, schema, filters, context, db, cycle_id=cycle.id, export=True,
            management_mode="members", authorized=[(project, scope)])
    await hydrate_project_member_rows(db, items, context=context, verified_view=True)
    return ProjectMemberPage(items=items, total=len(items), page=1, page_size=len(items), rating_columns=rating_columns, **schema)


@router.get("/projects/{project_id}/members", response_model=ProjectMemberPage)
async def list_project_members(
    project_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    sort_by: str | None = Query(default=None, max_length=256),
    sort_order: str | None = Query(default=None, pattern="^(asc|desc)$"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    matrix_level: str | None = None,
    matrix_rating: str | None = None,
    matrix_bu: str | None = None,
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    indicator_key: str | None = None,
):
    _enable_member_read_reuse(db)
    project = await _get_project(db, project_id)
    if bool(matrix_level) != bool(matrix_rating) or ((matrix_bu is not None or indicator_key is not None) and not (matrix_level and matrix_rating)):
        raise HTTPException(status_code=422, detail="MATRIX_DRILLDOWN_FILTERS_REQUIRED")
    try:
        scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        if matrix_level and matrix_rating or filters is not None and context.management_role:
            raise
        scope = await _task_management_scope(context, project, db, TASK_EVALUATION_AUTHORIZATION_KEY)
        return await _task_authorization_members(project, scope, context, db, keyword, page, page_size, sort_by, sort_order, **({"employee_no": employee_no} if employee_no is not None else {}))

    schema = await _management_member_schema(context, db, project=project, scope=scope)
    if matrix_level and matrix_rating:
        if filters is not None:
            scope = await _single_project_matrix_filtered_scope(project, scope, context, db, filters)
            filters = None
        scope = await _matrix_drilldown_scope(project, scope, matrix_level, matrix_rating, db, bu=matrix_bu, **(
            {"indicator_key": indicator_key} if indicator_key is not None else {}
        ))
    exact = {"employee_nos": {employee_no}} if employee_no is not None else {}
    if filters is None and isinstance(page, int) and sort_by in (None, "name") and sort_order != "desc":
        items, rating_columns, total = await _project_member_rows(project, scope, keyword, sort_by, sort_order, context, db, page=page, page_size=page_size, **exact)
        await hydrate_project_member_rows(db, items, context=context, verified_view=True)
        return ProjectMemberPage(items=items, total=total, page=page, page_size=page_size, rating_columns=rating_columns, **schema)
    projection = {"filter_keys": _member_filter_keys(filters) | ({sort_by} if sort_by else set())} if filters is not None else {}
    items, rating_columns = await _project_member_rows(project, scope, keyword, sort_by, sort_order, context, db, **exact, **projection)
    if filters is not None:
        cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
        items, _ = await _apply_member_filters(items, schema, filters, context, db, cycle_id=cycle.id,
            management_mode=None if matrix_level else "members", authorized=[(project, scope)])
    total = len(items)
    start = (page - 1) * page_size
    items = items[start:start + page_size]
    if filters is not None:
        items = await _materialize_member_page([(project, scope)], items, context, db)
    await hydrate_project_member_rows(db, items, context=context, verified_view=True)
    return ProjectMemberPage(items=items, total=total, page=page, page_size=page_size, rating_columns=rating_columns, **schema)


def _member_row_column_values(item, schema, *, stages=None):
    from app.performance.member_columns_service import _value
    values = {}
    for key in schema["allowed_column_keys"]:
        if key == "name":
            value = _value(item, "display_name")
        elif key.startswith("rating:"):
            value = (_value(item, "ratings", {}) or {}).get(key)
        elif key.startswith("stage:"):
            value = (stages or {}).get(key)
        else:
            value = _value(item, key)
        values[key] = value.model_dump() if hasattr(value, "model_dump") else value
    if isinstance(item, dict):
        item["column_values"] = values
    else:
        item.column_values = values


def _member_stage_values(tasks, nodes, project):
    result = {}
    for node in nodes:
        relevant = [task for task in tasks if task.node_snapshot_id == node.id and getattr(task, "revoked_at", None) is None]
        if not relevant:
            if node.node_type != "result_reconsideration":
                result[f"stage:{node.node_id}"] = "not_started"
            continue
        from app.performance.member_filters_service import stage_filter_field
        allowed_states = {option["value"] for option in stage_filter_field(node)["options"]}
        statuses = ["rejected" if "rejected" in allowed_states and task.status == "rejected" else "completed" if _task_completed(task) else _review_task_status(task, *[value.isoformat() if value else None for value in _task_window(task, node, project)]) for task in relevant]
        result[f"stage:{node.node_id}"] = "rejected" if all(value == "rejected" for value in statuses) else "completed" if all(value in {"completed", "rejected"} for value in statuses) else "overdue" if "overdue" in statuses else "pending" if "pending" in statuses else "not_started"
        if node.node_type == "result_reconsideration" and result[f"stage:{node.node_id}"] == "not_started":
            result.pop(f"stage:{node.node_id}")
    return result


async def _project_member_column_schema(project, scope, context, db, *, nodes=None, rating_columns=None, rating_metadata=None, members=None, actor_ref=None, rules=None, readonly=False):
    from app.performance.member_columns_service import column_schema, SNAPSHOT_PROFILE_FIELDS
    info = getattr(db, "info", None)
    cache = info.get("performance_member_read_columns") if isinstance(info, dict) else None
    key = (context, project.id, None if scope is None else frozenset(scope), readonly)
    if isinstance(cache, dict) and key in cache:
        return cache[key]["schema"]
    if nodes is None:
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
        ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    if rating_columns is None:
        final = _final_result_snapshot(nodes)
        rating_metadata = _task_rating_metadata(await _matrix_node_schema(final, project, db)) if final else []
        rating_columns = rating_metadata
    rules = rules or await load_subject_visibility_rules(db)
    if readonly:
        fields = set(rules["leader"])
    elif not _is_cycle_manager(context):
        fields = set(rules["hrbp" if await _limited_project_role(context, project, db, scope) else "activity_manager"])
    else:
        if members is None:
            statement = select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == _latest_member_snapshot_statement(project.id))
            if scope is not None:
                statement = statement.where(PerformanceProjectMember.employee_no.in_(scope))
            members = list((await db.execute(statement)).scalars().all())
        if actor_ref is None:
            actor_ref = str((await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)).actor_ref)
        fields = set()
        for member in members:
            role = await _member_visibility_role(context, project, member, scope, actor_ref, db)
            fields.update(rules[role])
        if not members:
            role = await _member_visibility_role(context, project, None, scope, actor_ref, db)
            fields.update(rules[role])
    schema = column_schema(rating_columns, fields, nodes, "management", available_profile_fields=SNAPSHOT_PROFILE_FIELDS | {"previous_position_level", "project_name", "hrbp"})
    if not readonly:
        schema["_exact_department_path"] = True
        schema["_resolve_filter_people"] = True
    from app.performance.member_filters_service import stage_filter_field, rating_filter_field, CURRENT_EMPLOYMENT_FIELD
    if "employment_status" in fields:
        schema["_filter_fields"] = [deepcopy(CURRENT_EMPLOYMENT_FIELD)]
    else:
        schema["_filter_fields"] = []
    if rating_metadata is None:
        final = _final_result_snapshot(nodes)
        rating_metadata = _task_rating_metadata(await _matrix_node_schema(final, project, db)) if final else []
    allowed_keys = set(schema["allowed_column_keys"])
    schema["_filter_fields"] += [stage_filter_field(node) for node in nodes] + [
        rating_filter_field(rating) for rating in rating_metadata if rating["key"] in allowed_keys]
    if isinstance(cache, dict):
        cache[key] = {"schema": schema, "nodes": nodes, "rating_columns": rating_columns, "metadata": rating_metadata, "rules": rules}
    return schema


async def _management_member_schema(context, db, *, project=None, scope=None, cycle_id=None, authorized=None, readonly=False):
    from app.performance.member_columns_service import SCHEMA_KEYS, member_default_keys
    if project is not None:
        return await _project_member_column_schema(project, scope, context, db, readonly=readonly)
    if authorized is None:
        if context.management_role:
            from app.performance.management_scope import management_projects
            authorized = await management_projects(cycle_id, context, db, ("performance.frontend.data-view",))
        else:
            access = await resolve_frontend_access(db, context)
            authorized = []
            for candidate, cycle in access.manage_projects:
                if cycle.id != cycle_id:
                    continue
                try:
                    candidate_scope = await _project_data_scope(context, candidate, db, "performance.frontend.data-view")
                except HTTPException as exc:
                    if exc.status_code == 403:
                        continue
                    raise
                authorized.append((candidate, candidate_scope))
    merged = {key: [] for key in (*SCHEMA_KEYS, "_filter_fields")}
    if not readonly:
        merged.update(_exact_department_path=True, _resolve_filter_people=True)
    for candidate, candidate_scope in authorized:
        schema = await _project_member_column_schema(candidate, candidate_scope, context, db, readonly=readonly)
        for key in (*SCHEMA_KEYS, "_filter_fields"):
            existing = {column["key"] for column in merged[key]} if key in {"columns", "_filter_fields"} else set(merged[key])
            for value in schema.get(key, []):
                identity = value["key"] if key in {"columns", "_filter_fields"} else value
                if identity not in existing:
                    merged[key].append(deepcopy(value) if key == "_filter_fields" else value)
                    existing.add(identity)
                elif key == "_filter_fields" and identity.startswith("rating:"):
                    target = next(field for field in merged[key] if field["key"] == identity)
                    option_ids = {option["value"] for option in target["options"]}
                    target["options"] = target["options"] + [option for option in value["options"] if option["value"] not in option_ids]
    merged["default_column_keys"] = member_default_keys(merged["default_column_keys"])
    return merged


def _sort_member_rows(items, sort_by, sort_order, rating_columns, schema=None):
    from app.performance.member_columns_service import column_schema, SNAPSHOT_PROFILE_FIELDS, _value
    if schema is None:
        schemas = [_value(item, "column_values", {}) or {} for item in items]
        if any(schemas):
            keys = list(dict.fromkeys(key for values in schemas for key in values))
            schema = {"sort_keys": keys}
        else:
            schema = column_schema(rating_columns, SNAPSHOT_PROFILE_FIELDS)
    if sort_by is not None and sort_by not in schema["sort_keys"]:
        raise HTTPException(status_code=422, detail="INVALID_MEMBER_SORT_KEY")
    if not sort_by or not sort_order:
        return
    def sort_value(item):
        values = _value(item, "column_values", {}) or {}
        value = values.get(sort_by, _value(item, "display_name" if sort_by == "name" else sort_by))
        if sort_by.startswith("rating:"):
            value = _value(value, "label") if value is not None else None
        if sort_by == "completion":
            completed, _, total = str(value or "0/0").partition("/")
            try:
                return float(completed) / float(total) if float(total or 0) else 0
            except ValueError:
                return 0
        return str(value or "").casefold()
    present, missing = [], []
    for item in items:
        value = (_value(item, "column_values", {}) or {}).get(sort_by, _value(item, "display_name" if sort_by == "name" else sort_by))
        (present if value is not None else missing).append(item)
    present.sort(key=sort_value, reverse=sort_order == "desc")
    items[:] = present + missing



async def _inject_is_manager_values(db: AsyncSession, items: list) -> None:
    """按字段设置的管理者判定标准，为成员注入 is_manager 值（manager/not_manager）。"""
    from app.performance.auth_rule_service import load_rule_roster_people
    from app.performance.field_settings_router import ManagerStandardPayload, _defaults
    from app.performance.member_columns_service import _value
    from app.performance.models import PerformanceManagerStandardSetting

    setting = await db.get(PerformanceManagerStandardSetting, 1)
    standard = _defaults() if setting is None else ManagerStandardPayload.model_validate(setting)
    people = await load_rule_roster_people(db)
    allowed_types = frozenset(standard.specific_employee_types)
    managers: set[str] = set()
    for person in people:
        if person.employment_status != "在职":
            continue
        supervisor = person.direct_supervisor_employee_no
        if not supervisor:
            continue
        if standard.manager_standard == "inservice_direct_underling" or person.employee_type in allowed_types:
            managers.add(supervisor)
    for item in items:
        employee_no = _value(item, "employee_no")
        if not employee_no:
            continue
        value = "manager" if employee_no in managers else "not_manager"
        if isinstance(item, dict):
            item.setdefault("filter_values", {})["is_manager"] = value
        else:
            item.filter_values = {**(getattr(item, "filter_values", None) or {}), "is_manager": value}


async def _management_group_filter(db, context, authorized):
    from app.performance.models import PerformanceFocusGroup
    from app.performance.result_view_scope import focus_group_members_for_project, normalize_focus_group_view_permission, visible_focus_groups

    if not authorized:
        return [], {}
    cycle_ref = authorized[0][0].cycle_ref
    groups = (await db.execute(select(PerformanceFocusGroup).where(
        PerformanceFocusGroup.cycle_ref == cycle_ref).order_by(PerformanceFocusGroup.name, PerformanceFocusGroup.id))).scalars().all()
    if not groups:
        return [], {}
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle_ref)
    groups = visible_focus_groups(groups, str(actor.actor_ref))
    if not groups:
        return [], {}
    scopes = {project.id: scope for project, scope in authorized}
    snapshots = select(PerformanceProjectMemberSnapshot.project_id.label("project_id"),
                       func.max(PerformanceProjectMemberSnapshot.id).label("snapshot_id")).where(
        PerformanceProjectMemberSnapshot.project_id.in_(scopes)).group_by(PerformanceProjectMemberSnapshot.project_id).subquery()
    rows = (await db.execute(select(snapshots.c.project_id, PerformanceProjectMember.employee_no).join(
        PerformanceProjectMember, PerformanceProjectMember.snapshot_id == snapshots.c.snapshot_id))).all()
    members = {}
    for project_id, employee_no in rows:
        if scopes[project_id] is None or employee_no in scopes[project_id]:
            members.setdefault(project_id, set()).add(employee_no)
    group_values = {}
    options = []
    for group in groups:
        identity = str(group.id)
        visible = False
        for project, _scope in authorized:
            refs = {str(ref) for ref in (group.activity_ids or [])}
            if group.project_ref:
                refs.add(str(group.project_ref))
            if group.tab != "semester" and not refs.intersection({str(project.id), project.project_ref}):
                continue
            targets = focus_group_members_for_project([group], project) & members.get(project.id, set())
            visible |= bool(targets) or normalize_focus_group_view_permission(group.view_permission) == 0
            for employee_no in targets:
                group_values.setdefault((project.id, employee_no), []).append(identity)
        if visible:
            options.append({"value": identity, "label": group.name})
    return options, group_values


async def _management_filter_schema(schema, authorized, context, db, *, mode, keys=None):
    from app.performance.member_filters_service import MANAGEMENT_MEMBER_FIELDS, MANAGEMENT_OVERVIEW_FIELDS, OPERATORS

    if not mode:
        return schema
    fields = list(MANAGEMENT_OVERVIEW_FIELDS if mode == "overview" else MANAGEMENT_MEMBER_FIELDS)
    if mode == "members" and not any(column["key"] == "direct_supervisor" for column in schema.get("columns", ())):
        fields = [field for field in fields if field["key"] != "supervisors"]
    groups = {}
    if mode == "members" and (keys is None or "people_group" in keys):
        options, groups = await _management_group_filter(db, context, authorized)
        if options:
            fields.append({"key": "people_group", "label": "人员组", "kind": "select", "group": [],
                           "operators": OPERATORS, "options": options})
    return {**schema, "_management_filter_fields": fields, "_management_group_values": groups}


def _person_filter_option(employee_no, people):
    person = people.get(employee_no)
    return {"value": employee_no, "label": getattr(person, "display_name", None) or "人员信息不可用"}


async def _inject_management_filter_values(db, items, schema, keys, *, cycle_ref=None, management=True):
    from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
    from app.performance.member_identity_service import inject_current_employment_filter_values

    if "current_employment_status" in keys:
        await inject_current_employment_filter_values(db, items, require_field_visibility=False)
    if "people_group" in keys and any(field["key"] == "people_group" for field in schema["_management_filter_fields"]):
        for item in items:
            item.filter_values["people_group"] = schema["_management_group_values"].get((item.project_id, item.employee_no), [])
    if not items or not keys.intersection({"hrbp", "supervisors", "calibration_result_changed"}):
        return
    hrbp_scopes = await load_cycle_hrbp_scopes(db, cycle_ref) if "hrbp" in keys and cycle_ref else []
    ids = {getattr(item, "root_review_id", None) or getattr(item, "id", None) for item in items} - {None}
    if not ids:
        return
    members = {item.id: item._filter_member for item in items if hasattr(item, "_filter_member")}
    missing = ids - members.keys()
    if missing:
        members.update({member.id: member for member in (await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.id.in_(missing)))).scalars().all()})
    people_cache = {}
    for item in items:
        member = members.get(getattr(item, "root_review_id", None) or getattr(item, "id", None))
        if member is None or member.employee_no != item.employee_no:
            continue
        wants_supervisors = "supervisors" in keys and "direct_supervisor" in item.visible_profile_fields
        hrbp_nos = matching_hrbp_employee_nos(member, hrbp_scopes) if management or "hrbp" in item.visible_profile_fields else set()
        if not hrbp_nos and not wants_supervisors:
            continue
        people = await _delegation_snapshot_people(db, member.snapshot_id, people_cache)

        if hrbp_nos:
            item.filter_values["hrbp"] = [_person_filter_option(employee_no, people) for employee_no in sorted(hrbp_nos)]
        if wants_supervisors and member.direct_supervisor_employee_no:
            visited = {member.employee_no}
            supervisor = member.direct_supervisor_employee_no
            ancestors = []
            while supervisor and supervisor not in visited:
                visited.add(supervisor)
                ancestors.append(_person_filter_option(supervisor, people))
                supervisor = getattr(people.get(supervisor), "direct_supervisor_employee_no", None)
            if ancestors:
                item.filter_values["supervisors"] = ancestors
    if "calibration_result_changed" in keys:
        await _inject_calibration_changed_filter(db, items, members)


async def _inject_calibration_changed_filter(db, items, members):
    from app.performance.result_service import calibration_result_changed

    projects = {item.project_id for item in items}
    nodes = (await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id.in_(projects)))).scalars().all()
    by_project = {}
    for node in nodes:
        by_project.setdefault(node.project_id, []).append(node)
    tasks = (await db.execute(select(PerformanceNodeTask).join(PerformanceProjectMember, and_(
        PerformanceProjectMember.snapshot_id == PerformanceNodeTask.member_snapshot_id,
        PerformanceProjectMember.employee_no == PerformanceNodeTask.target_employee_no,
    )).where(
        PerformanceProjectMember.id.in_(members), PerformanceNodeTask.project_id.in_(projects),
        PerformanceNodeTask.task_kind.in_(("evaluation", "calibration")), PerformanceNodeTask.status == "completed",
        PerformanceNodeTask.submitted_at.is_not(None), PerformanceNodeTask.revoked_at.is_(None)))).scalars().all()
    grouped = {}
    calibration_task_keys = {}
    for task in tasks:
        key = (task.project_id, task.member_snapshot_id, task.target_employee_no)
        grouped.setdefault(key, []).append(task)
        if task.task_kind == "calibration":
            calibration_task_keys[str(task.id)] = key
    if not calibration_task_keys:
        return
    events = (await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.subject_type == "PERFORMANCE_NODE_TASK", PerformanceAuditEvent.event_type == "CALIBRATION_ADJUSTED",
        PerformanceAuditEvent.subject_ref.in_(calibration_task_keys)))).scalars().all()
    event_groups = {}
    for event in events:
        event_groups.setdefault(calibration_task_keys[event.subject_ref], []).append(event)
    for item in items:
        member = members.get(getattr(item, "root_review_id", None) or getattr(item, "id", None))
        if member is not None and member.employee_no == item.employee_no:
            key = (item.project_id, member.snapshot_id, item.employee_no)
            value = calibration_result_changed(by_project.get(item.project_id, ()), grouped.get(key, ()), event_groups.get(key, ()))
            if value is not None:
                item.filter_values["calibration_result_changed"] = value


async def _apply_member_filters(items, schema, filters, context, db, *, cycle_id=None, overview=False, options=False, history_scope_loader=None, export=False, management_mode=None, authorized=(), export_function=None):
    from app.performance.member_filters_service import parse_member_filters, filter_member_rows
    from app.performance.member_identity_service import inject_current_employment_filter_values
    parsed = parse_member_filters(filters)
    keys = {condition["key"] for condition in parsed["conditions"]} if parsed else set()
    schema = await _management_filter_schema(deepcopy(schema), authorized, context, db, mode=management_mode, keys=keys)
    schema["_overview_filters"] = overview
    if overview:
        from app.performance.member_filters_service import OVERVIEW_FILTER_KEYS, invalid_filter
        if not keys <= OVERVIEW_FILTER_KEYS:
            invalid_filter()
    if "is_manager" in keys:
        await _inject_is_manager_values(db, items)
    if management_mode:
        await _inject_management_filter_values(db, items, schema, keys, cycle_ref=authorized[0][0].cycle_ref if authorized else None)
    else:
        if "current_employment_status" in keys:
            await inject_current_employment_filter_values(db, items)
        if "hrbp" in keys and items and cycle_id is not None:
            cycle = await db.get(PerformanceCycle, cycle_id)
            if cycle is not None:
                await _inject_management_filter_values(db, items, schema, {"hrbp"}, cycle_ref=cycle.cycle_ref, management=False)
    if not overview and (options or any(key.startswith("history_rating:") for key in keys)):
        if history_scope_loader is None:
            scope_options = {"export_function": export_function} if export_function else {}
            await _cycle_member_history_filters(cycle_id, items, schema, context, db, export=export, **scope_options)
        else:
            await _scoped_member_history_filters(cycle_id, items, schema, context, db, history_scope_loader)
    return filter_member_rows(items, parsed, schema), schema


async def _scoped_member_history_filters(cycle_id, items, schema, context, db, loader):
    from app.performance.member_filters_service import member_filter_values
    cycles = list((await db.execute(select(PerformanceCycle).where(PerformanceCycle.id != cycle_id).order_by(PerformanceCycle.id))).scalars().all())
    for previous in cycles:
        try:
            _cycle, projects, scopes = await loader(previous.id)
        except (PerformanceIdentityMappingNotFound, HTTPException) as exc:
            if isinstance(exc, HTTPException) and exc.status_code not in {403, 404}:
                raise
            continue
        authorized = [(project, scopes[project.id]) for project in projects]
        previous_schema = await _management_member_schema(context, db, authorized=authorized, readonly=True)
        for field in previous_schema.get("_filter_fields", []):
            if field["key"].startswith("rating:") and field.get("options"):
                schema.setdefault("_filter_fields", []).append({**field,
                    "key": f"history_rating:{previous.id}:{field['key'].removeprefix('rating:')}",
                    "group": ["历史周期绩效结果", previous.name]})
        if not items:
            continue
        historical, _, _ = await _authorized_member_rows(authorized, None, None, None, context, db, previous_schema, readonly=True)
        by_employee, ambiguous = {}, set()
        for item in historical:
            if item.employee_no in by_employee:
                ambiguous.add(item.employee_no)
            by_employee[item.employee_no] = {f"history_rating:{previous.id}:{key.removeprefix('rating:')}": value
                for key, value in member_filter_values(item).items() if key.startswith("rating:")}
        for item in items:
            if item.employee_no not in ambiguous:
                item.filter_values.update(by_employee.get(item.employee_no, {}))


def _member_filter_keys(filters):
    from app.performance.member_filters_service import parse_member_filters

    return {condition["key"] for condition in parse_member_filters(filters)["conditions"]}


async def _filtered_authorized_scope(authorized, context, db, filters=None, *, readonly=False, overview=False, options=False, history_scope_loader=None, management_mode=None):
    if filters is None and not options:
        return authorized, [], {}
    _enable_member_read_reuse(db)
    cycle, projects, scopes = authorized
    permitted = [(project, scopes[project.id]) for project in projects]
    if filters is not None and management_mode == "overview":
        if _member_filter_keys(filters) & {"hrbp", "current_employment_status"}:
            readable = []
            for project, scope in permitted:
                try:
                    data_scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
                except HTTPException as exc:
                    if exc.status_code != 403:
                        raise
                    continue
                readable.append((project, data_scope if scope is None else scope if data_scope is None else scope & data_scope))
            if not readable:
                raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
            permitted = readable
    schema = await _management_member_schema(context, db, authorized=permitted, readonly=readonly)
    projection = {"filter_keys": _member_filter_keys(filters)} if filters is not None and not options else {}
    items, _, _ = await _authorized_member_rows(permitted, None, None, None, context, db, schema, readonly=readonly, **projection)
    items, schema = await _apply_member_filters(items, schema, filters, context, db, cycle_id=cycle.id,
        overview=overview, options=options, history_scope_loader=history_scope_loader, management_mode=management_mode, authorized=permitted)
    matched = {project.id: set() for project in projects}
    for item in items:
        matched[item.project_id].add(item.employee_no)
    return (cycle, projects, matched), items, schema


async def _overview_filter_matches(cycle_id, authorized, context, db, filters):
    """总览只允许四字段白名单；返回 project_id -> 命中员工集合，未筛选时返回 None。"""
    if not filters:
        return None
    _cycle, projects, scopes = authorized
    (_, _, matched), _, _ = await _filtered_authorized_scope(
        (await db.get(PerformanceCycle, cycle_id), projects, scopes), context, db, filters,
        readonly=True, overview=True, management_mode="overview",
    )
    return matched


async def _filter_member_pairs(matches, pairs):
    if matches is None:
        return pairs
    return [(project, member) for project, member in pairs
            if project.id in matches and member.employee_no in matches[project.id]]


async def _cycle_member_scope(cycle_id, context, db, *, export=False, frontend_access=None,
                              export_function="performance.frontend.export-members", project_id=None):
    _enable_member_read_reuse(db)
    if context.management_role:
        from app.performance.management_scope import management_projects
        permitted = await management_projects(cycle_id, context, db, ("performance.frontend.data-view",))
        managed = {project.id: project for project, _scope in permitted}
    else:
        access = frontend_access if frontend_access is not None else await resolve_frontend_access(db, context)
        if not any(cycle.id == cycle_id for cycle in access.cycles):
            raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")
        managed = {project.id: project for project, cycle in access.manage_projects if cycle.id == cycle_id}
    if project_id is not None:
        managed = {key: project for key, project in managed.items() if key == project_id}
    if not managed:
        raise HTTPException(status_code=404, detail="PROJECT_NOT_FOUND" if project_id is not None else "CYCLE_NOT_FOUND")
    authorized = []
    for project in managed.values():
        try:
            scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
            if export:
                export_scope = await _project_data_scope(context, project, db, export_function)
                scope = export_scope if scope is None else scope if export_scope is None else scope & export_scope
        except HTTPException as exc:
            if exc.status_code == 403:
                continue
            raise
        authorized.append((project, scope))
    if not authorized:
        raise HTTPException(status_code=403, detail="PERFORMANCE_MEMBER_EXPORT_FORBIDDEN" if export else "PROJECT_DATA_FORBIDDEN")
    return authorized


async def _cycle_member_rows(cycle_id, keyword, sort_by, sort_order, context, db, *, export=False, page=None, page_size=50, schema_out=None, filters=None, employee_no=None, export_function=None, notice=None):
    from app.performance.member_filters_service import parse_member_filters

    parsed_filters = parse_member_filters(filters)
    scope_options = {"export_function": export_function} if export_function else {}
    authorized = await _cycle_member_scope(cycle_id, context, db, export=export, **scope_options)
    if notice is not None:
        from app.performance.lifecycle_notifications import limit_notice_members, notice_member_scope
        if context.management_role != "hrbp":
            raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
        authorized = limit_notice_members(authorized, await notice_member_scope(db, context, cycle_id, notice, "hrbp"))
    merged_schema = await _management_member_schema(context, db, authorized=authorized)
    if schema_out is not None:
        schema_out.update(merged_schema)
    exact = {"employee_no": employee_no} if employee_no is not None else {}
    if parsed_filters is not None:
        return await _filtered_member_page_rows(
            authorized, keyword, sort_by, sort_order, context, db, merged_schema, filters,
            page=page, page_size=page_size, export=export, cycle_id=cycle_id, management_mode="members", **exact,
        )
    return await _authorized_member_rows(authorized, keyword, sort_by, sort_order, context, db, merged_schema, export=export, page=page, page_size=page_size, **exact)


async def _materialize_member_page(authorized, selected, context, db, *, readonly=False, report_drilldown=False):
    by_project = {}
    for item in selected:
        by_project.setdefault(item.project_id, set()).add(item.employee_no)
    rows = {}
    for project, scope in authorized:
        if project.id not in by_project:
            continue
        options = {"readonly": True} if readonly else {"report_drilldown": True} if report_drilldown else {}
        items, _ = await _project_member_rows(project, scope, None, None, None, context, db,
            employee_nos=by_project[project.id], **options)
        rows.update(((item.project_id, item.id), item) for item in items)
    order = [(item.project_id, item.id) for item in selected]
    return [rows[key] for key in order if key in rows]


async def _filtered_member_page_rows(authorized, keyword, sort_by, sort_order, context, db, schema, filters, *, page, page_size,
                                    cycle_id, export=False, employee_no=None, readonly=False, management_mode=None, history_scope_loader=None):
    project_page = page is not None and not export
    keys = _member_filter_keys(filters)
    if sort_by:
        keys.add(sort_by)
    projection = {"filter_keys": keys} if project_page else {}
    exact = {"employee_no": employee_no} if employee_no is not None else {}
    items, columns, _ = await _authorized_member_rows(authorized, keyword, sort_by, sort_order, context, db, schema,
        export=export, readonly=readonly, **exact, **projection)
    items, _ = await _apply_member_filters(items, schema, filters, context, db, cycle_id=cycle_id, export=export,
        history_scope_loader=history_scope_loader, management_mode=management_mode, authorized=authorized)
    total = len(items)
    if project_page:
        items = await _materialize_member_page(authorized, items[(page - 1) * page_size:page * page_size], context, db, readonly=readonly)
    return items, columns, total


async def _authorized_member_rows(authorized, keyword, sort_by, sort_order, context, db, merged_schema, *, export=False, page=None, page_size=50, readonly=False, employee_no=None, filter_keys=None):
    _sort_member_rows([], sort_by, sort_order, [], merged_schema)
    columns = {column["key"]: {"key": column["key"], "label": column["label"]}
               for column in merged_schema.get("columns", []) if column["key"].startswith("rating:")}
    items = []
    total = 0
    row_options = {"readonly": True} if readonly else {}
    if filter_keys is not None:
        row_options["filter_keys"] = filter_keys
    if page is not None and not export and sort_by in {None, "name"}:
        latest = select(PerformanceProjectMemberSnapshot.project_id,
            func.max(PerformanceProjectMemberSnapshot.id).label("snapshot_id")).where(
                PerformanceProjectMemberSnapshot.project_id.in_([project.id for project, _scope in authorized]),
            ).group_by(PerformanceProjectMemberSnapshot.project_id).subquery()
        statement = select(PerformanceProjectMember, latest.c.project_id).join(
            latest, latest.c.snapshot_id == PerformanceProjectMember.snapshot_id,
        ).where(or_(*(and_(latest.c.project_id == project.id,
            PerformanceProjectMember.employee_no.in_(scope)) if scope is not None else latest.c.project_id == project.id
            for project, scope in authorized)))
        if employee_no is not None:
            statement = statement.where(PerformanceProjectMember.employee_no == employee_no)
        if isinstance(keyword, str) and keyword.strip():
            pattern = f"%{keyword.strip()}%"
            statement = statement.where(or_(PerformanceProjectMember.display_name.ilike(pattern),
                PerformanceProjectMember.employee_no.ilike(pattern), PerformanceProjectMember.organization_ref.ilike(pattern)))
        total = await db.scalar(select(func.count()).select_from(statement.subquery()))
        name = PerformanceProjectMember.display_name.collate("C")
        statement = statement.order_by(name.desc() if sort_by == "name" and sort_order == "desc" else name.asc(),
            PerformanceProjectMember.employee_no.collate("C"), latest.c.project_id, PerformanceProjectMember.id)
        selected = list((await db.execute(statement.offset((page - 1) * page_size).limit(page_size))).all())
        selected_by_project = {}
        for member, project_id in selected:
            selected_by_project.setdefault(project_id, set()).add(member.employee_no)
        for project, scope in authorized:
            employee_nos = selected_by_project.get(project.id)
            if not employee_nos:
                continue
            project_items, project_columns = await _project_member_rows(project, scope, keyword, None, None, context, db, employee_nos=employee_nos, **row_options)
            items.extend(project_items)
            for column in project_columns:
                columns.setdefault(column["key"], column)
        order = {(member.employee_no, project_id): index for index, (member, project_id) in enumerate(selected)}
        items.sort(key=lambda item: order.get((item.employee_no, item.project_id), len(order)))
    else:
        exact = {"employee_nos": {employee_no}} if employee_no is not None else {}
        for project, scope in authorized:
            project_items, project_columns = await _project_member_rows(project, scope, keyword, None, None, context, db, **row_options, **exact)
            items.extend(project_items)
            for column in project_columns:
                columns.setdefault(column["key"], column)
        total = len(items)
        items.sort(key=lambda item: (item.display_name, item.employee_no, item.project_id, item.id))
        rating_columns = list(columns.values())
        _sort_member_rows(items, sort_by, sort_order, rating_columns, merged_schema)
    rating_columns = list(columns.values())
    return items, rating_columns, total


_TEAM_COMPLETION_NODE_KEYS = {"work-summary", "self-review", "review-360", "manager-review", "communicate", "view-result"}


async def _result_view_scope(kind, cycle_id, context, db):
    from app.performance.result_view_scope import resolve_result_view_scope

    if context.management_role:
        raise HTTPException(422, "MANAGEMENT_RESULT_SCOPE_CONFLICT")
    scope = await resolve_result_view_scope(db, context, cycle_id=cycle_id, kind=kind)
    if scope.cycle is None:
        raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")
    if not scope.scopes:
        raise HTTPException(status_code=403, detail="RESULT_VIEW_FORBIDDEN")
    return scope


def _result_view_history_loader(kind, context, db):
    async def load(previous_id):
        previous = await _result_view_scope(kind, previous_id, context, db)
        return previous.cycle, previous.projects, previous.scopes
    return load


@router.get("/result-views/{kind}/overview")
async def result_view_overview(
    kind: Literal["team", "focus"],
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
):
    from app.performance.result_view_scope import TEAM_RESULT_KIND

    scope = await _result_view_scope(kind, cycle_id, context, db)
    projects, scopes = scope.projects, scope.scopes
    member_count = len(scope.employee_nos)
    if filters:
        (_cycle, projects, scopes), _, _ = await _filtered_authorized_scope((scope.cycle, scope.projects, scope.scopes), context, db, filters, readonly=True, overview=True)
        member_count = len({employee for matched in scopes.values() for employee in (matched or set())})
    completion_nodes = []
    if kind == TEAM_RESULT_KIND:
        from app.performance.batch_reminders import can_submit_reminder

        completion_nodes = await _project_completion_nodes(projects, db, scopes=scopes)
        completion_nodes = [item for item in completion_nodes if item["key"] in _TEAM_COMPLETION_NODE_KEYS and item.get("configured") is not False]
        if not can_submit_reminder(context):
            for item in completion_nodes:
                item["can_remind"] = False
    return {
        "kind": kind,
        "cycle": cycle_payload(scope.cycle),
        "projects": [{"project_id": project.id, "project_name": project.name} for project in projects],
        "member_count": member_count,
        "completion_nodes": completion_nodes,
    }


async def _result_view_member_rows(kind, cycle_id, keyword, sort_by, sort_order, context, db, *, page=None, page_size=50, schema_out=None, filters=None, employee_no=None, notice=None):
    _enable_member_read_reuse(db)
    scope = await _result_view_scope(kind, cycle_id, context, db)
    authorized = [(project, scope.scopes[project.id]) for project in scope.projects]
    if notice is not None:
        from app.performance.lifecycle_notifications import limit_notice_members, notice_member_scope
        if kind != "team":
            raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
        authorized = limit_notice_members(authorized, await notice_member_scope(db, context, cycle_id, notice, "manager"))
    schema = await _management_member_schema(context, db, authorized=authorized, readonly=True)
    if schema_out is not None:
        schema_out.update(schema)
    exact = {"employee_no": employee_no} if employee_no is not None else {}
    if filters is not None:
        items, columns, total = await _filtered_member_page_rows(
            authorized, keyword, sort_by, sort_order, context, db, schema, filters, page=page, page_size=page_size,
            readonly=True, cycle_id=cycle_id, history_scope_loader=_result_view_history_loader(kind, context, db), **exact,
        )
    else:
        items, columns, total = await _authorized_member_rows(authorized, keyword, sort_by, sort_order, context, db, schema,
            page=page, page_size=page_size, readonly=True, **exact)
    return scope, items, columns, total


@router.get("/result-views/{kind}/members", response_model=ProjectMemberPage)
async def result_view_members(
    kind: Literal["team", "focus"],
    cycle_id: int = Query(..., ge=1),
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    sort_by: str | None = Query(default=None, max_length=256),
    sort_order: str | None = Query(default=None, pattern="^(asc|desc)$"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    notice: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None,
):
    schema = {}
    options = {"filters": filters} if filters is not None else {}
    if employee_no is not None:
        options["employee_no"] = employee_no
    if notice is not None:
        options["notice"] = notice
    _scope, items, columns, total = await _result_view_member_rows(kind, cycle_id, keyword, sort_by, sort_order, context, db, page=page, page_size=page_size, schema_out=schema, **options)
    if filters is None and sort_by not in {None, "name"}:
        items = items[(page - 1) * page_size:page * page_size]
    await hydrate_project_member_rows(db, items, context=context, verified_view=True)
    return ProjectMemberPage(items=items, total=total, page=page, page_size=page_size, rating_columns=columns, **schema)


async def _result_view_matrix_scope(kind, cycle_id, context, db, filters):
    scope = await _result_view_scope(kind, cycle_id, context, db)
    (_, projects, scopes), _, _ = await _filtered_authorized_scope((scope.cycle, scope.projects, scope.scopes), context, db, filters,
        readonly=True, history_scope_loader=_result_view_history_loader(kind, context, db))
    return projects, scopes


@router.get("/result-views/{kind}/matrix", response_model=ProjectMatrixResponse)
async def result_view_matrix(
    kind: Literal["team", "focus"],
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    indicator_key: str | None = None,
):
    projects, scopes = await _result_view_matrix_scope(kind, cycle_id, context, db, filters)
    return await _aggregate_project_matrix(projects, scopes, context, db, indicator_key=indicator_key)


@router.get("/result-views/{kind}/matrix/members", response_model=ProjectMemberPage)
async def result_view_matrix_members(
    kind: Literal["team", "focus"],
    cycle_id: Annotated[int, Query(ge=1)],
    matrix_level: Annotated[str, Query(min_length=1, max_length=128)],
    matrix_rating: Annotated[str, Query(min_length=1, max_length=256)],
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    matrix_bu: Annotated[str | None, Query(max_length=256)] = None,
    keyword: Annotated[str | None, Query(max_length=128)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    sort_by: Annotated[str | None, Query(max_length=256)] = None,
    sort_order: Literal["asc", "desc"] | None = None,
    indicator_key: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
):
    projects, scopes = await _result_view_matrix_scope(kind, cycle_id, context, db, filters)
    matrix = await _aggregate_project_matrix(projects, scopes, context, db, indicator_key=indicator_key, hydrate_people=False)
    selected = _completed_matrix_cell_scope(matrix, matrix_level, matrix_rating, matrix_bu)
    if employee_no is not None:
        selected = {project_id: employees & {employee_no} for project_id, employees in selected.items()}
        keyword = None
    return await _report_member_page(projects, scopes, selected, keyword, page, page_size, sort_by, sort_order, context, db, readonly=True)


async def _aggregate_project_matrix(
    projects, scopes, context, db, *, reject_conflicts=False, indicator_key=None, hydrate_people=True,
    calibration_default=False, ignore_cross_project_color=False,
):
    nodes_by_project = {project.id: [] for project in projects}
    if nodes_by_project:
        nodes = (await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id.in_(nodes_by_project),
        ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all()
        for node in nodes:
            nodes_by_project[node.project_id].append(node)
    metadata, calculation_key = await _matrix_indicator_selection(
        projects, nodes_by_project, db, indicator_key, reject_conflicts=reject_conflicts, calibration_default=calibration_default,
    )
    ratings, pending_groups, completed_groups, people_rows = [], {}, {}, []
    employees, rating_scale = set(), None
    for project in projects:
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        statement = select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == snapshot_id)
        if scopes[project.id] is not None:
            statement = statement.where(PerformanceProjectMember.employee_no.in_(scopes[project.id]))
        members = list((await db.execute(statement)).scalars().all()) if snapshot_id is not None else []
        project_employees = {member.employee_no for member in members}
        if reject_conflicts and employees & project_employees:
            raise HTTPException(409, "CYCLE_MEMBER_OVERLAP_UNRESOLVED")
        employees.update(project_employees)
        people = {member.employee_no: _matrix_person(member, project.id, member.id) for member in members}
        if hydrate_people:
            await hydrate_member_identities(
                db, [(people[member.employee_no], project.id, member.snapshot_id) for member in members],
                context=context,
                verified_view_keys={(project.id, member.snapshot_id, member.employee_no) for member in members},
            )
        project_ratings, final_values, scales = await _project_final_ratings(
            project, set(people), db, member_snapshot_id=snapshot_id, nodes=nodes_by_project[project.id],
            indicator_key=calculation_key, frozen_indicator=indicator_key is not None,
        )
        if reject_conflicts:
            rating_scale = _merge_project_rating_scales(rating_scale, scales, ignore_cross_project_color=ignore_cross_project_color)
        for rating in project_ratings:
            if not any(item["key"] == rating["key"] for item in ratings):
                ratings.append(rating)
        for member in members:
            person = people[member.employee_no]
            people_rows.append(person)
            level = _matrix_level(member.position_level)
            selected = final_values.get(member.employee_no)
            if selected is None:
                pending_groups.setdefault(level, []).append(person)
            else:
                completed_groups.setdefault(level, {}).setdefault(selected[3]["key"], []).append(person)
    if hydrate_people:
        await hydrate_avatar_rows(db, people_rows)
    pending_rows = [
        {"level": level, "total": len(items), "cells": {"pending": {"count": len(items), "people": sorted(items, key=lambda item: item["display_name"])}}}
        for level, items in sorted(pending_groups.items(), key=lambda item: _matrix_level_sort_key(item[0]))
    ]
    completed_count = sum(len(items) for cells in completed_groups.values() for items in cells.values())
    return ProjectMatrixResponse(
        source="template_final_result", dimension="rating", display_modes=["name", "count"],
        total=len(people_rows), completed_count=completed_count, pending_count=len(people_rows) - completed_count,
        ratings=[MatrixRatingResponse(**rating) for rating in ratings],
        pending_rows=[MatrixRowResponse(**row) for row in pending_rows],
        completed_rows=[MatrixRowResponse(**row) for row in _matrix_rows(completed_groups, ratings)],
        **metadata,
    )


async def _management_matrix_scope(cycle_id, project_id, context, db, filters):
    if context.management_role:
        from app.performance.management_scope import management_projects
        scoped = replace(context, management_project_id=project_id if isinstance(project_id, int) else context.management_project_id)
        permitted = await management_projects(cycle_id, scoped, db, ("performance.frontend.data-view",))
    else:
        cycle = await _get_cycle(db, cycle_id)
        if isinstance(project_id, int):
            project = await _get_project(db, project_id)
            if project.cycle_ref != cycle.cycle_ref:
                raise HTTPException(404, "PROJECT_NOT_FOUND")
            candidates = [project]
        else:
            candidates = list((await db.execute(select(PerformanceProject).where(
                PerformanceProject.cycle_ref == cycle.cycle_ref, readable_projects(),
            ).order_by(PerformanceProject.id))).scalars().all())
        permitted = []
        for project in candidates:
            try:
                scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                continue
            permitted.append((project, scope))
        if not permitted:
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    projects, scopes = [project for project, _scope in permitted], {project.id: scope for project, scope in permitted}
    if filters is not None:
        cycle = await _get_cycle(db, cycle_id)
        _, projects, scopes = await _report_filtered_scope(
            (cycle, projects, scopes), context, db, filters, readonly=False, management_mode="members",
        )
    return projects, scopes


@router.get("/project-management/matrix", response_model=ProjectMatrixResponse)
async def project_management_matrix(
    cycle_id: int = Query(..., ge=1),
    project_id: int | None = None,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    indicator_key: str | None = None,
):
    projects, scopes = await _management_matrix_scope(cycle_id, project_id, context, db, filters)
    return await _aggregate_project_matrix(
        projects, scopes, context, db, reject_conflicts=True, indicator_key=indicator_key, ignore_cross_project_color=True,
    )


def _matrix_cell_scope(rows, level, rating_key, bu):
    selected = {}
    for row in rows:
        if row.level == level and rating_key in row.cells:
            for person in row.cells[rating_key].people:
                if bu is None or (person.bu or "") == bu.strip():
                    selected.setdefault(person.project_id, set()).add(person.employee_no)
    return selected


def _completed_matrix_cell_scope(matrix, level, rating_key, bu):
    if level not in {row.level for row in matrix.completed_rows + matrix.pending_rows}:
        raise HTTPException(422, "INVALID_MATRIX_LEVEL")
    if rating_key not in {rating.key for rating in matrix.ratings}:
        raise HTTPException(422, "INVALID_RATING_KEY")
    return _matrix_cell_scope(matrix.completed_rows, level, rating_key, bu)


@router.get("/project-management/matrix/members", response_model=ProjectMemberPage)
async def project_management_matrix_members(
    cycle_id: Annotated[int, Query(ge=1)],
    matrix_level: Annotated[str, Query(min_length=1, max_length=128)],
    matrix_rating: Annotated[str, Query(min_length=1, max_length=256)],
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    project_id: Annotated[int | None, Query(ge=1)] = None,
    filters: str | None = None,
    matrix_bu: Annotated[str | None, Query(max_length=256)] = None,
    keyword: Annotated[str | None, Query(max_length=128)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    sort_by: Annotated[str | None, Query(max_length=256)] = None,
    sort_order: Literal["asc", "desc"] | None = None,
    indicator_key: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
):
    projects, scopes = await _management_matrix_scope(cycle_id, project_id, context, db, filters)
    matrix = await _aggregate_project_matrix(
        projects, scopes, context, db, reject_conflicts=True, indicator_key=indicator_key, hydrate_people=False,
        ignore_cross_project_color=True,
    )
    if matrix_level not in {row.level for row in matrix.completed_rows + matrix.pending_rows}:
        raise HTTPException(422, "INVALID_MATRIX_LEVEL")
    if matrix_rating not in {rating.key for rating in matrix.ratings}:
        raise HTTPException(422, "INVALID_RATING_KEY")
    selected = _matrix_cell_scope(matrix.completed_rows, matrix_level, matrix_rating, matrix_bu)
    if employee_no is not None:
        selected = {project_id: employees & {employee_no} for project_id, employees in selected.items()}
        keyword = None
    return await _report_member_page(projects, scopes, selected, keyword, page, page_size, sort_by, sort_order, context, db)


@router.get("/result-views/{kind}/projects/{project_id}/members/{employee_no}/detail", dependencies=[Depends(okr_http_scope)])
async def result_view_member_detail(
    kind: Literal["team", "focus"],
    project_id: int,
    employee_no: str,
    cycle_id: int = Query(..., ge=1),
    root_review_id: int | None = Query(default=None, ge=1),
    view: Literal["drawer"] | None = None,
    tab: str | None = Query(default=None, max_length=128),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.result_view_scope import resolve_result_view_scope

    scope = await resolve_result_view_scope(db, context, cycle_id=cycle_id, kind=kind, project_id=project_id, employee_no=employee_no)
    if project_id not in scope.scopes or employee_no not in scope.scopes[project_id]:
        raise HTTPException(status_code=404, detail="PROJECT_MEMBER_NOT_FOUND")
    project = next(project for project in scope.projects if project.id == project_id)
    return await _project_member_detail(
        project, employee_no, context, db, root_review_id, skip_scope=True, visibility_role="leader",
        **({"team_cycle_id": cycle_id} if kind == "team" and view == "drawer" else {}),
        **({"view": view, "tab": tab if isinstance(tab, str) else None, "keep_configured_360": kind == "team"} if view == "drawer" else {}),
    )


class CycleMemberSearchQuery(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")
    keyword: str = Field(default="", max_length=128)


class CycleMemberSearchItem(PersonAvatarFields):
    value: str
    label: str
    sub_label: str | None = None
    department: str | None = None
    display_name: str | None = None


@router.post("/project-management/cycles/{cycle_id}/members/search-people", response_model=list[CycleMemberSearchItem])
async def search_cycle_member_people(
    cycle_id: int,
    payload: CycleMemberSearchQuery,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
) -> list[CycleMemberSearchItem]:
    from app.performance.member_service import search_visible_members
    authorized = await _cycle_member_scope(cycle_id, context, db)
    result = await search_visible_members(db, context, authorized, payload.keyword.strip())
    await hydrate_avatar_rows(db, result, id_field="value")
    return result


@router.get("/project-management/cycles/{cycle_id}/members", response_model=ProjectMemberPage)
async def cycle_project_members(
    cycle_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    sort_by: str | None = Query(default=None, max_length=256),
    sort_order: str | None = Query(default=None, pattern="^(asc|desc)$"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    notice: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None,
):
    schema = {}
    exact = {"employee_no": employee_no} if employee_no is not None else {}
    if notice is not None:
        exact["notice"] = notice
    items, columns, total = await _cycle_member_rows(cycle_id, keyword, sort_by, sort_order, context, db, page=page, page_size=page_size, schema_out=schema, filters=filters, **exact)
    if filters is None and sort_by not in {None, "name"}:
        items = items[(page - 1) * page_size:page * page_size]
    await hydrate_project_member_rows(db, items, context=context, verified_view=True)
    return ProjectMemberPage(items=items, total=total, page=page, page_size=page_size, rating_columns=columns, **schema)


async def _cycle_member_history_filters(cycle_id, items, schema, context, db, *, export=False, fields_only=False, export_function=None):
    from app.performance.member_filters_service import member_filter_values

    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        return
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref)
    cycles = list((await db.execute(select(PerformanceCycle).where(
        PerformanceCycle.id != cycle_id,
    ).order_by(PerformanceCycle.id))).scalars().all())
    metadata = schema.setdefault("_filter_fields", [])
    frontend_access = None
    manageable_cycle_ids = None
    for history in cycles:
        if manageable_cycle_ids is not None and history.id not in manageable_cycle_ids:
            continue
        history_context = replace(context, management_cycle_id=history.id, management_project_id=None)
        try:
            history_actor = await resolve_trusted_performance_actor(db, history_context, cycle_ref=history.cycle_ref)
            if history_actor != actor:
                continue
            if fields_only:
                if not context.management_role and frontend_access is None:
                    frontend_access = await resolve_frontend_access(db, context)
                    manageable_cycle_ids = {candidate.id for _, candidate in frontend_access.manage_projects}
                if manageable_cycle_ids is not None and history.id not in manageable_cycle_ids:
                    continue
                authorized = await _cycle_member_scope(history.id, history_context, db, export=export, frontend_access=frontend_access)
                historical_schema = await _management_member_schema(history_context, db, authorized=authorized)
                historical = []
            else:
                historical_schema = {}
                scope_options = {"export_function": export_function} if export_function else {}
                historical, _columns, _total = await _cycle_member_rows(
                    history.id, None, None, None, history_context, db, export=export, schema_out=historical_schema, **scope_options)
        except (PerformanceIdentityMappingNotFound, HTTPException) as exc:
            if isinstance(exc, HTTPException) and exc.status_code not in {403, 404}:
                raise
            continue
        by_employee = {}
        ambiguous = set()
        for item in historical:
            values = {f"history_rating:{history.id}:{key.removeprefix('rating:')}": value
                      for key, value in member_filter_values(item).items() if key.startswith("rating:")}
            if item.employee_no in by_employee:
                ambiguous.add(item.employee_no)
            by_employee[item.employee_no] = values
        configured = {field["key"]: field for field in historical_schema.get("_filter_fields", [])}
        for column in historical_schema.get("columns", []):
            if column["key"].startswith("rating:"):
                field = configured.get(column["key"])
                if field is None or not field.get("options"):
                    continue
                metadata.append({**field, "key": f"history_rating:{history.id}:{column['key'].removeprefix('rating:')}",
                                 "group": ["历史周期绩效结果", history.name]})
        for item in items:
            if item.employee_no not in ambiguous:
                item.filter_values.update(by_employee.get(item.employee_no, {}))


async def _member_filter_options_with_avatars(db, items, schema, *, key, keyword, fields_only=False, selected_values=()):
    from app.performance.member_filters_service import member_filter_fields, member_filter_options, member_filter_values

    if fields_only:
        return {"fields": member_filter_fields(schema)}
    payload = member_filter_options(items, schema, key=key, keyword=keyword, selected_values=selected_values)
    fields = {field["key"]: field["options"] for field in payload["fields"]
              if field["key"] in {"name", "direct_supervisor", "hrbp", "supervisors"} and field["kind"] == "person" and field["options"]}
    allowed = {key: set() for key in fields}
    for item in items if fields else ():
        values = member_filter_values(item, management=bool(schema.get("_management_filter_fields")))
        for field, employee_nos in allowed.items():
            value = values.get(field)
            for person in value if isinstance(value, list) else [value]:
                if isinstance(person, dict) and isinstance(person.get("value"), str):
                    employee_nos.add(person["value"])
    await hydrate_avatar_rows(db, (option for field, options in fields.items() for option in options
                                  if option["value"] in allowed[field]), id_field="value")
    return payload


def _person_filter_selection(key, keyword, fields_only, selected_values):
    from app.performance.member_filters_service import invalid_filter

    if selected_values is not None and (
        key not in {"name", "direct_supervisor", "hrbp", "supervisors"} or keyword is not None or fields_only or len(selected_values) > 50
        or any(not value.strip() or len(value) > 128 for value in selected_values)
    ):
        invalid_filter()
    return frozenset(selected_values or ())


async def _filter_candidate_items(pairs, context, db, schema, key, keyword, selected, *, readonly=False, warm=False):
    from app.performance.member_filters_service import needs_member_candidates

    if not needs_member_candidates(schema, key, keyword, selected):
        return []
    with subject_read_batch(db):
        if warm:
            return [row async for row in _member_list_candidate_rows(pairs, context, db)]
        items, _, _ = await _authorized_member_rows(pairs, None, None, None, context, db, schema,
                                                     readonly=readonly, filter_keys={key} if key else None)
    return items


@router.get("/project-management/cycles/{cycle_id}/members/filter-options")
async def cycle_member_filter_options(
    cycle_id: int,
    key: str | None = None,
    keyword: str | None = Query(default=None, max_length=128),
    fields_only: bool = False,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    selected_values: Annotated[list[str] | None, Query()] = None,
):
    from app.performance.member_filters_service import invalid_filter

    if key is not None and (not key.strip() or len(key) > 256):
        invalid_filter()
    selected = _person_filter_selection(key, keyword, fields_only, selected_values)
    authorized = await _cycle_member_scope(cycle_id, context, db)
    schema = await _management_member_schema(context, db, authorized=authorized)
    schema = await _management_filter_schema(schema, authorized, context, db, mode="members", keys={key} if key else None)
    if fields_only or (key and key.startswith("history_rating:")):
        await _cycle_member_history_filters(cycle_id, [], schema, context, db, fields_only=True)
        return await _member_filter_options_with_avatars(db, [], schema, key=key, keyword=keyword, fields_only=fields_only)
    items = await _filter_candidate_items(authorized, context, db, schema, key, keyword, selected)
    if key in {"hrbp", "supervisors"}:
        await _inject_management_filter_values(db, items, schema, {key}, cycle_ref=authorized[0][0].cycle_ref)
    if key is None:
        await _cycle_member_history_filters(cycle_id, items, schema, context, db)
    return await _member_filter_options_with_avatars(db, items, schema, key=key, keyword=keyword, selected_values=selected)


async def _member_filter_preset_scope(cycle_id, context, db):
    from app.performance.member_filter_presets_model import PerformanceMemberFilterPreset as Preset

    await _cycle_member_scope(cycle_id, context, db)
    cycle = await db.get(PerformanceCycle, cycle_id)
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref)
    return Preset, dict(owner_type=actor.actor_type, owner_ref=actor.actor_ref,
                        cycle_id=cycle_id, management_role=context.management_role or "")


async def _legacy_department_items(pairs, context, db, schema):
    with subject_read_batch(db):
        items, _, _ = await _authorized_member_rows(pairs, None, None, None, context, db, schema, filter_keys={"department"})
    return items


@router.get("/project-management/cycles/{cycle_id}/members/filter-presets")
async def list_member_filter_presets(
    cycle_id: int, context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.member_filters_service import parse_member_filters, resolve_legacy_department_values

    model, scope = await _member_filter_preset_scope(cycle_id, context, db)
    rows = list((await db.execute(select(model).where(
        *[getattr(model, key) == value for key, value in scope.items()],
    ).order_by(model.id))).scalars().all())
    group_schema = None
    if any(condition.get("key") == "people_group" for row in rows for condition in row.filters.get("conditions", [])):
        authorized = await _cycle_member_scope(cycle_id, context, db)
        group_schema = await _management_filter_schema({}, authorized, context, db, mode="members", keys={"people_group"})
    items = []
    if any(condition.get("key") == "department" and any(not value.startswith("org:") for value in condition.get("values", []))
           for row in rows for condition in row.filters.get("conditions", [])):
        authorized = await _cycle_member_scope(cycle_id, context, db)
        schema = await _management_member_schema(context, db, authorized=authorized)
        items = await _legacy_department_items(authorized, context, db, schema)
    result = []
    for row in rows:
        group_conditions = [condition for condition in row.filters.get("conditions", []) if condition.get("key") == "people_group"]
        if group_conditions:
            try:
                parsed = parse_member_filters(json.dumps({**row.filters, "conditions": group_conditions}))
                _validate_preset_filters(parsed, group_schema)
            except HTTPException:
                continue
        result.append({"id": row.id, "name": row.name, "filters": resolve_legacy_department_values(deepcopy(row.filters), items)})
    return {"items": result}


@router.post("/project-management/cycles/{cycle_id}/members/filter-presets")
async def create_member_filter_preset(
    cycle_id: int, payload: object = Body(...),
    context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session),
):
    from app.performance.member_filters_service import parse_member_filters, invalid_filter

    model, scope = await _member_filter_preset_scope(cycle_id, context, db)
    if not isinstance(payload, dict) or set(payload) != {"name", "filters"}:
        invalid_filter()
    name = payload["name"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 500:
        invalid_filter()
    try:
        raw = json.dumps(payload["filters"], ensure_ascii=False)
    except (ValueError, TypeError, RecursionError):
        invalid_filter()
    filters = parse_member_filters(raw)
    if not filters["conditions"]:
        invalid_filter()
    await _cycle_member_rows(cycle_id, None, None, None, context, db, filters=raw)
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(model).values(**scope, name=name.strip(), filters=filters).on_conflict_do_nothing(
        index_elements=[*scope, "name"],
    ).returning(model.id)
    preset_id = (await db.execute(statement)).scalar_one_or_none()
    if preset_id is None:
        raise HTTPException(409, "MEMBER_FILTER_NAME_EXISTS")
    await db.commit()
    return {"id": preset_id, "name": name.strip(), "filters": filters}


@router.delete("/project-management/cycles/{cycle_id}/members/filter-presets/{preset_id}")
async def delete_member_filter_preset(
    cycle_id: int, preset_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session),
):
    model, scope = await _member_filter_preset_scope(cycle_id, context, db)
    statement = delete(model).where(model.id == preset_id,
        *[getattr(model, key) == value for key, value in scope.items()]).returning(model.id)
    if (await db.execute(statement)).scalar_one_or_none() is None:
        raise HTTPException(404, "MEMBER_FILTER_PRESET_NOT_FOUND")
    await db.commit()
    return {"id": preset_id}


async def _member_list_candidate_rows(pairs, context, db):
    member = PerformanceProjectMember
    rules = await load_subject_visibility_rules(db)
    for project, scope in pairs:
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
        statement = select(member.employee_no, member.direct_supervisor_employee_no, member.organization_ref,
                           member.position_level, member.job_family, member.job_category).where(
            member.snapshot_id == _latest_member_snapshot_statement(project.id))
        if scope is not None:
            statement = statement.where(member.employee_no.in_(scope))
        for row in (await db.execute(statement)).all():
            visible = rules[await _member_visibility_role(context, project, row, scope, str(actor.actor_ref), db)]
            values = {}
            if "department" in visible:
                values.update(department=row.organization_ref, department_path=row.organization_ref)
            if "position_level" in visible:
                values["position_level"] = row.position_level
            if "job_sequence" in visible:
                values.update(job_family=row.job_family, job_category=row.job_category,
                              job_sequence=format_job_sequence(row.job_family, row.job_category))
            yield {"column_values": values}


async def _management_filter_scope(cycle_id, project_id, context, db):
    from app.performance.management_scope import management_projects

    if context.management_role:
        context = replace(context, management_cycle_id=cycle_id, management_project_id=project_id)
        permitted = await management_projects(cycle_id, context, db, ("performance.frontend.data-view",))
    else:
        access = await resolve_frontend_access(db, context)
        permitted = [(project, await _project_data_scope(context, project, db, "performance.frontend.data-view"))
                     for project, cycle in access.manage_projects
                     if cycle.id == cycle_id and "performance.frontend.data-view" in access.management_features.get(project.id, set())]
    pairs = [(project, scope) for project, scope in permitted if project_id is None or project.id == project_id]
    if not pairs:
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    return context, pairs


async def _filter_schema_items(cycle_id, context, db, *, source, project_id=None, result_kind=None, node_id=None, phase_id=None, scope_keys=None, fields_only=False, overview=False, options_key=None, warm_candidates=False, include_history=False, keyword=None, selected=(), preset_keys=None):
    """按入口来源返回已授权成员行与筛选 schema；越权沿原入口错误，不新建权限链。"""
    if source == "management":
        content, pairs = await _management_filter_scope(cycle_id, project_id, context, db)
        if preset_keys == set():
            return [], {}
        _enable_member_read_reuse(db)
        with subject_read_batch(db):
            schema = await _management_member_schema(content, db, authorized=pairs, readonly=overview)
        from app.performance.member_filters_service import MEMBER_LIST_WARM_FIELDS
        mode = "overview" if overview else "members"
        keys = MEMBER_LIST_WARM_FIELDS if warm_candidates else {options_key} if options_key else preset_keys
        schema = await _management_filter_schema(schema, pairs, content, db, mode=mode, keys=keys)
        if fields_only:
            return [], schema
        if preset_keys is not None:
            return await _legacy_department_items(pairs, content, db, schema), schema
        items = await _filter_candidate_items(pairs, content, db, schema, options_key, keyword, selected,
                                              readonly=overview, warm=not overview and (warm_candidates or options_key in MEMBER_LIST_WARM_FIELDS))
        if options_key in {"hrbp", "supervisors"}:
            await _inject_management_filter_values(db, items, schema, {options_key}, cycle_ref=pairs[0][0].cycle_ref)
        return items, schema
    if source == "result":
        if result_kind not in {"team", "focus"}:
            raise HTTPException(422, "INVALID_MEMBER_FILTER")
        scope = await _result_view_scope(result_kind, cycle_id, context, db)
        pairs = [(project, scope.scopes[project.id]) for project in scope.projects]
        schema = await _management_member_schema(context, db, authorized=pairs, readonly=True)
        if include_history:
            await _scoped_member_history_filters(cycle_id, [], schema, context, db,
                _result_view_history_loader(result_kind, context, db))
        if fields_only or (options_key and options_key.startswith("history_rating:")):
            return [], schema
        items = await _filter_candidate_items(pairs, context, db, schema, options_key, keyword, selected, readonly=True)
        if options_key == "hrbp":
            await _inject_management_filter_values(db, items, schema, {"hrbp"}, cycle_ref=scope.cycle.cycle_ref, management=False)
        return items, schema
    if source == "review":
        if project_id is None or not node_id:
            raise HTTPException(422, "INVALID_MEMBER_FILTER")
        communication = await _communication_review_filter_items(cycle_id, context, db, project_id, node_id, phase_id, fields_only=fields_only)
        if communication is not None:
            return communication
        authorized = await _review_analysis_scope(cycle_id, context, db, project_id=project_id, node_id=node_id, phase_id=phase_id)
        cycle, projects, scopes = authorized
        pairs = [(project, scopes[project.id]) for project in projects]
        schema = await _management_member_schema(context, db, authorized=pairs, readonly=True)
        if include_history:
            await _cycle_member_history_filters(cycle.id, [], schema, context, db, fields_only=True)
        return [], schema
    if source == "calibration":
        from app.performance import calibration_workspace_service as workspace
        try:
            keys = json.loads(scope_keys or "")
        except (ValueError, TypeError, RecursionError):
            raise HTTPException(422, "INVALID_CALIBRATION_SCOPE_KEYS")
        authorized, _task_contexts = await workspace.analysis_scope(db, cycle_id, keys, context)
        _authorized, items, schema = await workspace.filtered_analysis_scope(db, authorized, context, None, options=True, fields_only=fields_only)
        return items, schema
    raise HTTPException(422, "INVALID_MEMBER_FILTER")


async def _preset_owner_scope(cycle_id, context, db, source):
    from app.performance.member_filter_presets_model import PerformanceMemberFilterPreset as Preset
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(404, "CYCLE_NOT_FOUND")
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref)
    role = context.management_role or "" if source == "management" else ""
    return Preset, dict(owner_type=actor.actor_type, owner_ref=actor.actor_ref, cycle_id=cycle_id, management_role=role)


def _validate_preset_filters(filters, schema):
    from app.performance.member_filters_service import filter_member_rows
    filter_member_rows([], filters, schema)


@router.get("/project-management/filter-options")
async def project_management_filter_options(
    cycle_id: int = Query(..., ge=1),
    project_id: int | None = Query(default=None, ge=1),
    overview: bool = False,
    key: str | None = None,
    keyword: str | None = Query(default=None, max_length=128),
    fields_only: bool = False,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    selected_values: Annotated[list[str] | None, Query()] = None,
    member_list: bool = False,
    warm_candidates: bool = False,
):
    from app.performance.member_filters_service import MEMBER_LIST_WARM_FIELDS, invalid_filter, member_filter_options
    if key is not None and (not key.strip() or len(key) > 256):
        invalid_filter()
    if warm_candidates and (not member_list or overview or fields_only or key is not None or keyword is not None or selected_values is not None):
        invalid_filter()
    selected = _person_filter_selection(key, keyword, fields_only or (overview and key != "hrbp"), selected_values)
    items, schema = await _filter_schema_items(cycle_id, context, db, source="management", project_id=project_id,
        fields_only=fields_only, overview=overview, options_key=key, warm_candidates=warm_candidates, keyword=keyword, selected=selected)
    if warm_candidates:
        return member_filter_options(items, schema, keys=MEMBER_LIST_WARM_FIELDS)
    schema = deepcopy(schema)
    schema["_overview_filters"] = overview
    return await _member_filter_options_with_avatars(db, items, schema, key=key, keyword=keyword, fields_only=fields_only, selected_values=selected)


@router.get("/result-views/{kind}/filter-options")
async def result_view_filter_options(
    kind: Literal["team", "focus"],
    cycle_id: int = Query(..., ge=1),
    overview: bool = False,
    key: str | None = None,
    keyword: str | None = Query(default=None, max_length=128),
    fields_only: bool = False,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.member_filters_service import invalid_filter
    if key is not None and (not key.strip() or len(key) > 256):
        invalid_filter()
    include_history = not overview and (key is None or key.startswith("history_rating:"))
    items, schema = await _filter_schema_items(cycle_id, context, db, source="result", result_kind=kind, fields_only=fields_only,
        options_key=key, include_history=include_history, keyword=keyword)
    schema = deepcopy(schema)
    schema["_overview_filters"] = overview
    return await _member_filter_options_with_avatars(db, items, schema, key=key, keyword=keyword, fields_only=fields_only)


@router.get("/filter-presets")
async def list_generic_filter_presets(
    cycle_id: int = Query(..., ge=1),
    source: Literal["management", "result", "review", "calibration"] = Query(...),
    project_id: int | None = Query(default=None, ge=1),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    node_id: str | None = Query(default=None, max_length=96),
    phase_id: str | None = Query(default=None, max_length=96),
    scope_keys: str | None = Query(default=None, max_length=65536),
    overview: bool = False,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    member_list: bool = False,
):
    from app.performance.member_filters_service import parse_member_filters, resolve_legacy_department_values
    model, scope = await _preset_owner_scope(cycle_id, context, db, source)
    rows = list((await db.execute(select(model).where(
        *[getattr(model, key) == value for key, value in scope.items()],
    ).order_by(model.id))).scalars().all())
    parsed_rows = []
    for row in rows:
        try:
            parsed_rows.append((row, parse_member_filters(json.dumps(row.filters, ensure_ascii=False))))
        except HTTPException:
            continue
    conditions = [condition for _, parsed in parsed_rows for condition in parsed["conditions"]]
    keys = {condition["key"] for condition in conditions}
    include_history = source in {"review", "result"} and not overview and any(key.startswith("history_rating:") for key in keys)
    legacy = source == "management" and not overview and any(
        condition["key"] == "department" and any(not value.startswith("org:") for value in condition["values"])
        for condition in conditions
    )
    items, schema = await _filter_schema_items(cycle_id, context, db, source=source, project_id=project_id,
        result_kind=result_kind, node_id=node_id, phase_id=phase_id, scope_keys=scope_keys, overview=overview,
        include_history=include_history, fields_only=not legacy, preset_keys=keys)
    schema = deepcopy(schema)
    schema["_overview_filters"] = overview
    result = []
    validation_schema = {**schema, "_exact_department_path": False}
    for row, parsed in parsed_rows:
        try:
            _validate_preset_filters(parsed, validation_schema)
            if schema.get("_exact_department_path"):
                parsed = resolve_legacy_department_values(parsed, items)
        except HTTPException:
            continue
        result.append({"id": row.id, "name": row.name, "filters": parsed})
    return {"items": result}


@router.post("/filter-presets")
async def create_generic_filter_preset(
    cycle_id: int = Query(..., ge=1),
    source: Literal["management", "result", "review", "calibration"] = Query(...),
    project_id: int | None = Query(default=None, ge=1),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    node_id: str | None = Query(default=None, max_length=96),
    phase_id: str | None = Query(default=None, max_length=96),
    scope_keys: str | None = Query(default=None, max_length=65536),
    overview: bool = False,
    payload: object = Body(...),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    member_list: bool = False,
):
    from app.performance.member_filters_service import parse_member_filters, invalid_filter
    model, scope = await _preset_owner_scope(cycle_id, context, db, source)
    if not isinstance(payload, dict) or set(payload) != {"name", "filters"}:
        invalid_filter()
    name = payload["name"]
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 500:
        invalid_filter()
    try:
        raw = json.dumps(payload["filters"], ensure_ascii=False)
    except (ValueError, TypeError, RecursionError):
        invalid_filter()
    filters = parse_member_filters(raw)
    if not filters["conditions"]:
        invalid_filter()
    include_history = source in {"review", "result"} and not overview and any(
        condition["key"].startswith("history_rating:") for condition in filters["conditions"]
    )
    _, schema = await _filter_schema_items(cycle_id, context, db, source=source, project_id=project_id,
        result_kind=result_kind, node_id=node_id, phase_id=phase_id, scope_keys=scope_keys, overview=overview,
        include_history=include_history, fields_only=True, preset_keys={condition["key"] for condition in filters["conditions"]})
    schema = deepcopy(schema)
    schema["_overview_filters"] = overview
    _validate_preset_filters(filters, schema)
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    statement = insert(model).values(**scope, name=name.strip(), filters=filters).on_conflict_do_nothing(
        index_elements=[*scope, "name"],
    ).returning(model.id)
    preset_id = (await db.execute(statement)).scalar_one_or_none()
    if preset_id is None:
        raise HTTPException(409, "MEMBER_FILTER_NAME_EXISTS")
    await db.commit()
    return {"id": preset_id, "name": name.strip(), "filters": filters}


@router.delete("/filter-presets/{preset_id}")
async def delete_generic_filter_preset(
    preset_id: int,
    cycle_id: int = Query(..., ge=1),
    source: Literal["management", "result", "review", "calibration"] = Query(...),
    project_id: int | None = Query(default=None, ge=1),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    node_id: str | None = Query(default=None, max_length=96),
    phase_id: str | None = Query(default=None, max_length=96),
    scope_keys: str | None = Query(default=None, max_length=65536),
    overview: bool = False,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    model, scope = await _preset_owner_scope(cycle_id, context, db, source)
    await _filter_schema_items(cycle_id, context, db, source=source, project_id=project_id, result_kind=result_kind, node_id=node_id, phase_id=phase_id, scope_keys=scope_keys, fields_only=True)
    statement = delete(model).where(model.id == preset_id,
        *[getattr(model, key) == value for key, value in scope.items()]).returning(model.id)
    if (await db.execute(statement)).scalar_one_or_none() is None:
        raise HTTPException(404, "MEMBER_FILTER_PRESET_NOT_FOUND")
    await db.commit()
    return {"id": preset_id}


@router.get("/project-management/cycles/{cycle_id}/members/export", response_model=ProjectMemberPage)
async def export_cycle_project_members(
    cycle_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    sort_by: str | None = Query(default=None, max_length=256),
    sort_order: str | None = Query(default=None, pattern="^(asc|desc)$"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
):
    schema = {}
    exact = {"employee_no": employee_no} if employee_no is not None else {}
    items, columns, _total = await _cycle_member_rows(cycle_id, keyword, sort_by, sort_order, context, db, export=True, schema_out=schema, filters=filters, **exact)
    await hydrate_project_member_rows(db, items, context=context, verified_view=True)
    return ProjectMemberPage(items=items, total=len(items), page=1, page_size=len(items), rating_columns=columns, **schema)


class MemberWorkbookRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["members", "assessment", "changes"]
    project_id: int | None = Field(default=None, gt=0)
    keyword: str | None = Field(default=None, max_length=128)
    employee_no: str | None = Field(default=None, min_length=1, max_length=128)
    sort_by: str | None = Field(default=None, max_length=256)
    sort_order: Literal["asc", "desc"] | None = None
    filters: str | None = Field(default=None, max_length=262144)
    column_keys: list[Annotated[str, Field(min_length=1, max_length=256)]] | None = Field(default=None, max_length=512)


@router.post("/project-management/cycles/{cycle_id}/members/workbook")
async def export_management_member_workbook(
    cycle_id: int, payload: MemberWorkbookRequest,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from urllib.parse import quote
    from app.performance.member_export_data import member_export_data
    from app.performance.member_export_workbook import build_member_export_workbook

    if not context.management_role:
        raise HTTPException(403, "PERFORMANCE_MEMBER_EXPORT_FORBIDDEN")
    export_function = f"performance.frontend.export-{'members' if payload.kind == 'members' else 'details'}"
    authorized = await _cycle_member_scope(cycle_id, context, db, export=True, export_function=export_function,
                                           project_id=payload.project_id)
    schema = await _management_member_schema(context, db, authorized=authorized)
    items, _, _ = await _authorized_member_rows(authorized, payload.keyword, payload.sort_by, payload.sort_order,
                                                context, db, schema, export=True, employee_no=payload.employee_no)
    if payload.filters is not None:
        items, _ = await _apply_member_filters(items, schema, payload.filters, context, db, cycle_id=cycle_id,
                                              export=True, management_mode="members", authorized=authorized,
                                              export_function=export_function)
    data = await member_export_data(db, {project.id: project for project, _ in authorized}, items, schema,
                                    payload.kind, payload.column_keys)
    workbook = await run_in_threadpool(build_member_export_workbook, payload.kind, data)
    prefix = {"members": "绩效评估结果", "assessment": "绩效评估详情", "changes": "绩效结果变更详情"}[payload.kind]
    filename = quote(f"{prefix}-{cycle_id}.xlsx")
    return Response(workbook, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
                             "Cache-Control": "no-store"})


async def _member_visibility_role(context, project, member, scope, actor_ref, db):
    if _is_cycle_manager(context):
        return await resolve_subject_visibility_role(db, context, actor_ref, member, SimpleNamespace(node_type="", config={}), project)
    return "hrbp" if await _limited_project_role(context, project, db, scope) else "activity_manager"


async def _report_rating_modified_times(project, nodes, members, tasks, effective_results, metadata, db):
    from app.performance.result_service import final_rating_modified_at

    sources = {}
    final_node = _final_result_snapshot(nodes)
    if final_node is None or not metadata:
        return {}
    members_by_key = {(member.snapshot_id, member.employee_no): member for member in members}
    tasks_by_key = {}
    for task in tasks:
        key = (task.member_snapshot_id, task.target_employee_no)
        if (key in members_by_key and key in effective_results and task.project_id == project.id and task.cycle_ref == project.cycle_ref
                and task.status == "completed" and task.submitted_at is not None and task.revoked_at is None
                and (task.node_snapshot_id == final_node.id or task.task_kind == "calibration")):
            event_type = "CALIBRATION_ADJUSTED" if task.task_kind == "calibration" else "PERFORMANCE_TASK_SUBMITTED"
            sources[("PERFORMANCE_NODE_TASK", str(task.id), event_type)] = key
            tasks_by_key.setdefault(key, []).append(task)
    for key in members_by_key.keys() & effective_results.keys():
        appeal = effective_results[key].get("appeal")
        if appeal is not None and appeal.closed_at is not None:
            sources[("PERFORMANCE_RECONSIDERATION", str(appeal.id), "PERFORMANCE_RECONSIDERATION_CLOSED")] = key
    if not sources:
        return {}
    events = (await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == project.cycle_ref,
        tuple_(PerformanceAuditEvent.subject_type, PerformanceAuditEvent.subject_ref, PerformanceAuditEvent.event_type).in_(list(sources)),
    ))).scalars().all()
    grouped = {}
    for event in events:
        key = sources.get((event.subject_type, event.subject_ref, event.event_type))
        if key is not None and event.employee_no == key[1] and (event.after_state or {}).get("project_id") == project.id:
            grouped.setdefault(key, []).append(event)

    def rating_signature(answers):
        return tuple((option or {}).get("id") for rating in metadata
                     for option in [_matrix_rating_value(answers.get(rating["answer_key"]), rating["options"])])

    return {key: final_rating_modified_at(
        nodes, tasks_by_key.get(key, ()), effective_results[key], grouped.get(key, ()), rating_signature,
        shared_state=members_by_key[key].shared_result_state, appeal=effective_results[key].get("appeal"),
    ) for key in members_by_key.keys() & effective_results.keys()}


def _member_projection_keys(keys):
    selected = set(keys)
    if "department" in selected:
        selected.add("department_path")
    if selected & {"job_sequence", "job_sequence_descendants"}:
        selected.update({"job_sequence", "job_family", "job_category"})
    return selected


async def _project_member_rows(project, scope, keyword, sort_by, sort_order, context, db, *, page=None, page_size=50, employee_nos=None, readonly=False, report_drilldown=False, filter_keys=None):
    full_rows = filter_keys is None
    include_actions = full_rows and not readonly and not is_history(project)
    include_progress = full_rows or "completion" in filter_keys
    project_id = project.id
    snapshot_id = _latest_member_snapshot_statement(project_id)
    statement = select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == snapshot_id)
    selected_keys = None if full_rows else _member_projection_keys(filter_keys)
    if selected_keys is not None:
        attrs = {"id", "snapshot_id", "employee_no", "display_name", "organization_ref", "direct_supervisor_employee_no"}
        attrs.update(selected_keys & (_MEMBER_SNAPSHOT_ATTRS | {"hire_date"}))
        if "department" in selected_keys:
            attrs.update(ORGANIZATION_FIELDS)
        if "hrbp" in selected_keys:
            attrs.add("hrbp_employee_no")
        if any(key.startswith("rating:") for key in selected_keys):
            attrs.add("shared_result_state")
        statement = statement.options(load_only(*(getattr(PerformanceProjectMember, attr) for attr in sorted(attrs)), raiseload=True))
    if scope is not None:
        statement = statement.where(PerformanceProjectMember.employee_no.in_(scope))
    if employee_nos is not None:
        statement = statement.where(PerformanceProjectMember.employee_no.in_(employee_nos))
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
    actor_ref = str(actor.actor_ref)
    if isinstance(keyword, str) and keyword.strip():
        pattern = f"%{keyword.strip()}%"
        condition = or_(
            PerformanceProjectMember.display_name.ilike(pattern),
            PerformanceProjectMember.employee_no.ilike(pattern),
            PerformanceProjectMember.organization_ref.ilike(pattern),
        )
        statement = statement.where(condition)

    if page is not None:
        member_total = await db.scalar(select(func.count()).select_from(statement.subquery()))
        statement = statement.offset((page - 1) * page_size).limit(page_size)
    name_order = PerformanceProjectMember.display_name.desc() if page is not None and sort_by == "name" and sort_order == "desc" else PerformanceProjectMember.display_name.asc()
    members = list((await db.execute(statement.order_by(name_order, PerformanceProjectMember.id.asc()))).scalars().all())
    if page is None:
        member_total = len(members)
    supervisor_names = await _snapshot_supervisor_names(db, members) if full_rows or "direct_supervisor" in filter_keys else {}
    info = getattr(db, "info", None)
    column_cache = info.get("performance_member_read_columns", {}) if isinstance(info, dict) else {}
    cached = column_cache.get((context, project.id, None if scope is None else frozenset(scope), readonly))
    visibility_rules = cached["rules"] if cached else await load_subject_visibility_rules(db)
    visible_fields_by_member: dict[int, list[str]] = {}
    for member in members:
        role = "leader" if readonly else await _member_visibility_role(context, project, member, scope, actor_ref, db)
        visible_fields_by_member[member.id] = visibility_rules[role]

    nodes = cached["nodes"] if cached else list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    final_node = _final_result_snapshot(nodes)
    metadata = cached.get("metadata") if cached else None
    if metadata is None:
        metadata = _task_rating_metadata(await _matrix_node_schema(final_node, project, db)) if final_node is not None else []
    rating_columns = [{"key": item["key"], "label": item["label"]} for item in metadata]
    column_schema = await _project_member_column_schema(project, scope, context, db, nodes=nodes, rating_columns=rating_columns, rating_metadata=metadata, actor_ref=actor_ref, rules=visibility_rules, readonly=readonly)
    if sort_by is not None and sort_by not in column_schema["sort_keys"]:
        raise HTTPException(status_code=422, detail="INVALID_MEMBER_SORT_KEY")
    projected_keys = set(column_schema["allowed_column_keys"])
    if not full_rows:
        projected_keys &= selected_keys
        metadata = [rating for rating in metadata if rating["key"] in projected_keys]
    stage_nodes = nodes if full_rows else [node for node in nodes if f"stage:{node.node_id}" in projected_keys]
    previous_levels = {}
    if members and "previous_position_level" in projected_keys:
        load_previous_levels = _previous_published_position_levels if readonly else _previous_member_position_levels
        previous_levels = await load_previous_levels(db, project, {member.employee_no for member in members})
    stages = await _delegatable_stages(db, project, nodes) if include_actions else {}
    tasks = []
    if members and nodes and (include_progress or metadata or stage_nodes):
        task_statement = select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project.id,
            PerformanceNodeTask.member_snapshot_id == snapshot_id,
            PerformanceNodeTask.target_employee_no.in_({member.employee_no for member in members}),
            PerformanceNodeTask.revoked_at.is_(None),
        )
        if not include_progress and not metadata:
            task_statement = task_statement.where(PerformanceNodeTask.node_snapshot_id.in_([node.id for node in stage_nodes]))
        tasks = list((await db.execute(task_statement)).scalars().all())
    reviewer_avatar_bindings = {}
    progress_detail = {}
    if include_progress and members:
        node_by_id = {node.id: node for node in nodes}
        progress_rows = [(task, node_by_id[task.node_snapshot_id]) for task in tasks
            if task.node_snapshot_id in node_by_id and task.project_id == project.id and task.cycle_ref == project.cycle_ref
            and task.task_kind == "evaluation" and node_by_id[task.node_snapshot_id].node_type == "evaluation"
            and task.status in {"pending", "completed"}]
        progress_detail = await _communication_progress_detail(db, project, {member.employee_no for member in members}, viewer_ref=actor_ref, rows=progress_rows, avatar_bindings_by_employee=reviewer_avatar_bindings)
    progress = {employee: value["completion"] for employee, value in progress_detail.items()}
    if not include_actions:
        active_by_task = {}
        progress_scope = set()
    else:
        task_ids = [task.id for task in tasks]
        active_by_task: dict[int, list[PerformanceNodeTaskAuthorization]] = {}
        if task_ids:
            for record in list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
                PerformanceNodeTaskAuthorization.task_id.in_(task_ids),
                PerformanceNodeTaskAuthorization.project_id == project.id,
                PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
                PerformanceNodeTaskAuthorization.status == "ACTIVE",
            ))).scalars().all()):
                active_by_task.setdefault(record.task_id, []).append(record)
        progress_scope = await _task_management_scope_or_empty(context, project, db, TASK_EVALUATION_AUTHORIZATION_KEY) if stages else set()
    by_employee: dict[str, list[PerformanceNodeTask]] = {}
    for task in tasks:
        by_employee.setdefault(task.target_employee_no, []).append(task)

    effective_results = await _effective_project_results(project, nodes, tasks, db, members=members,
        **({"include_appeal": True} if report_drilldown else {})) if tasks and (full_rows or metadata) else {}
    modified_times = {}
    if report_drilldown and effective_results:
        allowed = set(column_schema["allowed_column_keys"])
        modified_times = await _report_rating_modified_times(
            project, nodes, members, tasks, effective_results, [rating for rating in metadata if rating["key"] in allowed], db,
        )
    from app.performance.member_columns_service import column_schema as build_column_schema, report_drilldown_column_schema, SNAPSHOT_PROFILE_FIELDS
    from app.performance.member_reminders import can_remind_member, preload_member_reminders
    items = []
    people_cache = {}
    row_schemas = {}
    if include_actions:
        await preload_member_reminders(project, members, context, db, tasks=tasks, nodes=nodes, active_by_task=active_by_task, actor=actor)
    for member in members:
        visible_fields = visible_fields_by_member[member.id]
        field_key = tuple(visible_fields)
        if field_key not in row_schemas:
            row_schema = build_column_schema(rating_columns, visible_fields, nodes, available_profile_fields=SNAPSHOT_PROFILE_FIELDS | {"previous_position_level", "project_name", "hrbp"})
            if report_drilldown:
                row_schema = report_drilldown_column_schema(row_schema)
            if not full_rows:
                row_schema = {"allowed_column_keys": [key for key in row_schema["allowed_column_keys"] if key in projected_keys]}
            row_schemas[field_key] = row_schema, set(row_schema["allowed_column_keys"])
        row_schema, row_keys = row_schemas[field_key]
        item = {
            "id": member.id, "root_review_id": member.id, "project_id": project.id,
            "employee_no": member.employee_no, "display_name": member.display_name,
            "visible_profile_fields": visible_fields,
            **_member_snapshot_values(member, _MEMBER_SNAPSHOT_FIELDS if full_rows else row_keys),
        }
        member_tasks = by_employee.get(member.employee_no, [])
        final_tasks = [task for task in member_tasks if metadata and final_node is not None and task.node_snapshot_id == final_node.id and getattr(task, "submitted_at", None) is not None]
        latest_final = max(final_tasks, key=lambda task: (task.submitted_at, task.id), default=None)
        effective = effective_results.get((member.snapshot_id, member.employee_no))
        item["ratings"] = _rating_values_from_answers(effective["answers"], metadata) if effective is not None else _task_rating_values(latest_final, metadata)
        if full_rows and len(metadata) == 1:
            rating = item["ratings"][metadata[0]["key"]]
            item["rating"] = rating["label"] if rating else None
            item["rating_tone"] = rating["color"] if rating else None
        if include_progress:
            item["completion"] = progress.get(member.employee_no, "0/0")
        if full_rows or "direct_supervisor" in row_keys:
            item["direct_supervisor"] = supervisor_names.get((member.snapshot_id, getattr(member, "direct_supervisor_employee_no", None)))
        if "hrbp" in visible_fields and (full_rows or "hrbp" in row_keys):
            hrbp_no = getattr(member, "hrbp_employee_no", None)
            people = await _delegation_snapshot_people(db, member.snapshot_id, people_cache) if hrbp_no else {}
            person = people.get(hrbp_no)
            item["hrbp"] = getattr(person, "display_name", None) or hrbp_no
        if full_rows or "project_name" in row_keys:
            item["project_name"] = getattr(project, "name", None)
        if full_rows or "previous_position_level" in row_keys:
            item["previous_position_level"] = previous_levels.get(member.employee_no) if "position_level" in visible_fields else None
        if full_rows or "department_path" in row_keys:
            item["department_path"] = member.organization_ref if "department" in visible_fields else None
        mask_keys = _MEMBER_MASKED_FIELDS if full_rows else _MEMBER_MASKED_FIELDS & row_keys
        if mask_keys:
            profile = mask_profile_values({key: item.get(key) for key in mask_keys}, visible_fields)
            item.update({key: profile[key] for key in mask_keys})
        if full_rows:
            item["can_view_detail"] = True
            item["rating_columns"] = rating_columns
            item["evaluate_ratio"] = progress_detail.get(member.employee_no)
        if include_actions:
            item["can_remind"] = await can_remind_member(project, member.employee_no, context, db)
            options = await _member_task_options(member, member_tasks, stages, active_by_task, progress_scope, project, context, actor_ref, db, people_cache, management_only=True)
            item["task_id"] = options[0].task_id if options and options[0].can_authorize else None
            item["can_authorize"] = bool(options) and any(option.can_authorize for option in options)
            item["task_map"] = [option.model_dump() for option in options]
        if report_drilldown:
            item["final_review_modified_at"] = modified_times.get((member.snapshot_id, member.employee_no))
        _member_row_column_values(item, row_schema, stages=_member_stage_values(member_tasks, stage_nodes, project) if stage_nodes and not report_drilldown else None)
        filter_values = {}
        if "direct_supervisor" in item["column_values"] and member.direct_supervisor_employee_no:
            filter_values["direct_supervisor"] = {"value": member.direct_supervisor_employee_no, "label": item["direct_supervisor"] or (member.direct_supervisor_employee_no if readonly else "人员信息不可用")}
        answers = effective["answers"] if effective is not None else (latest_final.answers or {}) if latest_final is not None else {}
        for rating in metadata:
            if rating["key"] not in item["column_values"]:
                continue
            option = _matrix_rating_value(answers.get(rating["answer_key"]), rating["options"])
            filter_values[rating["key"]] = None if option is None or option.get("id") is None else {
                "value": str(option["id"]), "label": str(option.get("code") or option.get("label") or option["id"]),
                "color": option.get("color"),
            }
        item["filter_values"] = filter_values
        if full_rows:
            response = ProjectMemberResponse(**item)
            response._reviewer_avatar_bindings = reviewer_avatar_bindings.get(member.employee_no, [])
            items.append(response)
        else:
            items.append(SimpleNamespace(**item, _filter_member=member))
    _sort_member_rows(items, sort_by, sort_order, rating_columns, column_schema)
    return (items, rating_columns, member_total) if page is not None else (items, rating_columns)


async def _reconsideration_detail(project, member, node, tasks, context, actor, db, *, source_task_id=None):
    from app.performance.reconsideration_service import reconsideration_for_task
    from app.performance.reconsideration_result_service import task_result, submitted_answers, result_adjustments
    from app.performance.member_reminders import can_remind_member

    related = [task for task in tasks if task.node_snapshot_id == node.id
               and task.task_kind == "result_reconsideration" and getattr(task, "revoked_at", None) is None]
    if not related:
        return None, None
    latest = max(related, key=lambda task: (task.submitted_at is not None,
                 task.submitted_at.isoformat() if task.submitted_at else "", task.id))
    appeal = await reconsideration_for_task(db, latest)
    schema, baseline = task_result(appeal)
    answers = submitted_answers(appeal.result_snapshot, latest.answers)
    cache = {}
    stages = {node.id: {"node": node, "key": f"management-{node.node_id}", "label": node.name}}
    options = await _member_task_options(member, related, stages, None, None, project, context, str(actor.actor_ref), db, cache)
    people = await _delegation_snapshot_people(db, member.snapshot_id, cache)
    handlers = []
    editable_task = None
    window_open = False
    deadline = _task_window(latest, node, project)[1]
    for task in related:
        editable, allowed = _self_summary_state(task, *_task_window(task, node, project), False)
        window_open = window_open or editable and allowed
        if (editable and allowed and actor.actor_type == "EMPLOYEE"
                and await _task_edit_allowed(db, task, str(actor.actor_ref)) and editable_task is None):
            editable_task = task
        roles = [option for option in options if option.task_id == task.id]
        handlers_for_task = sorted(await _task_handlers(db, task))
        reminder_allowed = bool(handlers_for_task and roles and _reminder_task_pending(task, node, project)
            and await can_remind_member(project, member.employee_no, context, db,
                source_task_id=source_task_id, node_id=node.node_id, task_id=task.id))
        for handler in handlers_for_task:
            for role in roles:
                handlers.append({"task_id": task.id, "employee_no": handler,
                    "display_name": getattr(people.get(handler), "display_name", None) or handler,
                    "role_key": role.role_key, "role_label": role.role_label,
                    "can_remind": reminder_allowed})
    events = list((await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.subject_type == "PERFORMANCE_RECONSIDERATION",
        PerformanceAuditEvent.subject_ref == str(appeal.id),
        PerformanceAuditEvent.cycle_ref == project.cycle_ref,
        PerformanceAuditEvent.employee_no == member.employee_no,
        PerformanceAuditEvent.event_type == "PERFORMANCE_RECONSIDERATION_CLOSED",
    ).order_by(PerformanceAuditEvent.event_at, PerformanceAuditEvent.id))).scalars().all())
    history = []
    avatar_bindings = []
    last_actor_ref = getattr(appeal, "closed_by_ref", None)
    for event in events:
        state = event.after_state or {}
        before = event.before_state or {}
        actor_type, actor_ref = event.actor_type, event.actor_ref
        if "identity_switch" in state:
            switch = state["identity_switch"]
            actor_type, actor_ref = (switch.get("business_actor_type"), switch.get("business_actor_ref")) if isinstance(switch, dict) else (None, None)
        actual_ref = str(actor_ref or event.actor_ref)
        snapshot_person = people.get(actor_ref) if actor_type == "EMPLOYEE" and isinstance(actor_ref, str) else None
        last_actor_ref = actual_ref
        before_values = before.get("answers")
        after_values = state.get("answers")
        if before_values is None:
            before_values = next(iter((before.get("result") or {}).get("contents") or []), {}).get("answers") or baseline
        if after_values is None:
            after_values = next(iter((state.get("result") or {}).get("contents") or []), {}).get("answers") or baseline
        name = getattr(snapshot_person, "display_name", None)
        row = {"submitted_at": state.get("submitted_at") or event.event_at.isoformat(),
               "display_name": name or state.get("display_name") or actual_ref,
               "adjustments": result_adjustments(schema, before_values, after_values)}
        history.append(row)
        if name and name.strip():
            avatar_bindings.append((row, actor_ref, ""))
    await hydrate_avatar_bindings(db, avatar_bindings)
    history.sort(key=lambda item: _parse_time(item["submitted_at"]))
    submitted_at = history[-1]["submitted_at"] if history else latest.submitted_at.isoformat() if latest.submitted_at else None
    submitted_by = history[-1]["display_name"] if history else getattr(people.get(str(last_actor_ref)), "display_name", None) or last_actor_ref
    history.reverse()
    return {"reason": appeal.reason,
        "status": "deadline_locked" if not window_open else "submitted_editable" if submitted_at else "pending",
        "handlers": handlers, "adjustments": result_adjustments(schema, baseline, answers), "history": history,
        "form_schema": schema, "answers": answers, "submitted_at": submitted_at, "submitted_by": submitted_by,
        "deadline_at": deadline.isoformat() if deadline else None,
        "can_edit": editable_task is not None, "edit_task_id": editable_task.id if editable_task else None}, appeal


async def _final_result_history(project, snapshot_id, employee_no, schema, db, *, nodes=None, final_node_id=None):
    from app.performance.reconsideration_result_service import result_adjustments

    if not any(section.get("fields") for section in schema):
        return []
    if nodes is None:
        nodes = (await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
        ))).scalars().all()
    final_node = _final_result_snapshot(nodes)
    if final_node is None or final_node_id is not None and final_node.id != final_node_id:
        return []
    by_node = {node.id: node for node in nodes if node is final_node or node.node_type == "calibration"}
    tasks = (await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == snapshot_id,
        PerformanceNodeTask.target_employee_no == employee_no,
        PerformanceNodeTask.node_snapshot_id.in_(by_node),
    ))).scalars().all()
    sources = {str(task.id): task for task in tasks
               if task.member_snapshot_id == snapshot_id and task.target_employee_no == employee_no
               and task.project_id == project.id and task.cycle_ref == project.cycle_ref
               and task.node_snapshot_id in by_node
               and shared_results.participates(task, by_node[task.node_snapshot_id])}
    if not sources:
        return []
    events = list((await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == project.cycle_ref,
        PerformanceAuditEvent.employee_no == employee_no,
        PerformanceAuditEvent.subject_type == "PERFORMANCE_NODE_TASK",
        PerformanceAuditEvent.subject_ref.in_(list(sources)),
        PerformanceAuditEvent.event_type.in_(["PERFORMANCE_TASK_SUBMITTED", "CALIBRATION_ADJUSTED"]),
    ).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc()))).scalars().all())
    history = []
    for event in sorted(events, key=lambda item: (item.event_at, item.id), reverse=True):
        task = sources.get(event.subject_ref)
        if task is None:
            continue
        node = by_node[task.node_snapshot_id]
        before, after = event.before_state or {}, event.after_state or {}
        expected = "CALIBRATION_ADJUSTED" if task.task_kind == "calibration" else "PERFORMANCE_TASK_SUBMITTED"
        if (event.event_type != expected or after.get("project_id") != project.id
                or after.get("node_id") != node.node_id):
            continue
        state = after.get("shared_result_state")
        if isinstance(state, dict):
            if not before.get("source_task_id") and not before.get("revision"):
                continue
            old, new = before.get("answers"), state.get("answers")
        else:
            old, new = before.get("answers"), after.get("answers")
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        old = project_self_summary_answers(schema, old, include_readonly=True)
        new = project_self_summary_answers(schema, new, include_readonly=True)
        adjustments = result_adjustments(schema, old, new)
        if not adjustments:
            continue
        switch = after.get("identity_switch") or {}
        actor_type = switch.get("business_actor_type", event.actor_type)
        actor_ref = switch.get("business_actor_ref", event.actor_ref)
        history.append({"id": event.id, "submitted_at": event.event_at,
            "display_name": "评估人", "node_name": node.name, "adjustments": adjustments,
            "_actor_ref": str(actor_ref) if actor_type == "EMPLOYEE" else None})
    actor_refs = {item["_actor_ref"] for item in history if item["_actor_ref"]}
    names = {}
    if actor_refs:
        people = list((await db.execute(select(PerformanceAuthorizationSnapshotPerson).join(
            PerformanceProjectMemberSnapshot,
            PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
        ).where(PerformanceProjectMemberSnapshot.id == snapshot_id,
                PerformanceProjectMemberSnapshot.project_id == project.id,
                PerformanceAuthorizationSnapshotPerson.employee_no.in_(actor_refs)))).scalars().all())
        names = {person.employee_no: person.display_name for person in people if person.display_name and person.display_name.strip()}
    avatar_bindings = []
    for item in history:
        actor_ref = item.pop("_actor_ref")
        if actor_ref in names:
            item["display_name"] = names[actor_ref]
            avatar_bindings.append((item, actor_ref, ""))
    await hydrate_avatar_bindings(db, avatar_bindings)
    return history


async def _result_opening_detail(project, member, db):
    opening = await db.scalar(select(PerformanceResultOpening).where(
        PerformanceResultOpening.project_id == project.id,
        PerformanceResultOpening.cycle_ref == project.cycle_ref,
        PerformanceResultOpening.employee_no == member.employee_no,
    ))
    if opening is None:
        return {"opened_at": None, "opened_by": None, "opening_method": None}
    actor_type = opening.opened_by_type
    method = "automatic" if actor_type == "SYSTEM" else "manual" if actor_type in {"EMPLOYEE", "PORTAL_USER"} else None
    name = None
    if actor_type == "SYSTEM":
        name = "系统"
    elif actor_type == "EMPLOYEE":
        person = await db.scalar(select(PerformanceAuthorizationSnapshotPerson).join(
            PerformanceProjectMemberSnapshot,
            PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
        ).where(PerformanceProjectMemberSnapshot.id == member.snapshot_id,
                PerformanceProjectMemberSnapshot.project_id == project.id,
                PerformanceAuthorizationSnapshotPerson.employee_no == opening.opened_by_ref))
        name = person.display_name if person else None
    elif actor_type == "PORTAL_USER" and str(opening.opened_by_ref).isdigit():
        user = await db.get(User, int(opening.opened_by_ref))
        name = user.display_name if user else None
    return {"opened_at": opening.opened_at, "opened_by": name.strip() if name and name.strip() else None, "opening_method": method}


async def _project_member_detail(
    project: PerformanceProject,
    employee_no: str,
    context: PerformanceAccessContext,
    db: AsyncSession,
    root_review_id: int | None = None,
    *,
    skip_scope: bool = False,
    visibility_role: str | None = None,
    reference_node_id: str | None = None,
    source_task_id: int | None = None,
    view: str | None = None,
    tab: str | None = None,
    read_context: dict | None = None,
    include_actions: bool = True,
    reference_source_only: bool = False,
    team_cycle_id: int | None = None,
    published_reference_actor: TrustedPerformanceActor | None = None,
    task_drawer_source: PerformanceNodeTask | None = None,
    keep_configured_360=False,
):
    """被评估人管理详情（management_tabs + stage_views）。

    skip_scope=True 用于评估人（handler）视角——调用方已通过 _self_summary_task 的
    handler 授权保证该成员可见，跳过 _project_data_scope 的管理范围检查；
    visibility_role 由调用方传入（评估人视角用 resolve_subject_visibility_role 的结果），
    None 时按管理视角计算（_member_visibility_role）。published_reference_actor 仅用于来源
    已授权且开通记录已绑定的历史投影，保留来源身份和管理角色，不重复鉴权历史项目。
    """
    _enable_member_read_reuse(db)
    published_reference = published_reference_actor is not None
    if context.management_role:
        visibility_role = "hrbp" if context.management_role == "hrbp" else "activity_manager"
    if not published_reference and (not skip_scope or context.management_role):
        scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
        if scope is not None and employee_no not in scope:
            raise HTTPException(status_code=404, detail="PROJECT_MEMBER_NOT_FOUND")
    else:
        scope = None
    member_query = select(PerformanceProjectMember).join(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceProjectMember.snapshot_id,
    ).where(
        PerformanceProjectMemberSnapshot.project_id == project.id,
        PerformanceProjectMember.employee_no == employee_no,
    )
    if root_review_id is not None:
        member_query = member_query.where(PerformanceProjectMember.id == root_review_id)
    if root_review_id is None or reference_source_only:
        member_query = member_query.where(PerformanceProjectMember.snapshot_id == _latest_member_snapshot_statement(project.id))
    if reference_source_only:
        member_query = member_query.where(PerformanceProjectMemberSnapshot.cycle_ref == project.cycle_ref)
    member = await db.scalar(member_query)
    if member is None:
        raise HTTPException(status_code=404, detail="PROJECT_MEMBER_NOT_FOUND")
    snapshot_id = member.snapshot_id
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    tasks = list((await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.member_snapshot_id == snapshot_id,
        PerformanceNodeTask.target_employee_no == employee_no,
        PerformanceNodeTask.node_snapshot_id.in_([node.id for node in nodes]),
        PerformanceNodeTask.revoked_at.is_(None),
    ).order_by(PerformanceNodeTask.id))).scalars().all())
    if published_reference:
        tasks = [task for task in tasks if task.cycle_ref == project.cycle_ref]
    all_nodes, all_tasks = nodes, tasks
    nodes = [node for node in nodes if node.node_type in {"work_summary", "evaluation", "result_communication", "result_reconsideration"}]
    by_node = {node.id: [] for node in nodes}
    for task in tasks:
        if task.node_snapshot_id in by_node:
            by_node[task.node_snapshot_id].append(task)
    if task_drawer_source is not None:
        selected_node = next((node for node in nodes if node.id == task_drawer_source.node_snapshot_id), None)
    else:
        submitted_communications = [(task, node) for node in nodes if node.node_type == "result_communication" for task in by_node[node.id] if task.submitted_at is not None]
        selected_node = max(submitted_communications, key=lambda pair: (pair[0].submitted_at, pair[0].id))[1] if submitted_communications else _final_result_snapshot(nodes)
        selected_node = selected_node or next((node for node in reversed(nodes) if by_node[node.id]), None)
        if reference_node_id is not None:
            selected_node = next((node for node in nodes if node.node_type == "result_reconsideration"
                                  and node.node_id == reference_node_id and by_node[node.id]), selected_node)
    if selected_node is None:
        raise HTTPException(status_code=404, detail="PROJECT_MEMBER_DETAIL_NOT_FOUND")
    management_reference = None
    member_reference_scope = (not skip_scope and context.management_role in {"hrbp", "project_admin"}) or (
        team_cycle_id is not None and skip_scope and not context.management_role
    )
    if member_reference_scope and not published_reference and reference_node_id is None and source_task_id is None:
        config = _snapshot_more_reference(selected_node)
        if (config is not None and (config[1].get("performance") or {}).get("viewable", True) is True
                and any(task.cycle_ref == project.cycle_ref for related in by_node.values() for task in related)):
            management_reference = config
    if reference_source_only:
        if management_reference is None:
            raise HTTPException(404, "PERFORMANCE_REFERENCE_NOT_FOUND")
        return management_reference
    actor = published_reference_actor or await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
    active_by_task = None
    started = getattr(project, "status", None) == PROJECT_STATUS_STARTED
    if read_context is not None and started and include_actions:
        active_by_task = await _member_action_grants(project, tasks, db)
    if read_context is not None:
        read_context.update(member=member, nodes=all_nodes, tasks=tasks, actor=actor, active_by_task=active_by_task)
    from app.performance.member_reminders import preload_member_reminders
    nodes_by_id = {node.id: node for node in all_nodes}
    reminder_candidates = set() if published_reference else None if view != "drawer" else {
        task.id for task in tasks if task.node_snapshot_id in nodes_by_id
        and _reminder_task_pending(task, nodes_by_id[task.node_snapshot_id], project)
    }
    if started and (reminder_candidates is None or reminder_candidates):
        await preload_member_reminders(project, [member], context, db, tasks=tasks, nodes=all_nodes, active_by_task=active_by_task, actor=actor)
    selected_tasks = by_node[selected_node.id]
    selected_task = max(selected_tasks, key=lambda task: (task.submitted_at is not None, task.submitted_at.isoformat() if task.submitted_at else "", task.id), default=None)
    current_tab = f"management-{selected_node.node_id}"
    active_tab = tab if isinstance(tab, str) and tab else current_tab
    task_references = []
    display_nodes = nodes
    if task_drawer_source is not None:
        reference_tab = active_tab.replace("management-", "reference-", 1) if active_tab.startswith("management-") else active_tab
        task_references = await _reference_tabs(task_drawer_source, selected_node, project, str(actor.actor_ref), db,
            view="drawer", tab=reference_tab, context=context, history_actor=actor)
        if not any(item["key"] == reference_tab for item in task_references):
            active_tab = current_tab
        for item in task_references:
            if item["key"] != MORE_REFERENCE_TAB:
                item["key"] = item["key"].replace("reference-", "management-", 1)
        display_nodes = [selected_node]
    templates, raw_templates = {}, {}
    for node in nodes:
        frozen_template = (node.config or {}).get("template") or {}
        if _is_reviewer_360_reference(frozen_template):
            raw_templates[node.id] = frozen_template
            continue
        source = next(iter(by_node[node.id]), None)
        if view != "drawer" or (node in display_nodes and active_tab == f"management-{node.node_id}"):
            templates[node.id] = await _reference_template(source, node, project, db)
        else:
            raw_templates[node.id] = await _reference_template_metadata(source, node, project, db)
    template_metadata = {**raw_templates, **templates}
    reference_node = next((node for node in nodes if node.node_id == reference_node_id), selected_node)
    selected_template = template_metadata[selected_node.id]
    reference_template = template_metadata[reference_node.id]
    relations = {str(content.get("reference_value")): content for content in reference_template.get("content") or [] if content.get("content_slot") == "reference" and content.get("reference_kind") == "node"}
    reviewer_360_ids = {node.node_id for node in nodes if _is_reviewer_360_reference(template_metadata[node.id])}
    for node_id in reviewer_360_ids:
        relations[node_id] = _viewable_node_reference(reference_template, node_id) or {}
    handler_refs = {str(task.handler_ref) for node in nodes for task in by_node[node.id] if task.handler_ref is not None}
    handler_names = {}
    if handler_refs:
        rows = (await db.execute(select(PerformanceAuthorizationSnapshotPerson.employee_no, PerformanceAuthorizationSnapshotPerson.display_name).join(
            PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
        ).where(PerformanceProjectMemberSnapshot.id == snapshot_id, PerformanceAuthorizationSnapshotPerson.employee_no.in_(handler_refs)))).all()
        handler_names = dict(rows)
    final_locked = any(task.task_kind == "calibration" and getattr(task, "calibration_completed_at", None) is not None for task in tasks)
    final_node = _final_result_snapshot(nodes)
    frozen_result = None
    if final_node is not None and (view != "drawer" or active_tab == f"management-{final_node.node_id}"):
        reconsideration_task = next((task for task in tasks if task.task_kind == "result_reconsideration"), None)
        if reconsideration_task is not None:
            from app.performance.reconsideration_service import reconsideration_for_task
            appeal = await reconsideration_for_task(db, reconsideration_task)
            frozen_result = (appeal.result_snapshot or {}).get("full_result_answers")
    tabs = []
    for node in reversed(display_nodes):
        content_loaded = view != "drawer" or active_tab == f"management-{node.node_id}"
        related = by_node[node.id]
        if node.node_type == "result_reconsideration":
            if not related or published_reference and not any(task.submitted_at is not None for task in related):
                continue
            if not content_loaded:
                representative = max(related, key=lambda task: (task.submitted_at is not None, task.submitted_at.isoformat() if task.submitted_at else "", task.id))
                deadline = _task_window(representative, node, project)[1]
                tabs.append({"key": f"management-{node.node_id}", "kind": "node", "node_id": node.node_id,
                    "node_name": node.name, "task_id": representative.id, "task_kind": node.node_type,
                    "employee_no": employee_no, "status": _reference_status(representative, node, project),
                    "deadline_at": deadline, "submitted_at": representative.submitted_at,
                    "submitted_by": None, "answer_submissions": [], "form_schema": [], "answers": {},
                    "editable": False, "submit_allowed": False, "can_remind": False, "content_loaded": False})
                continue
            detail, _appeal = await _reconsideration_detail(project, member, node, all_tasks, context, actor, db, source_task_id=source_task_id)
            if detail is None:
                continue
            representative = max(related, key=lambda task: (task.submitted_at is not None, task.submitted_at.isoformat() if task.submitted_at else "", task.id))
            tabs.append({"key": f"management-{node.node_id}", "kind": "node", "node_id": node.node_id,
                "node_name": node.name, "task_id": detail["edit_task_id"] or representative.id,
                "task_kind": node.node_type, "employee_no": employee_no,
                "status": "completed" if detail["submitted_at"] else "overdue" if detail["status"] == "deadline_locked" else "pending",
                "deadline_at": detail["deadline_at"], "submitted_at": detail["submitted_at"],
                "submitted_by": detail["submitted_by"], "answer_submissions": [{"display_name": detail["submitted_by"], "submitted_at": detail["submitted_at"]}] if detail["submitted_at"] and detail["submitted_by"] else [],
                "form_schema": detail["form_schema"], "answers": detail["answers"], "reconsideration": detail,
                "editable": detail["can_edit"], "submit_allowed": detail["can_edit"],
                "can_remind": any(handler["can_remind"] for handler in detail["handlers"]), "content_loaded": True})
            continue
        shared_final = node is final_node and bool((getattr(member, "shared_result_state", None) or {}).get("calibrated"))
        completed = [task for task in related if task.submitted_at is not None or shared_final]
        completed_total = len(completed)
        if node is final_node and completed and getattr(member, "shared_result_state", None) is not None:
            completed = completed[:1]
        schema, answers = [], {}
        anonymous = node.node_id in reviewer_360_ids
        if anonymous:
            relation = relations[node.node_id]
            feedback = await _reviewer_360_reference(project, snapshot_id, employee_no, node, related, relation, db, content_loaded=content_loaded, names=handler_names, viewer_ref=str(actor.actor_ref))
            if node is not selected_node and not (
                _reference_is_viewable(relation) if keep_configured_360 else "form_schema" in feedback or feedback.get("expected_count", len(related))
            ):
                continue
        else:
            feedback = {}
        for index, task in enumerate((completed or related[:1] if final_locked and node is final_node else completed) if content_loaded and not anonymous else []):
            if node is final_node and isinstance(frozen_result, dict):
                visible_answers = frozen_result
            else:
                _, visible_answers = await _task_visible_content(task, node, db, result_context=(all_nodes, all_tasks, member), template=templates[node.id])
            projected, visible_answers = project_reference_content(templates[node.id], relations.get(node.node_id, {}), visible_answers)
            for source_section in projected:
                section = deepcopy(source_section)
                if len(completed) > 1:
                    section["id"] = f"management-{node.node_id}-{index}-{section['id']}"
                    handler_name = handler_names.get(str(task.handler_ref))
                    section["name"] = f"{section.get('name') or node.name} · {handler_name or '评估 ' + str(index + 1)}"
                field_keys = {}
                for field in section.get("fields", []):
                    old_key = field["id"]
                    new_key = f"{section['id']}:{old_key}" if len(completed) > 1 else old_key
                    field_keys[old_key] = new_key
                    field["id"], field["readonly"] = new_key, True
                    if old_key in visible_answers:
                        answers[new_key] = visible_answers[old_key]
                for element in section.get("elements") or []:
                    if element.get("id") in field_keys:
                        element["id"] = field_keys[element["id"]]
                schema.append(section)
        representative = max(completed, key=lambda task: (task.submitted_at is not None, task.submitted_at.isoformat() if task.submitted_at else "", task.id), default=next(iter(related), None))
        statuses = []
        for task in related:
            available_at, due_at = _task_window(task, node, project)
            now = datetime.now(UTC)
            statuses.append("completed" if task.submitted_at is not None or shared_final else "not_started" if available_at and now < available_at else "overdue" if due_at and now > due_at else "pending")
        statuses = statuses or [_reference_status(None, node, project)]
        status = "completed" if related and completed_total == len(related) else "overdue" if "overdue" in statuses else "pending" if "pending" in statuses else "not_started"
        deadline = _task_window(representative, node, project)[1] if representative else _parse_time((_node_timing(project, node) or {}).get("end_at"))
        relation = relations.get(node.node_id, {})
        submissions = await _calibration_answer_submissions(representative, completed, db) if completed and not anonymous and content_loaded else []
        locked_management_final = (read_context is not None and view == "drawer" and content_loaded
                                   and final_locked and node is final_node and node.node_type == "evaluation")
        result_submitted = bool(completed or isinstance(frozen_result, dict)) if locked_management_final else None
        if (node is final_node and not anonymous and content_loaded and not isinstance(frozen_result, dict)
                and (representative is not None or result_submitted is False)):
            effective = await _effective_member_result(project.id, project.cycle_ref, snapshot_id, employee_no, db, nodes=all_nodes, tasks=all_tasks, member=member)
            if representative is not None:
                submissions = await _shared_answer_submissions(representative, effective, db)
            if result_submitted is not None:
                result_submitted = bool(result_submitted or effective["source_tasks"] or (effective.get("shared_state") or {}).get("submitted_at"))
        history = []
        if node is final_node and content_loaded and not anonymous:
            history_schema, _ = project_reference_content(templates[node.id], relations.get(node.node_id, {}), {})
            history = await _final_result_history(project, snapshot_id, employee_no, history_schema, db, nodes=all_nodes)
        comparison = None
        if content_loaded and representative is not None and not anonymous:
            comparison_rules = ((project.settings or {}).get("comparison_rules_snapshot") or {}).get("rules", [])
            comparison_node_ids = {rule[key] for rule in comparison_rules
                if node.node_id in (rule.get("first_node_id"), rule.get("second_node_id"))
                for key in ("first_node_id", "second_node_id")}
            for candidate in nodes:
                if candidate.node_id in comparison_node_ids and candidate.id not in templates:
                    templates[candidate.id] = await _reference_template(next(iter(by_node[candidate.id]), None), candidate, project, db)
                    template_metadata[candidate.id] = templates[candidate.id]
            comparison_schemas = {candidate.node_id: project_reference_content(template_metadata[candidate.id], relations.get(candidate.node_id, {}), {})[0] for candidate in nodes}
            if skip_scope:
                comparison_schemas[reference_node.node_id] = build_self_summary_schema(reference_template)
            _, comparison = await comparison_service.evaluate_task(db, representative, node, project, viewer_schemas=comparison_schemas, include_history=True,
                result_context=(all_nodes, all_tasks, member), templates=templates)
        tabs.append({
            "comparison": comparison,
            "key": f"management-{node.node_id}", "kind": "node", "node_id": node.node_id,
            "node_name": (relation.get("reference_settings") or {}).get("page_name") or node.name,
            "task_id": representative.id if representative is not None and not anonymous else None,
            "task_kind": node.node_type, "employee_no": employee_no, "status": status,
            "is_final_evaluation": node is final_node and node.node_type == "evaluation",
            **({"result_submitted": result_submitted} if result_submitted is not None else {}),
            "deadline_at": deadline, "submitted_at": representative.submitted_at if representative and not anonymous else None,
            "submitted_by": next((item["display_name"] for item in submissions if representative is not None and item["submitted_at"] == representative.submitted_at), None),
            "answer_submissions": submissions, "result_history": history,
            "final_result_locked": bool(final_locked and final_node is not None and node.id == final_node.id),
            "form_schema": schema, "answers": answers, "can_remind": False, "content_loaded": content_loaded,
            **feedback,
        })
    okr_relation = None if task_drawer_source is not None or published_reference else next((content for template in template_metadata.values() for content in template.get("content") or [] if _reference_is_viewable(content) and content.get("reference_kind") == "more" and content.get("reference_value") == "okr"), None)
    if okr_relation is not None:
        okr_loaded = view != "drawer" or active_tab == "management-okr"
        okr_content = await cycle_okr_content(db, employee_no, project.cycle_ref, context) if okr_loaded else {"okr": None, "okrs": []}
        tabs.append({"key": "management-okr", "kind": "okr", "node_id": "", "node_name": (okr_relation.get("reference_settings") or {}).get("page_name") or okr_relation.get("name") or "OKR", "task_id": None, "task_kind": None, "employee_no": employee_no, "status": "completed" if okr_content["okr"] is not None else "not_started", "deadline_at": None, "submitted_at": None, "submitted_by": None, "form_schema": [], "answers": {}, "can_remind": False, "content_loaded": okr_loaded, **okr_content})
    if not tabs:
        raise HTTPException(status_code=404, detail="PROJECT_MEMBER_DETAIL_NOT_FOUND")
    selected_tab = next(tab for tab in tabs if tab["node_id"] == selected_node.node_id)
    more_reference = _snapshot_more_reference(reference_node) if task_drawer_source is None else None
    if more_reference is not None:
        source_task = next((task for task in by_node[reference_node.id] if task.id == source_task_id), None)
        history_task_id = source_task.id if _can_read_performance_reference(source_task, reference_node, project, actor, context, more_reference[1]) else None
        more_tab = _more_reference_tab(more_reference, employee_no, history_task_id=history_task_id)
        if management_reference is not None:
            more_tab["management_reference_source"] = {
                "project_id": str(project.id), "member_id": str(member.id),
                **({"team_cycle_id": str(team_cycle_id)} if team_cycle_id is not None else {"management_role": context.management_role}),
            }
        tabs.append(more_tab)
        configured_keys = []
        for content in ((reference_node.config or {}).get("template") or {}).get("content") or []:
            if content.get("content_slot") != "reference" or (content.get("settings") or {}).get("allowView") is False:
                continue
            if _more_reference_config(content) is not None:
                configured_keys.append(MORE_REFERENCE_TAB)
            elif content.get("reference_kind") == "node" or content.get("reference_kind") == "more" and content.get("reference_value") == "okr":
                configured_keys.append(f"management-{content.get('reference_value')}")
        by_key = {item["key"]: item for item in tabs}
        configured = iter(by_key[key] for key in dict.fromkeys(configured_keys) if key in by_key)
        tabs = [next(configured) if item["key"] in configured_keys else item for item in tabs]
    tabs.extend(task_references)
    if visibility_role is None:
        visibility_role = await _member_visibility_role(context, project, member, scope, str(actor.actor_ref), db)
    visible_fields = (await load_subject_visibility_rules(db))[visibility_role]
    supervisor_name = None
    if "direct_supervisor" in visible_fields:
        supervisors = await _snapshot_supervisor_names(db, [member])
        supervisor_name = supervisors.get((snapshot_id, getattr(member, "direct_supervisor_employee_no", None)))
    opening_detail = await _result_opening_detail(project, member, db)
    cycle_row = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
    stage_views = []
    from app.performance.member_reminders import can_remind_member
    now = datetime.now(UTC)
    for node in reversed(display_nodes):
        related = by_node[node.id]
        if node.node_type == "result_reconsideration":
            reference = next((item for item in tabs if item["node_id"] == node.node_id), None)
            if reference is not None:
                stage_views.append({"node_id": node.node_id, "node_type": node.node_type, "node_name": node.name,
                    "key": reference["key"], "status": reference["status"], "task_id": reference["task_id"],
                    "task_kind": node.node_type, "deadline_at": reference["deadline_at"],
                    "submitted_at": reference["submitted_at"], "empty": False,
                    "can_fill": reference["editable"], "can_remind": reference["can_remind"],
                    "final_result_locked": False, "reminder_target": "、".join(dict.fromkeys(handler["display_name"] for handler in (reference.get("reconsideration") or {}).get("handlers", []))),
                    "anonymous": False})
            continue
        role_code = node_role_code(template_metadata[node.id])
        anonymous = role_code == ROLE_REVIEWER_360
        task = max(related, key=lambda item: (item.submitted_at is not None, item.submitted_at.isoformat() if item.submitted_at else "", item.id), default=None)
        visibility_config = ((project.settings or {}).get("anonymous_360_snapshot") or {}).get("config") or {}
        disclosure_anonymous = anonymous and visibility_config.get("enable", False) and (visibility_config.get("anonymous_object") == "all" or str(actor.actor_ref) == employee_no)
        statuses = []
        for item in related:
            available_at, due_at = _task_window(item, node, project)
            statuses.append("completed" if _task_completed(item) else "not_started" if available_at and now < available_at else "overdue" if due_at and now > due_at else "pending")
        statuses = statuses or [_reference_status(None, node, project)]
        stage_status = "completed" if related and all(_task_completed(item) for item in related) else "overdue" if "overdue" in statuses else "pending" if "pending" in statuses else "not_started"
        deadline = _task_window(task, node, project)[1] if task else _parse_time((_node_timing(project, node) or {}).get("end_at"))
        can_fill = bool(task is not None and task.submitted_at is None and _reminder_task_pending(task, node, project)
            and await _task_edit_allowed(db, task, str(actor.actor_ref)))
        reminder_target = None
        has_candidate = reminder_candidates is None or (any(item.id in reminder_candidates for item in related) if anonymous
            else task is not None and task.id in reminder_candidates)
        reminder_allowed = bool(task is not None and has_candidate and not (final_locked and node is final_node)
            and await can_remind_member(project, employee_no, context, db,
                source_task_id=source_task_id, node_id=node.node_id,
                **({"target_kind": "reviewer_360"} if anonymous else {"task_id": task.id})))
        if reminder_allowed:
            reminder_target = "360°评估人" if anonymous else handler_names.get(str(task.handler_ref)) or str(task.handler_ref)
        for reference in tabs:
            if reference["node_id"] == node.node_id:
                reference["can_remind"] = reminder_allowed
        stage_views.append({
            "node_id": node.node_id, "node_type": node.node_type, "node_name": node.name,
            "key": f"management-{node.node_id}",
            "status": stage_status,
            "task_id": task.id if task is not None and not disclosure_anonymous else None,
            "task_kind": getattr(task, "task_kind", None) if task else None,
            "deadline_at": deadline, "submitted_at": task.submitted_at if task and not disclosure_anonymous else None,
            "empty": not related,
            "can_fill": can_fill and not (final_locked and node is final_node),
            "can_remind": reminder_allowed,
            "final_result_locked": bool(final_locked and node is final_node),
            "reminder_target": reminder_target,
            "anonymous": anonymous,
        })
    payload = {
        "task_id": selected_tab["task_id"], "project_id": project.id, "root_review_id": member.id,
        "management_tabs": tabs, "default_active_tab": selected_tab["key"], **opening_detail,
        "node_id": selected_node.node_id, "return_view": "drawer", "task_kind": selected_node.node_type,
        "entry_mode": "template_task", "node_name": selected_node.name, "content_page_name": _task_content_page_name(selected_node),
        "executor_role_code": selected_template.get("executor_role_code"), "phase_id": None,
        "stage_views": stage_views,
        "cycle": {
            "name": cycle_row.name if cycle_row else "",
            "start_at": cycle_row.start_at.isoformat() if cycle_row and cycle_row.start_at else None,
            "end_at": cycle_row.end_at.isoformat() if cycle_row and cycle_row.end_at else None,
        },
        "deadline_at": selected_tab["deadline_at"], "submitted_at": selected_tab["submitted_at"],
        "answer_submissions": selected_tab.get("answer_submissions", []),
        "final_result_locked": selected_tab.get("final_result_locked", False),
        "editable": False, "submit_allowed": False, "submission_count": sum(task.submitted_at is not None for task in selected_tasks),
        "version": selected_task.answer_version if selected_task else 1,
        "person": {"employee_no": employee_no, "display_name": member.display_name,
            "department": organization_leaf(member) if "department" in visible_fields else None,
            "direct_supervisor_name": supervisor_name if "direct_supervisor" in visible_fields else None,
            "visibility_role": visibility_role, "profile_fields": subject_profile_items(member, visible_fields, direct_supervisor_name=supervisor_name)},
        "form_schema": selected_tab["form_schema"], "answers": selected_tab["answers"],
        "has_draft": False, "draft_answers": {}, "prompts": [], "calibration_notice": None,
        "reference_tabs": [tab for tab in tabs if tab is not selected_tab],
    }
    await hydrate_avatar_rows(db, [payload["person"]])
    return payload


@router.get("/projects/{project_id}/members/{employee_no}/detail", dependencies=[Depends(okr_http_scope)])
async def project_member_detail(
    project_id: int,
    employee_no: str,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    root_review_id: int | None = Query(default=None, ge=1),
    view: Literal["drawer"] | None = None,
    tab: str | None = Query(default=None, max_length=128),
    include_actions: bool = True,
):
    _enable_member_read_reuse(db)
    project = await _get_project(db, project_id)
    read_context = {}
    try:
        detail = await _project_member_detail(
            project, employee_no, context, db, root_review_id, read_context=read_context,
            **({"include_actions": False} if not include_actions else {}),
            **({"view": view, "tab": tab if isinstance(tab, str) else None, "keep_configured_360": True} if view == "drawer" else {}),
        )
    except HTTPException as exc:
        if exc.status_code != 404 or exc.detail != "PROJECT_MEMBER_DETAIL_NOT_FOUND":
            raise
        scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
        if scope is not None and employee_no not in scope:
            raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND") from None
        statement = select(PerformanceProjectMember).join(
            PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceProjectMember.snapshot_id,
        ).where(PerformanceProjectMemberSnapshot.project_id == project.id, PerformanceProjectMember.employee_no == employee_no)
        statement = statement.where(PerformanceProjectMember.id == root_review_id) if isinstance(root_review_id, int) else statement.where(PerformanceProjectMember.snapshot_id == _latest_member_snapshot_statement(project.id))
        member = await db.scalar(statement)
        if member is None:
            raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND") from None
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
        role = await _member_visibility_role(context, project, member, scope, str(actor.actor_ref), db)
        visible = (await load_subject_visibility_rules(db))[role]
        supervisor_name = None
        if "direct_supervisor" in visible:
            supervisors = await _snapshot_supervisor_names(db, [member])
            supervisor_name = supervisors.get((member.snapshot_id, member.direct_supervisor_employee_no))
        detail = {
            "project_id": project.id, "root_review_id": member.id, "task_id": None,
            "management_tabs": [], "stage_views": [], "reference_tabs": [], "default_active_tab": None,
            "form_schema": [], "answers": {}, "editable": False, "submit_allowed": False,
            "person": {"employee_no": employee_no, "display_name": member.display_name,
                "department": organization_leaf(member) if "department" in visible else None,
                "direct_supervisor_name": supervisor_name if "direct_supervisor" in visible else None,
                "visibility_role": role, "profile_fields": subject_profile_items(member, visible, direct_supervisor_name=supervisor_name)},
        }
        await hydrate_avatar_rows(db, [detail["person"]])
    detail["member_actions"] = {"can_remove": False, "task_map": []}
    if project.status != PROJECT_STATUS_STARTED:
        return detail
    latest_snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id))) if read_context else None
    member = read_context.get("member")
    if member is None:
        member = await db.scalar(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == _latest_member_snapshot_statement(project.id),
            PerformanceProjectMember.employee_no == employee_no,
        ))
    if (member is None or member.id != detail["root_review_id"]
            or read_context and member.snapshot_id != latest_snapshot_id):
        for item in detail["management_tabs"]:
            item.pop("management_reference_source", None)
        return detail
    if not include_actions:
        detail.pop("member_actions")
        detail["member_actions_deferred"] = True
    else:
        detail["member_actions"] = await _project_member_actions(project, member, context, db, read_context)
    return detail


@router.get("/projects/{project_id}/members/{employee_no}/actions")
async def project_member_actions(project_id: int, employee_no: str, root_review_id: Annotated[int, Query(ge=1)],
                                 context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    _enable_member_read_reuse(db)
    project = await _get_project(db, project_id)
    scope = await _project_data_scope(context, project, db, "performance.frontend.data-view")
    if scope is not None and employee_no not in scope:
        raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND")
    member = await db.scalar(select(PerformanceProjectMember).where(
        PerformanceProjectMember.snapshot_id == _latest_member_snapshot_statement(project.id),
        PerformanceProjectMember.employee_no == employee_no, PerformanceProjectMember.id == root_review_id,
    ))
    if member is None:
        raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND")
    if project.status != PROJECT_STATUS_STARTED:
        return {"can_remove": False, "task_map": []}
    return await _project_member_actions(project, member, context, db, {})


async def _member_action_grants(project, tasks, db):
    grants = (await db.execute(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.task_id.in_([task.id for task in tasks]),
        PerformanceNodeTaskAuthorization.project_id == project.id,
        PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
        PerformanceNodeTaskAuthorization.status == "ACTIVE",
    ))).scalars().all() if tasks else []
    by_task = {}
    for grant in grants:
        by_task.setdefault(grant.task_id, []).append(grant)
    return by_task


async def _project_member_actions(project, member, context, db, read_context):
    employee_no = member.employee_no
    actions = {"can_remove": False, "task_map": []}
    try:
        remove_scope = await _project_data_scope(context, project, db, "performance.frontend.manage-evaluatees")
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
    else:
        actions["can_remove"] = remove_scope is None or employee_no in remove_scope
    delegation_scope = await _task_management_scope_or_empty(context, project, db, TASK_EVALUATION_AUTHORIZATION_KEY)
    if delegation_scope is not None and employee_no not in delegation_scope:
        return actions
    stages = await _delegatable_stages(db, project, read_context["nodes"]) if read_context else await _delegatable_stages(db, project)
    if stages:
        tasks = read_context["tasks"] if read_context else list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.member_snapshot_id == member.snapshot_id,
            PerformanceNodeTask.target_employee_no == employee_no, PerformanceNodeTask.revoked_at.is_(None),
        ).order_by(PerformanceNodeTask.id))).scalars().all())
        actor = read_context["actor"] if read_context else await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
        active = read_context["active_by_task"] if read_context else await _member_action_grants(project, tasks, db)
        options = await _member_task_options(member, tasks, stages, active, delegation_scope, project, context, str(actor.actor_ref), db, management_only=True)
        actions["task_map"] = [option.model_dump() for option in options if option.can_authorize]
    return actions


class MemberRemindPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str = Field(min_length=1, max_length=128)
    task_id: int = Field(ge=1)
    source_task_id: int | None = Field(default=None, ge=1)
    skip_recently_reminded: bool = True


async def _member_manager_task_for_actor(
    db: AsyncSession,
    project_id: int,
    employee_no: str,
    actor_ref: str,
    member_snapshot_id: int | None = None,
) -> PerformanceNodeTask | None:
    statement = select(PerformanceNodeTask, PerformanceProjectNodeSnapshot).join(
        PerformanceProjectNodeSnapshot,
        PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
    ).where(
        PerformanceNodeTask.project_id == project_id,
        PerformanceNodeTask.target_employee_no == employee_no,
        PerformanceNodeTask.task_kind == "evaluation",
        PerformanceNodeTask.revoked_at.is_(None),
    )
    if member_snapshot_id is not None:
        statement = statement.where(PerformanceNodeTask.member_snapshot_id == member_snapshot_id)
    rows = (await db.execute(statement)).all()
    for task, node in rows:
        role_code = node_role_code({
            "node_type": node.node_type,
            **((node.config or {}).get("template") or {}),
        })
        if role_code in MANAGER_ROLE_CODES and await _task_handler_allowed(db, task, actor_ref):
            return task
    return None


@router.get("/projects/{project_id}/members/{employee_no}/reminder-preview")
async def project_member_reminder_preview(
    project_id: int,
    employee_no: str,
    node_id: str = Query(min_length=1, max_length=128),
    task_id: int = Query(ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    source_task_id: int | None = Query(default=None, ge=1),
):
    from app.performance.member_reminders import _member_tasks

    project = await _get_project(db, project_id)
    actor, _snapshot, _member, _manager_task, people, candidates = await _member_tasks(
        project, employee_no, context, db,
        source_task_id if isinstance(source_task_id, int) else None, node_id, task_id,
    )
    target = next(((task, node, receivers, handlers) for task, node, receivers, handlers in candidates if receivers), None)
    if target is None:
        raise HTTPException(404, "REMINDER_TARGET_NOT_FOUND")
    task, node, receivers, _handlers = target
    reminder_target = "360°评估人" if node_role_code({
        "node_type": node.node_type, **((node.config or {}).get("template") or {}),
    }) == ROLE_REVIEWER_360 else "、".join(people.get(handler).display_name if people.get(handler) else handler for handler in receivers)
    message = await _performance_task_reminder_message(task, project, node, context, db)
    return {**message, "reminder_target": reminder_target}


@router.post("/projects/{project_id}/members/{employee_no}/remind")
async def project_member_remind(
    project_id: int,
    employee_no: str,
    payload: MemberRemindPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.member_reminders import MemberReminderBatchPayload, _member_tasks, project_member_remind_batch

    project = await _get_project(db, project_id)
    source_task_id = getattr(payload, "source_task_id", None)
    *_scope, candidates = await _member_tasks(
        project, employee_no, context, db, source_task_id, payload.node_id, payload.task_id,
    )
    if not any(receivers for _task, _node, receivers, _handlers in candidates):
        raise HTTPException(422, "TASK_NOT_REMINDABLE")
    return await project_member_remind_batch(project_id, employee_no, MemberReminderBatchPayload(
        node_id=payload.node_id, task_ids=[payload.task_id], source_task_id=source_task_id,
        skip_recently_reminded=getattr(payload, "skip_recently_reminded", True),
    ), context, db)


def _project_scope_refs(context: PerformanceAccessContext) -> set[str]:
    return {
        grant.scope_ref
        for grant in context.role_grants
        if grant.scope_type == "PROJECT" and grant.scope_ref
    }


def _is_cycle_manager(context: PerformanceAccessContext) -> bool:
    return not context.management_role and "performance.cycles.manage" in context.permission_codes


def _can_manage_project(context: PerformanceAccessContext, project: PerformanceProject) -> bool:
    return not is_history(project) and not context.management_role and (_is_cycle_manager(context) or (
        "performance.projects.manage" in context.permission_codes
        and project.project_ref in _project_scope_refs(context)
    ))


async def _can_manage_project_like_overview(context: PerformanceAccessContext, project: PerformanceProject, db: AsyncSession) -> bool:
    """与周期概览 overview 口径一致的「可管理该项目」判定。

    overview 通过 resolve_frontend_access 已将项目管理员 / 范围内 HRBP 计入 manage_projects；
    添加被评估人三个接口复用该口径，避免「按钮可见却搜索 403」。
    """
    if is_history(project):
        return False
    if context.management_role:
        from app.performance.management_scope import MANAGEMENT_FEATURES
        for key in MANAGEMENT_FEATURES:
            try:
                await _project_data_scope(context, project, db, key)
                return True
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
        return False
    if _can_manage_project(context, project):
        return True
    access = await resolve_frontend_access(db, context)
    return any(item.id == project.id for item, _cycle in access.manage_projects)


def _enable_member_read_reuse(db):
    info = getattr(db, "info", None)
    if isinstance(info, dict):
        info.setdefault("performance_member_read_scopes", {})
        info.setdefault("performance_member_read_columns", {})


async def _project_data_scope(context: PerformanceAccessContext, project: PerformanceProject, db: AsyncSession, function_key: str) -> set[str] | None:
    info = getattr(db, "info", None)
    cache = info.get("performance_member_read_scopes") if isinstance(info, dict) else None
    key = (context, project.id, project.cycle_ref, function_key)
    if isinstance(cache, dict) and key in cache:
        value = cache[key]
        return None if value is None else set(value)
    scope = await _resolve_project_data_scope(context, project, db, function_key)
    excluded = await excluded_employee_nos(db, context, project.cycle_ref)
    if scope is None:
        async def all_members():
            snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
            if snapshot_id is None:
                return set()
            return set((await db.execute(select(PerformanceProjectMember.employee_no).where(
                PerformanceProjectMember.snapshot_id == snapshot_id,
                PerformanceProjectMember.employee_no.not_in(excluded),
            ))).scalars().all())
        from app.performance.subject_visibility_service import read_subject_reference
        scope = await read_subject_reference(db, ("management_members", project.id, excluded), all_members)
    scope = scope.difference(excluded)
    if isinstance(cache, dict):
        cache[key] = frozenset(scope)
    return scope


async def _limited_project_role(context, project, db, scope):
    if context.management_role:
        return context.management_role == "hrbp"
    if scope is None or _is_cycle_manager(context):
        return False
    if not any(grant.code.startswith("custom.") for grant in context.role_grants):
        if "PROJECT_ADMIN" not in (project.settings or {}).get("data_managers", []):
            return True
    from app.performance.subject_visibility_service import read_subject_reference
    return await read_subject_reference(db, ("limited_role", context, project.id), lambda: _limited_data_view(context, project, db))


async def _limited_data_view(context, project, db):
    return await _resolve_project_data_scope(context, project, db, "performance.frontend.data-view") is not None


async def _resolve_project_data_scope(context: PerformanceAccessContext, project: PerformanceProject, db: AsyncSession, function_key: str) -> set[str] | None:
    if is_history(project):
        if function_key != "performance.frontend.data-view":
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
        if not context.management_role:
            scope = (await resolve_frontend_access(db, context)).management_scopes.get(project.id)
            if not scope:
                raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
            return set(scope)
    if context.management_role:
        from app.performance.management_scope import named_project_scope
        return await named_project_scope(context, project, db, function_key)
    if _is_cycle_manager(context):
        return None
    custom_codes = {grant.code for grant in context.role_grants if grant.code.startswith("custom.")}
    if custom_codes:
        grants = await _opening_role_grants(db, context)
        org_paths = []
        for role, assignment in grants:
            if role.code not in custom_codes or function_key not in (role.function_permission_keys or []):
                continue
            if assignment.scope_type == "GLOBAL" or (assignment.scope_type == "PROJECT" and assignment.scope_ref == project.project_ref):
                return None
            if assignment.scope_type == "ORG":
                org_paths.append(assignment.scope_ref)
        if org_paths:
            members = list((await db.execute(select(PerformanceProjectMember).where(
                PerformanceProjectMember.snapshot_id == _latest_member_snapshot_statement(project.id),
            ))).scalars().all())
            return {member.employee_no for member in members if _organization_in_scope(member.organization_ref, org_paths)}
    selected = (project.settings or {}).get("data_managers", ["HRBP"])
    roles = list((await db.execute(select(PerformanceRole).where(
        PerformanceRole.code.in_(("performance.project_admin", "performance.hrbp")),
        PerformanceRole.role_type == "MANAGEMENT",
        PerformanceRole.is_active.is_(True),
    ))).scalars().all())
    enabled = {role.code for role in roles if function_key in (role.function_permission_keys or [])}
    if "PROJECT_ADMIN" in selected and "performance.project_admin" in enabled:
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
        if actor.actor_type == "EMPLOYEE" and await confirmed_project_administrator(db, project, actor.actor_ref, cycle_identity_verified=not context.effective_employee_no):
            return None
    if "HRBP" in selected and "performance.hrbp" in enabled:
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
        if actor.actor_type == "EMPLOYEE":
            permissions = await _person_hrbp_permissions(db, actor.actor_ref, project.cycle_ref)
            if permissions:
                snapshot_id = _latest_member_snapshot_statement(project.id)
                members = (await db.execute(select(PerformanceProjectMember).where(
                    PerformanceProjectMember.snapshot_id == snapshot_id,
                ))).scalars().all()
                global_invisible = await _global_hrbp_invisible_people(
                    db, scopes=[scope for permission in permissions for scope in (permission.scope or [])],
                )
                visible = {member.employee_no for member in members if any(
                    _organization_in_scope(member.organization_ref, permission.scope or [])
                    and member.employee_no not in (permission.invisible_people or [])
                    and member.employee_no not in global_invisible
                    for permission in permissions
                )}
                if visible:
                    return visible
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="PROJECT_DATA_FORBIDDEN")


def _workflow_node_names(workflow) -> dict[str, str]:
    return {
        str(node.get("node_id")): str(node.get("name"))
        for node in ((workflow.nodes if workflow else []) or [])
        if node.get("node_id") and node.get("name")
    }


async def _template_node_names(db: AsyncSession, project: PerformanceProject) -> dict[str, str]:
    """Return the current template names keyed by node id.

    Project snapshots remain the source for task identity and timing, while the
    template is the source of truth for the editable display name.
    """
    template_id = (project.settings or {}).get("template_id")
    if not template_id:
        return {}
    workflow = await db.get(PerformanceTemplateWorkflow, int(template_id))
    return _workflow_node_names(workflow)


async def _get_cycle(db: AsyncSession, cycle_id: int) -> PerformanceCycle:
    cycle = await PerformanceCycleService(db).get_cycle(cycle_id)
    return cycle


async def _get_project(db: AsyncSession, project_id: int) -> PerformanceProject:
    project = await db.get(PerformanceProject, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="绩效项目不存在")
    return project


async def _assert_cycle_project_view(
    db: AsyncSession,
    cycle: PerformanceCycle,
    context: PerformanceAccessContext,
) -> None:
    if _is_cycle_manager(context):
        return
    if "performance.projects.manage" not in context.permission_codes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看项目列表")
    refs = _project_scope_refs(context)
    if not refs:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前项目管理范围不匹配")
    exists = await db.scalar(
        select(PerformanceProject.id).where(
            PerformanceProject.cycle_ref == cycle.cycle_ref,
            PerformanceProject.project_ref.in_(refs),
        ).limit(1)
    )
    if exists is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="当前项目管理范围不匹配")


def _can_configure_own_audience(context, project):
    return (
        (project is None or project.status == PROJECT_STATUS_DRAFT)
        and not context.switch_session_id and not context.operator_user_id
        and not context.management_role
        and any(grant.code == PERFORMANCE_ADMIN_ROLE_CODE and grant.scope_type == grant.scope_ref == SCOPE_TYPE_GLOBAL
                for grant in context.role_grants)
    )


async def _visible_project_response(project, context, db, task_people=None, *, settings_view=False):
    data = PerformanceProjectService.serialize(project)
    excluded = await excluded_employee_nos(db, context, project.cycle_ref)
    allow_self = settings_view and _can_configure_own_audience(context, project)
    if task_people is None and data["evaluated_count"] and project.status in {"DRAFT", "STARTING"}:
        cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
        _, task_people, _ = await PerformanceProjectService(db).preview_people(cycle, project.settings or {}, project_id=project.id)
    if task_people is not None:
        data["evaluated_count"] = len(task_people) if allow_self else sum(person.employee_no not in excluded for person in task_people)
    elif data["evaluated_count"]:
        numbers = await db.scalar(select(PerformanceProjectMemberSnapshot.source_filter["task_generation_employee_nos"]).where(
            PerformanceProjectMemberSnapshot.id == _latest_member_snapshot_statement(project.id)))
        data["evaluated_count"] = len(set(numbers or ()) - excluded)
    data["can_manage_access"] = _is_cycle_manager(context)
    return ProjectResponse(**visible_project_settings(data, excluded, allow_self_in_audience=allow_self))


@router.get("/cycles/{cycle_id}/projects", response_model=ProjectPage)
async def list_projects(
    cycle_id: int,
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _get_cycle(db, cycle_id)
    await _assert_cycle_project_view(db, cycle, context)
    refs = None if _is_cycle_manager(context) else _project_scope_refs(context)
    projects, total = await PerformanceProjectService(db).list_projects(
        cycle.cycle_ref, keyword, project_refs=refs, page=page, page_size=page_size
    )
    return ProjectPage(
        items=[await _visible_project_response(project, context, db) for project in projects],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/cycles/{cycle_id}/project-templates")
async def project_templates(
    cycle_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _get_cycle(db, cycle_id)
    await _assert_cycle_project_view(db, cycle, context)
    ids = PerformanceCycleService.template_ids(cycle)
    if not ids:
        return []
    rows = (await db.execute(select(PerformanceTemplate).where(PerformanceTemplate.id.in_(ids), PerformanceTemplate.template_kind == "performance"))).scalars().all()
    by_id = {row.id: row for row in rows}
    return [{"template_id": template_id, "name": by_id[template_id].name, "description": by_id[template_id].description,
             "status": by_id[template_id].status} for template_id in ids if template_id in by_id]


@router.get("/cycles/{cycle_id}/project-templates/{template_id}/workflow")
async def project_template_workflow(
    cycle_id: int,
    template_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.project_service import distribution_assessment_options
    from app.performance.template_workflow_service import PerformanceTemplateWorkflowService

    cycle = await _get_cycle(db, cycle_id)
    await _assert_cycle_project_view(db, cycle, context)
    if template_id not in PerformanceCycleService.template_ids(cycle):
        raise HTTPException(status_code=422, detail="只能选择当前绩效周期已配置的模板")
    template = await db.get(PerformanceTemplate, template_id)
    if template is None or template.template_kind != "performance":
        raise HTTPException(status_code=404, detail="绩效模板不存在")
    nodes, _, _ = await PerformanceTemplateWorkflowService(db).get_nodes(template_id)
    workflow = await db.get(PerformanceTemplateWorkflow, template_id)
    return {
        "template_id": template_id,
        "nodes": nodes,
        "distribution_assessment_options": distribution_assessment_options(nodes, list((workflow.content_library if workflow else []) or [])),
    }


def _stored_project_scope(project):
    settings = project.settings or {}
    rules = settings.get("scope_rules") or {"groups": []}
    if rules.get("groups"):
        return rules
    numbers = settings.get("scope_employee_nos")
    if numbers:
        return {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": numbers}]}]}
    if settings.get("scope_limited"):
        raise HTTPException(403, "项目限定考核范围缺失")
    return rules


@router.get("/cycles/{cycle_id}/evaluator-options")
async def evaluator_options(
    cycle_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
    keyword: Annotated[str | None, Query(max_length=128)] = None,
    project_id: int | None = None,
):
    cycle = await _get_cycle(db, cycle_id)
    options = {}
    if not _is_cycle_manager(context):
        if project_id is None:
            raise HTTPException(403, "需要指定有权管理的项目")
        project = await _get_project(db, project_id)
        if project.cycle_ref != cycle.cycle_ref or not _can_manage_project(context, project):
            raise HTTPException(403, "无权查看当前项目人员")
        options = {"scope_rules": _stored_project_scope(project),
                   "excluded": await excluded_employee_nos(db, context, cycle.cycle_ref)}
    try:
        result = await PerformanceProjectService(db).evaluator_options(cycle, keyword=keyword, **options)
        await hydrate_avatar_rows(db, result.get("people", ()), id_field="value")
        return result
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

async def _evaluator_preview_context(db, cycle_id, payload, context):
    cycle = await _get_cycle(db, cycle_id)
    project = None
    if payload.project_id is None:
        if not _is_cycle_manager(context):
            raise HTTPException(status_code=403, detail="仅周期管理员可预览新项目被评估人")
    else:
        project = await _get_project(db, payload.project_id)
        if project.cycle_ref != cycle.cycle_ref or not _can_manage_project(context, project):
            raise HTTPException(status_code=403, detail="无权预览当前项目被评估人")
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    if project is not None and (not _is_cycle_manager(context) or _can_configure_own_audience(context, project)):
        payload.scope_rules = _stored_project_scope(project)
    if _can_configure_own_audience(context, project):
        excluded = frozenset()
    return cycle, project, excluded


async def _evaluator_conflict_people(db, cycle_id, payload, context):
    cycle, project, excluded = await _evaluator_preview_context(db, cycle_id, payload, context)
    if project is not None and project.status != "DRAFT":
        raise HTTPException(status_code=409, detail={"code": "PROJECT_AUDIENCE_LOCKED", "message": "项目已启动，被评估人范围只能通过前台项目管理调整"})
    try:
        people, reports = await PerformanceProjectService(db).evaluator_conflicts(
            cycle, {"evaluator_rules": payload.evaluator_rules, "scope_rules": payload.scope_rules}, project_id=payload.project_id,
        )
        return [p for p in people if p.employee_no not in excluded], reports
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/cycles/{cycle_id}/evaluator-conflicts")
async def evaluator_conflicts(
    cycle_id: int,
    payload: EvaluatorPreviewPayload,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    people, _reports = await _evaluator_conflict_people(db, cycle_id, payload, context)
    return {"total": len(people)}


@router.post("/cycles/{cycle_id}/evaluator-conflicts/people", response_model=EvaluatorPreviewPeoplePage)
async def evaluator_conflicts_people(
    cycle_id: int,
    payload: EvaluatorPreviewPayload,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=100),
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
    employee_no: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
):
    people, report_nos = await _evaluator_conflict_people(db, cycle_id, payload, context)
    if employee_no is not None:
        people = [person for person in people if person.employee_no == employee_no]
    if keyword and keyword.strip():
        needle = keyword.strip().casefold()
        people = [person for person in people if needle in f"{person.display_name} {person.employee_no}".casefold()]
    start = (page - 1) * page_size
    items = [_preview_person(person, report_nos) for person in people[start:start + page_size]]
    await hydrate_avatar_rows(db, items)
    return EvaluatorPreviewPeoplePage(items=items, total=len(people), page=page, page_size=page_size)


@router.post("/cycles/{cycle_id}/evaluator-conflicts/exclude")
async def evaluator_conflicts_exclude(
    cycle_id: int,
    payload: EvaluatorPreviewPayload,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    people, _reports = await _evaluator_conflict_people(db, cycle_id, payload, context)
    rules = PerformanceProjectService.adjust_evaluator_rules(payload.evaluator_rules, exclude=[person.employee_no for person in people])
    return {"evaluator_rules": rules, "excluded_count": len(people), "people": [{"value": person.employee_no, "label": person.display_name} for person in people]}


@router.post("/cycles/{cycle_id}/evaluator-preview", response_model=EvaluatorPreviewResponse)
async def evaluator_preview(
    cycle_id: int,
    payload: EvaluatorPreviewPayload,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    cycle, project, excluded = await _evaluator_preview_context(db, cycle_id, payload, context)
    try:
        service = PerformanceProjectService(db)
        actual_project = project if project is not None and project.status != PROJECT_STATUS_DRAFT else None
        if actual_project is not None:
            matched, task_people, report_only = await service.project_audience(actual_project)
            rules = (actual_project.settings or {}).get("evaluator_rules") or {"groups": []}
        else:
            rules = service._validate_rules(payload.evaluator_rules)
            settings = {"evaluator_rules": rules, "scope_rules": service._validate_scope_rules(payload.scope_rules)}
            matched, task_people, report_only = await service.preview_people(cycle, settings, project_id=payload.project_id)
        def visible_count(people):
            return sum(person.employee_no not in excluded for person in people)
        group_counts = []
        for index in range(len(rules.get("groups") or [])):
            if actual_project is not None:
                group_matched, _group_tasks, _group_report_only = await service.project_audience(actual_project, group_index=index)
            else:
                group_matched, _group_tasks, _group_report_only = await service.preview_people(cycle, settings, group_index=index, project_id=payload.project_id)
            group_counts.append(visible_count(group_matched))
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return EvaluatorPreviewResponse(
        matched_count=visible_count(matched),
        task_generation_count=visible_count(task_people),
        report_count=visible_count(matched),
        report_only_count=visible_count(report_only),
        group_counts=group_counts,
    )


def _preview_person(person, report_only_numbers: set[str]) -> EvaluatorPreviewPerson:
    return EvaluatorPreviewPerson(
        employee_no=person.employee_no,
        display_name=person.display_name,
        direct_supervisor=person.direct_supervisor_source_value,
        company_org=person.company_org,
        department=person.department,
        department_2=person.department_2,
        department_3=person.department_3,
        job_family=person.job_family,
        job_category=person.job_category,
        standard_position=person.standard_position,
        employment_status=person.employment_status,
        live_employment_status=getattr(person, "live_employment_status", None) if getattr(person, "live_employment_status", None) is not None else person.employment_status,
        status="report_only" if person.employee_no in report_only_numbers else "task",
        report_only=person.employee_no in report_only_numbers,
    )


@router.post("/cycles/{cycle_id}/evaluator-preview/people", response_model=EvaluatorPreviewPeoplePage)
async def evaluator_preview_people(
    cycle_id: int,
    payload: EvaluatorPreviewPayload,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=100),
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
    employee_no: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
):
    cycle, project, excluded = await _evaluator_preview_context(db, cycle_id, payload, context)
    try:
        service = PerformanceProjectService(db)
        if project is not None and project.status != PROJECT_STATUS_DRAFT:
            matched, task_people, report_only = await service.project_audience(project, group_index=payload.group_index)
        else:
            rules = service._validate_rules(payload.evaluator_rules)
            scope_rules = service._validate_scope_rules(payload.scope_rules)
            matched, task_people, report_only = await service.preview_people(
                cycle,
                {"evaluator_rules": rules, "scope_rules": scope_rules},
                group_index=payload.group_index,
                project_id=payload.project_id,
            )
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    selected = matched if payload.list_kind == "matched" else task_people if payload.list_kind == "task" else report_only
    selected = [p for p in selected if p.employee_no not in excluded]
    if employee_no is not None:
        selected = [person for person in selected if person.employee_no == employee_no]
    if keyword and keyword.strip():
        needle = keyword.strip().casefold()
        selected = [person for person in selected if needle in f"{person.display_name} {person.employee_no}".casefold()]
    report_only_numbers = {person.employee_no for person in report_only}
    items = [_preview_person(person, report_only_numbers) for person in selected]
    start = (page - 1) * page_size
    page_items = items[start:start + page_size]
    await hydrate_avatar_rows(db, page_items)
    return EvaluatorPreviewPeoplePage(items=page_items, total=len(items), page=page, page_size=page_size)


async def _project_actor(db, context):
    if context.subject_type == "EMPLOYEE" or context.feishu_employee_session:
        actor = await resolve_trusted_performance_actor(db, context, require_employee_identity=True)
        return {"actor_type": actor.actor_type, "actor_id": actor.actor_ref}
    return {"actor_type": context.subject_type, "actor_id": context.subject_id}


@router.post("/cycles/{cycle_id}/projects", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    cycle_id: int,
    payload: ProjectPayload,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    if not _is_cycle_manager(context):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅周期管理员可创建项目")
    cycle = await _get_cycle(db, cycle_id)
    data = payload.model_dump(exclude_unset=True)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    if data != visible_project_settings(data, excluded, allow_self_in_audience=_can_configure_own_audience(context, None)):
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    try:
        service = PerformanceProjectService(db)
        _, _, _, settings = service._validate_payload(data)
        _matched, task_people, _report_only = await service.preview_people(cycle, settings)
        data["evaluated_count"] = len(task_people)
        project = await service.create_project(
            cycle.cycle_ref, data, **await _project_actor(db, context)
        )
    except ProjectValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    queue_okr_people(no for person in task_people for no in (person.employee_no, getattr(person, 'direct_supervisor_employee_no', None)))
    return await _visible_project_response(project, context, db, task_people, settings_view=True)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权查看当前项目")
    return await _visible_project_response(project, context, db, settings_view=True)

@router.patch("/projects/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: int,
    payload: ProjectPatchPayload,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
    data = payload.model_dump(exclude_unset=True)
    excluded = await excluded_employee_nos(db, context, project.cycle_ref)
    stored = PerformanceProjectService.serialize(project)
    allow_self = _can_configure_own_audience(context, project)
    projected = visible_project_settings(stored, excluded, allow_self_in_audience=allow_self)
    if not _is_cycle_manager(context):
        for key in ("data_managers", "administrators", "administrator_employee_nos", "unresolved_administrators",
                    "scope_limited", "scope_employee_nos", "scope_rules"):
            if key in data and data.pop(key) != projected[key]:
                raise HTTPException(403, "仅周期管理员可修改项目授权和限定考核范围")
    safe_input = visible_project_settings(data, excluded, allow_self_in_audience=allow_self)
    for key in ("scope_employee_nos", "scope_rules", "evaluator_rules", "flow_settings"):
        if key not in data:
            continue
        if data[key] != safe_input[key]:
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
        if key == "flow_settings" and stored[key] != projected[key]:
            nodes = (data[key] or {}).get("node_settings") or {}
            for node_id, node in stored[key]["node_settings"].items():
                visible = projected[key]["node_settings"][node_id].get("calibration")
                if node.get("calibration") == visible:
                    continue
                if not isinstance(nodes.get(node_id), dict) or nodes[node_id].get("calibration") != visible:
                    raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
                nodes[node_id]["calibration"] = node["calibration"]
        elif stored[key] != projected[key]:
            if data[key] != projected[key]:
                raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
            data[key] = stored[key]
    try:
        PerformanceProjectService.validate_audience_change(project, data)
        task_people = []
        if data.get("evaluator_rules") is not None:
            data["evaluator_rules"] = PerformanceProjectService._validate_rules(data.get("evaluator_rules"))
        if project.status == "DRAFT" and (data.get("evaluator_rules") is not None or data.get("scope_rules") is not None):
            preview_settings = {**(project.settings or {}), **data}
            _matched, task_people, _report_only = await PerformanceProjectService(db).preview_people(cycle, preview_settings, project_id=project.id)
            data["evaluated_count"] = len(task_people)
        project = await PerformanceProjectService(db).update_project(
            project, data, **await _project_actor(db, context),
            actor_name=context.display_name,
        )
    except CalibrationConflict as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)}) from exc
    except ProjectValidationError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    queue_okr_people(no for person in task_people for no in (person.employee_no, getattr(person, 'direct_supervisor_employee_no', None)))
    return await _visible_project_response(project, context, db, settings_view=True)


@router.get("/projects/{project_id}/review-360/default-invite-template", response_class=Response)
async def download_default_invite_template(
    project_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=403, detail="无权管理当前项目")
    if project.status != PROJECT_STATUS_DRAFT:
        raise HTTPException(status_code=409, detail="仅草稿项目可下载 360° 默认邀请模板")
    return Response(
        content=await run_in_threadpool(build_default_invite_template),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="360-default-invite-template.xlsx"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/projects/{project_id}/review-360/default-invite-import")
async def preview_default_invite_import(
    project_id: int,
    response: Response,
    file: UploadFile = File(...),
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=403, detail="无权管理当前项目")
    if project.status != PROJECT_STATUS_DRAFT:
        raise HTTPException(status_code=409, detail="仅草稿项目可预览 360° 默认邀请导入")
    if file.size is not None and file.size > DEFAULT_INVITE_MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Excel 文件不能超过 50 MB")
    content = await file.read(DEFAULT_INVITE_MAX_UPLOAD_BYTES + 1)
    if len(content) > DEFAULT_INVITE_MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Excel 文件不能超过 50 MB")
    try:
        rows = await run_in_threadpool(parse_default_invite_file, content, file.filename or "")
        cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
        if cycle is None:
            raise HTTPException(status_code=404, detail="周期不存在")
        _, people = await PerformanceProjectService(db)._cycle_snapshot_people(cycle)
    except (DefaultInviteImportError, ProjectValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    employee_nos = {person.employee_no for person in people}
    for number, pair in rows:
        if pair["target_employee_no"] not in employee_nos:
            raise HTTPException(status_code=422, detail=f"第 {number} 行：被评估人工号不在周期人员快照中")
        if pair["reviewer_employee_no"] not in employee_nos:
            raise HTTPException(status_code=422, detail=f"第 {number} 行：360°评估人工号不在周期人员快照中")
    response.headers["Cache-Control"] = "no-store"
    return {"items": [pair for _, pair in rows]}


@router.post("/projects/{project_id}/calibration-rule-preview")
async def calibration_rule_preview(project_id: int, payload: CalibrationRulePreviewPayload, context: PerformanceAccessContext = Depends(project_settings_context), db: AsyncSession = Depends(get_session)):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=403, detail="无权查看当前项目校准范围")
    try:
        result = await PerformanceProjectService(db).calibration_rule_preview(project, payload.project.model_dump(exclude_unset=True), payload.rule, excluded=await excluded_employee_nos(db, context, project.cycle_ref))
        await hydrate_avatar_rows(db, result.get("people", ()))
        return result
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/projects/{project_id}/calibration-preview")
async def calibration_preview(project_id: int, payload: ProjectPayload, context: PerformanceAccessContext = Depends(project_settings_context), db: AsyncSession = Depends(get_session)):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=403, detail="无权查看当前项目校准范围")
    try:
        return await PerformanceProjectService(db).calibration_preview(project, payload.model_dump(exclude_unset=True), excluded=await excluded_employee_nos(db, context, project.cycle_ref))
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/projects/{project_id}/calibration-details")
async def calibration_details(project_id: int, payload: ProjectPayload, context: PerformanceAccessContext = Depends(project_settings_context), db: AsyncSession = Depends(get_session)):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=403, detail="无权查看当前项目校准范围")
    try:
        result = await PerformanceProjectService(db).calibration_details(project, payload.model_dump(exclude_unset=True), excluded=await excluded_employee_nos(db, context, project.cycle_ref))
        people_lists = {id(node["people"]): node["people"] for node in result.values() if "people" in node}
        await hydrate_avatar_rows(db, (person for rows in people_lists.values() for person in rows))
        return result
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/projects/{project_id}/workflow-nodes/backfill")
async def backfill_project_workflow_nodes(
    project_id: int,
    payload: ProjectWorkflowNodesBackfillPayload,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    try:
        node_ids = await PerformanceProjectService(db).backfill_workflow_nodes(
            project, payload.node_times, **await _project_actor(db, context)
        )
    except ProjectValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"project_id": project_id, "created_node_ids": node_ids}


@router.post("/projects/{project_id}/start", response_model=ProjectResponse)
async def start_project(
    project_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    await excluded_employee_nos(db, context, project.cycle_ref)
    try:
        project, job_id = await PerformanceProjectService(db).request_start(
            project, **await _project_actor(db, context)
        )
    except ProjectValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    response = await _visible_project_response(project, context, db)
    if job_id is not None:
        from app.scheduler.engine import get_engine
        import logging
        try:
            get_engine().trigger_job_soon(job_id, require_running=True)
        except Exception:
            logging.getLogger(__name__).exception("Project startup persisted; immediate scheduling unavailable: job=%s", job_id)
    return response




_REVIEW_CATEGORY_LABELS = {
    "mine": "我的绩效",
    "others": "给他人的评估",
    "team": "我团队的绩效",
    "other": "其他事项",
}

_PROJECT_MANAGEMENT_CATEGORY = {"key": "admin", "label": "项目管理员"}

_COMPLETION_NODE_DEFINITIONS = (
    ("work-summary", "填写工作总结"),
    ("self-review", "自评"),
    ("review-360", "360°反馈（自愿评估）"),
    ("manager-review", "上级评估"),
    ("calibration", "绩效校准"),
    ("communicate", "绩效沟通并开通结果"),
    ("view-result", "查看绩效结果"),
    ("result-reconsideration", "结果复议处理"),
)

# 催办页不展示「授权他人处理 / 转交他人处理」的环节：被评估人本人（工作总结、
# 执行人为被评估人的评估环节）、360°评估人、绩效校准。
_REMINDER_DELEGATION_HIDDEN_NODE_KEYS = frozenset({"work-summary", "self-review", "review-360", "calibration"})


def _completion_node_key(node: PerformanceProjectNodeSnapshot, template: dict | None = None) -> str | None:
    template = template if template is not None else ((node.config or {}).get("template") or {})
    if node.node_type == "work_summary":
        return "work-summary"
    if node.node_type in {"reviewer_360_invite", "reviewer_360_confirm"}:
        return "review-360"
    if node.node_type == "evaluation":
        role_code = node_role_code(template)
        if role_code == ROLE_REVIEWEE:
            return "self-review"
        if role_code == ROLE_REVIEWER_360:
            return "review-360"
        if role_code in MANAGER_ROLE_CODES:
            return "manager-review"
    return {
        "calibration": "calibration",
        "result_communication": "communicate",
        "result_view": "view-result",
        "result_reconsideration": "result-reconsideration",
    }.get(node.node_type)


async def _delegatable_stages(db: AsyncSession, project: PerformanceProject, nodes=None) -> dict[int, dict]:
    """Map node snapshot id to the stages a project administrator may delegate.

    The executor role (直属上级 / HRBP) is resolved per reviewee from the task
    handler at assembly time, matching the executor grouping in the collection
    blueprint; only the stages handled for a reviewee appear in their group.
    """
    result: dict[int, dict] = {}
    if nodes is None:
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
        ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    for node in nodes:
        key = _completion_node_key(node, await _completion_node_template(db, project, node))
        if key == "manager-review" or node.node_type == "evaluation" and key is None and (node.config or {}).get("template", {}).get("executor_config") is not None:
            result[node.id] = {"key": "manager-review", "label": "上级评估", "node": node}
        elif key == "communicate":
            result[node.id] = {"key": key, "label": "绩效沟通并开通结果", "node": node}
        elif key == "result-reconsideration":
            result[node.id] = {"key": key, "label": "结果复议处理", "node": node}
    return result


async def _completion_node_template(db: AsyncSession, project: PerformanceProject, node: PerformanceProjectNodeSnapshot) -> dict:
    return (node.config or {}).get("template") or {}


def _safe_node_time(value: object) -> datetime | None:
    if not value:
        return None
    try:
        parsed = _parse_time(value)
    except (TypeError, ValueError, ProjectValidationError):
        return None
    return parsed


def _completion_node_status(starts: list[datetime], deadlines: list[datetime], completed: int, total: int, now: datetime) -> str:
    if starts and all(start > now for start in starts):
        return "not_started"
    if total > 0 and completed >= total:
        return "completed"
    if deadlines and all(deadline < now for deadline in deadlines):
        return "overdue"
    return "active"


async def _calibration_progress_grants(db, snapshot_ids):
    grants = (await db.execute(select(PerformanceNodeTaskAuthorization).join(
        PerformanceNodeTask, PerformanceNodeTask.id == PerformanceNodeTaskAuthorization.task_id,
    ).where(PerformanceNodeTask.member_snapshot_id.in_(snapshot_ids), PerformanceNodeTask.task_kind == "calibration",
        PerformanceNodeTask.revoked_at.is_(None), PerformanceNodeTaskAuthorization.status == "ACTIVE"))).scalars().all()
    by_task = {}
    for grant in grants:
        by_task.setdefault(grant.task_id, []).append(grant)
    return by_task


def _completion_task_counts(tasks):
    tasks = [task for task in tasks if getattr(task, "revoked_at", None) is None]
    return sum(_task_completed(task) for task in tasks), len(tasks)


async def _project_completion_nodes(projects: list[PerformanceProject], db: AsyncSession, now: datetime | None = None, scopes: dict[int, set[str] | None] | None = None) -> list[dict]:
    current = now or datetime.now(UTC)
    states = {
        key: {
            "configured": 0, "starts": [], "deadlines": [], "completed": 0, "total": 0,
            "available_pending": 0, "title": title, "node_type": None,
            "openable_count": 0, "reconsidered_count": 0, "reconsideration_deadlines": [],
        }
        for key, title in _COMPLETION_NODE_DEFINITIONS
    }
    completion_data = {}
    if len(projects) > 1:
        project_ids = [project.id for project in projects]
        snapshot_rows = (await db.execute(select(
            PerformanceProjectMemberSnapshot.project_id, func.max(PerformanceProjectMemberSnapshot.id),
        ).where(PerformanceProjectMemberSnapshot.project_id.in_(project_ids)).group_by(PerformanceProjectMemberSnapshot.project_id))).all()
        snapshot_ids = dict(snapshot_rows)
        members = list((await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id.in_(list(snapshot_ids.values())),
        ))).scalars().all())
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id.in_(project_ids),
        ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
        tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id.in_(project_ids),
            PerformanceNodeTask.member_snapshot_id.in_(list(snapshot_ids.values())),
            PerformanceNodeTask.revoked_at.is_(None),
        ))).scalars().all())
        openings = (await db.execute(select(PerformanceResultOpening.project_id, PerformanceResultOpening.employee_no).where(
            PerformanceResultOpening.project_id.in_(project_ids),
        ))).all()
        appeals = list((await db.execute(select(PerformanceResultReconsideration).where(
            PerformanceResultReconsideration.project_id.in_(project_ids),
            PerformanceResultReconsideration.member_snapshot_id.in_(list(snapshot_ids.values())),
            PerformanceResultReconsideration.withdrawn_at.is_(None),
        ))).scalars().all()) if any(node.node_type in {"result_view", "result_reconsideration"} for node in nodes) else []
        calibration_grants = await _calibration_progress_grants(db, list(snapshot_ids.values())) if any(node.node_type == "calibration" for node in nodes) else {}
        completion_data = {project_id: (snapshot_id, [], [], [], set(), []) for project_id, snapshot_id in snapshot_ids.items()}
        project_by_snapshot = {snapshot_id: project_id for project_id, snapshot_id in snapshot_ids.items()}
        for member in members:
            completion_data[project_by_snapshot[member.snapshot_id]][1].append(member)
        for node in nodes:
            if node.project_id in completion_data:
                completion_data[node.project_id][2].append(node)
        for task in tasks:
            if task.project_id in completion_data and task.member_snapshot_id == snapshot_ids[task.project_id]:
                completion_data[task.project_id][3].append(task)
        for project_id, employee_no in openings:
            if project_id in completion_data:
                completion_data[project_id][4].add(employee_no)
        for appeal in appeals:
            if appeal.project_id in completion_data and appeal.member_snapshot_id == snapshot_ids[appeal.project_id]:
                completion_data[appeal.project_id][5].append(appeal)
    for project in projects:
        if len(projects) > 1:
            if project.id not in completion_data:
                continue
            snapshot_id, members, nodes, tasks, opened_people, appeals = completion_data[project.id]
        else:
            snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
            if snapshot_id is None:
                continue
            members = list((await db.execute(select(PerformanceProjectMember).where(
                PerformanceProjectMember.snapshot_id == snapshot_id,
            ))).scalars().all())
            nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
                PerformanceProjectNodeSnapshot.project_id == project.id,
            ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
            tasks = list((await db.execute(select(PerformanceNodeTask).where(
                PerformanceNodeTask.project_id == project.id,
                PerformanceNodeTask.member_snapshot_id == snapshot_id,
                PerformanceNodeTask.revoked_at.is_(None),
            ))).scalars().all())
            calibration_grants = await _calibration_progress_grants(db, [snapshot_id]) if any(node.node_type == "calibration" for node in nodes) else {}
            opened_people = set((await db.execute(select(PerformanceResultOpening.employee_no).where(
                PerformanceResultOpening.project_id == project.id,
            ))).scalars().all())
            appeals = list((await db.execute(select(PerformanceResultReconsideration).where(
                PerformanceResultReconsideration.project_id == project.id,
                PerformanceResultReconsideration.member_snapshot_id == snapshot_id,
                PerformanceResultReconsideration.withdrawn_at.is_(None),
            ))).scalars().all()) if any(node.node_type in {"result_view", "result_reconsideration"} for node in nodes) else []
        scope = scopes.get(project.id) if scopes is not None else None
        if scope is not None:
            members = [member for member in members if member.employee_no in scope]
            tasks = [task for task in tasks if task.target_employee_no in scope]
            opened_people.intersection_update(scope)
        member_nos = {member.employee_no for member in members}
        appeals = [appeal for appeal in appeals if appeal.employee_no in member_nos and appeal.withdrawn_at is None]
        appeal_keys = {(appeal.node_snapshot_id, appeal.employee_no) for appeal in appeals}
        active_appeal_keys = {(appeal.node_snapshot_id, appeal.employee_no) for appeal in appeals if appeal.closed_at is None}
        tasks_by_node: dict[int, list[PerformanceNodeTask]] = {}
        for task in tasks:
            tasks_by_node.setdefault(task.node_snapshot_id, []).append(task)
        for node in nodes:
            template = await _completion_node_template(db, project, node)
            key = _completion_node_key(node, template)
            if key is None:
                continue
            state = states[key]
            state["configured"] += 1
            state["title"] = str(template.get("name") or getattr(node, "name", None) or state["title"])
            state["node_type"] = node.node_type
            timing = _node_timing(project, node) or {}
            start_at = _safe_node_time(timing.get("start_at"))
            deadline_at = None if node.node_type == "result_view" else _safe_node_time(timing.get("end_at") or timing.get("appeal_deadline"))
            if start_at is not None:
                state["starts"].append(start_at)
            if deadline_at is not None:
                state["deadlines"].append(deadline_at)
            node_tasks = tasks_by_node.get(node.id, [])
            if node.node_type == "result_reconsideration":
                node_tasks = [task for task in node_tasks if (node.id, task.target_employee_no) in appeal_keys]
            if node.node_type == "result_view":
                total = len(members)
                completed = sum(member.employee_no in opened_people for member in members)
                state["reconsidered_count"] += len({appeal.employee_no for appeal in appeals if appeal.employee_no in opened_people})
                from app.performance.reconsideration_service import submission_window
                reconsideration_node = next((candidate for index, candidate in enumerate(nodes)
                    if candidate.node_type == "result_reconsideration" and index > 0 and nodes[index - 1].id == node.id), None)
                if reconsideration_node is not None:
                    _, appeal_deadline, _ = submission_window(project, reconsideration_node, result_view_node=node)
                    if appeal_deadline is not None:
                        state["reconsideration_deadlines"].append(appeal_deadline)
            elif node.node_type == "calibration":
                completed, total, pending = calibration_management_progress(project, node, node_tasks, calibration_grants)
                state["available_pending"] += sum(task.id in pending and _task_is_available(task, node, project, current) for task in node_tasks)
            else:
                completed, total = _completion_task_counts(node_tasks)
                state["available_pending"] += sum(
                    1 for task in node_tasks
                    if not _task_completed(task) and task.status == "pending" and _task_is_available(task, node, project, current)
                    and (node.node_type != "result_reconsideration" or (node.id, task.target_employee_no) in active_appeal_keys)
                )
            state["total"] += total
            state["completed"] += completed

    result = []
    for key, fallback_title in _COMPLETION_NODE_DEFINITIONS:
        state = states[key]
        if not state["configured"]:
            result.append({
                "key": key, "title": fallback_title, "status": "unavailable",
                "completed_count": 0, "total_count": 0, "completion_rate": None, "deadline_at": None,
                "configured": False, "can_remind": False, "reminder_title": None, "reminder_description": None,
                "can_open_result": False, "openable_count": 0, "reconsidered_count": 0,
                "reconsideration_deadline_at": None,
            })
            continue
        completed = state["completed"]
        total = state["total"]
        status_value = _completion_node_status(state["starts"], state["deadlines"], completed, total, current)
        reminder_title = state["title"]
        can_remind = bool(
            key != "view-result"
            and status_value in {"active", "overdue"}
            and state["available_pending"] > 0
        )
        result.append({
            "key": key,
            "title": state["title"],
            "status": status_value,
            "completed_count": completed,
            "total_count": total,
            "completion_rate": round(completed * 100 / total, 2) if total else 0,
            "deadline_at": min(state["deadlines"]) if state["deadlines"] else None,
            "can_remind": can_remind,
            "reminder_title": reminder_title,
            "configured": True,
            "can_open_result": state["openable_count"] > 0,
            "openable_count": state["openable_count"],
            "reconsidered_count": state["reconsidered_count"],
            "reconsideration_deadline_at": min(state["reconsideration_deadlines"]) if state["reconsideration_deadlines"] else None,
        })
    return result


def _organization_in_scope(organization: str | None, scopes: list[str]) -> bool:
    value = str(organization or '').strip()
    return bool(value and any(value == scope or value.startswith(f'{scope}/') for scope in scopes))


async def _person_hrbp_permissions(db: AsyncSession, actor_ref: str, cycle_ref: str | None = None) -> list[PerformanceHrbpPermission]:
    statement = select(PerformanceHrbpPermission).where(
        PerformanceHrbpPermission.hrbp_employee_no == actor_ref,
    )
    if cycle_ref is not None:
        statement = statement.where(PerformanceHrbpPermission.cycle_ref == cycle_ref)
    try:
        result = await db.execute(statement)
        scalars = getattr(result, "scalars", None)
        return list(scalars().all()) if scalars is not None else []
    except (AttributeError, AssertionError):
        return []


async def _person_hrbp_invisible_people(db: AsyncSession, actor_ref: str, cycle_ref: str) -> set[str]:
    permissions = await _person_hrbp_permissions(db, actor_ref, cycle_ref)
    per_hrbp = {
        employee_no
        for permission in permissions
        for employee_no in (permission.invisible_people or [])
        if employee_no
    }
    scopes = [scope for permission in permissions for scope in (getattr(permission, "scope", None) or [])]
    return per_hrbp | await _global_hrbp_invisible_people(db, scopes=scopes)


async def _global_hrbp_invisible_people(db: AsyncSession, *, scopes=()) -> set[str]:
    from app.performance.hrbp_scope_service import global_hrbp_invisible_people
    return await global_hrbp_invisible_people(db, scopes=scopes)


async def _person_hrbp_project_refs(db: AsyncSession, actor_ref: str) -> set[str]:
    """Return started projects in the actor's configured HRBP scope."""
    permissions = await _person_hrbp_permissions(db, actor_ref)
    if not permissions:
        return set()
    project_rows = list((await db.execute(
        select(PerformanceProject).where(PerformanceProject.status == PROJECT_STATUS_STARTED)
    )).scalars().all())
    if not project_rows:
        return set()
    project_ids = [project.id for project in project_rows]
    member_rows = list((await db.execute(
        select(PerformanceProjectMember, PerformanceProjectMemberSnapshot)
        .join(PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceProjectMember.snapshot_id)
        .where(PerformanceProjectMemberSnapshot.project_id.in_(project_ids))
    )).all())
    permissions_by_cycle = {}
    for permission in permissions:
        permissions_by_cycle.setdefault(permission.cycle_ref, []).append(permission)
    invisible_by_cycle = {
        cycle_ref: await _global_hrbp_invisible_people(
            db, scopes=[scope for permission in cycle_permissions for scope in (permission.scope or [])],
        )
        for cycle_ref, cycle_permissions in permissions_by_cycle.items()
    }
    latest_snapshots = {}
    for _member, snapshot in member_rows:
        latest_snapshots[snapshot.project_id] = max(snapshot.id, latest_snapshots.get(snapshot.project_id, 0))
    refs = set()
    for project in project_rows:
        for permission in permissions_by_cycle.get(project.cycle_ref, []):
            if any(
                _organization_in_scope(member.organization_ref, permission.scope or [])
                and member.employee_no not in invisible_by_cycle[project.cycle_ref]
                and member.employee_no not in (permission.invisible_people or [])
                for member, snapshot in member_rows
                if snapshot.project_id == project.id and snapshot.id == latest_snapshots[project.id]
            ):
                refs.add(project.project_ref)
                break
    return refs


async def _frontend_management_roles(context, access, cycle_id, db):
    if cycle_id is None or not any(cycle.id == cycle_id for cycle in access.cycles):
        return []
    from app.performance.management_scope import management_projects

    async def has_role(role):
        role_context = replace(
            context, management_role=role, management_cycle_id=cycle_id,
            management_project_id=None,
        )
        try:
            await management_projects(cycle_id, role_context, db)
        except HTTPException as exc:
            if exc.status_code == 403:
                return False
            raise
        return True

    roles = []
    if await has_role("hrbp"):
        roles.append("hrbp")
    if await has_role("project_admin"):
        roles.append("project_admin")
    return roles


@router.get("/navigation")
async def frontend_navigation(
    cycle_id: int | None = Query(default=None, ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    response: Response = None,
):
    started = perf_counter()
    access = await resolve_frontend_access(db, context)
    resolved = perf_counter()
    cycles = [cycle_payload(cycle) for cycle in access.cycles]
    active_cycle = None
    if cycle_id is not None:
        active_cycle = next((item for item in cycles if item["cycle_id"] == cycle_id), None)
        if active_cycle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CYCLE_NOT_FOUND")
    elif cycles:
        active_cycle = cycles[0]
    active_cycle_id = active_cycle["cycle_id"] if active_cycle else None
    roles_started = perf_counter()
    management_roles = await _frontend_management_roles(context, access, active_cycle_id, db)
    _set_review_server_timing(response, review_access=resolved - started, review_roles=perf_counter() - roles_started)
    return {
        "cycles": cycles,
        "active_cycle": active_cycle,
        "can_review": bool(active_cycle_id and (
            any(cycle.id == active_cycle_id for _project, cycle in access.review_projects)
            or next((cycle.cycle_ref for cycle in access.cycles if cycle.id == active_cycle_id), None) in access.team_result_cycle_refs
            or next((cycle.cycle_ref for cycle in access.cycles if cycle.id == active_cycle_id), None) in access.focus_result_cycle_refs
        )),
        "can_manage": bool(active_cycle and next((cycle.cycle_ref for cycle in access.cycles if cycle.id == active_cycle_id), None) in access.manageable_cycle_refs),
        "management_roles": management_roles,
        "can_view_team_results": bool(active_cycle and next((cycle.cycle_ref for cycle in access.cycles if cycle.id == active_cycle_id), None) in access.team_result_cycle_refs),
        "can_view_focus_results": bool(active_cycle and next((cycle.cycle_ref for cycle in access.cycles if cycle.id == active_cycle_id), None) in access.focus_result_cycle_refs),
        "review_projects": [
            project_payload(project, cycle)
            for project, cycle in access.review_projects
            if cycle.id == active_cycle_id
        ],
    }


async def _managed_completion_projects(cycle_id: int, context: PerformanceAccessContext, db: AsyncSession) -> list[tuple[PerformanceProject, set[str] | None]]:
    if context.management_role:
        from app.performance.management_scope import management_projects
        return await management_projects(cycle_id, context, db, ("performance.frontend.progress",))
    access = await resolve_frontend_access(db, context)
    cycle = next((cycle for cycle in access.cycles if cycle.id == cycle_id), None)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CYCLE_NOT_FOUND")
    managed = [(project, cycle_item) for project, cycle_item in access.manage_projects if cycle_item.id == cycle_id]
    if not managed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CYCLE_NOT_FOUND")
    result: list[tuple[PerformanceProject, set[str] | None]] = []
    for project, _cycle in managed:
        try:
            scope = await _project_data_scope(context, project, db, "performance.frontend.progress")
        except HTTPException as exc:
            if exc.status_code == status.HTTP_403_FORBIDDEN:
                continue
            raise
        result.append((project, scope))
    if not result:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="PROJECT_DATA_FORBIDDEN")
    return result


def _department_path(member: PerformanceProjectMember) -> tuple[str, ...]:
    return tuple(str(value) for key in ("company_org", "department", "department_2", "department_3", "department_4", "department_5") if (value := getattr(member, key, None)))


def _department_path_filter(department: str | None) -> Callable[[PerformanceProjectMember], bool] | None:
    if not department:
        return None
    if department.strip() == "未分配部门":
        return lambda member: not _department_path(member)
    parts = tuple(part for part in (department or '').split('/') if part)
    return lambda member: _department_path(member)[:len(parts)] == parts


async def _completion_reconsideration_valid(db, task, *, lock=False):
    if getattr(task, "revoked_at", None) is not None or getattr(task, "task_kind", None) != "result_reconsideration":
        return False
    from app.performance.reconsideration_service import reconsideration_for_task
    try:
        appeal = await reconsideration_for_task(db, task, lock=lock)
    except HTTPException as exc:
        if exc.status_code == 404:
            return False
        raise
    return appeal.withdrawn_at is None and appeal.closed_at is None


async def _completion_reminder_rows(cycle_id: int, node_key: str, context: PerformanceAccessContext, db: AsyncSession, keyword: str | None = None, department: str | None = None, result_kind: str | None = None, *, display_task_ids: set[int] | None = None, permitted_projects=None, candidate_task_ids: set[int] | None = None, expected_snapshot_ids=None, avatar_bindings=None, employee_no: str | None = None, snapshot_cache=None) -> list[dict]:
    from app.performance.member_reminders import reminder_snapshot_inputs
    from app.performance.reviewer_360_policy_service import reviewer_360_is_anonymous

    if node_key not in {key for key, _title in _COMPLETION_NODE_DEFINITIONS} or node_key == "view-result":
        raise HTTPException(status_code=422, detail="REMINDER_NODE_NOT_SUPPORTED")
    if permitted_projects is not None:
        projects = permitted_projects
    elif result_kind == "team" and not context.management_role:
        from app.performance.result_view_scope import TEAM_RESULT_KIND, resolve_result_view_scope
        result_scope = await resolve_result_view_scope(db, context, cycle_id=cycle_id, kind=TEAM_RESULT_KIND)
        if not result_scope.scopes:
            raise HTTPException(status_code=403, detail="RESULT_VIEW_FORBIDDEN")
        projects = [(project, result_scope.scopes[project.id]) for project in result_scope.projects]
    else:
        projects = await _managed_completion_projects(cycle_id, context, db)
    visibility_rules = await load_subject_visibility_rules(db) if display_task_ids is None or display_task_ids else {}
    actor = await resolve_trusted_performance_actor(db, context)
    search = (keyword or '').strip().lower()
    department_filter = _department_path_filter(department)
    rows: list[dict] = []
    for project, scope in projects:
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        if snapshot_id is None or (expected_snapshot_ids is not None and expected_snapshot_ids.get(project.id) != snapshot_id):
            continue
        members, people_by_no = await reminder_snapshot_inputs(db, snapshot_id, snapshot_cache)
        if scope is not None:
            members = [member for member in members if member.employee_no in scope]
        if employee_no is not None:
            members = [member for member in members if member.employee_no == employee_no]
        if department_filter is not None:
            members = [member for member in members if department_filter(member)]
        member_by_employee = {member.employee_no: member for member in members}
        handler_names = {} if display_task_ids == set() else {no: person.display_name for no, person in people_by_no.items()}

        def reminder_person(no, *, keep_label=False):
            if not (name := handler_names.get(no)):
                return {"display_name": no} if no and keep_label else None
            person = {"display_name": name}
            if avatar_bindings is not None:
                avatar_bindings.append((person, no, ""))
            return person

        display_employees = set(member_by_employee)
        if display_task_ids is not None:
            display_employees = set((await db.execute(select(PerformanceNodeTask.target_employee_no).where(
                PerformanceNodeTask.id.in_(display_task_ids), PerformanceNodeTask.project_id == project.id,
                PerformanceNodeTask.member_snapshot_id == snapshot_id,
            ))).scalars().all()) if display_task_ids else set()
        progress_detail = {}
        reviewer_avatar_bindings = {}
        if display_task_ids and display_employees and node_key == "review-360" and result_kind is None:
            detail_scope = await _task_management_scope_or_empty(context, project, db, "performance.frontend.data-view")
            detail_employees = display_employees if detail_scope is None else display_employees & detail_scope
            if detail_employees:
                progress_detail = await _communication_progress_detail(
                    db, project, detail_employees, viewer_ref=str(actor.actor_ref), omit_anonymous=True, member_snapshot_id=snapshot_id,
                    avatar_bindings_by_employee=reviewer_avatar_bindings if avatar_bindings is not None else None,
                )
        progress_employees = display_employees - progress_detail.keys()
        progress = await _communication_progress(db, project, progress_employees) if progress_employees else {}
        previous_levels = await _previous_published_position_levels(db, project, display_employees) if display_employees else {}
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(PerformanceProjectNodeSnapshot.project_id == project.id)
            .order_by(PerformanceProjectNodeSnapshot.node_order).execution_options(populate_existing=node_key == "calibration"))).scalars().all())
        _ratings, final_values, _scales = await _project_final_ratings(project, display_employees, db, member_snapshot_id=snapshot_id, nodes=nodes) if display_employees else ({}, {}, {})
        stages = await _delegatable_stages(db, project, nodes) if display_employees and node_key not in _REMINDER_DELEGATION_HIDDEN_NODE_KEYS else {}
        delegation_cache = {snapshot_id: people_by_no}
        if stages:
            delegation_tasks = list((await db.execute(select(PerformanceNodeTask).where(
                PerformanceNodeTask.project_id == project.id,
                PerformanceNodeTask.member_snapshot_id == snapshot_id,
                PerformanceNodeTask.target_employee_no.in_(display_employees),
            ))).scalars().all())
            task_ids = [task.id for task in delegation_tasks]
            active_by_task: dict[int, list[PerformanceNodeTaskAuthorization]] = {}
            if task_ids:
                for record in list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
                    PerformanceNodeTaskAuthorization.task_id.in_(task_ids),
                    PerformanceNodeTaskAuthorization.status == "ACTIVE",
                ))).scalars().all()):
                    active_by_task.setdefault(record.task_id, []).append(record)
            try:
                progress_scope = await _project_data_scope(context, project, db, "performance.frontend.progress")
            except HTTPException as exc:
                if exc.status_code == 403:
                    progress_scope = set()
                else:
                    raise
        else:
            delegation_tasks = []
            active_by_task = {}
            progress_scope = None
        delegation_by_employee: dict[str, list[PerformanceNodeTask]] = {}
        for delegation_task in delegation_tasks:
            delegation_by_employee.setdefault(delegation_task.target_employee_no, []).append(delegation_task)
        handler_authorizations = {}
        for record in (await db.execute(select(PerformanceNodeTaskAuthorization).join(
            PerformanceNodeTask, PerformanceNodeTask.id == PerformanceNodeTaskAuthorization.task_id,
        ).where(PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.member_snapshot_id == snapshot_id,
            PerformanceNodeTaskAuthorization.status == "ACTIVE").order_by(
                PerformanceNodeTaskAuthorization.created_at, PerformanceNodeTaskAuthorization.id).execution_options(populate_existing=node_key == "calibration"))).scalars().all():
            handler_authorizations.setdefault(record.task_id, []).append(record)
        from app.integrations.feishu.notification_service import _global_delivery_mode
        delivery_mode = await _global_delivery_mode(db)
        delivery_handlers = await deliverable_performance_employees(db, list(people_by_no)) if delivery_mode == "normal" else set()
        for node in nodes:
            template = await _completion_node_template(db, project, node)
            if _completion_node_key(node, template) != node_key:
                continue
            tasks = list((await db.execute(select(PerformanceNodeTask).where(
                PerformanceNodeTask.project_id == project.id,
                PerformanceNodeTask.member_snapshot_id == snapshot_id,
                PerformanceNodeTask.node_snapshot_id == node.id,
                *([] if node_key == "calibration" else [PerformanceNodeTask.status == "pending"]),
                PerformanceNodeTask.revoked_at.is_(None),
                *([PerformanceNodeTask.id.in_(candidate_task_ids)] if candidate_task_ids is not None else []),
            ).order_by(PerformanceNodeTask.id).execution_options(populate_existing=node_key == "calibration"))).scalars().all())
            if node_key == "calibration":
                _, _, pending_handlers = calibration_management_progress(project, node, tasks, handler_authorizations)
            for task in tasks:
                if (task.target_employee_no not in member_by_employee or getattr(task, "revoked_at", None) is not None
                    or (node_key != "calibration" and (_task_completed(task) or task.status != "pending"))
                    or not _task_is_available(task, node, project)
                    or (node.node_type == "result_reconsideration" and not await _completion_reconsideration_valid(db, task))
                    or (node_key == "calibration" and task.id not in pending_handlers)):
                    continue
                member = member_by_employee[task.target_employee_no]
                if search and search not in f"{member.display_name} {member.employee_no}".lower():
                    continue
                handlers = pending_handlers[task.id] if node_key == "calibration" else effective_handlers(task.handler_ref, handler_authorizations.get(task.id, []))
                active_handlers = {handler for handler in handlers if handler in people_by_no and getattr(people_by_no[handler], "employment_status", None) not in {"离职", "已离职"}}
                eligible_handlers = active_handlers & delivery_handlers if delivery_mode == "normal" else active_handlers
                if display_task_ids is not None and task.id not in display_task_ids:
                    rows.append({"task_id": task.id, "selectable": bool(eligible_handlers), "eligible_handlers": sorted(eligible_handlers)})
                    continue
                visibility_role = await resolve_subject_visibility_role(db, context, str(actor.actor_ref), member, node, project)
                visible_fields = visibility_rules[visibility_role]
                task_options = await _member_task_options(
                    member, delegation_by_employee.get(member.employee_no, []), stages, active_by_task,
                    progress_scope, project, context, str(actor.actor_ref), db, delegation_cache,
                ) if stages else []
                anonymous_360 = node_key == "review-360" and reviewer_360_is_anonymous(project, member.employee_no, node, str(actor.actor_ref))
                if anonymous_360:
                    targets = [{"display_name": "360°评估人"}]
                else:
                    targets = [person for handler in sorted(handlers)
                               if (person := reminder_person(handler, keep_label=node_key != "manager-review"))]
                supervisor = reminder_person(member.direct_supervisor_employee_no) if "direct_supervisor" in visible_fields else None
                hrbp = reminder_person(member.hrbp_employee_no, keep_label=node_key != "manager-review") if "hrbp" in visible_fields else None
                ratio = progress_detail.get(member.employee_no)
                values = {
                    "task_id": task.id,
                    "aggregate_task_id": task.id,
                    "employee_no": member.employee_no,
                    "display_name": member.display_name,
                    "status": _review_task_status(None if node_key == "calibration" else task, *[value.isoformat() if value else None for value in _task_window(task, node, project)]),
                    "project_id": project.id,
                    "project_name": project.name,
                    "rating": final_values[task.target_employee_no][3]["label"] if task.target_employee_no in final_values else None,
                    "organization_path": getattr(member, "organization_ref", None) if "department" in visible_fields else None,
                    "previous_position_level": previous_levels.get(task.target_employee_no) if "position_level" in visible_fields else None,
                    "job_category": member.job_category if "job_sequence" in visible_fields else None,
                    "reminder_target": "、".join(person["display_name"] for person in targets),
                    "reminder_targets": targets,
                    "completion": ratio["completion"] if ratio is not None else progress.get(task.target_employee_no, "0/0"),
                    "direct_supervisor": supervisor["display_name"] if supervisor else None,
                    "direct_supervisor_person": supervisor,
                    "hrbp": hrbp["display_name"] if hrbp else None,
                    "hrbp_people": [hrbp] if hrbp else [],
                    "job_sequence": format_job_sequence(member.job_family, member.job_category),
                    "position_level": member.position_level,
                    "hire_date": member.hire_date.isoformat() if member.hire_date else None,
                    "department": organization_leaf(member),
                    "department_path": "/".join(_department_path(member)),
                    "employee_type": member.employee_type,
                    "employment_status": member.employment_status,
                    "due_at": _task_window(task, node, project)[1],
                    "visible_profile_fields": visible_fields,
                    "can_authorize": node_key not in _REMINDER_DELEGATION_HIDDEN_NODE_KEYS and any(option.can_authorize for option in task_options),
                    "task_map": [] if node_key in _REMINDER_DELEGATION_HIDDEN_NODE_KEYS else [option.model_dump() for option in task_options],
                    "selectable": bool(eligible_handlers),
                    "unavailable_reason": None if eligible_handlers else "处理人不在当前快照或已离职" if not active_handlers else "处理人未关联可用的飞书账号",
                }
                if ratio is not None and not anonymous_360:
                    values["evaluate_ratio"] = ratio
                    if avatar_bindings is not None:
                        avatar_bindings.extend(reviewer_avatar_bindings.pop(member.employee_no, ()))
                rows.append(mask_profile_values(values, visible_fields))
                if avatar_bindings is not None:
                    avatar_bindings.append((rows[-1], member.employee_no, ""))
    return rows


_SCOPE_NOT_PROVIDED = object()

TASK_EVALUATION_AUTHORIZATION_KEY = "performance.frontend.authorize-evaluation-tasks"
TASK_CALIBRATION_AUTHORIZATION_KEY = "performance.frontend.authorize-calibration-tasks"


def _task_authorization_key(node: PerformanceProjectNodeSnapshot) -> str:
    return TASK_CALIBRATION_AUTHORIZATION_KEY if node.node_type == "calibration" else TASK_EVALUATION_AUTHORIZATION_KEY


async def _task_management_scope(context: PerformanceAccessContext, project: PerformanceProject, db: AsyncSession, function_key: str) -> set[str] | None:
    return await _project_data_scope(context, project, db, function_key)


async def _task_management_scope_or_empty(context, project, db, function_key):
    try:
        return await _task_management_scope(context, project, db, function_key)
    except HTTPException as exc:
        if exc.status_code != 403 or exc.detail != "PROJECT_DATA_FORBIDDEN":
            raise
        return set()


async def _task_authorization_view_scope(context, project, db, function_key):
    scope = set()
    allowed = False
    for key in ("performance.frontend.progress", "performance.frontend.data-view", function_key):
        try:
            permitted = await _task_management_scope(context, project, db, key)
        except HTTPException as exc:
            if exc.status_code != 403 or exc.detail != "PROJECT_DATA_FORBIDDEN":
                raise
            continue
        allowed = True
        if permitted is None:
            return None
        scope.update(permitted)
    if not allowed:
        raise HTTPException(status_code=403, detail="PROJECT_DATA_FORBIDDEN")
    return scope


async def _authorize_task_delegation(task: PerformanceNodeTask, node: PerformanceProjectNodeSnapshot, project: PerformanceProject, context: PerformanceAccessContext, actor_ref: str, db: AsyncSession, active_by_task: dict[int, list[PerformanceNodeTaskAuthorization]] | None = None, progress_scope: set[str] | None | object = _SCOPE_NOT_PROVIDED) -> bool:
    if task.target_employee_no in await excluded_employee_nos(db, context, project.cycle_ref):
        return False
    if context.management_role:
        try:
            named_scope = await _task_management_scope(context, project, db, _task_authorization_key(node))
        except HTTPException as exc:
            if exc.status_code == 403:
                return False
            raise
        if named_scope is not None and task.target_employee_no not in named_scope:
            return False
    if getattr(task, "revoked_at", None) is not None:
        return False
    if node.node_type == "calibration":
        if not calibration_task_scope(task, node):
            return False
    active = active_by_task.get(task.id, []) if active_by_task is not None else await _task_delegations(db, task.id)
    if node.node_type == "calibration" and any(item.recipient_employee_no == actor_ref and (item.authorization_settings or {}).get("allow_reauthorize") for item in active):
        return True
    if node.node_type == "calibration":
        calibration = (node.config or {}).get("calibration") or {}
        phase = next((item for item in calibration.get("phases", []) if item.get("phase_id") == task.phase_id), {})
        assignment = next((item for item in phase.get("assignments", []) if item.get("handler_ref") == task.handler_ref and item.get("employee_no") == task.target_employee_no), {})
        if not assignment.get("allow_authorize"):
            return False
    transfers = [item for item in active if item.authorization_type == "TRANSFER"]
    if (not transfers and str(task.handler_ref) == actor_ref) or any(item.recipient_employee_no == actor_ref for item in transfers):
        return True
    try:
        scope = named_scope if context.management_role else await _task_management_scope(context, project, db, _task_authorization_key(node))
    except HTTPException as exc:
        if exc.status_code == 403:
            return False
        raise
    return scope is None or task.target_employee_no in scope


async def _task_recipient_scope(context, project, node, db):
    try:
        key = _task_authorization_key(node)
        if node.node_type == "calibration":
            return await _resolve_project_data_scope(context, project, db, key)
        await _task_management_scope(context, project, db, key)
        return None
    except HTTPException as exc:
        if exc.status_code != 403 or exc.detail != "PROJECT_DATA_FORBIDDEN":
            raise
        return None


async def _delegation_candidates_for_task(task, node, project, context, actor_ref, db, cache=None):
    cache = cache if cache is not None else {}
    people = (await _delegation_snapshot_people(db, task.member_snapshot_id, cache.setdefault("people", {}))).values()
    if "setting" not in cache:
        cache["setting"] = await db.get(PerformanceOtherSetting, 1)
    setting = cache["setting"]
    restrict_subordinates = node.node_type == "calibration" and setting and not setting.calibration_authorization_outside_direct_reports_enabled
    key = (project.id, _task_authorization_key(node))
    scopes = cache.setdefault("scopes", {})
    if key not in scopes:
        scopes[key] = await _task_recipient_scope(context, project, node, db)
    scope = scopes[key]
    return [{"employee_no": person.employee_no, "display_name": person.display_name, "department_path": "/".join(str(getattr(person, key)) for key in ("company_org", "department", "department_2", "department_3", "department_4", "department_5") if getattr(person, key, None)), "direct_supervisor_employee_no": person.direct_supervisor_employee_no} for person in people
            if person.employee_no not in {task.handler_ref, task.target_employee_no} and person.employment_status not in {"离职", "已离职"}
            and (scope is None or person.employee_no in scope)
            and (not restrict_subordinates or person.direct_supervisor_employee_no == task.handler_ref)]


@router.get("/projects/{project_id}/tasks/{task_id}/delegation-candidates")
async def task_delegation_candidates(
    project_id: int,
    task_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    row = await _delegation_task_row(db, project_id, task_id)
    if row is None:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    task, node, project, _materialize = row
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    if not await _authorize_task_delegation(task, node, project, context, actor.actor_ref, db):
        raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_FORBIDDEN")
    result = await _delegation_candidates_for_task(task, node, project, context, actor.actor_ref, db)
    await hydrate_avatar_rows(db, result)
    return result


class DelegationCandidatesBatchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: int
    task_ids: list[int] = Field(default_factory=list, max_length=200)


@router.post("/projects/delegation-candidates/batch")
async def delegation_candidates_batch(
    payload: DelegationCandidatesBatchPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    if not payload.task_ids:
        return []
    rows = (await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject).join(
        PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
    ).join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id).where(
        PerformanceNodeTask.id.in_(payload.task_ids), PerformanceProject.id == payload.project_id,
    ))).all()
    rows = [(task, node, project, task.id) for task, node, project in rows]
    for virtual_id in dict.fromkeys(task_id for task_id in payload.task_ids if task_id < 0):
        row = await _delegation_task_row(db, payload.project_id, virtual_id)
        if row is not None:
            rows.append((*row[:3], virtual_id))
    result = []
    cache = {}
    actors = {}
    task_ids = [task.id for task, _node, _project, _requested_id in rows]
    active_by_task = {}
    if task_ids:
        for record in (await db.execute(select(PerformanceNodeTaskAuthorization).where(
            PerformanceNodeTaskAuthorization.task_id.in_(task_ids),
            PerformanceNodeTaskAuthorization.status == "ACTIVE",
        ))).scalars().all():
            active_by_task.setdefault(record.task_id, []).append(record)
    for task, node, project, requested_id in rows:
        if project.cycle_ref not in actors:
            actors[project.cycle_ref] = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
        actor = actors[project.cycle_ref]
        if not await _authorize_task_delegation(task, node, project, context, actor.actor_ref, db, active_by_task):
            continue
        result.append({
            "project_id": project.id, "task_id": requested_id,
            "candidates": await _delegation_candidates_for_task(task, node, project, context, actor.actor_ref, db, cache),
        })
    await hydrate_avatar_rows(db, (candidate for item in result for candidate in item["candidates"]))
    return result


async def _virtual_reconsideration_task(db, project_id: int, virtual_task_id: int, *, lock=False):
    from app.performance.reconsideration_service import _fallback_employee_nos, resolve_project_handlers
    appeal_id = -virtual_task_id
    if lock:
        await db.scalar(select(PerformanceProject).where(
            PerformanceProject.id == project_id,
        ).with_for_update().execution_options(populate_existing=True))
    appeal = await db.scalar(select(PerformanceResultReconsideration).where(
        PerformanceResultReconsideration.id == appeal_id,
        PerformanceResultReconsideration.project_id == project_id,
        PerformanceResultReconsideration.withdrawn_at.is_(None),
    ).execution_options(populate_existing=True))
    if appeal is None:
        return None
    statement = select(PerformanceProject).where(
        PerformanceProject.id == project_id,
        PerformanceProject.status == PROJECT_STATUS_STARTED,
    )
    project = await db.scalar(statement.with_for_update().execution_options(populate_existing=True) if lock else statement)
    snapshot = await db.get(PerformanceProjectMemberSnapshot, appeal.member_snapshot_id)
    node = await db.get(PerformanceProjectNodeSnapshot, appeal.node_snapshot_id)
    if (project is None or snapshot is None or snapshot.project_id != project_id or node is None
            or node.project_id != project_id or node.node_type != "result_reconsideration"
            or appeal.submitted_at is None):
        return None
    current_snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project_id)))
    if snapshot.id != current_snapshot_id:
        return None
    existing_tasks = list((await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project_id,
        PerformanceNodeTask.member_snapshot_id == snapshot.id,
        PerformanceNodeTask.node_snapshot_id == node.id,
        PerformanceNodeTask.target_employee_no == appeal.employee_no,
    ).order_by(PerformanceNodeTask.id).execution_options(populate_existing=True))).scalars().all())
    if existing_tasks:
        existing = next((task for task in existing_tasks if task.task_kind == "result_reconsideration" and task.handler_ref == "" and getattr(task, "revoked_at", None) is None), None)
        return (existing, node, project, False) if existing is not None else None
    people = list((await db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
        PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
    ))).scalars().all())
    member = await db.scalar(select(PerformanceProjectMember).where(
        PerformanceProjectMember.snapshot_id == snapshot.id,
        PerformanceProjectMember.employee_no == appeal.employee_no,
    ))
    if member is None:
        return None
    fallback = _fallback_employee_nos(project, node)
    if fallback:
        return None
    try:
        await resolve_project_handlers(db, project, (node.config or {}).get("template") or {}, member, {person.employee_no: person for person in people}, [])
    except HTTPException as exc:
        if exc.detail not in {"RECONSIDERATION_HANDLER_NOT_CONFIGURED", "RECONSIDERATION_FALLBACK_NOT_CONFIGURED"}:
            raise
    else:
        return None
    from app.performance.reconsideration_service import submission_window
    _start, due_at, _timing = submission_window(project, node)
    return PerformanceNodeTask(
        id=virtual_task_id,
        project_id=project.id, cycle_ref=project.cycle_ref,
        member_snapshot_id=snapshot.id, node_snapshot_id=node.id,
        target_employee_no=appeal.employee_no, handler_ref="",
        task_kind="result_reconsideration", phase_id="", status="pending",
        available_at=appeal.submitted_at, due_at=due_at,
        answers={}, answer_version=1,
    ), node, project, True


async def _delegation_task_row(db, project_id: int, task_id: int, *, lock=False):
    if task_id >= 0:
        row = (await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject).join(
            PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
        ).join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id).where(
            PerformanceNodeTask.id == task_id, PerformanceProject.id == project_id,
        ))).first()
        return (*row, False) if row else None
    return await _virtual_reconsideration_task(db, project_id, task_id, lock=lock)


def _calibration_operation(x_operation_id: Annotated[UUID | None, Header()] = None,
                           x_operation_size: Annotated[int | None, Header(ge=1)] = None,
                           x_operation_index: Annotated[int | None, Header(ge=1)] = None):
    if x_operation_id and x_operation_size and x_operation_size > 1 and x_operation_index and x_operation_index <= x_operation_size:
        return str(x_operation_id), x_operation_index == x_operation_size


@router.post("/projects/{project_id}/tasks/{task_id}/delegations")
async def create_task_delegation(
    project_id: int,
    task_id: int,
    payload: PerformanceTaskAuthorizationPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    operation: Annotated[tuple | None, Depends(_calibration_operation)] = None,
):
    if payload.batch_key and task_id < 0:
        await db.scalar(select(PerformanceCycle).join(
            PerformanceProject, PerformanceProject.cycle_ref == PerformanceCycle.cycle_ref,
        ).where(PerformanceProject.id == project_id).with_for_update(of=PerformanceCycle))
    row = await _delegation_task_row(db, project_id, task_id, lock=True)
    if not row:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    task, node, project, materialize = row
    await require_other_employee(db, context, project.cycle_ref, task.target_employee_no, "TASK_NOT_FOUND")
    if node.node_type == "calibration":
        trace_stage("lock", action="authorization_create", task_count=1)
    if not materialize:
        project = await _lock_task_context(db, task, node, validate=False)
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    batch_id = None
    if payload.batch_key:
        if node.node_type == "calibration" or not payload.idempotency_key:
            raise HTTPException(status_code=422, detail="INVALID_TASK_AUTHORIZATION_BATCH")
        batch_id = str(uuid5(NAMESPACE_URL, json.dumps([
            "performance-delegation", project.cycle_ref, actor.actor_ref, payload.action, payload.recipient_employee_no, payload.batch_key,
        ])))
    if context.management_role:
        scope = await _task_management_scope(context, project, db, _task_authorization_key(node))
        if scope is not None and task.target_employee_no not in scope:
            raise HTTPException(403, "TASK_AUTHORIZATION_FORBIDDEN")
    source_parent = None
    if payload.source_authorization_id is not None:
        source_records, _groups = _calibration_delegation_groups(await _task_delegations(db, task.id))
        source_parent = next((record for record in source_records
                              if record.id == payload.source_authorization_id and record.task_id == task.id
                              and record.status == "ACTIVE" and record.authorization_type == "AUTHORIZE"
                              and (record.authorization_settings or {}).get("allow_reauthorize")), None)
        if source_parent is None or node.node_type != "calibration" or payload.action != "AUTHORIZE":
            raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_FORBIDDEN")
    if payload.source_rule_id is not None:
        phase = next((phase for phase in ((node.config or {}).get("calibration") or {}).get("phases", []) if phase.get("phase_id") == task.phase_id), {})
        rule = next((rule for rule in _calibration_source_rules(phase, [task]) if rule["rule_id"] == payload.source_rule_id), None)
        parent_rule = (source_parent.authorization_settings or {}).get("source_rule_id") if source_parent is not None else None
        if (node.node_type != "calibration" or payload.action != "AUTHORIZE" or rule is None
                or source_parent is None and not rule.get("allow_authorize")
                or parent_rule is not None and parent_rule != payload.source_rule_id):
            raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_FORBIDDEN")
    if payload.idempotency_key and not materialize:
        existing = await db.scalar(select(PerformanceNodeTaskAuthorization).where(
            PerformanceNodeTaskAuthorization.task_id == task.id,
            PerformanceNodeTaskAuthorization.grantor_employee_no == actor.actor_ref,
            PerformanceNodeTaskAuthorization.authorization_type == payload.action,
            PerformanceNodeTaskAuthorization.authorization_settings["idempotency_key"].astext == payload.idempotency_key,
        ))
        if existing is not None:
            saved = existing.authorization_settings or {}
            requested = payload.model_dump(exclude={"action", "recipient_employee_no", "reason", "idempotency_key", "source_authorization_id"})
            defaults = PerformanceTaskAuthorizationPayload(action=payload.action, recipient_employee_no=payload.recipient_employee_no).model_dump()
            if (existing.recipient_employee_no != payload.recipient_employee_no or existing.reason != payload.reason.strip()
                    or saved.get("parent_authorization_id") != payload.source_authorization_id and payload.source_authorization_id is not None
                    or any(saved.get(key, defaults[key]) != value for key, value in requested.items())):
                raise HTTPException(status_code=409, detail="TASK_IDEMPOTENCY_CONFLICT")
            return {"id": existing.id, "task_id": task.id, "authorization_type": existing.authorization_type, "status": existing.status, "read_only": existing.read_only, "notification_status": saved.get("notification_status", "not_requested"), "idempotent": True, **({"batch_id": saved["batch_id"]} if saved.get("batch_id") else {})}
    if project.status != PROJECT_STATUS_STARTED or getattr(task, "revoked_at", None) is not None:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    if task.task_kind == "calibration" and not calibration_task_scope(task, node):
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    current_snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
    if task.member_snapshot_id != current_snapshot_id or node.project_id != project.id:
        raise HTTPException(status_code=409, detail="TASK_SNAPSHOT_NOT_CURRENT")
    if source_parent is not None and source_parent.recipient_employee_no != actor.actor_ref:
        source_scope = await _task_management_scope_or_empty(context, project, db, TASK_CALIBRATION_AUTHORIZATION_KEY)
        if source_scope is not None and task.target_employee_no not in source_scope:
            raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_FORBIDDEN")
    elif not await _authorize_task_delegation(task, node, project, context, actor.actor_ref, db):
        raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_FORBIDDEN")
    if not str(task.handler_ref or "").strip():
        if payload.action == "TRANSFER":
            raise HTTPException(status_code=422, detail="NO_ORIGIN_REVIEWER_TRANSFER_NOT_SUPPORTED")
        if payload.no_origin_reviewer_authorize is None:
            raise HTTPException(status_code=422, detail="NO_ORIGIN_REVIEWER_CONFIRMATION_REQUIRED")
        if payload.no_origin_reviewer_authorize is False:
            return {"id": 0, "task_id": task.id, "status": "SKIPPED", "notification_status": "not_requested", "idempotent": False, "skipped": True}
    snapshot = await db.get(PerformanceProjectMemberSnapshot, task.member_snapshot_id)
    recipient = await db.scalar(select(PerformanceAuthorizationSnapshotPerson).where(
        PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
        PerformanceAuthorizationSnapshotPerson.employee_no == payload.recipient_employee_no,
    ))
    if (recipient is None or recipient.employee_no in {task.handler_ref, task.target_employee_no}
            or recipient.employment_status in {"离职", "已离职"}):
        raise HTTPException(status_code=422, detail="TASK_AUTHORIZATION_RECIPIENT_INVALID")
    recipient_scope = await _task_recipient_scope(context, project, node, db)
    if recipient_scope is not None and recipient.employee_no not in recipient_scope:
        raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_RECIPIENT_OUTSIDE_SCOPE")
    if node.node_type == "calibration":
        setting = await db.get(PerformanceOtherSetting, 1)
        if setting and not setting.calibration_authorization_outside_direct_reports_enabled and recipient.direct_supervisor_employee_no != task.handler_ref:
            raise HTTPException(status_code=403, detail="CALIBRATION_RECIPIENT_OUTSIDE_SCOPE")
    if node.node_type == "calibration" and payload.action == "TRANSFER":
        raise HTTPException(status_code=422, detail="CALIBRATION_TRANSFER_NOT_SUPPORTED")
    if node.node_type == "calibration" and payload.scope_mode == "PARTIAL":
        target = await db.scalar(select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == task.member_snapshot_id, PerformanceProjectMember.employee_no == task.target_employee_no))
        in_scope = target is not None and (
            (payload.scope_kind == "DIRECT_SUBORDINATES" and target.direct_supervisor_employee_no == recipient.employee_no)
            or (payload.scope_kind == "PEOPLE" and task.target_employee_no in payload.selected_employee_nos)
            or (payload.scope_kind == "DEPARTMENT" and any(_organization_in_scope(target.organization_ref, [path]) for path in payload.department_paths))
        )
        if not in_scope:
            raise HTTPException(status_code=422, detail="CALIBRATION_AUTHORIZATION_SCOPE_MISMATCH")
    if batch_id and await db.scalar(select(PerformanceNodeTaskAuthorization.id).where(
        PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
        PerformanceNodeTaskAuthorization.authorization_settings["batch_id"].astext == batch_id,
        PerformanceNodeTaskAuthorization.status == "REVOKED",
    ).limit(1)) is not None:
        raise HTTPException(status_code=409, detail="TASK_AUTHORIZATION_BATCH_REVOKED")
    if materialize:
        task.id = None
        db.add(task)
        await db.flush()
    from app.performance.notification_delegation import assignment_notice_settings, enqueue_delegation_created

    active = await _task_delegations(db, task.id)
    notice_settings = {} if node.node_type == "calibration" else assignment_notice_settings(
        task, active, payload.action, recipient.employee_no, payload.notify_original,
    )
    if payload.action == "TRANSFER":
        if any(item.authorization_type == "TRANSFER" and item.recipient_employee_no == recipient.employee_no for item in active):
            raise HTTPException(status_code=409, detail="TASK_ALREADY_TRANSFERRED")
        for item in active:
            item.status = "REPLACED"
    elif any(item.authorization_type == "AUTHORIZE" and item.recipient_employee_no == recipient.employee_no for item in active):
        raise HTTPException(status_code=409, detail="TASK_ALREADY_AUTHORIZED")
    parent = source_parent or (next((item for item in active if item.recipient_employee_no == actor.actor_ref and (item.authorization_settings or {}).get("allow_reauthorize")), None) if actor.actor_ref != str(task.handler_ref) else None)
    authorization_settings = payload.model_dump(exclude={"action", "recipient_employee_no", "reason", "source_authorization_id", "batch_key"})
    authorization_settings.update(notice_settings)
    if batch_id:
        authorization_settings.update(batch_id=batch_id, batch_key=payload.batch_key)
    if payload.idempotency_key:
        authorization_settings["idempotency_key"] = payload.idempotency_key
    if parent:
        authorization_settings["parent_authorization_id"] = parent.id
    record = PerformanceNodeTaskAuthorization(
        task_id=task.id, project_id=project.id, cycle_ref=project.cycle_ref,
        authorization_type=payload.action, grantor_employee_no=actor.actor_ref,
        recipient_employee_no=recipient.employee_no, reason=payload.reason.strip(), status="ACTIVE",
        read_only=bool(parent and parent.read_only), authorization_settings=authorization_settings,
    )
    db.add(record)
    await db.flush()
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_TASK_TRANSFERRED" if payload.action == "TRANSFER" else "PERFORMANCE_TASK_AUTHORIZED",
        cycle_ref=project.cycle_ref, employee_no=task.target_employee_no,
        actor_type=actor.actor_type, actor_ref=actor.actor_ref,
        subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id),
        after_state={"project_id": project.id, "authorization_id": str(record.id), "authorization_type": payload.action,
                     "recipient_employee_no": recipient.employee_no, "recipient_name": recipient.display_name,
                     "initiator_name": context.display_name or actor.actor_ref,
                     "stage_names": [node.name], "reviewee_names": [task.target_employee_no], "reason": record.reason,
                     **({"batch_id": batch_id} if batch_id else {})},
    ))
    trace_stage("notify")
    notification_status = "not_requested"
    queued_original = await enqueue_delegation_created(db, project, node, task, record, context.display_name, **({'operation': operation} if operation else {}))
    if notice_settings.get("notice_originals") or (node.node_type == "calibration" and payload.notify_original and queued_original is not None):
        notification_status = "queued" if queued_original else "not_queued"
    record.authorization_settings = {**record.authorization_settings, "notification_status": notification_status}
    trace_stage("commit")
    await db.commit()
    trace_stage("complete", written_count=1)
    return {"id": record.id, "task_id": task.id, "authorization_type": record.authorization_type, "status": record.status, "read_only": record.read_only, "notification_status": notification_status, "idempotent": False, **({"batch_id": batch_id} if batch_id else {})}


@router.get("/projects/{project_id}/tasks/{task_id}/delegations")
async def list_task_delegations(
    project_id: int,
    task_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    row = (await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject).join(
        PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
    ).join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id).where(PerformanceNodeTask.id == task_id, PerformanceProject.id == project_id))).first()
    if not row:
        raise HTTPException(status_code=404, detail="TASK_NOT_FOUND")
    task, node, project = row
    project = await _lock_task_context(db, task, node)
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    if not await _authorize_task_delegation(task, node, project, context, actor.actor_ref, db):
        raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_FORBIDDEN")
    return [{"id": item.id, "authorization_type": item.authorization_type, "grantor_employee_no": item.grantor_employee_no,
             "recipient_employee_no": item.recipient_employee_no, "reason": item.reason, "status": item.status,
             "created_at": item.created_at, "can_revoke": item.status == "ACTIVE" and item.grantor_employee_no == actor.actor_ref}
            for item in await _task_delegations(db, task.id)]


async def _check_task_delegation_revoke_scope(context, db, project, node, task, record, actor, *, management=False):
    await require_other_employee(db, context, project.cycle_ref, task.target_employee_no, "TASK_NOT_FOUND")
    if management or context.management_role or record.grantor_employee_no != actor.actor_ref:
        scope = await _task_management_scope(context, project, db, _task_authorization_key(node))
        if scope is not None and task.target_employee_no not in scope:
            raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_REVOKE_FORBIDDEN")


async def _apply_task_delegation_revoke(db, project, task, record, actor, revoked_at):
    record.status = "REVOKED"
    record.revoked_by_employee_no = actor.actor_ref
    record.revoked_at = revoked_at
    revoked_ids = {record.id}
    changed = True
    active_records = await _task_delegations(db, task.id)
    while changed:
        changed = False
        for child in active_records:
            parent_id = (child.authorization_settings or {}).get("parent_authorization_id")
            if child.id not in revoked_ids and parent_id in revoked_ids:
                child.status = "REPLACED"
                revoked_ids.add(child.id)
                changed = True
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_TASK_AUTHORIZATION_REVOKED", cycle_ref=project.cycle_ref,
        employee_no=task.target_employee_no, actor_type=actor.actor_type, actor_ref=actor.actor_ref,
        subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id),
        after_state={"project_id": project.id, "authorization_id": str(record.id), "recipient_employee_no": record.recipient_employee_no},
    ))


@router.delete("/projects/{project_id}/tasks/{task_id}/delegations/{authorization_id}")
async def revoke_task_delegation(
    project_id: int,
    task_id: int,
    authorization_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    operation: Annotated[tuple | None, Depends(_calibration_operation)] = None,
):
    row = (await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject, PerformanceNodeTaskAuthorization).join(
        PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
    ).join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id).join(
        PerformanceNodeTaskAuthorization, PerformanceNodeTaskAuthorization.task_id == PerformanceNodeTask.id,
    ).where(PerformanceNodeTask.id == task_id, PerformanceProject.id == project_id,
            PerformanceNodeTaskAuthorization.id == authorization_id))).first()
    if not row:
        raise HTTPException(status_code=404, detail="TASK_AUTHORIZATION_NOT_FOUND")
    task, node, project, record = row
    if getattr(node, "node_type", None) == "calibration":
        trace_stage("lock", action="authorization_revoke", task_count=1)
    project = await _lock_task_context(db, task, node)
    await db.refresh(record, with_for_update=True)
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    if record.status != "ACTIVE":
        raise HTTPException(status_code=409, detail="TASK_AUTHORIZATION_NOT_ACTIVE")
    await _check_task_delegation_revoke_scope(context, db, project, node, task, record, actor)
    if (record.authorization_settings or {}).get("batch_id"):
        raise HTTPException(status_code=409, detail="TASK_AUTHORIZATION_BATCH_REVOKE_REQUIRED")
    from app.performance.notification_delegation import capture_delegation_revoke, enqueue_delegation_revoked
    previous_handlers = await capture_delegation_revoke(db, project, node, task)
    revoked_at = datetime.now(UTC)
    await _apply_task_delegation_revoke(db, project, task, record, actor, revoked_at)
    parent_notice = await enqueue_delegation_revoked(db, actor, [(project, node, task, record, previous_handlers)], revoked_at, context.display_name, **({'operation': operation} if operation else {}))
    if getattr(node, "node_type", None) == "calibration":
        record.authorization_settings = {**record.authorization_settings, "revoke_notification_status": parent_notice}
    trace_stage("commit")
    await db.commit()
    trace_stage("complete", written_count=1)
    return {"id": record.id, "status": record.status, "answer_version": task.answer_version,
            **({"notification_status": parent_notice} if getattr(node, "node_type", None) == "calibration" else {})}


@router.delete("/project-management/authorization-records/{batch_id}")
async def revoke_project_authorization_batch(
    batch_id: UUID,
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.id == cycle_id).with_for_update())
    if cycle is None:
        raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref, require_employee_identity=True)
    rows = (await db.execute(select(PerformanceNodeTaskAuthorization, PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject).join(
        PerformanceNodeTask, PerformanceNodeTask.id == PerformanceNodeTaskAuthorization.task_id,
    ).join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id).join(
        PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id,
    ).where(
        PerformanceNodeTaskAuthorization.cycle_ref == cycle.cycle_ref,
        PerformanceProject.cycle_ref == cycle.cycle_ref,
        PerformanceNodeTaskAuthorization.authorization_settings["batch_id"].astext == str(batch_id),
    ).order_by(PerformanceProject.id, PerformanceNodeTask.id, PerformanceNodeTaskAuthorization.id).with_for_update(
        of=PerformanceNodeTaskAuthorization,
    ).execution_options(populate_existing=True))).all()
    if not rows or any(node.node_type == "calibration" for _record, _task, node, _project in rows):
        raise HTTPException(status_code=404, detail="TASK_AUTHORIZATION_NOT_FOUND")
    active = []
    for record, task, node, project in rows:
        if record.status != "ACTIVE":
            continue
        project = await _lock_task_context(db, task, node)
        await _check_task_delegation_revoke_scope(context, db, project, node, task, record, actor, management=True)
        active.append((project, node, task, record))
    if not active:
        for record, task, node, project in rows:
            await _check_task_delegation_revoke_scope(context, db, project, node, task, record, actor, management=True)
        raise HTTPException(status_code=409, detail="TASK_AUTHORIZATION_NOT_ACTIVE")
    from app.performance.notification_delegation import capture_delegation_revoke, enqueue_delegation_revoked
    previous_handlers = {}
    for project, node, task, _record in active:
        if task.id not in previous_handlers:
            previous_handlers[task.id] = await capture_delegation_revoke(db, project, node, task)
    revoked_at = datetime.now(UTC)
    for project, _node, task, record in active:
        await _apply_task_delegation_revoke(db, project, task, record, actor, revoked_at)
    await enqueue_delegation_revoked(db, actor, [(project, node, task, record, previous_handlers[task.id])
        for project, node, task, record in active], revoked_at, context.display_name)
    await db.commit()
    return {"id": str(batch_id), "status": "REVOKED"}


async def _filter_reminder_projects(cycle_id, projects, context, db, filters):
    content, pairs = await _management_filter_scope(cycle_id, context.management_project_id, context, db)
    cycle = await _get_cycle(db, cycle_id)
    with subject_read_batch(db):
        (_, _, matched), _, _ = await _filtered_authorized_scope(
            (cycle, [project for project, _ in pairs], {project.id: scope for project, scope in pairs}),
            content, db, filters, management_mode="members",
        )
    return [(project, matched[project.id] if scope is None else scope & matched[project.id])
            for project, scope in projects if matched.get(project.id)]


@router.get("/notifications/{notice}/communication-tasks")
async def communication_notice_task_people(
    notice: Annotated[str, Path(pattern=r"^[0-9a-f]{64}$")],
    cycle_id: int = Query(..., ge=1),
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.lifecycle_notifications import communication_notice_tasks
    return await communication_notice_tasks(db, context, cycle_id, notice, keyword, page, page_size)


@router.get("/project-management/reminder-people")
async def project_management_reminder_people(
    cycle_id: int = Query(..., ge=1),
    node_key: str = Query(..., min_length=1, max_length=64),
    keyword: str | None = Query(default=None, max_length=100),
    department: str | None = Query(default=None, max_length=256),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team"] | None = Query(default=None),
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    response: Response = None,
):
    started = perf_counter()
    scope = {"employee_no": employee_no} if employee_no is not None else {}
    if filters is not None:
        from app.performance.member_filters_service import invalid_filter, parse_member_filters
        if result_kind == "team":
            invalid_filter()
        if parse_member_filters(filters)["conditions"]:
            projects = await _managed_completion_projects(cycle_id, context, db)
            scope["permitted_projects"] = await _filter_reminder_projects(cycle_id, projects, context, db, filters)
    scope["snapshot_cache"] = {}
    filtered = perf_counter()
    rows = await _completion_reminder_rows(cycle_id, node_key, context, db, keyword, department, result_kind, display_task_ids=set(), **scope)
    start = (page - 1) * page_size
    selected = {row["task_id"] for row in rows[start:start + page_size]}
    counted = perf_counter()
    avatar_bindings = []
    items = []
    if selected:
        _enable_member_read_reuse(db)
        with subject_read_batch(db):
            display_rows = await _completion_reminder_rows(
                cycle_id, node_key, context, db, keyword, department, result_kind,
                display_task_ids=selected, candidate_task_ids=selected, avatar_bindings=avatar_bindings, **scope,
            )
        items = [row for row in display_rows if row["task_id"] in selected]
    assembled = perf_counter()
    await hydrate_task_people_rows(db, items, context=context)
    await hydrate_avatar_bindings(db, avatar_bindings)
    _set_review_server_timing(response, reminder_filter=filtered - started, reminder_count=counted - filtered,
                              reminder_page=assembled - counted, reminder_identity=perf_counter() - assembled)
    from app.performance.batch_reminders import can_submit_reminder

    return {"items": items, "total": len(rows), "can_remind": can_submit_reminder(context),
            "selectable_count": sum(row["selectable"] for row in rows), "page": page, "page_size": page_size}


@router.post("/project-management/reminder-requests", status_code=202)
async def project_management_reminder_request(
    payload: ReminderRequest,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.batch_reminders import accept_request, can_submit_reminder
    job_id = await accept_request(payload, context, db)
    if can_submit_reminder(context):
        try:
            from app.scheduler.engine import get_engine
            engine = get_engine()
            await engine.reload_job(job_id)
            engine.trigger_job_soon(job_id)
        except Exception:
            # Persisted enabled cron remains the recovery path when acceleration is unavailable.
            pass
    return {"code": 0, "success": True, "msg": "操作成功", "data": {"job_id": job_id}}


@router.get("/project-management/reminder-requests/{job_id}")
async def project_management_reminder_request_status(
    job_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.batch_reminders import KIND
    from app.scheduler.models import ScheduledJob
    job = await db.get(ScheduledJob, job_id)
    owner = (job.payload or {}).get("owner", {}) if job else {}
    if (job is None or job.kind != KIND or owner.get("subject_type") != context.subject_type
        or owner.get("subject_id") != context.subject_id or owner.get("switch_session_id") != context.switch_session_id
        or owner.get("operator_user_id") != context.operator_user_id):
        raise HTTPException(404, "REMINDER_REQUEST_NOT_FOUND")
    outcomes = (job.payload or {}).get("outcomes", [])
    if outcomes:
        from app.performance.batch_reminders import reminder_projects
        request = job.payload["request"]
        scoped = replace(context, management_role=owner.get("management_role"),
                         management_cycle_id=owner.get("management_cycle_id"), management_project_id=owner.get("management_project_id"))
        projects = await reminder_projects(request["cycle_id"], request.get("result_kind"), scoped, db)
        fixed = {item["project_id"]: item for item in job.payload["projects"]}
        limits = []
        for project, scope in projects:
            snapshot = fixed.get(project.id)
            if not snapshot:
                continue
            allowed = [PerformanceNodeTask.project_id == project.id,
                       PerformanceNodeTask.member_snapshot_id == snapshot["snapshot_id"],
                       PerformanceNodeTask.member_snapshot_id == _latest_member_snapshot_statement(project.id),
                       PerformanceNodeTask.target_employee_no.not_in(await excluded_employee_nos(db, scoped, project.cycle_ref))]
            for members in (scope, snapshot["employee_nos"]):
                if members is not None:
                    allowed.append(PerformanceNodeTask.target_employee_no.in_(members))
            limits.append(and_(*allowed))
        visible = set((await db.scalars(select(PerformanceNodeTask.id).where(or_(*limits),
            PerformanceNodeTask.id.in_([item["task_id"] for item in outcomes])))).all()) if limits else set()
        outcomes = [item for item in outcomes if item["task_id"] in visible]
    return {"job_id": job.id, "state": job.payload.get("state"),
        "counts": {state: sum(row["status"] == state for row in outcomes) for state in ("success", "failed", "skipped", "preview_only", "unknown")}}



async def _performance_task_reminder_message(task, project, node, actor, db, *, reminder_employee_no=None):
    member = await db.scalar(select(PerformanceProjectMember).where(
        PerformanceProjectMember.snapshot_id == task.member_snapshot_id,
        PerformanceProjectMember.employee_no == getattr(task, "target_employee_no", ""),
    ))
    cycle_ref = getattr(project, "cycle_ref", None)
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref)) if cycle_ref else None
    assessee_name = getattr(member, "display_name", None) or getattr(task, "target_employee_no", "")
    deadline = _task_window(SimpleNamespace(
        task_kind=getattr(task, "task_kind", None), phase_id=getattr(task, "phase_id", ""),
        available_at=getattr(task, "available_at", None), due_at=getattr(task, "due_at", None),
    ), SimpleNamespace(node_id=getattr(node, "node_id", ""), config=getattr(node, "config", {})),
        SimpleNamespace(settings=getattr(project, "settings", {})))[1]
    from app.performance.lifecycle_notifications import NoticePeople, bold_card_name, local_date, local_time

    values = {
        "title": f"{node.name}任务提醒",
        "description": "请尽快前往绩效系统完成该任务。",
        "stage_label": node.name, "stage_type": node.name,
        "deadline_at": deadline.isoformat() if deadline else None,
        "cycle_id": getattr(cycle, "id", None), "cycle_name": getattr(cycle, "name", "") or "",
        "cycle_start_at": cycle.start_at.isoformat() if getattr(cycle, "start_at", None) else None,
        "cycle_end_at": cycle.end_at.isoformat() if getattr(cycle, "end_at", None) else None,
        "reminder_name": actor.display_name if getattr(actor, "display_name", None) else getattr(actor, "effective_employee_no", None) or getattr(actor, "subject_id", ""), "assessee_name": assessee_name,
    }
    people = NoticePeople()
    reminder = people.name(reminder_employee_no, str(values["reminder_name"]))
    values["content"] = people.render("\n".join([
        values["description"], f"• {bold_card_name(node.name)}",
        f"截止时间：{local_time(deadline)}", f"评估周期：{values['cycle_name']}",
        f"周期范围：{local_date(getattr(cycle, 'start_at', None))} - {local_date(getattr(cycle, 'end_at', None))}",
        "", f"提醒人：{reminder}",
    ]))
    return values


async def _send_performance_task_reminder(task: PerformanceNodeTask, project: PerformanceProject, node: PerformanceProjectNodeSnapshot, actor: PerformanceAccessContext, db: AsyncSession) -> tuple[bool, str | None, int | None]:
    snapshot_people = select(PerformanceAuthorizationSnapshotPerson.employee_no).join(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
    ).where(PerformanceAuthorizationSnapshotPerson.employee_no == str(task.handler_ref),
            PerformanceProjectMemberSnapshot.project_id == project.id, PerformanceProjectMemberSnapshot.id == task.member_snapshot_id)
    from app.performance.lifecycle_notifications import PERFORMANCE_CARD_BUTTON, performance_notice_url, review_menu_path

    config = await performance_notification_config(db, task.handler_ref, snapshot_people=snapshot_people,
        message=MessageConfig(title_template="{{title}}", content_template="{{content}}"))
    if config is None:
        from app.integrations.feishu.notification_service import _global_delivery_mode
        failed = await _global_delivery_mode(db) == "normal"
        error = "TASK_HANDLER_IDENTITY_NOT_FOUND" if failed else "NOTIFICATION_PREVIEW_ONLY"
        message = {} if failed else await _performance_task_reminder_message(task, project, node, actor, db)
        log = FeishuNotificationLog(
            biz_type="performance_task_reminder", biz_id=str(task.id), is_test=not failed,
            message_format="markdown", title=message.get("title"), rendered_content=message.get("content"),
            receiver_snapshot=[{"employee_no": str(task.handler_ref), "identity_status": "unmapped"}],
            result_snapshot=[{"employee_no": str(task.handler_ref), "status": "resolve_error" if failed else "preview_only",
                              "delivery_state": "failed" if failed else "preview_only"}],
            status="failed" if failed else "skipped", success_count=0, failed_count=int(failed), error_message=error,
            triggered_by=int(actor.subject_id) if actor.subject_type != "EMPLOYEE" and str(actor.subject_id).isdigit() else None,
        )
        db.add(log)
        await db.flush()
        return False, error, log.id
    from sqlalchemy.exc import SQLAlchemyError
    from app.integrations.feishu.receiver_resolver import PerformanceEmployeeNotification
    from app.performance.auth_context import PerformanceIdentityMappingConflict, resolve_performance_employee_no

    reminder_employee_no = None
    if isinstance(config, PerformanceEmployeeNotification) and getattr(actor, "display_name", None):
        reminder_employee_no = getattr(actor, "effective_employee_no", None)
        if not reminder_employee_no and actor.subject_type == "PORTAL_USER" and not getattr(actor, "switch_session_id", None):
            try:
                async with db.begin_nested():
                    reminder_employee_no = await resolve_performance_employee_no(db, actor)
            except (PerformanceIdentityMappingConflict, SQLAlchemyError):
                reminder_employee_no = None
    message = await _performance_task_reminder_message(task, project, node, actor, db,
        reminder_employee_no=reminder_employee_no)
    url = performance_notice_url(review_menu_path(message["cycle_id"], project.id, getattr(node, "node_id", None)))
    config.card_button = CardButtonConfig(enabled=bool(url), text=PERFORMANCE_CARD_BUTTON, url=url or "")
    mentions = message["content"].mentions
    from app.performance.batch_reminders import reminder_scope
    reminder = (reminder_scope(project, node, task), getattr(task, 'skip_recently_reminded', True), getattr(task, 'reminder_job', None))
    result = await send_notification(
        config,
        {**message, "employee_no": task.target_employee_no, "project_id": project.id, "task_id": task.id, "project_name": project.name, "node_name": node.name},
        db,
        reminder=reminder,
        biz_type="performance_task_reminder",
        biz_id=str(task.id),
        triggered_by=int(actor.subject_id) if actor.subject_type != "EMPLOYEE" and str(actor.subject_id).isdigit() else None,
        **({"card_mentions": mentions} if mentions else {}),
    )
    for reason in ('RECENTLY_REMINDED', 'NOTIFICATION_PREVIEW_ONLY'):
        if reason in getattr(result, 'errors', []):
            return False, reason, result.log_id
    ok = result.status == "success" and result.success_count > 0
    return ok, None if ok else result.status, result.log_id


@router.post("/project-management/remind")
async def project_management_remind(
    payload: CycleReminderTasksPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    if payload.result_kind == "team" and not context.management_role:
        from app.performance.result_view_scope import TEAM_RESULT_KIND, resolve_result_view_scope
        result_scope = await resolve_result_view_scope(db, context, cycle_id=payload.cycle_id, kind=TEAM_RESULT_KIND)
        if not result_scope.scopes:
            raise HTTPException(status_code=403, detail="RESULT_VIEW_FORBIDDEN")
        projects = [(project, result_scope.scopes[project.id]) for project in result_scope.projects]
    else:
        projects = await _managed_completion_projects(payload.cycle_id, context, db)
    project_ids = {project.id for project, _scope in projects}
    scopes = {project.id: scope for project, scope in projects}
    snapshot_ids = {project.id: await db.scalar(select(_latest_member_snapshot_statement(project.id))) for project, _scope in projects}
    actor = await resolve_trusted_performance_actor(db, context)
    calibration = payload.node_key == "calibration"
    eligible_rows = await _completion_reminder_rows(payload.cycle_id, payload.node_key, context, db, department=payload.department, result_kind=payload.result_kind,
        **({"display_task_ids": set(), "candidate_task_ids": set(payload.task_ids)} if calibration else {}))
    eligible_ids = {row["task_id"] for row in eligible_rows if row["selectable"]}
    calibration_handlers = {row["task_id"]: row["eligible_handlers"] for row in eligible_rows} if calibration else {}
    task_ids = list(dict.fromkeys(payload.task_ids))
    from app.performance.batch_reminders import copy_reminder_log
    rows = (await db.execute(
        select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject)
        .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id)
        .join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id)
        .where(PerformanceNodeTask.revoked_at.is_(None), PerformanceNodeTask.id.in_(task_ids), PerformanceNodeTask.project_id.in_(project_ids))
    )).all()
    by_id = {task.id: (task, node, project) for task, node, project in rows}
    accepted: list[int] = []
    skipped: list[int] = []
    failed: list[int] = []
    preview: list[int] = []
    errors: list[dict] = []
    deliveries = {}
    for task_id in task_ids:
        item = by_id.get(task_id)
        if item is None:
            skipped.append(task_id)
            continue
        task, node, project = item
        scope = scopes[project.id]
        if (task_id not in eligible_ids or task.member_snapshot_id != snapshot_ids[project.id]
            or node.project_id != project.id or task.cycle_ref != project.cycle_ref
            or (scope is not None and task.target_employee_no not in scope)
            or (node.node_type == "calibration" and not calibration_task_scope(task, node))
            or _completion_node_key(node) != payload.node_key
            or (not calibration and (_task_completed(task) or task.status != "pending")) or not _task_is_available(task, node, project)):
            skipped.append(task_id)
            continue
        outcomes = []
        if node.node_type == "result_reconsideration" and not await _completion_reconsideration_valid(db, task, lock=True):
            skipped.append(task_id)
            continue
        for handler_ref in sorted(calibration_handlers[task_id] if calibration else await _task_handlers(db, task)):
            delivery_key = (project.id, node.id, handler_ref, getattr(task, "phase_id", ""))
            if delivery_key not in deliveries:
                notification_task = SimpleNamespace(id=task.id, handler_ref=handler_ref, member_snapshot_id=task.member_snapshot_id,
                    target_employee_no=task.target_employee_no, task_kind=getattr(task, "task_kind", node.node_type),
                    phase_id=getattr(task, "phase_id", ""), available_at=getattr(task, "available_at", None),
                    due_at=getattr(task, "due_at", None), skip_recently_reminded=payload.skip_recently_reminded)
                deliveries[delivery_key] = await _send_performance_task_reminder(notification_task, project, node, context, db)
            else:
                await copy_reminder_log(db, deliveries[delivery_key][2], [task_id])
            if deliveries[delivery_key][1] != 'RECENTLY_REMINDED':
                outcomes.append(deliveries[delivery_key])
        if not outcomes:
            skipped.append(task_id)
            continue
        ok = all(item[0] for item in outcomes)
        error = next((item[1] for item in outcomes if not item[0]), None)
        if ok:
            accepted.append(task_id)
            PerformanceAuditService(db).append_event(AuditEventInput(
                event_type="PERFORMANCE_TASK_REMINDER_REQUESTED",
                cycle_ref=project.cycle_ref,
                employee_no=task.target_employee_no,
                actor_type=actor.actor_type,
                actor_ref=actor.actor_ref,
                subject_type="PERFORMANCE_NODE_TASK",
                subject_ref=str(task.id),
                after_state={"action": "remind", "node_id": node.node_id, "delivery_status": "sent"},
            ))
        elif outcomes and all(item[0] or item[1] == "NOTIFICATION_PREVIEW_ONLY" for item in outcomes):
            preview.append(task_id)
        else:
            failed.append(task_id)
            errors.append({"task_id": task_id, "error": error or "NOTIFICATION_FAILED"})
    await db.commit()
    status_value = "preview_only" if preview and not accepted and not failed else "success" if accepted and not failed and not skipped else "partial_success" if accepted or preview else "failed"
    return {"accepted_task_ids": accepted, "skipped_task_ids": skipped, "failed_task_ids": failed, "preview_task_ids": preview, "delivery_status": status_value, "errors": errors}


async def _named_management_overview(cycle_id, project_id, context, db, *, include_statistics=True, filters=None):
    _enable_member_read_reuse(db)
    from app.performance.management_scope import management_projects
    access = await resolve_frontend_access(db, replace(context, management_role=None, management_project_id=None))
    cycles = [cycle_payload(cycle) for cycle in access.cycles]
    selected = cycle_id if isinstance(cycle_id, int) else context.management_cycle_id
    active_cycle = next((item for item in cycles if item["cycle_id"] == selected), None) if selected else (cycles[0] if cycles else None)
    if active_cycle is None:
        raise HTTPException(404, "CYCLE_NOT_FOUND")
    categories = []
    by_role = {}
    for role, label in (("hrbp", "HRBP"), ("project_admin", "项目管理员")):
        role_context = replace(context, management_role=role, management_cycle_id=active_cycle["cycle_id"], management_project_id=None)
        try:
            permitted = await management_projects(active_cycle["cycle_id"], role_context, db)
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            continue
        by_role[role] = permitted
        categories.append({"key": role, "label": label, "projects": sorted([
            {"project_id": project.id, "project_name": project.name, "project_ref": project.project_ref, "status": project.status}
            for project, _scope in permitted], key=lambda item: item["project_name"])})
    role = context.management_role or next(iter(by_role), None)
    if role not in by_role:
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    selected_project = project_id if isinstance(project_id, int) else context.management_project_id
    content_context = replace(context, management_role=role, management_cycle_id=active_cycle["cycle_id"], management_project_id=selected_project)
    permitted = await management_projects(active_cycle["cycle_id"], content_context, db)
    if not include_statistics:
        return {"cycles": cycles, "active_cycle": active_cycle, "categories": categories, "active_role": role,
            "projects": next(item["projects"] for item in categories if item["key"] == role),
            "completion_nodes": [],
            "hrbp_scope": sorted(project.project_ref for project, scope in by_role[role] if role == "hrbp"),
            "category": dict(_PROJECT_MANAGEMENT_CATEGORY)}
    scopes, active_projects = {}, []
    for project, _scope in permitted:
        try:
            scopes[project.id] = await _project_data_scope(content_context, project, db, "performance.frontend.progress")
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            continue
        active_projects.append(project)
    overview_cycle = await db.get(PerformanceCycle, active_cycle["cycle_id"])
    scope_map = {project.id: scope for project, scope in permitted}
    matches = await _overview_filter_matches(active_cycle["cycle_id"], (overview_cycle, [project for project, _scope in permitted], scope_map), content_context, db, filters)
    if matches is not None:
        scopes = {project_id: matches.get(project_id, set()) if scope is None else scope & matches.get(project_id, set())
                  for project_id, scope in scopes.items()}
    completion_nodes = await _project_completion_nodes(active_projects, db, scopes=scopes) if active_projects else []
    opening_rows = await _visible_opening_members(db, active_cycle["cycle_id"], context)
    opening_rows = await _filter_member_pairs(matches, opening_rows)
    allowed_ids = {project.id for project, _scope in permitted}
    opening_rows = [(project, member) for project, member in opening_rows if project.id in allowed_ids]
    opening_projects = list({project.id: project for project, _member in opening_rows}.values())
    grants = await _opening_access_grants(db, content_context, opening_projects)
    eligible, _reasons = await _result_opening_candidates(opening_rows, grants, db)
    result_scopes = {project_id: None if scope is None else set(scope) for project_id, scope in scopes.items()}
    for project, member in opening_rows:
        if _result_opening_scope(content_context, grants, project, member):
            if project.id not in result_scopes:
                result_scopes[project.id] = set()
            if result_scopes[project.id] is not None:
                result_scopes[project.id].add(member.employee_no)
    result_projects = [project for project in opening_projects if project.id in result_scopes]
    if result_projects:
        result_nodes = await _project_completion_nodes(result_projects, db, scopes=result_scopes)
        result_node = next(item for item in result_nodes if item["key"] == "view-result")
        completion_nodes = [item for item in completion_nodes if item["key"] != "view-result"] + [result_node]
        order = {key: index for index, (key, _title) in enumerate(_COMPLETION_NODE_DEFINITIONS)}
        completion_nodes.sort(key=lambda item: order[item["key"]])
    result_node = next((item for item in completion_nodes if item["key"] == "view-result"), None)
    if result_node is not None:
        result_node.update(openable_count=len(eligible), can_open_result=bool(eligible))
    return {"cycles": cycles, "active_cycle": active_cycle, "categories": categories, "active_role": role,
        "projects": next(item["projects"] for item in categories if item["key"] == role),
        "completion_nodes": completion_nodes,
        "hrbp_scope": sorted(project.project_ref for project, scope in by_role[role] if role == "hrbp"),
        "category": dict(_PROJECT_MANAGEMENT_CATEGORY)}


@router.get("/project-management/overview")
async def project_management_overview(
    cycle_id: int | None = Query(default=None, ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    project_id: int | None = None,
    include_statistics: bool = True,
    filters: str | None = None,
):
    if context.management_role:
        return await _named_management_overview(cycle_id, project_id, context, db, include_statistics=include_statistics, filters=filters)
    access = await resolve_frontend_access(db, context)
    if context.management_role or project_id is not None or getattr(access, "management_projects_by_role", {}):
        return await _named_management_overview(cycle_id, project_id, context, db, include_statistics=include_statistics, filters=filters)
    cycles = [cycle_payload(cycle) for cycle in access.cycles]
    active_cycle = next((item for item in cycles if item["cycle_id"] == cycle_id), None) if cycle_id is not None else (cycles[0] if cycles else None)
    if cycle_id is not None and active_cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CYCLE_NOT_FOUND")
    if active_cycle is None:
        return {"cycles": [], "active_cycle": None, "projects": [], "completion_nodes": [], "hrbp_scope": [], "category": dict(_PROJECT_MANAGEMENT_CATEGORY)}
    managed = [(project, cycle) for project, cycle in access.manage_projects if cycle.id == active_cycle["cycle_id"]]
    active_ref = next(cycle.cycle_ref for cycle in access.cycles if cycle.id == active_cycle["cycle_id"])
    if active_ref not in access.manageable_cycle_refs:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="CYCLE_NOT_FOUND")
    visible_scopes = {project.id: await _project_data_scope(context, project, db, "performance.frontend.progress")
                      for project, _cycle in managed if "performance.frontend.progress" in access.management_features.get(project.id, set())}
    scopes = visible_scopes
    overview_cycle = next(cycle for cycle in access.cycles if cycle.id == active_cycle["cycle_id"])
    matches = await _overview_filter_matches(active_cycle["cycle_id"], (overview_cycle, [project for project, _cycle in managed if project.id in visible_scopes], visible_scopes), context, db, filters)
    if matches is not None:
        scopes = {project_id: matches.get(project_id, set()) if scope is None else scope & matches.get(project_id, set()) for project_id, scope in scopes.items()}
    projects = [{
        "project_id": project.id,
        "project_name": project.name,
        "project_ref": project.project_ref,
        "status": project.status,
    } for project, _cycle in managed]
    projects.sort(key=lambda item: item["project_name"])
    if not include_statistics:
        return {"cycles": cycles, "active_cycle": active_cycle, "projects": projects, "completion_nodes": [],
            "hrbp_scope": sorted(project.project_ref for project, _cycle in managed if access.management_scopes.get(project.id) is not None),
            "category": dict(_PROJECT_MANAGEMENT_CATEGORY)}
    active_projects = [project for project, _cycle in managed if project.id in scopes]
    completion_nodes = await _project_completion_nodes(active_projects, db, scopes=scopes) if active_projects else []
    opening_rows = await _visible_opening_members(db, active_cycle["cycle_id"], context)
    opening_rows = await _filter_member_pairs(matches, opening_rows)
    opening_projects = list({project.id: project for project, _member in opening_rows}.values())
    opening_grants = await _opening_access_grants(db, context, opening_projects)
    opening_eligible, _reasons = await _result_opening_candidates(opening_rows, opening_grants, db)
    result_scopes = {project_id: None if scope is None else set(scope) for project_id, scope in scopes.items()}
    for project, member in opening_rows:
        if not _result_opening_scope(context, opening_grants, project, member):
            continue
        if project.id not in result_scopes:
            result_scopes[project.id] = set()
        if result_scopes[project.id] is not None:
            result_scopes[project.id].add(member.employee_no)
    result_projects = [project for project in opening_projects if project.id in result_scopes]
    if result_projects:
        result_nodes = await _project_completion_nodes(result_projects, db, scopes=result_scopes)
        result_node = next(item for item in result_nodes if item["key"] == "view-result")
        completion_nodes = [item for item in completion_nodes if item["key"] != "view-result"]
        completion_nodes.append(result_node)
        order = {key: index for index, (key, _title) in enumerate(_COMPLETION_NODE_DEFINITIONS)}
        completion_nodes.sort(key=lambda item: order[item["key"]])
    else:
        result_node = next((item for item in completion_nodes if item["key"] == "view-result"), None)
    if result_node is not None:
        result_node["openable_count"] = len(opening_eligible)
        result_node["can_open_result"] = bool(opening_eligible)
    hrbp_scope = sorted(project.project_ref for project, _cycle in managed if access.management_scopes.get(project.id) is not None)
    return {
        "cycles": cycles,
        "active_cycle": active_cycle,
        "projects": projects,
        "completion_nodes": completion_nodes,
        "hrbp_scope": hrbp_scope,
        "category": dict(_PROJECT_MANAGEMENT_CATEGORY),
    }


@router.get("/project-management/department-completion")
async def project_management_department_completion(
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    filters: str | None = None,
):
    result_kind = result_kind if result_kind in {"team", "focus"} else None
    if result_kind is not None:
        scope = await _result_view_scope(result_kind, cycle_id, context, db)
        if filters:
            (_cycle, projects, scopes), _, _ = await _filtered_authorized_scope((scope.cycle, scope.projects, scope.scopes), context, db, filters, readonly=True, overview=True)
            projects_pairs = [(project, scopes[project.id]) for project in projects]
        else:
            projects_pairs = [(project, scope.scopes[project.id]) for project in scope.projects]
    else:
        projects_pairs = await _managed_completion_projects(cycle_id, context, db)
        if filters:
            cycle = await db.get(PerformanceCycle, cycle_id)
            (_cycle, projects, scopes), _, _ = await _filtered_authorized_scope((cycle, [project for project, _scope in projects_pairs], {project.id: scope for project, scope in projects_pairs}), context, db, filters, readonly=True, overview=True, management_mode="overview")
            projects_pairs = [(project, scopes[project.id]) for project in projects]
    return await _department_completion_rows(projects_pairs, db, allowed_keys=_TEAM_COMPLETION_NODE_KEYS if result_kind is not None else None)


async def _department_completion_rows(projects, db, *, allowed_keys=None):
    totals = {}
    titles = {}
    for project, scope in projects:
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        if snapshot_id is None:
            continue
        members = list((await db.execute(select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == snapshot_id))).scalars().all())
        if scope is not None:
            members = [member for member in members if member.employee_no in scope]
        departments = {}
        for member in members:
            parts = [str(value) for key in ("company_org", "department", "department_2", "department_3", "department_4", "department_5") if (value := getattr(member, key, None))] or ["未分配部门"]
            for depth in range(1, len(parts) + 1):
                departments.setdefault(tuple(parts[:depth]), set()).add(member.employee_no)
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(PerformanceProjectNodeSnapshot.project_id == project.id).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
        tasks = list((await db.execute(select(PerformanceNodeTask).where(PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.member_snapshot_id == snapshot_id))).scalars().all())
        opened = set((await db.execute(select(PerformanceResultOpening.employee_no).where(PerformanceResultOpening.project_id == project.id))).scalars().all())
        calibration_grants = await _calibration_progress_grants(db, [snapshot_id]) if (allowed_keys is None or "calibration" in allowed_keys) and any(node.node_type == "calibration" for node in nodes) else {}
        paths_by_employee = {}
        for path, employee_nos in departments.items():
            for employee_no in employee_nos:
                paths_by_employee.setdefault(employee_no, []).append(path)
        tasks_by_department_node = {}
        for task in tasks:
            for path in paths_by_employee.get(task.target_employee_no, []):
                tasks_by_department_node.setdefault((path, task.node_snapshot_id), []).append(task)
        for node in nodes:
            key = _completion_node_key(node)
            if key is None or allowed_keys is not None and key not in allowed_keys:
                continue
            titles.setdefault(key, node.name)
            for path, employee_nos in departments.items():
                target = totals.setdefault(path, {}).setdefault(key, [0, 0])
                if node.node_type == "result_view":
                    completed, total = len(opened & employee_nos), len(employee_nos)
                elif node.node_type == "calibration":
                    completed, total, _ = calibration_management_progress(project, node, tasks_by_department_node.get((path, node.id), []), calibration_grants)
                else:
                    completed, total = _completion_task_counts(tasks_by_department_node.get((path, node.id), []))
                target[0] += completed
                target[1] += total
    children_by_parent = {}
    for path in sorted(totals):
        children_by_parent.setdefault(path[:-1], []).append(path)
    def make_row(path):
        metrics = {}
        for key in titles:
            completed, total = totals[path].get(key, [0, 0])
            metrics[key] = {"completed_count": completed, "total_count": total, "completion_rate": round(completed * 100 / total, 2) if total else 0}
        return {"id": "/".join(path), "department": path[-1], "metrics": metrics, "children": [make_row(child) for child in children_by_parent.get(path, [])]}
    return {
        "columns": [{"key": key, "title": titles[key]} for key, _title in _COMPLETION_NODE_DEFINITIONS if key in titles],
        "rows": [make_row(path) for path in sorted(totals) if len(path) == 1],
    }


async def _task_authorization_projects(cycle_id, context, db, function_key):
    if context.management_role:
        from app.performance.management_scope import management_projects
        return await management_projects(cycle_id, context, db, ("performance.frontend.progress", "performance.frontend.data-view", function_key))
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")
    projects = list((await db.execute(select(PerformanceProject).where(
        PerformanceProject.cycle_ref == cycle.cycle_ref,
        PerformanceProject.status == PROJECT_STATUS_STARTED,
    ))).scalars().all())
    result = []
    for project in projects:
        try:
            scope = await _task_authorization_view_scope(context, project, db, function_key)
        except HTTPException as exc:
            if exc.status_code == 403:
                continue
            raise
        result.append((project, scope))
    if not result:
        raise HTTPException(status_code=403, detail="TASK_AUTHORIZATION_FORBIDDEN")
    return result


async def _can_revoke_management_authorization(context, project, record, db):
    node = await db.scalar(select(PerformanceProjectNodeSnapshot).join(
        PerformanceNodeTask, PerformanceNodeTask.node_snapshot_id == PerformanceProjectNodeSnapshot.id,
    ).where(PerformanceNodeTask.id == record.task_id))
    if node is None:
        return False
    try:
        scope = await _task_management_scope(context, project, db, _task_authorization_key(node))
        return scope is None or record.task_id is not None and await db.scalar(select(PerformanceNodeTask.target_employee_no).where(PerformanceNodeTask.id == record.task_id)) in scope
    except HTTPException as exc:
        if exc.status_code == 403:
            return False
        raise


def _group_task_authorization_records(records, active_batch_members):
    batches = {}
    result = []
    for record in records:
        batch_id = record.get("batch_id")
        if batch_id:
            batches.setdefault(batch_id, []).append(record)
        else:
            result.append(record)
    for batch_id, members in batches.items():
        ordered = sorted(members, key=lambda row: row["submitted_at"])
        people = {}
        for row in ordered:
            if row["reviewee_employee_nos"] and row["reviewees"]:
                people.setdefault(row["reviewee_employee_nos"][0], row["reviewees"][0])
        active_ids = active_batch_members.get(batch_id, set())
        allowed_ids = {row["authorization_id"] for row in ordered if row["can_revoke"]}
        grouped = {key: value for key, value in ordered[0].items() if key not in {"project_id", "task_id", "authorization_id"}}
        grouped.update(
            id=batch_id,
            status=next((row["status"] for row in ordered if row["status"] != "已撤销"), "已撤销"),
            reviewees=list(people.values()), reviewee_employee_nos=list(people),
            stages=list(dict.fromkeys(stage for row in ordered for stage in row["stages"])),
            can_revoke=bool(active_ids) and active_ids == allowed_ids,
        )
        result.append(grouped)
    return sorted(result, key=lambda row: row["submitted_at"], reverse=True)


@router.get("/project-management/authorization-records")
async def project_management_authorization_records(
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    from_ids: Annotated[list[str] | None, Query()] = None,
    to_ids: Annotated[list[str] | None, Query()] = None,
    reviewee_user_ids: Annotated[list[str] | None, Query()] = None,
    authorization_status: Annotated[Literal["authorized", "transferred", "revoked"] | None, Query()] = None,
):
    for values in (from_ids, to_ids, reviewee_user_ids):
        if values and (len(values) > 200 or any(not value.strip() or len(value) > 64 for value in values)):
            raise HTTPException(status_code=422, detail="INVALID_FILTER_PEOPLE")
    from_ids = {value.strip() for value in from_ids} if from_ids else set()
    to_ids = {value.strip() for value in to_ids} if to_ids else set()
    reviewee_ids = {value.strip() for value in reviewee_user_ids} if reviewee_user_ids else set()
    status_label = {"authorized": "已授权", "transferred": "已转交", "revoked": "已撤销"}.get(authorization_status)
    projects = await _task_authorization_projects(cycle_id, context, db, TASK_EVALUATION_AUTHORIZATION_KEY)
    result = {"cycle_id": cycle_id, "authorization_records": [], "transfer_records": []}
    for project, scope in projects:
        events = list((await db.execute(select(PerformanceAuditEvent).where(
            PerformanceAuditEvent.cycle_ref == project.cycle_ref,
            PerformanceAuditEvent.subject_type == "PERFORMANCE_NODE_TASK",
            PerformanceAuditEvent.event_type.in_(["PERFORMANCE_TASK_AUTHORIZED", "PERFORMANCE_TASK_TRANSFERRED", "PERFORMANCE_TASK_AUTHORIZATION_REVOKED"]),
        ).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc()))).scalars().all())
        task_ids = {int(event.subject_ref) for event in events if str(event.subject_ref).isdigit()
                    and (event.after_state or {}).get("project_id") == project.id
                    and (scope is None or event.employee_no in scope)}
        names_statement = select(PerformanceNodeTask.id, PerformanceProjectMember.display_name).join(
            PerformanceProjectMember, and_(
                PerformanceProjectMember.snapshot_id == PerformanceNodeTask.member_snapshot_id,
                PerformanceProjectMember.employee_no == PerformanceNodeTask.target_employee_no,
            ),
        ).where(PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.id.in_(task_ids))
        if scope is not None:
            names_statement = names_statement.where(PerformanceNodeTask.target_employee_no.in_(scope))
        reviewee_names = dict((await db.execute(names_statement)).all()) if task_ids else {}
        revoked = set()
        for event in events:
            state = event.after_state or {}
            if state.get("project_id") != project.id or (scope is not None and event.employee_no not in scope):
                continue
            task_node = await db.scalar(select(PerformanceProjectNodeSnapshot).join(
                PerformanceNodeTask, PerformanceNodeTask.node_snapshot_id == PerformanceProjectNodeSnapshot.id,
            ).where(PerformanceNodeTask.id == int(event.subject_ref))) if str(event.subject_ref).isdigit() else None
            if task_node is None or task_node.node_type == "calibration":
                continue
            try:
                event_scope = await _task_authorization_view_scope(context, project, db, _task_authorization_key(task_node))
            except HTTPException as exc:
                if exc.status_code == 403:
                    continue
                raise
            if event_scope is not None and event.employee_no not in event_scope:
                continue
            record_id = str(state.get("authorization_id") or event.id)
            persisted = await db.get(PerformanceNodeTaskAuthorization, int(record_id)) if state.get("authorization_id") and str(record_id).isdigit() else None
            if event.event_type == "PERFORMANCE_TASK_AUTHORIZATION_REVOKED":
                revoked.add(record_id)
                continue
            transfer = event.event_type == "PERFORMANCE_TASK_TRANSFERRED"
            reviewees = ([event.employee_no] if event.employee_no else []) if scope is not None else state.get("reviewee_names") or ([event.employee_no] if event.employee_no else [])
            reviewee_name = reviewee_names.get(int(event.subject_ref))
            if reviewee_name:
                reviewees = [reviewee_name]
            batch_id = (getattr(persisted, "authorization_settings", None) or {}).get("batch_id")
            actor_type, actor_ref = getattr(event, "actor_type", None), event.actor_ref
            if "identity_switch" in state:
                switch = state["identity_switch"]
                switch = switch if isinstance(switch, dict) else {}
                actor_type, actor_ref = switch.get("business_actor_type"), switch.get("business_actor_ref")
            result["transfer_records" if transfer else "authorization_records"].append({
                **({"batch_id": batch_id} if batch_id else {}),
                "id": str(event.id), "initiator": state.get("initiator_name") or actor_ref,
                "status": "已撤销" if record_id in revoked or (persisted and persisted.status != "ACTIVE") else "已转交" if transfer else "已授权",
                "authorized_person": state.get("recipient_name") or state.get("recipient_ref"),
                "initiator_employee_no": (actor_ref or "") if actor_type == "EMPLOYEE" else "",
                "initiator_avatar_key": creator_avatar_key(actor_type, actor_ref),
                "authorized_person_employee_no": state.get("recipient_employee_no") or state.get("recipient_ref") or "",
                "authorized_person_avatar_key": state.get("recipient_employee_no") or getattr(persisted, "recipient_employee_no", None),
                "reviewee_employee_nos": [event.employee_no] if event.employee_no else [],
                "stages": state.get("stage_names") or [],
                "reviewees": reviewees,
                "submitted_at": event.event_at, "can_revoke": bool(persisted and persisted.status == "ACTIVE" and await _can_revoke_management_authorization(context, project, persisted, db)),
                "authorization_id": persisted.id if persisted else None, "task_id": int(event.subject_ref) if str(getattr(event, "subject_ref", "")).isdigit() else None, "project_id": project.id,
            })
    batch_ids = {row["batch_id"] for key in ("authorization_records", "transfer_records") for row in result[key] if "batch_id" in row}
    if batch_ids:
        cycle_refs = {project.cycle_ref for project, _scope in projects}
        batch_key = PerformanceNodeTaskAuthorization.authorization_settings["batch_id"].astext
        active_batch_members = {}
        for batch_id, authorization_id in (await db.execute(select(batch_key, PerformanceNodeTaskAuthorization.id).where(
            PerformanceNodeTaskAuthorization.cycle_ref.in_(cycle_refs),
            batch_key.in_(batch_ids), PerformanceNodeTaskAuthorization.status == "ACTIVE",
        ))).all():
            active_batch_members.setdefault(batch_id, set()).add(authorization_id)
        for key in ("authorization_records", "transfer_records"):
            result[key] = _group_task_authorization_records(result[key], active_batch_members)
    if from_ids or to_ids or reviewee_ids or status_label:
        def matches(record):
            if from_ids and record["initiator_employee_no"] not in from_ids:
                return False
            if to_ids and record["authorized_person_employee_no"] not in to_ids:
                return False
            if reviewee_ids and not reviewee_ids.intersection(record["reviewee_employee_nos"]):
                return False
            return not status_label or record["status"] == status_label
        result["authorization_records"] = [record for record in result["authorization_records"] if matches(record)]
        result["transfer_records"] = [record for record in result["transfer_records"] if matches(record)]
    avatar_bindings = []
    for collection in (result["authorization_records"], result["transfer_records"]):
        for record in collection:
            record.pop("initiator_employee_no", None)
            record.pop("authorized_person_employee_no", None)
            avatar_bindings.append((record, record.pop("initiator_avatar_key"), "initiator_"))
            avatar_bindings.append((record, record.pop("authorized_person_avatar_key"), "authorized_person_"))
            employee_nos = record.pop("reviewee_employee_nos")
            if employee_nos and len(employee_nos) == len(record["reviewees"]):
                avatars = [{} for _ in employee_nos]
                record["reviewee_avatars"] = avatars
                avatar_bindings.extend((avatar, employee_no, "") for avatar, employee_no in zip(avatars, employee_nos))
    await hydrate_avatar_bindings(db, avatar_bindings)
    return result


class AuthorizationEmployeeOption(PersonAvatarFields):
    value: str
    label: str
    sub_label: str | None = None


class AuthorizationEmployeeOptions(BaseModel):
    items: list[AuthorizationEmployeeOption]


@router.get("/project-management/authorization-records/employee-options", response_model=AuthorizationEmployeeOptions)
async def project_management_authorization_employee_options(
    cycle_id: int = Query(..., ge=1),
    keyword: str = Query(default="", max_length=128),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    projects = await _task_authorization_projects(cycle_id, context, db, TASK_EVALUATION_AUTHORIZATION_KEY)
    needle = keyword.strip().casefold()
    if not needle:
        return AuthorizationEmployeeOptions(items=[])
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")
    snapshot = await db.scalar(select(PerformanceAuthorizationSnapshot).where(PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref))
    if snapshot is None:
        raise HTTPException(status_code=404, detail="CYCLE_SNAPSHOT_NOT_FOUND")
    scopes = [scope for _project, scope in projects]
    allowed = None if any(scope is None for scope in scopes) else set().union(*scopes) if scopes else set()
    if allowed is not None and not allowed:
        return AuthorizationEmployeeOptions(items=[])
    statement = select(PerformanceAuthorizationSnapshotPerson).where(PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id)
    if allowed is not None:
        statement = statement.where(PerformanceAuthorizationSnapshotPerson.employee_no.in_(allowed))
    statement = statement.where(or_(
        func.lower(PerformanceAuthorizationSnapshotPerson.display_name).contains(needle, autoescape=True),
        func.lower(PerformanceAuthorizationSnapshotPerson.employee_no).contains(needle, autoescape=True),
        func.lower(PerformanceAuthorizationSnapshotPerson.department).contains(needle, autoescape=True),
        func.lower(PerformanceAuthorizationSnapshotPerson.organization_ref).contains(needle, autoescape=True),
    )).order_by(PerformanceAuthorizationSnapshotPerson.display_name, PerformanceAuthorizationSnapshotPerson.employee_no).limit(50)
    people = list((await db.execute(statement)).scalars().all())
    items = [AuthorizationEmployeeOption(value=person.employee_no, label=person.display_name or person.employee_no, sub_label=person.organization_ref or person.department or None)
             for person in people]
    await hydrate_avatar_rows(db, items, id_field="value")
    return AuthorizationEmployeeOptions(items=items)


async def _first_started_calibration_project(projects, db):
    if len(projects) < 2:
        return projects
    starts = (await db.execute(select(
        PerformanceAuditEvent.subject_ref, func.min(PerformanceAuditEvent.event_at),
    ).where(
        PerformanceAuditEvent.event_type == "PERFORMANCE_PROJECT_STARTED",
        PerformanceAuditEvent.subject_type == "PERFORMANCE_PROJECT",
        PerformanceAuditEvent.cycle_ref == projects[0][0].cycle_ref,
        PerformanceAuditEvent.subject_ref.in_([project.project_ref for project, _scope in projects]),
    ).group_by(PerformanceAuditEvent.subject_ref))).all()
    started = dict(starts)
    return [min(projects, key=lambda item: (item[0].project_ref not in started, started.get(item[0].project_ref, datetime.max.replace(tzinfo=UTC)), item[0].id))]


def _calibration_rule_task_groups(node, tasks, scope):
    phases = {phase["phase_id"]: phase for phase in ((node.config or {}).get("calibration") or {}).get("phases", [])}
    grouped = {}
    for task in tasks:
        if (scope is not None and task.target_employee_no not in scope) or not calibration_task_scope(task, node):
            continue
        phase = phases.get(task.phase_id, {})
        rule_ids = [rule["rule_id"] for rule in _calibration_source_rules(phase, [task])]
        for rule_id in rule_ids or [None]:
            grouped.setdefault((task.phase_id, task.handler_ref, rule_id), []).append(task)
    return grouped


def _calibration_source_rules(phase, tasks):
    keys = {(task.handler_ref, task.target_employee_no) for task in tasks}
    assignments = [item for item in phase.get("assignments") or [] if (item.get("handler_ref"), item.get("employee_no")) in keys]
    rule_ids = {rule_id for item in assignments for rule_id in item.get("source_rule_ids") or []}
    return [deepcopy({**source["rule"], "rule_id": source["rule_id"]}) for source in phase.get("rule_sources") or []
            if source.get("rule_id") in rule_ids and source.get("rule")]


def _calibration_scope_label(rules):
    relations = {"ALL_SUBORDINATES": "全部下级", "DIRECT_SUBORDINATES": "直属下级", "INDIRECT_SUBORDINATES": "间接下级"}
    fields = {"department": "部门", "employee": "人员", "hire_date": "入职日期", "calibrator_relation": "校准人关系"}
    operators = {"INCLUDE": "包含", "EXCLUDE": "不包含", "before": "早于", "not_before": "不早于", "after": "晚于", "not_after": "不晚于"}
    summaries = []
    for rule in rules:
        if rule.get("scope") == "PROJECT_ALL":
            summary = "项目全员"
        else:
            groups = []
            for group in rule.get("scope_groups") or []:
                conditions = []
                for condition in group.get("conditions") or []:
                    values = "、".join(relations.get(value, value) for value in condition.get("values") or [])
                    if condition.get("field") == "calibrator_relation" and condition.get("operator") == "INCLUDE":
                        conditions.append(values)
                    else:
                        conditions.append(f"{fields.get(condition.get('field'), condition.get('field'))}{operators.get(condition.get('operator'), condition.get('operator'))}{values}")
                groups.append(" 且 ".join(conditions))
            summary = " 或 ".join(f"（{group}）" if len(groups) > 1 else group for group in groups)
        if summary and summary not in summaries:
            summaries.append(summary)
    return " 或 ".join(f"（{summary}）" if len(summaries) > 1 else summary for summary in summaries) or "已冻结的校准范围"


def _calibration_rule_origins(events, node_id, phase_id, rule_ids):
    def ids(state):
        flow = (state or {}).get("flow_settings") or {}
        calibration = ((flow.get("node_settings") or {}).get(node_id) or {}).get("calibration") or {}
        return {rule.get("rule_id") for phase in calibration.get("phases") or [] if phase.get("phase_id") == phase_id for rule in phase.get("rules") or []}
    origins = {}
    for event in sorted(events, key=lambda event: (event.event_at, event.id)):
        before, after = event.before_state or {}, event.after_state or {}
        if event.event_type == "PERFORMANCE_PROJECT_STARTED":
            added = ids(after)
        elif (event.event_type == "PERFORMANCE_PROJECT_UPDATED" and before.get("status") == after.get("status") == PROJECT_STATUS_STARTED
              and isinstance(before.get("flow_settings"), dict) and isinstance(after.get("flow_settings"), dict)):
            added = ids(after) - ids(before)
        else:
            continue
        for rule_id in added & set(rule_ids):
            origins.setdefault(rule_id, event)
    return origins


def _calibration_delegation_groups(records):
    def frozen(value):
        if isinstance(value, dict):
            return tuple((key, frozen(item)) for key, item in sorted(value.items()))
        if isinstance(value, list):
            return tuple(frozen(item) for item in value)
        return value
    by_id = {record.id: record for record in records if record.status == "ACTIVE" and record.authorization_type == "AUTHORIZE"}
    def effective(record):
        visited = {record.id}
        current = record
        while (current.authorization_settings or {}).get("parent_authorization_id") is not None:
            parent_id = current.authorization_settings["parent_authorization_id"]
            parent = by_id.get(parent_id)
            if parent is None or parent_id in visited or parent.task_id != record.task_id:
                return False
            visited.add(parent_id)
            current = parent
        return True
    active = [record for record in by_id.values() if effective(record)]
    keys = {}
    def group_key(record):
        if record.id not in keys:
            settings = {key: value for key, value in (record.authorization_settings or {}).items() if key not in {"idempotency_key", "parent_authorization_id", "notification_status", "notify_original", "calibration_completed_at", "calibration_completed_by", "revoke_notification_status"}}
            parent_id = (record.authorization_settings or {}).get("parent_authorization_id")
            parent_key = group_key(by_id[parent_id]) if parent_id is not None else None
            keys[record.id] = (parent_key, record.recipient_employee_no, record.grantor_employee_no, frozen(settings), getattr(record, "batch_id", None), record.read_only)
        return keys[record.id]
    def order(record):
        created_at = getattr(record, "created_at", None)
        return (created_at.timestamp() if created_at is not None else float("-inf"), record.id)
    groups = {}
    for record in sorted(active, key=order):
        groups.setdefault(group_key(record), []).append(record)
    children = {}
    for key in groups:
        children.setdefault(key[0], []).append(key)
    ordered = []
    pending = list(reversed(children.get(None, [])))
    while pending:
        key = pending.pop()
        ordered.append(groups[key])
        pending.extend(reversed(children.get(key, [])))
    return active, ordered


def _calibration_people_groups(people):
    groups = {}
    by_employee = {person["employee_no"]: person for person in people}
    for person in people:
        supervisor = person.get("direct_supervisor_employee_no")
        key = supervisor or ""
        if key not in groups:
            parent = by_employee.get(supervisor, {}).get("direct_supervisor_employee_no")
            groups[key] = {"id": key, "parent_id": parent, "label": person.get("direct_supervisor_name") or "未分配上级", "employee_nos": []}
        if person["employee_no"] not in groups[key]["employee_nos"]:
            groups[key]["employee_nos"].append(person["employee_no"])
    for group in groups.values():
        if group["parent_id"] not in groups or group["parent_id"] == group["id"]:
            group["parent_id"] = None
    return sorted(groups.values(), key=lambda group: (not bool(group["id"]), group["label"].casefold(), group["id"]))


@router.get("/project-management/calibration-authorization")
async def project_management_calibration_authorization(
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.calibration_workspace_service import rule_completed
    trace_stage("scope")
    projects = await _task_authorization_projects(cycle_id, context, db, TASK_CALIBRATION_AUTHORIZATION_KEY)
    projects = await _first_started_calibration_project(projects, db)
    items = []
    avatar_bindings = []
    stage_start: datetime | None = None
    stage_end: datetime | None = None
    template_ids = {int(project.settings.get("template_id")) for project, _scope in projects if str((project.settings or {}).get("template_id") or "").isdigit()}
    assessment_names_by_template = {}
    if template_ids:
        workflows = (await db.execute(select(PerformanceTemplateWorkflow).where(PerformanceTemplateWorkflow.template_id.in_(template_ids)))).scalars().all()
        from app.performance.project_service import distribution_assessment_options
        for workflow in workflows:
            options = distribution_assessment_options(list(workflow.nodes or []), list(workflow.content_library or []))
            assessment_names_by_template[str(workflow.template_id)] = {option["id"]: option["label"] for option in options}
    from app.performance.calibration_service import visible_calibration_rule
    for project, scope in projects:
        excluded = await excluded_employee_nos(db, context, project.cycle_ref)
        operation_scope = await _task_management_scope_or_empty(context, project, db, TASK_CALIBRATION_AUTHORIZATION_KEY)
        flow = ((project.settings or {}).get("flow_settings") or {}) if project else {}
        assessment_names = assessment_names_by_template.get(str((project.settings or {}).get("template_id") or ""), {})
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        if snapshot_id is None:
            continue
        snapshot = await db.get(PerformanceProjectMemberSnapshot, snapshot_id)
        people = list((await db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
        ))).scalars().all())
        names = {person.employee_no: person.display_name for person in people}
        people_by_no = {person.employee_no: person for person in people}
        visibility_rules = await load_subject_visibility_rules(db)
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
        events = list((await db.execute(select(PerformanceAuditEvent).where(
            PerformanceAuditEvent.cycle_ref == project.cycle_ref,
            PerformanceAuditEvent.subject_type == "PERFORMANCE_PROJECT",
            PerformanceAuditEvent.subject_ref == project.project_ref,
            PerformanceAuditEvent.event_type.in_(["PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_PROJECT_UPDATED"]),
        ).order_by(PerformanceAuditEvent.event_at, PerformanceAuditEvent.id))).scalars().all())
        portal_ids = {int(event.actor_ref) for event in events if event.actor_type == "PORTAL_USER" and str(event.actor_ref).isdigit()}
        users = {user.id: user.display_name for user in (await db.execute(select(User).where(User.id.in_(portal_ids)))).scalars().all()} if portal_ids else {}
        task_people = {}
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
            PerformanceProjectNodeSnapshot.node_type == "calibration",
        ))).scalars().all())
        for node in nodes:
            tasks = list((await db.execute(select(PerformanceNodeTask).where(
                PerformanceNodeTask.project_id == project.id,
                PerformanceNodeTask.member_snapshot_id == snapshot_id,
                PerformanceNodeTask.node_snapshot_id == node.id,
                PerformanceNodeTask.task_kind == "calibration",
                PerformanceNodeTask.revoked_at.is_(None),
            ))).scalars().all())
            grouped = _calibration_rule_task_groups(node, tasks, scope)
            for (phase_id, handler, rule_id), group in grouped.items():
                phase = next((phase for phase in ((node.config or {}).get("calibration") or {}).get("phases", []) if phase["phase_id"] == phase_id), {})
                phase_window = calibration_phase_window(flow, node, phase_id) or {}
                start = _parse_time(phase_window.get("start_at"))
                end = _parse_time(phase_window.get("end_at") or phase_window.get("appeal_deadline"))
                if start is not None and (stage_start is None or start < stage_start):
                    stage_start = start
                if end is not None and (stage_end is None or end > stage_end):
                    stage_end = end
                assignments = [assignment for assignment in phase.get("assignments", []) if assignment["handler_ref"] == handler and any(task.target_employee_no == assignment["employee_no"] for task in group)]
                records = list((await db.execute(select(PerformanceNodeTaskAuthorization).where(PerformanceNodeTaskAuthorization.task_id.in_([task.id for task in group]), PerformanceNodeTaskAuthorization.status == "ACTIVE"))).scalars().all())
                active_records, delegated_groups = _calibration_delegation_groups(records)
                for task in group:
                    if task.id in task_people:
                        continue
                    person = people_by_no.get(task.target_employee_no)
                    role = await _member_visibility_role(context, project, person, scope, str(actor.actor_ref), db)
                    visible = visibility_rules[role]
                    supervisor = getattr(person, "direct_supervisor_employee_no", None)
                    path = organization_path(person) if person is not None else None
                    profile = mask_profile_values({
                        "department": getattr(person, "department", None),
                        "direct_supervisor": names.get(supervisor, supervisor),
                        "job_sequence": format_job_sequence(getattr(person, "job_family", None), getattr(person, "job_category", None)),
                    }, visible)
                    task_people[task.id] = {
                        "task_id": task.id, "employee_no": task.target_employee_no,
                        "display_name": names.get(task.target_employee_no, task.target_employee_no),
                        "department": profile["department"],
                        "leaf_department": organization_leaf(person) if person is not None and "department" in visible else None,
                        "direct_supervisor_name": profile["direct_supervisor"],
                        "direct_supervisor_employee_no": supervisor if "direct_supervisor" in visible else None,
                        "job_sequence": profile["job_sequence"],
                        "department_path": path if "department" in visible else None,
                        "organization_ref": path if "department" in visible else None,
                        "visible_profile_fields": visible,
                    }
                    if person is not None:
                        avatar_bindings.append((task_people[task.id], person.employee_no, ""))
                    if "direct_supervisor" in visible and supervisor in people_by_no:
                        avatar_bindings.append((task_people[task.id], supervisor, "direct_supervisor_"))
                rules = [visible_calibration_rule(rule, excluded) for rule in _calibration_source_rules(phase, group) if rule_id is None or rule["rule_id"] == rule_id]
                if rule_id is not None:
                    assignments = [{**assignment, "allow_authorize": bool(rules[0].get("allow_authorize"))} for assignment in assignments]
                    records_by_id = {record.id: record for record in active_records}
                    def from_rule(record):
                        current = record
                        while (current.authorization_settings or {}).get("parent_authorization_id") in records_by_id:
                            current = records_by_id[current.authorization_settings["parent_authorization_id"]]
                        return (current.authorization_settings or {}).get("source_rule_id") in (None, rule_id)
                    active_records = [record for record in active_records if from_rule(record)]
                    _effective, delegated_groups = _calibration_delegation_groups(active_records)
                origins = _calibration_rule_origins(events, node.node_id, phase_id, [rule["rule_id"] for rule in rules])
                origin = next(iter(origins.values()), None) if rules and len(origins) == len(rules) and len({event.id for event in origins.values()}) == 1 else None
                authorized_by = (users.get(int(origin.actor_ref), origin.actor_ref) if origin.actor_type == "PORTAL_USER" and str(origin.actor_ref).isdigit() else names.get(origin.actor_ref, origin.actor_ref)) if origin else None
                root_authorized = {record.task_id for record in active_records if (record.authorization_settings or {}).get("parent_authorization_id") is None}
                allow_authorize = any(assignment.get("allow_authorize") for assignment in assignments)
                base_id = f"{project.id}:{node.id}:{phase_id}:{handler}" + (f":rule:{rule_id}" if rule_id is not None else "")
                distribution_info = distribution_summary(flow, node, phase_id, assessment_names, source_rule_ids=[rule["rule_id"] for rule in rules])
                base = {
                    "id": base_id, "parent_id": None, "source": "BACKEND", "source_rule_id": rule_id,
                    "notify_original": None,
                    "project_id": project.id, "node_id": node.node_id, "phase_id": phase_id,
                    "calibrator": names.get(handler, handler),
                    "calibrator_employee_no": handler,
                    "status": "已校准" if all(rule_completed(task, rule_id) for task in group) else "待校准",
                    "scope": _calibration_scope_label(rules), "scope_rules": rules,
                    "authorized_count": len(group), "allow_authorize": allow_authorize,
                    "can_authorize": bool(group) and all(
                        (operation_scope is None or task.target_employee_no in operation_scope)
                        and any(assignment.get("allow_authorize") and assignment.get("employee_no") == task.target_employee_no for assignment in assignments)
                        for task in group
                    ),
                    "can_revoke": False,
                    "unauthorized_count": sum(task.id not in root_authorized for task in group),
                    "unauthorized_task_ids": [task.id for task in group if task.id not in root_authorized],
                    "distribution_rule": "后台配置规则" if distribution_info.get("force_distribution_enabled") else None, "authorized_by": authorized_by,
                    "authorized_at": origin.event_at if origin else None,
                    "end_at": end.isoformat() if end else None,
                    "task_ids": [task.id for task in group], "source_authorization_ids": {},
                    "distribution_info": distribution_info,
                    "task_people": [task_people[task.id] for task in group], "authorizations": [],
                }
                items.append(base)
                if handler in people_by_no:
                    avatar_bindings.append((base, handler, "calibrator_"))
                delegation_row_ids = {record.id: f"{base_id}:delegation:{min(item.id for item in delegated)}" for delegated in delegated_groups for record in delegated}
                for delegated in delegated_groups:
                    source_ids = {record.task_id: record.id for record in delegated}
                    child_tasks = [task for task in group if task.id in source_ids]
                    settings = delegated[0].authorization_settings or {}
                    parent_id = settings.get("parent_authorization_id")
                    parent_row_id = delegation_row_ids[parent_id] if parent_id is not None else base_id if rule_id is None or settings.get("source_rule_id") == rule_id else None
                    notifications = [(record.authorization_settings or {}).get("notify_original") for record in delegated]
                    notify_original = notifications[0] if all(type(value) is bool and value == notifications[0] for value in notifications) else None
                    can_continue = bool(settings.get("allow_reauthorize"))
                    child_authorized = {record.task_id for record in active_records if (record.authorization_settings or {}).get("parent_authorization_id") in source_ids.values()}
                    child_rules = [visible_calibration_rule(rule, excluded) for rule in _calibration_source_rules(phase, child_tasks) if rule_id is None or rule["rule_id"] == rule_id]
                    child_distribution = distribution_summary(flow, node, phase_id, assessment_names, source_rule_ids=[rule["rule_id"] for rule in child_rules])
                    inherit_distribution = settings.get("distribution_mode", "INHERIT") == "INHERIT"
                    if not inherit_distribution:
                        child_distribution = {**child_distribution, "rules": [], "lines": [], "groups": []}
                    child_scope = "任务内全部人员"
                    child_scope_rules = []
                    if settings.get("scope_mode", "ALL") == "PARTIAL":
                        kind = settings.get("scope_kind", "PEOPLE")
                        if kind == "DIRECT_SUBORDINATES":
                            child_scope = "被授权人的全部实线下级"
                        else:
                            field = "department" if kind == "DEPARTMENT" else "employee"
                            values = settings.get("department_paths" if kind == "DEPARTMENT" else "selected_employee_nos") or []
                            child_scope_rules = [{"subject_type": "PERSON", "operator": "INCLUDE", "scope": "RULE", "allow_authorize": can_continue,
                                                  "scope_groups": [{"conditions": [{"field": field, "operator": "INCLUDE", "values": values}]}]}]
                            child_scope = ("指定部门：" if kind == "DEPARTMENT" else "指定人员：") + "、".join(value if kind == "DEPARTMENT" else names.get(value, value) for value in values)
                    child = {
                        **base, "id": delegation_row_ids[delegated[0].id], "parent_id": parent_row_id, "source": "DELEGATION",
                        "source_rule_id": settings.get("source_rule_id"), "notify_original": notify_original,
                        "calibrator": names.get(delegated[0].recipient_employee_no, delegated[0].recipient_employee_no),
                        "calibrator_employee_no": delegated[0].recipient_employee_no,
                        "status": "已校准" if all((record.authorization_settings or {}).get("calibration_completed_at") for record in delegated) else "待校准",
                        "scope": child_scope,
                        "scope_rules": child_scope_rules, "authorized_count": len(child_tasks), "allow_authorize": can_continue,
                        "can_authorize": can_continue and all(operation_scope is None or task.target_employee_no in operation_scope for task in child_tasks),
                        "can_revoke": bool(delegated) and all(operation_scope is None or task.target_employee_no in operation_scope for task in child_tasks),
                        "unauthorized_count": sum(task.id not in child_authorized for task in child_tasks),
                        "unauthorized_task_ids": [task.id for task in child_tasks if task.id not in child_authorized],
                        "authorized_by": names.get(delegated[0].grantor_employee_no, delegated[0].grantor_employee_no),
                        "authorized_at": min((record.created_at for record in delegated if record.created_at is not None), default=None),
                        "task_ids": [task.id for task in child_tasks],
                        "source_authorization_ids": {str(task_id): record_id for task_id, record_id in source_ids.items()},
                        "distribution_rule": ("沿用父任务规则" if inherit_distribution else "无需满足分布规则") if child_distribution.get("force_distribution_enabled") else None,
                        "distribution_info": child_distribution,
                        "task_people": [task_people[task.id] for task in child_tasks],
                        "authorizations": [{"id": record.id, "task_id": record.task_id, "recipient": names.get(record.recipient_employee_no, record.recipient_employee_no)} for record in delegated],
                    }
                    items.append(child)
                    if delegated[0].recipient_employee_no in people_by_no:
                        avatar_bindings.append((child, delegated[0].recipient_employee_no, "calibrator_"))
    for item in items:
        item["people_groups"] = _calibration_people_groups(item["task_people"])
    cycle = await _get_cycle(db, cycle_id)
    await hydrate_avatar_bindings(db, avatar_bindings)
    trace_stage("complete", task_count=len(items))
    return {
        "cycle_id": cycle_id,
        "cycle_name": cycle.name if cycle else None,
        "start_at": stage_start.isoformat() if stage_start else None,
        "end_at": stage_end.isoformat() if stage_end else None,
        "items": items,
    }


async def _report_project_scope(cycle_id, context, db, result_kind=None, project_id=None):
    result_kind = result_kind if result_kind in {"team", "focus"} else None
    if context.management_role and result_kind is not None:
        raise HTTPException(422, "MANAGEMENT_RESULT_SCOPE_CONFLICT")
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.id == cycle_id))
    if cycle is None:
        raise HTTPException(404, "CYCLE_NOT_FOUND")
    projects = list((await db.execute(select(PerformanceProject).where(
        PerformanceProject.cycle_ref == cycle.cycle_ref,
        readable_projects(),
    ).order_by(PerformanceProject.id))).scalars().all())
    if isinstance(project_id, int):
        selected = await db.get(PerformanceProject, project_id)
        if selected is None or selected.cycle_ref != cycle.cycle_ref:
            raise HTTPException(404, "PROJECT_NOT_FOUND")
        projects = [project for project in projects if project.id == project_id]
    empty_allowed = not projects and _is_cycle_manager(context)
    scopes = {}
    visible = []
    if context.management_role:
        from app.performance.management_scope import management_projects
        scoped = replace(context, management_project_id=project_id if isinstance(project_id, int) else context.management_project_id)
        permitted = await management_projects(cycle_id, scoped, db, ("performance.frontend.data-view",))
        scopes = {project.id: scope for project, scope in permitted}
        visible = [project for project, _scope in permitted]
    elif result_kind is not None:
        from app.performance.result_view_scope import resolve_result_view_scope
        result_scope = await resolve_result_view_scope(db, context, cycle_id=cycle_id, kind=result_kind)
        if not result_scope.scopes:
            raise HTTPException(403, "RESULT_VIEW_FORBIDDEN")
        scopes, visible = result_scope.scopes, result_scope.projects
    else:
        for project in projects:
            try:
                scopes[project.id] = await _project_data_scope(context, project, db, "performance.frontend.data-view")
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                continue
            visible.append(project)
    if isinstance(project_id, int):
        visible = [project for project in visible if project.id == project_id]
    if not visible and not empty_allowed:
        raise HTTPException(404, "CYCLE_NOT_FOUND")
    return cycle, visible, scopes


def _merge_report_indicators(target, incoming, *, conflicts=None):
    for item in incoming:
        previous = next((value for value in target if value["key"] == item["key"]), None)
        if previous is not None and previous["label"] != item["label"]:
            if conflicts is None:
                raise HTTPException(409, "INDICATOR_SEMANTICS_CONFLICT")
            conflicts.add(item["key"])
        if previous is None:
            target.append(item)


def _report_heat(count, total):
    return 0 if not count or not total else 3 if count / total > 0.4 else 2 if count / total > 0.3 else 1


class ReportNoteResponse(BaseModel):
    content: str
    version: int


class ReportNotePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(max_length=2000)
    version: int = Field(ge=0)


def _report_note_entry_key(context, result_kind):
    if result_kind is not None:
        return f"result:{result_kind}"
    return f"management:{context.management_role}" if context.management_role else "management:default"


async def _report_note_scope(cycle_id, context, db, result_kind, project_id):
    if result_kind is not None and context.management_role:
        raise HTTPException(422, "MANAGEMENT_RESULT_SCOPE_CONFLICT")
    if project_id is not None and context.management_project_id is not None and project_id != context.management_project_id:
        raise HTTPException(422, "PROJECT_SCOPE_CONFLICT")
    cycle, projects, _scopes = await _report_project_scope(cycle_id, context, db, result_kind, context.management_project_id or project_id)
    effective_project = context.management_project_id or project_id
    return cycle, (effective_project or 0), projects


@router.get("/project-management/report-note", response_model=ReportNoteResponse)
async def get_project_management_report_note(
    cycle_id: int = Query(..., ge=1),
    section: Literal["overview", "department", "team", "sequence", "level", "tenure", "self-final", "dimension", "history"] = Query(...),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = Query(default=None, ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle, project_scope, _ = await _report_note_scope(cycle_id, context, db, result_kind, project_id)
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref)
    row = await db.scalar(select(PerformanceReportNote).where(
        PerformanceReportNote.owner_type == actor.actor_type, PerformanceReportNote.owner_ref == actor.actor_ref,
        PerformanceReportNote.cycle_id == cycle.id, PerformanceReportNote.entry_key == _report_note_entry_key(context, result_kind),
        PerformanceReportNote.project_scope == project_scope, PerformanceReportNote.section == section,
    ))
    return ReportNoteResponse(content=row.content if row else "", version=row.version if row else 0)


@router.put("/project-management/report-note", response_model=ReportNoteResponse)
async def put_project_management_report_note(
    payload: ReportNotePayload,
    cycle_id: int = Query(..., ge=1),
    section: Literal["overview", "department", "team", "sequence", "level", "tenure", "self-final", "dimension", "history"] = Query(...),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = Query(default=None, ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle, project_scope, projects = await _report_note_scope(cycle_id, context, db, result_kind, project_id)
    if any(is_history(project) for project in projects):
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref)
    key = dict(owner_type=actor.actor_type, owner_ref=actor.actor_ref, cycle_id=cycle.id,
               entry_key=_report_note_entry_key(context, result_kind), project_scope=project_scope, section=section)
    content = payload.content.strip()
    if payload.version == 0:
        insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
        statement = insert(PerformanceReportNote).values(**key, content=content, version=1).on_conflict_do_nothing(
            index_elements=list(key),
        ).returning(PerformanceReportNote.version)
    else:
        statement = update(PerformanceReportNote).where(
            *[getattr(PerformanceReportNote, k) == v for k, v in key.items()],
            PerformanceReportNote.version == payload.version,
        ).values(content=content, version=PerformanceReportNote.version + 1, updated_at=func.now()).returning(PerformanceReportNote.version)
    version = (await db.execute(statement)).scalar_one_or_none()
    if version is None:
        raise HTTPException(409, "REPORT_NOTE_CONFLICT")
    await db.commit()
    return ReportNoteResponse(content=content, version=version)


async def _report_filtered_scope(authorized, context, db, filters, *, readonly, history_scope_loader=None, management_mode=None):
    _enable_member_read_reuse(db)
    with subject_read_batch(db):
        scope, _, _ = await _filtered_authorized_scope(authorized, context, db, filters,
            readonly=readonly, history_scope_loader=history_scope_loader, management_mode=management_mode)
    return scope


def _report_people_filter(keyword, employee_no, candidates_only):
    if employee_no is not None:
        return lambda member: member.employee_no == employee_no
    if candidates_only:
        term = keyword.strip().casefold() if isinstance(keyword, str) else ""
        return lambda member: bool(term) and (term in member.display_name.casefold() or term in member.employee_no.casefold())
    return None


async def _report_statistics_data(
    cycle_id: int = Query(..., ge=1),
    dimension: str = Query(default="level", pattern="^(level|tenure|department|team|sequence)$"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = None,
    indicator_key: str | None = None,
    *, authorized_scope=None, filters=None, use_scoped_team_roots=False, people_filter=None,
):
    cycle, projects, scopes = authorized_scope if authorized_scope is not None else await _report_project_scope(cycle_id, context, db, result_kind, project_id)
    if filters is not None:
        readonly = result_kind in {"team", "focus"}
        history_loader = _result_view_history_loader(result_kind, context, db) if readonly else None
        cycle, projects, scopes = await _report_filtered_scope((cycle, projects, scopes), context, db, filters,
            readonly=readonly, history_scope_loader=history_loader,
            management_mode="members" if authorized_scope is None and not readonly else None)
    indicators = []
    for project in projects:
        _merge_report_indicators(indicators, await _project_report_indicators(project, db))
    selected_indicator = next((item for item in indicators if item["key"] == indicator_key), None) if indicator_key else next(iter(indicators), None)
    if indicator_key is not None and selected_indicator is None:
        raise HTTPException(422, "INVALID_INDICATOR_KEY")

    row_members = {}
    rated_members = {}
    rows: dict[tuple[str, ...], dict[str, int]] = {}
    scoped_team_paths = set() if dimension == "team" and (
        use_scoped_team_roots or context.management_role == "hrbp" or result_kind == "team"
    ) else None
    if dimension == "tenure":
        tenure_as_of = normalize_cycle_datetime(cycle.end_at).astimezone(ZoneInfo("Asia/Shanghai")).date()
        rows = {(bucket,): {} for bucket in _TENURE_BUCKET_LABELS}
    ratings: list[dict] = []
    rating_scale = None
    ignore_cross_project_color = authorized_scope is None and result_kind not in ("team", "focus")
    employee_nos = set()
    for project in projects:
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        if snapshot_id is None:
            continue
        members = list((await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == snapshot_id,
        ))).scalars().all())
        scope = scopes[project.id]
        if scope is not None:
            members = [member for member in members if member.employee_no in scope]
        project_employee_nos = {member.employee_no for member in members}
        if employee_nos.intersection(project_employee_nos):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="CYCLE_MEMBER_OVERLAP_UNRESOLVED")
        employee_nos.update(project_employee_nos)
        rated_employee_nos = (
            {member.employee_no for member in members if people_filter(member)} if people_filter is not None else project_employee_nos
        )
        project_ratings, final_values, scales = await _project_final_ratings(
            project, rated_employee_nos, db, member_snapshot_id=snapshot_id,
            indicator_key=selected_indicator["key"] if selected_indicator else None,
        )
        rating_scale = _merge_project_rating_scales(rating_scale, scales, ignore_cross_project_color=ignore_cross_project_color)
        if project_ratings and not ratings:
            ratings = project_ratings
        members_by_employee = {member.employee_no: member for member in members}
        team_people: dict[tuple[int, str], tuple[str | None, str | None]] = {}
        if dimension == "team":
            team_people = await _snapshot_team_people(db, members)
        for employee_no in project_employee_nos:
            member = members_by_employee[employee_no]
            if dimension == "team":
                paths = _team_chain_paths(member, team_people)
                if scoped_team_paths is not None:
                    scoped_team_paths.add(paths[-1])
            elif dimension == "tenure":
                paths = [(_tenure_bucket(member.hire_date, tenure_as_of),)]
            else:
                paths = _statistics_paths(member, dimension)
            selected = final_values.get(employee_no)
            if selected is not None:
                rated_members[employee_no] = selected[3]["key"]
            for path in paths:
                row_id = f"{dimension}:" + "/".join(path)
                row_members.setdefault(row_id, set())
                counts = rows.setdefault(path, {})
                if selected is not None:
                    row_members[row_id].add(employee_no)
                    key = selected[3]["key"]
                    counts[key] = counts.get(key, 0) + 1

    keys = [rating["key"] for rating in ratings]
    row_label = {
        "level": "岗级", "tenure": "司龄", "department": "部门",
        "team": "直属上级", "sequence": "序列（BU/职位族/职位）",
    }[dimension]
    row_sort = _statistics_sort_key(dimension)

    def row_heat_levels(counts: dict[str, int]) -> dict[str, int]:
        total = sum(counts.values())
        return {
            key: _report_heat(counts.get(key, 0), total)
            for key in keys
        }

    if dimension in ("department", "team", "sequence"):
        paths = sorted(rows, key=lambda p: (row_sort(p[-1]), p))

        children_by_parent = {}
        for path in paths:
            children_by_parent.setdefault(path[:-1], []).append(path)

        def make_row(path):
            own = rows.get(path, {})
            children = [make_row(child) for child in children_by_parent.get(path, [])]
            return {"id": f"{dimension}:" + "/".join(path), "name": path[-1], "counts": {key: own.get(key, 0) for key in keys}, "heatLevels": row_heat_levels(own), "children": children}

        if scoped_team_paths is None:
            roots = [path for path in paths if len(path) == 1]
        else:
            roots = [path for path in paths if path in scoped_team_paths
                     and not any(path[:depth] in scoped_team_paths for depth in range(1, len(path)))]
        report_rows = [make_row(path) for path in roots]
    else:
        report_rows = [{
            "id": f"{dimension}:{bucket[0]}",
            "name": _TENURE_BUCKET_LABELS[bucket[0]] if dimension == "tenure" else bucket[0],
            "counts": {key: rows[bucket].get(key, 0) for key in keys},
            "heatLevels": row_heat_levels(rows[bucket]),
        } for bucket in sorted(rows, key=lambda p: row_sort(p[0]))]
    if dimension == "team":
        summary_members = set(rated_members)
        distribution = dict.fromkeys(keys, 0)
        for employee_no in summary_members:
            key = rated_members[employee_no]
            if key in distribution:
                distribution[key] += 1
    else:
        parent_paths = {path[:-1] for path in rows}
        leaf_paths = rows.keys() - parent_paths
        summary_members = set().union(*(row_members.get(f"{dimension}:" + "/".join(path), set()) for path in leaf_paths))
        distribution = {key: sum(rows[path].get(key, 0) for path in leaf_paths) for key in keys}
    evaluated_total = sum(distribution.values())
    heat_levels = {
        key: _report_heat(distribution[key], evaluated_total)
        for key in keys
    }
    return ProjectStatisticsReportResponse(
        source="api",
        indicators=indicators,
        indicatorKey=selected_indicator["key"] if selected_indicator else None,
        indicatorLabel=selected_indicator["label"] if selected_indicator else None,
        dimension=dimension,
        rowLabel=row_label,
        showSummary=True,
        totalParticipants=len(employee_nos),
        ratings=[MatrixRatingResponse(**rating) for rating in ratings],
        distribution=distribution,
        heatLevels=heat_levels,
        departments=[ProjectStatisticsRowResponse(**row) for row in report_rows],
    ), projects, scopes, rated_members, {
        f"{dimension}:" + "/".join(path): row_members.get(f"{dimension}:" + "/".join(path), set())
        for path in rows
    }, summary_members


@router.get("/project-management/statistics", response_model=ProjectStatisticsReportResponse)
async def project_management_statistics(
    cycle_id: int = Query(..., ge=1),
    dimension: str = Query(default="level", pattern="^(level|tenure|department|team|sequence)$"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = None,
    indicator_key: str | None = None,
    filters: str | None = None,
):
    report, *_ = await _report_statistics_data(cycle_id, dimension, context, db, result_kind, project_id, indicator_key, **({"filters": filters} if filters is not None else {}))
    return report


async def _report_comparison_axis(projects, scopes, db, *, self_only=False, legacy=False, ignore_cross_project_color=False, people_filter=None):
    options = []
    for project in projects:
        _merge_report_indicators(options, await _project_report_indicators(project, db, self_only=self_only))
    axes = {item["key"]: {**item, "ratings": [], "values": {}, "scale": None} for item in options}
    employees = set()
    for project in projects:
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        members = list((await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == snapshot_id,
        ))).scalars().all()) if snapshot_id is not None else []
        scope = scopes[project.id]
        project_employees = {member.employee_no for member in members if scope is None or member.employee_no in scope}
        if employees.intersection(project_employees):
            raise HTTPException(409, "CYCLE_MEMBER_OVERLAP_UNRESOLVED")
        employees.update(project_employees)
        if people_filter is not None:
            project_employees = {member.employee_no for member in members if member.employee_no in project_employees and people_filter(member)}
        loader = _project_self_ratings if self_only else _project_final_ratings
        for key in axes or ([None] if legacy else []):
            kwargs = {"member_snapshot_id": snapshot_id}
            if key is not None:
                kwargs["indicator_key"] = key
            ratings, values, scales = await loader(project, project_employees, db, **kwargs)
            if key is None:
                continue
            axis = axes[key]
            axis["scale"] = _merge_project_rating_scales(axis["scale"], scales, ignore_cross_project_color=ignore_cross_project_color)
            if ratings and not axis["ratings"]:
                axis["ratings"] = ratings
            axis["values"].update({employee: selected[3]["key"] for employee, selected in values.items() if employee in project_employees})
    return options, axes


def _report_choose_axis(options, axes, key):
    if key is not None and key not in axes:
        raise HTTPException(422, "INVALID_COMPARISON_KEY")
    return axes.get(key or (options[0]["key"] if options else None))


def _report_comparison_response(x, y, x_options, y_options, *, history_cycles=None, history_id=None, empty_reason=None):
    x_ratings = x["ratings"] if x else []
    y_ratings = y["ratings"] if y else []
    counts = [[0] * len(x_ratings) for _ in y_ratings]
    x_index = {item["key"]: index for index, item in enumerate(x_ratings)}
    y_index = {item["key"]: index for index, item in enumerate(y_ratings)}
    if x and y:
        for employee in x["values"].keys() & y["values"].keys():
            x_value, y_value = x["values"][employee], y["values"][employee]
            if x_value in x_index and y_value in y_index:
                counts[y_index[y_value]][x_index[x_value]] += 1
    total = sum(map(sum, counts))
    return ProjectSelfFinalComparisonResponse(
        source="api", total=total, ratings=x_ratings, counts=counts,
        heatLevels=[[_report_heat(count, total) for count in row] for row in counts],
        xRatings=x_ratings, yRatings=y_ratings, xOptions=x_options, yOptions=y_options,
        xKey=x["key"] if x else None, yKey=y["key"] if y else None,
        xLabel=x["label"] if x else None, yLabel=y["label"] if y else None,
        historyCycles=history_cycles or [], historyCycleId=history_id, emptyReason=empty_reason,
    )


async def _report_comparison_data(
    cycle_id: int = Query(..., ge=1),
    kind: Literal["self-final", "dimension", "history"] = Query(...),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = None,
    x_key: str | None = None,
    y_key: str | None = None,
    history_cycle_id: int | None = None,
    *, authorized_scope=None, history_scope_loader=None, filters=None, people_filter=None,
):
    cycle, projects, scopes = authorized_scope if authorized_scope is not None else await _report_project_scope(cycle_id, context, db, result_kind, project_id)
    if filters is not None:
        readonly = result_kind in {"team", "focus"}
        filter_history_loader = _result_view_history_loader(result_kind, context, db) if readonly else history_scope_loader
        cycle, projects, scopes = await _report_filtered_scope((cycle, projects, scopes), context, db, filters,
            readonly=readonly, history_scope_loader=filter_history_loader,
            management_mode="members" if authorized_scope is None and not readonly else None)
    scale_options = {"ignore_cross_project_color": authorized_scope is None and result_kind not in ("team", "focus")}
    current_options = {**scale_options, **({"people_filter": people_filter} if people_filter is not None else {})}
    y_options, y_axes = await _report_comparison_axis(projects, scopes, db, **current_options)

    def finish(x, y, x_options, y_options, **kwargs):
        return _report_comparison_response(x, y, x_options, y_options, **kwargs), projects, scopes, x, y

    if kind == "dimension":
        x = _report_choose_axis(y_options, y_axes, x_key)
        candidates = [item for item in y_options if x is None or item["key"] != x["key"]]
        y = _report_choose_axis(candidates, {item["key"]: y_axes[item["key"]] for item in candidates}, y_key)
        return finish(
            x, y, [item for item in y_options if y is None or item["key"] != y["key"]], candidates,
            empty_reason="INSUFFICIENT_DIMENSIONS" if len(y_options) < 2 else None,
        )
    y = _report_choose_axis(y_options, y_axes, y_key)
    if kind == "self-final":
        x_options, x_axes = await _report_comparison_axis(projects, scopes, db, self_only=True, **current_options)
        return finish(_report_choose_axis(x_options, x_axes, x_key), y, x_options, y_options)
    historical_context = context if history_scope_loader is not None else replace(context, management_project_id=None, management_cycle_id=None)
    candidates = list((await db.execute(select(PerformanceCycle).where(
        PerformanceCycle.id != cycle.id,
    ).order_by(PerformanceCycle.start_at.desc(), PerformanceCycle.id.desc()))).scalars().all())
    history = []
    permitted = {}
    for previous in candidates:
        try:
            _, previous_projects, previous_scopes = await history_scope_loader(previous.id) if history_scope_loader is not None else await _report_project_scope(previous.id, historical_context, db, result_kind)
        except HTTPException as exc:
            if exc.status_code not in {403, 404}:
                raise
            continue
        if previous_projects:
            history.append({"id": previous.id, "name": previous.name})
            permitted[previous.id] = previous_projects, previous_scopes
    if history_cycle_id is not None and history_cycle_id not in permitted:
        raise HTTPException(422, "INVALID_HISTORY_CYCLE")
    selected_history = history_cycle_id if history_cycle_id is not None else (history[0]["id"] if history else None)
    if selected_history is None:
        if x_key is not None:
            raise HTTPException(422, "INVALID_COMPARISON_KEY")
        return finish(None, y, [], y_options, empty_reason="NO_HISTORY")
    previous_projects, previous_scopes = permitted[selected_history]
    if people_filter is not None:
        current_employees = y["values"].keys() if y else set()
        scale_options["people_filter"] = lambda member: member.employee_no in current_employees
    x_options, x_axes = await _report_comparison_axis(previous_projects, previous_scopes, db, **scale_options)
    return finish(
        _report_choose_axis(x_options, x_axes, x_key), y, x_options, y_options,
        history_cycles=history, history_id=selected_history,
    )


@router.get("/project-management/comparison", response_model=ProjectSelfFinalComparisonResponse)
async def project_management_comparison(
    cycle_id: int = Query(..., ge=1),
    kind: Literal["self-final", "dimension", "history"] = Query(...),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = None,
    x_key: str | None = None,
    y_key: str | None = None,
    history_cycle_id: int | None = None,
    filters: str | None = None,
):
    report, *_ = await _report_comparison_data(cycle_id, kind, context, db, result_kind, project_id, x_key, y_key, history_cycle_id, **({"filters": filters} if filters is not None else {}))
    return report


async def _report_member_page(projects, scopes, employee_nos, keyword, page, page_size, sort_by, sort_order, context, db, *, readonly=False, member_list=False):
    _enable_member_read_reuse(db)
    authorized = [(project, scopes[project.id]) for project in projects]
    schema = await _management_member_schema(context, db, authorized=authorized, readonly=readonly)
    if not readonly:
        from app.performance.member_columns_service import report_drilldown_column_schema
        schema = report_drilldown_column_schema(schema)
    elif not member_list:
        defaults = set(schema["default_column_keys"])
        schema["default_column_keys"] = [key for key in schema["allowed_column_keys"] if key in defaults]
    _sort_member_rows([], sort_by, sort_order, [], schema)
    projection = {"filter_keys": {"name"}} if sort_by in {None, "name"} else {}
    items = []
    columns = {column["key"]: {"key": column["key"], "label": column["label"]}
               for column in schema.get("columns", []) if column["key"].startswith("rating:")}
    for project, scope in authorized:
        selected = employee_nos.get(project.id, set()) if isinstance(employee_nos, dict) else employee_nos
        if isinstance(employee_nos, dict):
            selected = selected if scope is None else selected & scope
            if not selected:
                continue
        project_items, project_columns = await _project_member_rows(
            project, scope, keyword, None, None, context, db, employee_nos=selected, readonly=readonly,
            **({"report_drilldown": True} if not readonly else {}), **projection,
        )
        items.extend(project_items)
        for column in project_columns:
            if readonly or column["key"] in schema["allowed_column_keys"]:
                columns.setdefault(column["key"], column)
    items.sort(key=lambda item: (item.display_name, item.employee_no, item.project_id, item.id))
    rating_columns = list(columns.values())
    _sort_member_rows(items, sort_by, sort_order, rating_columns, schema)
    total = len(items)
    items = items[(page - 1) * page_size:page * page_size]
    if projection:
        items = await _materialize_member_page(authorized, items, context, db, readonly=readonly, report_drilldown=not readonly)
    await hydrate_project_member_rows(db, items, context=context, verified_view=True)
    return ProjectMemberPage(**schema, items=items, total=total, page=page, page_size=page_size, rating_columns=rating_columns)


async def _report_candidate_page(projects, scopes, employees, page_size, db):
    size = min(page_size, 50)
    items = []
    member = PerformanceProjectMember
    for project in projects:
        scope = scopes[project.id]
        selected = employees if scope is None else employees & scope
        if not selected:
            continue
        statement = select(member.id, member.employee_no, member.display_name).where(
            member.snapshot_id == _latest_member_snapshot_statement(project.id), member.employee_no.in_(selected),
        ).order_by(member.display_name, member.employee_no, member.id).limit(size)
        for member_id, employee_no, display_name in (await db.execute(statement)).all():
            items.append(ProjectMemberResponse(id=member_id, root_review_id=member_id, project_id=project.id,
                                               employee_no=employee_no, display_name=display_name))
    items.sort(key=lambda item: (item.display_name, item.employee_no, item.project_id, item.id))
    return ProjectMemberPage(items=items[:size], total=min(len(items), size), page=1, page_size=size)


@router.get("/project-management/statistics/members", response_model=ProjectMemberPage)
async def project_management_statistics_members(
    cycle_id: int = Query(..., ge=1),
    dimension: Literal["level", "tenure", "department", "team", "sequence"] = Query(default="level"),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = Query(default=None, ge=1),
    indicator_key: str | None = None,
    row_key: str | None = None,
    rating_key: str | None = None,
    keyword: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    sort_by: str | None = None,
    sort_order: Literal["asc", "desc"] | None = None,
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    candidates_only: bool = False,
):
    people_filter = _report_people_filter(keyword, employee_no, candidates_only)
    report, projects, scopes, rated, rows, summary = await _report_statistics_data(
        cycle_id, dimension, context, db, result_kind, project_id, indicator_key,
        **({"filters": filters} if filters is not None else {}),
        **({"people_filter": people_filter} if people_filter is not None else {}),
    )
    if row_key is not None and row_key not in rows:
        raise HTTPException(422, "INVALID_STATISTICS_ROW_KEY")
    if rating_key is not None and rating_key not in {rating.key for rating in report.ratings}:
        raise HTTPException(422, "INVALID_RATING_KEY")
    employees = summary if row_key is None else rows[row_key]
    if rating_key is not None:
        employees = {employee for employee in employees if rated[employee] == rating_key}
    if candidates_only:
        return await _report_candidate_page(projects, scopes, employees, page_size, db)
    return await _report_member_page(projects, scopes, employees, None if employee_no is not None else keyword, page, page_size, sort_by, sort_order, context, db, readonly=result_kind is not None)


@router.get("/project-management/comparison/members", response_model=ProjectMemberPage)
async def project_management_comparison_members(
    cycle_id: int = Query(..., ge=1),
    kind: Literal["self-final", "dimension", "history"] = Query(...),
    x_rating_key: str = Query(...),
    y_rating_key: str = Query(...),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = Query(default=None, ge=1),
    x_key: str | None = None,
    y_key: str | None = None,
    history_cycle_id: int | None = Query(default=None, ge=1),
    keyword: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    sort_by: str | None = None,
    sort_order: Literal["asc", "desc"] | None = None,
    filters: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    candidates_only: bool = False,
):
    people_filter = _report_people_filter(keyword, employee_no, candidates_only)
    report, projects, scopes, x, y = await _report_comparison_data(
        cycle_id, kind, context, db, result_kind, project_id, x_key, y_key, history_cycle_id,
        **({"filters": filters} if filters is not None else {}),
        **({"people_filter": people_filter} if people_filter is not None else {}),
    )
    if x_rating_key not in {rating.key for rating in report.xRatings} or y_rating_key not in {rating.key for rating in report.yRatings}:
        raise HTTPException(422, "INVALID_RATING_KEY")
    employees = {employee for employee in x["values"].keys() & y["values"].keys()
                 if x["values"][employee] == x_rating_key and y["values"][employee] == y_rating_key}
    if candidates_only:
        return await _report_candidate_page(projects, scopes, employees, page_size, db)
    return await _report_member_page(projects, scopes, employees, None if employee_no is not None else keyword, page, page_size, sort_by, sort_order, context, db, readonly=result_kind is not None)


@router.get("/project-management/self-final-comparison", response_model=ProjectSelfFinalComparisonResponse)
async def project_management_self_final_comparison(
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    result_kind: Literal["team", "focus"] | None = Query(default=None),
    project_id: int | None = None,
    filters: str | None = None,
):
    _cycle, projects, scopes = await _report_project_scope(cycle_id, context, db, result_kind, project_id)
    if filters:
        readonly = result_kind in {"team", "focus"}
        _cycle, projects, scopes = await _report_filtered_scope((_cycle, projects, scopes), context, db, filters,
            readonly=readonly, history_scope_loader=_result_view_history_loader(result_kind, context, db) if readonly else None,
            management_mode=None if readonly else "members")
    scale_options = {"ignore_cross_project_color": result_kind not in ("team", "focus")}
    x_options, x_axes = await _report_comparison_axis(projects, scopes, db, self_only=True, legacy=True, **scale_options)
    y_options, y_axes = await _report_comparison_axis(projects, scopes, db, legacy=True, **scale_options)
    return _report_comparison_response(
        _report_choose_axis(x_options, x_axes, None), _report_choose_axis(y_options, y_axes, None), x_options, y_options,
    )


def _statistics_paths(member: PerformanceProjectMember, dimension: str) -> list[tuple[str, ...]]:
    """返回成员的组织或序列路径，或单级岗级。团队和司龄在报表聚合时分组。"""
    if dimension == "department":
        parts = [str(getattr(member, key, None) or "").strip() for key in ("company_org", "department", "department_2", "department_3", "department_4", "department_5")]
        path = tuple(part for part in parts if part)
        return [path[:depth] for depth in range(1, len(path) + 1)] if path else [("--",)]
    if dimension == "sequence":
        parts = [str(getattr(member, key, None) or "").strip() for key in ("bu", "job_family", "standard_position")]
        path = tuple(part for part in parts if part)
        return [path[:depth] for depth in range(1, len(path) + 1)] if path else [("--",)]
    return [(_matrix_level(member.position_level),)]


def _statistics_sort_key(dimension: str):
    if dimension == "tenure":
        return _tenure_sort_key
    if dimension == "level":
        return lambda name: (0, int(name[1:]), name) if name.startswith("J") and name[1:].isdigit() else (1, *_matrix_level_sort_key(name))
    return lambda name: (name == "--", name)


_TASK_ENTRY_MODES = {
    "work_summary": "template_task",
    "evaluation": "template_task",
    "calibration": "template_task",
    "result_communication": "template_task",
    "result_reconsideration": "template_task",
    "reviewer_360_invite": "template_task",
    "reviewer_360_confirm": "template_task",
}


def _task_entry_mode(task: PerformanceNodeTask | None) -> str:
    return _TASK_ENTRY_MODES.get(getattr(task, "task_kind", ""), "route") if task else "route"


def _review_node_category(node_type: str, role_code: str | None, *, has_task: bool) -> str | None:
    return review_node_category(node_type, role_code, has_task=has_task)


def _review_node_status(start_at: str | None, end_at: str | None, now: datetime | None = None) -> str:
    current = now or datetime.now(UTC)

    def parse(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return _parse_time(value)
        except (TypeError, ValueError, ProjectValidationError):
            return None

    start = parse(start_at)
    end = parse(end_at)
    if start is not None and current < start:
        return "not_started"
    if end is not None and current > end:
        return "overdue"
    return "pending"


def _select_review_task(tasks: list[PerformanceNodeTask], preferred_task_id: int | None = None) -> PerformanceNodeTask | None:
    if preferred_task_id is not None:
        preferred = next((task for task in tasks if task.id == preferred_task_id), None)
        if preferred is not None:
            return preferred
    return min(tasks, key=lambda task: task.id) if tasks else None


def _review_task_status(task: PerformanceNodeTask | None, start_at: str | None, end_at: str | None, now: datetime | None = None) -> str:
    return "completed" if task is not None and (_task_completed(task) or getattr(task, "effective_completed", False)) else _review_node_status(start_at, end_at, now)


def _timeline_node_state(start_at: str | None, end_at: str | None, now: datetime | None = None) -> str:
    try:
        start = _parse_time(start_at)
        end = _parse_time(end_at)
    except ValueError:
        start, end = None, None
    if start is None and end is None:
        return "unscheduled"
    current = now or datetime.now(UTC)
    if start is not None and current < start:
        return "not_started"
    if end is not None and current > end:
        return "ended"
    return "in_progress"


def _task_completed(task: PerformanceNodeTask) -> bool:
    return getattr(task, "status", None) == "completed" or getattr(task, "submitted_at", None) is not None


def _review_tasks_status(tasks: list[PerformanceNodeTask], start_at: str | None, end_at: str | None, now: datetime | None = None) -> str:
    current = now or datetime.now(UTC)
    if tasks and all(_calibration_completed(task) if getattr(task, "task_kind", None) == "calibration" else _task_completed(task) for task in tasks):
        return "completed"
    if _review_node_status(start_at, end_at, current) == "not_started":
        return "not_started"
    return _review_node_status(start_at, end_at, current)


def _frontend_cycle_rows(access, cycle_id, rows):
    if not isinstance(cycle_id, int) or cycle_id < 1:
        raise HTTPException(422, "INVALID_CYCLE_ID")
    if cycle_id not in access.cycle_ids:
        raise HTTPException(404, "CYCLE_NOT_FOUND")
    return [(project, cycle) for project, cycle in rows if cycle.id == cycle_id]


async def _frontend_project_data(rows, db, *, include_templates=False, access=None):
    project_ids = [project.id for project, _cycle in rows]
    if not project_ids:
        return {}, {}, {}, {}
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id.in_(project_ids),
    ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    template_ids = {int(project.settings["template_id"]) for project, _cycle in rows if (project.settings or {}).get("template_id")}
    workflows = {workflow.template_id: workflow for workflow in (await db.execute(select(PerformanceTemplateWorkflow).where(
        PerformanceTemplateWorkflow.template_id.in_(template_ids),
    ))).scalars().all()} if template_ids else {}
    templates = {template.id: template for template in (await db.execute(select(PerformanceTemplate).where(
        PerformanceTemplate.id.in_(template_ids),
    ))).scalars().all()} if include_templates and template_ids else {}
    tasks = []
    if access is not None:
        task_ids = set().union(*(access.task_ids_by_project.get(identity, set()) for identity in project_ids))
        if task_ids:
            tasks = list((await db.execute(select(PerformanceNodeTask).where(
                PerformanceNodeTask.project_id.in_(project_ids),
                PerformanceNodeTask.id.in_(task_ids), PerformanceNodeTask.revoked_at.is_(None),
            ).order_by(PerformanceNodeTask.id))).scalars().all())
    nodes_by_project, tasks_by_project = {}, {}
    for node in nodes:
        nodes_by_project.setdefault(node.project_id, []).append(node)
    for task in tasks:
        if task.id in access.task_ids_by_project.get(task.project_id, set()):
            tasks_by_project.setdefault(task.project_id, []).append(task)
    return nodes_by_project, tasks_by_project, workflows, templates


@router.get("/review/navigation")
async def review_navigation(
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    response: Response = None,
):
    started = perf_counter()
    access = await resolve_frontend_access(db, context)
    resolved = perf_counter()
    rows = _frontend_cycle_rows(access, cycle_id, access.review_projects)
    projects = [project_payload(project, cycle) for project, cycle in rows]
    nodes, tasks, workflows, templates = await _frontend_project_data(rows, db, include_templates=True, access=access)
    setting = await db.get(PerformanceOtherSetting, 1) if rows else None
    overviews = []
    for project, cycle in rows:
        template_id = int((project.settings or {}).get("template_id") or 0)
        overviews.append(await _build_review_overview(
            project, cycle, projects, access, nodes.get(project.id, []), tasks.get(project.id, []),
            templates.get(template_id), workflows.get(template_id), context, db,
            include_content=False, overdue_policy=(cycle, setting),
        ))
    _set_review_server_timing(response, review_access=resolved - started, review_navigation=perf_counter() - resolved)
    return {"projects": projects, "overviews": overviews}


@router.get("/review/overview")
async def review_overview(
    project_id: int | None = Query(default=None, ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    task_id: int | None = Query(default=None, ge=1),
    cycle_id: int | None = Query(default=None, ge=1),
    include_content: bool = True,
    response: Response = None,
):
    started = perf_counter()
    access = await resolve_frontend_access(db, context)
    resolved = perf_counter()
    project_id = project_id if isinstance(project_id, int) else None
    cycle_id = cycle_id if isinstance(cycle_id, int) else None
    task_id = task_id if isinstance(task_id, int) else None
    if cycle_id is not None and cycle_id not in access.cycle_ids:
        raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")
    project_rows = [(project, cycle) for project, cycle in access.review_projects if cycle_id is None or cycle.id == cycle_id]
    projects = [project_payload(project, cycle) for project, cycle in project_rows]
    selected = next((row for row in project_rows if row[0].id == project_id), None) if project_id is not None else (project_rows[0] if project_rows else None)
    if selected is None:
        if project_id is not None:
            raise HTTPException(status_code=404, detail="PROJECT_NOT_FOUND")
        _set_review_server_timing(response, review_access=resolved - started)
        return {"projects": projects, "active_project": None, "template_name": "", "categories": []}
    project, cycle = selected
    template_id = (project.settings or {}).get("template_id")
    template = await db.get(PerformanceTemplate, int(template_id)) if template_id else None
    workflow = await db.get(PerformanceTemplateWorkflow, int(template_id)) if template_id else None
    snapshots = (
        await db.execute(
            select(PerformanceProjectNodeSnapshot)
            .where(PerformanceProjectNodeSnapshot.project_id == project.id)
            .order_by(PerformanceProjectNodeSnapshot.node_order)
        )
    ).scalars().all()
    task_ids = access.task_ids_by_project.get(project.id, set())
    task_query = select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.id.in_(task_ids),
        PerformanceNodeTask.revoked_at.is_(None),
    )
    tasks = (await db.execute(task_query.order_by(PerformanceNodeTask.id))).scalars().all() if task_ids else []
    tasks = [task for task in tasks if task.id in task_ids]
    setting = await db.get(PerformanceOtherSetting, 1) if tasks else None
    loaded = perf_counter()
    overview = await _build_review_overview(project, cycle, projects, access, snapshots, tasks, template, workflow, context, db,
        task_id=task_id, include_content=include_content, overdue_policy=(cycle, setting))
    _set_review_server_timing(response, review_access=resolved - started, review_load=loaded - resolved, review_build=perf_counter() - loaded)
    return overview


def _cycle_stage_index(cycle):
    return {
        (member["template_id"], member["node_id"]): {"id": stage["id"], "name": stage["name"]}
        for stage in getattr(cycle, "semester_stages", None) or []
        for member in stage["members"]
    }


def _entry_cycle_stage(stages, project, node, raw_node):
    if not stages or node.node_type not in {"work_summary", "evaluation", "result_communication"}:
        return None
    if node_role_code({**raw_node, "node_type": node.node_type}) == ROLE_REVIEWER_360:
        return None
    return stages.get(((project.settings or {}).get("template_id"), node.node_id))


async def _build_review_overview(project, cycle, projects, access, snapshots, tasks, template, workflow, context, db,
    *, task_id=None, include_content=True, overdue_policy=None):
    stages = _cycle_stage_index(cycle)
    template_names = {str(item.get("node_id")): str(item.get("name")) for item in ((workflow.nodes if workflow else []) or []) if item.get("node_id") and item.get("name")}
    tasks_by_node = {}
    for task in tasks:
        tasks_by_node.setdefault(task.node_snapshot_id, []).append(task)

    categories = {key: {"key": key, "label": label, "nodes": []} for key, label in _REVIEW_CATEGORY_LABELS.items()}
    invitees = []
    now = datetime.now(UTC)
    for node in snapshots:
        raw_node = (node.config or {}).get("template") or {}
        timing = _node_timing(project, node) or {}
        node_tasks = tasks_by_node.get(node.id, [])
        voluntary = node.id in access.voluntary_node_ids_by_project.get(project.id, set())
        category = _review_node_category(node.node_type, node_role_code(raw_node), has_task=bool(node_tasks) or voluntary)
        if category is None or node.id not in access.visible_node_ids_by_project.get(project.id, set()):
            continue
        start_at = timing.get("start_at")
        end_at = timing.get("end_at") or timing.get("appeal_deadline")
        if node.node_type == "calibration" and task_id is None:
            actionable = [task for task in node_tasks if not _task_completed(task) and _task_is_available(task, node, project, now)]
            node_tasks = actionable or [task for task in node_tasks if not _task_completed(task)] or node_tasks
        selected_task = _select_review_task(node_tasks, task_id)
        if selected_task is not None and getattr(selected_task, "task_kind", None) == "calibration":
            start, end = _task_window(selected_task, node, project)
            start_at, end_at = start.isoformat() if start else None, end.isoformat() if end else None
        status_tasks = tasks_by_node.get(node.id, [])
        if node.node_type == "calibration" and selected_task is not None:
            status_tasks = [task for task in status_tasks if task.phase_id == selected_task.phase_id]
        selected_task_kind = getattr(selected_task, "task_kind", None) if selected_task else None
        is_template_task = selected_task_kind in _TASK_ENTRY_MODES
        node_payload = {
            "node_id": node.node_id,
            "node_name": template_names.get(node.node_id, node.name),
            "node_type": node.node_type,
            "task_kind": selected_task_kind,
            "show_status": bool(status_tasks) if node_role_code(raw_node) == ROLE_REVIEWER_360 else True,
            "entry_mode": _task_entry_mode(selected_task),
            "executor_label": raw_node.get("executor_label") or "",
            "executor_role_code": node_role_code({"node_type": node.node_type, **raw_node}),
            "phase_id": getattr(selected_task, "phase_id", "") or None,
            "status": _review_tasks_status(status_tasks, start_at, end_at, now) if is_template_task and node.node_type in {"evaluation", "calibration", "result_communication", "reviewer_360_confirm"} else (_review_task_status(selected_task, start_at, end_at, now) if is_template_task else _review_node_status(start_at, end_at, now)),
            "start_at": start_at,
            "end_at": end_at,
            "action_url": f"/performance/review?node={node.node_id}&project_id={project.id}",
            "task_id": selected_task.id if selected_task else None,
        }
        if is_history(project):
            node_payload.update(status="completed", show_status=False)
        if is_template_task and selected_task is not None:
            available_at, due_at = _task_window(selected_task, node, project)
            overdue_allowed = (False if selected_task_kind in {"calibration", "result_reconsideration"}
                else _overdue_submission_policy(overdue_policy[0], node, overdue_policy[1])) if overdue_policy is not None else await _task_overdue_submission_allowed(selected_task, node, db)
            editable, _ = _self_summary_state(selected_task, available_at, due_at, overdue_allowed)
            if selected_task_kind in {"reviewer_360_invite", "reviewer_360_confirm"}:
                from app.performance.reviewer_360_task_service import previous_ready
                actor = await resolve_trusted_performance_actor(db, context, cycle_ref=selected_task.cycle_ref, require_employee_identity=True)
                editable = (editable and await _task_edit_allowed(db, selected_task, actor.actor_ref)
                            and await previous_ready(db, selected_task, node)
                            and not await _final_result_locked(selected_task, node, db))
            node_payload["editable"] = editable
            node_payload["submitted_at"] = selected_task.submitted_at
            if include_content and selected_task.submitted_at is not None:
                node_payload["form_schema"], node_payload["answers"] = await _task_visible_content(selected_task, node, db)
                if selected_task_kind in {"reviewer_360_invite", "reviewer_360_confirm"}:
                    from app.performance import reviewer_360_task_service as reviewer_tasks
                    node_payload["reviewer_360"] = node_payload["form_schema"][0]["elements"][0]["data"]
                    invitees.extend(node_payload["reviewer_360"]["items"])
                    node_payload["answer_submissions"] = await reviewer_tasks.submissions(db, selected_task, node)
                _, node_payload["comparison"] = await comparison_service.evaluate_task(db, selected_task, node, project, selected_task.answers or {}, include_history=True)
        if node_tasks and (stage := _entry_cycle_stage(stages, project, node, raw_node)):
            node_payload["cycle_stage"] = stage
        categories[category]["nodes"].append(node_payload)

    await hydrate_avatar_rows(db, invitees)
    return {
        "projects": projects,
        "active_project": {
            "project_id": project.id,
            "project_name": project.name,
            "cycle_name": cycle.name,
            "cycle_start_at": cycle.start_at,
            "cycle_end_at": cycle.end_at,
        },
        "template_name": template.name if template else "",
        "workflow_node_count": len((workflow.nodes if workflow else []) or []),
        "categories": [category for category in categories.values() if category["nodes"]],
    }


@router.get("/workbench/projects")
async def workbench_projects(
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    cycle_id: int | None = Query(default=None, ge=1),
):
    access = await resolve_frontend_access(db, context)
    cycle_id = cycle_id if isinstance(cycle_id, int) else None
    if cycle_id is not None and cycle_id not in access.cycle_ids:
        raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")
    rows = [(project, cycle) for project, cycle in access.workbench_projects if cycle_id is None or cycle.id == cycle_id]
    keyword = keyword if isinstance(keyword, str) else None
    page = page if isinstance(page, int) else 1
    page_size = page_size if isinstance(page_size, int) else 20
    if keyword:
        rows = [row for row in rows if keyword.strip().casefold() in row[0].name.casefold()]
    rows = rows[(page - 1) * page_size:page * page_size]
    return await _workbench_project_payloads(rows, access, db)


async def _workbench_project_payloads(rows, access, db):
    started_at_by_project = {}
    if rows:
        started_events = (await db.execute(select(
            PerformanceAuditEvent.cycle_ref,
            PerformanceAuditEvent.subject_ref,
            func.min(PerformanceAuditEvent.event_at),
        ).where(
            PerformanceAuditEvent.event_type == "PERFORMANCE_PROJECT_STARTED",
            PerformanceAuditEvent.subject_type == "PERFORMANCE_PROJECT",
            or_(*(and_(
                PerformanceAuditEvent.cycle_ref == project.cycle_ref,
                PerformanceAuditEvent.subject_ref == project.project_ref,
            ) for project, _cycle in rows)),
        ).group_by(PerformanceAuditEvent.cycle_ref, PerformanceAuditEvent.subject_ref))).all()
        started_at_by_project = {(cycle_ref, project_ref): started_at.isoformat() for cycle_ref, project_ref, started_at in started_events}
    opening_conditions = [and_(PerformanceResultOpening.project_id == project.id,
        PerformanceResultOpening.employee_no == actor_ref)
        for project, _cycle in rows
        if (actor_ref := access.actor_refs_by_cycle.get(project.cycle_ref, access.actor_ref))]
    opened_projects = set((await db.execute(select(PerformanceResultOpening.project_id).where(
        or_(*opening_conditions),
    ))).scalars().all()) if opening_conditions else set()
    result = []
    for project, cycle in rows:
        opened = project.id in opened_projects
        result.append({"project_id": project.id, "project_name": project.name, "cycle_ref": project.cycle_ref, "cycle_name": cycle.name, "cycle_start_at": cycle.start_at, "cycle_end_at": cycle.end_at, "project_started_at": started_at_by_project.get((project.cycle_ref, project.project_ref)), "project_status": project.status, "result_published": opened, "participation_roles": []})
    return result


@router.get("/project-management/timeline")
async def project_management_timeline(
    cycle_id: int = Query(..., ge=1),
    project_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _get_cycle(db, cycle_id)
    project = await _get_project(db, project_id)
    if project.cycle_ref != cycle.cycle_ref:
        raise HTTPException(404, "PROJECT_NOT_FOUND")
    if not await _can_manage_project_like_overview(context, project, db):
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    return await _project_timeline(project, db, include_reconsideration=True)


async def _project_timeline(project, db, *, include_reconsideration=False):
    template_names = await _template_node_names(db, project)
    statement = select(PerformanceProjectNodeSnapshot).where(PerformanceProjectNodeSnapshot.project_id == project.id)
    if not include_reconsideration:
        statement = statement.where(PerformanceProjectNodeSnapshot.node_type.not_in({"result_reconsideration"}))
    nodes = (await db.execute(statement.order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all()
    now = datetime.now(UTC)
    return _timeline_payload(project, nodes, template_names, now)


def _timeline_payload(project, nodes, template_names, now):
    return [{"node_id": node.node_id, "node_name": template_names.get(node.node_id, node.name),
        "node_type": node.node_type, "node_order": node.node_order,
        "executor_label": ((node.config or {}).get("template") or {}).get("executor_label"),
        "start_at": (_node_timing(project, node) or {}).get("start_at"),
        "end_at": (_node_timing(project, node) or {}).get("end_at"),
        "status": _timeline_node_state((_node_timing(project, node) or {}).get("start_at"), (_node_timing(project, node) or {}).get("end_at"), now)} for node in nodes]


@router.get("/workbench/projects/{project_id}/timeline")
async def workbench_timeline(project_id: int, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    access = await resolve_frontend_access(db, context)
    project = next((project for project, _cycle in access.workbench_projects if project.id == project_id), None)
    if project is None:
        raise HTTPException(status_code=403, detail="无权查看当前项目工作台")
    return await _project_timeline(project, db)


def _workbench_task_statement(handler_condition):
    from app.performance.reconsideration_service import valid_reconsideration_task
    return select(PerformanceProjectNodeSnapshot, PerformanceNodeTask).join(
        PerformanceNodeTask, PerformanceNodeTask.node_snapshot_id == PerformanceProjectNodeSnapshot.id,
    ).join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id).where(
        PerformanceProject.status == PROJECT_STATUS_STARTED,
        PerformanceProjectNodeSnapshot.node_type != "result_view",
        or_(PerformanceProjectNodeSnapshot.node_type != "result_reconsideration", valid_reconsideration_task()),
        handler_condition,
    )


@router.get("/workbench/summary")
async def workbench_summary(
    cycle_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    access = await resolve_frontend_access(db, context)
    rows = _frontend_cycle_rows(access, cycle_id, access.workbench_projects)
    projects = await _workbench_project_payloads(rows, access, db)
    nodes, _tasks, workflows, _templates = await _frontend_project_data(rows, db)
    actors = {project.id: access.actor_refs_by_cycle.get(project.cycle_ref, access.actor_ref) for project, _ in rows}
    handler_conditions = [and_(PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref, task_handler_condition(actors[project.id]))
        for project, _cycle in rows if actors[project.id]]
    task_rows = (await db.execute(_workbench_task_statement(or_(*handler_conditions)).order_by(
        PerformanceProjectNodeSnapshot.node_order, PerformanceNodeTask.id,
    ))).all() if handler_conditions else []
    task_rows = await visible_task_rows(db, context, task_rows, actors, node_first=True)
    tasks_by_project = {}
    for node, task in task_rows:
        tasks_by_project.setdefault(node.project_id, []).append((node, task))
    snapshots = {}
    now = datetime.now(UTC)
    calibration_done = await workbench_completion(db, task_rows, {p.id: p for p, _ in rows}, actors, context, now)
    stages = _cycle_stage_index(rows[0][1]) if rows else {}
    for project, _cycle in rows:
        workflow = workflows.get(int((project.settings or {}).get("template_id") or 0))
        names = _workflow_node_names(workflow)
        project_tasks = tasks_by_project.get(project.id, [])
        project_map = {project.id: project}
        snapshots[str(project.id)] = {
            "timeline": _timeline_payload(project, [node for node in nodes.get(project.id, []) if node.node_type != "result_reconsideration"], names, now),
            "pending": _workbench_task_groups(project_tasks, "pending", project_map, names, now, calibration_done, stages=stages,
                review_task_ids=access.task_ids_by_project.get(project.id, set())),
            "completed": _workbench_task_groups(project_tasks, "completed", project_map, names, now, calibration_done),
        }
    for project in projects:
        project_id = project["project_id"]
        visible_ids = access.visible_node_ids_by_project.get(project_id, set())
        project["has_own_result_view"] = project_id in access.member_project_ids and any(
            node.node_type == "result_view" and node.id in visible_ids for node in nodes.get(project_id, [])
        )
    return {"projects": projects, "snapshots": snapshots}


@router.get("/workbench/tasks")
async def workbench_tasks(project_id: int | None = None, state: str = Query(default="pending", pattern="^(pending|completed)$"), context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session)):
    actor = await resolve_trusted_performance_actor(db, context)
    handler = str(actor.actor_ref)
    state = state if isinstance(state, str) else "pending"
    stmt = _workbench_task_statement(task_handler_condition(handler))
    if project_id is not None:
        stmt = stmt.where(PerformanceNodeTask.project_id == project_id)
    rows = (await db.execute(stmt.order_by(PerformanceProjectNodeSnapshot.node_order, PerformanceNodeTask.id))).all()
    rows = await visible_task_rows(db, context, rows, handler, node_first=True)
    project = await db.get(PerformanceProject, project_id) if project_id is not None else None
    template_names = await _template_node_names(db, project) if project else {}
    projects = {project_id: project} if project_id is not None else {}
    missing_ids = {node.project_id for node, _task in rows} - projects.keys()
    if missing_ids:
        projects.update({item.id: item for item in (await db.execute(select(PerformanceProject).where(
            PerformanceProject.id.in_(missing_ids),
        ))).scalars().all()})
    now = datetime.now(UTC)
    calibration_done = await workbench_completion(db, rows, projects, dict.fromkeys(projects, handler), context, now)
    return _workbench_task_groups(rows, state, projects, template_names, now, calibration_done)


def _workbench_task_groups(rows, state, projects, template_names, now, calibration_done, *, stages=None, review_task_ids=()):
    grouped: dict[int, tuple[PerformanceProjectNodeSnapshot, list[PerformanceNodeTask]]] = {}
    for node, task in rows:
        current_project = projects.get(node.project_id)
        if node.node_type == "calibration":
            if task.id not in calibration_done:
                continue
        elif state == "pending" and not _task_is_available(task, node, current_project, now):
            continue
        if node.id not in grouped:
            grouped[node.id] = (node, [])
        grouped[node.id][1].append(task)
    result = []
    for node, tasks in sorted(grouped.values(), key=lambda item: item[0].node_order):
        if node.node_type == "calibration":
            pending_tasks = [task for task in tasks if not calibration_done[task.id]]
        else:
            pending_tasks = [task for task in tasks if not _task_completed(task)]
        if state == "pending":
            visible_tasks = pending_tasks
        elif pending_tasks:
            continue
        else:
            visible_tasks = tasks
        if not visible_tasks:
            continue
        first_task = visible_tasks[0]
        current_project = projects.get(node.project_id)
        available_at, due_at = _task_window(first_task, node, current_project)
        raw_node = (node.config or {}).get("template") or {}
        item = {"node_id": node.node_id, "node_type": node.node_type, "node_name": template_names.get(node.node_id, node.name), "executor_role_code": node_role_code(raw_node), "pending_count": len(pending_tasks), "completed_count": len(tasks) - len(pending_tasks), "overdue_count": 0, "task_id": first_task.id, "available_at": available_at, "due_at": due_at, "action_url": f"/performance/review?node={node.node_id}"}
        if state == "pending" and stages and all(task.id in review_task_ids for task in visible_tasks):
            if stage := _entry_cycle_stage(stages, current_project, node, raw_node):
                item["cycle_stage"] = stage
        result.append(item)
    return result


async def _snapshot_team_people(db, members):
    """返回成员快照对应的授权快照全量人员（含上级链），key=(snapshot_id, employee_no) → (display_name, direct_supervisor_employee_no)。"""
    snapshot_ids = {member.snapshot_id for member in members}
    if not snapshot_ids:
        return {}
    rows = (await db.execute(
        select(
            PerformanceProjectMemberSnapshot.id,
            PerformanceAuthorizationSnapshotPerson.employee_no,
            PerformanceAuthorizationSnapshotPerson.display_name,
            PerformanceAuthorizationSnapshotPerson.direct_supervisor_employee_no,
        )
        .join(PerformanceAuthorizationSnapshotPerson, PerformanceAuthorizationSnapshotPerson.snapshot_id == PerformanceProjectMemberSnapshot.source_snapshot_id)
        .where(PerformanceProjectMemberSnapshot.id.in_(snapshot_ids))
    )).all()
    return {(snapshot_id, employee_no): (display_name, direct_supervisor_employee_no) for snapshot_id, employee_no, display_name, direct_supervisor_employee_no in rows}


def _team_chain_paths(member: PerformanceProjectMember, team_people: dict[tuple[int, str], tuple[str | None, str | None]]) -> list[tuple[str, ...]]:
    """沿 direct_supervisor_employee_no 向上追溯上级链，返回从最顶层上级到直属上级的各级路径。无上级/断链 → [("--",)]。"""
    chain: list[str] = []
    visited: set[str] = set()
    current = getattr(member, "direct_supervisor_employee_no", None)
    while current and current.strip() and current not in visited:
        visited.add(current)
        display, direct = team_people.get((member.snapshot_id, current), (None, None))
        chain.append(display if display and display.strip() else f"{current}（未录入）")
        current = direct if direct and direct.strip() and direct != current else None
    if not chain:
        return [("--",)]
    full = tuple(reversed(chain))
    return [full[:depth] for depth in range(1, len(full) + 1)]


async def _snapshot_supervisor_names(db, members):
    snapshot_ids = {member.snapshot_id for member in members if getattr(member, "direct_supervisor_employee_no", None)}
    supervisor_nos = {member.direct_supervisor_employee_no for member in members if getattr(member, "direct_supervisor_employee_no", None)}
    if not snapshot_ids:
        return {}
    rows = (await db.execute(
        select(PerformanceProjectMemberSnapshot.id, PerformanceAuthorizationSnapshotPerson.employee_no, PerformanceAuthorizationSnapshotPerson.display_name)
        .join(PerformanceAuthorizationSnapshotPerson, PerformanceAuthorizationSnapshotPerson.snapshot_id == PerformanceProjectMemberSnapshot.source_snapshot_id)
        .where(PerformanceProjectMemberSnapshot.id.in_(snapshot_ids), PerformanceAuthorizationSnapshotPerson.employee_no.in_(supervisor_nos))
    )).all()
    return {(snapshot_id, employee_no): name for snapshot_id, employee_no, name in rows}


async def _communication_progress(db, project, employee_nos):
    rows = (await db.execute(
        select(PerformanceNodeTask, PerformanceProjectNodeSnapshot)
        .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id)
        .where(
            PerformanceNodeTask.project_id == project.id,
            PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceProjectNodeSnapshot.project_id == project.id,
            PerformanceProjectNodeSnapshot.node_type == "evaluation",
            PerformanceNodeTask.task_kind == "evaluation",
            PerformanceNodeTask.revoked_at.is_(None),
            PerformanceNodeTask.member_snapshot_id == _latest_member_snapshot_statement(project.id),
            PerformanceNodeTask.status.in_(["pending", "completed"]),
            PerformanceNodeTask.target_employee_no.in_(employee_nos),
        )
    )).all()
    reviewers = {employee: {} for employee in employee_nos}
    for task, node in rows:
        if node_role_code((node.config or {}).get("template") or {}) != ROLE_REVIEWER_360:
            continue
        people = reviewers.get(task.target_employee_no)
        if people is not None:
            people[task.handler_ref] = people.get(task.handler_ref, False) or _task_completed(task)
    return {employee: f"{sum(people.values())}/{len(people)}" for employee, people in reviewers.items()}


def _evaluate_ratio_payload(people, person_by_no, *, avatar_bindings=None):
    evaluated, pending = [], []
    for no, done in people.items():
        identity = person_by_no.get(no, {})
        person = {"name": identity.get("name", no), "dimission": identity.get("dimission", False)}
        (evaluated if done else pending).append(person)
        if avatar_bindings is not None and identity:
            avatar_bindings.append((person, no, ""))
    return {
        "completion": f"{len(evaluated)}/{len(people)}",
        "evaluated": evaluated,
        "pending": pending,
        "dimission_count": sum(1 for person in [*evaluated, *pending] if person["dimission"]),
        "invite_stage": "not_started" if not people else ("ended" if all(people.values()) else "in_progress"),
    }


async def _communication_progress_detail(db, project, employee_nos, *, viewer_ref=None, rows=None, avatar_bindings_by_employee=None, omit_anonymous=False, member_snapshot_id=None):
    """360° 评估率弹窗数据：评估人名单（含完成状态与离职）、完成比例、评估阶段。

    与 _communication_progress 同源查询，但补充每位评估人的 display_name / 离职状态，
    供成员列表「360° 评估率」hover 弹窗三态渲染（空态 / 双分组 / 离职说明）。
    """
    config = ((project.settings or {}).get("anonymous_360_snapshot") or {}).get("config") or {} if getattr(project, "settings", None) else {}
    anonymous_employees = set()
    if config.get("enable"):
        anonymous_employees = set(employee_nos) if config.get("anonymous_object") != "reviewee" else {viewer_ref}
    if omit_anonymous:
        employee_nos = set(employee_nos) - anonymous_employees
        if not employee_nos:
            return {}
    if rows is None:
        snapshot_id = member_snapshot_id if member_snapshot_id is not None else _latest_member_snapshot_statement(project.id)
        rows = (await db.execute(
            select(PerformanceNodeTask, PerformanceProjectNodeSnapshot)
            .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id)
            .where(
                PerformanceNodeTask.project_id == project.id,
                PerformanceNodeTask.cycle_ref == project.cycle_ref,
                PerformanceProjectNodeSnapshot.project_id == project.id,
                PerformanceProjectNodeSnapshot.node_type == "evaluation",
                PerformanceNodeTask.task_kind == "evaluation",
                PerformanceNodeTask.revoked_at.is_(None),
                PerformanceNodeTask.member_snapshot_id == snapshot_id,
                PerformanceNodeTask.status.in_(["pending", "completed"]),
                PerformanceNodeTask.target_employee_no.in_(employee_nos),
            )
        )).all()
    reviewers: dict[str, dict[str, bool]] = {employee: {} for employee in employee_nos}
    handler_nos: set[str] = set()
    for task, node in rows:
        if node_role_code((node.config or {}).get("template") or {}) != ROLE_REVIEWER_360:
            continue
        people = reviewers.get(task.target_employee_no)
        if people is not None:
            handler_ref = str(task.handler_ref)
            people[handler_ref] = people.get(handler_ref, False) or _task_completed(task)
            handler_nos.add(handler_ref)
    # 解析评估人姓名与离职状态（source_snapshot_id → snapshot person）
    # 项目成员挂在最新成员快照下（project_id 在 PerformanceProjectMemberSnapshot 上）
    if member_snapshot_id is not None:
        member_snapshots = {member_snapshot_id}
    else:
        member_snapshots = set((await db.execute(
            select(PerformanceProjectMemberSnapshot.id).where(PerformanceProjectMemberSnapshot.id == _latest_member_snapshot_statement(project.id))
        )).scalars().all()) if reviewers else set()
    people_rows = []
    if member_snapshots and handler_nos:
        people_rows = (await db.execute(
            select(PerformanceProjectMemberSnapshot.id, PerformanceAuthorizationSnapshotPerson.employee_no, PerformanceAuthorizationSnapshotPerson.display_name, PerformanceAuthorizationSnapshotPerson.live_employment_status, PerformanceAuthorizationSnapshotPerson.employment_status)
            .join(PerformanceAuthorizationSnapshotPerson, PerformanceAuthorizationSnapshotPerson.snapshot_id == PerformanceProjectMemberSnapshot.source_snapshot_id)
            .where(PerformanceProjectMemberSnapshot.id.in_(member_snapshots), PerformanceAuthorizationSnapshotPerson.employee_no.in_(handler_nos))
        )).all()
    person_by_no: dict[str, dict] = {}
    for _, employee_no, display_name, live_status, emp_status in people_rows:
        person_by_no.setdefault(employee_no, {"name": display_name, "dimission": bool((live_status or emp_status) == "离职")})
    payload = {}
    for employee, people in reviewers.items():
        anonymous = employee in anonymous_employees
        bindings = avatar_bindings_by_employee.setdefault(employee, []) if not anonymous and avatar_bindings_by_employee is not None else None
        ratio = _evaluate_ratio_payload(people, person_by_no, avatar_bindings=bindings)
        if anonymous:
            ratio.update(evaluated=[], pending=[], dimission_count=0)
        payload[employee] = ratio
    return payload


async def _previous_member_position_levels(db, project, employee_nos):
    current_start = select(PerformanceCycle.start_at).where(PerformanceCycle.cycle_ref == project.cycle_ref).scalar_subquery()
    previous_ref = select(PerformanceCycle.cycle_ref).where(PerformanceCycle.start_at < current_start).order_by(
        PerformanceCycle.start_at.desc(), PerformanceCycle.id.desc(),
    ).limit(1).scalar_subquery()
    latest_snapshots = select(func.max(PerformanceProjectMemberSnapshot.id)).where(
        PerformanceProjectMemberSnapshot.cycle_ref == previous_ref,
    ).group_by(PerformanceProjectMemberSnapshot.project_id)
    rows = (await db.execute(select(PerformanceProjectMember.employee_no, PerformanceProjectMember.position_level).where(
        PerformanceProjectMember.snapshot_id.in_(latest_snapshots), PerformanceProjectMember.employee_no.in_(employee_nos),
    ))).all()
    levels = {}
    for employee_no, level in rows:
        levels.setdefault(employee_no, set()).add(level if level and level.strip() else None)
    return {employee: next(iter(values)) if len(values) == 1 else None for employee, values in levels.items()}


async def _previous_published_position_levels(db, project, employee_nos):
    current = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
    if current is None:
        return {}
    rows = (await db.execute(
        select(PerformanceResultOpening, PerformanceCycle)
        .join(PerformanceCycle, PerformanceCycle.cycle_ref == PerformanceResultOpening.cycle_ref)
        .where(
            PerformanceCycle.start_at < current.start_at,
            PerformanceResultOpening.employee_no.in_(employee_nos),
        )
        .order_by(PerformanceCycle.start_at.desc(), PerformanceCycle.id.desc())
    )).all()
    latest_cycles = {}
    levels = {}
    for opening, cycle in rows:
        previous = latest_cycles.setdefault(opening.employee_no, cycle.id)
        if previous == cycle.id:
            levels.setdefault(opening.employee_no, set()).add(opening.published_position_level)
    return {employee: next(iter(values)) if len(values) == 1 else None for employee, values in levels.items()}


async def _communication_final_rating_values(project, rows, db, *, for_filter=False, include_schema=False, fields_only=False):
    communication_rows = [(task, member) for task, node, member in rows if node.node_type == "result_communication"]
    if project is None or not (communication_rows or include_schema):
        return [], {}
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
    final_node = _final_result_snapshot(nodes)
    if final_node is None:
        return [], {}
    metadata = _task_rating_metadata(await _matrix_node_schema(final_node, project, db))
    if not metadata or not communication_rows or fields_only:
        return metadata, {}
    employee_nos = {task.target_employee_no for task, _member in communication_rows}
    snapshot_ids = {task.member_snapshot_id for task, _member in communication_rows}
    tasks = list((await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.node_snapshot_id.in_([node.id for node in nodes]),
        PerformanceNodeTask.member_snapshot_id.in_(snapshot_ids),
        PerformanceNodeTask.target_employee_no.in_(employee_nos),
        PerformanceNodeTask.revoked_at.is_(None),
    ).order_by(PerformanceNodeTask.id))).scalars().all())
    results = await _effective_project_results(project, nodes, tasks, db)
    if for_filter:
        return metadata, {key: {
            item["key"]: str(option["id"]) if option is not None and option.get("id") is not None else None
            for item in metadata
            for option in [_matrix_rating_value(result["answers"].get(item["answer_key"]), item["options"])]
        } for key, result in results.items()}
    return metadata, {key: _rating_values_from_answers(result["answers"], metadata) for key, result in results.items()}


def _review_task_scope_conditions(project_id, node_id, phase_id):
    conditions = (
        PerformanceNodeTask.project_id == project_id,
        PerformanceProjectNodeSnapshot.project_id == project_id,
        PerformanceProjectNodeSnapshot.node_id == node_id,
    )
    if isinstance(phase_id, str) and phase_id:
        conditions += (PerformanceNodeTask.phase_id == phase_id,)
    return conditions


async def _workbench_task_member_rows(db, scope, handler):
    statement = (
        select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProjectMember)
        .select_from(PerformanceNodeTask)
        .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id)
        .join(PerformanceProjectMember, (
            (PerformanceProjectMember.snapshot_id == PerformanceNodeTask.member_snapshot_id)
            & (PerformanceProjectMember.employee_no == PerformanceNodeTask.target_employee_no)
        ), isouter=True)
        .where(*scope, task_handler_condition(handler))
        .where(or_(PerformanceProjectNodeSnapshot.node_type != "result_reconsideration", select(PerformanceResultReconsideration.id).where(
            PerformanceResultReconsideration.project_id == PerformanceNodeTask.project_id,
            PerformanceResultReconsideration.member_snapshot_id == PerformanceNodeTask.member_snapshot_id,
            PerformanceResultReconsideration.node_snapshot_id == PerformanceNodeTask.node_snapshot_id,
            PerformanceResultReconsideration.employee_no == PerformanceNodeTask.target_employee_no,
            PerformanceResultReconsideration.withdrawn_at.is_(None),
        ).exists()))
    )
    rows = (await db.execute(statement.order_by(PerformanceNodeTask.id))).all()
    return [row for row in rows if getattr(row[0], "revoked_at", None) is None and (row[1].node_type != "calibration" or calibration_task_scope(row[0], row[1]))]


async def _communication_filter_data(project, rows, context, handler, db, *, fields_only=False, include_hrbp=False, filter_keys=None):
    from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
    from app.performance.member_columns_service import column_schema, SNAPSHOT_PROFILE_FIELDS
    from app.performance.member_filters_service import rating_filter_field, stage_filter_field

    rules = await load_subject_visibility_rules(db)
    with subject_read_batch(db):
        visible = [set(rules[await resolve_subject_visibility_role(db, context, handler, member, node, project)])
                   for task, node, member in rows]
    nodes = list({node.id: node for _task, node, _member in rows}.values())
    allowed = set().union(*visible)
    rating_values_needed = filter_keys is None or any(key.startswith("rating:") for key in filter_keys)
    metadata, ratings = await _communication_final_rating_values(project, rows, db, for_filter=True, fields_only=fields_only or not rating_values_needed)
    available = SNAPSHOT_PROFILE_FIELDS | {"previous_position_level", "hrbp"}
    schema = column_schema(metadata, allowed, nodes, "evaluation", available_profile_fields=available)
    schema["_filter_fields"] = [stage_filter_field(node) for node in nodes] + [rating_filter_field(item) for item in metadata]
    if fields_only:
        return [], schema
    keys = allowed if filter_keys is None else allowed & filter_keys
    supervisors = await _snapshot_supervisor_names(db, [member for _, _, member in rows if member]) if "direct_supervisor" in keys else {}
    levels = await _previous_published_position_levels(db, project, {task.target_employee_no for task, _, _ in rows}) if "position_level" in allowed and (filter_keys is None or "previous_position_level" in filter_keys) else {}
    hrbp_scopes = await load_cycle_hrbp_scopes(db, project.cycle_ref) if include_hrbp and "hrbp" in allowed else []
    projected_keys = _member_projection_keys(filter_keys) if filter_keys is not None else None
    people_cache, row_schemas = {}, {}
    items = []
    for (task, node, member), fields in zip(rows, visible):
        employee_no = task.target_employee_no
        supervisor = getattr(member, "direct_supervisor_employee_no", None)
        family, category = getattr(member, "job_family", None), getattr(member, "job_category", None)
        data = {
            "task_id": task.id, "employee_no": employee_no, "display_name": member.display_name if member else employee_no,
            "ratings": ratings.get((task.member_snapshot_id, employee_no), {}),
            "department": organization_leaf(member) if member else None,
            "department_path": (organization_path(member) or member.organization_ref) if member else None,
            "job_family": family, "job_category": category, "job_sequence": format_job_sequence(family, category),
            "position_level": getattr(member, "position_level", None), "previous_position_level": levels.get(employee_no),
            "hire_date": getattr(member, "hire_date", None), "employee_type": getattr(member, "employee_type", None),
            "direct_supervisor": {"value": supervisor, "label": supervisors.get((member.snapshot_id, supervisor))} if supervisor else None,
        }
        stage_key = f"stage:{node.node_id}"
        stages = None
        if projected_keys is None or stage_key in projected_keys:
            stages = {stage_key: "completed" if _task_completed(task) else _review_task_status(task, *[
                value.isoformat() if value else None for value in _task_window(task, node, project)])}
        row_key = (node.id, frozenset(fields))
        if row_key not in row_schemas:
            row_schema = column_schema(metadata, fields, [node], "evaluation", available_profile_fields=available)
            if projected_keys is not None:
                row_schema = {"allowed_column_keys": [key for key in row_schema["allowed_column_keys"] if key in projected_keys]}
            row_schemas[row_key] = row_schema
        item = {key: data[key] for key in ("task_id", "employee_no", "display_name")}
        _member_row_column_values(data, row_schemas[row_key], stages=stages)
        item["column_values"] = data["column_values"]
        if member is not None and "hrbp" in item["column_values"]:
            matches = matching_hrbp_employee_nos(member, hrbp_scopes)
            if matches:
                people = await _delegation_snapshot_people(db, member.snapshot_id, people_cache)
                item["filter_values"] = {"hrbp": [_person_filter_option(no, people) for no in sorted(matches)]}
        items.append(item)
    return items, schema


async def _communication_review_filter_items(cycle_id, context, db, project_id, node_id, phase_id, *, fields_only=False, include_hrbp=False):
    project = await db.scalar(select(PerformanceProject)
        .join(PerformanceCycle, PerformanceCycle.cycle_ref == PerformanceProject.cycle_ref)
        .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.project_id == PerformanceProject.id)
        .where(PerformanceCycle.id == cycle_id, PerformanceProject.id == project_id,
               PerformanceProjectNodeSnapshot.node_id == node_id, PerformanceProjectNodeSnapshot.node_type == "result_communication")
        .limit(1))
    if project is None:
        return None
    if context.management_role:
        raise HTTPException(422, "MANAGEMENT_REVIEW_SCOPE_CONFLICT")
    handler = str((await resolve_trusted_performance_actor(db, context)).actor_ref)
    scope = _review_task_scope_conditions(project_id, node_id, phase_id)
    rows = await _workbench_task_member_rows(db, (*scope, PerformanceProjectNodeSnapshot.node_type == "result_communication"), handler)
    rows = await visible_task_rows(db, context, rows, handler)
    if not rows:
        raise HTTPException(403, "REVIEW_ANALYSIS_FORBIDDEN")
    return await _communication_filter_data(project, rows, context, handler, db, fields_only=fields_only, include_hrbp=include_hrbp)


def _is_review_analysis_node(node):
    return (node.node_type in {"evaluation", "manager_review", "project_review"}
            and not _report_self_node(node)
            and ((node.config or {}).get("template") or {}).get("executor_role_code") != "assessment.reviewer_360")


async def _latest_review_member_rows(rows, project, db):
    if getattr(project, "status", None) != PROJECT_STATUS_STARTED or not any(
        _is_review_analysis_node(node) for _, node, _ in rows
    ):
        return rows
    snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
    return [row for row in rows if not _is_review_analysis_node(row[1]) or (
        row[0].member_snapshot_id == snapshot_id and row[0].cycle_ref == project.cycle_ref
    )]


async def _review_analysis_scope(cycle_id, context, db, *, project_id=None, node_id=None, phase_id=None):
    if context.management_role:
        raise HTTPException(422, "MANAGEMENT_REVIEW_SCOPE_CONFLICT")
    actor = await resolve_trusted_performance_actor(db, context)
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(404, "CYCLE_NOT_FOUND")
    statement = select(PerformanceProject).where(
        PerformanceProject.cycle_ref == cycle.cycle_ref,
        PerformanceProject.status == PROJECT_STATUS_STARTED,
    )
    if project_id is not None:
        statement = statement.where(PerformanceProject.id == project_id)
    projects = list((await db.execute(statement)).scalars().all())
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    scopes, visible = {}, []
    for project in projects:
        snapshot_id = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
        conditions = _review_task_scope_conditions(project.id, node_id, phase_id) if node_id is not None else (
            PerformanceNodeTask.project_id == project.id,
            PerformanceProjectNodeSnapshot.project_id == project.id,
        )
        rows = (await db.execute(select(PerformanceNodeTask.target_employee_no, PerformanceProjectNodeSnapshot)
            .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id)
            .where(*conditions, task_handler_condition(str(actor.actor_ref)),
                   PerformanceNodeTask.member_snapshot_id == snapshot_id,
                   PerformanceNodeTask.cycle_ref == cycle.cycle_ref,
                   PerformanceNodeTask.revoked_at.is_(None)))).all() if snapshot_id is not None else []
        employees = {employee_no for employee_no, node in rows if employee_no not in excluded and _is_review_analysis_node(node)}
        if employees:
            scopes[project.id] = employees
            visible.append(project)
    if not visible:
        raise HTTPException(403, "REVIEW_ANALYSIS_FORBIDDEN")
    return cycle, visible, scopes


@router.get("/review/calibration-analysis/{analysis_kind}")
async def calibration_analysis(
    analysis_kind: Literal["matrix", "matrix-members", "statistics", "comparison", "statistics-members", "comparison-members", "members", "filter-options"],
    cycle_id: int = Query(..., ge=1),
    scope_keys: str = Query(..., max_length=65536),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    filters: str | None = None,
    dimension: Literal["level", "tenure", "department", "team", "sequence"] = "department",
    indicator_key: str | None = None,
    kind: Literal["self-final", "dimension", "history"] = "self-final",
    x_key: str | None = None,
    y_key: str | None = None,
    history_cycle_id: int | None = Query(default=None, ge=1),
    row_key: str | None = None,
    rating_key: str | None = None,
    x_rating_key: str | None = None,
    y_rating_key: str | None = None,
    matrix_level: str | None = None,
    matrix_rating: str | None = None,
    matrix_bu: str | None = None,
    key: str | None = None,
    keyword: str | None = Query(default=None, max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    sort_by: str | None = None,
    sort_order: Literal["asc", "desc"] | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    fields_only: bool = False,
    candidates_only: bool = False,
):
    from app.performance import calibration_workspace_service as workspace
    from app.performance.member_filters_service import member_filter_fields, member_filter_options
    try:
        keys = json.loads(scope_keys)
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(422, "INVALID_CALIBRATION_SCOPE_KEYS")
    authorized, task_contexts = await workspace.analysis_scope(db, cycle_id, keys, context)
    if analysis_kind == "filter-options" and key is not None and (not key.strip() or len(key) > 256):
        raise HTTPException(422, "INVALID_MEMBER_FILTER")
    authorized, filter_items, filter_schema = await workspace.filtered_analysis_scope(
        db, authorized, context, filters, options=analysis_kind == "filter-options",
        fields_only=fields_only and analysis_kind == "filter-options", field_key=key,
    )
    cycle, projects, scopes = authorized
    if analysis_kind == "filter-options":
        return {"fields": member_filter_fields(filter_schema)} if fields_only else member_filter_options(filter_items, filter_schema, key=key, keyword=keyword)
    people_filter = _report_people_filter(keyword, employee_no, candidates_only) if analysis_kind in {"statistics-members", "comparison-members"} else None
    employees = None
    if analysis_kind in {"matrix", "matrix-members"}:
        matrix = await _aggregate_project_matrix(
            projects, scopes, context, db, reject_conflicts=True, indicator_key=indicator_key,
            hydrate_people=analysis_kind == "matrix", calibration_default=True,
        )
        if analysis_kind == "matrix":
            result = matrix.model_dump()
            for row in result["pending_rows"] + result["completed_rows"]:
                for cell in row["cells"].values():
                    for person in cell["people"]:
                        person.update(task_contexts.get((person["project_id"], person["employee_no"]), {}))
            return result
        all_rows = matrix.pending_rows + matrix.completed_rows
        if matrix_level is None or matrix_level not in {row.level for row in all_rows}:
            raise HTTPException(422, "INVALID_MATRIX_LEVEL")
        if matrix_rating is None or matrix_rating not in {"pending", *(rating.key for rating in matrix.ratings)}:
            raise HTTPException(422, "INVALID_RATING_KEY")
        employees = _matrix_cell_scope(all_rows, matrix_level, matrix_rating, matrix_bu)
        if employee_no is not None:
            employees = {project_id: people & {employee_no} for project_id, people in employees.items()}
    elif analysis_kind in {"statistics", "statistics-members"}:
        report, _, _, rated, rows, summary = await _report_statistics_data(
            cycle.id, dimension, context, db, None, None, indicator_key,
            authorized_scope=authorized, use_scoped_team_roots=True,
            **({"people_filter": people_filter} if people_filter is not None else {}),
        )
        if analysis_kind == "statistics":
            return report
        if row_key is not None and row_key not in rows:
            raise HTTPException(422, "INVALID_STATISTICS_ROW_KEY")
        if rating_key is not None and rating_key not in {rating.key for rating in report.ratings}:
            raise HTTPException(422, "INVALID_RATING_KEY")
        employees = summary if row_key is None else rows[row_key]
        if rating_key is not None:
            employees = {employee for employee in employees if rated[employee] == rating_key}
    elif analysis_kind in {"comparison", "comparison-members"}:
        async def history_scope_loader(previous_id):
            return await workspace.history_analysis_scope(db, previous_id, context)
        report, _, _, x, y = await _report_comparison_data(
            cycle.id, kind, context, db, None, None, x_key, y_key, history_cycle_id,
            authorized_scope=authorized, history_scope_loader=history_scope_loader,
            **({"people_filter": people_filter} if people_filter is not None else {}),
        )
        if analysis_kind == "comparison":
            return report
        if x_rating_key not in {rating.key for rating in report.xRatings} or y_rating_key not in {rating.key for rating in report.yRatings}:
            raise HTTPException(422, "INVALID_RATING_KEY")
        employees = {employee for employee in x["values"].keys() & y["values"].keys() if x["values"][employee] == x_rating_key and y["values"][employee] == y_rating_key}
    if analysis_kind == "members" and employee_no is not None:
        employees = {employee_no}
    if candidates_only and analysis_kind in {"statistics-members", "comparison-members"}:
        return await _report_candidate_page(projects, scopes, employees, page_size, db)
    if employee_no is not None and analysis_kind != "members":
        keyword = None
    result = (await _report_member_page(
        projects, scopes, employees, keyword, page, page_size, sort_by, sort_order, context, db,
        readonly=True, member_list=analysis_kind == "members",
    )).model_dump()
    for item in result["items"]:
        item.update(task_contexts[(item["project_id"], item["employee_no"])])
    return result


async def _workbench_task_analysis_cycle(project_id, db):
    project = await _get_project(db, project_id)
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
    if cycle is None:
        raise HTTPException(404, "CYCLE_NOT_FOUND")
    return cycle


async def _filtered_workbench_task_analysis_scope(authorized, context, db, filters):
    if filters:
        authorized, _, _ = await _filtered_authorized_scope(authorized, context, db, filters, readonly=True)
    return authorized


@router.get("/workbench/tasks/{node_id}/analysis/matrix/members", response_model=ProjectMemberPage)
async def workbench_task_matrix_members(
    node_id: str,
    project_id: Annotated[int, Query(ge=1)],
    matrix_level: Annotated[str, Query(min_length=1, max_length=128)],
    matrix_rating: Annotated[str, Query(min_length=1, max_length=256)],
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    phase_id: Annotated[str | None, Query(max_length=96)] = None,
    filters: str | None = None,
    matrix_bu: Annotated[str | None, Query(max_length=256)] = None,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
    sort_by: Annotated[str | None, Query(max_length=256)] = None,
    sort_order: Literal["asc", "desc"] | None = None,
    indicator_key: str | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
):
    cycle = await _workbench_task_analysis_cycle(project_id, db)
    authorized = await _review_analysis_scope(cycle.id, context, db, project_id=project_id, node_id=node_id, phase_id=phase_id)
    _, projects, scopes = await _filtered_workbench_task_analysis_scope(authorized, context, db, filters)
    matrix = await _aggregate_project_matrix(projects, scopes, context, db, reject_conflicts=True, indicator_key=indicator_key, hydrate_people=False)
    selected = _completed_matrix_cell_scope(matrix, matrix_level, matrix_rating, matrix_bu)
    if employee_no is not None:
        selected = {project_id: employees & {employee_no} for project_id, employees in selected.items()}
        keyword = None
    return await _report_member_page(projects, scopes, selected, keyword, page, page_size, sort_by, sort_order, context, db, readonly=True)


@router.get("/workbench/tasks/{node_id}/analysis/{analysis_kind}")
async def workbench_task_analysis(
    node_id: str,
    analysis_kind: Literal["matrix", "statistics", "comparison", "statistics-members", "comparison-members", "filter-options"],
    project_id: int = Query(..., ge=1),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    phase_id: str | None = Query(default=None, max_length=96),
    filters: str | None = None,
    dimension: Literal["level", "tenure", "department", "team", "sequence"] = "department",
    indicator_key: str | None = None,
    kind: Literal["self-final", "dimension", "history"] = "self-final",
    x_key: str | None = None,
    y_key: str | None = None,
    history_cycle_id: int | None = Query(default=None, ge=1),
    row_key: str | None = None,
    rating_key: str | None = None,
    x_rating_key: str | None = None,
    y_rating_key: str | None = None,
    key: str | None = None,
    keyword: str | None = Query(default=None, max_length=100),
    fields_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    sort_by: str | None = None,
    sort_order: Literal["asc", "desc"] | None = None,
    employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    candidates_only: bool = False,
):
    cycle = await _workbench_task_analysis_cycle(project_id, db)
    if analysis_kind == "filter-options":
        if key is not None and (not key.strip() or len(key) > 256):
            raise HTTPException(422, "INVALID_MEMBER_FILTER")
        communication = await _communication_review_filter_items(
            cycle.id, context, db, project_id, node_id, phase_id, fields_only=fields_only, include_hrbp=key == "hrbp",
        )
        if communication is not None:
            items, schema = communication
            return await _member_filter_options_with_avatars(db, items, schema, key=key, keyword=keyword, fields_only=fields_only)
    authorized = await _review_analysis_scope(cycle.id, context, db, project_id=project_id, node_id=node_id, phase_id=phase_id)
    if analysis_kind == "filter-options":
        _, projects, scopes = authorized
        pairs = [(project, scopes[project.id]) for project in projects]
        schema = await _management_member_schema(context, db, authorized=pairs, readonly=True)
        items = []
        if not fields_only:
            items, _, _ = await _authorized_member_rows(pairs, None, None, None, context, db, schema, readonly=True)
            if key == "hrbp":
                await _inject_management_filter_values(db, items, schema, {"hrbp"}, cycle_ref=cycle.cycle_ref, management=False)
        if fields_only or key is None or key.startswith("history_rating:"):
            await _cycle_member_history_filters(cycle.id, items, schema, context, db, fields_only=fields_only)
        return await _member_filter_options_with_avatars(db, items, schema, key=key, keyword=keyword, fields_only=fields_only)
    authorized = await _filtered_workbench_task_analysis_scope(authorized, context, db, filters)
    _, projects, scopes = authorized
    if analysis_kind == "matrix":
        return await _aggregate_project_matrix(projects, scopes, context, db, reject_conflicts=True, indicator_key=indicator_key)
    people_filter = _report_people_filter(keyword, employee_no, candidates_only) if analysis_kind in {"statistics-members", "comparison-members"} else None
    if analysis_kind in {"statistics", "statistics-members"}:
        report, _, _, rated, rows, summary = await _report_statistics_data(
            cycle.id, dimension, context, db, None, project_id, indicator_key,
            authorized_scope=authorized, use_scoped_team_roots=True,
            **({"people_filter": people_filter} if people_filter is not None else {}),
        )
        if analysis_kind == "statistics":
            return report
        if row_key is not None and row_key not in rows:
            raise HTTPException(422, "INVALID_STATISTICS_ROW_KEY")
        if rating_key is not None and rating_key not in {rating.key for rating in report.ratings}:
            raise HTTPException(422, "INVALID_RATING_KEY")
        employees = summary if row_key is None else rows[row_key]
        if rating_key is not None:
            employees = {employee for employee in employees if rated[employee] == rating_key}
    else:
        async def history_scope_loader(previous_id):
            return await _review_analysis_scope(previous_id, context, db)
        report, _, _, x, y = await _report_comparison_data(
            cycle.id, kind, context, db, None, project_id, x_key, y_key, history_cycle_id,
            authorized_scope=authorized, history_scope_loader=history_scope_loader,
            **({"people_filter": people_filter} if people_filter is not None else {}),
        )
        if analysis_kind == "comparison":
            return report
        if x_rating_key not in {rating.key for rating in report.xRatings} or y_rating_key not in {rating.key for rating in report.yRatings}:
            raise HTTPException(422, "INVALID_RATING_KEY")
        employees = {employee for employee in x["values"].keys() & y["values"].keys()
                     if x["values"][employee] == x_rating_key and y["values"][employee] == y_rating_key}
    if candidates_only:
        return await _report_candidate_page(projects, scopes, employees, page_size, db)
    return await _report_member_page(projects, scopes, employees, None if employee_no is not None else keyword, page, page_size, sort_by, sort_order, context, db, readonly=True)


async def _workbench_rating_metadata(schema_rows, db):
    rating_metadata = {}
    reconsideration_results = {}
    for task, node, _member in schema_rows:
        if node.node_type == "result_reconsideration":
            schema, answers = await _task_visible_content(task, node, db)
            metadata = _task_rating_metadata(schema, include_readonly=True)
            reconsideration_results[task.id] = (schema, metadata, _rating_values_from_answers(answers, metadata))
            node_metadata = rating_metadata.setdefault(node.id, ([], []))[1]
            for item in metadata:
                if not any(existing["key"] == item["key"] for existing in node_metadata):
                    node_metadata.append(item)
        elif node.id not in rating_metadata:
            schema = build_self_summary_schema(await _self_summary_template(task, node, db))
            rating_metadata[node.id] = (schema, _task_rating_metadata(schema))
    return rating_metadata, reconsideration_results


async def _workbench_member_column_schema(rows, project, context, handler, db, rating_metadata, communication_metadata):
    from app.performance.member_columns_service import column_schema, SNAPSHOT_PROFILE_FIELDS

    visibility_rules = await load_subject_visibility_rules(db)
    nodes = list({node.id: node for _task, node, _member in rows}.values())
    fields = set()
    roles = {}
    with subject_read_batch(db):
        for _task, node, member in rows:
            key = (node.id, getattr(member, "employee_no", None))
            if key not in roles:
                roles[key] = await resolve_subject_visibility_role(db, context, handler, member, node, project)
            fields.update(visibility_rules[roles[key]])
    schema = column_schema(
        communication_metadata or [item for _schema, metadata in rating_metadata.values() for item in metadata],
        fields, nodes, "evaluation", available_profile_fields=SNAPSHOT_PROFILE_FIELDS | {"previous_position_level"},
    )
    return schema, nodes, roles, visibility_rules


@router.get("/workbench/tasks/{node_id}/people")
async def workbench_task_people(node_id: str, project_id: int, state: str = Query(default="pending", pattern="^(pending|completed|all)$"), context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), keyword: str | None = Query(default=None, max_length=100), phase_id: str | None = Query(default=None, max_length=96), page: int | None = Query(default=None, ge=1), page_size: int = Query(default=50, ge=1, le=100), sort_by: str = Query(default="task_id", max_length=256), sort_order: str = Query(default="asc", pattern="^(asc|desc)$"), scope_key: str | None = Query(default=None, max_length=128), filters: str | None = None, employee_no: Annotated[str | None, Query(min_length=1, max_length=128)] = None, member_search: bool = False, notice: Annotated[str | None, Query(pattern=r"^[0-9a-f]{64}$")] = None):
    paged = isinstance(page, int)
    page_size = page_size if isinstance(page_size, int) else 50
    sort_by = sort_by if isinstance(sort_by, str) else "task_id"
    sort_order = sort_order if isinstance(sort_order, str) else "asc"
    actor = await resolve_trusted_performance_actor(db, context)
    handler = str(actor.actor_ref)
    scope = _review_task_scope_conditions(project_id, node_id, phase_id)
    if isinstance(scope_key, str):
        from app.performance.calibration_workspace_service import resolve_scope
        _project, _node, _actor, business_scope, _records = await resolve_scope(db, project_id, node_id, scope_key, context, phase_id=phase_id if isinstance(phase_id, str) else None)
        scope += (PerformanceNodeTask.id.in_([task.id for task in business_scope["tasks"]]),)
    if notice is not None:
        from app.performance.lifecycle_notifications import notice_member_scope
        cycle_id = await db.scalar(select(PerformanceCycle.id).join(PerformanceProject,
            PerformanceProject.cycle_ref == PerformanceCycle.cycle_ref).where(PerformanceProject.id == project_id))
        if cycle_id is None:
            raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
        allowed = await notice_member_scope(db, context, cycle_id, notice, "project_manager", node=node_id)
        scope += (PerformanceNodeTask.target_employee_no.in_(allowed.get(project_id, set())),)
    schema_rows = await _workbench_task_member_rows(db, scope, handler)
    schema_rows = await visible_task_rows(db, context, schema_rows, handler)
    project = await db.get(PerformanceProject, project_id)
    if state == "all":
        schema_rows = await _latest_review_member_rows(schema_rows, project, db)
    rows = [row for row in schema_rows if state == "all" or row[0].status == state]
    if state == "pending":
        rows = [row for row in rows if _task_is_available(row[0], row[1], project)]
    rating_metadata, reconsideration_results = await _workbench_rating_metadata(schema_rows, db)
    if filters:
        target_nos = {row[0].target_employee_no for row in rows}
        if project is not None and rows and all(node.node_type == "result_communication" for _, node, _ in rows):
            from app.performance.member_filters_service import filter_member_rows, parse_member_filters
            parsed = parse_member_filters(filters)
            keys = {condition["key"] for condition in parsed["conditions"]}
            filter_items, filter_schema = await _communication_filter_data(project, rows, context, handler, db,
                include_hrbp="hrbp" in keys, filter_keys=keys)
            if "is_manager" in keys:
                await _inject_is_manager_values(db, filter_items)
            matched = {item["task_id"] for item in filter_member_rows(filter_items, parsed, filter_schema)}
            rows = [row for row in rows if row[0].id in matched]
        elif project is not None and target_nos:
            filter_cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
            _enable_member_read_reuse(db)
            filter_schema = await _project_member_column_schema(project, target_nos, context, db, readonly=True)
            filter_items, _filter_columns = await _project_member_rows(project, target_nos, None, None, None, context, db,
                readonly=True, filter_keys=_member_filter_keys(filters))
            filter_items, _filter_schema = await _apply_member_filters(filter_items, filter_schema, filters, context, db, cycle_id=filter_cycle.id if filter_cycle else None)
            matched = {item.employee_no for item in filter_items}
            rows = [row for row in rows if row[0].target_employee_no in matched]
    if isinstance(keyword, str) and keyword.strip():
        search = keyword.strip().casefold()
        search_fields = ("display_name", "employee_no") if member_search else ("display_name", "employee_no", "organization_ref")
        rows = [row for row in rows if search in str(row[0].target_employee_no or "").casefold() or any(search in str(getattr(row[2], field, None) or "").casefold() for field in search_fields)]
        if member_search:
            distinct = {}
            for row in rows:
                distinct.setdefault(row[0].target_employee_no, row)
            rows = list(distinct.values())
    if employee_no is not None:
        rows = [row for row in rows if row[0].target_employee_no == employee_no]
    aggregate_task_id = rows[0][0].id if rows else None
    total = len(rows)
    sort_by = "display_name" if sort_by == "name" else sort_by
    allowed_sort_keys = {"task_id", "display_name", "employee_no", "department", "hire_date", "status", "due_at", "rating", "completion", "direct_supervisor", "job_sequence", "position_level", "employee_type", "previous_position_level"}
    allowed_sort_keys.update(item["key"] for _schema, metadata in rating_metadata.values() for item in metadata)
    if sort_by not in allowed_sort_keys and not sort_by.startswith(("rating:", "stage:")):
        raise HTTPException(422, "INVALID_MEMBER_SORT_KEY")
    early_page = paged and sort_by in {"task_id", "display_name", "employee_no"}
    if early_page:
        def row_sort_value(row):
            task, _node, member = row
            if sort_by == "task_id":
                return task.id
            return str(getattr(member, sort_by, None) or task.target_employee_no).casefold()
        rows.sort(key=lambda row: (row_sort_value(row), row[0].id), reverse=sort_order == "desc")
        rows = rows[(page - 1) * page_size:page * page_size]
    communication_people = {task.target_employee_no for task, node, _member in rows if node.node_type == "result_communication"}
    member_nos = {task.target_employee_no for task, _node, _member in rows}
    reviewer_avatar_bindings = {}
    progress_detail = await _communication_progress_detail(db, project, member_nos, viewer_ref=handler, avatar_bindings_by_employee=reviewer_avatar_bindings) if project and rows else {}
    progress = {employee: detail["completion"] for employee, detail in progress_detail.items()}
    supervisor_names = await _snapshot_supervisor_names(db, [member for _task, _node, member in rows if member])
    previous_levels = await _previous_published_position_levels(db, project, communication_people) if project and communication_people else {}
    communication_schema = {"include_schema": True} if employee_no is not None and any(node.node_type == "result_communication" for _, node, _ in schema_rows) else {}
    communication_metadata, communication_ratings = await _communication_final_rating_values(project, rows, db, **communication_schema)
    allowed_sort_keys.update(item["key"] for item in communication_metadata)
    if sort_by not in allowed_sort_keys and not sort_by.startswith("stage:"):
        raise HTTPException(422, "INVALID_MEMBER_SORT_KEY")
    workbench_schema, workbench_nodes, visibility_roles, visibility_rules = await _workbench_member_column_schema(
        schema_rows, project, context, handler, db, rating_metadata, communication_metadata,
    )
    schema_sort_key = "name" if sort_by == "display_name" else sort_by
    if schema_rows and schema_sort_key not in workbench_schema["sort_keys"] and sort_by not in {"task_id", "employee_no", "rating"}:
        raise HTTPException(422, "INVALID_MEMBER_SORT_KEY")
    effective_by_member = {}
    effective_needed = [(task, node, member) for task, node, member in rows if node.node_type == "calibration" or ((node.config or {}).get("template") or {}).get("include_final_result")]
    if effective_needed and project:
        snapshot_ids = {task.member_snapshot_id for task, _node, _member in effective_needed}
        effective_tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project.id,
            PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id.in_(snapshot_ids),
            PerformanceNodeTask.target_employee_no.in_({task.target_employee_no for task, _node, _member in effective_needed}),
            PerformanceNodeTask.revoked_at.is_(None),
        ).order_by(PerformanceNodeTask.id))).scalars().all())
        effective_nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project.id,
        ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
        effective_members = [member for _task, _node, member in effective_needed if member]
        effective_by_member = await _effective_project_results(project, effective_nodes, effective_tasks, db, members=effective_members)
    from app.performance.member_reminders import preload_member_reminders, reminder_source_node
    reminder_members = [member for _task, node, member in rows if member and reminder_source_node(node)]
    if reminder_members and project:
        await preload_member_reminders(project, reminder_members, context, db)
    result = []
    for task, node, member in rows:
        visibility_role = visibility_roles[(node.id, getattr(member, "employee_no", None))]
        visible_fields = visibility_rules[visibility_role]
        schema, metadata = rating_metadata[node.id]
        if node.node_type == "result_reconsideration":
            schema, metadata, ratings = reconsideration_results[task.id]
        elif node.node_type == "result_communication" and communication_metadata:
            metadata = communication_metadata
            ratings = communication_ratings.get((task.member_snapshot_id, task.target_employee_no), {item["key"]: None for item in metadata})
        elif node.node_type == "calibration" or ((node.config or {}).get("template") or {}).get("include_final_result"):
            effective = effective_by_member.get((task.member_snapshot_id, task.target_employee_no), {"answers": {}})
            ratings = _rating_values_from_answers(effective["answers"], metadata)
        else:
            ratings = _task_rating_values(task, metadata)
        single_rating = ratings[metadata[0]["key"]] if len(metadata) == 1 else None
        can_remind = False
        if isinstance(task, PerformanceNodeTask) and reminder_source_node(node):
            from app.performance.member_reminders import can_remind_member
            can_remind = await can_remind_member(project, task.target_employee_no, context, db, source_task_id=task.id)
        values = {
            "task_id": task.id,
            **({"project_id": project_id, "node_id": node.node_id, "scope_key": scope_key if isinstance(scope_key, str) else None, "can_view_detail": True} if node.node_type == "calibration" else {}),
            "aggregate_task_id": aggregate_task_id,
            "can_remind": can_remind,
            "rating_columns": [{"key": item["key"], "label": item["label"]} for item in metadata],
            "ratings": ratings,
            "rating": single_rating["label"] if single_rating else None,
            "rating_tone": None,
            "employee_no": member.employee_no if member else task.target_employee_no,
            "display_name": member.display_name if member else task.target_employee_no,
            "status": "completed" if _task_completed(task) else _review_task_status(task, *[value.isoformat() if value else None for value in _task_window(task, node, project)]),
            "phase_id": getattr(task, "phase_id", "") or None,
            "company_org": getattr(member, "company_org", None) if member else None,
            "department": organization_leaf(member) if member else None,
            "department_2": getattr(member, "department_2", None) if member else None,
            "department_3": getattr(member, "department_3", None) if member else None,
            "department_4": getattr(member, "department_4", None) if member else None,
            "department_5": getattr(member, "department_5", None) if member else None,
            "job_family": getattr(member, "job_family", None) if member else None,
            "job_category": getattr(member, "job_category", None) if member else None,
            "standard_position": getattr(member, "standard_position", None) if member else None,
            "job_sequence": format_job_sequence(getattr(member, "job_family", None), getattr(member, "job_category", None)) if member else None,
            "position_level": getattr(member, "position_level", None) if member else None,
            "hire_date": getattr(member, "hire_date", None).isoformat() if member and getattr(member, "hire_date", None) else None,
            "employee_type": getattr(member, "employee_type", None) if member else None,
            "employment_status": getattr(member, "employment_status", None) if member else None,
            "due_at": _task_window(task, node, project)[1],
            "reminder_target": getattr(task, "handler_ref", handler),
            "direct_supervisor": supervisor_names.get((member.snapshot_id, getattr(member, "direct_supervisor_employee_no", None))) if member else None,
            "hrbp": getattr(member, "hrbp_employee_no", None) if member else None,
            "completion": progress.get(task.target_employee_no, "0/0"),
            "evaluate_ratio": progress_detail.get(task.target_employee_no),
            "previous_position_level": previous_levels.get(task.target_employee_no) if "position_level" in visible_fields else None,
            "visibility_role": visibility_role,
            "visible_profile_fields": visible_fields,
        }
        masked = mask_profile_values(values, visible_fields)
        from app.performance.member_columns_service import column_schema as build_column_schema
        row_schema = build_column_schema(metadata, visible_fields, workbench_nodes, "evaluation")
        _member_row_column_values(masked, row_schema, stages={f"stage:{node.node_id}": masked.get("status")})
        result.append(masked)
    def sort_value(item):
        if sort_by.startswith("rating:"):
            return str((item.get("ratings", {}).get(sort_by) or {}).get("label") or "").casefold()
        if sort_by.startswith("stage:"):
            return str((item.get("column_values") or {}).get(sort_by) or "")
        if sort_by == "completion":
            completed, _, expected = str(item.get("completion") or "0/0").partition("/")
            return float(completed) / float(expected) if expected and float(expected) else 0
        if sort_by == "status":
            return {"pending": 0, "completed": 1, "overdue": 2, "rejected": 3}.get(item.get("status"), 0)
        value = item.get(sort_by)
        if sort_by == "rating":
            value = item.get("rating") or ""
        if isinstance(value, datetime):
            return value.timestamp()
        if sort_by == "due_at":
            return float("-inf")
        return str(value or "").casefold() if not isinstance(value, (int, float)) else value
    if not early_page:
        result.sort(key=lambda item: (sort_value(item), item.get("task_id") or 0), reverse=sort_order == "desc")
    if paged and not early_page:
        result = result[(page - 1) * page_size:page * page_size]
    tasks_by_id = {task.id: task for task, _node, _member in rows}
    await hydrate_member_identities(db, [
        (item, project_id, tasks_by_id[item["task_id"]].member_snapshot_id) for item in result
    ], context=context, verified_view_keys={
        (project_id, tasks_by_id[item["task_id"]].member_snapshot_id, item["employee_no"]) for item in result
    })
    avatar_bindings = [(item, item["employee_no"], "") for item in result]
    avatar_bindings.extend(binding for employee_no in {item["employee_no"] for item in result}
                           for binding in reviewer_avatar_bindings.get(employee_no, ()))
    await hydrate_avatar_bindings(db, avatar_bindings)
    if not paged:
        return result
    rating_columns = []
    for _schema, metadata in rating_metadata.values():
        for item in metadata:
            column = {"key": item["key"], "label": item["label"]}
            if column not in rating_columns:
                rating_columns.append(column)
    if communication_metadata:
        rating_columns = [{"key": item["key"], "label": item["label"]} for item in communication_metadata]
    return {"items": result, "total": total, "rating_columns": rating_columns, **workbench_schema}


@router.get("/workbench/tasks/{node_id}/distribution-tips")
async def workbench_task_distribution_tips(node_id: str, project_id: int, context: PerformanceAccessContext = Depends(get_performance_access_context), db: AsyncSession = Depends(get_session), phase_id: str | None = Query(default=None, max_length=96), scope_key: str | None = Query(default=None, max_length=128)):
    if isinstance(scope_key, str):
        from app.performance.calibration_completion_service import scoped_completion
        *_, response = await scoped_completion(db, project_id, node_id, phase_id if isinstance(phase_id, str) else None, scope_key, context, writable=False)
        tips = response["distribution_tips"]
        trace_stage("complete", member_count=tips["total_people"], rule_count=len(tips["rules"]))
        return tips
    """运行期绩效结果强制/建议分布提示（校准节点顶部）。

    与 /workbench/tasks/{node_id}/people 同权限、同数据源、同评级解析（021 一条计算链）：
    对校准范围内每个任务解析当前评级，按配置的分布规则计算各条件的目标人数/当前人数/差额。
    """
    trace_stage("scope")
    actor = await resolve_trusted_performance_actor(db, context)
    handler = str(actor.actor_ref)
    scope = (
        PerformanceNodeTask.project_id == project_id,
        PerformanceProjectNodeSnapshot.project_id == project_id,
        PerformanceProjectNodeSnapshot.node_id == node_id,
    )
    if isinstance(phase_id, str) and phase_id:
        scope += (PerformanceNodeTask.phase_id == phase_id,)
    statement = (
        select(PerformanceNodeTask, PerformanceProjectNodeSnapshot)
        .select_from(PerformanceNodeTask)
        .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id)
        .where(*scope)
    )
    project = await db.get(PerformanceProject, project_id)
    if project is None:
        return {"enabled": False, "total_people": 0, "rated_people": 0, "rules": [], "lines": []}
    excluded = await excluded_employee_nos(db, context, project.cycle_ref)
    statement = statement.where(task_handler_condition(handler), PerformanceNodeTask.target_employee_no.not_in(excluded))
    rows = (await db.execute(statement.order_by(PerformanceNodeTask.id))).all()
    rows = [row for row in rows if getattr(row[0], "revoked_at", None) is None and (row[1].node_type != "calibration" or calibration_task_scope(row[0], row[1]))]
    if not rows:
        return {"enabled": False, "total_people": 0, "rated_people": 0, "rules": [], "lines": []}
    node = rows[0][1]
    flow = ((project.settings or {}).get("flow_settings") or {})
    if node.node_type == "calibration":
        configured = (flow.get("node_settings") or {}).get(node.node_id, {})
        configured = configured.get("calibration") or configured
        if configured.get("force_distribution_enabled") is False:
            return {"enabled": False, "total_people": len(rows), "rated_people": 0, "rules": [], "lines": []}
    trace_stage("results", task_count=len(rows))
    schema = build_self_summary_schema(await _self_summary_template(rows[0][0], node, db))
    metadata = _task_rating_metadata(schema)
    result_context = None
    if node.node_type == "calibration" and any(isinstance(task, PerformanceNodeTask) for task, _node in rows):
        snapshot_ids = {task.member_snapshot_id for task, _node in rows}
        employee_nos = {task.target_employee_no for task, _node in rows}
        all_tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project_id,
            PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id.in_(snapshot_ids),
            PerformanceNodeTask.target_employee_no.in_(employee_nos),
            PerformanceNodeTask.revoked_at.is_(None),
        ).order_by(PerformanceNodeTask.id))).scalars().all())
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project_id,
        ).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
        members = list((await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id.in_(snapshot_ids),
            PerformanceProjectMember.employee_no.in_(employee_nos),
        ))).scalars().all())
        grouped = {}
        for task in all_tasks:
            grouped.setdefault((task.member_snapshot_id, task.target_employee_no), []).append(task)
        result_context = (nodes, grouped, {(member.snapshot_id, member.employee_no): member for member in members})
    from app.performance.calibration_completion_service import authorization_groups, distribution_tips, member_key
    groups, _records = await authorization_groups(db, project, node, [task for task, _node in rows], handler)
    ratings_by_member = {}
    for task, _node in rows:
        if node.node_type == "calibration":
            try:
                rating_answers = await _calibration_answers(task, node, schema, db, **({"result_context": result_context} if result_context is not None else {}))
            except HTTPException as error:
                if error.status_code != 409 or error.detail not in {"CALIBRATION_SOURCE_NOT_READY", "CALIBRATION_SOURCE_CONFLICT"}:
                    raise
                rating_answers = task.answers or {}
            ratings = _rating_values_from_answers(rating_answers, metadata)
        else:
            ratings = _task_rating_values(task, metadata)
        ratings_by_member[member_key(task)] = ratings
    flow = ((project.settings or {}).get("flow_settings") or {}) if project else {}
    template_id = str((project.settings or {}).get("template_id") or "")
    assessment_names = {}
    if template_id.isdigit():
        from app.performance.project_service import distribution_assessment_options
        workflow = await db.get(PerformanceTemplateWorkflow, int(template_id))
        options = distribution_assessment_options(list(workflow.nodes or []) if workflow else [], list(workflow.content_library or []) if workflow else [])
        assessment_names = {option["id"]: option["label"] for option in options}
    trace_stage("distribution", task_count=len(rows))
    tips = distribution_tips(project, node, groups, ratings_by_member, metadata, assessment_names)
    trace_stage("complete", member_count=tips["total_people"], rule_count=len(tips["rules"]))
    return tips


@router.post("/projects/{project_id}/reminder-tasks/remind")
async def remind_project_tasks(
    project_id: int,
    payload: ReminderTasksPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    project = await db.get(PerformanceProject, project_id)
    if project is None or project.status != PROJECT_STATUS_STARTED:
        raise HTTPException(status_code=404, detail="PROJECT_NOT_FOUND")
    is_admin_preview = _is_admin_preview(context)
    if context.management_role and not is_admin_preview:
        if context.management_project_id not in (None, project_id):
            raise HTTPException(status_code=403, detail="PROJECT_REMINDER_FORBIDDEN")
        cycle_id = await db.scalar(select(PerformanceCycle.id).where(PerformanceCycle.cycle_ref == project.cycle_ref))
        node = await db.scalar(select(PerformanceProjectNodeSnapshot).where(
            PerformanceProjectNodeSnapshot.project_id == project_id,
            PerformanceProjectNodeSnapshot.node_id == payload.node_id,
        ))
        if cycle_id is None or node is None or context.management_cycle_id not in (None, cycle_id):
            raise HTTPException(status_code=404, detail="PROJECT_NOT_FOUND")
        node_key = _completion_node_key(node)
        if node_key is None:
            raise HTTPException(status_code=409, detail="PROJECT_REMINDER_NODE_UNSUPPORTED")
        return await project_management_remind(CycleReminderTasksPayload(cycle_id=cycle_id,
            node_key=node_key, task_ids=payload.task_ids, skip_recently_reminded=True),
            replace(context, management_project_id=project_id, management_cycle_id=cycle_id), db)

    actor = await resolve_trusted_performance_actor(db, context)
    if not is_admin_preview:
        allowed = await db.scalar(select(PerformanceNodeTask.id).where(
            PerformanceNodeTask.project_id == project_id,
            PerformanceNodeTask.handler_ref == actor.actor_ref,
        ).limit(1))
        if allowed is None:
            raise HTTPException(status_code=403, detail="PROJECT_REMINDER_FORBIDDEN")

    task_ids = list(dict.fromkeys(payload.task_ids))
    statement = (
        select(PerformanceNodeTask, PerformanceProjectNodeSnapshot)
        .join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id)
        .where(
            PerformanceNodeTask.project_id == project_id,
            PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id == _latest_member_snapshot_statement(project_id),
            PerformanceNodeTask.id.in_(task_ids),
            PerformanceNodeTask.revoked_at.is_(None),
            PerformanceProjectNodeSnapshot.project_id == project_id,
            PerformanceProjectNodeSnapshot.node_id == payload.node_id,
            PerformanceProjectNodeSnapshot.node_type == PerformanceNodeTask.task_kind,
            select(PerformanceProjectMember.id).where(
                PerformanceProjectMember.snapshot_id == PerformanceNodeTask.member_snapshot_id,
                PerformanceProjectMember.employee_no == PerformanceNodeTask.target_employee_no,
            ).exists(),
        )
    )
    if not is_admin_preview:
        statement = statement.where(PerformanceNodeTask.handler_ref == actor.actor_ref)
    statement = statement.where(PerformanceNodeTask.target_employee_no.not_in(await excluded_employee_nos(db, context, project.cycle_ref)))
    rows = (await db.execute(statement)).all()
    tasks_by_id = {task.id: (task, node) for task, node in rows}
    accepted_task_ids: list[int] = []
    skipped_task_ids: list[int] = []
    failed_task_ids: list[int] = []
    preview_task_ids: list[int] = []
    for task_id in task_ids:
        item = tasks_by_id.get(task_id)
        if item is None:
            skipped_task_ids.append(task_id)
            continue
        task, node = item
        if task.status != "pending" or not _task_is_available(task, node, project):
            skipped_task_ids.append(task_id)
            continue
        if not is_admin_preview:
            if not await _task_edit_allowed(db, task, actor.actor_ref):
                skipped_task_ids.append(task_id)
                continue
            ok, error, _log_id = await _send_performance_task_reminder(task, project, node, context, db)
            if error == 'RECENTLY_REMINDED':
                skipped_task_ids.append(task_id)
                continue
            if not ok:
                (preview_task_ids if error == "NOTIFICATION_PREVIEW_ONLY" else failed_task_ids).append(task_id)
                continue
        accepted_task_ids.append(task_id)
        PerformanceAuditService(db).append_event(AuditEventInput(
            event_type="PERFORMANCE_TASK_REMINDER_REQUESTED",
            cycle_ref=project.cycle_ref,
            employee_no=task.target_employee_no,
            actor_type=actor.actor_type,
            actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_NODE_TASK",
            subject_ref=str(task.id),
            after_state={"action": "remind", "node_id": payload.node_id, "delivery_status": "recorded" if is_admin_preview else "sent"},
        ))
    await db.commit()
    response = {"accepted_task_ids": accepted_task_ids, "skipped_task_ids": skipped_task_ids}
    if is_admin_preview:
        return {**response, "delivery_status": "recorded"}
    delivery = "success" if accepted_task_ids and not (skipped_task_ids or failed_task_ids or preview_task_ids) else (
        "partial_success" if accepted_task_ids else "preview_only" if preview_task_ids and not failed_task_ids else "failed")
    return {**response, "failed_task_ids": failed_task_ids, "preview_task_ids": preview_task_ids, "delivery_status": delivery}


@router.post("/projects/{project_id}/copy", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def copy_project(
    project_id: int,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.cycles.manage")),
    db: AsyncSession = Depends(get_session),
    payload: ProjectCopyPayload | None = Body(default=None),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    if not _is_cycle_manager(context):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="仅周期管理员可创建项目")
    data = payload.model_dump(exclude_unset=True) if payload is not None else {}
    target_cycle_id = data.pop("target_cycle_id", None)
    target_cycle_ref = project.cycle_ref
    if target_cycle_id is not None:
        cycle = await _get_cycle(db, target_cycle_id)
        await _assert_cycle_project_view(db, cycle, context)
        target_cycle_ref = cycle.cycle_ref
    await excluded_employee_nos(db, context, project.cycle_ref)
    if target_cycle_ref != project.cycle_ref:
        await excluded_employee_nos(db, context, target_cycle_ref)
    try:
        copied = await PerformanceProjectService(db).copy_project(
            project, data, target_cycle_ref=target_cycle_ref,
            **await _project_actor(db, context),
        )
    except ProjectValidationError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return await _visible_project_response(copied, context, db)


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: int,
    context: PerformanceAccessContext = Depends(project_settings_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _get_project(db, project_id)
    if not _can_manage_project(context, project):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    try:
        await PerformanceProjectService(db).delete_project(
            project, **await _project_actor(db, context)
        )
    except ProjectValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


class RevieweeSearchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keyword: str = Field(default="", max_length=128)


class RevieweeSearchOption(PersonAvatarFields):
    value: str
    label: str
    sub_label: str | None = None
    department: str | None = None
    is_permitted: bool = True
    reason: str | None = None


class RevieweeSearchResult(BaseModel):
    items: list[RevieweeSearchOption]


class RevieweeAddPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_no: str = Field(min_length=1, max_length=64)
    visible_add_okr_notice: bool = False


class RevieweeConflictStage(BaseModel):
    stage_key: str
    stage_label: str


class RevieweeConflictResult(BaseModel):
    employee_no: str
    conflicts: list[RevieweeConflictStage]
    okr_requires_notice: bool = False


async def _project_started(db: AsyncSession, project_id: int) -> PerformanceProject:
    project = await _get_project(db, project_id)
    if project.status != PROJECT_STATUS_STARTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="PROJECT_NOT_STARTED")
    return project


async def _reviewee_management_scope(context, project, people, db):
    excluded = await excluded_employee_nos(db, context, project.cycle_ref)
    permitted = {person.employee_no for person in people} - excluded
    if not context.management_role:
        return permitted
    from app.performance.management_scope import MANAGEMENT_FEATURES, named_project_scope
    for key in MANAGEMENT_FEATURES:
        try:
            scope = await named_project_scope(context, project, db, key, candidates=people)
            return permitted if scope is None else scope & permitted
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
    raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")


@router.get("/projects/{project_id}/reviewees/search", response_model=RevieweeSearchResult)
async def search_project_reviewees(
    project_id: int,
    keyword: str = Query(default="", max_length=128),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _project_started(db, project_id)
    if not await _can_manage_project_like_overview(context, project, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期不存在")
    try:
        snapshot, people = await PerformanceProjectService(db)._cycle_snapshot_people(cycle)
    except ProjectValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if snapshot.status != AUTHORIZATION_SNAPSHOT_STATUS_LOCKED and not PerformanceProjectService.allows_draft_snapshot(cycle):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="CYCLE_SNAPSHOT_NOT_LOCKED")
    scope = await _reviewee_management_scope(context, project, people, db)
    if scope is not None:
        people = [person for person in people if person.employee_no in scope]
    member_snapshot_id = _latest_member_snapshot_statement(project_id)
    current_members = set((await db.execute(select(PerformanceProjectMember.employee_no).where(
        PerformanceProjectMember.snapshot_id == member_snapshot_id,
    ))).scalars().all())
    service = PerformanceProjectService(db)
    occupied = await service.occupied_employee_nos(project.cycle_ref, [person.employee_no for person in people], project_id=project_id)
    eligible_nos = {person.employee_no for person in service._cycle_eligible_people(people, cycle)}
    scope_groups = (project.settings or {}).get("scope_rules") or {"groups": []}
    scope_settings = {"scope_rules": scope_groups, "evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": [person.employee_no for person in people]}]}]}}
    permitted_nos = {person.employee_no for person in service._matching_people(people, scope_settings)} & eligible_nos
    items = []
    keyword_cf = keyword.strip().casefold()
    for person in people:
        searchable = " ".join(value for value in (person.display_name, person.employee_no, person.department, person.organization_ref) if value).casefold()
        if keyword_cf and keyword_cf not in searchable:
            continue
        if person.employee_no in current_members:
            items.append(RevieweeSearchOption(
                value=person.employee_no, label=person.display_name,
                sub_label=" · ".join(value for value in (person.employee_no, person.organization_ref or person.department) if value),
                department=person.organization_ref or person.department,
                is_permitted=False, reason="已在项目中",
            ))
            continue
        items.append(RevieweeSearchOption(
            value=person.employee_no, label=person.display_name,
            sub_label=" · ".join(value for value in (person.employee_no, person.organization_ref or person.department) if value),
            department=person.organization_ref or person.department,
            is_permitted=person.employee_no not in occupied and person.employee_no in permitted_nos,
            reason="已在其他项目中" if person.employee_no in occupied else "不符合周期资格或项目限定范围" if person.employee_no not in permitted_nos else None,
        ))
    items.sort(key=lambda item: (item.label, item.value))
    items = items[:50]
    await hydrate_avatar_rows(db, items, id_field="value")
    return RevieweeSearchResult(items=items)


@router.post("/projects/{project_id}/reviewees/conflict-check", response_model=RevieweeConflictResult)
async def check_project_reviewee_conflict(
    project_id: int,
    payload: RevieweeAddPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    project = await _project_started(db, project_id)
    if not await _can_manage_project_like_overview(context, project, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期不存在")
    await require_other_employee(db, context, project.cycle_ref, payload.employee_no)
    if context.management_role:
        _snapshot, people = await PerformanceProjectService(db)._cycle_snapshot_people(cycle)
        scope = await _reviewee_management_scope(context, project, people, db)
        if scope is not None and payload.employee_no not in scope:
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    member_snapshot_id = _latest_member_snapshot_statement(project_id)
    already = await db.scalar(select(PerformanceProjectMember.id).where(
        PerformanceProjectMember.snapshot_id == member_snapshot_id,
        PerformanceProjectMember.employee_no == payload.employee_no,
    ))
    conflicts: list[RevieweeConflictStage] = []
    if already is not None:
        conflicts.append(RevieweeConflictStage(stage_key="member", stage_label="已在当前项目中"))
    owned_elsewhere = await PerformanceProjectService(db).occupied_employee_nos(project.cycle_ref, [payload.employee_no], project_id=project_id)
    if owned_elsewhere:
        conflicts.append(RevieweeConflictStage(stage_key="other_project", stage_label="已参加本周期其他项目"))
    return RevieweeConflictResult(employee_no=payload.employee_no, conflicts=conflicts)


@router.post("/projects/{project_id}/reviewees", response_model=RevieweeSearchOption, status_code=status.HTTP_201_CREATED)
async def add_project_reviewee(
    project_id: int,
    payload: RevieweeAddPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    """等价飞书 root/add_v2：添加被评估人 = 一次写入最新成员快照 + 为新成员构建全部已配置节点任务。

    快照模型：本接口不新建快照版本，向最新成员快照追加成员、为新成员按节点快照建任务树。
    成员列表 / 总览完成率 / 矩阵 / 统计报表均查同一快照，落库即全链路一致，无需分别刷新。
    """
    project = await _project_started(db, project_id)
    if not await _can_manage_project_like_overview(context, project, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref).with_for_update())
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期不存在")
    await db.refresh(project, with_for_update=True)
    if project.status != PROJECT_STATUS_STARTED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="PROJECT_NOT_STARTED")
    if not await _can_manage_project_like_overview(context, project, db):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权管理当前项目")
    try:
        snapshot, people = await PerformanceProjectService(db)._cycle_snapshot_people(cycle)
    except ProjectValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    if snapshot.status != AUTHORIZATION_SNAPSHOT_STATUS_LOCKED and not PerformanceProjectService.allows_draft_snapshot(cycle):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="CYCLE_SNAPSHOT_NOT_LOCKED")
    scope = await _reviewee_management_scope(context, project, people, db)
    if scope is not None and payload.employee_no not in scope:
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    from app.people_avatar import queue_avatar_refresh
    from app.performance.member_service import add_member

    person = await add_member(db, project, cycle, people, payload.employee_no,
                              actor_type=context.subject_type, actor_id=context.subject_id,
                              visible_add_okr_notice=payload.visible_add_okr_notice)
    await queue_avatar_refresh(db, [person.employee_no])
    await db.commit()
    queue_okr_people([person.employee_no, getattr(person, 'direct_supervisor_employee_no', None)])
    result = RevieweeSearchOption(
        value=person.employee_no, label=person.display_name,
        sub_label=" · ".join(value for value in (person.employee_no, person.organization_ref or person.department) if value),
        department=person.organization_ref or person.department,
        is_permitted=True, reason=None,
    )
    await hydrate_avatar_rows(db, [result], id_field="value")
    return result


@router.delete("/projects/{project_id}/members/{employee_no}")
async def remove_project_member(
    project_id: int,
    employee_no: str,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    root_review_id: int | None = Query(default=None, ge=1),
):
    """删除当前项目本周期的被评估人及其评估数据，同步范围条件和实际成员统计。"""
    project = await _project_started(db, project_id)
    scope = await _project_data_scope(context, project, db, "performance.frontend.manage-evaluatees")
    if scope is not None and employee_no not in scope:
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    cycle = await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref).with_for_update())
    if cycle is None:
        raise HTTPException(status_code=404, detail="周期不存在")
    await db.refresh(project, with_for_update=True)
    if project.status != PROJECT_STATUS_STARTED:
        raise HTTPException(status_code=409, detail="PROJECT_NOT_STARTED")
    scope = await _project_data_scope(context, project, db, "performance.frontend.manage-evaluatees")
    if scope is not None and employee_no not in scope:
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    from app.performance.member_service import remove_member
    await remove_member(db, project, employee_no, actor_type=context.subject_type,
                        actor_id=context.subject_id, root_review_id=root_review_id)
    await db.commit()
    return {"code": 0, "data": {}, "msg": "操作成功"}


from app.performance.member_reminders import router as member_reminders_router

router.include_router(member_reminders_router)
