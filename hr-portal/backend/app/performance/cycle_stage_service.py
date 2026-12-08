"""Cycle-stage preview, validation and project-start protection."""
from collections import Counter, defaultdict
import json
from typing import Annotated
from uuid import NAMESPACE_URL, uuid5

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import literal, select, union_all

from app.performance.assessment_roles import (
    FIXED_ROLE_BY_NODE_TYPE,
    MANAGER_LEVELS,
    ROLE_BY_CODE,
    ROLE_BY_EXECUTOR_TYPE,
    ROLE_LINE_MANAGER,
)
from app.performance.models import (
    PROJECT_STATUS_STARTED,
    PROJECT_STATUS_STARTING,
    PerformanceAuditEvent,
    PerformanceProject,
    PerformanceTemplateWorkflow,
)
from app.performance.template_workflow_service import ALLOWED_NODE_TYPES


class CycleStageMember(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: int = Field(gt=0, strict=True)
    node_id: str = Field(min_length=1)


class CycleStage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"\S")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    members: list[CycleStageMember] = Field(min_length=1)


class CycleStageOptionsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_ids: list[Annotated[int, Field(gt=0, strict=True)]]
    cycle_id: int | None = Field(default=None, gt=0, strict=True)


class CycleStageNode(CycleStageMember):
    name: str
    template_name: str
    node_type: str
    executor_label: str
    compatibility_key: str


class CycleStageOptions(BaseModel):
    stages: list[CycleStage]
    nodes: list[CycleStageNode]


def stage_error(code, message, status_code=422):
    raise HTTPException(status_code=status_code, detail={"code": code, "message": message})


async def cycle_stage_project_states(db, cycle_refs):
    states = defaultdict(set)
    projects = select(PerformanceProject.cycle_ref, PerformanceProject.status).where(
        PerformanceProject.cycle_ref.in_(cycle_refs),
        PerformanceProject.status.in_((PROJECT_STATUS_STARTING, PROJECT_STATUS_STARTED, "ARCHIVED")),
    ).distinct()
    history = select(PerformanceAuditEvent.cycle_ref, literal("EVER_STARTED")).where(
        PerformanceAuditEvent.cycle_ref.in_(cycle_refs),
        PerformanceAuditEvent.event_type == "PERFORMANCE_PROJECT_STARTED",
    ).distinct()
    for cycle_ref, state in (await db.execute(union_all(projects, history))).all():
        states[cycle_ref].add(state)
    return states


def _executor_identity(node):
    kind = node.get("node_type")
    if kind not in ALLOWED_NODE_TYPES or kind == "result_reconsideration":
        return None, ()
    fixed_role = FIXED_ROLE_BY_NODE_TYPE.get(kind)
    if fixed_role:
        return fixed_role, ()
    types = node.get("executor_types") or []
    roles = {ROLE_LINE_MANAGER if value in MANAGER_LEVELS else ROLE_BY_EXECUTOR_TYPE.get(value) for value in types}
    role = node.get("executor_role_code")
    if role is None and len(roles) == 1:
        role = next(iter(roles))
    if role not in ROLE_BY_CODE or roles - {role}:
        return None, ()
    if role != ROLE_LINE_MANAGER:
        return role, ()
    tiers = tuple(sorted(set(types) & MANAGER_LEVELS)) or ("DIRECT_MANAGER",)
    if kind == "reviewer_360_confirm" and "LEVEL_3_MANAGER_PLUS" in tiers:
        return None, ()
    return role, tiers


def _node_option(template, node):
    node_id = node.get("node_id")
    kind = node.get("node_type")
    if not isinstance(node_id, str) or not node_id.strip() or not kind or (node.get("system") and kind not in ALLOWED_NODE_TYPES):
        return None
    role, tiers = _executor_identity(node)
    evaluation = node.get("evaluation_type")
    if evaluation is None and kind == "evaluation":
        evaluation = "SINGLE"
    final = node.get("include_final_result", False)
    if role is None or evaluation not in (None, "SINGLE", "MULTI") or final not in (False, True, None):
        identity = ("isolated", template.id, node_id)
    else:
        identity = (kind, role, tiers, bool(final), evaluation)
    return CycleStageNode(
        template_id=template.id, node_id=node_id, name=(node.get("name") or "").strip() or node_id,
        template_name=template.name, node_type=kind,
        executor_label=node.get("executor_label") or (ROLE_BY_CODE[role][1] if role else ""),
        compatibility_key=json.dumps(identity, separators=(",", ":")),
    )


async def stage_node_options(db, templates):
    if len(templates) <= 1:
        return []
    workflows = (await db.execute(select(PerformanceTemplateWorkflow).where(
        PerformanceTemplateWorkflow.template_id.in_([template.id for template in templates]),
    ).execution_options(populate_existing=True))).scalars().all()
    nodes_by_template = {workflow.template_id: workflow.nodes or [] for workflow in workflows}
    options = []
    seen = set()
    for template in templates:
        for node in nodes_by_template.get(template.id, []):
            option = _node_option(template, node)
            if option is None:
                continue
            key = (option.template_id, option.node_id)
            if key in seen:
                stage_error("CYCLE_STAGES_INVALID", "模板流程中的环节标识不唯一")
            seen.add(key)
            options.append(option)
    return options


def auto_group_stages(nodes):
    occurrences = Counter()
    groups = {}
    for node in nodes:
        occurrence_key = (node.template_id, node.compatibility_key)
        occurrences[occurrence_key] += 1
        key = (node.compatibility_key, occurrences[occurrence_key])
        if key not in groups:
            groups[key] = CycleStage(
                id=str(uuid5(NAMESPACE_URL, f"performance-cycle-stage:{key[0]}:{key[1]}")), name=node.name,
                members=[CycleStageMember(template_id=node.template_id, node_id=node.node_id)],
            )
        else:
            groups[key].members.append(CycleStageMember(template_id=node.template_id, node_id=node.node_id))
    return list(groups.values())


def validate_stages(stages, nodes):
    eligible = {(node.template_id, node.node_id): node.compatibility_key for node in nodes}
    seen_ids, seen_members = set(), set()
    for stage in stages:
        if stage["id"] in seen_ids:
            stage_error("CYCLE_STAGES_INVALID", "周期环节标识不能重复")
        seen_ids.add(stage["id"])
        members = [(member["template_id"], member["node_id"]) for member in stage["members"]]
        if any(member not in eligible or member in seen_members for member in members):
            stage_error("CYCLE_STAGES_INVALID", "模板环节无效或已在其他周期环节中")
        if len({member[0] for member in members}) != len(members):
            stage_error("CYCLE_STAGES_INVALID", "同一周期环节不能包含同一模板的多个环节")
        if len({eligible[member] for member in members}) != 1:
            stage_error("CYCLE_STAGES_INVALID", "仅可合并执行语义一致的模板环节")
        seen_members.update(members)
    if seen_members != eligible.keys():
        stage_error("CYCLE_STAGES_INVALID", "每个可配置的模板环节都必须包含在且仅包含在一个周期环节中")


def check_stage_update(cycle, payload, template_ids, previous_template_ids, states):
    current = getattr(cycle, "semester_stages", None) or []
    revision = getattr(cycle, "semester_stages_revision", 0) or 0
    incoming = payload.get("semester_stages", current)
    changed_templates = set(template_ids) != set(previous_template_ids)
    removed = set(previous_template_ids) - set(template_ids)
    removes_mapping = any(member["template_id"] in removed for stage in current for member in stage["members"])
    if states and (incoming != current or removes_mapping or (PROJECT_STATUS_STARTING in states and changed_templates and current)):
        stage_error("CYCLE_STAGES_LOCKED", "周期已有启动中或已启动的项目，不能修改周期环节", 409)
    if ("semester_stages" in payload or "semester_stages_revision" in payload) and payload.get("semester_stages_revision") != revision:
        stage_error("CYCLE_STAGES_VERSION_CONFLICT", "周期环节已变更，请刷新后重试", 409)
    if not states and current and changed_templates and "semester_stages" not in payload:
        stage_error("CYCLE_STAGES_INVALID", "变更所选模板时必须同时提交周期环节配置和版本")
    return incoming, revision
