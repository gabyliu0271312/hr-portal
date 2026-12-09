"""Performance template workflow API."""
from __future__ import annotations

from copy import deepcopy
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from app.core.db import get_session
from app.performance.auth_context import PerformanceAccessContext, require_performance_permission
from app.performance.member_identity_service import hydrate_avatar_rows
from app.performance.models import PerformanceAuditEvent, PerformanceCycle, PerformanceIdentityLink, PerformanceMetricType, PerformanceProject, PerformanceReviewRule, PerformanceTemplate, PerformanceTemplateWorkflow
from app.performance.template_workflow_service import (
    PerformanceTemplateWorkflowService,
    TemplateWorkflowValidationError,
    TemplateWorkflowLockedError,
    normalize_content_library,
)


router = APIRouter(prefix="/performance/templates", tags=["performance-templates"])


class CalibrationItemSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowModify: bool = Field(default=True, strict=True)
    hideName: bool | None = Field(default=None, strict=True)
    hideDescription: bool | None = Field(default=None, strict=True)
    levelRulesEnabled: bool | None = Field(default=None, strict=True)


class CalibrationRootSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hideDescription: bool | None = Field(default=None, strict=True)


class CalibrationContentSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: CalibrationRootSettings | None = None
    items: dict[str, CalibrationItemSettings] = Field(default_factory=dict)


class WorkflowNode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str | None = Field(default=None, max_length=96)
    node_type: str = Field(..., min_length=1, max_length=48)
    name: str = Field(..., min_length=1, max_length=100)
    content_page_name: str | None = Field(default=None, max_length=100)
    description: str = Field(default="", max_length=2000)
    order: int = Field(..., ge=1)
    executor_types: list[str] = Field(default_factory=list, max_length=32)
    executor_label: str = Field(default="", max_length=64)
    executor_role_code: str | None = Field(default=None, max_length=64)
    evaluation_type: Literal["SINGLE", "MULTI"] | None = None
    include_final_result: bool = False
    system: bool = False
    allow_invite_other_executors: bool = False
    invite_executor_scope: Literal["ALL", "PARTIAL"] = "ALL"
    invite_executor_types: list[str] = Field(default_factory=list, max_length=32)
    require_previous_node_completion: bool = False
    subject_confirm_required: bool = False
    calibration_reason_enabled: bool = False
    calibration_reason_required: bool = False
    calibration_settings: dict[str, CalibrationContentSettings] = Field(default_factory=dict)
    appeal_prompt_content: str = Field(default="", max_length=1500)
    appeal_reason_instruction: str = Field(default="", max_length=1000)
    show_result_and_modify: bool = True
    executor_config: dict | None = None
    content_region_order: list[str] | None = Field(default=None, max_length=101)
    content_bindings: dict[str, list[str]] | None = None
    content: list[dict] | None = Field(default=None, max_length=100)


class WorkflowUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    nodes: list[WorkflowNode] = Field(..., min_length=1, max_length=100)
    content_library: list[dict] = Field(default_factory=list, max_length=1000)
    deleted_content_ids: list[str] = Field(default_factory=list, max_length=1000)


class UsageSummary(BaseModel):
    cycle_count: int
    project_count: int


class RefActivityProject(BaseModel):
    project_id: int
    project_name: str
    status: str


class RefSemesterActivity(BaseModel):
    semester_id: int
    semester_name: str
    activities: list[RefActivityProject] = Field(default_factory=list)


class EditableScope(BaseModel):
    workflow: bool
    data_write_settings: bool
    reference_and_prompt_content: bool


class WorkflowResponse(BaseModel):
    template_id: int
    usage_summary: UsageSummary
    editable_scope: EditableScope
    content_library: list[dict] = Field(default_factory=list)
    ref_semester_activity: list[RefSemesterActivity] = Field(default_factory=list)
    nodes: list[WorkflowNode]


class MetricTemplateDimension(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1, max_length=96)
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    need_weight: bool = False
    weight: float | None = Field(default=None, ge=0, le=100)
    metric_type_ids: list[int] = Field(..., min_length=1, max_length=100)
    allow_reviewee_add_metrics: bool = False
    reviewee_add_method: Literal["library", "library_or_custom"] = "library_or_custom"
    reviewee_scoring_method: Literal["manual"] = "manual"
    reviewee_min_one_metric: bool = True
    review_rule_mode: Literal["same", "different"] = "same"
    review_rule_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_ids(self) -> "MetricTemplateDimension":
        if not self.need_weight:
            self.weight = None
        if any(value <= 0 for value in self.metric_type_ids) or len(set(self.metric_type_ids)) != len(self.metric_type_ids):
            raise ValueError("metric_type_ids must contain unique positive IDs")
        if self.review_rule_mode == "same" and self.review_rule_id is None:
            raise ValueError("review_rule_id is required when review_rule_mode is same")
        return self


class TemplateCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=2000)
    language: Literal["zh-CN"] = "zh-CN"
    english_enabled: bool = False
    audience_settings_enabled: bool = False
    template_kind: Literal["performance", "metric"] = "performance"
    score_method: Literal["manual", "dimension_sum", "dimension_weighted", "custom_formula"] = "manual"
    dimensions: list[MetricTemplateDimension] = Field(default_factory=list, max_length=100)
    calculation_enabled: bool = False
    selected_rules: list[str] = Field(default_factory=list, max_length=16)


class TemplateUpdateRequest(TemplateCreateRequest):
    configuration_completed: bool = False


class TemplateCreateResponse(BaseModel):
    template_id: int
    name: str


class TemplateDetailResponse(TemplateCreateRequest):
    template_id: int
    status: Literal["DRAFT", "active", "inactive"]
    created_at: str
    updated_at: str


class TemplateListItem(BaseModel):
    template_id: int
    name: str
    description: str
    status: Literal["DRAFT", "active", "inactive"]
    created_at: str
    updated_at: str = ""
    updated_by: str = ""
    is_used: bool = False
    deletable: bool = True
    delete_reason: str = ""


async def _validate_metric_dimensions(db: AsyncSession, dimensions: list[MetricTemplateDimension]) -> None:
    if not dimensions:
        return
    if any(dimension.need_weight and dimension.weight is None for dimension in dimensions):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "PERFORMANCE_METRIC_DIMENSION_WEIGHT_REQUIRED", "message": "请填写维度权重"},
        )
    type_ids = {type_id for dimension in dimensions for type_id in dimension.metric_type_ids}
    existing_type_ids = set((await db.execute(select(PerformanceMetricType.id).where(PerformanceMetricType.id.in_(type_ids)))).scalars().all())
    if existing_type_ids != type_ids:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "PERFORMANCE_METRIC_TYPE_NOT_FOUND", "message": "指标维度包含不存在的指标类型"},
        )
    rule_ids = {dimension.review_rule_id for dimension in dimensions if dimension.review_rule_id is not None}
    if rule_ids:
        existing_rule_ids = set((await db.execute(select(PerformanceReviewRule.id).where(PerformanceReviewRule.id.in_(rule_ids), PerformanceReviewRule.status == "active"))).scalars().all())
        if existing_rule_ids != rule_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "PERFORMANCE_REVIEW_RULE_NOT_FOUND", "message": "指标维度包含不存在或不可用的评估规则"},
            )


@router.get("/people/options")
async def template_people_options(
    keyword: str = Query(default="", max_length=128),
    _: PerformanceAccessContext = Depends(require_performance_permission("performance.configuration.manage")),
    db: AsyncSession = Depends(get_session),
):
    from app.performance.cycles_router import _load_hrbp_options

    options = await _load_hrbp_options(db)
    people = options.people
    needle = keyword.strip().casefold()
    if needle:
        people = [
            person
            for person in people
            if needle in (person.label or "").casefold() or needle in (person.value or "").casefold()
        ]
    portal_user_by_employee_no: dict[str, int] = {}
    employee_nos = [person.value for person in people]
    if employee_nos:
        links = (await db.execute(
            select(PerformanceIdentityLink.portal_user_id, PerformanceIdentityLink.employee_no).where(
                PerformanceIdentityLink.employee_no.in_(employee_nos),
                PerformanceIdentityLink.is_active.is_(True),
            )
        )).all()
        portal_user_by_employee_no = {employee_no: portal_user_id for portal_user_id, employee_no in links}
    items = [
        {
            "employee_no": person.value,
            "display_name": person.label,
            "department": person.department,
            "portal_user_id": str(portal_user_by_employee_no[person.value]) if person.value in portal_user_by_employee_no else None,
        }
        for person in people
    ]
    await hydrate_avatar_rows(db, items)
    return items


@router.get("", response_model=list[TemplateListItem])
async def list_templates(
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
    template_kind: Literal["performance", "metric"] = "performance",
):
    rows = (await db.execute(select(PerformanceTemplate).where(PerformanceTemplate.template_kind == template_kind).order_by(PerformanceTemplate.created_at.desc()))).scalars().all()
    usage_rows = await db.execute(select(
        PerformanceTemplate.id,
        select(PerformanceCycle.id).where(or_(
            PerformanceCycle.template_id == PerformanceTemplate.id,
            PerformanceCycle.template_ids.contains(func.jsonb_build_array(PerformanceTemplate.id)),
        )).exists(),
        select(PerformanceProject.id).where(
            PerformanceProject.settings["template_id"].as_string() == cast(PerformanceTemplate.id, String),
        ).exists(),
    ).where(PerformanceTemplate.template_kind == template_kind))
    used_ids = {template_id for template_id, cycle_used, project_used in usage_rows.all() if cycle_used or project_used}
    return [
        TemplateListItem(
            template_id=row.id,
            name=row.name,
            description=row.description,
            status=getattr(row, "status", "inactive"),
            created_at=row.created_at.isoformat() if row.created_at else "",
            updated_at=row.updated_at.isoformat() if row.updated_at else "",
            updated_by=row.created_by_ref,
            is_used=row.id in used_ids,
            deletable=row.id not in used_ids,
            delete_reason="此模板已被使用，不允许删除" if row.id in used_ids else "",
        )
        for row in rows
    ]


def _template_detail(template: PerformanceTemplate) -> TemplateDetailResponse:
    return TemplateDetailResponse(
        template_id=template.id,
        name=template.name,
        description=template.description,
        status=getattr(template, "status", "inactive"),
        language=template.language,
        english_enabled=template.english_enabled,
        audience_settings_enabled=getattr(template, "audience_settings_enabled", False),
        template_kind=getattr(template, "template_kind", "performance"),
        score_method=getattr(template, "score_method", "manual"),
        dimensions=[MetricTemplateDimension.model_validate(item) for item in (getattr(template, "dimensions", None) or [])],
        calculation_enabled=template.calculation_enabled,
        selected_rules=template.selected_rules,
        created_at=template.created_at.isoformat() if template.created_at else "",
        updated_at=template.updated_at.isoformat() if template.updated_at else "",
    )


@router.get("/{template_id}", response_model=TemplateDetailResponse)
async def get_template(
    template_id: int,
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
    template_kind: Literal["performance", "metric"] | None = None,
):
    template = await db.get(PerformanceTemplate, template_id)
    if template is None or (template_kind is not None and template.template_kind != template_kind):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TEMPLATE_NOT_FOUND", "message": "绩效模板不存在"},
        )
    return _template_detail(template)


@router.patch("/{template_id}", response_model=TemplateDetailResponse)
async def update_template(
    template_id: int,
    payload: TemplateUpdateRequest,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
):
    template = await db.get(PerformanceTemplate, template_id)
    if template is None or getattr(template, "template_kind", "performance") != payload.template_kind:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TEMPLATE_NOT_FOUND", "message": "绩效模板不存在"},
        )

    await _validate_metric_dimensions(db, payload.dimensions)
    name = payload.name.strip()
    existing = await db.execute(
        select(PerformanceTemplate).where(
            PerformanceTemplate.name == name,
            PerformanceTemplate.id != template_id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_TEMPLATE_NAME_DUPLICATE", "message": "该模板名称已存在，请重新输入"},
        )

    before_state = _template_detail(template).model_dump()
    template.name = name
    template.description = payload.description
    template.language = payload.language
    template.english_enabled = payload.english_enabled
    template.audience_settings_enabled = payload.audience_settings_enabled
    template.score_method = payload.score_method
    template.dimensions = [dimension.model_dump(mode="json") for dimension in payload.dimensions]
    template.calculation_enabled = payload.calculation_enabled
    template.selected_rules = payload.selected_rules
    if getattr(payload, "configuration_completed", False) and getattr(template, "status", "inactive") == "DRAFT":
        template.status = "inactive"
    db.add(
        PerformanceAuditEvent(
            event_type="PERFORMANCE_TEMPLATE_UPDATED",
            actor_type=context.subject_type,
            actor_ref=str(context.subject_id),
            subject_type="PERFORMANCE_TEMPLATE",
            subject_ref=str(template_id),
            before_state=before_state,
            after_state=_template_detail(template).model_dump(),
        )
    )
    await db.commit()
    await db.refresh(template)
    return _template_detail(template)


@router.patch("/{template_id}/status", response_model=TemplateListItem)
async def update_template_status(
    template_id: int,
    payload: dict[str, Literal["active", "inactive"]],
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
):
    template = await db.get(PerformanceTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="绩效模板不存在")
    next_status = payload.get("status")
    if next_status not in {"active", "inactive"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="模板状态不合法")
    if template.status == "DRAFT":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_TEMPLATE_CONFIGURATION_INCOMPLETE", "message": "模板尚未完成配置，无法启用"},
        )
    before_state = _template_detail(template).model_dump()
    template.status = next_status
    db.add(PerformanceAuditEvent(
        event_type="PERFORMANCE_TEMPLATE_STATUS_UPDATED",
        actor_type=context.subject_type,
        actor_ref=str(context.subject_id),
        subject_type="PERFORMANCE_TEMPLATE",
        subject_ref=str(template_id),
        before_state=before_state,
        after_state={**before_state, "status": next_status},
    ))
    await db.commit()
    await db.refresh(template)
    return TemplateListItem(
        template_id=template.id,
        name=template.name,
        description=template.description,
        status=template.status,
        created_at=template.created_at.isoformat() if template.created_at else "",
    )

@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_template(
    template_id: int,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
):
    template = await db.get(PerformanceTemplate, template_id)
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TEMPLATE_NOT_FOUND", "message": "绩效模板不存在"},
        )

    service = PerformanceTemplateWorkflowService(db)
    await service.lock_usage(template_id)
    cycle_count, project_count = await service.usage_summary(template_id)
    if cycle_count or project_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_TEMPLATE_USED", "message": "此模板已被使用，不允许删除"},
        )
    workflow = await db.get(PerformanceTemplateWorkflow, template_id)
    before_state = _template_detail(template).model_dump()
    before_state["usage_summary"] = {
        "cycle_count": cycle_count,
        "project_count": project_count,
    }
    if workflow is not None:
        await db.delete(workflow)
    await db.delete(template)
    db.add(
        PerformanceAuditEvent(
            event_type="PERFORMANCE_TEMPLATE_DELETED",
            actor_type=context.subject_type,
            actor_ref=str(context.subject_id),
            subject_type="PERFORMANCE_TEMPLATE",
            subject_ref=str(template_id),
            before_state=before_state,
            after_state={"deleted": True},
        )
    )
    await db.commit()


@router.post("/{template_id}/copy", response_model=TemplateCreateResponse, status_code=status.HTTP_201_CREATED)
async def copy_template(
    template_id: int,
    context: PerformanceAccessContext = Depends(require_performance_permission("performance.configuration.manage")),
    db: AsyncSession = Depends(get_session),
):
    await PerformanceTemplateWorkflowService(db).lock_usage(template_id)
    source = await db.get(PerformanceTemplate, template_id)
    if source is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "TEMPLATE_NOT_FOUND", "message": "绩效模板不存在"},
        )
    index = 1
    while True:
        suffix = "副本" if index == 1 else f"（{index}）副本"
        name = source.name[:100 - len(suffix)] + suffix
        existing = await db.execute(select(PerformanceTemplate.id).where(PerformanceTemplate.name == name))
        if existing.scalar_one_or_none() is None:
            break
        index += 1
    payload = TemplateCreateRequest.model_validate(_template_detail(source).model_dump(include=set(TemplateCreateRequest.model_fields)))
    copied = PerformanceTemplate(
        **{**deepcopy(payload.model_dump()), "name": name},
        status="DRAFT" if payload.template_kind == "performance" else "inactive",
        created_by_type=context.subject_type,
        created_by_ref=str(context.subject_id),
    )
    db.add(copied)
    try:
        await db.flush()
        workflow = await db.get(PerformanceTemplateWorkflow, template_id)
        if workflow is not None:
            db.add(PerformanceTemplateWorkflow(
                template_id=copied.id,
                nodes=deepcopy(workflow.nodes),
                content_library=deepcopy(workflow.content_library or []),
                cycle_count=0,
                project_count=0,
                updated_by_type=context.subject_type,
                updated_by_ref=str(context.subject_id),
            ))
        db.add(PerformanceAuditEvent(
            event_type="PERFORMANCE_TEMPLATE_COPIED",
            actor_type=context.subject_type,
            actor_ref=str(context.subject_id),
            subject_type="PERFORMANCE_TEMPLATE",
            subject_ref=str(copied.id),
            before_state={"source_template_id": template_id},
            after_state={"name": name},
        ))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_TEMPLATE_NAME_DUPLICATE", "message": "副本名称已存在，请重试"},
        ) from exc
    return TemplateCreateResponse(template_id=copied.id, name=name)


@router.post("", response_model=TemplateCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_template(
    payload: TemplateCreateRequest,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
):
    existing = await db.execute(select(PerformanceTemplate).where(PerformanceTemplate.name == payload.name.strip()))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_TEMPLATE_NAME_DUPLICATE", "message": "该模板名称已存在，请重新输入"},
        )
    await _validate_metric_dimensions(db, payload.dimensions)
    template = PerformanceTemplate(
        name=payload.name.strip(),
        description=payload.description,
        language=payload.language,
        english_enabled=payload.english_enabled,
        audience_settings_enabled=payload.audience_settings_enabled,
        template_kind=payload.template_kind,
        status="DRAFT" if payload.template_kind == "performance" else "inactive",
        score_method=payload.score_method,
        dimensions=[dimension.model_dump(mode="json") for dimension in payload.dimensions],
        calculation_enabled=payload.calculation_enabled,
        selected_rules=payload.selected_rules,
        created_by_type=context.subject_type,
        created_by_ref=str(context.subject_id),
    )
    db.add(template)
    try:
        await db.flush()
        db.add(PerformanceAuditEvent(
            event_type="PERFORMANCE_TEMPLATE_CREATED",
            actor_type=context.subject_type,
            actor_ref=str(context.subject_id),
            subject_type="PERFORMANCE_TEMPLATE",
            subject_ref=str(template.id),
            before_state={},
            after_state=payload.model_dump(),
        ))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_TEMPLATE_NAME_DUPLICATE", "message": "该模板名称已存在，请重新输入"},
        ) from exc
    await db.refresh(template)
    return TemplateCreateResponse(template_id=template.id, name=template.name)


def _response(template_id: int, nodes: list[dict], cycle_count: int, project_count: int, content_library: list[dict] | None = None, ref_semester_activity: list[dict] | None = None) -> WorkflowResponse:
    unlocked = cycle_count == 0 and project_count == 0
    return WorkflowResponse(
        template_id=template_id,
        usage_summary=UsageSummary(cycle_count=cycle_count, project_count=project_count),
        editable_scope=EditableScope(
            workflow=unlocked,
            data_write_settings=unlocked,
            reference_and_prompt_content=True,
        ),
        content_library=content_library or [],
        ref_semester_activity=[RefSemesterActivity.model_validate(item) for item in (ref_semester_activity or [])],
        nodes=[WorkflowNode.model_validate(node) for node in nodes],
    )


@router.get("/{template_id}/workflow", response_model=WorkflowResponse)
async def get_template_workflow(
    template_id: int,
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceTemplateWorkflowService(db)
    nodes, cycle_count, project_count = await service.get_nodes(template_id)
    return _response(template_id, nodes, cycle_count, project_count, await service.get_content_library(template_id), await service.ref_semester_activity(template_id))


@router.patch("/{template_id}/workflow", response_model=WorkflowResponse)
async def update_template_workflow(
    template_id: int,
    payload: WorkflowUpdate,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
):
    service = PerformanceTemplateWorkflowService(db)
    try:
        record = await service.save_nodes(
            template_id,
            [node.model_dump(exclude_unset=True) for node in payload.nodes],
            content_library=payload.content_library if "content_library" in payload.model_fields_set else None,
            deleted_content_ids=payload.deleted_content_ids,
            actor_type=context.subject_type,
            actor_ref=str(context.subject_id),
        )
    except TemplateWorkflowLockedError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "TEMPLATE_WORKFLOW_LOCKED", "message": str(exc)},
        ) from exc
    except TemplateWorkflowValidationError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "TEMPLATE_WORKFLOW_INVALID",
                "message": str(exc),
                "node_id": exc.node_id,
            },
        ) from exc
    return _response(template_id, record.nodes, record.cycle_count, record.project_count, record.content_library, await service.ref_semester_activity(template_id))
