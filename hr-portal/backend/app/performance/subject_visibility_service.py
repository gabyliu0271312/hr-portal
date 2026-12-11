"""Role-based disclosure rules for evaluated-person profile fields."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.data.employee_roster_contract import format_job_sequence, organization_leaf
from app.performance.assessment_roles import ROLE_CALIBRATOR, ROLE_DOTTED_MANAGER, ROLE_LINE_MANAGER, ROLE_METRIC_EVALUATOR, ROLE_PROJECT_MANAGER, ROLE_REVIEWEE, ROLE_REVIEWER_360, node_role_code
from app.performance.project_administrators import confirmed_project_administrator, is_project_administrator
from app.performance.auth_context import PerformanceAccessContext, resolve_trusted_performance_actor
from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
from app.performance.models import (
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectNodeSnapshot,
    PerformanceSubjectVisibilitySetting,
)

SUBJECT_VISIBILITY_FIELDS = (
    ("department", "部门"),
    ("position_level", "职级"),
    ("job_sequence", "序列"),
    ("direct_supervisor", "直属上级"),
    ("hrbp", "HRBP"),
    ("hire_date", "入职日期"),
    ("employee_type", "人员类型"),
)
SUBJECT_VISIBILITY_FIELD_LABELS = dict(SUBJECT_VISIBILITY_FIELDS)
SUBJECT_VISIBILITY_ROLES = (
    ("reviewee", "被评估人"),
    ("leader", "实线上级"),
    ("dotted_leader", "虚线上级"),
    ("pdt_manager", "PDT 管理者"),
    ("metric_reviewer", "指标评价人"),
    ("reviewer_360", "360°评估人"),
    ("adjuster", "校准人"),
    ("hrbp", "HRBP"),
    ("activity_manager", "项目管理员"),
    ("other", "其他角色"),
)
SUBJECT_VISIBILITY_ROLE_LABELS = dict(SUBJECT_VISIBILITY_ROLES)
VISIBILITY_BY_ROLE_CODE = {
    ROLE_REVIEWEE: "reviewee",
    ROLE_LINE_MANAGER: "leader",
    ROLE_DOTTED_MANAGER: "dotted_leader",
    ROLE_PROJECT_MANAGER: "pdt_manager",
    ROLE_METRIC_EVALUATOR: "metric_reviewer",
    ROLE_REVIEWER_360: "reviewer_360",
    ROLE_CALIBRATOR: "adjuster",
}
DEFAULT_SUBJECT_VISIBILITY_RULES = {
    "reviewee": ["department", "position_level", "job_sequence"],
    "leader": ["department", "position_level", "job_sequence", "direct_supervisor", "hire_date"],
    "dotted_leader": ["department", "position_level", "job_sequence", "direct_supervisor", "hire_date"],
    "pdt_manager": ["department"],
    "metric_reviewer": ["department"],
    "reviewer_360": ["department", "job_sequence", "direct_supervisor", "hire_date"],
    "adjuster": ["department", "position_level", "job_sequence", "direct_supervisor", "hire_date"],
    "hrbp": ["department", "position_level", "job_sequence", "direct_supervisor", "hire_date"],
    "activity_manager": ["department", "position_level", "job_sequence", "direct_supervisor", "hire_date", "employee_type"],
    "other": ["department", "job_sequence", "direct_supervisor", "hire_date"],
}


def normalize_subject_visibility_rules(raw: object) -> dict[str, list[str]]:
    source = raw if isinstance(raw, dict) else {}
    allowed = set(SUBJECT_VISIBILITY_FIELD_LABELS)
    result: dict[str, list[str]] = {}
    for role_key, _ in SUBJECT_VISIBILITY_ROLES:
        values = source.get(role_key, DEFAULT_SUBJECT_VISIBILITY_RULES[role_key])
        if not isinstance(values, list):
            values = DEFAULT_SUBJECT_VISIBILITY_RULES[role_key]
        result[role_key] = list(dict.fromkeys(str(value) for value in values if str(value) in allowed))
    return result


_read_batch = ContextVar("performance_profile_read_batch", default=None)


@contextmanager
def subject_read_batch(db):
    token = _read_batch.set((db, {}))
    try:
        yield
    finally:
        _read_batch.reset(token)


async def read_subject_reference(db, key, load):
    batch = _read_batch.get()
    if batch is None or batch[0] is not db:
        return await load()
    cache = batch[1]
    if key not in cache:
        cache[key] = await load()
    return cache[key]


async def load_subject_visibility_rules(db: AsyncSession) -> dict[str, list[str]]:
    setting = await read_subject_reference(db, ("visibility_setting",), lambda: db.get(PerformanceSubjectVisibilitySetting, 1))
    return normalize_subject_visibility_rules(getattr(setting, "rules", None))


async def resolve_subject_visibility_role(
    db: AsyncSession,
    context: PerformanceAccessContext,
    actor_ref: str,
    member: PerformanceProjectMember | None,
    node: PerformanceProjectNodeSnapshot,
    project: PerformanceProject | None,
) -> str:
    if context.management_role == "hrbp":
        return "hrbp"
    admin = False
    if project and is_project_administrator(project, actor_ref):
        actor = await read_subject_reference(db, ("visibility_actor", context, project.cycle_ref), lambda: resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref))
        admin = actor.actor_type == "EMPLOYEE" and actor.actor_ref == actor_ref and await confirmed_project_administrator(
            db, project, actor_ref, cycle_identity_verified=not context.effective_employee_no,
        )
    if context.management_role == "project_admin":
        return "activity_manager" if admin else "other"
    target_ref = getattr(member, "employee_no", None) if member else None
    if target_ref and actor_ref == target_ref:
        return "reviewee"
    if member and actor_ref == str(getattr(member, "direct_supervisor_employee_no", None) or ""):
        return "leader"
    if admin:
        return "activity_manager"
    cycle_ref = getattr(project, "cycle_ref", None) if project else None
    if cycle_ref and member is not None and getattr(member, "organization_ref", None):
        try:
            scopes = await read_subject_reference(
                db, ("hrbp_scope", cycle_ref, actor_ref),
                lambda: load_cycle_hrbp_scopes(db, cycle_ref, actor_ref),
            )
        except (AttributeError, AssertionError):
            scopes = []
        if matching_hrbp_employee_nos(member, scopes):
            return "hrbp"
    template = (getattr(node, "config", None) or {}).get("template")
    template = template if isinstance(template, dict) else {}
    role_code = node_role_code(template)
    if role_code in VISIBILITY_BY_ROLE_CODE:
        return VISIBILITY_BY_ROLE_CODE[role_code]
    if getattr(node, "node_type", "") == "calibration":
        return "adjuster"
    return "other"


def mask_profile_values(values: dict, visible_fields: list[str]) -> dict:
    allowed = set(visible_fields)
    for key in ("department", "position_level", "job_sequence", "direct_supervisor", "hire_date", "employee_type", "employment_status"):
        if key not in allowed:
            values[key] = None
    if "department" not in allowed:
        for key in ("company_org", "department", "department_2", "department_3", "department_4", "department_5"):
            values[key] = None
    if "job_sequence" not in allowed:
        values["job_family"] = None
        values["job_category"] = None
    return values


def subject_profile_items(
    member: PerformanceProjectMember | None,
    visible_fields: list[str],
    *,
    direct_supervisor_name: str | None = None,
) -> list[dict[str, str]]:
    if member is None:
        return []
    hire_date = getattr(member, "hire_date", None)
    values = {
        "department": organization_leaf(member),
        "position_level": getattr(member, "position_level", None),
        "job_sequence": format_job_sequence(getattr(member, "job_family", None), getattr(member, "job_category", None)),
        "direct_supervisor": direct_supervisor_name,
        "hire_date": hire_date.isoformat() if hire_date else None,
        "employee_type": getattr(member, "employee_type", None),
    }
    return [
        {"key": key, "label": SUBJECT_VISIBILITY_FIELD_LABELS[key], "value": str(values[key])}
        for key in visible_fields
        if values.get(key) not in (None, "")
    ]


def default_subject_visibility_rules() -> dict[str, list[str]]:
    return deepcopy(DEFAULT_SUBJECT_VISIBILITY_RULES)
