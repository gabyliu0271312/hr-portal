"""Shared employee qualifications for frontend navigation and review menus."""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from fastapi import HTTPException
from app.performance.models import PerformanceResultOpening

from app.performance.history_archive import is_history, readable_projects
from app.performance.project_administrators import is_project_administrator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.performance.assessment_roles import MANAGER_ROLE_CODES, ROLE_METRIC_EVALUATOR, ROLE_REVIEWEE, ROLE_REVIEWER_360, node_role_code
from app.performance.auth_context import PerformanceAccessContext, PerformanceIdentityMappingConflict, employee_no_in_cycle, resolve_performance_employee_no
from app.performance.hrbp_scope_service import global_hrbp_invisible_people, member_in_hrbp_scope
from app.performance.calibration_service import calibration_task_scope
from app.performance.task_authorization_service import task_handler_condition
from app.performance.review_360_invites_router import _invite_settings, _is_360_evaluation_node
from app.performance.models import PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceCycle, PerformanceHrbpPermission, PerformanceNodeTask, PerformanceOtherPermissionSetting, PerformanceProject, PerformanceProjectMember, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceRole, PROJECT_STATUS_STARTED


@dataclass
class FrontendAccess:
    cycles: list = field(default_factory=list)
    review_projects: list = field(default_factory=list)
    manage_projects: list = field(default_factory=list)
    workbench_projects: list = field(default_factory=list)
    management_scopes: dict = field(default_factory=dict)
    management_features: dict = field(default_factory=dict)
    management_projects_by_role: dict = field(default_factory=dict)
    management_scopes_by_role: dict = field(default_factory=dict)
    manageable_cycle_refs: set = field(default_factory=set)
    own_task_project_ids: set = field(default_factory=set)
    task_ids_by_project: dict = field(default_factory=dict)
    visible_node_ids_by_project: dict = field(default_factory=dict)
    voluntary_node_ids_by_project: dict = field(default_factory=dict)
    member_project_ids: set = field(default_factory=set)
    actor_refs_by_cycle: dict = field(default_factory=dict)
    actor_ref: str | None = None
    team_result_cycle_refs: set = field(default_factory=set)
    focus_result_cycle_refs: set = field(default_factory=set)

    @property
    def cycle_ids(self):
        return {cycle.id for cycle in self.cycles}


def cycle_payload(cycle) -> dict:
    return {"cycle_id": cycle.id, "cycle_name": cycle.name, "cycle_start_at": cycle.start_at, "cycle_end_at": cycle.end_at}


def project_payload(project, cycle) -> dict:
    return {"project_id": project.id, "project_name": project.name, "cycle_name": cycle.name, "cycle_start_at": cycle.start_at, "cycle_end_at": cycle.end_at}


def review_node_category(node_type, role_code, *, has_task):
    if node_type in {"work_summary", "reviewer_360_invite", "result_view"}:
        return "mine"
    if node_type == "result_reconsideration":
        return "other" if has_task else None
    if node_type in {"reviewer_360_confirm", "calibration", "result_communication"}:
        return "team"
    if node_type == "evaluation":
        if role_code == ROLE_REVIEWEE:
            return "mine"
        if role_code in {ROLE_REVIEWER_360, ROLE_METRIC_EVALUATOR}:
            return "others" if has_task else None
        if role_code in MANAGER_ROLE_CODES:
            return "team"
    return None


def _voluntary_360_node_ids(project, nodes):
    if not _invite_settings(project, nodes=nodes).get("allow_voluntary_evaluation"):
        return set()
    return {node.id for node in nodes if _is_360_evaluation_node(node)}


def _request_cache(db: AsyncSession, name: str) -> dict:
    info = getattr(db, "info", None)
    if not isinstance(info, dict):
        return {}
    cache = info.setdefault(name, {})
    return cache if isinstance(cache, dict) else {}


def _context_cache_key(context: PerformanceAccessContext) -> tuple:
    return (
        context.subject_type,
        context.subject_id,
        context.effective_employee_no,
        context.switch_session_id,
        context.role_grants,
        context.permission_codes,
        context.display_name,
        context.management_role,
        context.management_cycle_id,
        context.management_project_id,
    )


async def resolve_frontend_access(db: AsyncSession, context: PerformanceAccessContext) -> FrontendAccess:
    cache = _request_cache(db, "performance_frontend_access")
    cache_key = _context_cache_key(context)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    result = await _resolve_frontend_access(db, context)
    cache[cache_key] = result
    return result


async def _resolve_frontend_access(db: AsyncSession, context: PerformanceAccessContext) -> FrontendAccess:
    result = FrontendAccess()
    if context.subject_type == "SYSTEM_ACCOUNT":
        return result
    try:
        result.actor_ref = await resolve_performance_employee_no(db, context)
    except PerformanceIdentityMappingConflict:
        return result

    person_model, snapshot_model = PerformanceAuthorizationSnapshotPerson, PerformanceAuthorizationSnapshot
    match = person_model.employee_no == result.actor_ref if result.actor_ref else False
    if not context.effective_employee_no:
        match = or_(match, person_model.portal_user_id == context.subject_id)
    switched = bool(context.effective_employee_no and context.switch_session_id)
    people_query = select(person_model, snapshot_model).select_from(snapshot_model).join(
        person_model, and_(person_model.snapshot_id == snapshot_model.id, match), isouter=switched,
    )
    if switched:
        # 身份切换的非管理员入口可使用非空周期，但不因此拥有管理员身份。
        people_query = people_query.where(select(person_model.id).where(
            person_model.snapshot_id == snapshot_model.id,
        ).correlate(snapshot_model).exists())
    people_query = people_query.options(load_only(
        person_model.id, person_model.snapshot_id, person_model.employee_no, person_model.portal_user_id,
    ), load_only(snapshot_model.id, snapshot_model.cycle_ref))
    people_rows = list((await db.execute(people_query)).all())
    people_by_cycle = {}
    for person, snapshot in people_rows:
        people = people_by_cycle.setdefault(snapshot.cycle_ref, [])
        if person is not None:
            people.append(person)
    confirmed_admin_cycles = set()
    for cycle_ref, people in people_by_cycle.items():
        ref = employee_no_in_cycle(context, result.actor_ref, people)
        if ref:
            result.actor_refs_by_cycle[cycle_ref] = ref
            if any(person.employee_no == ref for person in people):
                confirmed_admin_cycles.add(cycle_ref)
    if not result.actor_refs_by_cycle:
        return result

    roles = list((await db.execute(select(PerformanceRole))).scalars().all())
    management_roles = {role.code: set(role.function_permission_keys or []) for role in roles if role.is_active and role.role_type == "MANAGEMENT"}
    assessment_roles = {role.code for role in roles if role.is_active and role.role_type == "ASSESSMENT" and role.is_system}
    cycles = list((await db.execute(select(PerformanceCycle).where(
        PerformanceCycle.cycle_ref.in_(result.actor_refs_by_cycle),
    ).order_by(PerformanceCycle.start_at.desc(), PerformanceCycle.id.desc()))).scalars().all())
    cycles_by_ref = {cycle.cycle_ref: cycle for cycle in cycles}
    projects = list((await db.execute(select(PerformanceProject).where(
        readable_projects(),
        PerformanceProject.cycle_ref.in_(cycles_by_ref),
    ).order_by(PerformanceProject.id))).scalars().all())
    projects = [project for project in projects if project.cycle_ref in cycles_by_ref and (project.status == PROJECT_STATUS_STARTED or is_history(project))]
    archive_refs = {project.cycle_ref for project in projects if is_history(project)}
    archive_refs.difference_update(project.cycle_ref for project in projects if project.status == PROJECT_STATUS_STARTED)
    cycles.sort(key=lambda cycle: (cycle.start_at, cycle.cycle_ref not in archive_refs, cycle.id), reverse=True)
    project_ids = [project.id for project in projects]
    if project_ids:
        latest_member_snapshots = select(func.max(PerformanceProjectMemberSnapshot.id)).where(
            PerformanceProjectMemberSnapshot.project_id.in_(project_ids),
        ).group_by(PerformanceProjectMemberSnapshot.project_id)
        member_rows = list((await db.execute(select(PerformanceProjectMember, PerformanceProjectMemberSnapshot).join(
            PerformanceProjectMemberSnapshot,
            PerformanceProjectMemberSnapshot.id == PerformanceProjectMember.snapshot_id,
        ).where(
            PerformanceProjectMemberSnapshot.project_id.in_(project_ids),
            PerformanceProjectMemberSnapshot.id.in_(latest_member_snapshots),
        ).options(load_only(
            PerformanceProjectMember.id, PerformanceProjectMember.snapshot_id,
            PerformanceProjectMember.employee_no, PerformanceProjectMember.organization_ref,
        ), load_only(
            PerformanceProjectMemberSnapshot.id, PerformanceProjectMemberSnapshot.project_id,
        )))).all())
        nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(PerformanceProjectNodeSnapshot.project_id.in_(project_ids)).order_by(PerformanceProjectNodeSnapshot.node_order))).scalars().all())
        conditions = [and_(PerformanceNodeTask.cycle_ref == cycle_ref, task_handler_condition(actor_ref)) for cycle_ref, actor_ref in result.actor_refs_by_cycle.items()]
        tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id.in_(project_ids), PerformanceNodeTask.revoked_at.is_(None), or_(*conditions),
        ).options(load_only(
            PerformanceNodeTask.id, PerformanceNodeTask.project_id, PerformanceNodeTask.cycle_ref,
            PerformanceNodeTask.node_snapshot_id, PerformanceNodeTask.handler_ref,
            PerformanceNodeTask.target_employee_no, PerformanceNodeTask.task_kind,
            PerformanceNodeTask.phase_id, PerformanceNodeTask.revoked_at,
        )))).scalars().all()) if conditions else []
    else:
        member_rows, nodes, tasks = [], [], []
    latest_snapshots = {}
    for _member, snapshot in member_rows:
        latest_snapshots[snapshot.project_id] = max(snapshot.id, latest_snapshots.get(snapshot.project_id, 0))
    members_by_project = {}
    for member, snapshot in member_rows:
        if snapshot.id == latest_snapshots[snapshot.project_id]:
            members_by_project.setdefault(snapshot.project_id, []).append(member)
    nodes_by_project = {}
    nodes_by_id = {node.id: node for node in nodes}
    for node in nodes:
        nodes_by_project.setdefault(node.project_id, []).append(node)
    from app.performance.self_exclusion import excluded_employee_nos, task_visible
    exclusions = {}
    tasks_by_project = {}
    for task in tasks:
        tasks_by_project.setdefault(task.project_id, []).append(task)
    hrbp_permissions = list((await db.execute(select(PerformanceHrbpPermission).where(
        PerformanceHrbpPermission.cycle_ref.in_(result.actor_refs_by_cycle),
        PerformanceHrbpPermission.hrbp_employee_no.in_(set(result.actor_refs_by_cycle.values())),
    ))).scalars().all()) if "performance.hrbp" in management_roles else []
    reconsideration_ids = [task.id for task in tasks
        if nodes_by_id.get(task.node_snapshot_id) is not None
        and nodes_by_id[task.node_snapshot_id].node_type == "result_reconsideration"]
    valid_reconsiderations = set()
    if reconsideration_ids:
        from app.performance.reconsideration_service import valid_reconsideration_task
        valid_reconsiderations = set((await db.execute(select(PerformanceNodeTask.id).where(
            PerformanceNodeTask.id.in_(reconsideration_ids), valid_reconsideration_task(),
        ))).scalars().all())
    related_refs = set()
    frontend_features = {"performance.frontend.progress", "performance.frontend.data-view", "performance.frontend.result-open"}
    custom_task_features = {"performance.frontend.authorize-evaluation-tasks", "performance.frontend.authorize-calibration-tasks"}
    custom_global_features = set().union(*(management_roles.get(grant.code, set()) for grant in context.role_grants if grant.code.startswith("custom.") and grant.scope_type == "GLOBAL")) & (frontend_features | custom_task_features)

    for cycle in cycles:
        actor_ref = result.actor_refs_by_cycle.get(cycle.cycle_ref)
        permission = next((item for item in hrbp_permissions if item.cycle_ref == cycle.cycle_ref and item.hrbp_employee_no == actor_ref), None)
        if cycle.cycle_ref not in archive_refs and permission and frontend_features.intersection(management_roles.get("performance.hrbp", set())):
            result.manageable_cycle_refs.add(cycle.cycle_ref)
            related_refs.add(cycle.cycle_ref)

    for project in projects:
        cycle = cycles_by_ref[project.cycle_ref]
        actor_ref = result.actor_refs_by_cycle.get(project.cycle_ref)
        if not actor_ref:
            continue
        people = people_by_cycle.get(project.cycle_ref, [])
        members = members_by_project.get(project.id, [])
        own_member = any(member.employee_no == actor_ref for member in members)
        project_nodes = nodes_by_project.get(project.id, [])
        if is_history(project):
            if own_member and ROLE_REVIEWEE in assessment_roles:
                own_member = bool(await db.scalar(select(PerformanceResultOpening.id).where(
                    PerformanceResultOpening.project_id == project.id,
                    PerformanceResultOpening.cycle_ref == project.cycle_ref,
                    PerformanceResultOpening.employee_no == actor_ref,
                    PerformanceResultOpening.opened_at <= func.now(),
                )))
            else:
                own_member = False
            if await _history_management_access(db, context, result, project, cycle, management_roles):
                related_refs.add(project.cycle_ref)
            if not own_member:
                continue
        if own_member:
            result.member_project_ids.add(project.id)
        voluntary_ids = _voluntary_360_node_ids(project, project_nodes) if project.status == PROJECT_STATUS_STARTED and ROLE_REVIEWER_360 in assessment_roles and any(person.employee_no == actor_ref for person in people) else set()
        visible_ids, task_ids = set(), set()
        if project.status == PROJECT_STATUS_STARTED:
            for task in tasks_by_project.get(project.id, []):
                node = nodes_by_id.get(task.node_snapshot_id)
                if getattr(task, "revoked_at", None) is not None:
                    continue
                if node is None or node.project_id != project.id or task.cycle_ref != project.cycle_ref:
                    continue
                if node.node_type == "result_reconsideration" and task.id not in valid_reconsiderations:
                    continue
                if task.cycle_ref not in exclusions:
                    exclusions[task.cycle_ref] = await excluded_employee_nos(db, context, task.cycle_ref)
                if not task_visible(task, node, actor_ref, exclusions[task.cycle_ref]):
                    continue
                result.own_task_project_ids.add(project.id)
                role = node_role_code({"node_type": node.node_type, **((node.config or {}).get("template") or {})})
                if role and role not in assessment_roles:
                    continue
                if node.node_type == "calibration" and not calibration_task_scope(task, node):
                    continue
                if review_node_category(node.node_type, role, has_task=True) is not None:
                    visible_ids.add(node.id)
                    task_ids.add(task.id)
            visible_ids.update(voluntary_ids)
        if own_member and ROLE_REVIEWEE in assessment_roles:
            visible_ids.update(node.id for node in project_nodes if node.node_type == "result_view")
        if visible_ids:
            result.review_projects.append((project, cycle))
            result.visible_node_ids_by_project[project.id] = visible_ids
            result.task_ids_by_project[project.id] = task_ids
            result.voluntary_node_ids_by_project[project.id] = voluntary_ids
            related_refs.add(project.cycle_ref)

        if is_history(project):
            continue
        is_admin = project.cycle_ref in confirmed_admin_cycles and is_project_administrator(project, actor_ref)
        selected = (project.settings or {}).get("data_managers", ["HRBP"])
        admin_features = management_roles.get("performance.project_admin", set())
        hrbp_features = management_roles.get("performance.hrbp", set())
        permission = next((item for item in hrbp_permissions if item.cycle_ref == project.cycle_ref and item.hrbp_employee_no == actor_ref), None)
        if "PROJECT_ADMIN" in selected and is_admin and frontend_features.intersection(admin_features):
            result.management_projects_by_role.setdefault("project_admin", []).append((project, cycle))
            result.management_scopes_by_role.setdefault("project_admin", {})[project.id] = None
        if "HRBP" in selected and permission and frontend_features.intersection(hrbp_features):
            invisible = await _global_hrbp_invisible_people(db, scopes=permission.scope or [])
            hrbp_scope = {member.employee_no for member in members if member.employee_no not in invisible and member_in_hrbp_scope(member, permission)}
            if hrbp_scope:
                result.management_projects_by_role.setdefault("hrbp", []).append((project, cycle))
                result.management_scopes_by_role.setdefault("hrbp", {})[project.id] = hrbp_scope
        if custom_global_features:
            related_refs.add(project.cycle_ref)
            result.manageable_cycle_refs.add(project.cycle_ref)
            result.manage_projects.append((project, cycle))
            result.management_scopes[project.id] = None
            result.management_features[project.id] = custom_global_features
            continue

        admin_features = management_roles.get("performance.project_admin", set())
        hrbp_features = management_roles.get("performance.hrbp", set())
        permission = next((item for item in hrbp_permissions if item.cycle_ref == project.cycle_ref and item.hrbp_employee_no == actor_ref), None)
        if is_admin and frontend_features.intersection(admin_features):
            related_refs.add(project.cycle_ref)
            result.manageable_cycle_refs.add(project.cycle_ref)
            result.manage_projects.append((project, cycle))
            result.management_scopes[project.id] = None
            result.management_features[project.id] = admin_features
            continue
        if permission and frontend_features.intersection(hrbp_features):
            global_invisible = await _global_hrbp_invisible_people(db, scopes=permission.scope or [])
            scope = {member.employee_no for member in members if member.employee_no not in global_invisible and member_in_hrbp_scope(member, permission)}
            if scope:
                result.manage_projects.append((project, cycle))
                result.management_scopes[project.id] = scope
                result.management_features[project.id] = hrbp_features
    if hasattr(db, "get"):
        from app.performance.result_view_scope import FOCUS_RESULT_KIND, TEAM_RESULT_KIND, resolve_result_view_scopes
        for cycle in cycles:
            if cycle.cycle_ref in archive_refs:
                continue
            scopes = await resolve_result_view_scopes(
                db, context, cycle_id=cycle.id, kinds=(TEAM_RESULT_KIND, FOCUS_RESULT_KIND),
            )
            if scopes[TEAM_RESULT_KIND].scopes:
                result.team_result_cycle_refs.add(cycle.cycle_ref)
                related_refs.add(cycle.cycle_ref)
            if scopes[FOCUS_RESULT_KIND].scopes:
                result.focus_result_cycle_refs.add(cycle.cycle_ref)
                related_refs.add(cycle.cycle_ref)
    result.cycles = [cycle for cycle in cycles if cycle.cycle_ref in related_refs]
    workbench_ids = result.member_project_ids | result.own_task_project_ids | set(result.voluntary_node_ids_by_project) | {project.id for project, _cycle in result.manage_projects}
    result.workbench_projects = [(project, cycles_by_ref[project.cycle_ref]) for project in projects
                                 if project.id in (result.member_project_ids if is_history(project) else workbench_ids)]
    result.workbench_projects.sort(key=lambda item: (item[1].start_at, item[1].id, -item[0].id), reverse=True)
    result.review_projects.sort(key=lambda item: (item[1].start_at, item[1].id, -item[0].id), reverse=True)
    return result


async def _history_management_access(db, context, result, project, cycle, management_roles):
    from app.performance.projects_router import _project_data_scope

    key = "performance.frontend.data-view"
    combined = set()
    for role in ("project_admin", "hrbp"):
        if key not in management_roles.get(f"performance.{role}", set()):
            continue
        scoped = replace(context, management_role=role, management_cycle_id=cycle.id, management_project_id=project.id)
        try:
            scope = await _project_data_scope(scoped, project, db, key)
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
            continue
        if scope:
            result.management_projects_by_role.setdefault(role, []).append((project, cycle))
            result.management_scopes_by_role.setdefault(role, {})[project.id] = scope
            combined.update(scope)
    if combined:
        result.manageable_cycle_refs.add(project.cycle_ref)
        result.manage_projects.append((project, cycle))
        result.management_features[project.id] = {key}
        result.management_scopes[project.id] = combined
    return bool(combined)


async def _global_hrbp_invisible_people(db: AsyncSession, *, scopes=()) -> set[str]:
    cache = _request_cache(db, "performance_hrbp_invisible_people")
    key = tuple(sorted(scopes))
    if key not in cache:
        cache[key] = await global_hrbp_invisible_people(db, scopes=scopes)
    return cache[key]
