"""Performance focus groups (人员组) API.

契约对齐 REA 实测飞书「人员组管理」页：
- 列表：按 cycle + tab（semester | project）拉取，一次拿全量（切换页签不发新请求）
- priority check：进入页面时校验该周期是否仍允许维护人员组（被评估项目占用时为 false）
- CRUD：新建 / 编辑 / 删除，鉴权对齐现有管理端惯例（performance.cycles.manage，
  与周期详情设置入口 canManageCycles 门控一致；people-groups.* 为功能权限配置树键，
  不用于 API 鉴权）
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.performance.auth_context import (
    PerformanceAccessContext,
    get_performance_access_context,
    require_performance_permission,
)
from app.performance.authorization_service import (
    AuditEventInput, PerformanceAuditService, PerformanceObjectAuthorizationDenied, PerformanceObjectAuthorizationService,
)
from app.performance.focus_group_members_router import resolve_focus_group_append_candidates
from app.performance.models import (
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceCycle,
    PerformanceFocusGroup,
    PerformanceProject,
    PerformanceProjectNodeSnapshot,
    PerformanceTemplateWorkflow,
)
from app.performance.project_service import PerformanceProjectService, ProjectValidationError
from app.performance.member_identity_service import PersonAvatarFields, hydrate_avatar_rows
from app.performance.result_view_scope import normalize_focus_group_view_permission
from app.performance.self_exclusion import excluded_employee_nos

router = APIRouter(prefix="/performance/cycles", tags=["performance-focus-groups"])

FOCUS_GROUP_TAB = Literal["semester", "project"]
# 鉴权对齐现有管理端惯例：周期管理权限（admin 必含，入口 canManageCycles 同键）。
# people-groups.cycle/project 留在功能权限配置树（角色编辑页勾选），不用于 API 鉴权。
FOCUS_GROUP_PERMISSION = "performance.cycles.manage"
RESOLVE_SCOPE_JOB_KIND = "performance_focus_scope"
RESOLVE_SCOPE_TTL = timedelta(minutes=10)
RESOLVE_SCOPE_FIELD_MAP = {
    "department": "department",
    "employee": "employee",
    "employeeType": "employee_type",
    "superior": "superior",
    "directLeader": "directLeader",
    "category": "job_family",
    "level": "position_level",
    "joinDate": "hire_date",
    "dimissionTime": "departure_date",
    "dimissionStatus": "employment_status",
}
RESOLVE_SCOPE_OPERATOR_MAP = {
    "eq": "include",
    "neq": "exclude",
    "lt": "before",
    "ge": "not_before",
    "gt": "after",
    "le": "not_after",
}


class FocusGroupPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=128)
    en_name: str = Field(default="", max_length=128)
    tab: FOCUS_GROUP_TAB = "semester"
    description: dict[str, str] = Field(default_factory=dict)
    followee_user_ids: list[str] = Field(default_factory=list)
    view_permission: int = Field(default=1, ge=0, le=2)
    scope_setting_mode: int = Field(default=0, ge=0, le=2)
    scope: list[list[dict[str, object]]] | None = None
    show_group_tag: bool = False
    tag_color: str = Field(default="purple-option", max_length=32)
    text_color: str = Field(default="#2f0080", max_length=32)
    bg_color: str = Field(default="rgba(141,85,237,0.2)", max_length=64)
    is_communicate_time: bool = False
    start_time: str | None = Field(default=None, max_length=32)
    end_time: str | None = Field(default=None, max_length=32)
    employee_nos: list[str] = Field(default_factory=list)
    scope_mode: str = Field(default="manual", max_length=32)
    project_ref: str | None = Field(default=None, max_length=64)
    activity_ids: list[str] = Field(default_factory=list)
    roles_of_managing_scope: list[str] = Field(default_factory=list)

    @field_validator("view_permission", mode="before")
    @classmethod
    def normalize_legacy_write_mode(cls, value):
        mode = normalize_focus_group_view_permission(value)
        if mode is None:
            raise ValueError("人员组可见范围必须为 0 或 1")
        return mode

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("人员组名称不能为空")
        return normalized

    @field_validator("employee_nos", "followee_user_ids", "activity_ids", "roles_of_managing_scope")
    @classmethod
    def normalize_string_list(cls, values: list[str]) -> list[str]:
        normalized: list[str] = []
        for value in values:
            item = value.strip()
            if item and item not in normalized:
                normalized.append(item)
        return normalized

    @model_validator(mode="after")
    def validate_communication_time(self) -> "FocusGroupPayload":
        if not self.is_communicate_time:
            return self
        if not self.start_time or not self.end_time:
            raise ValueError("启用独立结果沟通时间时必须填写开始时间和截止时间")
        try:
            start = datetime.fromisoformat(self.start_time.replace("Z", "+00:00"))
            end = datetime.fromisoformat(self.end_time.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("结果沟通时间格式不合法") from exc
        if start >= end:
            raise ValueError("结果沟通开始时间必须早于截止时间")
        return self

    @model_validator(mode="after")
    def validate_rule_scope(self) -> "FocusGroupPayload":
        if self.scope is not None and any(not group for group in self.scope):
            raise ValueError("人员范围条件组不能为空")
        return self


class FocusGroupOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    cycle_ref: str
    tab: str
    name: str
    en_name: str
    description: dict[str, str]
    followee_user_ids: list[str]
    view_permission: int
    scope_setting_mode: int
    scope: list[list[dict[str, object]]] | None
    show_group_tag: bool
    tag_color: str
    text_color: str
    bg_color: str
    is_communicate_time: bool
    start_time: str | None
    end_time: str | None
    employee_nos: list[str]
    scope_mode: str
    project_ref: str | None
    activity_ids: list[str]
    activity_names: list[str] = Field(default_factory=list)
    roles_of_managing_scope: list[str]
    created_by_type: str | None
    created_by_ref: str | None
    updated_by_type: str | None
    updated_by_ref: str | None
    created_at: datetime
    updated_at: datetime

    @field_validator("view_permission", mode="before")
    @classmethod
    def preserve_unknown_legacy_mode_for_maintenance(cls, value):
        if value == 2:
            return 0
        return value


class FolloweePerson(BaseModel):
    value: str
    label: str


class FocusGroupDetailOut(FocusGroupOut):
    followee_people: list[FolloweePerson] = Field(default_factory=list)


class ResolveScopePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scopes: list[list[dict[str, object]]] = Field(default_factory=list)
    user_group_id: str = ""
    member_group_id: int | None = Field(default=None, gt=0)


class ResolveScopeItemOut(BaseModel):
    conflicted: None = None
    no_task_list: None = None
    scope_permission_tips: dict[str, int] = Field(default_factory=lambda: {"mode": 0})
    selected: list[str]
    selected_count: int = 0


class ResolveScopeGroupPeopleOut(PersonAvatarFields):
    """单组解析后的人员行（对齐人员列表全屏弹窗 `_change_people_items` 行结构）。"""
    employee_no: str
    display_name: str
    direct_supervisor_name: str | None = None
    organization_ref: str | None = None
    department: str | None = None
    department_2: str | None = None
    job_family: str | None = None
    job_category: str | None = None
    job_sequence: str | None = None


class ResolveScopeOut(BaseModel):
    task_id: str | None = None
    status: int | None = None
    scopes: list[ResolveScopeItemOut] | None = None
    error: str | None = None
    group_counts: list[int] = Field(default_factory=list)
    group_peoples: list[list[ResolveScopeGroupPeopleOut]] = Field(default_factory=list)


class FocusGroupPersonQuery(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    keyword: str = Field(default="", max_length=128)
    exclude_dismissed: bool = Field(
        default=False,
        validation_alias=AliasChoices("exclude_dismissed", "excludeDismissed"),
    )


class FocusGroupPersonOption(PersonAvatarFields):
    value: str
    label: str
    sub_label: str
    department: str | None = None
    email: str | None = None


class FocusGroupRolePerson(FolloweePerson):
    sub_label: str


class FocusGroupOptionsOut(BaseModel):
    fields: list[dict[str, Any]]
    organization_tree: list[dict[str, Any]]
    people: list[FocusGroupPersonOption]
    role_people: list[FocusGroupRolePerson]
    employee_types: list[dict[str, str]]
    employment_statuses: list[dict[str, str]]
    job_families: list[dict[str, str]]
    position_levels: list[dict[str, str]]
    hire_date_range: dict[str, str | None]
    departure_date_range: dict[str, str | None]
    # 序列树（职位族 → 职位类，值与筛选口径一致）
    job_sequence_tree: list[dict[str, Any]] = Field(default_factory=list)
    api_document_url: str | None = None
    communication_enabled: bool = False


class FocusGroupPage(BaseModel):
    total: int
    items: list[FocusGroupOut]


class FocusGroupPriorityCheck(BaseModel):
    data: bool


async def _require_cycle(db: AsyncSession, cycle_id: int) -> PerformanceCycle:
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="周期不存在")
    return cycle


def _is_project_occupied(db: AsyncSession, cycle_ref: str, tab: str, project_ref: str | None) -> bool:
    # 预留：Tab2 关联评估项目级的人员组需在创建时校验项目是否已被其他人员组占用。
    # 当前租户无该场景数据，占用校验留待补采飞书交互后完善。
    return False


def _resolve_task_uuid(task_id: str) -> UUID:
    try:
        return UUID(task_id.removeprefix("v2_"))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="范围解析任务不存在") from exc


def _resolve_business_id(task_uuid: UUID) -> int:
    return task_uuid.int & ((1 << 63) - 1)


def _resolve_owner(context: PerformanceAccessContext) -> dict[str, str]:
    owner = {"subject_type": context.subject_type, "subject_id": str(context.subject_id)}
    if context.switch_session_id:
        owner.update(session=context.switch_session_id, operator=str(context.operator_user_id))
    return owner


def _normalize_resolve_rules(scopes: list[list[dict[str, object]]]) -> list[dict[str, Any]]:
    if not scopes or any(not group for group in scopes):
        raise HTTPException(status_code=422, detail="人员范围规则不完整")
    groups: list[dict[str, Any]] = []
    for scope_group in scopes:
        conditions: list[dict[str, Any]] = []
        for item in scope_group:
            key = str(item.get("key") or "")
            if key == "sequenceLevel":
                raise HTTPException(status_code=422, detail="暂不支持人员范围维度：sequenceLevel（序列与岗级的映射未确认）")
            field = RESOLVE_SCOPE_FIELD_MAP.get(key)
            if field is None:
                raise HTTPException(status_code=422, detail=f"暂不支持人员范围维度：{key or '未知'}")
            condition = str(item.get("condition") or "")
            operator = RESOLVE_SCOPE_OPERATOR_MAP.get(condition)
            if operator is None:
                raise HTTPException(status_code=422, detail=f"暂不支持人员范围操作符：{condition or '未知'}")
            raw_values = item.get("value")
            if not isinstance(raw_values, list):
                raise HTTPException(status_code=422, detail="人员范围条件值格式不正确")
            values = list(dict.fromkeys(str(value).strip() for value in raw_values if str(value).strip()))
            if not values:
                raise HTTPException(status_code=422, detail="人员范围条件值不能为空")
            conditions.append({"field": field, "operator": operator, "values": values})
        groups.append({"conditions": conditions})
    return groups


async def _find_resolve_job(db: AsyncSession, task_id: str):
    from app.scheduler.models import ScheduledJob

    task_uuid = _resolve_task_uuid(task_id)
    return await db.scalar(
        select(ScheduledJob).where(
            ScheduledJob.kind == RESOLVE_SCOPE_JOB_KIND,
            ScheduledJob.business_id == _resolve_business_id(task_uuid),
        )
    )


async def _find_resolve_run(db: AsyncSession, job_id: int):
    from app.scheduler.models import JobRun

    return await db.scalar(
        select(JobRun)
        .where(JobRun.job_id == job_id, JobRun.kind == RESOLVE_SCOPE_JOB_KIND)
        .order_by(JobRun.id.desc())
        .limit(1)
    )


@router.post("/{cycle_id}/focus-groups/resolve-scope", response_model=ResolveScopeOut)
async def create_or_poll_resolve_scope(
    cycle_id: int,
    payload: ResolveScopePayload,
    task_id: str = "-1",
    context: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> ResolveScopeOut:
    cycle = await _require_cycle(db, cycle_id)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    rules = _normalize_resolve_rules(payload.scopes)
    owner = _resolve_owner(context)
    payload_snapshot = {
        "cycle_id": cycle.id,
        "cycle_ref": cycle.cycle_ref,
        "user_group_id": payload.user_group_id,
        "member_group_id": payload.member_group_id,
        "scopes": payload.scopes,
        "scope_groups": rules,
        "evaluator_rules": {"groups": rules},
        "owner": owner,
    }
    if task_id == "-1":
        if payload.member_group_id is not None:
            await resolve_focus_group_append_candidates(db, context, cycle, payload.member_group_id, set())
        from app.scheduler.engine import get_engine
        from app.scheduler.service import upsert_job

        engine = get_engine()
        if engine._scheduler is None:
            raise HTTPException(status_code=503, detail="范围解析调度器未启动")
        task_uuid = uuid4()
        job = await upsert_job(
            db,
            kind=RESOLVE_SCOPE_JOB_KIND,
            business_id=_resolve_business_id(task_uuid),
            cron="手动触发",
            payload={**payload_snapshot, "task_id": f"v2_{task_uuid}"},
            enabled=False,
        )
        await db.commit()
        engine._scheduler.add_job(
            engine.run_job_now,
            args=[job.id, f"{context.subject_type}:{context.subject_id}"],
        )
        return ResolveScopeOut(task_id=f"v2_{task_uuid}", status=1)

    job = await _find_resolve_job(db, task_id)
    if job is None or (job.payload or {}).get("task_id") != task_id:
        raise HTTPException(status_code=404, detail="范围解析任务不存在")
    task_payload = job.payload or {}
    if task_payload.get("cycle_id") != cycle.id or task_payload.get("cycle_ref") != cycle.cycle_ref:
        raise HTTPException(status_code=404, detail="范围解析任务不存在")
    if task_payload.get("owner") != owner:
        raise HTTPException(status_code=403, detail="无权读取该范围解析任务")
    if (task_payload.get("scopes") != payload.scopes
        or task_payload.get("user_group_id", "") != payload.user_group_id
        or task_payload.get("member_group_id") != payload.member_group_id):
        raise HTTPException(status_code=409, detail="轮询参数与范围解析任务不一致")
    run = await _find_resolve_run(db, job.id)
    task_created_at = getattr(job, "created_at", None) or getattr(run, "started_at", None)
    if task_created_at is not None:
        if task_created_at.tzinfo is None:
            task_created_at = task_created_at.replace(tzinfo=UTC)
        if datetime.now(UTC) - task_created_at.astimezone(UTC) > RESOLVE_SCOPE_TTL:
            return ResolveScopeOut(task_id=task_id, status=4, error="范围解析任务已过期")
    if run is None:
        return ResolveScopeOut(task_id=task_id, status=1)
    if run.status == "running":
        return ResolveScopeOut(task_id=task_id, status=1)
    if run.status == "failed":
        return ResolveScopeOut(task_id=task_id, status=3, error=run.message or "范围解析失败")
    selected = list(task_payload.get("selected") or [])
    group_selected = task_payload.get("group_selected") or []
    group_peoples = task_payload.get("group_peoples") or []
    allowed = set(selected) - excluded
    if payload.member_group_id is not None:
        allowed = await resolve_focus_group_append_candidates(db, context, cycle, payload.member_group_id, allowed)
    selected = [employee_no for employee_no in selected if employee_no in allowed]
    group_selected = [[employee_no for employee_no in group if employee_no in allowed] for group in group_selected]
    group_peoples = [[person for person in group if person["employee_no"] in allowed] for group in group_peoples]
    result = ResolveScopeOut(
        task_id=task_id,
        status=2,
        scopes=[ResolveScopeItemOut(selected=selected, selected_count=len(selected))],
        group_counts=[len(group) for group in group_selected],
        group_peoples=group_peoples,
    )
    await hydrate_avatar_rows(db, (person for group in result.group_peoples for person in group))
    return result


def _hidden_rule(scope, excluded):
    return any(item.get("key") == "employee" and any(str(value).strip() in excluded for value in item.get("value") or [])
               for conditions in scope or [] for item in conditions)


def _visible_group(group, excluded, schema=FocusGroupOut):
    result = schema.model_validate(group)
    result.employee_nos = [no for no in result.employee_nos if no not in excluded]
    if result.scope:
        result.scope = [conditions for conditions in result.scope if not _hidden_rule([conditions], excluded)] or None
    return result


async def _resolved_employee_nos(
    db: AsyncSession,
    cycle: PerformanceCycle,
    payload: FocusGroupPayload,
    excluded,
    protected=(),
) -> list[str]:
    if _hidden_rule(payload.scope, excluded) or any(no.strip() in excluded for no in payload.employee_nos):
        raise HTTPException(403, "包含无权维护的成员")
    if payload.scope_setting_mode != 0:
        return payload.employee_nos
    if payload.scope is None:
        raise HTTPException(status_code=422, detail="按规则维护人员范围时必须配置人员范围规则")
    rules = _normalize_resolve_rules([*protected, *payload.scope])
    try:
        matched, _, _ = await PerformanceProjectService(db).preview_people(
            cycle,
            {"evaluator_rules": {"groups": rules}, "scope_rules": {"groups": []}},
            exclude_occupied=False,
        )
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return [person.employee_no for person in matched if person.employee_no not in excluded]


async def _cycle_people(db: AsyncSession, cycle: PerformanceCycle) -> list[PerformanceAuthorizationSnapshotPerson]:
    try:
        _, people = await PerformanceProjectService(db)._cycle_snapshot_people(cycle)
    except ProjectValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return people


def _person_option(person: PerformanceAuthorizationSnapshotPerson) -> FocusGroupPersonOption:
    department = person.organization_ref or person.department
    return FocusGroupPersonOption(
        value=person.employee_no,
        label=person.display_name,
        sub_label=" · ".join(value for value in (person.employee_no, department) if value),
        department=department,
        email=None,
    )


def _job_sequence_tree(people: list[PerformanceAuthorizationSnapshotPerson]) -> list[dict[str, Any]]:
    """快照人员 → 序列树（职位族 → 职位类）。值的口径与筛选参数一致：`族` / `族/类`。"""
    roots: dict[str, dict[str, Any]] = {}
    for person in people:
        family = (person.job_family or "").strip()
        if not family:
            continue
        node = roots.setdefault(family, {"value": family, "label": family, "children": {}})
        category = (person.job_category or "").strip()
        if category:
            node["children"].setdefault(category, {"value": f"{family}/{category}", "label": category, "children": {}})

    def serialize(nodes: dict[str, dict[str, Any]], level: int = 1) -> list[dict[str, Any]]:
        return [
            {
                "value": node["value"],
                "label": node["label"],
                "level": level,
                "children": serialize(node["children"], level + 1),
            }
            for _, node in sorted(nodes.items(), key=lambda item: item[0])
        ]

    return serialize(roots)


class _FocusGroupOptionsService(PerformanceProjectService):
    """Build all options from the same visible snapshot."""

    async def _cycle_snapshot_people(self, cycle):
        if getattr(self, "_snapshot_cycle", None) is not cycle:
            snapshot, people = await super()._cycle_snapshot_people(cycle)
            self.role_people = people
            self._snapshot_rows = snapshot, [p for p in people if p.employee_no not in self.excluded]
            self._snapshot_cycle = cycle
        return self._snapshot_rows


@router.get("/{cycle_id}/focus-groups/options", response_model=FocusGroupOptionsOut)
async def focus_group_options(
    cycle_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
) -> FocusGroupOptionsOut:
    """筛选/维护选项（组织树、序列树、人员、岗级等）。

    与成员列表（/members）同鉴权：能访问人员组管理即可加载，不要求周期管理权限。
    组织/序列数据对成员列表访问者本就可见（成员行已返回部门路径），此处不扩大信息面。
    """
    cycle = await _require_cycle(db, cycle_id)
    service = _FocusGroupOptionsService(db)
    service.excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    options = await service.evaluator_options(cycle)
    _, people = await service._cycle_snapshot_people(cycle)
    template_ids = [value for value in (cycle.template_ids or []) if isinstance(value, int)]
    communication_enabled = False
    if template_ids:
        workflows = list((await db.execute(
            select(PerformanceTemplateWorkflow).where(PerformanceTemplateWorkflow.template_id.in_(template_ids))
        )).scalars().all())
        communication_enabled = any(
            node.get("node_type") == "result_communication"
            for workflow in workflows
            for node in (workflow.nodes or [])
            if isinstance(node, dict)
        )
    if not communication_enabled:
        communication_enabled = bool(await db.scalar(
            select(func.count())
            .select_from(PerformanceProjectNodeSnapshot)
            .join(PerformanceProject, PerformanceProject.id == PerformanceProjectNodeSnapshot.project_id)
            .where(
                PerformanceProject.cycle_ref == cycle.cycle_ref,
                PerformanceProjectNodeSnapshot.node_type == "result_communication",
            )
        ))
    person_options = [_person_option(person) for person in sorted(people, key=lambda item: (item.display_name, item.employee_no))]
    if FOCUS_GROUP_PERMISSION in context.permission_codes:
        await hydrate_avatar_rows(db, person_options, id_field="value")
    return FocusGroupOptionsOut(
        fields=[
            {"key": "department", "label": "部门", "operators": ["eq", "neq"], "option_source": "organization_tree"},
            {"key": "employee", "label": "员工", "operators": ["eq", "neq"], "option_source": "people"},
            {"key": "superior", "label": "上级", "operators": ["eq", "neq"], "option_source": "people"},
            {"key": "directLeader", "label": "直属上级", "operators": ["eq", "neq"], "option_source": "people"},
            {"key": "category", "label": "序列", "operators": ["eq", "neq"], "option_source": "job_families"},
            {"key": "level", "label": "岗级", "operators": ["eq", "neq"], "option_source": "position_levels"},
            {"key": "joinDate", "label": "入职时间", "operators": ["lt", "ge", "gt", "le"], "option_source": "hire_date_range"},
            {"key": "employeeType", "label": "人员类型", "operators": ["eq", "neq"], "option_source": "employee_types"},
            {"key": "dimissionTime", "label": "离职时间", "operators": ["lt", "ge", "gt", "le"], "option_source": "departure_date_range"},
            {"key": "dimissionStatus", "label": "离职状态", "operators": ["eq", "neq"], "option_source": "employment_statuses"},
        ],
        organization_tree=options["organization_tree"],
        people=person_options,
        role_people=[
            FocusGroupRolePerson(value=p.employee_no, label=p.display_name, sub_label=_person_option(p).sub_label)
            for p in service.role_people
        ] if (FOCUS_GROUP_PERMISSION in context.permission_codes and context.management_role is None
              and not context.switch_session_id and not context.operator_user_id) else [],
        employee_types=options["employee_types"],
        employment_statuses=options["employment_statuses"],
        job_families=options["job_families"],
        position_levels=options["position_levels"],
        hire_date_range=options["hire_date_range"],
        departure_date_range=options["departure_date_range"],
        job_sequence_tree=_job_sequence_tree(people),
        api_document_url=None,
        communication_enabled=communication_enabled,
    )


@router.post("/{cycle_id}/focus-groups/people/query", response_model=list[FocusGroupPersonOption])
async def query_focus_group_people(
    cycle_id: int,
    payload: FocusGroupPersonQuery,
    _: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> list[FocusGroupPersonOption]:
    cycle = await _require_cycle(db, cycle_id)
    excluded = await excluded_employee_nos(db, _, cycle.cycle_ref)
    people = await _cycle_people(db, cycle)
    keyword = payload.keyword.strip().casefold()
    result = []
    for person in people:
        if person.employee_no in excluded:
            continue
        if payload.exclude_dismissed and person.employment_status == "离职":
            continue
        searchable = " ".join(
            value for value in (person.display_name, person.employee_no, person.organization_ref, person.department) if value
        ).casefold()
        if keyword and keyword not in searchable:
            continue
        result.append(_person_option(person))
        if len(result) == 50:
            break
    await hydrate_avatar_rows(db, result, id_field="value")
    return result


@router.get("/{cycle_id}/focus-groups/priority-check", response_model=FocusGroupPriorityCheck)
async def check_focus_group_priority(
    cycle_id: int,
    _: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> FocusGroupPriorityCheck:
    await _require_cycle(db, cycle_id)
    # 飞书返回 { data: true }：当前周期允许维护人员组。占用场景（被评估项目锁定）时置 false。
    return FocusGroupPriorityCheck(data=True)


class FocusGroupOverviewItem(BaseModel):
    """前端项目管理弹窗人员组 Tab 项（REA group/list subjectType:3 语义：周期级+关联项目混合一次全量）。"""
    id: int
    name: str
    tab: str
    count: int = 0
    scope_setting_mode: int = 0
    activity_names: list[str] = Field(default_factory=list)


class FocusGroupOverviewOut(BaseModel):
    can_show: bool
    groups: list[FocusGroupOverviewItem] = Field(default_factory=list)


async def _project_names(db: AsyncSession, ids: list[str]) -> dict[str, str]:
    if not ids:
        return {}
    int_ids = [int(value) for value in ids if str(value).isdigit()]
    if not int_ids:
        return {}
    projects = (await db.execute(select(PerformanceProject).where(PerformanceProject.id.in_(int_ids)))).scalars().all()
    return {str(project.id): project.name for project in projects}


@router.get("/{cycle_id}/focus-groups/overview", response_model=FocusGroupOverviewOut)
async def focus_group_overview(
    cycle_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
) -> FocusGroupOverviewOut:
    if context.management_role is None:
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    cycle = await _require_cycle(db, cycle_id)
    groups = (await db.execute(
        select(PerformanceFocusGroup).where(
            PerformanceFocusGroup.cycle_ref == cycle.cycle_ref,
            PerformanceFocusGroup.scope_setting_mode == 1,
        ).order_by(PerformanceFocusGroup.id.desc())
    )).scalars().all()
    try:
        _, _, scopes = await PerformanceObjectAuthorizationService(db).resolve_managed_focus_group_scopes(
            context, cycle=cycle, groups=groups,
        )
    except PerformanceObjectAuthorizationDenied as exc:
        raise HTTPException(403, str(exc)) from exc
    items = [
        FocusGroupOverviewItem(
            id=group.id,
            name=group.name,
            tab=group.tab,
            count=len(scope.employee_nos.intersection(group.employee_nos or [])),
            scope_setting_mode=group.scope_setting_mode,
            activity_names=scope.activity_names,
        )
        for group in groups if (scope := scopes.get(group.id)) is not None
    ]
    return FocusGroupOverviewOut(can_show=bool(items), groups=items)


@router.get("/{cycle_id}/focus-groups", response_model=FocusGroupPage)
async def list_focus_groups(
    cycle_id: int,
    tab: FOCUS_GROUP_TAB = "semester",
    current: Annotated[int, Field(ge=1)] = 1,
    size: Annotated[int, Field(ge=1, le=100)] = 10,
    keyword: str | None = None,
    _: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> FocusGroupPage:
    cycle = await _require_cycle(db, cycle_id)
    filters = [
        PerformanceFocusGroup.cycle_ref == cycle.cycle_ref,
        PerformanceFocusGroup.tab == tab,
    ]
    if keyword:
        filters.append(PerformanceFocusGroup.name.ilike(f"%{keyword}%"))
    total = await db.scalar(select(func.count()).select_from(PerformanceFocusGroup).where(*filters)) or 0
    statement = (
        select(PerformanceFocusGroup)
        .where(*filters)
        .order_by(PerformanceFocusGroup.id.desc())
        .offset((current - 1) * size)
        .limit(size)
    )
    excluded = await excluded_employee_nos(db, _, cycle.cycle_ref)
    items = (await db.execute(statement)).scalars().all()
    payloads = []
    if tab == "project":
        names_by_id = await _project_names(db, [value for group in items for value in (group.activity_ids or [])])
        for group in items:
            payload = _visible_group(group, excluded).model_dump()
            payload["activity_names"] = [names_by_id.get(value, value) for value in (group.activity_ids or [])]
            payloads.append(payload)
    else:
        for group in items:
            payload = _visible_group(group, excluded).model_dump()
            payload["activity_names"] = []
            payloads.append(payload)
    return FocusGroupPage(total=total, items=payloads)


async def _followee_people(db, context, cycle, group) -> list[FolloweePerson]:
    ids = group.followee_user_ids
    if not ids:
        return []
    if context.management_role:
        try:
            _, people, scopes = await PerformanceObjectAuthorizationService(db).resolve_managed_focus_group_scopes(
                context, cycle=cycle, groups=[group],
            )
        except PerformanceObjectAuthorizationDenied:
            return []
        scope = scopes.get(group.id)
        if scope is None:
            return []
        names = {no: people[no].display_name for no in ids if no in scope.employee_nos and no in people}
    else:
        person = PerformanceAuthorizationSnapshotPerson
        rows = await db.execute(
            select(person.employee_no, person.display_name)
            .join(PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshot.id == person.snapshot_id)
            .where(PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref, person.employee_no.in_(ids))
        )
        names = dict(rows.all())
    return [FolloweePerson(value=no, label=names[no]) for no in ids if names.get(no)]


@router.get("/{cycle_id}/focus-groups/{group_id}", response_model=FocusGroupDetailOut)
async def get_focus_group(
    cycle_id: int,
    group_id: int,
    context: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> FocusGroupDetailOut:
    cycle = await _require_cycle(db, cycle_id)
    group = await db.get(PerformanceFocusGroup, group_id)
    if group is None or group.cycle_ref != cycle.cycle_ref:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="人员组不存在")
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    detail = _visible_group(group, excluded, FocusGroupDetailOut)
    if group.tab == "project":
        names_by_id = await _project_names(db, group.activity_ids or [])
        detail.activity_names = [names_by_id.get(value, value) for value in (group.activity_ids or [])]
    elif group.tab == "semester":
        detail.followee_people = await _followee_people(db, context, cycle, group)
    return detail


@router.post("/{cycle_id}/focus-groups", response_model=FocusGroupOut, status_code=status.HTTP_201_CREATED)
async def create_focus_group(
    cycle_id: int,
    payload: FocusGroupPayload,
    context: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> FocusGroupOut:
    cycle = await _require_cycle(db, cycle_id)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    employee_nos = await _resolved_employee_nos(db, cycle, payload, excluded)
    if payload.tab == "project" and _is_project_occupied(db, cycle.cycle_ref, payload.tab, payload.project_ref):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该评估项目已关联其他人员组")
    duplicate = await db.scalar(
        select(PerformanceFocusGroup).where(
            PerformanceFocusGroup.cycle_ref == cycle.cycle_ref,
            PerformanceFocusGroup.tab == payload.tab,
            PerformanceFocusGroup.name == payload.name,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前周期已存在同名人员组")
    group = PerformanceFocusGroup(
        cycle_ref=cycle.cycle_ref,
        tab=payload.tab,
        name=payload.name,
        en_name=payload.en_name,
        description=payload.description,
        followee_user_ids=payload.followee_user_ids,
        view_permission=payload.view_permission,
        scope_setting_mode=payload.scope_setting_mode,
        scope=payload.scope,
        show_group_tag=payload.show_group_tag,
        tag_color=payload.tag_color,
        text_color=payload.text_color,
        bg_color=payload.bg_color,
        is_communicate_time=payload.is_communicate_time,
        start_time=payload.start_time,
        end_time=payload.end_time,
        employee_nos=employee_nos,
        scope_mode=payload.scope_mode,
        project_ref=payload.project_ref,
        activity_ids=payload.activity_ids,
        roles_of_managing_scope=payload.roles_of_managing_scope,
        created_by_type=context.subject_type,
        created_by_ref=str(context.subject_id),
        updated_by_type=context.subject_type,
        updated_by_ref=str(context.subject_id),
    )
    db.add(group)
    await db.flush()
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_FOCUS_GROUP_CREATED",
        cycle_ref=cycle.cycle_ref,
        actor_type=context.subject_type,
        actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_FOCUS_GROUP",
        subject_ref=str(group.id),
        after_state={"tab": payload.tab, "name": payload.name, "activity_ids": payload.activity_ids, "employee_nos": employee_nos},
    ))
    await db.commit()
    await db.refresh(group)
    return _visible_group(group, excluded)


@router.patch("/{cycle_id}/focus-groups/{group_id}", response_model=FocusGroupOut)
async def update_focus_group(
    cycle_id: int,
    group_id: int,
    payload: FocusGroupPayload,
    context: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> FocusGroupOut:
    if context.management_role is not None:
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    cycle = await _require_cycle(db, cycle_id)
    group = await db.get(PerformanceFocusGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None or group.cycle_ref != cycle.cycle_ref:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="人员组不存在")
    if "scope_setting_mode" not in payload.model_fields_set:
        payload.scope_setting_mode = group.scope_setting_mode
    if payload.scope_setting_mode != group.scope_setting_mode or (
        "scope_mode" in payload.model_fields_set and payload.scope_mode != group.scope_mode
    ):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="人员组创建后不可修改人员范围设置方式")
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    protected = [conditions for conditions in group.scope or [] if _hidden_rule([conditions], excluded)]
    preserve_scope = False
    if protected:
        visible = _visible_group(group, excluded)
        if (payload.tab != group.tab or _hidden_rule(payload.scope, excluded)
                or ("employee_nos" in payload.model_fields_set and payload.employee_nos != visible.employee_nos)
                or ("scope" in payload.model_fields_set and bool(payload.scope) != bool(visible.scope))):
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
        preserve_scope = not payload.scope or _normalize_resolve_rules(payload.scope) == _normalize_resolve_rules(visible.scope)
    if preserve_scope:
        payload.scope = group.scope
        employee_nos = group.employee_nos
    else:
        matched = await _resolved_employee_nos(db, cycle, payload, excluded, protected)
        employee_nos = [no for no in group.employee_nos or [] if no in excluded] + matched
        if protected:
            payload.scope = [*protected, *payload.scope]
    duplicate = await db.scalar(
        select(PerformanceFocusGroup).where(
            PerformanceFocusGroup.cycle_ref == cycle.cycle_ref,
            PerformanceFocusGroup.tab == payload.tab,
            PerformanceFocusGroup.name == payload.name,
            PerformanceFocusGroup.id != group_id,
        )
    )
    if duplicate is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="当前周期已存在同名人员组")
    before = {"tab": group.tab, "name": group.name, "activity_ids": list(group.activity_ids or []), "employee_nos": list(group.employee_nos or [])}
    group.tab = payload.tab
    group.name = payload.name
    group.en_name = payload.en_name
    group.description = payload.description
    group.followee_user_ids = payload.followee_user_ids
    group.view_permission = payload.view_permission
    group.scope_setting_mode = payload.scope_setting_mode
    group.scope = payload.scope
    group.show_group_tag = payload.show_group_tag
    for field in ("tag_color", "text_color", "bg_color"):
        if field in payload.model_fields_set:
            setattr(group, field, getattr(payload, field))
    group.is_communicate_time = payload.is_communicate_time
    group.start_time = payload.start_time
    group.end_time = payload.end_time
    group.employee_nos = employee_nos
    group.project_ref = payload.project_ref
    group.activity_ids = payload.activity_ids
    group.roles_of_managing_scope = payload.roles_of_managing_scope
    group.updated_by_type = context.subject_type
    group.updated_by_ref = str(context.subject_id)
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_FOCUS_GROUP_UPDATED",
        cycle_ref=cycle.cycle_ref,
        actor_type=context.subject_type,
        actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_FOCUS_GROUP",
        subject_ref=str(group.id),
        before_state=before,
        after_state={"tab": group.tab, "name": group.name, "activity_ids": group.activity_ids, "employee_nos": group.employee_nos},
    ))
    await db.commit()
    await db.refresh(group)
    return _visible_group(group, excluded)


@router.delete("/{cycle_id}/focus-groups/{group_id}", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
async def delete_focus_group(
    cycle_id: int,
    group_id: int,
    context: PerformanceAccessContext = Depends(require_performance_permission(FOCUS_GROUP_PERMISSION)),
    db: AsyncSession = Depends(get_session),
) -> None:
    cycle = await _require_cycle(db, cycle_id)
    group = await db.get(PerformanceFocusGroup, group_id, with_for_update=True, populate_existing=True)
    if group is None or group.cycle_ref != cycle.cycle_ref:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="人员组不存在")
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    if not excluded.isdisjoint(group.employee_nos or []):
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    await db.delete(group)
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_FOCUS_GROUP_DELETED",
        cycle_ref=cycle.cycle_ref,
        actor_type=context.subject_type,
        actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_FOCUS_GROUP",
        subject_ref=str(group.id),
    ))
    await db.commit()
