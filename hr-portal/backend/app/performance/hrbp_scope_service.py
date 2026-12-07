"""Live global HRBP visibility rules, independent of cycle snapshots."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.employee_roster_contract import (
    ORGANIZATION_FIELDS,
    employee_roster_table,
    normalize_employee_no,
    normalize_roster_text,
    require_employee_roster_columns,
)
from app.data.models import OrgNode
from app.performance.models import PerformanceHrbpPermission, PerformanceOtherPermissionSetting
from app.performance.snapshot_service import RosterAuthorizationInput, build_snapshot_people


class HrbpInvisibleCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: Literal["employee", "department", "directLeader"]
    operator: Literal["include", "exclude"]
    values: list[str] = Field(min_length=1, max_length=500)

    @field_validator("values")
    @classmethod
    def normalize_values(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("规则条件值不能为空")
        return list(dict.fromkeys(value.strip() for value in values))


class HrbpInvisibleRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conditions: list[HrbpInvisibleCondition] = Field(min_length=1, max_length=100)


def legacy_invisible_rules(refs) -> list[dict]:
    values = list(dict.fromkeys(str(ref).strip() for ref in (refs or []) if str(ref).strip()))
    return [{"conditions": [{"field": "employee", "operator": "include", "values": values}]}] if values else []


def setting_invisible_rules(setting) -> list[dict]:
    raw = getattr(setting, "hrbp_invisible_rules", None)
    if raw is None:
        return legacy_invisible_rules(setting.hrbp_invisible_people)
    return [HrbpInvisibleRule.model_validate(rule).model_dump() for rule in raw]


async def load_hrbp_roster_people(db: AsyncSession):
    table = employee_roster_table()
    columns = require_employee_roster_columns(table, ("employee_no", "display_name", "direct_supervisor", *ORGANIZATION_FIELDS))
    rows = (await db.execute(select(*(column.label(key) for key, column in columns.items())))).mappings().all()
    return build_snapshot_people(
        RosterAuthorizationInput(
            employee_no=normalize_employee_no(row["employee_no"]) or "",
            display_name=normalize_roster_text(row["display_name"]) or "",
            direct_supervisor_source_value=normalize_roster_text(row["direct_supervisor"]),
            **{field: normalize_roster_text(row[field]) for field in ORGANIZATION_FIELDS},
        )
        for row in rows
        if normalize_employee_no(row["employee_no"]) and normalize_roster_text(row["display_name"])
    )


def evaluate_hrbp_invisible_rules(rules: list[dict], people) -> set[str]:
    validated = [HrbpInvisibleRule.model_validate(rule) for rule in rules]

    def matches(person, condition):
        actual = {
            "employee": person.employee_no,
            "department": person.organization_ref,
            "directLeader": person.direct_supervisor_employee_no,
        }[condition.field]
        if condition.field == "department":
            included = bool(actual and any(actual == value or actual.startswith(f"{value}/") for value in condition.values))
        else:
            included = actual in condition.values
        return included if condition.operator == "include" else not included

    return {
        person.employee_no for person in people
        if any(all(matches(person, condition) for condition in rule.conditions) for rule in validated)
    }


def scope_department_managers(scopes, nodes, people) -> set[str]:
    scope_paths = {str(scope).strip("/") for scope in scopes}
    references = [node.manager for node in nodes if node.is_active and str(node.path or "").strip("/") in scope_paths and node.manager]
    by_no = {person.employee_no.casefold(): person.employee_no for person in people}
    by_name = {}
    for person in people:
        by_name.setdefault(person.display_name.casefold(), []).append(person.employee_no)
    result = set()
    for reference in references:
        key = str(reference).strip().casefold()
        if key in by_no:
            result.add(by_no[key])
        elif len(by_name.get(key, [])) == 1:
            result.add(by_name[key][0])
    return result


def member_in_hrbp_scope(member, permission):
    organization = str(member.organization_ref or "").strip()
    return (
        bool(organization)
        and member.employee_no not in (permission.invisible_people or [])
        and any(organization == scope or organization.startswith(f"{scope}/") for scope in permission.scope or [])
    )


async def load_cycle_hrbp_scopes(db, cycle_ref, employee_no=None):
    statement = select(PerformanceHrbpPermission).where(PerformanceHrbpPermission.cycle_ref == cycle_ref)
    if employee_no is not None:
        statement = statement.where(PerformanceHrbpPermission.hrbp_employee_no == employee_no)
    permissions = (await db.execute(statement)).scalars().all()
    hidden_by_scope = {}
    shared = {}
    result = []
    for permission in permissions:
        scopes = tuple(sorted(set(permission.scope or [])))
        if not scopes:
            continue
        if scopes not in hidden_by_scope:
            hidden_by_scope[scopes] = await global_hrbp_invisible_people(db, scopes=scopes, shared=shared)
        result.append((permission, hidden_by_scope[scopes]))
    return result


def matching_hrbp_employee_nos(member, scopes):
    return {
        permission.hrbp_employee_no for permission, hidden in scopes
        if member.employee_no not in hidden and member_in_hrbp_scope(member, permission)
    }


async def global_hrbp_invisible_people(db: AsyncSession, *, scopes=(), shared=None) -> set[str]:
    # Legacy test doubles without get represent an unconfigured singleton only.
    if not hasattr(db, "get"):
        return set()
    shared = {} if shared is None else shared
    if "setting" not in shared:
        shared["setting"] = await db.get(PerformanceOtherPermissionSetting, 1)
    setting = shared["setting"]
    if setting is None:
        return set()
    raw_rules = getattr(setting, "hrbp_invisible_rules", None)
    hide_managers = bool(getattr(setting, "hrbp_invisible_scope_enabled", False) and scopes)
    if "hidden" not in shared:
        if raw_rules:
            shared["people"] = await load_hrbp_roster_people(db)
            shared["hidden"] = evaluate_hrbp_invisible_rules(setting_invisible_rules(setting), shared["people"])
        elif raw_rules is None:
            shared["hidden"] = {str(ref).strip() for ref in (getattr(setting, "hrbp_invisible_people", None) or []) if str(ref).strip()}
        else:
            shared["hidden"] = set()
    result = set(shared["hidden"])
    if hide_managers:
        if "people" not in shared:
            shared["people"] = await load_hrbp_roster_people(db)
        nodes = (await db.execute(select(OrgNode).where(
            OrgNode.is_active.is_(True),
            func.btrim(OrgNode.path, "/").in_([str(scope).strip("/") for scope in scopes]),
        ))).scalars().all()
        result |= scope_department_managers(scopes, nodes, shared["people"])
    return result
