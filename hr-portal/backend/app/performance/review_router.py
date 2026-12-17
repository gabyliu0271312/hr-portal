"""Evaluation rule and review question APIs."""
from __future__ import annotations

from datetime import datetime
from re import fullmatch
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.performance.auth_context import PerformanceAccessContext, require_performance_permission, resolve_trusted_performance_actor
from app.performance.authorization_service import AuditEventInput, PerformanceAuditService
from app.performance.member_identity_service import hydrate_creator_avatars
from app.performance.models import (
    PerformanceAuditEvent,
    PerformanceCycle,
    PerformanceProjectNodeSnapshot,
    PerformanceReviewQuestion,
    PerformanceReviewRule,
    PerformanceTemplateWorkflow,
)
from app.performance.self_summary_service import review_question_ids


router = APIRouter(prefix="/performance", tags=["performance-review-questions"])

ReviewType = Literal["评级", "评分", "评分映射等级型"]
DisplayMode = Literal["标签样式", "下拉样式"]
QuestionType = Literal["regular", "okr", "bonus", "deduction"]
CalculationRule = Literal["none", "condition"]


class ReviewRuleOption(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    review_type: ReviewType
    status: Literal["active", "inactive"]
    created_at: datetime
    updated_at: datetime
    remark: str
    creator: str
    creator_avatar_url: str | None = None
    creator_avatar_fallback_text: str | None = None
    config_summary: dict[str, Any]
    is_used: bool
    deletable: bool


class ReviewRuleListResponse(BaseModel):
    items: list[ReviewRuleOption]


class ReviewRuleDetail(ReviewRuleOption):
    config: dict[str, Any]


class ReviewRuleWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=128)
    review_type: ReviewType
    config: dict[str, Any] = Field(default_factory=dict)
    remark: str = Field(default="", max_length=2000)


class ReviewQuestionCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: Literal["zh-CN"] = "zh-CN"
    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field(default="", max_length=1000)
    type: QuestionType
    is_sub_question: bool = False
    parent_question_id: int | None = Field(default=None, gt=0)
    rule_id: int = Field(..., gt=0)
    display_mode: DisplayMode | None = None
    level_descriptions: dict[str, str] | None = None
    remark: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def validate_parent_relation(self):
        if not self.is_sub_question and self.parent_question_id is not None:
            raise ValueError("普通评估题不能指定父评估题")
        return self


class ReviewQuestionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    language: str
    name: str
    description: str
    type: QuestionType
    is_sub_question: bool
    parent_question_id: int | None
    rule_id: int
    display_mode: DisplayMode
    remark: str
    created_at: datetime
    updated_at: datetime
    rule: ReviewRuleDetail
    deletable: bool = True
    delete_reason: str = ""


class ReviewQuestionListResponse(BaseModel):
    items: list[ReviewQuestionResponse]


class ReviewSubQuestionOption(BaseModel):
    id: int
    name: str
    rule_id: int
    rule_name: str
    review_type: Literal["评级", "评分"]
    grade_participates_in_calculation: bool
    score_min: float | None
    score_max: float | None


class ReviewSubQuestionOptionListResponse(BaseModel):
    items: list[ReviewSubQuestionOption]


def _update_fields(record, values):
    changed = []
    for field, value in values.items():
        if getattr(record, field) != value:
            setattr(record, field, value)
            changed.append(field)
    return sorted(changed)


def _audit_review(db, context, record, action, *, changed_fields=(), source_question_id=None):
    subject = "REVIEW_QUESTION" if isinstance(record, PerformanceReviewQuestion) else "REVIEW_RULE"
    state = {"changed_fields": list(changed_fields)} if changed_fields else {}
    if source_question_id is not None:
        state["source_question_id"] = source_question_id
    actor_type, actor_ref = context.subject_type, str(context.subject_id)
    if subject == "REVIEW_RULE" and action == "CREATED":
        actor_type, actor_ref = record.created_by_type, record.created_by_ref
        if actor_type == "EMPLOYEE" and _legacy_employee_ref(actor_ref):
            state["creator_employee_no"] = actor_ref
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type=f"{subject}_{action}", actor_type=actor_type, actor_ref=actor_ref,
        subject_type=subject, subject_ref=str(record.id), after_state=state,
    ))


def _config_summary(rule: PerformanceReviewRule) -> dict[str, Any]:
    config = rule.config or {}
    if rule.review_type == "评级":
        scores = [
            float(value)
            for level in config.get("levels", [])
            if isinstance(level, dict)
            for value in [level.get("quantifiedScore", level.get("quantified_score"))]
            if value not in (None, "")
        ]
        return {
            "grade_participates_in_calculation": bool(
                config.get("gradeParticipatesInCalculation", config.get("grade_participates_in_calculation", False))
            ),
            "level_count": len(config.get("levels", [])),
            "quantified_score_min": min(scores) if scores else None,
            "quantified_score_max": max(scores) if scores else None,
        }
    if rule.review_type == "评分":
        return {
            "method": config.get("method", ""),
            "min": config.get("min", ""),
            "max": config.get("max", ""),
        }
    return {
        "method": config.get("method", ""),
        "min": config.get("min", ""),
        "max": config.get("max", ""),
        "rule": config.get("rule", ""),
    }


def _legacy_employee_ref(ref):
    return fullmatch(r"0|-[1-9][0-9]*", ref) is not None


def _verified_creator_event():
    event, rule = PerformanceAuditEvent, PerformanceReviewRule
    return select(event.id).where(event.event_type == "REVIEW_RULE_CREATED", event.subject_type == "REVIEW_RULE",
                                  event.subject_ref == cast(rule.id, String),
                                  event.after_state["creator_employee_no"].as_string() == rule.created_by_ref).exists()


def _employee_creator_filter(employee_no):
    match = (PerformanceReviewRule.created_by_type == "EMPLOYEE") & (PerformanceReviewRule.created_by_ref == employee_no)
    return match & _verified_creator_event() if _legacy_employee_ref(employee_no) else match


async def _hydrate_rule_creators(db, items, rules):
    pairs = list(zip(items, rules))
    ambiguous = {rule.id for _, rule in pairs if rule.created_by_type == "EMPLOYEE" and _legacy_employee_ref(rule.created_by_ref)}
    if ambiguous:
        verified = set((await db.execute(select(PerformanceReviewRule.id).where(
            PerformanceReviewRule.id.in_(ambiguous), _verified_creator_event(),
        ))).scalars())
        pairs = [(item, rule) for item, rule in pairs if rule.id not in ambiguous or rule.id in verified]
    await hydrate_creator_avatars(db, (item for item, _ in pairs), (rule for _, rule in pairs))


def _rule_option(rule: PerformanceReviewRule, *, is_used: bool) -> ReviewRuleOption:
    return ReviewRuleOption(
        id=rule.id,
        name=rule.name,
        review_type=rule.review_type,
        status=rule.status,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
        remark=rule.remark or "",
        creator=rule.created_by_ref,
        config_summary=_config_summary(rule),
        is_used=is_used,
        deletable=not is_used,
    )


def _rule_detail(rule: PerformanceReviewRule, *, is_used: bool) -> ReviewRuleDetail:
    return ReviewRuleDetail(
        **_rule_option(rule, is_used=is_used).model_dump(),
        config=rule.config or {},
    )


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number not in (float("inf"), float("-inf")) else None


def _score_bounds(rule: PerformanceReviewRule) -> tuple[float | None, float | None]:
    config = rule.config or {}
    if rule.review_type == "评级":
        values = [
            number
            for level in config.get("levels", [])
            if isinstance(level, dict)
            for number in [_number(level.get("quantifiedScore", level.get("quantified_score")))]
            if number is not None
        ]
        return (min(values), max(values)) if values else (None, None)

    score = config.get("score") if isinstance(config.get("score"), dict) else config
    method = str(score.get("method", score.get("score_method", "")))
    if "固定分值" in method:
        options = score.get("fixedOptions", score.get("fixed_options", []))
        values = [
            number
            for option in options
            if isinstance(option, dict)
            for number in [_number(option.get("value"))]
            if number is not None
        ]
        return (min(values), max(values)) if values else (None, None)
    return _number(score.get("min")), _number(score.get("max"))


def _rating_participates(rule: PerformanceReviewRule) -> bool:
    config = rule.config or {}
    value = config.get("gradeParticipatesInCalculation", config.get("grade_participates_in_calculation", False))
    return value is True or value == 1 or str(value).lower() == "true"


def _sub_question_option(
    question: PerformanceReviewQuestion,
    rule: PerformanceReviewRule,
    calculation_rule: CalculationRule,
) -> ReviewSubQuestionOption | None:
    if not question.is_sub_question or rule.status != "active" or rule.review_type == "评分映射等级型":
        return None
    participates = rule.review_type == "评级" and _rating_participates(rule)
    if calculation_rule == "condition" and not participates:
        return None
    if calculation_rule == "none" and rule.review_type != "评分" and not participates:
        return None
    minimum, maximum = _score_bounds(rule)
    return ReviewSubQuestionOption(
        id=question.id,
        name=question.name,
        rule_id=rule.id,
        rule_name=rule.name,
        review_type=rule.review_type,
        grade_participates_in_calculation=participates,
        score_min=minimum,
        score_max=maximum,
    )


def _question_response(
    question: PerformanceReviewQuestion,
    rule: PerformanceReviewRule,
) -> ReviewQuestionResponse:
    return ReviewQuestionResponse(
        id=question.id,
        language=question.language,
        name=question.name,
        description=question.description,
        type=question.type,
        is_sub_question=question.is_sub_question,
        parent_question_id=question.parent_question_id,
        rule_id=question.rule_id,
        display_mode=question.display_mode or "标签样式",
        remark=question.remark,
        created_at=question.created_at,
        updated_at=question.updated_at,
        rule=_rule_detail(rule, is_used=True),
    )


def _contains_question_reference(value: Any, question_id: int) -> bool:
    return question_id in review_question_ids(value)


async def _question_delete_blockers(db: AsyncSession, question_ids: set[int]) -> dict[int, tuple[str, str]]:
    if not question_ids:
        return {}
    parents = set((await db.execute(
        select(PerformanceReviewQuestion.parent_question_id)
        .where(PerformanceReviewQuestion.parent_question_id.in_(question_ids))
        .distinct()
    )).scalars().all())
    workflows = (await db.execute(select(PerformanceTemplateWorkflow))).scalars().all()
    references = {
        workflow.template_id: review_question_ids([workflow.nodes, workflow.content_library]) & question_ids
        for workflow in workflows
    }
    used_templates = {workflow.template_id for workflow in workflows if (workflow.cycle_count or 0) > 0}
    if any(references.values()):
        cycles = (await db.execute(select(PerformanceCycle))).scalars().all()
        for cycle in cycles:
            used_templates.update(
                int(str(value)) for value in [cycle.template_id, *(cycle.template_ids or [])]
                if str(value).isdigit()
            )
    template_questions = set().union(*references.values())
    cycle_questions = set().union(*(ids for template_id, ids in references.items() if template_id in used_templates))
    snapshots = (await db.execute(select(PerformanceProjectNodeSnapshot.config))).scalars().all()
    for config in snapshots:
        cycle_questions.update(review_question_ids(config) & question_ids)
    blockers = {}
    for question_id in question_ids:
        if question_id in parents:
            blockers[question_id] = ("PERFORMANCE_REVIEW_QUESTION_HAS_CHILDREN", "此评估题存在子题，不允许删除")
        elif question_id in cycle_questions:
            blockers[question_id] = ("PERFORMANCE_REVIEW_QUESTION_IN_CYCLE", "此评估题已被周期使用，不允许删除")
        elif question_id in template_questions:
            blockers[question_id] = ("PERFORMANCE_REVIEW_QUESTION_IN_TEMPLATE", "此评估题已被模板引用，不允许删除")
    return blockers


async def _question_delete_blocker(db: AsyncSession, question: PerformanceReviewQuestion) -> tuple[str, str] | None:
    return (await _question_delete_blockers(db, {question.id})).get(question.id)


async def _is_rule_used(db: AsyncSession, rule_id: int) -> bool:
    question_id = (
        await db.execute(
            select(PerformanceReviewQuestion.id)
            .where(PerformanceReviewQuestion.rule_id == rule_id)
            .limit(1)
        )
    ).scalar_one_or_none()
    return question_id is not None


def _restricted_update() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "PERFORMANCE_REVIEW_RULE_EDIT_RESTRICTED",
            "message": "此评估规则已被使用，部分内容不允许修改",
        },
    )


def _validate_used_rating_update(old_config: dict[str, Any], new_config: dict[str, Any]) -> None:
    def display_mode(config: dict[str, Any]) -> str:
        value = config.get("displayMode", config.get("display_mode", "标签样式"))
        if value not in {"标签样式", "下拉样式"}:
            raise _restricted_update()
        return value

    display_mode(old_config)
    display_mode(new_config)
    old_non_levels = {
        key: value for key, value in old_config.items() if key not in {"levels", "displayMode", "display_mode"}
    }
    new_non_levels = {
        key: value for key, value in new_config.items() if key not in {"levels", "displayMode", "display_mode"}
    }
    if old_non_levels != new_non_levels:
        raise _restricted_update()
    old_levels = old_config.get("levels", [])
    new_levels = new_config.get("levels", [])
    if not isinstance(old_levels, list) or not isinstance(new_levels, list) or len(old_levels) != len(new_levels):
        raise _restricted_update()
    editable_keys = {"id", "color", "code", "name", "value", "description"}
    for old_level, new_level in zip(old_levels, new_levels, strict=True):
        if not isinstance(old_level, dict) or not isinstance(new_level, dict):
            raise _restricted_update()
        if {key: value for key, value in old_level.items() if key not in editable_keys} != {
            key: value for key, value in new_level.items() if key not in editable_keys
        }:
            raise _restricted_update()


def _validate_mapping_config(old_mapping: dict[str, Any], new_mapping: dict[str, Any]) -> None:
    if old_mapping.get("min") != new_mapping.get("min") or old_mapping.get("max") != new_mapping.get("max"):
        raise _restricted_update()
    old_intervals = old_mapping.get("intervals", [])
    new_intervals = new_mapping.get("intervals", [])
    if not isinstance(old_intervals, list) or not isinstance(new_intervals, list) or len(old_intervals) != len(new_intervals):
        raise _restricted_update()


def _validate_used_mapping_update(old_config: dict[str, Any], new_config: dict[str, Any]) -> None:
    if isinstance(old_config.get("mapping"), dict):
        if {key: value for key, value in old_config.items() if key != "mapping"} != {
            key: value for key, value in new_config.items() if key != "mapping"
        }:
            raise _restricted_update()
        new_mapping = new_config.get("mapping")
        if not isinstance(new_mapping, dict):
            raise _restricted_update()
        _validate_mapping_config(old_config["mapping"], new_mapping)
        return
    _validate_mapping_config(old_config, new_config)


def _validate_used_rule_update(rule: PerformanceReviewRule, payload: ReviewRuleWriteRequest) -> None:
    if rule.review_type != payload.review_type or (rule.remark or "") != payload.remark:
        raise _restricted_update()
    old_config = rule.config or {}
    if rule.review_type == "评级":
        _validate_used_rating_update(old_config, payload.config)
    elif rule.review_type == "评分":
        if old_config != payload.config:
            raise _restricted_update()
    else:
        _validate_used_mapping_update(old_config, payload.config)


async def _active_rule(db: AsyncSession, rule_id: int, *, for_update: bool = False) -> PerformanceReviewRule:
    rule = await db.get(PerformanceReviewRule, rule_id, **({"with_for_update": True} if for_update else {}))
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PERFORMANCE_REVIEW_RULE_NOT_FOUND", "message": "评估规则不存在"},
        )
    if rule.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_REVIEW_RULE_UNAVAILABLE", "message": "评估规则当前不可用"},
        )
    return rule


@router.get("/review-rules", response_model=ReviewRuleListResponse)
async def list_review_rules(
    review_type: ReviewType | None = None,
    creator: Annotated[str | None, Query(max_length=128)] = None,
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewRuleListResponse:
    statement = select(PerformanceReviewRule).where(PerformanceReviewRule.status == "active")
    if review_type is not None:
        statement = statement.where(PerformanceReviewRule.review_type == review_type)
    if creator:
        statement = statement.where(_employee_creator_filter(creator))
    rules = (
        await db.execute(
            statement.order_by(PerformanceReviewRule.created_at.desc(), PerformanceReviewRule.id.desc())
        )
    ).scalars().all()
    used_rule_ids = set()
    if rules:
        used_rule_ids = set(
            (
                await db.execute(
                    select(PerformanceReviewQuestion.rule_id)
                    .where(PerformanceReviewQuestion.rule_id.in_([rule.id for rule in rules]))
                    .distinct()
                )
            ).scalars().all()
        )
    items = [_rule_option(rule, is_used=rule.id in used_rule_ids) for rule in rules]
    await _hydrate_rule_creators(db, items, rules)
    return ReviewRuleListResponse(items=items)


@router.post(
    "/review-rules",
    response_model=ReviewRuleDetail,
    status_code=status.HTTP_201_CREATED,
)
async def create_review_rule(
    payload: ReviewRuleWriteRequest,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewRuleDetail:
    actor = await resolve_trusted_performance_actor(db, context)
    rule = PerformanceReviewRule(
        name=payload.name.strip(),
        review_type=payload.review_type,
        status="active",
        config=payload.config,
        remark=payload.remark,
        created_by_type=actor.actor_type,
        created_by_ref=actor.actor_ref,
    )
    db.add(rule)
    await db.flush()
    _audit_review(db, context, rule, "CREATED")
    await db.commit()
    await db.refresh(rule)
    return _rule_detail(rule, is_used=False)


@router.patch(
    "/review-rules/{rule_id}",
    response_model=ReviewRuleDetail,
)
async def update_review_rule(
    rule_id: int,
    payload: ReviewRuleWriteRequest,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewRuleDetail:
    rule = await _active_rule(db, rule_id, for_update=True)
    is_used = await _is_rule_used(db, rule_id)
    if is_used:
        _validate_used_rule_update(rule, payload)
    changed = _update_fields(rule, {
        "name": payload.name.strip(), "review_type": payload.review_type,
        "config": payload.config, "remark": payload.remark,
    })
    if changed:
        _audit_review(db, context, rule, "UPDATED", changed_fields=changed)
    await db.commit()
    await db.refresh(rule)
    return _rule_detail(rule, is_used=is_used)


@router.delete("/review-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_review_rule(
    rule_id: int,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> Response:
    rule = await db.get(PerformanceReviewRule, rule_id, with_for_update=True)
    if rule is None or rule.status != "active":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PERFORMANCE_REVIEW_RULE_NOT_FOUND", "message": "评估规则不存在"},
        )
    if await _is_rule_used(db, rule_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "PERFORMANCE_REVIEW_RULE_IN_USE",
                "message": "此评估规则已被使用，不允许删除",
            },
        )
    rule.status = "inactive"
    _audit_review(db, context, rule, "DELETED", changed_fields=["status"])
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/review-rules/{rule_id}", response_model=ReviewRuleDetail)
async def get_review_rule(
    rule_id: int,
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewRuleDetail:
    rule = await _active_rule(db, rule_id)
    item = _rule_detail(rule, is_used=await _is_rule_used(db, rule_id))
    await _hydrate_rule_creators(db, [item], [rule])
    return item


@router.get("/review-questions", response_model=ReviewQuestionListResponse)
async def list_review_questions(
    review_type: ReviewType | None = None,
    is_sub_question: bool | None = None,
    rule_id: int | None = Query(default=None, ge=1),
    creator: Annotated[str | None, Query(max_length=128)] = None,
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewQuestionListResponse:
    statement = (
        select(PerformanceReviewQuestion, PerformanceReviewRule)
        .join(PerformanceReviewRule, PerformanceReviewRule.id == PerformanceReviewQuestion.rule_id)
    )
    if review_type is not None:
        statement = statement.where(
            PerformanceReviewRule.review_type == review_type,
            PerformanceReviewRule.status == "active",
        )
    if is_sub_question is not None:
        statement = statement.where(PerformanceReviewQuestion.is_sub_question.is_(is_sub_question))
    if rule_id is not None:
        statement = statement.where(PerformanceReviewQuestion.rule_id == rule_id)
    if creator:
        # 创建人列展示规则创建人（前端 creator 取自 rule.creator），过滤保持一致
        statement = statement.where(_employee_creator_filter(creator))
    rows = (
        await db.execute(
            statement.order_by(PerformanceReviewQuestion.created_at.desc(), PerformanceReviewQuestion.id.desc())
        )
    ).all()
    blockers = await _question_delete_blockers(db, {question.id for question, _rule in rows})
    items = [
        _question_response(question, rule).model_copy(update={
            "deletable": question.id not in blockers,
            "delete_reason": blockers[question.id][1] if question.id in blockers else "",
        })
        for question, rule in rows
    ]
    await _hydrate_rule_creators(db, (item.rule for item in items), (rule for _, rule in rows))
    return ReviewQuestionListResponse(items=items)


@router.get("/review-questions/sub-question-options", response_model=ReviewSubQuestionOptionListResponse)
async def list_sub_question_options(
    calculation_rule: CalculationRule,
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewSubQuestionOptionListResponse:
    rows = (
        await db.execute(
            select(PerformanceReviewQuestion, PerformanceReviewRule)
            .join(PerformanceReviewRule, PerformanceReviewRule.id == PerformanceReviewQuestion.rule_id)
            .where(
                PerformanceReviewQuestion.is_sub_question.is_(True),
                PerformanceReviewRule.status == "active",
            )
            .order_by(PerformanceReviewQuestion.created_at.desc(), PerformanceReviewQuestion.id.desc())
        )
    ).all()
    items = [
        option
        for question, rule in rows
        for option in [_sub_question_option(question, rule, calculation_rule)]
        if option is not None
    ]
    return ReviewSubQuestionOptionListResponse(items=items)


@router.get("/review-questions/{question_id}", response_model=ReviewQuestionResponse)
async def get_review_question(
    question_id: int,
    _: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewQuestionResponse:
    row = (
        await db.execute(
            select(PerformanceReviewQuestion, PerformanceReviewRule)
            .join(PerformanceReviewRule, PerformanceReviewRule.id == PerformanceReviewQuestion.rule_id)
            .where(PerformanceReviewQuestion.id == question_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PERFORMANCE_REVIEW_QUESTION_NOT_FOUND", "message": "评估题不存在"},
        )
    question, rule = row
    if rule.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "PERFORMANCE_REVIEW_RULE_UNAVAILABLE", "message": "评估题关联的评估规则当前不可用"},
        )
    item = _question_response(question, rule)
    await _hydrate_rule_creators(db, [item.rule], [rule])
    return item


def _apply_level_descriptions(rule: PerformanceReviewRule, descriptions: dict[str, str] | None) -> bool:
    if descriptions is None:
        return False
    if rule.review_type != "评级":
        raise HTTPException(status_code=422, detail={"code": "PERFORMANCE_REVIEW_LEVEL_INVALID", "message": "仅评级规则可配置等级描述"})
    config = rule.config or {}
    levels = config.get("levels")
    if not isinstance(levels, list) or any(not isinstance(level, dict) for level in levels):
        raise HTTPException(status_code=422, detail={"code": "PERFORMANCE_REVIEW_LEVEL_INVALID", "message": "评级等级配置无效"})
    ids = [str(level.get("id") or level.get("code") or index) for index, level in enumerate(levels)]
    if len(ids) != len(set(ids)) or any(key not in ids or not isinstance(value, str) or len(value) > 1000 for key, value in descriptions.items()):
        raise HTTPException(status_code=422, detail={"code": "PERFORMANCE_REVIEW_LEVEL_INVALID", "message": "等级描述与评估规则不匹配"})
    updated_levels = [
        {**level, **({"description": descriptions[ids[index]]} if ids[index] in descriptions else {})}
        for index, level in enumerate(levels)
    ]
    if levels == updated_levels:
        return False
    rule.config = {**config, "levels": updated_levels}
    return True


@router.post(
    "/review-questions",
    response_model=ReviewQuestionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_review_question(
    payload: ReviewQuestionCreateRequest,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewQuestionResponse:
    rule = await _active_rule(db, payload.rule_id, for_update=True)
    parent = None
    if payload.parent_question_id is not None:
        parent = await db.get(PerformanceReviewQuestion, payload.parent_question_id)
        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "PERFORMANCE_PARENT_QUESTION_NOT_FOUND", "message": "父评估题不存在"},
            )
        if parent.is_sub_question:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "PERFORMANCE_PARENT_QUESTION_INVALID", "message": "子评估题不能作为父评估题"},
            )

    question = PerformanceReviewQuestion(
        language=payload.language,
        name=payload.name.strip(),
        description=payload.description,
        type=payload.type,
        is_sub_question=payload.is_sub_question,
        parent_question_id=payload.parent_question_id,
        rule_id=payload.rule_id,
        display_mode=payload.display_mode or "标签样式",
        remark=payload.remark,
        created_by_type=context.subject_type,
        created_by_ref=str(context.subject_id),
    )
    rule_changed = _apply_level_descriptions(rule, payload.level_descriptions)
    db.add(question)
    await db.flush()
    _audit_review(db, context, question, "CREATED")
    if rule_changed:
        _audit_review(db, context, rule, "UPDATED", changed_fields=["config.levels.description"], source_question_id=question.id)
    await db.commit()
    await db.refresh(question)
    return _question_response(question, rule)


@router.patch(
    "/review-questions/{question_id}",
    response_model=ReviewQuestionResponse,
)
async def update_review_question(
    question_id: int,
    payload: ReviewQuestionCreateRequest,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> ReviewQuestionResponse:
    question = await db.get(PerformanceReviewQuestion, question_id, with_for_update=True)
    if question is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PERFORMANCE_REVIEW_QUESTION_NOT_FOUND", "message": "评估题不存在"},
        )
    rule = await _active_rule(db, payload.rule_id, for_update=True)
    if payload.parent_question_id is not None:
        parent = await db.get(PerformanceReviewQuestion, payload.parent_question_id)
        if parent is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={"code": "PERFORMANCE_PARENT_QUESTION_NOT_FOUND", "message": "父评估题不存在"},
            )
        if parent.is_sub_question or parent.id == question.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"code": "PERFORMANCE_PARENT_QUESTION_INVALID", "message": "父评估题关系无效"},
            )

    rule_changed = _apply_level_descriptions(rule, payload.level_descriptions)
    changed = _update_fields(question, {
        "language": payload.language, "name": payload.name.strip(), "description": payload.description,
        "type": payload.type, "is_sub_question": payload.is_sub_question,
        "parent_question_id": payload.parent_question_id, "rule_id": payload.rule_id,
        "display_mode": question.display_mode if payload.display_mode is None else payload.display_mode,
        "remark": payload.remark,
    })
    if changed:
        _audit_review(db, context, question, "UPDATED", changed_fields=changed)
    if rule_changed:
        _audit_review(db, context, rule, "UPDATED", changed_fields=["config.levels.description"], source_question_id=question.id)
    await db.commit()
    await db.refresh(question)
    return _question_response(question, rule)


@router.delete("/review-questions/{question_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_review_question(
    question_id: int,
    context: PerformanceAccessContext = Depends(
        require_performance_permission("performance.configuration.manage")
    ),
    db: AsyncSession = Depends(get_session),
) -> Response:
    question = await db.get(PerformanceReviewQuestion, question_id, with_for_update=True)
    if question is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "PERFORMANCE_REVIEW_QUESTION_NOT_FOUND", "message": "评估题不存在"},
        )
    blocker = await _question_delete_blocker(db, question)
    if blocker is not None:
        code, message = blocker
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": code, "message": message})
    await db.delete(question)
    _audit_review(db, context, question, "DELETED")
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
