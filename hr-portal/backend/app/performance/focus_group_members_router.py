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
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import String, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.performance.member_identity_service import hydrate_avatar_rows
from app.data.employee_roster_contract import format_job_sequence
from app.performance.auth_context import PerformanceAccessContext, get_performance_access_context
from app.performance.authorization_service import (
    AuditEventInput, PerformanceAuditService, PerformanceObjectAuthorizationDenied, PerformanceObjectAuthorizationService,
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


async def _actor_names(db: AsyncSession, cycle_ref: str, refs: list[str]) -> dict[str, str]:
    """操作人姓名解析：PORTAL_USER actor_ref 为 user id；EMPLOYEE 为 employee_no。"""
    from app.users.models import User

    names: dict[str, str] = {}
    user_ids = [int(value) for value in refs if str(value).isdigit()]
    if user_ids:
        users = (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()
        names.update({str(user.id): user.display_name for user in users})
    remaining = [value for value in refs if value not in names]
    if remaining:
        snapshot_people = await _snapshot_people(db, cycle_ref)
        names.update({person.employee_no: person.display_name for person in snapshot_people if person.employee_no in remaining})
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
        if context.management_role:
            actor, people, scopes = await PerformanceObjectAuthorizationService(db).resolve_managed_focus_group_scopes(
                context, cycle=cycle, groups=[group],
            )
            if group.id not in scopes:
                raise PerformanceObjectAuthorizationDenied("无权维护该人员组成员")
            return actor, [person for no, person in people.items() if no in scopes[group.id].employee_nos]
        return await PerformanceFeatureAuthorizationService(db).resolve_focus_group_member_scope(
            context, cycle_ref=cycle.cycle_ref, group=group,
        )
    except PerformanceObjectAuthorizationDenied as exc:
        raise HTTPException(403, str(exc)) from exc


def _is_cycle_admin(context):
    return (
        not context.management_role and context.subject_type == SUBJECT_TYPE_PORTAL_USER
        and "performance.cycles.manage" in context.permission_codes
    )


def _members(group, people, name_source=None, *, visible_employee_nos=None):
    """成员列表 payload：按组内 employee_nos 逐人返回。

    people 为快照全量人（name_source 同用于直属上级姓名解析）；快照有画像的成员给完整画像，
    组内但不在快照的成员兜底最小画像（保证详情人数与列表 employee_nos.length 一致）。
    """
    people_by_no = {person.employee_no: person for person in (name_source or people)}
    member_nos = []
    member_rows = []
    for value in group.employee_nos or []:
        if visible_employee_nos is not None and value not in visible_employee_nos:
            continue
        member_nos.append(value)
        person = people_by_no.get(value)
        member_rows.append({
            "value": value,
            "label": person.display_name if person else value,
            "sub_label": " · ".join(item for item in (value, person.organization_ref or person.department) if item) if person else value,
            "department": person.department if person else None,
            "organization_ref": person.organization_ref if person else None,
            "email": None,
            "display_name": person.display_name if person else value,
            "direct_supervisor_employee_no": person.direct_supervisor_employee_no if person else None,
            "direct_supervisor_name": (people_by_no[person.direct_supervisor_employee_no].display_name
                if person and person.direct_supervisor_employee_no in people_by_no else None),
            "department_2": person.department_2 if person else None,
            "department_5": person.department_5 if person else None,
            "job_family": person.job_family if person else None,
            "job_category": person.job_category if person else None,
            "job_sequence": format_job_sequence(person.job_family, person.job_category) if person else None,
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


async def _member_added_by(db: AsyncSession, cycle: PerformanceCycle, group: PerformanceFocusGroup) -> dict[str, dict[str, Any]]:
    """成员最近一次「新增」的操作人/时间。老成员无事件 → 缺失（前端显示 --）。

    按事件倒序遍历，取每个成员最后一次出现在「新增集合」的事件；一次事件同批加入的成员共用一个
    操作人/时间。返回 {employee_no: {added_by: str, added_at: str(iso)}}。
    """
    events = list((await db.execute(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == cycle.cycle_ref,
        PerformanceAuditEvent.event_type == MEMBERS_UPDATED_EVENT,
        PerformanceAuditEvent.subject_type == "PERFORMANCE_FOCUS_GROUP",
        PerformanceAuditEvent.subject_ref == str(group.id),
    ).order_by(PerformanceAuditEvent.event_at.desc()))).scalars().all())
    if not events:
        return {}
    actor_refs = list(dict.fromkeys(event.actor_ref for event in events))
    actor_names = await _actor_names(db, cycle.cycle_ref, actor_refs)
    result: dict[str, dict[str, Any]] = {}
    for event in events:
        before = set(event.before_state.get("employee_nos") or [])
        after = set(event.after_state.get("employee_nos") or [])
        added = after - before
        if not added:
            continue
        actor_name = actor_names.get(event.actor_ref) or str(event.actor_ref)
        for employee_no in added:
            if employee_no not in result:
                result[employee_no] = {
                    "added_by": actor_name,
                    "added_by_ref": str(event.actor_ref),
                    "added_at": event.event_at.replace(tzinfo=UTC).isoformat() if event.event_at.tzinfo is None else event.event_at.isoformat(),
                }
    return result


async def _change_events(db: AsyncSession, cycle: PerformanceCycle, group: PerformanceFocusGroup, limit: int, offset: int):
    statement = select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == cycle.cycle_ref,
        PerformanceAuditEvent.event_type == MEMBERS_UPDATED_EVENT,
        PerformanceAuditEvent.subject_type == "PERFORMANCE_FOCUS_GROUP",
        PerformanceAuditEvent.subject_ref == str(group.id),
    ).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc())
    total = len((await db.execute(statement)) .scalars().all())
    events = list((await db.execute(statement.offset(offset).limit(limit))).scalars().all())
    return total, events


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
    total, events = await _change_events(db, cycle, group, size, (current - 1) * size)
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    names = {person.employee_no: person.display_name for person in snapshot_people}
    actor_names = await _actor_names(db, cycle.cycle_ref, [event.actor_ref for event in events])
    items = []
    for event in events:
        before = set(event.before_state.get("employee_nos") or [])
        after = set(event.after_state.get("employee_nos") or [])
        added = sorted(after - before)
        removed = sorted(before - after)
        operator = actor_names.get(event.actor_ref) or str(event.actor_ref)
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
    """快照画像 → 人员列表行（姓名 / 直属上级 / 一级部门 / 末级部门 / 序列）。

    organization_ref 为部门路径（/ 分隔），前端 leaf_department 从末段计算末级部门，
    与 PerformancePeopleListPanel 的取数实现复用同一字段；一级部门读 department 物理列，
    序列复用 format_job_sequence（与绩效评估「上级评估」成员列表同逻辑，职位族-职位类）。
    """
    by_no = {person.employee_no: person for person in snapshot_people}
    names = {person.employee_no: person.display_name for person in snapshot_people}
    items = []
    for employee_no in employee_nos:
        person = by_no.get(employee_no)
        if person is None:
            continue
        items.append({
            "employee_no": person.employee_no,
            "display_name": person.display_name,
            "direct_supervisor_name": names.get(person.direct_supervisor_employee_no) if person.direct_supervisor_employee_no else None,
            "organization_ref": person.organization_ref,
            "department": person.department,
            "department_2": person.department_2,
            "job_family": person.job_family,
            "job_category": person.job_category,
            "job_sequence": format_job_sequence(person.job_family, person.job_category),
        })
    return items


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
):
    """变更人员数展开弹窗的数据（对齐飞书 snapshot/simple 员工快照）。

    user_ids 为逗号分隔员工编号（前端点击记录时回传本记录的 user_ids），返回当前快照画像：
    姓名 / 直属上级 / 一级部门 / 末级部门 / 序列。
    支持可选 current/size 分页与 keyword 搜索（姓名 / 工号 / 直属上级 / 部门 / 序列），
    缺省按调用方传参行为不变（size 上限 100 覆盖旧的全量场景）。
    """
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, require_manual=False)
    employee_nos = [value for value in (user_ids.split(",") if user_ids else []) if value]
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    by_no = {person.employee_no: person for person in snapshot_people}
    names = {person.employee_no: person.display_name for person in snapshot_people}
    people = []
    for employee_no in employee_nos:
        person = by_no.get(employee_no)
        if person is None:
            continue
        fields = [person.employee_no, person.display_name, names.get(person.direct_supervisor_employee_no),
                  person.organization_ref, person.department, person.department_2,
                  format_job_sequence(person.job_family, person.job_category)]
        if keyword and keyword not in " ".join(value for value in fields if value):
            continue
        people.append(person)
    items = _change_people_items(snapshot_people, [person.employee_no for person in people])
    return {"total": len(items), "items": items[(current - 1) * size: current * size]}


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


@router.get("/{cycle_id}/focus-groups/{group_id}/members")
async def get_focus_group_members(
    cycle_id: int, group_id: int,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
    current: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=0, le=1000)] = 0,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    filters: Annotated[str | None, Query(max_length=65536)] = None,
):
    """成员列表（对齐飞书 emp_list：分页 + 搜索 + total）。

    - 缺省 size=0 = 全量返回（兼容后台详情页既有调用，行为不变）
    - keyword 对姓名 / 工号 / 直属上级 / 部门 / 序列 模糊过滤（与变更记录展开同语义）
    - employee_nos 为权限范围内的组内成员，不随搜索或分页截断
    """
    cycle = await _cycle(db, cycle_id)
    group = await _group(db, cycle, group_id, require_manual=False)
    visible_employee_nos = None
    if not _is_cycle_admin(context):
        _, scoped_people = await _scope(db, context, cycle, group)
        visible_employee_nos = {person.employee_no for person in scoped_people}
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    added_by = await _member_added_by(db, cycle, group)
    result = _members(group, snapshot_people, name_source=snapshot_people, visible_employee_nos=visible_employee_nos)
    for person in result["people"]:
        info = added_by.get(person["value"])
        person["added_by"] = info["added_by"] if info else None
        person["added_at"] = info["added_at"] if info else None
    if keyword:
        keyword_cf = keyword.casefold()
        result["people"] = [person for person in result["people"] if keyword_cf in " ".join(
            value for value in (
                person.get("display_name"), person.get("value"),
                person.get("direct_supervisor_name"), person.get("department"),
                person.get("department_2"), person.get("department_5"),
                person.get("job_sequence"),
            ) if value
        ).casefold()]
    member_filters = _parse_member_filters(filters)
    if member_filters:
        leader_set = set(member_filters.get("leaderIds") or [])
        department_values = member_filters.get("departmentIds") or []
        category_values = member_filters.get("categoryIds") or []
        operator_values = member_filters.get("operator_ids") or []
        operator_refs: set[str] = set()
        if operator_values:
            portal_by_employee = {
                person.employee_no: str(person.portal_user_id)
                for person in snapshot_people if person.portal_user_id is not None
            }
            operator_refs = set(operator_values)
            operator_refs.update(portal_by_employee[value] for value in operator_values if value in portal_by_employee)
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
            if operator_values and str(info.get("added_by_ref") or "") not in operator_refs:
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
    eligible = visible_employee_nos if visible_employee_nos is not None else {person.employee_no for person in snapshot_people}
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
    allowed = await _restrict_append_candidates(db, group, actor, {person.employee_no for person in people}.intersection(requested))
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
    added_by = await _member_added_by(db, cycle, group)
    visible_employee_nos = None if _is_cycle_admin(context) else {person.employee_no for person in people}
    result = _members(group, snapshot_people, visible_employee_nos=visible_employee_nos)
    for person in result["people"]:
        info = added_by.get(person["value"])
        person["added_by"] = info["added_by"] if info else None
        person["added_at"] = info["added_at"] if info else None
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
    if group.scope_setting_mode == 1:
        actor, people = await _scope(db, context, cycle, group)
        if not any(person.employee_no == employee_no for person in people):
            raise HTTPException(403, "包含无权维护的成员")
        actor_type, actor_ref = actor.actor_type, actor.actor_ref
    else:
        if group.tab != "semester" or not _is_cycle_admin(context):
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
    before = list(group.employee_nos or [])
    admin = _is_cycle_admin(context)
    visible_employee_nos = None
    if group.scope_setting_mode == 1:
        actor, people = await _scope(db, context, cycle, group)
        allowed = {person.employee_no for person in people}
        if any(value not in allowed for value in requested):
            raise HTTPException(403, "包含无权维护的成员")
        group.employee_nos = list(dict.fromkeys([value for value in before if value not in allowed] + requested))
        if not admin:
            visible_employee_nos = allowed
        actor_type, actor_ref = actor.actor_type, actor.actor_ref
    else:
        if group.tab != "semester" or not admin:
            raise HTTPException(403, "该人员组不允许手动维护成员")
        if any(value not in before for value in requested):
            raise HTTPException(403, "规则维护的周期级人员组仅允许移除成员")
        group.employee_nos = requested
        actor_type, actor_ref = context.subject_type, str(context.subject_id)
    group.updated_by_type = actor_type
    group.updated_by_ref = actor_ref
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_FOCUS_GROUP_MEMBERS_UPDATED", cycle_ref=cycle.cycle_ref,
        actor_type=actor_type, actor_ref=actor_ref,
        subject_type="PERFORMANCE_FOCUS_GROUP", subject_ref=str(group.id),
        before_state={"employee_nos": before}, after_state={"employee_nos": group.employee_nos},
    ))
    snapshot_people = await _snapshot_people(db, cycle.cycle_ref)
    added_by = await _member_added_by(db, cycle, group)
    result = _members(group, snapshot_people, name_source=snapshot_people, visible_employee_nos=visible_employee_nos)
    for person in result["people"]:
        info = added_by.get(person["value"])
        person["added_by"] = info["added_by"] if info else None
        person["added_at"] = info["added_at"] if info else None
    await db.commit()
    return result
