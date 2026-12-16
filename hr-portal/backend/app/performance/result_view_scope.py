"""Read-only team and focus-person result scopes from frozen cycle snapshots."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.performance.auth_context import PerformanceAccessContext, resolve_trusted_performance_actor
from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
from app.performance.management_scope import named_project_scope
from app.performance.self_exclusion import excluded_employee_nos
from app.performance.models import (
    DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE,
    DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
    DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
    DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
    PerformanceAuthorizationSnapshot,
    PerformanceCycle,
    PerformanceFocusGroup,
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    PROJECT_STATUS_STARTED,
)
from app.performance.snapshot_service import PerformanceAuthorizationSnapshotService
from app.performance.subject_visibility_service import subject_read_batch

TEAM_RESULT_KIND = "team"
FOCUS_RESULT_KIND = "focus"
RESULT_VIEW_KINDS = {TEAM_RESULT_KIND, FOCUS_RESULT_KIND}
_RESULT_READ_IDENTITIES = (
    DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
    DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
)


@dataclass
class ResultViewScope:
    cycle: PerformanceCycle | None
    actor_ref: str
    projects: list[PerformanceProject] = field(default_factory=list)
    scopes: dict[int, set[str]] = field(default_factory=dict)

    @property
    def employee_nos(self) -> set[str]:
        return set().union(*self.scopes.values()) if self.scopes else set()


def normalize_focus_group_view_permission(value):
    if isinstance(value, bool):
        return None
    if value == 2:
        return 0
    return value if value in (0, 1) else None


def visible_focus_groups(groups, actor_ref: str):
    visible = []
    for group in groups:
        mode = normalize_focus_group_view_permission(group.view_permission)
        if mode == 1 or mode == 0 and actor_ref in (group.followee_user_ids or []):
            visible.append(group)
    return visible


def focus_group_members_for_project(groups, project: PerformanceProject) -> set[str]:
    members = set()
    for group in groups:
        if group.tab == "semester":
            members.update(group.employee_nos or [])
            continue
        refs = {str(value) for value in (group.activity_ids or [])}
        if group.project_ref:
            refs.add(str(group.project_ref))
        if str(project.id) in refs or project.project_ref in refs:
            members.update(group.employee_nos or [])
    return members


async def resolve_result_view_scope(
    db: AsyncSession,
    context: PerformanceAccessContext,
    *,
    cycle_id: int,
    kind: str,
    project_id: int | None = None,
    employee_no: str | None = None,
) -> ResultViewScope:
    return (await resolve_result_view_scopes(
        db, context, cycle_id=cycle_id, kinds=(kind,), project_id=project_id, employee_no=employee_no,
    ))[kind]


async def resolve_result_view_scopes(
    db: AsyncSession,
    context: PerformanceAccessContext,
    *,
    cycle_id: int,
    kinds: tuple[str, ...],
    project_id: int | None = None,
    employee_no: str | None = None,
) -> dict[str, ResultViewScope]:
    if not set(kinds) <= RESULT_VIEW_KINDS:
        raise ValueError("未知绩效结果视图")
    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        return {kind: ResultViewScope(cycle=None, actor_ref="") for kind in kinds}
    actor = await resolve_trusted_performance_actor(
        db, context, cycle_ref=cycle.cycle_ref, require_employee_identity=True,
    )
    actor_ref = str(actor.actor_ref)
    result = {kind: ResultViewScope(cycle=cycle, actor_ref=actor_ref) for kind in kinds}
    if actor.actor_type != "EMPLOYEE":
        return result
    snapshot = await db.scalar(select(PerformanceAuthorizationSnapshot).where(
        PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref,
    ))
    if snapshot is None:
        return result

    team_identities = (DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER, DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER)
    scopes_by_identity = await PerformanceAuthorizationSnapshotService(db).resolve_scopes_batch(
        cycle.cycle_ref, actor_type=actor.actor_type, actor_ref=actor_ref,
        identity_types=_RESULT_READ_IDENTITIES if FOCUS_RESULT_KIND in kinds else team_identities,
        target_employee_no=employee_no,
    )
    readable = {
        kind: {
            scope.target_ref
            for identity in (team_identities if kind == TEAM_RESULT_KIND else _RESULT_READ_IDENTITIES)
            for scope in scopes_by_identity.get(identity, ())
            if scope.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE
        }
        for kind in kinds
    }
    groups: list[PerformanceFocusGroup] = []
    hrbp_scopes = await load_cycle_hrbp_scopes(db, cycle.cycle_ref, actor_ref) if FOCUS_RESULT_KIND in kinds else []
    if readable.get(FOCUS_RESULT_KIND) or hrbp_scopes:
        groups = visible_focus_groups((await db.execute(select(PerformanceFocusGroup).where(
            PerformanceFocusGroup.cycle_ref == cycle.cycle_ref,
            PerformanceFocusGroup.view_permission.in_([0, 1, 2]),
        ))).scalars().all(), actor_ref)
        if employee_no is not None:
            groups = [group for group in groups if employee_no in (group.employee_nos or [])]
            group_members = {employee_no} if groups else set()
        else:
            group_members = {member for group in groups for member in (group.employee_nos or [])}
        readable[FOCUS_RESULT_KIND].intersection_update(group_members)
    employee_nos = set().union(*readable.values())
    if hrbp_scopes:
        employee_nos.update(group_members)
    if not employee_nos:
        return result

    project_query = select(PerformanceProject).where(
        PerformanceProject.cycle_ref == cycle.cycle_ref,
        PerformanceProject.status == PROJECT_STATUS_STARTED,
    )
    if project_id is not None:
        project_query = project_query.where(PerformanceProject.id == project_id)
    projects = list((await db.execute(project_query.order_by(PerformanceProject.id))).scalars().all())
    if not projects:
        return result
    latest = select(
        PerformanceProjectMemberSnapshot.project_id,
        func.max(PerformanceProjectMemberSnapshot.id).label("snapshot_id"),
    ).where(PerformanceProjectMemberSnapshot.cycle_ref == cycle.cycle_ref,
            PerformanceProjectMemberSnapshot.project_id.in_([project.id for project in projects])).group_by(PerformanceProjectMemberSnapshot.project_id).subquery()
    rows = (await db.execute(select(
        PerformanceProjectMemberSnapshot.project_id,
        PerformanceProjectMember,
    ).join(latest, latest.c.snapshot_id == PerformanceProjectMemberSnapshot.id).join(
        PerformanceProjectMember, PerformanceProjectMember.snapshot_id == PerformanceProjectMemberSnapshot.id,
    ).where(PerformanceProjectMember.employee_no.in_(employee_nos)))).all()
    project_members: dict[int, list[PerformanceProjectMember]] = {}
    for project_id, member in rows:
        project_members.setdefault(project_id, []).append(member)

    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    private_groups = [group for group in groups if normalize_focus_group_view_permission(group.view_permission) == 0] if hrbp_scopes else []
    public_groups = [group for group in groups if normalize_focus_group_view_permission(group.view_permission) == 1] if private_groups else []
    with subject_read_batch(db):
        for project in projects:
            members = project_members.get(project.id, [])
            member_nos = {member.employee_no for member in members}
            for kind, allowed_members in readable.items():
                allowed = allowed_members & member_nos
                if kind == FOCUS_RESULT_KIND:
                    group_members = focus_group_members_for_project(groups, project)
                    allowed.intersection_update(group_members)
                    hrbp_members = group_members
                    private_members = focus_group_members_for_project(private_groups, project) & member_nos
                    if private_members:
                        admin_context = replace(context, management_role="project_admin", management_cycle_id=cycle_id, management_project_id=None)
                        try:
                            scope = await named_project_scope(admin_context, project, db, "performance.frontend.data-view")
                        except HTTPException as exc:
                            if exc.status_code != 403:
                                raise
                        else:
                            allowed.update(private_members if scope is None else private_members & scope)
                            hrbp_members = focus_group_members_for_project(public_groups, project)
                    allowed.update(member.employee_no for member in members if member.employee_no in hrbp_members
                                   and matching_hrbp_employee_nos(member, hrbp_scopes))
                if allowed:
                    result[kind].projects.append(project)
                    result[kind].scopes[project.id] = allowed - excluded
    return result
