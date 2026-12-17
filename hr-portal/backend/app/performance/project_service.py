"""Project lifecycle services for cycle-scoped project configuration."""
from __future__ import annotations

import re
from copy import deepcopy
from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.performance.history_archive import HISTORY_CYCLE_REF
from app.data.employee_roster_contract import (
    EmployeeRosterContractError,
    ORGANIZATION_FIELDS,
    organization_path,
    employee_roster_table,
    normalize_employee_no,
    normalize_roster_date,
    normalize_roster_text,
    require_employee_roster_columns,
)
from app.performance.assessment_roles import ROLE_CALIBRATOR, ROLE_DOTTED_MANAGER, ROLE_LINE_MANAGER, ROLE_METRIC_EVALUATOR, ROLE_PROJECT_MANAGER, ROLE_REVIEWEE, ROLE_REVIEWER_360, node_role_code, normalize_executor_identity, validate_executor_roles
from app.performance.calibration_service import calibration_template, resolve_calibration, match_calibration_rule, canonical_flow, calibration_digest, editing_policy, validate_calibration_change, apply_calibration_delta, CalibrationConflict
from app.performance.authorization_service import AuditEventInput, PerformanceAuditService
from app.performance.self_summary_service import hydrate_self_summary_template, resolve_self_summary_content
from app.performance.project_administrators import ProjectValidationError, admin_fields, resolve_admin_fields, administrator_strings
from app.performance.scope_options import build_organization_tree
from app.performance.models import (
    CYCLE_LEAVER_MODE_REPORT_ONLY,
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceCycle,
    PerformanceCycleProjectManager,
    PerformanceNodeTask,
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    PerformanceProjectNodeSnapshot,
    PerformanceTemplateWorkflow,
    PerformanceOtherSetting,
    PROJECT_STATUS_DRAFT,
    PROJECT_STATUS_STARTING,
    PROJECT_STATUS_STARTED,
    AUTHORIZATION_SNAPSHOT_STATUS_LOCKED,
)



INVITE_LOCKED_FIELDS = {
    "default_invite": "DIRECT_SUBORDINATES",
    "minimum_invited_count": 0,
    "maximum_invited_count": None,
    "second_prompt_enabled": False,
    "second_prompt_count": None,
    "second_prompt_mode": "SUGGESTED",
    "exclude_default_invite_from_limit": False,
    "recommended_invite": [],
    "allow_voluntary_okr_access": False,
    "imported_default_invites": [],
}


def validate_started_invite_settings(old_nodes, new_nodes):
    for node_id in old_nodes.keys() | new_nodes.keys():
        before = (old_nodes.get(node_id) or {}).get("invite") or {}
        after = (new_nodes.get(node_id) or {}).get("invite") or {}
        if not before and after:
            before = {"minimum_invited_count": 5, "exclude_default_invite_from_limit": True}
        if (before and not after) or any(
            before.get(key, default) != after.get(key, default)
            for key, default in INVITE_LOCKED_FIELDS.items()
        ):
            raise CalibrationConflict("PROJECT_360_INVITE_LOCKED", "项目已启动，不能修改已锁定的360°评估人设置")


def reconsideration_handler_employee_nos(node_settings) -> list[str]:
    reconsideration = (node_settings or {}).get("result_reconsideration") or {}
    values = reconsideration.get("handler_employee_nos")
    if values is None:
        values = [reconsideration.get("handler")]
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(value.strip() for value in values if isinstance(value, str) and value.strip()))


def _parse_hire_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _matches_hire_date_condition(actual: Any, condition: dict[str, Any]) -> bool:
    parsed_actual = normalize_roster_date(actual)
    if parsed_actual is None:
        return False
    values = condition.get("values") or []
    operator = condition.get("operator")
    if operator in {"before", "not_before", "after", "not_after"}:
        target = _parse_hire_date(values[0])
        if operator == "before":
            return parsed_actual < target
        if operator == "not_before":
            return parsed_actual >= target
        if operator == "after":
            return parsed_actual > target
        return parsed_actual <= target
    start, end = (_parse_hire_date(value) for value in values)
    matched = start <= parsed_actual <= end
    return matched if operator == "include" else not matched


def _matches_scope_condition(values: dict[str, Any], condition: dict[str, Any]) -> bool:
    field = condition.get("field")
    if field in {"hire_date", "departure_date"}:
        return _matches_hire_date_condition(values.get(field), condition)
    selected = {str(value).strip() for value in condition.get("values", []) if str(value).strip()}
    actual = values.get(field, "")
    if field == "department":
        leaf = actual.rsplit("/", 1)[-1] if actual else ""
        matched = bool(actual and any(actual == value or actual.startswith(f"{value}/") or leaf == value for value in selected))
    elif field == "superior":
        matched = bool(selected.intersection(actual or []))
    else:
        matched = actual in selected
    return matched if condition.get("operator") == "include" else not matched


def _matches_start_project_condition(values: dict[str, Any], condition: dict[str, Any]) -> bool:
    return _matches_scope_condition(values, condition)


DEFAULT_FLOW_SETTINGS = {"node_settings": {}}
MAX_PROJECT_FLOW_NODES = 100
DISTRIBUTION_MODES = {"UNIFIED", "BY_CALIBRATION_SCOPE"}
DISTRIBUTION_CONTROL_MODES = {"HARD", "SOFT"}
DISTRIBUTION_OPERATORS = {"EQ", "LT", "LTE", "GT", "GTE"}
DISTRIBUTION_UNITS = {"PERCENT", "PEOPLE"}
DISTRIBUTION_ROUNDING_METHODS = {"ROUND", "CEIL", "FLOOR", "NONE"}


def distribution_assessment_options(nodes: list[dict], content_library: list[dict]) -> list[dict[str, Any]]:
    final_node = next((node for node in nodes if node.get("include_final_result")), None)
    if final_node is None:
        return []
    resolved = resolve_self_summary_content(final_node, content_library)
    options: list[dict[str, Any]] = []
    seen: set[str] = set()
    for content in resolved.get("content") or []:
        if (content.get("content_slot") or "fill") != "fill" or content.get("type") in {"reference", "prompt"}:
            continue
        for item in content.get("items") or []:
            if item.get("kind") != "rating" and content.get("type") != "rating":
                continue
            item_id = str(item.get("id") or "").strip()
            grade_options = item.get("options") if isinstance(item.get("options"), list) else content.get("options")
            grades = [
                {
                    "value": str(option.get("code") or option.get("id")),
                    "label": str(option.get("code") or option.get("label") or option.get("id")),
                    "legacy_value": str(option.get("id")),
                }
                for option in (grade_options or [])
                if isinstance(option, dict) and (option.get("code") or option.get("id")) is not None
            ]
            if not item_id or not grades or item_id in seen:
                continue
            seen.add(item_id)
            options.append({
                "id": item_id,
                "label": str(item.get("label") or content.get("name") or item_id),
                "description": str(content.get("description") or ""),
                "grade_options": grades,
            })
    return options


def _actor_ref(actor_id: int) -> str:
    return str(actor_id)


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProjectValidationError("流程节点时间格式不合法") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    return parsed.astimezone(UTC)


def _manager_chain_handlers(person: Any, people_by_employee: dict[str, Any], levels: set[str]) -> set[str]:
    handlers: set[str] = set()
    manager_ref = person.direct_supervisor_employee_no
    visited = {person.employee_no}
    depth = 1
    while manager_ref and manager_ref not in visited:
        visited.add(manager_ref)
        if manager_ref not in people_by_employee:
            break
        level = ("DIRECT_MANAGER", "LEVEL_1_MANAGER", "LEVEL_2_MANAGER")[depth - 1] if depth <= 3 else "LEVEL_3_MANAGER_PLUS"
        if level in levels:
            handlers.add(manager_ref)
        manager_ref = people_by_employee[manager_ref].direct_supervisor_employee_no
        depth += 1
    return handlers


def _specified_person_handlers(node: dict) -> set[str]:
    roles = (node.get("executor_config") or {}).get("roles")
    return {
        str(person["employee_no"])
        for role in roles or []
        if isinstance(role, dict) and role.get("type") == "SPECIFIED_PERSON"
        for person in role.get("people") or []
        if isinstance(person, dict) and person.get("employee_no")
    }


def _resolve_node_handlers(node: dict, person: Any, people_by_employee: dict[str, Any]) -> set[str]:
    if node.get("executor_role_code") or node.get("executor_label") in {"被评估人", "实线上级", "虚线上级", "360°评估人", "指标评价人"}:
        node = normalize_executor_identity(node)
    role = node_role_code(node)
    if role == ROLE_REVIEWEE:
        return {person.employee_no}
    if role == ROLE_PROJECT_MANAGER:
        manager = getattr(person, "project_manager_employee_no", None)
        return {manager} if manager else set()
    if role == ROLE_LINE_MANAGER:
        return _manager_chain_handlers(person, people_by_employee, set(node.get("executor_types") or []))
    if role in {ROLE_DOTTED_MANAGER, ROLE_REVIEWER_360, ROLE_METRIC_EVALUATOR, ROLE_CALIBRATOR}:
        return set()
    return _specified_person_handlers(node)


async def _canonical_roster_rows(db: AsyncSession) -> list[dict[str, Any]]:
    try:
        table = employee_roster_table()
        columns = require_employee_roster_columns(table)
    except EmployeeRosterContractError as exc:
        raise ProjectValidationError(str(exc)) from exc
    rows = (await db.execute(select(*[column.label(key) for key, column in columns.items()]))).mappings().all()
    return [{**dict(row), "organization_ref": organization_path(row)} for row in rows]


class PerformanceProjectService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.audit = PerformanceAuditService(db)

    async def _cycle_snapshot_people(self, cycle: PerformanceCycle) -> tuple[Any, list[Any]]:
        snapshot = await self.db.scalar(
            select(PerformanceAuthorizationSnapshot).where(
                PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref,
            )
        )
        if snapshot is None:
            raise ProjectValidationError("周期人员快照不存在，请先同步周期人员")
        people = list((await self.db.execute(
            select(PerformanceAuthorizationSnapshotPerson).where(
                PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id
            )
        )).scalars().all())
        return snapshot, people

    async def evaluator_options(self, cycle: PerformanceCycle, *, keyword: str | None = None, scope_rules=None, excluded=()) -> dict[str, Any]:
        needle = keyword.strip().casefold() if keyword is not None else None
        if needle == "":
            return {"people": []}
        _, people = await self._cycle_snapshot_people(cycle)
        if scope_rules and scope_rules.get("groups"):
            people = self._matching_people(people, {"evaluator_rules": scope_rules})
        people = self._cycle_eligible_people(people, cycle)
        if excluded:
            people = [person for person in people if person.employee_no not in excluded]
        if needle is not None:
            matches = []
            for person in people:
                department = organization_path(person) or None
                if any(needle in value.casefold() for value in (person.employee_no, person.display_name, department) if value):
                    matches.append({"value": person.employee_no, "label": person.display_name, "sub_label": department})
                    if len(matches) == 50:
                        break
            return {"people": matches}
        rows = [
            {"employee_no": person.employee_no, "full_name": person.display_name,
             **{field: getattr(person, field, None) for field in ORGANIZATION_FIELDS}}
            for person in people
        ]
        options = {
            "organization_tree": build_organization_tree(rows),
            "people": sorted([
                {"value": person.employee_no, "label": person.display_name}
                for person in people
            ], key=lambda item: item["value"]),
        }
        for field, key in (
            ("employee_type", "employee_types"),
            ("employment_status", "employment_statuses"),
            ("job_family", "job_families"),
            ("job_category", "job_categories"),
            ("position_level", "position_levels"),
            ("standard_position", "standard_positions"),
        ):
            values = {value for person in people if (value := normalize_roster_text(getattr(person, field, None)))}
            options[key] = [{"value": value, "label": value} for value in sorted(values)]
        for field in ("hire_date", "departure_date"):
            dates = [value for person in people if (value := normalize_roster_date(getattr(person, field, None))) is not None]
            options[f"{field}_range"] = {
                "min": min(dates).isoformat() if dates else None,
                "max": max(dates).isoformat() if dates else None,
            }
        return options

    async def preview_people(self, cycle: PerformanceCycle, settings: dict[str, Any], *, group_index: int | None = None, project_id: int | None = None, exclude_occupied: bool = True) -> tuple[list[Any], list[Any], list[Any]]:
        _, people = await self._cycle_snapshot_people(cycle)
        task_people, report_only = self._classify_people(people, settings, cycle, group_index=group_index)
        if exclude_occupied:
            occupied = await self.occupied_employee_nos(cycle.cycle_ref, [person.employee_no for person in [*task_people, *report_only]], project_id=project_id)
            task_people = [person for person in task_people if person.employee_no not in occupied]
            report_only = [person for person in report_only if person.employee_no not in occupied]
        matched = sorted([*task_people, *report_only], key=lambda person: (person.display_name, person.employee_no))
        return matched, task_people, report_only

    async def occupied_employee_nos(self, cycle_ref, employee_nos, *, project_id=None):
        if not employee_nos:
            return set()
        statement = (
            select(PerformanceProjectMember.employee_no)
            .join(PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceProjectMember.snapshot_id)
            .join(PerformanceProject, PerformanceProject.id == PerformanceProjectMemberSnapshot.project_id)
            .where(
                PerformanceProject.cycle_ref == cycle_ref,
                PerformanceProject.status != PROJECT_STATUS_DRAFT,
                PerformanceProjectMember.employee_no.in_(employee_nos),
            )
        )
        if project_id is not None:
            statement = statement.where(PerformanceProject.id != project_id)
        occupied = set((await self.db.execute(statement)).scalars().all())
        draft_statement = select(PerformanceProject).where(
            PerformanceProject.cycle_ref == cycle_ref,
            PerformanceProject.status.in_([PROJECT_STATUS_DRAFT, PROJECT_STATUS_STARTING]),
        )
        if project_id is not None:
            draft_statement = draft_statement.where(PerformanceProject.id != project_id)
        drafts = list((await self.db.execute(draft_statement)).scalars().all())
        if drafts:
            cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref))
            if cycle is None:
                raise ProjectValidationError("绩效周期不存在")
            _, people = await self._cycle_snapshot_people(cycle)
            candidates = set(employee_nos)
            for draft in drafts:
                task_people, report_only = self._classify_people(people, draft.settings or {}, cycle)
                occupied.update(person.employee_no for person in [*task_people, *report_only] if person.employee_no in candidates)
        return occupied

    async def evaluator_conflicts(self, cycle, settings, *, project_id=None):
        settings = {**settings,
                    "evaluator_rules": self._validate_rules(settings.get("evaluator_rules")),
                    "scope_rules": self._validate_scope_rules(settings.get("scope_rules"))}
        matched, _tasks, report_only = await self.preview_people(cycle, settings, project_id=project_id, exclude_occupied=False)
        occupied = await self.occupied_employee_nos(cycle.cycle_ref, [person.employee_no for person in matched], project_id=project_id)
        people = {person.employee_no: person for person in matched if person.employee_no in occupied}
        conflicts = sorted(people.values(), key=lambda person: (person.display_name, person.employee_no))
        return conflicts, {person.employee_no for person in report_only if person.employee_no in occupied}

    async def _validate_draft_conflicts(self, cycle_ref, settings, *, project_id=None):
        cycle = await self.db.scalar(select(PerformanceCycle).where(
            PerformanceCycle.cycle_ref == cycle_ref,
        ).with_for_update().execution_options(populate_existing=True))
        if cycle is None:
            raise ProjectValidationError("绩效周期不存在")
        conflicts, _reports = await self.evaluator_conflicts(cycle, settings, project_id=project_id)
        if conflicts:
            raise ProjectValidationError(f"有 {len(conflicts)} 名被评估人已参加本周期其他项目，请先排除重复人员后保存")

    @classmethod
    def adjust_evaluator_rules(cls, rules, *, include=(), exclude=()):
        result = deepcopy(cls._validate_rules(rules))
        included = list(dict.fromkeys(include))
        excluded = list(dict.fromkeys(exclude))
        if included:
            result["groups"].append({"conditions": [{"field": "employee", "operator": "include", "values": included}]})
        if excluded:
            for group in result["groups"]:
                condition = next((item for item in group["conditions"] if item["field"] == "employee" and item["operator"] == "exclude"), None)
                if condition is None:
                    group["conditions"].append({"field": "employee", "operator": "exclude", "values": list(excluded)})
                else:
                    condition["values"] = list(dict.fromkeys([*condition["values"], *excluded]))
        return result

    @staticmethod
    def validate_audience_change(project, payload):
        if project.status == PROJECT_STATUS_DRAFT:
            return
        settings = project.settings or {}
        defaults = {"evaluator_rules": {"groups": []}, "scope_rules": {"groups": []}, "scope_limited": False, "scope_employee_nos": []}
        if any(key in payload and payload[key] != settings.get(key, default) for key, default in defaults.items()):
            raise CalibrationConflict("PROJECT_AUDIENCE_LOCKED", "项目已启动，被评估人范围只能通过前台项目管理调整")

    async def project_audience(self, project, *, group_index=None):
        from types import SimpleNamespace

        snapshot = await self.db.scalar(select(PerformanceProjectMemberSnapshot).where(
            PerformanceProjectMemberSnapshot.project_id == project.id,
        ).order_by(PerformanceProjectMemberSnapshot.id.desc()).limit(1))
        if snapshot is None:
            raise ProjectValidationError("项目成员快照不存在")
        members = list((await self.db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == snapshot.id,
        ))).scalars().all())
        source_people = list((await self.db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
        ))).scalars().all())
        source_by_no = {person.employee_no: person for person in source_people}
        member_nos = {member.employee_no for member in members}
        task_nos = set((snapshot.source_filter or {}).get("task_generation_employee_nos") or [])
        task_nos.update((await self.db.execute(select(PerformanceNodeTask.target_employee_no).where(
            PerformanceNodeTask.project_id == project.id,
            PerformanceNodeTask.member_snapshot_id == snapshot.id,
            PerformanceNodeTask.revoked_at.is_(None),
        ))).scalars().all())
        if task_nos - member_nos:
            raise ProjectValidationError("项目任务成员范围与成员快照不一致，请先核对历史成员")
        if "task_generation_employee_nos" not in (snapshot.source_filter or {}) and len(task_nos) != int(project.evaluated_count):
            raise ProjectValidationError("历史任务成员分类无法确认，请先核对历史成员")
        people = []
        fields = ["employee_no", "display_name", "bu", *ORGANIZATION_FIELDS, "organization_ref", "direct_supervisor_employee_no", "project_manager_employee_no", "hrbp_employee_no", "employee_type", "employment_status", "job_family", "job_category", "standard_position", "position_level", "hire_date"]
        for member in members:
            source = source_by_no.get(member.employee_no)
            values = {field: getattr(member, field, None) for field in fields}
            values.update({"departure_date": getattr(source, "departure_date", None),
                           "direct_supervisor_source_value": getattr(source, "direct_supervisor_source_value", None),
                           "live_employment_status": getattr(source, "live_employment_status", None)})
            people.append(SimpleNamespace(**values))
        if group_index is not None:
            groups = ((project.settings or {}).get("evaluator_rules") or {}).get("groups") or []
            selected_group = groups[group_index:group_index + 1]
            people_map = {person.employee_no: person for person in source_people}
            people_map.update({person.employee_no: person for person in people})
            people = [person for person in people if any(all(_matches_start_project_condition(self._person_values(person, people_map), condition) for condition in group.get("conditions", [])) for group in selected_group)]
        people.sort(key=lambda person: (person.display_name, person.employee_no))
        return people, [person for person in people if person.employee_no in task_nos], [person for person in people if person.employee_no not in task_nos]

    async def evaluator_count(self, cycle: PerformanceCycle, rules: dict[str, Any]) -> int:
        matched, _task_people, _report_only = await self.preview_people(
            cycle,
            {"evaluator_rules": rules, "scope_rules": {"groups": []}},
            exclude_occupied=False,
        )
        return len(matched)

    async def list_projects(
        self,
        cycle_ref: str,
        keyword: str | None = None,
        *,
        project_refs: set[str] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[PerformanceProject], int]:
        statement = select(PerformanceProject).where(PerformanceProject.cycle_ref == cycle_ref)
        count_statement = select(func.count(PerformanceProject.id)).where(PerformanceProject.cycle_ref == cycle_ref)
        if project_refs is not None:
            if not project_refs:
                return [], 0
            statement = statement.where(PerformanceProject.project_ref.in_(project_refs))
            count_statement = count_statement.where(PerformanceProject.project_ref.in_(project_refs))
        if keyword and keyword.strip():
            pattern = f"%{keyword.strip()}%"
            statement = statement.where(PerformanceProject.name.ilike(pattern))
            count_statement = count_statement.where(PerformanceProject.name.ilike(pattern))
        total = int((await self.db.execute(count_statement)).scalar_one() or 0)
        projects = list((await self.db.execute(
            statement.order_by(PerformanceProject.created_at.asc()).offset((page - 1) * page_size).limit(page_size)
        )).scalars())
        return projects, total

    @staticmethod
    def serialize(project: PerformanceProject) -> dict[str, Any]:
        settings = project.settings or {}
        return {
            "id": project.id,
            "project_ref": project.project_ref,
            "cycle_ref": project.cycle_ref,
            "name": project.name,
            "description": project.description,
            **admin_fields(project),
            "data_managers": (project.settings or {}).get("data_managers", ["HRBP"]),
            "scope_limited": (project.settings or {}).get("scope_limited", False),
            "scope_employee_nos": (project.settings or {}).get("scope_employee_nos", []),
            "scope_rules": (project.settings or {}).get("scope_rules", {"groups": []}),
            "status": project.status,
            "evaluated_count": project.evaluated_count,
            "configuration_completed": bool(settings.get("configuration_completed", False)),
            "template_id": settings.get("template_id"),
            "start_at": settings.get("start_at"),
            "end_at": settings.get("end_at"),
            "evaluator_rules": settings.get("evaluator_rules", {"groups": []}),
            "flow_settings": canonical_flow(settings.get("flow_settings", DEFAULT_FLOW_SETTINGS), project.id),
            "calibration_base_digest": calibration_digest(settings.get("flow_settings", DEFAULT_FLOW_SETTINGS), project.id),
            "editing_policy": editing_policy(project, canonical_flow(settings.get("flow_settings", DEFAULT_FLOW_SETTINGS), project.id)),
            "calibration_change_result": getattr(project, "calibration_change_result", None),
        }

    @classmethod
    def _validate_scope_rules(cls, rules: Any) -> dict[str, list[dict[str, Any]]]:
        if rules is None:
            return {"groups": []}
        if not isinstance(rules, dict) or not isinstance(rules.get("groups"), list):
            raise ProjectValidationError("限定考核范围格式不正确")
        groups = []
        for group in rules["groups"]:
            conditions = group.get("conditions") if isinstance(group, dict) else None
            if not isinstance(conditions, list) or len(conditions) != 1:
                raise ProjectValidationError("限定考核范围每个条件组只能包含一条条件")
            condition = conditions[0]
            if not isinstance(condition, dict) or condition.get("field") not in {"department", "employee"} or condition.get("operator") not in {"include", "exclude"}:
                raise ProjectValidationError("限定考核范围条件不合法")
            values = [str(value).strip() for value in condition.get("values", []) if str(value).strip()]
            if not values:
                raise ProjectValidationError("限定考核范围条件不能为空")
            groups.append({"conditions": [{"field": condition["field"], "operator": condition["operator"], "values": list(dict.fromkeys(values))}]})
        return {"groups": groups}

    @classmethod
    def _validate_rules(cls, rules: Any) -> dict[str, list[dict[str, Any]]]:
        if rules is None:
            return {"groups": []}
        if not isinstance(rules, dict) or not isinstance(rules.get("groups"), list):
            raise ProjectValidationError("被评估人筛选规则格式不正确")
        allowed_fields = {"department", "employee_type", "employee", "hire_date", "employment_status", "departure_date", "job_family", "job_category", "position_level", "standard_position", "directLeader", "superior"}
        allowed_operators = {"include", "exclude", "before", "not_before", "after", "not_after"}
        groups = []
        for group in rules["groups"]:
            conditions = group.get("conditions") if isinstance(group, dict) else None
            if not isinstance(conditions, list) or not conditions:
                raise ProjectValidationError("每个被评估人范围至少需要一个筛选条件")
            normalized_conditions = []
            for condition in conditions:
                if (not isinstance(condition, dict) or not isinstance(condition.get("field"), str)
                        or not isinstance(condition.get("operator"), str)
                        or condition["field"] not in allowed_fields or condition["operator"] not in allowed_operators):
                    raise ProjectValidationError("被评估人筛选条件不合法")
                if condition.get("field") in {"hire_date", "departure_date"}:
                    values = condition.get("values")
                    comparison = condition["operator"] in {"before", "not_before", "after", "not_after"}
                    if (not isinstance(values, list) or len(values) != (1 if comparison else 2)
                            or (condition["field"] == "departure_date" and not comparison)
                            or any(not isinstance(value, str) or _parse_hire_date(value) is None for value in values)
                            or (not comparison and values[0] > values[1])):
                        raise ProjectValidationError("入职日期条件不合法" if condition["field"] == "hire_date" else "离职日期条件不合法")
                else:
                    if condition["operator"] not in {"include", "exclude"}:
                        raise ProjectValidationError("被评估人筛选条件不合法")
                    raw_values = condition.get("values")
                    if not isinstance(raw_values, list) or any(not isinstance(value, str) for value in raw_values):
                        raise ProjectValidationError("被评估人筛选条件不合法")
                    values = list(dict.fromkeys(value.strip() for value in raw_values if value.strip()))
                    if not values:
                        raise ProjectValidationError("被评估人筛选条件不能为空")
                normalized_conditions.append({"field": condition["field"], "operator": condition["operator"], "values": values})
            groups.append({"conditions": normalized_conditions})
        return {"groups": groups}

    @staticmethod
    def _validate_distribution(distribution: Any) -> dict[str, Any]:
        if distribution is None:
            return {"mode": "UNIFIED", "rules": [], "scope_configured": False}
        if not isinstance(distribution, dict) or set(distribution) - {"mode", "rules", "scope_configured"}:
            raise ProjectValidationError("绩效结果分布设置格式不正确")
        mode = distribution.get("mode", "UNIFIED")
        rules = distribution.get("rules", [])
        scope_configured = distribution.get("scope_configured", False)
        if mode not in DISTRIBUTION_MODES or not isinstance(rules, list) or not isinstance(scope_configured, bool):
            raise ProjectValidationError("绩效结果分布设置不合法")
        if len(rules) > MAX_PROJECT_FLOW_NODES:
            raise ProjectValidationError("分布规则不能超过 100 个")
        normalized_rules = []
        assessment_ids = set()
        for rule in rules:
            if not isinstance(rule, dict) or set(rule) - {"assessment_item_id", "min_people_operator", "min_people_count", "conditions", "rounding_method", "execution_scope"}:
                raise ProjectValidationError("分布规则格式不正确")
            assessment_item_id = rule.get("assessment_item_id")
            min_people_operator = rule.get("min_people_operator", "GTE")
            minimum = rule.get("min_people_count")
            conditions = rule.get("conditions")
            rounding = rule.get("rounding_method")
            execution_scope = rule.get("execution_scope")
            if (not isinstance(assessment_item_id, str) or not assessment_item_id.strip() or len(assessment_item_id.strip()) > 128
                    or assessment_item_id.strip() in assessment_ids):
                raise ProjectValidationError("同一评估项只能配置一套分布规则")
            if min_people_operator not in DISTRIBUTION_OPERATORS:
                raise ProjectValidationError("分布规则适用人数比较符不合法")
            if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum < 0 or minimum > 100000:
                raise ProjectValidationError("分布规则适用人数不合法")
            if not isinstance(conditions, list) or not conditions or len(conditions) > MAX_PROJECT_FLOW_NODES:
                raise ProjectValidationError("请至少配置一条分布条件")
            if rounding not in DISTRIBUTION_ROUNDING_METHODS:
                raise ProjectValidationError("分布规则取整方式不合法")
            normalized_conditions = []
            for condition in conditions:
                if not isinstance(condition, dict) or set(condition) != {"control_mode", "grade_codes", "operator", "value", "unit"}:
                    raise ProjectValidationError("分布条件格式不正确")
                control_mode = condition.get("control_mode")
                grade_codes = condition.get("grade_codes")
                operator = condition.get("operator")
                value = condition.get("value")
                unit = condition.get("unit")
                if control_mode not in DISTRIBUTION_CONTROL_MODES or operator not in DISTRIBUTION_OPERATORS or unit not in DISTRIBUTION_UNITS:
                    raise ProjectValidationError("分布条件不合法")
                if not isinstance(grade_codes, list) or not grade_codes or any(not isinstance(code, str) or not code.strip() or len(code.strip()) > 128 for code in grade_codes):
                    raise ProjectValidationError("分布条件等级不能为空")
                if not isinstance(value, int) or isinstance(value, bool) or value <= 0 or (unit == "PERCENT" and value > 100) or (unit == "PEOPLE" and value > 100000):
                    raise ProjectValidationError("分布条件数值不合法")
                normalized_conditions.append({
                    "control_mode": control_mode,
                    "grade_codes": list(dict.fromkeys(code.strip() for code in grade_codes)),
                    "operator": operator,
                    "value": value,
                    "unit": unit,
                })
            assessment_ids.add(assessment_item_id.strip())
            normalized_rule = {
                "assessment_item_id": assessment_item_id.strip(),
                "min_people_operator": min_people_operator,
                "min_people_count": minimum,
                "conditions": normalized_conditions,
                "rounding_method": rounding,
            }
            if execution_scope is not None:
                if not isinstance(execution_scope, dict) or set(execution_scope) != {"calibration_scope", "department", "other_dimension", "rules"}:
                    raise ProjectValidationError("分布执行范围格式不正确")
                if any(not isinstance(execution_scope.get(key), bool) for key in ("calibration_scope", "department", "other_dimension")) or not isinstance(execution_scope["rules"], list):
                    raise ProjectValidationError("分布执行范围不合法")
                if not any(execution_scope[key] for key in ("calibration_scope", "department", "other_dimension")):
                    raise ProjectValidationError("至少选择一种分布执行范围")
                normalized_scope_rules = []
                for scope_rule in execution_scope["rules"]:
                    if not isinstance(scope_rule, dict) or set(scope_rule) != {"type", "values"} or scope_rule["type"] not in {"DEPARTMENT", "DEPARTMENT_LEVEL", "POSITION_LEVEL"}:
                        raise ProjectValidationError("分布执行范围规则不合法")
                    values = scope_rule["values"]
                    if not isinstance(values, list) or not values or any(not isinstance(value, str) or not value.strip() or len(value.strip()) > 128 for value in values):
                        raise ProjectValidationError("分布执行范围条件值不能为空")
                    normalized_scope_rules.append({"type": scope_rule["type"], "values": list(dict.fromkeys(value.strip() for value in values))})
                if execution_scope["department"] and not all(any(item["type"] == scope_type for item in normalized_scope_rules) for scope_type in ("DEPARTMENT", "DEPARTMENT_LEVEL")):
                    raise ProjectValidationError("请完善指定部门内执行分布规则")
                if execution_scope["other_dimension"] and not any(item["type"] == "POSITION_LEVEL" for item in normalized_scope_rules):
                    raise ProjectValidationError("请完善指定其他维度内执行分布规则")
                normalized_rule["execution_scope"] = {
                    "calibration_scope": execution_scope["calibration_scope"],
                    "department": execution_scope["department"],
                    "other_dimension": execution_scope["other_dimension"],
                    "rules": normalized_scope_rules,
                }
            normalized_rules.append(normalized_rule)
        return {"mode": mode, "rules": normalized_rules, "scope_configured": scope_configured}

    @staticmethod
    def _validate_calibration_groups(groups: Any, *, allowed_fields: set[str]) -> list[dict[str, Any]]:
        if not isinstance(groups, list) or not groups:
            raise ProjectValidationError("校准规则条件组不能为空")
        normalized = []
        for group in groups:
            if (not isinstance(group, dict) or set(group) != {"conditions"}
                    or not isinstance(group["conditions"], list) or not group["conditions"]):
                raise ProjectValidationError("校准规则条件组不合法")
            conditions = []
            for condition in group["conditions"]:
                if not isinstance(condition, dict) or set(condition) != {"field", "operator", "values"}:
                    raise ProjectValidationError("校准规则条件不合法")
                field = condition.get("field")
                operator = condition.get("operator")
                values = condition.get("values")
                if field not in allowed_fields or not isinstance(values, list) or not values:
                    raise ProjectValidationError("校准规则条件不合法")
                if field == "hire_date":
                    if operator not in {"before", "not_before", "after", "not_after"} or len(values) != 1 or not isinstance(values[0], str) or _parse_hire_date(values[0]) is None:
                        raise ProjectValidationError("入职日期条件不合法")
                    normalized_values = values
                else:
                    if operator not in {"INCLUDE", "EXCLUDE"} or any(not isinstance(value, str) or not value.strip() or len(value.strip()) > 128 for value in values):
                        raise ProjectValidationError("校准规则条件值不合法")
                    normalized_values = [value.strip() for value in values]
                if field == "calibrator_relation" and any(value not in {"ALL_SUBORDINATES", "DIRECT_SUBORDINATES", "INDIRECT_SUBORDINATES"} for value in normalized_values):
                    raise ProjectValidationError("与校准人关系选项不合法")
                conditions.append({"field": field, "operator": operator, "values": normalized_values})
            normalized.append({"conditions": conditions})
        return normalized

    @classmethod
    def _validate_flow_settings(cls, flow_settings: Any, existing_flow_settings: dict[str, Any] | None = None) -> dict[str, Any]:
        if flow_settings is None:
            return {"node_settings": {}}
        if not isinstance(flow_settings, dict) or not isinstance(flow_settings.get("node_settings"), dict):
            raise ProjectValidationError("流程设置格式不正确")
        node_settings = flow_settings["node_settings"]
        if len(node_settings) > MAX_PROJECT_FLOW_NODES:
            raise ProjectValidationError(f"流程环节配置不能超过 {MAX_PROJECT_FLOW_NODES} 个")
        normalized_nodes: dict[str, dict[str, Any]] = {}
        for node_id, raw in node_settings.items():
            if not isinstance(node_id, str) or not node_id.strip() or len(node_id) > 96 or not isinstance(raw, dict):
                raise ProjectValidationError("流程环节配置格式不正确")
            normalized: dict[str, Any] = {}
            invite = raw.get("invite")
            if invite is not None:
                if not isinstance(invite, dict):
                    raise ProjectValidationError("360°邀请设置格式不正确")
                previous_invite = (((existing_flow_settings or {}).get("node_settings") or {}).get(node_id) or {}).get("invite") or {}
                invite = {**previous_invite, **invite}
                default_invite = str(invite.get("default_invite") or "DIRECT_SUBORDINATES")
                if default_invite not in {"DIRECT_SUBORDINATES", "NONE"}:
                    raise ProjectValidationError("默认邀请方式不合法")
                minimum = invite.get("minimum_invited_count", 0)
                if not isinstance(minimum, int) or isinstance(minimum, bool) or minimum < 0 or minimum > 100:
                    raise ProjectValidationError("最少邀请人数不合法")
                maximum = invite.get("maximum_invited_count")
                if maximum is not None and (not isinstance(maximum, int) or isinstance(maximum, bool) or maximum > 100 or maximum <= minimum):
                    raise ProjectValidationError("需大于最少邀请人数")
                maximum_mode = invite.get("maximum_invite_mode", "SUGGESTED")
                if maximum_mode not in {"SUGGESTED", "LIMIT"}:
                    raise ProjectValidationError("最多邀请人数提示方式不合法")
                second_enabled = invite.get("second_prompt_enabled", False)
                if not isinstance(second_enabled, bool):
                    raise ProjectValidationError("二次触发提示设置不合法")
                second_count = invite.get("second_prompt_count")
                if second_enabled and (maximum is None or not isinstance(second_count, int) or isinstance(second_count, bool) or second_count > 100 or second_count <= maximum):
                    raise ProjectValidationError("需大于最多邀请人数")
                if not second_enabled and second_count is not None:
                    raise ProjectValidationError("二次触发提示人数不合法")
                second_mode = invite.get("second_prompt_mode", "SUGGESTED")
                if second_mode not in {"SUGGESTED", "LIMIT"}:
                    raise ProjectValidationError("二次触发提示方式不合法")
                recommended = invite.get("recommended_invite", [])
                if not isinstance(recommended, list) or not all(isinstance(item, str) and item.strip() for item in recommended):
                    raise ProjectValidationError("推荐邀请设置格式不正确")
                voluntary = invite.get("allow_voluntary_evaluation", False)
                voluntary_okr = invite.get("allow_voluntary_okr_access", False)
                scope = {}
                for key in ("limit_employee_types_enabled", "default_invite_participants_only"):
                    if key in invite:
                        if not isinstance(invite[key], bool):
                            raise ProjectValidationError("默认邀请范围设置格式不正确")
                        scope[key] = invite[key]
                if "limit_employee_types" in invite:
                    types = invite["limit_employee_types"]
                    if not isinstance(types, list) or len(types) > 100 or any(
                        not isinstance(value, str) or not value.strip() or len(value) > 64 for value in types
                    ):
                        raise ProjectValidationError("默认邀请人员类型格式不正确")
                    scope["limit_employee_types"] = list(dict.fromkeys(value.strip() for value in types))
                if scope.get("limit_employee_types_enabled") and not scope.get("limit_employee_types"):
                    raise ProjectValidationError("请至少选择一种人员类型")
                if "imported_default_invites" in invite:
                    from app.performance.reviewer_360_import import normalize_default_invite_rows

                    try:
                        scope["imported_default_invites"] = normalize_default_invite_rows(invite["imported_default_invites"])
                    except ValueError as exc:
                        raise ProjectValidationError(str(exc)) from exc
                if not isinstance(voluntary, bool) or not isinstance(voluntary_okr, bool):
                    raise ProjectValidationError("自愿评估设置格式不正确")
                normalized["invite"] = {
                    "default_invite": default_invite,
                    "minimum_invited_count": minimum,
                    **({
                        "maximum_invited_count": maximum,
                        "maximum_invite_mode": maximum_mode,
                        "second_prompt_enabled": second_enabled,
                        "second_prompt_count": second_count,
                        "second_prompt_mode": second_mode,
                    } if any(key in invite for key in ("maximum_invited_count", "maximum_invite_mode", "second_prompt_enabled", "second_prompt_count", "second_prompt_mode")) else {}),
                    "exclude_default_invite_from_limit": bool(invite.get("exclude_default_invite_from_limit", False)),
                    "recommended_invite": list(dict.fromkeys(recommended)),
                    "allow_voluntary_evaluation": voluntary,
                    "allow_voluntary_okr_access": voluntary_okr,
                    **scope,
                }
            calibration = raw.get("calibration")
            if calibration is not None:
                if not isinstance(calibration, dict) or set(calibration) - {"phases", "force_distribution_enabled", "distribution"} or not isinstance(calibration.get("phases", []), list):
                    raise ProjectValidationError("校准设置格式不正确")
                if len(calibration.get("phases", [])) > MAX_PROJECT_FLOW_NODES:
                    raise ProjectValidationError("校准阶段不能超过 100 个")
                phases = []
                phase_ids = set()
                rule_ids = set()
                for index, phase in enumerate(calibration.get("phases", [])):
                    if not isinstance(phase, dict) or set(phase) - {"phase_id", "rules"} or not isinstance(phase.get("rules", []), list):
                        raise ProjectValidationError("校准阶段设置格式不正确")
                    phase_id = phase.get("phase_id", f"phase-{index + 1}")
                    if not isinstance(phase_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", phase_id) or phase_id in {"constructor", "prototype"} or phase_id in phase_ids:
                        raise ProjectValidationError("校准阶段标识不合法或重复")
                    phase_ids.add(phase_id)
                    rules = []
                    for rule in phase.get("rules", []):
                        if (not isinstance(rule, dict) or not rule
                                or set(rule) - {"rule_id", "subject_type", "operator", "scope", "allow_authorize", "subject_source", "subject_groups", "scope_groups", "description", "distribution_rules"}):
                            raise ProjectValidationError("校准规则设置格式不正确")
                        subject_type = rule.get("subject_type", "PERSON")
                        operator = rule.get("operator", "INCLUDE")
                        scope = rule.get("scope", "PROJECT_ALL")
                        if subject_type != "PERSON" or operator not in {"INCLUDE", "EXCLUDE"} or scope not in {"PROJECT_ALL", "RULE"}:
                            raise ProjectValidationError("校准规则设置不合法")
                        normalized_rule = {
                            "rule_id": rule.get("rule_id"),
                            "subject_type": subject_type,
                            "operator": operator,
                            "scope": scope,
                            "allow_authorize": bool(rule.get("allow_authorize", False)),
                        }
                        if "rule_id" in rule:
                            rule_id = rule["rule_id"]
                            if not isinstance(rule_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", rule_id) or rule_id in rule_ids:
                                raise ProjectValidationError("校准规则标识不合法或重复")
                            rule_ids.add(rule_id)
                            normalized_rule["rule_id"] = rule_id
                        else:
                            normalized_rule.pop("rule_id", None)
                        if "subject_source" in rule:
                            if rule["subject_source"] != "RULE":
                                raise ProjectValidationError("校准人来源不合法")
                            normalized_rule["subject_source"] = "RULE"
                        if "subject_groups" in rule:
                            normalized_rule["subject_groups"] = cls._validate_calibration_groups(rule["subject_groups"], allowed_fields={"employee"})
                        if "scope_groups" in rule:
                            normalized_rule["scope_groups"] = cls._validate_calibration_groups(rule["scope_groups"], allowed_fields={"department", "employee", "hire_date", "calibrator_relation"})
                        if scope == "RULE" and "scope_groups" not in normalized_rule:
                            raise ProjectValidationError("规则校准范围不能为空")
                        if "description" in rule:
                            description = rule["description"]
                            if not isinstance(description, str) or len(description.strip()) > 500:
                                raise ProjectValidationError("校准规则说明不合法")
                            normalized_rule["description"] = description.strip()
                        if "distribution_rules" in rule:
                            distribution = cls._validate_distribution({"mode": "UNIFIED", "rules": rule["distribution_rules"], "scope_configured": True})
                            normalized_rule["distribution_rules"] = distribution["rules"]
                        rules.append(normalized_rule)
                    phases.append({"rules": rules, **({"phase_id": phase_id} if "phase_id" in phase else {})})
                normalized["calibration"] = {
                    "force_distribution_enabled": bool(calibration.get("force_distribution_enabled", False)),
                    **({"distribution": cls._validate_distribution(calibration.get("distribution"))} if "distribution" in calibration else {}),
                    "phases": phases,
                }
            result_view = raw.get("result_view")
            if result_view is not None:
                if not isinstance(result_view, dict):
                    raise ProjectValidationError("结果开通方式不合法")
                automatic = result_view.get("automatic_enabled", False)
                manual = result_view.get("manual_enabled", False)
                rule = result_view.get("automatic_rule", "PREVIOUS_AND_START")
                if not isinstance(automatic, bool) or not isinstance(manual, bool) or rule not in {"PREVIOUS_AND_START", "PREVIOUS_IMMEDIATE"}:
                    raise ProjectValidationError("结果开通方式不合法")
                normalized["result_view"] = {"automatic_enabled": automatic, "manual_enabled": manual, "automatic_rule": rule}
            reconsideration = raw.get("result_reconsideration")
            if reconsideration is not None:
                if not isinstance(reconsideration, dict):
                    raise ProjectValidationError("结果复议设置格式不正确")
                raw_handlers = reconsideration.get("handler_employee_nos")
                if raw_handlers is None and "handler" in reconsideration:
                    legacy_handler = reconsideration.get("handler")
                    raw_handlers = [] if legacy_handler is None else [legacy_handler]
                if raw_handlers is None:
                    raw_handlers = []
                if not isinstance(raw_handlers, list) or len(raw_handlers) > 100:
                    raise ProjectValidationError("结果复议处理人设置不合法")
                handlers = []
                for employee_no in raw_handlers:
                    if not isinstance(employee_no, str) or not employee_no.strip() or len(employee_no.strip()) > 128:
                        raise ProjectValidationError("结果复议处理人不合法")
                    if employee_no.strip() not in handlers:
                        handlers.append(employee_no.strip())
                normalized["result_reconsideration"] = {"handler_employee_nos": handlers}
            normalized_nodes[node_id] = normalized
        node_times = flow_settings.get("node_times", {})
        if not isinstance(node_times, dict):
            raise ProjectValidationError("节点时间设置格式不正确")
        if len(node_times) > MAX_PROJECT_FLOW_NODES:
            raise ProjectValidationError(f"节点时间设置不能超过 {MAX_PROJECT_FLOW_NODES} 个")
        normalized_times: dict[str, dict[str, Any]] = {}
        for node_id, raw in node_times.items():
            if not isinstance(node_id, str) or not node_id.strip() or len(node_id) > 96 or not isinstance(raw, dict):
                raise ProjectValidationError("节点时间设置格式不正确")
            raw = deepcopy(raw)
            values: dict[str, str] = {}
            for field in ("start_at", "end_at", "appeal_deadline"):
                if field != "appeal_deadline" and "phase_times" in raw:
                    continue
                value = raw.get(field)
                if value is not None:
                    if not isinstance(value, str) or len(value) > 64:
                        raise ProjectValidationError("节点时间格式不正确")
                    _parse_time(value)
                    values[field] = value
            start_at = _parse_time(values.get("start_at"))
            end_at = _parse_time(values.get("end_at") or values.get("appeal_deadline"))
            previous = ((existing_flow_settings or {}).get("node_times") or {}).get(node_id) or {}
            changed = any(_parse_time(values.get(field)) != _parse_time(previous.get(field)) for field in ("start_at", "end_at", "appeal_deadline"))
            if changed and start_at and end_at and end_at <= start_at:
                raise ProjectValidationError("流程节点截止时间必须晚于开始时间")
            normalized_times[node_id] = values
            if "phase_times" in raw and not normalized_nodes.get(node_id, {}).get("calibration"):
                # 历史数据可能残留无校准配置的 phase_times（前端旧版同步不清理孤儿 key），
                # 直接丢弃收敛，避免项目保存被永久 422 卡死
                raw.pop("phase_times", None)
        previous_times = (existing_flow_settings or {}).get("node_times") or {}
        previous_nodes = (existing_flow_settings or {}).get("node_settings") or {}
        for node_id, setting in normalized_nodes.items():
            phases = (setting.get("calibration") or {}).get("phases") or []
            if not phases:
                # 无校准配置的节点不参与阶段时间合并；其 previous 若残留孤儿 phase_times 一并忽略
                continue
            raw = node_times.get(node_id) or {}
            previous = previous_times.get(node_id) or {}
            if "phase_times" not in raw and "phase_times" not in previous:
                continue
            previous_phases = ((previous_nodes.get(node_id) or {}).get("calibration") or {}).get("phases") or []
            if any("phase_id" in phase for phase in previous_phases) and any("phase_id" not in phase for phase in phases):
                raise ProjectValidationError("请刷新项目后再修改校准阶段，避免阶段时间错配")
            ids = [phase.get("phase_id", f"phase-{index + 1}") for index, phase in enumerate(phases)]
            phase_times = raw.get("phase_times", previous.get("phase_times", {}))
            if not phases or not isinstance(phase_times, dict) or len(phase_times) > MAX_PROJECT_FLOW_NODES:
                raise ProjectValidationError("校准阶段时间设置格式不正确")
            if "phase_times" in raw and set(phase_times) - set(ids):
                raise ProjectValidationError("校准阶段时间与阶段配置不一致")
            ranges = {}
            for index, phase_id in enumerate(ids):
                value = phase_times.get(phase_id, {})
                if not isinstance(value, dict) or set(value) - {"start_at", "end_at"}:
                    raise ProjectValidationError("校准阶段时间设置格式不正确")
                timing = {}
                for field in ("start_at", "end_at"):
                    timestamp = value.get(field, "")
                    if not isinstance(timestamp, str) or len(timestamp) > 64:
                        raise ProjectValidationError("校准阶段时间格式不正确")
                    _parse_time(timestamp)
                    timing[field] = timestamp
                start, end = _parse_time(timing["start_at"]), _parse_time(timing["end_at"])
                old_timing = (previous.get("phase_times") or {}).get(phase_id) or {}
                changed = any(_parse_time(timing[field]) != _parse_time(old_timing.get(field)) for field in ("start_at", "end_at"))
                if changed and start and end and end <= start:
                    raise ProjectValidationError(f"校准第 {index + 1} 阶段截止时间必须晚于开始时间")
                ranges[phase_id] = timing
            values = normalized_times.setdefault(node_id, {})
            values["phase_times"] = ranges
            complete = all(timing["start_at"] and timing["end_at"] for timing in ranges.values())
            values["start_at"] = min((timing["start_at"] for timing in ranges.values()), key=_parse_time) if complete else ""
            values["end_at"] = max((timing["end_at"] for timing in ranges.values()), key=_parse_time) if complete else ""
        return {"node_settings": normalized_nodes, "node_times": normalized_times}

    @staticmethod
    def _validate_schedule(status, old_flow, flow, *, complete=False, nodes=(), now=None):
        now = now or datetime.now(UTC)
        old_times = (old_flow or {}).get("node_times") or {}
        times = flow.get("node_times") or {}
        old_settings = (old_flow or {}).get("node_settings") or {}
        settings = flow.get("node_settings") or {}
        types = {str(node.get("node_id")): node.get("node_type") for node in nodes}
        for node_id, setting in {**old_settings, **settings}.items():
            for kind in ("calibration", "result_view", "result_reconsideration"):
                if kind in setting:
                    types[node_id] = kind

        def validate_window(window, previous, *, processing=False, added=False, required=()):
            fields = ("start_at", "end_at", "appeal_deadline")
            current = {key: _parse_time(window.get(key)) for key in fields}
            prior = {key: _parse_time(previous.get(key)) for key in fields}
            changed = any(current[key] != prior[key] for key in fields)
            if (complete or added and status == PROJECT_STATUS_STARTED) and any(current[key] is None for key in required):
                raise ProjectValidationError("请配置全部流程节点及校准阶段的开始与截止时间")
            if not complete and not changed and not added:
                return False
            start = current["start_at"]
            for key in ("end_at", "appeal_deadline"):
                end = current[key]
                if start and end and end <= start:
                    raise ProjectValidationError("流程节点截止时间必须晚于开始时间")
                if end is None or not (complete or added or current[key] != prior[key]):
                    continue
                begun = prior["start_at"] is not None and prior["start_at"] <= now or processing and not added and prior["start_at"] is None
                if status == PROJECT_STATUS_DRAFT or status == PROJECT_STATUS_STARTED and (added or not begun):
                    if end < now:
                        raise ProjectValidationError("流程节点截止时间不得早于当前时间")
            if status == PROJECT_STATUS_STARTED and prior["start_at"] is not None and prior["start_at"] <= now and start != prior["start_at"]:
                raise ProjectValidationError("已开始环节或阶段的开始时间不可修改")
            return changed or added

        for node_id in old_times.keys() | times.keys() | types.keys():
            kind = types.get(node_id)
            if kind in {"project_start", "project_end"}:
                continue
            window, previous = times.get(node_id) or {}, old_times.get(node_id) or {}
            calibration = (settings.get(node_id) or {}).get("calibration")
            if kind == "calibration" or calibration is not None:
                phases = (calibration or {}).get("phases") or []
                if complete and (not phases or any(not phase.get("rules") for phase in phases)):
                    raise ProjectValidationError("请配置校准阶段与校准规则")
                old_phases = {phase.get("phase_id", f"phase-{index + 1}") for index, phase in enumerate(((old_settings.get(node_id) or {}).get("calibration") or {}).get("phases") or [])}
                ranges = []
                for index, phase in enumerate(phases):
                    phase_id = phase.get("phase_id", f"phase-{index + 1}")
                    timing = (window.get("phase_times") or {}).get(phase_id) or {}
                    prior = (previous.get("phase_times") or {}).get(phase_id) or {}
                    added = phase_id not in old_phases
                    changed = validate_window(timing, prior, added=added, required=("start_at", "end_at"))
                    start, end = _parse_time(timing.get("start_at")), _parse_time(timing.get("end_at"))
                    if start and end:
                        ranges.append((start, end, changed))
                for index, (start, end, changed) in enumerate(ranges):
                    if any((complete or changed or other_changed) and start < other_end and other_start < end for other_start, other_end, other_changed in ranges[index + 1:]):
                        raise ProjectValidationError("同一校准环节的阶段时间不得重叠")
                continue
            required = ("end_at",) if kind == "result_reconsideration" else ("start_at", "appeal_deadline") if kind == "result_view" else ("start_at", "end_at")
            validate_window(window, previous, processing=kind == "result_reconsideration", added=node_id in times and node_id not in old_times, required=required)

        views = [key for key, kind in types.items() if kind == "result_view"]
        appeals = [key for key, kind in types.items() if kind == "result_reconsideration"]
        for view_id in views:
            view, old_view = times.get(view_id) or {}, old_times.get(view_id) or {}
            start, appeal = _parse_time(view.get("start_at")), _parse_time(view.get("appeal_deadline"))
            for appeal_id in appeals:
                processing, old_processing = times.get(appeal_id) or {}, old_times.get(appeal_id) or {}
                end = _parse_time(processing.get("end_at"))
                changed = any(_parse_time(view.get(key)) != _parse_time(old_view.get(key)) for key in ("start_at", "appeal_deadline")) or end != _parse_time(old_processing.get("end_at"))
                if complete or changed:
                    if end and appeal and end <= appeal:
                        raise ProjectValidationError("处理复议截止时间必须晚于发起复议截止时间")
                    if end and start and end < start:
                        raise ProjectValidationError("处理复议截止时间不得早于结果查看开始时间")

    async def _validate_configuration(self, settings, status, old_flow, *, cycle_ref=None):
        template_id = settings.get("template_id")
        workflow = await self.db.get(PerformanceTemplateWorkflow, int(template_id)) if template_id else None
        nodes = list((workflow.nodes if workflow else []) or [])
        flow = settings["flow_settings"]
        self._validate_schedule(status, old_flow, flow, complete=True, nodes=nodes)
        self._validate_distribution_start_readiness(flow, nodes)
        self._validate_workflow_readiness(nodes, flow)
        try:
            nodes = [normalize_executor_identity(node) for node in nodes]
            await validate_executor_roles(self.db, nodes)
            if cycle_ref is not None:
                cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref))
                if cycle is None:
                    raise ProjectValidationError("绩效周期不存在")
                _, people = await self._cycle_snapshot_people(cycle)
                task_people, report_only = self._classify_people(people, settings, cycle)
                if not task_people and not report_only:
                    raise ProjectValidationError("项目没有可用的被评估人")
                if any(node_role_code(node) == ROLE_PROJECT_MANAGER for node in nodes):
                    managers = (await self.db.execute(select(PerformanceCycleProjectManager).where(PerformanceCycleProjectManager.cycle_ref == cycle_ref))).scalars().all()
                    configured = {row.target_employee_no for row in managers}
                    if any(person.employee_no not in configured for person in task_people):
                        raise ProjectValidationError("被评估人未导入直属项目上级")
                for node in nodes:
                    if node.get("node_type") == "calibration":
                        resolve_calibration(node, flow, {person.employee_no: person for person in people},
                                            [person.employee_no for person in task_people], require_complete=True)
                return {person.employee_no for person in [*task_people, *report_only]}
        except ValueError as exc:
            raise ProjectValidationError(str(exc)) from exc
        return set()

    @staticmethod
    def _queue_okr_reviewers(settings, employee_nos):
        from app.performance.okr_provider import queue_okr_people

        nodes = (settings.get('flow_settings') or {}).get('node_settings') or {}
        reviewers = {row.get('reviewer_employee_no') for node in nodes.values()
                     for row in (node.get('invite') or {}).get('imported_default_invites') or []}
        queue_okr_people(employee_nos | reviewers)

    async def _queue_avatar_refresh(self, employee_nos):
        if employee_nos:
            from app.people_avatar import queue_avatar_refresh

            await queue_avatar_refresh(self.db, employee_nos)

    @staticmethod
    def _validate_workflow_readiness(nodes, flow):
        if not nodes:
            raise ProjectValidationError("项目未配置流程节点")
        result_nodes = [node for node in nodes if node.get("node_type") == "result_view"]
        if len(result_nodes) != 1:
            raise ProjectValidationError("项目必须配置一个绩效结果查看环节")
        opening = ((flow.get("node_settings") or {}).get(str(result_nodes[0].get("node_id") or ""), {}).get("result_view") or {})
        if not opening.get("automatic_enabled") and not opening.get("manual_enabled"):
            raise ProjectValidationError("请至少选择一种方式")
        if sum(bool(node.get("include_final_result")) for node in nodes) != 1:
            raise ProjectValidationError("请且仅请选择一个环节作为最终结果")

    @classmethod
    def _validate_payload(cls, payload: dict[str, Any], existing_settings: dict[str, Any] | None = None) -> tuple[str, str | None, list[str], dict[str, Any]]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ProjectValidationError("项目名称不能为空")
        if len(name) > 128:
            raise ProjectValidationError("项目名称不能超过 128 个字符")
        description = payload.get("description")
        if description is not None:
            description = str(description).strip() or None
            if description and len(description) > 500:
                raise ProjectValidationError("项目描述不能超过 500 个字符")
        normalized = administrator_strings(payload.get("administrators") or [], legacy=True)
        settings = dict(existing_settings or {})
        if payload.get("data_managers") is not None:
            managers = payload["data_managers"]
            if not managers or any(manager not in {"PROJECT_ADMIN", "HRBP"} for manager in managers):
                raise ProjectValidationError("请选择谁可管理人员绩效数据")
            settings["data_managers"] = list(dict.fromkeys(managers))
        settings.setdefault("data_managers", ["HRBP"])
        if payload.get("scope_limited") is not None:
            settings["scope_limited"] = bool(payload["scope_limited"])
        settings.setdefault("scope_limited", False)
        if payload.get("scope_employee_nos") is not None:
            settings["scope_employee_nos"] = list(dict.fromkeys(str(value).strip() for value in payload["scope_employee_nos"] if str(value).strip()))
        settings.setdefault("scope_employee_nos", [])
        if "scope_rules" in payload and payload.get("scope_rules") is not None:
            settings["scope_rules"] = cls._validate_scope_rules(payload.get("scope_rules"))
        elif settings.get("scope_employee_nos") and not settings.get("scope_rules", {}).get("groups"):
            settings["scope_rules"] = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": list(settings["scope_employee_nos"])}]}]}
        settings.setdefault("scope_rules", {"groups": []})
        if settings.get("scope_limited") and not settings["scope_rules"].get("groups"):
            raise ProjectValidationError("开启限定考核范围后至少需要配置一条条件")
        if "template_id" in payload:
            template_id = payload.get("template_id")
            if template_id is not None and int(template_id) <= 0:
                raise ProjectValidationError("绩效模板不合法")
            settings["template_id"] = int(template_id) if template_id is not None else None
        if "start_at" in payload:
            settings["start_at"] = payload.get("start_at")
        if "end_at" in payload:
            settings["end_at"] = payload.get("end_at")
        if "evaluator_rules" in payload and payload.get("evaluator_rules") is not None:
            settings["evaluator_rules"] = cls._validate_rules(payload.get("evaluator_rules"))
        if "flow_settings" in payload and payload.get("flow_settings") is not None:
            settings["flow_settings"] = cls._validate_flow_settings(payload.get("flow_settings"), settings.get("flow_settings"))
        settings.setdefault("flow_settings", {"node_settings": {}})
        if payload.get("configuration_completed") is not None:
            settings["configuration_completed"] = bool(payload.get("configuration_completed"))
        start_at = settings.get("start_at")
        end_at = settings.get("end_at")
        if start_at and end_at and end_at <= start_at:
            raise ProjectValidationError("项目截止时间必须晚于开始时间")
        return name, description, normalized, settings

    @staticmethod
    async def manual_result_opening_enabled(db: AsyncSession) -> bool:
        setting = await db.get(PerformanceOtherSetting, 1)
        return setting is None or bool(setting.manual_result_opening_enabled)

    async def _validate_manual_opening_policy(self, flow_settings: dict[str, Any], existing_settings: dict[str, Any] | None = None) -> None:
        if await self.manual_result_opening_enabled(self.db):
            return
        previous_nodes = (existing_settings or {}).get("flow_settings", {}).get("node_settings", {})
        for node_id, node_settings in flow_settings.get("node_settings", {}).items():
            if not (node_settings.get("result_view") or {}).get("manual_enabled"):
                continue
            if ((previous_nodes.get(node_id) or {}).get("result_view") or {}).get("manual_enabled"):
                continue
            raise ProjectValidationError("组织内暂不允许手动开通绩效结果")

    async def _validate_default_invite_config(self, cycle_ref, settings, *, previous=None, people=None, cycle=None, project_id=None):
        nodes = (settings.get("flow_settings") or {}).get("node_settings") or {}
        old_nodes = ((previous or {}).get("flow_settings") or {}).get("node_settings") or {}
        changed = []
        validate_pairs = previous is None or any(
            previous.get(key) != settings.get(key) for key in ("evaluator_rules", "scope_rules", "scope_limited", "scope_employee_nos", "template_id")
        )
        for node_id, node in nodes.items():
            invite = node.get("invite") or {}
            old = (old_nodes.get(node_id) or {}).get("invite") or {}
            rows = invite.get("imported_default_invites") or []
            types = invite.get("limit_employee_types") or []
            check_rows = rows if validate_pairs or rows != (old.get("imported_default_invites") or []) else []
            check_types = types if invite.get("limit_employee_types_enabled") and (
                previous is None or types != (old.get("limit_employee_types") or []) or not old.get("limit_employee_types_enabled")
            ) else []
            if check_rows or check_types:
                changed.append((node_id, check_rows, check_types))
        if not changed:
            return
        if cycle is None:
            cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref))
        if cycle is None:
            raise ProjectValidationError("绩效周期不存在")
        if people is None:
            _, people = await self._cycle_snapshot_people(cycle)
        template_id = settings.get("template_id")
        workflow = await self.db.get(PerformanceTemplateWorkflow, template_id) if template_id else None
        valid_nodes = {
            str(node.get("node_id") or f"node-{index + 1}")
            for index, node in enumerate((workflow.nodes if workflow else None) or [])
            if node.get("node_type") == "evaluation" and node_role_code(node) == ROLE_REVIEWER_360
        }
        valid_types = {normalize_roster_text(person.employee_type) for person in self._cycle_eligible_people(people, cycle)}
        known = {person.employee_no for person in people}
        target_nos = set()
        if any(rows for _, rows, _ in changed):
            targets, _ = self._classify_people(people, settings, cycle)
            target_nos = {person.employee_no for person in targets}
            target_nos -= await self.occupied_employee_nos(cycle_ref, list(target_nos), project_id=project_id)
        for node_id, rows, types in changed:
            if node_id not in valid_nodes:
                raise ProjectValidationError("默认邀请配置不属于当前模板的360°评估环节")
            if set(types) - valid_types:
                raise ProjectValidationError("所选人员类型不在当前周期人员类型中")
            for index, row in enumerate(rows, start=2):
                if row["target_employee_no"] not in target_nos:
                    raise ProjectValidationError(f"导入名单第 {index} 行的被评估人不在当前项目参评范围内")
                if row["reviewer_employee_no"] not in known:
                    raise ProjectValidationError(f"导入名单第 {index} 行的360°评估人不在当前周期人员快照中")

    async def _validate_distribution_template_options(self, template_id: int | None, flow_settings: dict[str, Any]) -> None:
        configured = []
        for node_settings in (flow_settings.get("node_settings") or {}).values():
            calibration = node_settings.get("calibration") or {}
            if calibration.get("force_distribution_enabled"):
                configured.extend((calibration.get("distribution") or {}).get("rules") or [])
                for phase in calibration.get("phases") or []:
                    for calibration_rule in phase.get("rules") or []:
                        configured.extend(calibration_rule.get("distribution_rules") or [])
        if not configured:
            return
        workflow = await self.db.get(PerformanceTemplateWorkflow, int(template_id)) if template_id else None
        if workflow is None:
            raise ProjectValidationError("绩效结果分布规则缺少可用的绩效模板")
        options = distribution_assessment_options(list(workflow.nodes or []), list(workflow.content_library or []))
        allowed = {
            option["id"]: {
                value
                for grade in option["grade_options"]
                for value in (grade["value"], grade.get("legacy_value"))
                if value
            }
            for option in options
        }
        for rule in configured:
            item_id = rule["assessment_item_id"]
            if item_id not in allowed:
                raise ProjectValidationError("绩效结果分布规则的评估项不属于当前模板")
            if any(set(condition["grade_codes"]) - allowed[item_id] for condition in rule["conditions"]):
                raise ProjectValidationError("绩效结果分布规则的等级不属于所选评估项")

    async def validate_template(self, cycle_ref: str, template_id: int | None) -> None:
        if template_id is None:
            return
        from app.performance.cycle_service import PerformanceCycleService
        from app.performance.models import PerformanceTemplate

        cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == cycle_ref).with_for_update().execution_options(populate_existing=True))
        if cycle is None or template_id not in PerformanceCycleService.template_ids(cycle):
            raise ProjectValidationError("只能选择当前绩效周期已配置的模板")
        template = await self.db.scalar(select(PerformanceTemplate).where(PerformanceTemplate.id == template_id).with_for_update().execution_options(populate_existing=True))
        if template is None or template.template_kind != "performance" or template.status != "active":
            raise ProjectValidationError("只能选择已启用的绩效模板")

    async def create_project(self, cycle_ref: str, payload: dict[str, Any], *, actor_type: str, actor_id: int) -> PerformanceProject:
        if cycle_ref == HISTORY_CYCLE_REF:
            raise ProjectValidationError('历史归档周期只读')
        name, description, _, settings = self._validate_payload(payload)
        self._validate_schedule(PROJECT_STATUS_DRAFT, {}, settings["flow_settings"])
        avatar_employee_nos = set()
        if payload.get("configuration_completed") is True:
            avatar_employee_nos = await self._validate_configuration(settings, PROJECT_STATUS_DRAFT, {}, cycle_ref=cycle_ref)
        await self.validate_template(cycle_ref, settings.get("template_id"))
        await self._validate_default_invite_config(cycle_ref, settings)
        await self._validate_distribution_template_options(settings.get("template_id"), settings["flow_settings"])
        await self._validate_manual_opening_policy(settings["flow_settings"])
        if settings.get("evaluator_rules", {}).get("groups") or payload.get("configuration_completed") is not None:
            await self._validate_draft_conflicts(cycle_ref, settings)
        admins = await resolve_admin_fields(self.db, cycle_ref, payload)
        project = PerformanceProject(
            project_ref=f"project:{uuid4().hex}",
            cycle_ref=cycle_ref,
            name=name,
            description=description,
            **admins,
            settings=settings,
            status=PROJECT_STATUS_DRAFT,
            evaluated_count=int(payload.get("evaluated_count") or 0),
        )
        self.db.add(project)
        await self.db.flush()
        self.audit.append_event(AuditEventInput(
            event_type="PERFORMANCE_PROJECT_CREATED",
            cycle_ref=cycle_ref,
            actor_type=actor_type,
            actor_ref=_actor_ref(actor_id),
            subject_type="PERFORMANCE_PROJECT",
            subject_ref=project.project_ref,
            after_state=self.serialize(project),
        ))
        await self._queue_avatar_refresh(avatar_employee_nos)
        await self.db.commit()
        await self.db.refresh(project)
        self._queue_okr_reviewers(settings, avatar_employee_nos)
        return project

    async def update_project(self, project: PerformanceProject, payload: dict[str, Any], *, actor_type: str, actor_id: int, actor_name=None) -> PerformanceProject:
        if getattr(project, 'cycle_ref', None) == HISTORY_CYCLE_REF:
            raise ProjectValidationError('历史归档项目只读')
        if isinstance(project, PerformanceProject):
            from app.performance.models import PerformanceTemplate
            original_template = (project.settings or {}).get("template_id")
            await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref).with_for_update())
            if original_template:
                await self.db.scalar(select(PerformanceTemplate).where(PerformanceTemplate.id == original_template).with_for_update())
            await self.db.refresh(project, with_for_update=True)
            if (project.settings or {}).get("template_id") != original_template:
                raise CalibrationConflict("PROJECT_TEMPLATE_CONFLICT", "项目模板已变更，请刷新后重试")
        if project.status == PROJECT_STATUS_STARTING:
            raise ProjectValidationError("项目启动中，暂不能修改项目设置")
        self.validate_audience_change(project, payload)
        before = self.serialize(project)
        old_flow = (project.settings or {}).get("flow_settings") or {}
        values = {**before, **payload}
        if "flow_settings" not in payload:
            values.pop("flow_settings", None)
        name, description, _, settings = self._validate_payload(values, project.settings or {})
        admins = await resolve_admin_fields(self.db, project.cycle_ref, payload, source=project)
        if project.status != PROJECT_STATUS_DRAFT and "flow_settings" in payload:
            before_nodes = old_flow.get("node_settings") or {}
            after_nodes = settings["flow_settings"]["node_settings"]
            validate_started_invite_settings(before_nodes, after_nodes)
            if any(reconsideration_handler_employee_nos(before_nodes.get(node_id)) != reconsideration_handler_employee_nos(after_nodes.get(node_id))
                   for node_id in before_nodes.keys() | after_nodes.keys()):
                raise ProjectValidationError("项目已启动，不能修改兜底复议处理人")
        if settings.get("template_id") != (project.settings or {}).get("template_id"):
            if project.status == PROJECT_STATUS_STARTED:
                raise ProjectValidationError("已启动项目不能更换绩效模板")
            await self.validate_template(project.cycle_ref, settings.get("template_id"))
        audience_keys = ("evaluator_rules", "scope_rules", "scope_limited", "scope_employee_nos")
        if project.status == PROJECT_STATUS_DRAFT and (
            any(key in payload and settings.get(key) != (project.settings or {}).get(key) for key in audience_keys)
            or payload.get("configuration_completed") is not None
        ):
            await self._validate_draft_conflicts(project.cycle_ref, settings, project_id=project.id)
        await self._validate_default_invite_config(project.cycle_ref, settings, previous=project.settings or {}, project_id=project.id)
        await self._validate_distribution_template_options(settings.get("template_id"), settings["flow_settings"])
        await self._validate_manual_opening_policy(settings["flow_settings"], project.settings or {})
        self._validate_schedule(project.status, old_flow, settings["flow_settings"])
        operations = payload.get("calibration_operations") or []
        if project.status == PROJECT_STATUS_DRAFT and settings.get("configuration_completed") and payload.get("configuration_completed") is not True:
            deleted_rules = {(op["node_id"], op["phase_id"], op.get("rule_id")) for op in operations if op["operation"] == "delete_rule"}
            if deleted_rules:
                old_nodes = before["flow_settings"].get("node_settings") or {}
                for node_id, setting in settings["flow_settings"]["node_settings"].items():
                    old_rules = {phase["phase_id"]: phase.get("rules") for phase in old_nodes.get(node_id, {}).get("calibration", {}).get("phases", [])}
                    if any(
                        not phase["rules"] and (previous := old_rules.get(phase.get("phase_id")))
                        and all((node_id, phase["phase_id"], rule["rule_id"]) in deleted_rules for rule in previous)
                        for phase in setting.get("calibration", {}).get("phases", [])
                    ):
                        settings["configuration_completed"] = False
                        break
        avatar_employee_nos = set()
        if payload.get("configuration_completed") is True or (project.status == PROJECT_STATUS_DRAFT and settings.get("configuration_completed") and (settings.get("flow_settings") != old_flow or settings.get("template_id") != (project.settings or {}).get("template_id"))):
            avatar_employee_nos = await self._validate_configuration(settings, project.status, old_flow, cycle_ref=project.cycle_ref if project.status == PROJECT_STATUS_DRAFT else None)
        if "flow_settings" in payload or payload.get("calibration_operations"):
            old_flow, new_flow, structural = validate_calibration_change(project, (project.settings or {}).get("flow_settings") or {}, settings["flow_settings"], payload.get("calibration_operations") or [], payload.get("calibration_base_digest"))
            settings["flow_settings"] = new_flow
            if project.status == PROJECT_STATUS_STARTED and structural:
                project.calibration_change_result, notify = await apply_calibration_delta(self.db, project, old_flow, new_flow, actor_type=actor_type, actor_id=actor_id)
            else:
                notify = set()
        else:
            notify = set()
        project.name = name
        project.description = description
        for key, value in admins.items():
            setattr(project, key, value)
        project.settings = settings
        if project.status == PROJECT_STATUS_DRAFT and "evaluated_count" in payload:
            project.evaluated_count = int(payload.get("evaluated_count") or 0)
        if project.status == PROJECT_STATUS_STARTED and "flow_settings" in payload:
            node_times = settings["flow_settings"].get("node_times") or {}
            if not payload.get("calibration_operations"):
                await self.backfill_workflow_nodes(project, node_times, actor_type=actor_type, actor_id=actor_id, commit=False)
            await self._sync_node_task_times(project, node_times)
        self.audit.append_event(AuditEventInput(
            event_type="PERFORMANCE_PROJECT_UPDATED",
            cycle_ref=project.cycle_ref,
            actor_type=actor_type,
            actor_ref=_actor_ref(actor_id),
            subject_type="PERFORMANCE_PROJECT",
            subject_ref=project.project_ref,
            before_state=before,
            after_state=self.serialize(project),
        ))
        await self._queue_avatar_refresh(avatar_employee_nos)
        await self.db.commit()
        await self.db.refresh(project)
        self._queue_okr_reviewers(settings, avatar_employee_nos)
        if payload.get("notify_calibrators") and notify:
            from app.performance.calibration_service import notify_revoked_calibrators
            cycle_id = await self.db.scalar(select(PerformanceCycle.id).where(PerformanceCycle.cycle_ref == project.cycle_ref))
            project.calibration_change_result["notification_results"] = await notify_revoked_calibrators(self.db, project, notify, actor_name=actor_name, cycle_id=cycle_id)
        return project

    def _expired_node_names(self, nodes: list[dict], flow: dict[str, Any]) -> list[str]:
        """流程节点截止时间早于当前时间的环节名列表（保持节点顺序）。"""
        now = datetime.now(UTC)
        node_times = (flow.get("node_times") or {}) if isinstance(flow, dict) else {}
        node_settings = (flow.get("node_settings") or {}) if isinstance(flow, dict) else {}
        expired: list[str] = []
        for node in nodes:
            node_id = str(node.get("node_id") or "")
            time = node_times.get(node_id) or {}
            node_type = node.get("node_type")
            if node_type == "result_view":
                deadline = _parse_time(time.get("appeal_deadline"))
            elif node_type == "calibration" and (time.get("phase_times") or {}):
                deadlines = [_parse_time(phase.get("end_at")) for phase in time["phase_times"].values()]
                deadline = max((value for value in deadlines if value is not None), default=None)
            else:
                deadline = _parse_time(time.get("end_at"))
            if deadline is not None and deadline <= now:
                expired.append(str(node.get("name") or node_id))
        return expired

    @staticmethod
    def _validate_distribution_start_readiness(flow: dict[str, Any], nodes: list[dict]) -> None:
        for node in nodes:
            if node.get("node_type") != "calibration":
                continue
            calibration = (((flow.get("node_settings") or {}).get(node.get("node_id")) or {}).get("calibration") or {})
            if not calibration.get("force_distribution_enabled", False):
                continue
            distribution = calibration.get("distribution") or {}
            if distribution.get("mode") == "BY_CALIBRATION_SCOPE" and not distribution.get("scope_configured"):
                raise ProjectValidationError("请完善绩效结果强制 / 建议分布的按校准范围配置规则")
            if distribution.get("mode", "UNIFIED") == "UNIFIED" and not distribution.get("rules"):
                raise ProjectValidationError("请至少添加一条绩效结果强制 / 建议分布规则")

    @staticmethod
    def _person_value(person: Any, key: str) -> Any:
        return person.get(key) if isinstance(person, dict) else getattr(person, key, None)

    @classmethod
    def _person_values(cls, person: Any, people_by_employee: dict[str, Any] | None = None) -> dict[str, Any]:
        superior = set()
        visited = {cls._person_value(person, "employee_no")}
        manager_ref = cls._person_value(person, "direct_supervisor_employee_no")
        while manager_ref and manager_ref not in visited:
            visited.add(manager_ref)
            superior.add(manager_ref)
            manager = (people_by_employee or {}).get(manager_ref)
            manager_ref = cls._person_value(manager, "direct_supervisor_employee_no")
        return {
            "department": organization_path(person) or "",
            "employee_type": cls._person_value(person, "employee_type") or "",
            "employee": cls._person_value(person, "employee_no") or "",
            "directLeader": cls._person_value(person, "direct_supervisor_employee_no") or "",
            "superior": superior,
            "hire_date": cls._person_value(person, "hire_date"),
            **{field: cls._person_value(person, field) for field in (
                "employment_status", "departure_date", "job_family", "job_category", "position_level", "standard_position"
            )},
        }

    @classmethod
    def _matching_people(cls, people, settings, *, group_index: int | None = None):
        groups = (settings.get("evaluator_rules") or {}).get("groups") or []
        scope_groups = (settings.get("scope_rules") or {}).get("groups") or []
        if group_index is not None:
            groups = [groups[group_index]] if 0 <= group_index < len(groups) else []
        selected = []
        people_by_employee = {cls._person_value(person, "employee_no"): person for person in people}
        for person in people:
            values = cls._person_values(person, people_by_employee)
            if scope_groups and not any(all(_matches_scope_condition(values, condition) for condition in group.get("conditions", [])) for group in scope_groups):
                continue
            if any(all(_matches_start_project_condition(values, condition) for condition in group.get("conditions", [])) for group in groups):
                selected.append(person)
        return selected

    @classmethod
    def _is_report_only_leaver(cls, person: Any, cycle: PerformanceCycle) -> bool:
        return (
            cls._person_value(person, "employment_status") == "离职"
            and cycle.leaver_participation_mode == CYCLE_LEAVER_MODE_REPORT_ONLY
            and bool(cycle.leaver_enabled)
        )

    @classmethod
    def _cycle_eligible_people(cls, people, cycle: PerformanceCycle) -> list[Any]:
        eligible = []
        for person in people:
            if cls._person_value(person, "employment_status") == "离职":
                departure = cls._person_value(person, "departure_date")
                if (not cycle.leaver_enabled or departure is None
                        or cycle.leaver_start_date is None or cycle.leaver_end_date is None
                        or not (cycle.leaver_start_date <= departure <= cycle.leaver_end_date)):
                    continue
            eligible.append(person)
        return eligible

    @classmethod
    def _classify_people(cls, people, settings, cycle: PerformanceCycle, *, group_index: int | None = None) -> tuple[list[Any], list[Any]]:
        matched = cls._cycle_eligible_people(cls._matching_people(people, settings, group_index=group_index), cycle)
        report_only = [person for person in matched if cls._is_report_only_leaver(person, cycle)]
        report_only_numbers = {person.employee_no for person in report_only}
        task_people = [person for person in matched if person.employee_no not in report_only_numbers]
        return task_people, report_only

    @classmethod
    def _select_people(cls, people, settings):
        return cls._matching_people(people, settings)

    async def calibration_rule_preview(self, project, payload, rule, *, excluded=frozenset()):
        _, _, _, settings = self._validate_payload({**self.serialize(project), **payload}, project.settings or {})
        flow = self._validate_flow_settings({"node_settings": {"preview": {"calibration": {"phases": [{"rules": [rule]}]}}}})
        rule = flow["node_settings"]["preview"]["calibration"]["phases"][0]["rules"][0]
        if project.status != PROJECT_STATUS_DRAFT:
            members, task_people, _ = await self.project_audience(project)
            snapshot = await self.db.scalar(select(PerformanceProjectMemberSnapshot).where(
                PerformanceProjectMemberSnapshot.project_id == project.id,
            ).order_by(PerformanceProjectMemberSnapshot.id.desc()).limit(1))
            people = list((await self.db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
                PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
            ))).scalars().all())
            people_by_no = {person.employee_no: person for person in people}
            people_by_no.update({person.employee_no: person for person in members})
        else:
            cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
            _, people = await self._cycle_snapshot_people(cycle)
            task_people, _ = self._classify_people(people, settings, cycle)
            people_by_no = {person.employee_no: person for person in people}
        try:
            result = match_calibration_rule(rule, people_by_no, [person.employee_no for person in task_people if person.employee_no not in excluded])
        except ValueError as exc:
            raise ProjectValidationError(str(exc)) from exc
        result.pop("assignments")
        rows = []
        for employee_no in result["selected"]:
            person = people_by_no[employee_no]
            supervisor = people_by_no.get(getattr(person, "direct_supervisor_employee_no", None))
            rows.append({
                "employee_no": employee_no,
                "display_name": person.display_name,
                "direct_supervisor_name": supervisor.display_name if supervisor else None,
                "dotted_supervisor_name": None,
                "organization_ref": organization_path(person),
                "leaf_department": next((part.strip() for part in reversed((organization_path(person) or "").split("/")) if part.strip()), None),
                "job_sequence": normalize_roster_text(getattr(person, "job_family", None)),
                "job_sub_sequence": normalize_roster_text(getattr(person, "job_category", None)),
                "position_name": normalize_roster_text(getattr(person, "standard_position", None)),
                **{field: normalize_roster_text(getattr(person, field, None)) for field in (
                    "department", "department_2", "job_family", "job_category", "standard_position",
                )},
            })
        return {**result, "people": rows}

    async def calibration_preview(self, project, payload, *, excluded=frozenset()):
        from app.performance.calibration_service import visible_calibration_rule
        _, _, _, settings = self._validate_payload({**self.serialize(project), **payload}, project.settings or {})
        if project.status == PROJECT_STATUS_STARTED:
            snapshots = (await self.db.execute(select(PerformanceProjectNodeSnapshot).where(PerformanceProjectNodeSnapshot.project_id == project.id, PerformanceProjectNodeSnapshot.node_type == "calibration"))).scalars().all()
            preview = {node.node_id: deepcopy((node.config or {}).get("calibration")) for node in snapshots}
            if excluded and preview:
                _, task_people, _ = await self.project_audience(project)
        else:
            cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
            _, people = await self._cycle_snapshot_people(cycle)
            task_people, _report_only = self._classify_people(people, settings, cycle)
            workflow = await self.db.get(PerformanceTemplateWorkflow, settings.get("template_id"))
            nodes = [node for node in (workflow.nodes if workflow else []) if node.get("node_type") == "calibration"]
            try:
                await validate_executor_roles(self.db, [normalize_executor_identity(node) for node in nodes])
                preview = {node["node_id"]: resolve_calibration(node, settings.get("flow_settings") or {}, {person.employee_no: person for person in people}, [person.employee_no for person in task_people]) for node in nodes}
            except ValueError as exc:
                raise ProjectValidationError(str(exc)) from exc
        for calibration in preview.values():
            if not calibration:
                continue
            assigned = set()
            for phase in calibration.get("phases") or []:
                for source in phase.get("rule_sources") or []:
                    source.pop("self_excluded", None)
                    if source.get("rule"):
                        source["rule"] = visible_calibration_rule(source["rule"], excluded)
                for item in [phase, *(phase.get("rule_sources") or [])]:
                    if "assignments" in item:
                        item["assignments"] = [row for row in item["assignments"] if row["employee_no"] not in excluded]
                assigned.update(row["employee_no"] for row in phase.get("assignments") or [])
            if excluded:
                evaluated = {person.employee_no for person in task_people} - excluded
                calibration.update(evaluated_count=len(evaluated), assigned_count=len(assigned & evaluated), unassigned_count=len(evaluated - assigned))
        return preview

    async def calibration_details(self, project, payload, *, excluded=frozenset()):
        preview = await self.calibration_preview(project, payload, excluded=excluded)
        if not preview:
            return {}
        if project.status == PROJECT_STATUS_STARTED:
            _, task_people, _ = await self.project_audience(project)
            snapshot = await self.db.scalar(select(PerformanceProjectMemberSnapshot).where(
                PerformanceProjectMemberSnapshot.project_id == project.id,
            ).order_by(PerformanceProjectMemberSnapshot.id.desc()).limit(1))
            people = list((await self.db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
                PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
            ))).scalars().all())
        else:
            _, _, _, settings = self._validate_payload({**self.serialize(project), **payload}, project.settings or {})
            cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))
            _, people = await self._cycle_snapshot_people(cycle)
            task_people, _ = self._classify_people(people, settings, cycle)
        evaluated = sorted({str(person.employee_no) for person in task_people} - excluded)
        people_by_no = {str(person.employee_no): person for person in people}
        rows = []
        for employee_no, person in sorted(people_by_no.items()):
            if employee_no in excluded:
                continue
            supervisor = people_by_no.get(getattr(person, "direct_supervisor_employee_no", None))
            hrbp_no = normalize_roster_text(getattr(person, "hrbp_employee_no", None))
            hrbp = people_by_no.get(hrbp_no)
            hire_date = getattr(person, "hire_date", None)
            path = normalize_roster_text(getattr(person, "organization_ref", None)) or organization_path(person)
            rows.append({
                "employee_no": employee_no,
                "display_name": person.display_name,
                "hire_date": hire_date.isoformat() if hire_date else None,
                "company_org": normalize_roster_text(getattr(person, "company_org", None)),
                "department_2": normalize_roster_text(getattr(person, "department_2", None)),
                "department_3": normalize_roster_text(getattr(person, "department_3", None)),
                "hrbp_name": hrbp.display_name if hrbp else hrbp_no or normalize_roster_text(getattr(person, "hrbp_source_value", None)),
                "direct_supervisor_name": supervisor.display_name if supervisor else None,
                "dotted_supervisor_name": None,
                "department": normalize_roster_text(getattr(person, "department", None)),
                "leaf_department": next((part.strip() for part in reversed((path or "").split("/")) if part.strip()), None),
                **{field: normalize_roster_text(getattr(person, field, None)) for field in (
                    "job_family", "job_category", "standard_position", "employment_status",
                )},
            })
        details = {}
        for node_id, calibration in preview.items():
            if calibration is None:
                raise ProjectValidationError("项目校准快照不存在")
            phases = deepcopy(calibration.get("phases") or [])
            for phase in phases:
                phase.setdefault("rule_sources", None)
            assigned = {str(item["employee_no"]) for phase in phases for item in phase.get("assignments") or []} & set(evaluated)
            details[node_id] = {
                **calibration,
                "evaluated_count": len(evaluated),
                "assigned_count": len(assigned),
                "unassigned_count": len(evaluated) - len(assigned),
                "phases": phases,
                "evaluated_employee_nos": evaluated,
                "people": rows,
            }
        return details

    def _add_calibration_tasks(self, project, member_snapshot, node_snapshot, calibration, timing):
        for phase in calibration["phases"]:
            window = (timing.get("phase_times") or {}).get(phase["phase_id"]) or {}
            if not window.get("start_at") or not window.get("end_at"):
                raise ProjectValidationError("请配置每个校准阶段的开始与截止时间")
            for assignment in phase["assignments"]:
                self.db.add(PerformanceNodeTask(project_id=project.id, cycle_ref=project.cycle_ref, member_snapshot_id=member_snapshot.id, node_snapshot_id=node_snapshot.id, target_employee_no=assignment["employee_no"], handler_ref=assignment["handler_ref"], task_kind="calibration", phase_id=phase["phase_id"], available_at=_parse_time(window["start_at"]), due_at=_parse_time(window["end_at"]), status="pending"))

    @staticmethod
    def allows_draft_snapshot(cycle):
        return getattr(cycle, "lock_policy_version", 1) == 2 and cycle.lock_rule == "SCHEDULED" and cycle.status == "DRAFT"

    async def request_start(self, project: PerformanceProject, *, actor_type: str, actor_id: int):
        from dataclasses import asdict
        from app.identity_switch.service import current_switch
        from app.performance.models import PerformanceTemplate
        from app.scheduler.service import upsert_job

        await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref).with_for_update())
        template_id = (project.settings or {}).get("template_id")
        if template_id:
            await self.db.scalar(select(PerformanceTemplate).where(PerformanceTemplate.id == template_id).with_for_update())
        await self.db.refresh(project, with_for_update=True)
        if project.status in {PROJECT_STATUS_STARTING, PROJECT_STATUS_STARTED}:
            return project, None
        if project.status != PROJECT_STATUS_DRAFT:
            raise ProjectValidationError("当前项目状态不允许启动")
        if (project.settings or {}).get("template_id") != template_id:
            raise ProjectValidationError("项目模板已变更，请刷新后重试")
        if not (project.settings or {}).get("configuration_completed"):
            raise ProjectValidationError("项目未配置完成，无法启动")
        before = self.serialize(project)
        project.status = PROJECT_STATUS_STARTING
        switch = current_switch.get()
        job = await upsert_job(self.db, kind="performance_project_start", business_id=project.id,
                               cron="手动触发", payload={"actor_type": actor_type, "actor_id": actor_id,
                               "identity_switch": asdict(switch) if switch else None}, enabled=True)
        self.audit.append_event(AuditEventInput(
            event_type="PERFORMANCE_PROJECT_START_REQUESTED", cycle_ref=project.cycle_ref,
            actor_type=actor_type, actor_ref=_actor_ref(actor_id), subject_type="PERFORMANCE_PROJECT",
            subject_ref=project.project_ref, before_state=before, after_state=self.serialize(project),
        ))
        await self.db.commit()
        return project, job.id

    async def start_project(self, project: PerformanceProject, *, actor_type: str, actor_id: int, commit: bool = True, background: bool = False) -> PerformanceProject:
        expected_status = PROJECT_STATUS_STARTING if background else PROJECT_STATUS_DRAFT
        if project.status == PROJECT_STATUS_STARTED:
            return project
        if project.status != expected_status:
            raise ProjectValidationError("当前项目状态不允许启动")
        cycle = await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref).with_for_update().execution_options(populate_existing=True))
        if cycle is None:
            raise ProjectValidationError("绩效周期不存在")
        if getattr(cycle, "lock_policy_version", 1) == 2 and cycle.pre_lock_sync_mode == "AUTO_DAILY" and getattr(cycle, "pre_lock_adjust_until", None) is not None and datetime.now(UTC) < cycle.pre_lock_adjust_until:
            cycle.pre_lock_adjusted_on = None
        if isinstance(project, PerformanceProject):
            from app.performance.models import PerformanceTemplate
            template_id = (project.settings or {}).get("template_id")
            if template_id:
                await self.db.scalar(select(PerformanceTemplate).where(PerformanceTemplate.id == template_id).with_for_update())
            await self.db.refresh(project, with_for_update=True)
            if (project.settings or {}).get("template_id") != template_id:
                raise CalibrationConflict("PROJECT_TEMPLATE_CONFLICT", "项目模板已变更，请刷新后重试")
            if project.status == PROJECT_STATUS_STARTED:
                return project
            if project.status != expected_status:
                raise ProjectValidationError("当前项目状态不允许启动")
        authorization_snapshot, people = await self._cycle_snapshot_people(cycle)
        if authorization_snapshot.status != AUTHORIZATION_SNAPSHOT_STATUS_LOCKED and not self.allows_draft_snapshot(cycle):
            raise ProjectValidationError("周期人员快照尚未锁定")
        rules = (project.settings or {}).get("evaluator_rules") or {}
        groups = rules.get("groups") or []
        if not groups:
            raise ProjectValidationError("项目未配置被评估人")
        people_by_employee = {person.employee_no: person for person in people}
        project_manager_rows = (await self.db.execute(select(PerformanceCycleProjectManager).where(PerformanceCycleProjectManager.cycle_ref == project.cycle_ref))).scalars().all()
        project_managers = {row.target_employee_no: row.manager_employee_no for row in project_manager_rows}
        task_people, report_only = self._classify_people(people, project.settings or {}, cycle)
        selected = sorted([*task_people, *report_only], key=lambda person: (getattr(person, "display_name", ""), person.employee_no))
        if not selected:
            raise ProjectValidationError("项目没有可用的被评估人")
        owned_elsewhere = await self.occupied_employee_nos(project.cycle_ref, [person.employee_no for person in selected], project_id=project.id)
        if owned_elsewhere:
            raise ProjectValidationError(f"被评估人 {sorted(owned_elsewhere)[0]} 已参加本周期其他项目")
        workflow = None
        template_id = (project.settings or {}).get("template_id")
        if template_id:
            workflow = await self.db.get(PerformanceTemplateWorkflow, int(template_id))
        nodes = list((workflow.nodes if workflow else []) or [])
        if not nodes:
            raise ProjectValidationError("项目未配置流程节点")
        try:
            nodes = [normalize_executor_identity(node) for node in nodes]
        except ValueError as exc:
            raise ProjectValidationError(str(exc)) from exc
        if any(node_role_code(node) == ROLE_PROJECT_MANAGER for node in nodes):
            missing = [person.employee_no for person in task_people if person.employee_no not in project_managers]
            if missing:
                raise ProjectValidationError(f"被评估人 {missing[0]} 未导入直属项目上级")
        self._validate_workflow_readiness(nodes, (project.settings or {}).get("flow_settings") or {})
        flow = canonical_flow((project.settings or {}).get("flow_settings") or {}, project.id)
        project.settings = {**(project.settings or {}), "flow_settings": flow}
        if not bool((project.settings or {}).get("configuration_completed", False)):
            raise ProjectValidationError("项目未配置完成，无法启动")
        expired_names = self._expired_node_names(nodes, flow)
        if expired_names:
            raise ProjectValidationError("、".join(expired_names) + "环节截止时间早于当前时间，无法启动")
        self._validate_schedule(PROJECT_STATUS_DRAFT, flow, flow, complete=True, nodes=nodes)
        self._validate_distribution_start_readiness(flow, nodes)
        try:
            await validate_executor_roles(self.db, nodes)
            calibration = {node["node_id"]: resolve_calibration(node, flow, people_by_employee, [person.employee_no for person in task_people], require_complete=True) for node in nodes if node.get("node_type") == "calibration"}
        except ValueError as exc:
            raise ProjectValidationError(str(exc)) from exc
        await self._validate_default_invite_config(project.cycle_ref, project.settings or {}, people=people, cycle=cycle, project_id=project.id)
        content_library = list((workflow.content_library if workflow else []) or [])
        before = self.serialize(project)
        from app.performance.comparison_config_service import PerformanceComparisonConfigService
        comparison_snapshot = await PerformanceComparisonConfigService(self.db).snapshot(cycle, template_id)
        from app.performance.reviewer_360_policy_service import anonymous_360_snapshot
        project.settings = {**(project.settings or {}), "comparison_rules_snapshot": comparison_snapshot,
                            "anonymous_360_snapshot": anonymous_360_snapshot(cycle),
                            "reviewer_360_default_on_submit": any(node.get("node_type") in {"reviewer_360_invite", "reviewer_360_confirm"} for node in nodes)}
        member_snapshot = PerformanceProjectMemberSnapshot(
            project_id=project.id,
            cycle_ref=project.cycle_ref,
            snapshot_version=1,
            source_snapshot_id=authorization_snapshot.id,
            source_filter={**rules, "task_generation_employee_nos": [person.employee_no for person in task_people]},
        )
        self.db.add(member_snapshot)
        await self.db.flush()
        for person in selected:
            self.db.add(PerformanceProjectMember(
                snapshot_id=member_snapshot.id,
                employee_no=person.employee_no,
                portal_user_id=person.portal_user_id,
                display_name=person.display_name,
                bu=getattr(person, "bu", None),
                **{field: getattr(person, field) for field in ORGANIZATION_FIELDS},
                organization_ref=organization_path(person),
                direct_supervisor_employee_no=person.direct_supervisor_employee_no,
                project_manager_employee_no=project_managers.get(person.employee_no),
                hrbp_employee_no=person.hrbp_employee_no,
                employee_type=person.employee_type,
                employment_status=person.employment_status,
                job_family=person.job_family,
                job_category=person.job_category,
                standard_position=person.standard_position,
                position_level=person.position_level,
                hire_date=person.hire_date,
            ))
        flow_settings = (project.settings or {}).get("flow_settings") or {}
        node_times = flow_settings.get("node_times") or {}
        from app.performance.reviewer_360_task_service import default_people, indexed_default_invites, shared_default_scope

        invite_nodes = flow_settings.get("node_settings") or {}
        common_invite = shared_default_scope(invite_nodes, (
            str(node.get("node_id") or f"node-{index + 1}")
            for index, node in enumerate(nodes) if node.get("node_type") == "evaluation" and node_role_code(node) == ROLE_REVIEWER_360
        ))
        direct_reports = {}
        for reviewer in people:
            direct_reports.setdefault(reviewer.direct_supervisor_employee_no, []).append(reviewer)
        participant_nos = {person.employee_no for person in task_people}
        for index, source_node in enumerate(nodes):
            node_type = source_node.get("node_type")
            if node_type in {"calibration", "result_reconsideration"}:
                final_node = next(node for node in nodes if node.get("include_final_result"))
                raw_node = calibration_template(source_node, final_node, content_library)
            else:
                raw_node = resolve_self_summary_content(source_node, content_library) if node_type in {"work_summary", "evaluation", "result_reconsideration", "reviewer_360_invite", "reviewer_360_confirm"} else source_node
            if node_type in {"work_summary", "evaluation", "calibration", "result_reconsideration", "reviewer_360_invite", "reviewer_360_confirm"}:
                raw_node = await hydrate_self_summary_template(raw_node, self.db, refresh_rating_colors=True)
            node_id = str(raw_node.get("node_id") or f"node-{index + 1}")
            node_snapshot = PerformanceProjectNodeSnapshot(
                project_id=project.id,
                node_id=node_id,
                node_type=node_type,
                name=str(raw_node.get("name") or node_id),
                node_order=int(raw_node.get("order") or index + 1),
                config={"template": raw_node, "time": node_times.get(node_id) or {}},
            )
            if node_type == "calibration":
                node_snapshot.config = {**node_snapshot.config, "calibration": calibration[node_id]}
            self.db.add(node_snapshot)
            await self.db.flush()
            if node_type == "calibration":
                self._add_calibration_tasks(project, member_snapshot, node_snapshot, calibration[node_id], node_times.get(node_id) or {})
                continue
            if node_type in {"result_view", "result_reconsideration"}:
                continue
            for person in task_people:
                handlers = _resolve_node_handlers(raw_node, person, people_by_employee)
                if node_role_code(raw_node) == ROLE_PROJECT_MANAGER:
                    handlers.add(project_managers[person.employee_no])
                for handler in sorted(handlers):
                    timing = node_times.get(node_id) or {}
                    self.db.add(PerformanceNodeTask(
                        project_id=project.id,
                        cycle_ref=project.cycle_ref,
                        member_snapshot_id=member_snapshot.id,
                        node_snapshot_id=node_snapshot.id,
                        target_employee_no=person.employee_no,
                        handler_ref=str(handler),
                        task_kind=node_type,
                        available_at=_parse_time(timing.get("start_at")),
                        due_at=_parse_time(timing.get("end_at") or timing.get("appeal_deadline")),
                        status="pending",
                    ))
            if node_type == "evaluation" and node_role_code(raw_node) == ROLE_REVIEWER_360:
                invite = {**((invite_nodes.get(node_id) or {}).get("invite") or {}), **common_invite}
                if not project.settings.get("reviewer_360_default_on_submit"):
                    timing = node_times.get(node_id) or {}
                    available_at = _parse_time(timing.get("start_at"))
                    due_at = _parse_time(timing.get("end_at") or timing.get("appeal_deadline"))
                    imported = indexed_default_invites(invite)
                    for target in task_people:
                        for reviewer_no in default_people(invite, people_by_employee, target.employee_no, participant_nos,
                                                          direct_reports=direct_reports.get(target.employee_no, ()),
                                                          imported=imported.get(target.employee_no, ())):
                            self.db.add(PerformanceNodeTask(
                                project_id=project.id,
                                cycle_ref=project.cycle_ref,
                                member_snapshot_id=member_snapshot.id,
                                node_snapshot_id=node_snapshot.id,
                                target_employee_no=target.employee_no,
                                handler_ref=reviewer_no,
                                task_kind="evaluation",
                                phase_id="",
                                available_at=available_at,
                                due_at=due_at,
                                status="pending",
                                source_type="DEFAULT",
                            ))
                            self.audit.append_event(AuditEventInput(
                                event_type="REVIEWER_360_INVITED",
                                cycle_ref=project.cycle_ref,
                                employee_no=target.employee_no,
                                actor_type="SYSTEM",
                                actor_ref="0",
                                subject_type="REVIEWER_360",
                                subject_ref=reviewer_no,
                                after_state={
                                    "project_id": project.id,
                                    "node_id": node_id,
                                    "source_type": "DEFAULT",
                                    "assigned_by_type": None,
                                    "assigned_by_ref": None,
                                },
                            ))
        project.status = PROJECT_STATUS_STARTED
        self.audit.append_event(AuditEventInput(
            event_type="PERFORMANCE_PROJECT_STARTED",
            cycle_ref=project.cycle_ref,
            actor_type=actor_type,
            actor_ref=_actor_ref(actor_id),
            subject_type="PERFORMANCE_PROJECT",
            subject_ref=project.project_ref,
            before_state=before,
            after_state={**self.serialize(project), "member_snapshot_id": member_snapshot.id},
        ))
        await self._queue_avatar_refresh({person.employee_no for person in selected})
        if commit:
            await self.db.commit()
            await self.db.refresh(project)
        return project

    async def backfill_workflow_nodes(
        self,
        project: PerformanceProject,
        node_times: dict[str, dict],
        *,
        actor_type: str,
        actor_id: int,
        commit: bool = True,
    ) -> list[str]:
        if project.status != PROJECT_STATUS_STARTED:
            raise ProjectValidationError("仅已启动项目可补建流程节点")
        template_id = (project.settings or {}).get("template_id")
        workflow = await self.db.get(PerformanceTemplateWorkflow, int(template_id)) if template_id else None
        if workflow is None:
            return []
        existing = list((await self.db.execute(select(PerformanceProjectNodeSnapshot).where(PerformanceProjectNodeSnapshot.project_id == project.id))).scalars())
        existing_ids = {node.node_id for node in existing}
        pending = [node for node in (workflow.nodes or []) if str(node.get("node_id")) not in existing_ids]
        if any(node.get("node_type") == "calibration" for node in pending):
            raise ProjectValidationError("已启动项目不能补建校准范围，请为新项目配置校准阶段")
        pending_ids = {str(node.get("node_id")) for node in pending}
        if not pending:
            return []
        normalized_times = self._validate_flow_settings({"node_settings": {}, "node_times": {key: value for key, value in node_times.items() if key in pending_ids}})["node_times"]
        if not pending_ids.issubset(normalized_times):
            raise ProjectValidationError("请配置全部待补建节点的起止时间")
        normalized_times = {node_id: normalized_times[node_id] for node_id in pending_ids}
        member_snapshot = await self.db.scalar(select(PerformanceProjectMemberSnapshot).where(PerformanceProjectMemberSnapshot.project_id == project.id).order_by(PerformanceProjectMemberSnapshot.id))
        if member_snapshot is None:
            raise ProjectValidationError("项目成员快照不存在")
        members = list((await self.db.execute(select(PerformanceProjectMember).where(PerformanceProjectMember.snapshot_id == member_snapshot.id))).scalars())
        if any(node_role_code(node) == ROLE_PROJECT_MANAGER for node in pending):
            missing = [member.employee_no for member in members if not member.project_manager_employee_no]
            if missing:
                raise ProjectValidationError(f"被评估人 {missing[0]} 缺少已冻结的直属项目上级")
        people = list((await self.db.execute(select(PerformanceAuthorizationSnapshotPerson).where(PerformanceAuthorizationSnapshotPerson.snapshot_id == member_snapshot.source_snapshot_id))).scalars())
        people_by_employee = {person.employee_no: person for person in people}
        settings = dict(project.settings or {})
        flow_settings = dict(settings.get("flow_settings") or {})
        saved_times = dict(flow_settings.get("node_times") or {})
        created_ids: list[str] = []
        for index, source_node in enumerate(pending):
            node_id = str(source_node["node_id"])
            node_type = source_node.get("node_type")
            if node_type == "result_reconsideration":
                finals = [item for item in existing if ((item.config or {}).get("template") or {}).get("include_final_result")]
                if len(finals) != 1:
                    raise ProjectValidationError("项目冻结终评来源不唯一，不能补建复议节点")
                raw_node = calibration_template(source_node, (finals[0].config or {}).get("template") or {}, [])
            else:
                raw_node = resolve_self_summary_content(source_node, list(workflow.content_library or [])) if node_type in {"work_summary", "evaluation", "reviewer_360_invite", "reviewer_360_confirm"} else source_node
            raw_node = await hydrate_self_summary_template(raw_node, self.db) if node_type in {"work_summary", "evaluation", "result_reconsideration", "reviewer_360_invite", "reviewer_360_confirm"} else raw_node
            snapshot = PerformanceProjectNodeSnapshot(project_id=project.id, node_id=node_id, node_type=node_type, name=str(raw_node.get("name") or node_id), node_order=int(raw_node.get("order") or index + 1), config={"template": raw_node, "time": normalized_times[node_id]})
            self.db.add(snapshot)
            await self.db.flush()
            if node_type not in {"result_view", "result_reconsideration"}:
                for person in members:
                    handlers = _resolve_node_handlers(raw_node, person, people_by_employee)
                    for handler in sorted(handlers):
                        timing = normalized_times[node_id]
                        self.db.add(PerformanceNodeTask(project_id=project.id, cycle_ref=project.cycle_ref, member_snapshot_id=member_snapshot.id, node_snapshot_id=snapshot.id, target_employee_no=person.employee_no, handler_ref=str(handler), task_kind=node_type, available_at=_parse_time(timing.get("start_at")), due_at=_parse_time(timing.get("end_at") or timing.get("appeal_deadline")), status="pending"))
            saved_times[node_id] = normalized_times[node_id]
            created_ids.append(node_id)
        flow_settings["node_times"] = saved_times
        settings["flow_settings"] = flow_settings
        project.settings = settings
        self.audit.append_event(AuditEventInput(event_type="PERFORMANCE_PROJECT_WORKFLOW_NODES_BACKFILLED", cycle_ref=project.cycle_ref, actor_type=actor_type, actor_ref=_actor_ref(actor_id), subject_type="PERFORMANCE_PROJECT", subject_ref=project.project_ref, after_state={"node_ids": created_ids}))
        if commit:
            await self.db.commit()
            await self.db.refresh(project)
        return created_ids

    async def _sync_node_task_times(self, project: PerformanceProject, node_times: dict[str, dict]) -> None:
        """按最新 node_times 同步节点快照下任务行的可用/截止时间。

        中途调整流程节点时间后，flow_settings.node_times 已更新，但已建任务的
        available_at/due_at 仍是旧值，导致不同入口展示的截止时间不一致。
        本方法把该节点下全部任务（含已提交/已撤销）的窗口同步为新配置，
        保证「改配置即更新快照」、全链路一致。
        """
        nodes = (await self.db.execute(select(PerformanceProjectNodeSnapshot).where(PerformanceProjectNodeSnapshot.project_id == project.id))).scalars().all()
        for node in nodes:
            timing = node_times.get(node.node_id) or {}
            if not timing:
                continue
            tasks = (await self.db.execute(select(PerformanceNodeTask).where(
                PerformanceNodeTask.node_snapshot_id == node.id,
            ))).scalars().all()
            if not tasks:
                continue
            if node.node_type == "calibration":
                phase_times = timing.get("phase_times") or {}
                for task in tasks:
                    if not task.phase_id or task.phase_id not in phase_times:
                        continue
                    window = phase_times[task.phase_id]
                    task.available_at = _parse_time(window.get("start_at"))
                    task.due_at = _parse_time(window.get("end_at"))
                continue
            if node.node_type == "result_reconsideration":
                # 复议任务 available_at 是申请提交时刻（业务语义），仅同步截止时间
                end_at = _parse_time(timing.get("end_at") or timing.get("appeal_deadline"))
                for task in tasks:
                    task.due_at = end_at
                continue
            if node.node_type in {"result_view", "result_reconsideration"}:
                continue
            start_at = _parse_time(timing.get("start_at"))
            end_at = _parse_time(timing.get("end_at") or timing.get("appeal_deadline"))
            for task in tasks:
                task.available_at = start_at
                task.due_at = end_at

    async def copy_project(self, project: PerformanceProject, payload: dict[str, Any] | None = None, *, target_cycle_ref: str | None = None, actor_type: str, actor_id: int) -> PerformanceProject:
        cycle_ref = target_cycle_ref if target_cycle_ref is not None else project.cycle_ref
        if HISTORY_CYCLE_REF in (cycle_ref, project.cycle_ref):
            raise ProjectValidationError('历史归档项目只读')
        source_settings = deepcopy(project.settings or {})
        source_settings.pop("comparison_rules_snapshot", None)
        source_settings.pop("anonymous_360_snapshot", None)
        values = {
            **source_settings,
            "name": f"{project.name}（副本）"[:128],
            "description": project.description,
            **(payload or {}),
            "evaluator_rules": {"groups": []},
            "configuration_completed": False,
        }
        name, description, _, settings = self._validate_payload(values, source_settings)
        for node_settings in (settings["flow_settings"].get("node_settings") or {}).values():
            invite = node_settings.get("invite") or {}
            invite.pop("imported_default_invites", None)
            if cycle_ref != project.cycle_ref:
                invite.pop("limit_employee_types_enabled", None)
                invite.pop("limit_employee_types", None)
        await self.validate_template(cycle_ref, settings.get("template_id"))
        await self._validate_distribution_template_options(settings.get("template_id"), settings["flow_settings"])
        await self._validate_manual_opening_policy(settings["flow_settings"])
        admins = await resolve_admin_fields(self.db, cycle_ref, payload or {}, source=project, copying=True)
        copied = PerformanceProject(
            project_ref=f"project:{uuid4().hex}",
            cycle_ref=cycle_ref,
            name=name,
            description=description,
            **admins,
            settings=settings,
            status=PROJECT_STATUS_DRAFT,
            evaluated_count=0,
        )
        self.db.add(copied)
        await self.db.flush()
        self.audit.append_event(AuditEventInput(
            event_type="PERFORMANCE_PROJECT_COPIED",
            cycle_ref=cycle_ref,
            actor_type=actor_type,
            actor_ref=_actor_ref(actor_id),
            subject_type="PERFORMANCE_PROJECT",
            subject_ref=copied.project_ref,
            before_state=self.serialize(project),
            after_state=self.serialize(copied),
        ))
        await self.db.commit()
        await self.db.refresh(copied)
        return copied

    async def delete_project(self, project: PerformanceProject, *, actor_type: str, actor_id: int) -> None:
        if getattr(project, 'cycle_ref', None) == HISTORY_CYCLE_REF:
            raise ProjectValidationError('历史归档项目只读')
        if isinstance(project, PerformanceProject):
            await self.db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref).with_for_update())
            await self.db.refresh(project, with_for_update=True)
        if project.status == PROJECT_STATUS_STARTING:
            raise ProjectValidationError("项目启动中，暂不能删除项目")
        # 已启动项目同样允许删除（前端强确认「确认删除」后触发）；成员/节点快照与任务经 FK CASCADE 一并清理
        before = self.serialize(project)
        self.audit.append_event(AuditEventInput(
            event_type="PERFORMANCE_PROJECT_DELETED",
            cycle_ref=project.cycle_ref,
            actor_type=actor_type,
            actor_ref=_actor_ref(actor_id),
            subject_type="PERFORMANCE_PROJECT",
            subject_ref=project.project_ref,
            before_state=before,
        ))
        await self.db.delete(project)
        await self.db.commit()
