from copy import deepcopy

from fastapi import HTTPException
from sqlalchemy.exc import MultipleResultsFound

from app.performance.assessment_roles import ROLE_REVIEWEE, node_role_code
from app.performance.auth_context import PerformanceIdentityMappingNotFound, resolve_performance_viewers
from app.performance.subject_visibility_service import read_subject_reference


async def excluded_employee_nos(db, context, cycle_ref=None):
    async def resolve():
        try:
            return frozenset(await resolve_performance_viewers(db, context, cycle_ref))
        except (PerformanceIdentityMappingNotFound, MultipleResultsFound):
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN") from None

    return await read_subject_reference(db, ("excluded_employees", context, cycle_ref), resolve)


def visible_project_settings(settings, excluded, *, allow_self_in_audience=False):
    from app.performance.calibration_service import visible_calibration_rule
    data = dict(settings)
    for field in ("scope_rules", "evaluator_rules", "flow_settings"):
        if field in settings:
            data[field] = deepcopy(settings[field])
    if data.get("scope_employee_nos"):
        data["scope_employee_nos"] = [no for no in data["scope_employee_nos"] if str(no).strip() not in excluded]
    for key in ("scope_rules", "evaluator_rules"):
        if key == "evaluator_rules" and allow_self_in_audience:
            continue
        for group in (data.get(key) or {}).get("groups") or []:
            for condition in group.get("conditions") or []:
                if condition.get("field") == "employee":
                    condition["values"] = [no for no in condition.get("values") or [] if str(no).strip() not in excluded]
    for node in ((data.get("flow_settings") or {}).get("node_settings") or {}).values():
        for phase in (node.get("calibration") or {}).get("phases") or []:
            if phase.get("rules"):
                phase["rules"] = [visible_calibration_rule(rule, excluded) for rule in phase["rules"]]
    return data


def task_visible(task, node, handler, excluded):
    if not task.target_employee_no:
        return False
    if task.target_employee_no not in excluded:
        return True
    if task.target_employee_no != handler or task.handler_ref != handler or task.task_kind != node.node_type:
        return False
    if task.task_kind not in {"work_summary", "evaluation", "reviewer_360_invite"}:
        return False
    return node_role_code({"node_type": node.node_type, **((node.config or {}).get("template") or {})}) == ROLE_REVIEWEE


async def visible_task_rows(db, context, rows, handler, *, node_first=False):
    visible, by_cycle = [], {}
    for row in rows:
        task, node = (row[1], row[0]) if node_first else (row[0], row[1])
        cycle_ref = task.cycle_ref
        if not cycle_ref:
            continue
        if cycle_ref not in by_cycle:
            by_cycle[cycle_ref] = await excluded_employee_nos(db, context, cycle_ref)
        actor = handler.get(node.project_id) if isinstance(handler, dict) else handler
        if task_visible(task, node, actor, by_cycle[cycle_ref]):
            visible.append(row)
    return visible


async def require_other_employee(db, context, cycle_ref, employee_no, detail="PROJECT_MEMBER_NOT_FOUND"):
    if not employee_no or employee_no in await excluded_employee_nos(db, context, cycle_ref):
        raise HTTPException(404, detail)
