"""Object-scoped manual focus group membership maintenance.

详情管理页成员列表 / 变更记录（REA 对齐飞书人员组管理详情页）：
- 成员列表列：姓名 / 直属上级 / 一级部门 / 末级部门 / 序列 / 添加人 / 添加时间 / 操作
- 变更记录列：操作人 / 操作类型 / 操作条件 / 变更人员数 / 操作时间
- 数据源：周期授权快照 person（画像字段）+ performance_audit_events 的
  PERFORMANCE_FOCUS_GROUP_MEMBERS_UPDATED 事件（操作人 / 操作时间 / 新增移除 diff）
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.data.employee_roster_contract import format_job_sequence, organization_leaf
from app.performance.member_identity_service import hydrate_avatar_rows
from app.performance.self_exclusion import excluded_employee_nos
from app.performance.auth_context import PerformanceAccessContext, get_performance_access_context
from app.performance.authorization_service import (
    AuditEventInput, PerformanceAuditService, PerformanceObjectAuthorizationDenied, PerformanceObjectAuthorizationService,
    is_unscoped_focus_group_cycle_admin,
)
from app.performance.feature_authorization import PerformanceFeatureAuthorizationService
from app.performance.models import (
    PerformanceAuditEvent,
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceCycle,
    PerformanceFocusGroup,
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    SUBJECT_TYPE_PORTAL_USER,
    SUBJECT_TYPE_SYSTEM_ACCOUNT,
    SYSTEM_ACCOUNT_TYPE_ADMIN,
)

router = APIRouter(prefix="/performance/cycles", tags=["performance-focus-group-members"])

MEMBERS_UPDATED_EVENT = "PERFORMANCE_FOCUS_GROUP_MEMBERS_UPDATED"


async def _snapshot_people(db: AsyncSession, cycle_ref: str) -> list[PerformanceAuthorizationSnapshotPerson]:
    snapshot = await db.scalar(select(PerformanceAuthorizationSnapshot).where(
        PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref,
    ))
    if snapshot is None:
        return []
    return list((await db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
        PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id,
    ))).scalars().all())


async def _actor_names(db, events, snapshot_people):
    from app.users.models import User

    names = {("EMPLOYEE", person.employee_no): person.display_name for person in snapshot_people}
    user_ids = {int(event.actor_ref) for event in events if event.actor_type == SUBJECT_TYPE_PORTAL_USER
                and event.actor_ref.isascii() and event.actor_ref.isdecimal()}
    if user_ids:
        users = (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        names.update({(SUBJECT_TYPE_PORTAL_USER, str(user.id)): user.display_name for user in users})
    return names


class FocusGroupMembersPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_nos: list[str] = Field(max_length=10000)


async def _cycle(db, cycle_id):
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(404, "周期不存在")
    return cycle


async def _scope(db, context, cycle, group):
    try:
        if context.management_role is not None:
            actor, people, scopes = await PerformanceObjectAuthorizationService(db).resolve_managed_focus_group_scopes(
                context, cycle=cycle, groups=[group],
            )
            scope = scopes.get(group.id)
            if scope is None:
                raise PerformanceObjectAuthorizationDenied("无权维护该人员组成员")
            return actor, [person for no, person in people.items() if no in scope.employee_nos]
        return await PerformanceFeatureAuthorizationService(db).resolve_focus_group_member_scope(
            context, cycle_ref=cycle.cycle_ref, group=group,
        )
    except PerformanceObjectAuthorizationDenied as exc:
        raise HTTPException(403, str(exc)) from exc


async def _visible_nos(db, context, cycle, group, snapshot_people):
    if is_unscoped_focus_group_cycle_admin(context) or _is_unscoped_standalone_cycle_admin(context):
        excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
        return ({person.employee_no for person in snapshot_people} | set(group.employee_nos or [])) - excluded
    _, people = await _scope(db, context, cycle, group)
    return {person.employee_no for person in people}


def _member_profile(person, names):
    organization_ref = person.organization_ref if person else None
    path = [segment.strip() for segment in (organization_ref or "").split("/") if segment.strip()]
    return {
        "organization_ref": organization_ref,
        "department": person.department if person else None,
        "department_2": person.department_2 if person else None,
        "leaf_department": path[-1] if path else organization_leaf(person),
        "direct_supervisor_name": names.get(person.direct_supervisor_employee_no) if person else None,
        "job_family": person.job_family if person else None,
        "job_category": person.job_category if person else None,
        "job_sequence": format_job_sequence(person.job_family, person.job_category) if person else None,
    }


def _is_unscoped_standalone_cycle_admin(context):
    return (
        context.subject_type == SUBJECT_TYPE_SYSTEM_ACCOUNT
        and context.account_type == SYSTEM_ACCOUNT_TYPE_ADMIN
        and context.management_role is None
        and "performance.cycles.manage" in context.permission_codes
    )


def _can_remove_rule_group_members(context, group):
    return group.tab == "semester" and group.scope_setting_mode != 1 and (
        is_unscoped_focus_group_cycle_admin(context) or _is_unscoped_standalone_cycle_admin(context)
    )


def _members(group, people, added_by, *, visible_employee_nos=None):
    people_by_no = {person.employee_no: person for person in people}
    names = {person.employee_no: person.display_name for person in people}
    member_nos = [value for value in (group.employee_nos or [])
                  if visible_employee_nos is None or value in visible_employee_nos]
    member_rows = []
    for value in member_nos:
        person = people_by_no.get(value)
        info = added_by.get(value, {})
        member_rows.append({
            **_member_profile(person, names),
            "value": value,
            "label": person.display_name if person else value,
            "sub_label": " · ".join(item for item in (value, person.organization_ref or person.department) if item) if person else value,
            "email": None,
            "display_name": person.display_name if person else value,
            "direct_supervisor_employee_no": person.direct_supervisor_employee_no if person else None,
            "department_5": person.department_5 if person else None,
            "added_by": info.get("added_by"),
            "added_at": info.get("added_at"),
        })
    return {"group_id": group.id, "employee_nos": member_nos, "people": member_rows}


async def _group(db, cycle, group_id, *, lock=False, require_manual=True):
    statement = select(PerformanceFocusGroup).where(
        PerformanceFocusGroup.id == group_id, PerformanceFocusGroup.cycle_ref == cycle.cycle_ref,
    )
    if lock:
        statement = statement.with_for_update().execution_options(populate_existing=True)
    group = await db.scalar(statement)
    if group is None:
        raise HTTPException(404, "人员组不存在")
    if require_manual and group.scope_setting_mode != 1:
        raise HTTPException(409, "该人员组不允许手动维护成员")
    return group


async def _member_added_by(db, cycle, group, snapshot_people) -> dict[str, dict[str, Any]]:
    """成员最近一次「新增」的操作人/时间。老成员无事件 → 缺失（前端显示 --）。

    按事件倒序遍历，取每个成员最后一次出现在「新增集合」的事件；一次事件同批加入的成员共用一个
    操作人/时间。返回 {employee_no: {added_by: str, added_at: str(iso)}}。
    """
    events = list((await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == cycle.cycle_ref,
        PerformanceAuditEvent.event_type == MEMBERS_UPDATED_EVENT,
        PerformanceAuditEvent.subject_type == "PERFORMANCE_FOCUS_GROUP",
        PerformanceAuditEvent.subject_ref == str(group.id),
    ).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc()))).scalars().all())
    if not events:
        return {}
    actor_names = await _actor_names(db, events, snapshot_people)
    result: dict[str, dict[str, Any]] = {}
    for event in events:
        before = set(event.before_state.get("employee_nos") or [])
        after = set(event.after_state.get("employee_nos") or [])
        added = after - before
        if not added:
            continue
        actor_name = actor_names.get((event.actor_type, event.actor_ref)) or event.actor_ref
        for employee_no in added:
            if employee_no not in result:
                result[employee_no] = {
                    "added_by": actor_name,
                    "added_by_ref": str(event.actor_ref),
                    "added_by_type": event.actor_type,
                    "added_at": event.event_at.replace(tzinfo=UTC).isoformat() if event.event_at.tzinfo is None else event.event_at.isoformat(),
                }
    return result


async def _change_events(db: AsyncSession, cycle: PerformanceCycle, group: PerformanceFocusGroup, limit: int, offset: int, allowed_nos):
    statement = select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == cycle.cycle_ref,
        PerformanceAuditEvent.event_type == MEMBERS_UPDATED_EVENT,
        PerformanceAuditEvent.subject_type == "PERFORMANCE_FOCUS_GROUP",
        PerformanceAuditEvent.subject_ref == str(group.id),
    ).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc())
    events = [event for event in (await db.execute(statement)).scalars().all()
              if allowed_nos & (set(event.before_state.get("employee_nos") or []) ^ set(event.after_state.get("employee_nos") or []))]
    return len(events), events[offset:offset + limit]


@router.get("/{cycle_id}/focus-groups/{group_id}/change-log")
async def get_focus_group_change_log(
    cycle_id: int,
    group_id: int,
    current: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 10,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    """变更记录（对齐飞书 change_log/show）：一次成员变更事件 diff 成「新增」「移除」两条记录。

    - 操作类型：新增 / 移除
    - 操作条件：仅移除显示被移除成员姓名（逗号分隔）；新增为空
    - 变更人员数：本记录涉及人数；前端点开用 people/change-people 快照接口
    - 操作人/操作时间：审计事件 actor + event_at
    """
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, require_manual=False)
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    allowed_nos = await _visible_nos(db, context, cycle, group, snapshot_people)
    if not allowed_nos:
        return {"total": 0, "items": []}
    total, events = await _change_events(db, cycle, group, size, (current - 1) * size, allowed_nos)
    names = {person.employee_no: person.display_name for person in snapshot_people}
    actor_names = await _actor_names(db, events, snapshot_people)
    items = []
    for event in events:
        before = set(event.before_state.get("employee_nos") or [])
        after = set(event.after_state.get("employee_nos") or [])
        before &= allowed_nos
        after &= allowed_nos
        added = sorted(after - before)
        removed = sorted(before - after)
        operator = actor_names.get((event.actor_type, event.actor_ref)) or event.actor_ref
        event_at = event.event_at.replace(tzinfo=UTC) if event.event_at.tzinfo is None else event.event_at
        changed_at = event_at.isoformat()
        if added:
            items.append({
                "id": f"{event.id}-add",
                "event_id": event.id,
                "operator": operator,
                "change_type": "新增",
                "condition": "",
                "user_ids": added,
                "count": len(added),
                "changed_at": changed_at,
            })
        if removed:
            items.append({
                "id": f"{event.id}-remove",
                "event_id": event.id,
                "operator": operator,
                "change_type": "移除",
                "condition": "、".join(names.get(value, value) for value in removed),
                "user_ids": removed,
                "count": len(removed),
                "changed_at": changed_at,
            })
    return {"total": total, "items": items}


def _change_people_items(snapshot_people, employee_nos):
    by_no = {person.employee_no: person for person in snapshot_people}
    names = {person.employee_no: person.display_name for person in snapshot_people}
    return [
        {
            **_member_profile(person, names),
            "employee_no": person.employee_no,
            "display_name": person.display_name,
        }
        for employee_no in employee_nos if (person := by_no.get(employee_no)) is not None
    ]


@router.get("/{cycle_id}/focus-groups/{group_id}/change-log/{event_id}/people")
async def get_focus_group_change_people(
    cycle_id: int,
    group_id: int,
    event_id: int,
    user_ids: str = Query(...),
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    current: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 10,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    employee_no: Annotated[str | None, Query(max_length=128)] = None,
    person_keyword: Annotated[str | None, Query(max_length=100)] = None,
):
    """返回该变更记录人员的快照画像，支持筛选和分页。"""
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, require_manual=False)
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    allowed_nos = await _visible_nos(db, context, cycle, group, snapshot_people)
    event = await db.get(PerformanceAuditEvent, event_id)
    if (event is None or event.cycle_ref != cycle.cycle_ref or event.event_type != MEMBERS_UPDATED_EVENT
            or event.subject_type != "PERFORMANCE_FOCUS_GROUP" or event.subject_ref != str(group.id)):
        raise HTTPException(404, "人员组变更记录不存在")
    changed_nos = set(event.before_state.get("employee_nos") or []) ^ set(event.after_state.get("employee_nos") or [])
    if not changed_nos & allowed_nos:
        raise HTTPException(404, "人员组变更记录不存在")
    employee_nos = [value for value in dict.fromkeys(user_ids.split(",")) if value in changed_nos
                    and value in allowed_nos and (not employee_no or value == employee_no)]
    items = _change_people_items(snapshot_people, employee_nos)
    if keyword:
        fields = ("employee_no", "display_name", "direct_supervisor_name", "organization_ref",
                  "department", "department_2", "job_sequence", "leaf_department")
        items = [item for item in items if keyword in " ".join(item[field] for field in fields if item[field])]
    if person_keyword and (needle := person_keyword.strip().casefold()):
        items = [item for item in items if needle in item["display_name"].casefold() or needle in item["employee_no"].casefold()]
    page_items = items[(current - 1) * size: current * size]
    if person_keyword:
        await hydrate_avatar_rows(db, page_items)
    return {"total": len(items), "items": page_items}


MEMBER_FILTER_LIST_KEYS = ("leaderIds", "departmentIds", "categoryIds", "operator_ids")


def _invalid_member_filters() -> None:
    raise HTTPException(422, "INVALID_MEMBER_FILTERS")


def _parse_member_filters(raw: str | None) -> dict[str, Any]:
    """解析飞书 emp_list 的 filters 契约（仅允许已实测的 6 个键）。"""
    if raw is None:
        return {}
    if not isinstance(raw, str) or len(raw) > 65536:
        _invalid_member_filters()
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        _invalid_member_filters()
    if not isinstance(data, dict) or set(data) - {*MEMBER_FILTER_LIST_KEYS, "start_time", "end_time"}:
        _invalid_member_filters()
    parsed: dict[str, Any] = {}
    for key in MEMBER_FILTER_LIST_KEYS:
        value = data.get(key)
        if value is None:
            continue
        if not isinstance(value, list) or len(value) > 100:
            _invalid_member_filters()
        if any(not isinstance(item, str) or not item.strip() or len(item) > 1536 for item in value):
            _invalid_member_filters()
        if value:
            parsed[key] = [item.strip() for item in value]
    for key in ("start_time", "end_time"):
        value = data.get(key)
        if value is None:
            continue
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            _invalid_member_filters()
        parsed[key] = value
    return parsed


def _matches_department(person: dict[str, Any], values: list[str]) -> bool:
    """部门按快照 organization_ref 路径口径匹配（选中父级包含子级）。"""
    ref = str(person.get("organization_ref") or "")
    return any(ref == value or ref.startswith(f"{value}/") for value in values)


def _matches_category(person: dict[str, Any], values: list[str]) -> bool:
    """序列按快照 job_family/job_category 口径匹配；选中族包含其下全部类。"""
    family = str(person.get("job_family") or "")
    category = str(person.get("job_category") or "")
    for value in values:
        parts = [part for part in value.split("/") if part]
        if not parts or family != parts[0]:
            continue
        if len(parts) == 1 or category == parts[1]:
            return True
    return False


def _parse_added_at(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed


@router.get("/{cycle_id}/focus-groups/{group_id}/filter-people")
async def search_focus_group_filter_people(
    cycle_id: int, group_id: int, field: Literal["leaderIds", "operator_ids"],
    keyword: Annotated[str, Query(min_length=1, max_length=128)],
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, require_manual=False)
    people = await _snapshot_people(db, cycle.cycle_ref)
    visible = set(group.employee_nos or []) & await _visible_nos(db, context, cycle, group, people)
    query = keyword.strip().casefold()
    if not visible or not query:
        return []
    if field == "leaderIds":
        refs = {p.direct_supervisor_employee_no for p in people if p.employee_no in visible}
    else:
        added = await _member_added_by(db, cycle, group, people)
        actors = {(info["added_by_type"], info["added_by_ref"]) for no, info in added.items() if no in visible}
        refs = {p.employee_no for p in people if ("EMPLOYEE", p.employee_no) in actors or (
            p.portal_user_id is not None and (SUBJECT_TYPE_PORTAL_USER, str(p.portal_user_id)) in actors)}
    result = [{"value": p.employee_no, "label": p.display_name} for p in people
              if p.employee_no in refs and query in f"{p.employee_no} {p.display_name}".casefold()][:50]
    await hydrate_avatar_rows(db, result, id_field="value")
    return result


@router.get("/{cycle_id}/focus-groups/{group_id}/members")
async def get_focus_group_members(
    cycle_id: int, group_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    current: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=0, le=1000)] = 0,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    filters: Annotated[str | None, Query(max_length=65536)] = None,
    employee_no: Annotated[str | None, Query(max_length=128)] = None,
    person_keyword: Annotated[str | None, Query(max_length=100)] = None,
):
    """成员列表（对齐飞书 emp_list：分页 + 搜索 + total）。

    - 缺省 size=0 = 全量返回（兼容后台详情页既有调用，行为不变）
    - keyword 对姓名 / 工号 / 直属上级 / 部门 / 序列 模糊过滤（与变更记录展开同语义）
    - employee_nos 为权限范围内的组内成员，不随搜索或分页截断
    """
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, require_manual=False)
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    visible_employee_nos = await _visible_nos(db, context, cycle, group, snapshot_people)
    added_by = await _member_added_by(db, cycle, group, snapshot_people)
    result = _members(group, snapshot_people, added_by, visible_employee_nos=visible_employee_nos)
    if keyword:
        keyword_cf = keyword.casefold()
        result["people"] = [person for person in result["people"] if keyword_cf in " ".join(
            value for value in (
                person.get("display_name"), person.get("value"),
                person.get("direct_supervisor_name"), person.get("department"),
                person.get("department_2"), person.get("department_5"),
                person.get("job_sequence"), person.get("leaf_department"),
            ) if value
        ).casefold()]
    if employee_no:
        result["people"] = [person for person in result["people"] if person["value"] == employee_no]
    if person_keyword and (needle := person_keyword.strip().casefold()):
        result["people"] = [person for person in result["people"] if needle in person["display_name"].casefold() or needle in person["value"].casefold()]
    member_filters = _parse_member_filters(filters)
    if member_filters:
        leader_set = set(member_filters.get("leaderIds") or [])
        department_values = member_filters.get("departmentIds") or []
        category_values = member_filters.get("categoryIds") or []
        operator_values = member_filters.get("operator_ids") or []
        operator_refs = {("EMPLOYEE", value) for value in operator_values}
        if operator_values:
            operator_refs.update((SUBJECT_TYPE_PORTAL_USER, str(person.portal_user_id)) for person in snapshot_people
                                 if person.employee_no in operator_values and person.portal_user_id is not None)
        start_at = datetime.fromtimestamp(member_filters["start_time"] / 1000, UTC) if "start_time" in member_filters else None
        end_at = datetime.fromtimestamp(member_filters["end_time"] / 1000, UTC) if "end_time" in member_filters else None

        def keep(person: dict[str, Any]) -> bool:
            if leader_set and person.get("direct_supervisor_employee_no") not in leader_set:
                return False
            if department_values and not _matches_department(person, department_values):
                return False
            if category_values and not _matches_category(person, category_values):
                return False
            info = added_by.get(person["value"]) or {}
            if operator_values and (info.get("added_by_type"), info.get("added_by_ref")) not in operator_refs:
                return False
            if start_at is not None or end_at is not None:
                added_at = _parse_added_at(info.get("added_at"))
                if added_at is None:
                    return False
                if start_at is not None and added_at < start_at:
                    return False
                if end_at is not None and added_at > end_at:
                    return False
            return True

        result["people"] = [person for person in result["people"] if keep(person)]
    result["total"] = len(result["people"])
    if size:
        result["people"] = result["people"][(current - 1) * size: current * size]
    eligible = {person.employee_no for person in snapshot_people}
    await hydrate_avatar_rows(db, (person for person in result["people"] if person["value"] in eligible), id_field="value")
    return result


def _audit_member_update(db, cycle, group, before, actor_type, actor_ref):
    group.updated_by_type = actor_type
    group.updated_by_ref = actor_ref
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type=MEMBERS_UPDATED_EVENT, cycle_ref=cycle.cycle_ref,
        actor_type=actor_type, actor_ref=actor_ref,
        subject_type="PERFORMANCE_FOCUS_GROUP", subject_ref=str(group.id),
        before_state={"employee_nos": before}, after_state={"employee_nos": group.employee_nos},
    ))


async def _project_member_candidates(db, group, requested):
    bound = {str(value) for value in (group.activity_ids or [])}
    if group.project_ref:
        bound.add(str(group.project_ref))
    if not bound:
        return set()
    project = PerformanceProject
    snapshot = PerformanceProjectMemberSnapshot
    member = PerformanceProjectMember
    latest = select(snapshot.id).where(
        snapshot.project_id == project.id, snapshot.cycle_ref == project.cycle_ref,
    ).order_by(snapshot.snapshot_version.desc()).limit(1).correlate(project).scalar_subquery()
    snapshots = select(latest).where(
        project.cycle_ref == group.cycle_ref,
        or_(cast(project.id, String).in_(bound), project.project_ref.in_(bound)),
    )
    return set((await db.execute(select(member.employee_no).where(
        member.snapshot_id.in_(snapshots), member.employee_no.in_(requested),
    ))).scalars().all())


async def _restrict_append_candidates(db, group, actor, candidates):
    if candidates and group.tab == "project" and actor.actor_type == SUBJECT_TYPE_PORTAL_USER:
        return await _project_member_candidates(db, group, candidates)
    return candidates


async def resolve_focus_group_append_candidates(db, context, cycle, group_id, candidates: set[str]) -> set[str]:
    group = await _group(db, cycle, group_id)
    actor, people = await _scope(db, context, cycle, group)
    return await _restrict_append_candidates(db, group, actor, candidates.intersection(person.employee_no for person in people))


@router.get("/{cycle_id}/focus-groups/{group_id}/member-candidates")
async def search_focus_group_member_candidates(
    cycle_id: int, group_id: int,
    keyword: Annotated[str, Query(min_length=1, max_length=100)],
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id)
    actor, people = await _scope(db, context, cycle, group)
    query = keyword.strip().casefold()
    if not query:
        return []
    existing = set(group.employee_nos or [])
    matches = [person for person in people if person.employee_no not in existing and (
        query in person.display_name.casefold() or query in person.employee_no.casefold()
    )]
    eligible = await _restrict_append_candidates(db, group, actor, {person.employee_no for person in matches})
    result = [{
        "value": person.employee_no,
        "label": person.display_name,
        "sub_label": " · ".join(filter(None, (person.employee_no, person.organization_ref or person.department))),
    } for person in matches if person.employee_no in eligible][:50]
    await hydrate_avatar_rows(db, result, id_field="value")
    return result


@router.post("/{cycle_id}/focus-groups/{group_id}/members")
async def append_focus_group_members(
    cycle_id: int, group_id: int, payload: FocusGroupMembersPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, lock=True)
    actor, people = await _scope(db, context, cycle, group)
    requested = list(dict.fromkeys(value.strip() for value in payload.employee_nos))
    scoped_employee_nos = {person.employee_no for person in people}
    allowed = await _restrict_append_candidates(db, group, actor, scoped_employee_nos.intersection(requested))
    if any(value not in allowed for value in requested):
        raise HTTPException(403, "包含无权维护的成员")

    before = list(group.employee_nos or [])
    existing = set(before)
    added = [value for value in requested if value not in existing]
    if added:
        group.employee_nos = before + added
        _audit_member_update(db, cycle, group, before, actor.actor_type, actor.actor_ref)
        await db.flush()
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    added_by = await _member_added_by(db, cycle, group, snapshot_people)
    visible_employee_nos = scoped_employee_nos
    if is_unscoped_focus_group_cycle_admin(context):
        visible_employee_nos = set(group.employee_nos) - await excluded_employee_nos(db, context, cycle.cycle_ref)
    result = _members(group, snapshot_people, added_by, visible_employee_nos=visible_employee_nos)
    if added:
        await db.commit()
    return {**result, "added_count": len(added)}


@router.delete("/{cycle_id}/focus-groups/{group_id}/members", status_code=204)
async def remove_focus_group_member(
    cycle_id: int, group_id: int,
    employee_no: Annotated[str, Query(pattern=r"\S")],
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, lock=True, require_manual=False)
    employee_no = employee_no.strip()
    if employee_no in await excluded_employee_nos(db, context, cycle.cycle_ref):
        raise HTTPException(403, "包含无权维护的成员")
    if group.scope_setting_mode == 1:
        actor, people = await _scope(db, context, cycle, group)
        if not any(person.employee_no == employee_no for person in people):
            raise HTTPException(403, "包含无权维护的成员")
        actor_type, actor_ref = actor.actor_type, actor.actor_ref
    else:
        if not _can_remove_rule_group_members(context, group):
            raise HTTPException(403, "该人员组不允许手动维护成员")
        actor_type, actor_ref = context.subject_type, str(context.subject_id)
    before = list(group.employee_nos or [])
    if employee_no in before:
        group.employee_nos = [value for value in before if value != employee_no]
        _audit_member_update(db, cycle, group, before, actor_type, actor_ref)
        await db.commit()
    return Response(status_code=204)


@router.patch("/{cycle_id}/focus-groups/{group_id}/members")
async def update_focus_group_members(
    cycle_id: int, group_id: int, payload: FocusGroupMembersPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, lock=True, require_manual=False)
    requested = list(dict.fromkeys(value.strip() for value in payload.employee_nos))
    requested_set = set(requested)
    before = list(group.employee_nos or [])
    existing = set(before)
    admin = is_unscoped_focus_group_cycle_admin(context)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    if not excluded.isdisjoint(requested):
        raise HTTPException(403, "包含无权维护的成员")
    visible_employee_nos = requested_set | (existing - excluded)
    if group.scope_setting_mode == 1:
        actor, people = await _scope(db, context, cycle, group)
        allowed = {person.employee_no for person in people}
        if requested_set - (allowed | existing if admin else allowed):
            raise HTTPException(403, "包含无权维护的成员")
        added = requested_set - existing
        if added != await _restrict_append_candidates(db, group, actor, added):
            raise HTTPException(403, "包含无权维护的成员")
        retained = [value for value in before if value not in allowed and value not in requested_set]
        group.employee_nos = list(dict.fromkeys(retained + requested))
        if not admin:
            visible_employee_nos = allowed
        actor_type, actor_ref = actor.actor_type, actor.actor_ref
    else:
        if not _can_remove_rule_group_members(context, group):
            raise HTTPException(403, "该人员组不允许手动维护成员")
        if requested_set - existing:
            raise HTTPException(403, "规则维护的周期级人员组仅允许移除成员")
        group.employee_nos = [value for value in before if value in excluded] + requested
        actor_type, actor_ref = context.subject_type, str(context.subject_id)
    _audit_member_update(db, cycle, group, before, actor_type, actor_ref)
    await db.flush()
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    added_by = await _member_added_by(db, cycle, group, snapshot_people)
    result = _members(group, snapshot_people, added_by, visible_employee_nos=visible_employee_nos)
    await db.commit()
    return result
