"""Employee-scoped adapter for the shared performance task reminder sender."""
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.performance.batch_reminders import recent_reminder_ids
from app.performance.auth_context import PerformanceAccessContext, get_performance_access_context
from app.performance.member_identity_service import hydrate_avatar_bindings
from app.performance.models import (
    PROJECT_STATUS_STARTED,
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceNodeTask,
    PerformanceNodeTaskAuthorization,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    PerformanceProjectNodeSnapshot,
)

router = APIRouter()


def _request_cache(db: AsyncSession, name: str) -> dict:
    info = getattr(db, "info", None)
    if not isinstance(info, dict):
        return {}
    cache = info.setdefault(name, {})
    return cache if isinstance(cache, dict) else {}


async def reminder_snapshot_inputs(db, snapshot_id, cache):
    if cache is None:
        cache = {}
    member_key = ('members', snapshot_id)
    if member_key not in cache:
        snapshot = await db.get(PerformanceProjectMemberSnapshot, snapshot_id)
        members = (await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == snapshot_id))).scalars().all()
        cache[member_key] = (snapshot.source_snapshot_id, members)
    source_id, members = cache[member_key]
    people_key = ('people', source_id)
    if people_key not in cache:
        people = (await db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == source_id))).scalars().all()
        cache[people_key] = {person.employee_no: person for person in people}
    return members, cache[people_key]


class MemberReminderBatchPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_task_id: int | None = Field(default=None, ge=1)
    node_id: str | None = Field(default=None, min_length=1, max_length=128)
    task_ids: list[int] = Field(min_length=1, max_length=500)
    target_kind: Literal["reviewer_360"] | None = None
    skip_recently_reminded: bool = True


async def preload_member_reminders(project, members, context, db, *, tasks=None, nodes=None, active_by_task=None, actor=None):
    if not members or not isinstance(getattr(db, "info", None), dict):
        return
    from app.performance import projects_router as shared

    by_member = {(member.snapshot_id, member.employee_no): [] for member in members}
    snapshot_ids = {member.snapshot_id for member in members}
    employee_nos = {member.employee_no for member in members}
    if tasks is not None and nodes is not None:
        nodes_by_id = {node.id: node for node in nodes}
        rows = [(task, nodes_by_id[task.node_snapshot_id]) for task in tasks if task.node_snapshot_id in nodes_by_id]
    else:
        rows = list((await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot).join(
            PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
        ).where(
            PerformanceNodeTask.project_id == project.id,
            PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id.in_(snapshot_ids),
            PerformanceNodeTask.target_employee_no.in_(employee_nos),
            PerformanceNodeTask.revoked_at.is_(None),
            PerformanceProjectNodeSnapshot.project_id == project.id,
        ).order_by(PerformanceProjectNodeSnapshot.node_order, PerformanceNodeTask.id))).all())
    rows = sorted(((task, node) for task, node in rows if (
        task.project_id == project.id and task.cycle_ref == project.cycle_ref
        and (task.member_snapshot_id, task.target_employee_no) in by_member
        and task.revoked_at is None and node.project_id == project.id
        and task.node_snapshot_id == node.id
    )), key=lambda row: (row[1].node_order, row[0].id))
    task_ids = {task.id for task, _node in rows}
    if active_by_task is not None:
        grants = [grant for task_id in task_ids for grant in active_by_task.get(task_id, []) if grant.task_id == task_id]
    else:
        grants = list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
            PerformanceNodeTaskAuthorization.task_id.in_(task_ids),
            PerformanceNodeTaskAuthorization.project_id == project.id,
            PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
            PerformanceNodeTaskAuthorization.status == "ACTIVE",
        ).order_by(PerformanceNodeTaskAuthorization.created_at, PerformanceNodeTaskAuthorization.id))).scalars().all()) if task_ids else []
    by_task = {}
    for grant in grants:
        if (grant.task_id in task_ids and grant.project_id == project.id
                and grant.cycle_ref == project.cycle_ref and grant.status == "ACTIVE"):
            by_task.setdefault(grant.task_id, []).append(grant)
    for task, node in rows:
        by_member[(task.member_snapshot_id, task.target_employee_no)].append((task, node))
    snapshot_cache = _request_cache(db, "performance_member_reminder_snapshots")
    for snapshot_id in snapshot_ids:
        if snapshot_id not in snapshot_cache:
            snapshot_cache[snapshot_id] = await db.get(PerformanceProjectMemberSnapshot, snapshot_id)
    snapshots = {snapshot_id: snapshot_cache[snapshot_id] for snapshot_id in snapshot_ids}
    authorization_cache = _request_cache(db, "performance_member_reminder_authorizations")
    source_snapshot_ids = {snapshot.source_snapshot_id for snapshot in snapshots.values() if snapshot is not None}
    for source_snapshot_id in source_snapshot_ids:
        if source_snapshot_id not in authorization_cache:
            authorization_cache[source_snapshot_id] = await db.get(PerformanceAuthorizationSnapshot, source_snapshot_id)
    authorizations = {source_snapshot_id: authorization_cache[source_snapshot_id] for source_snapshot_id in source_snapshot_ids}
    key = (project.id, context.subject_type, context.subject_id, context.effective_employee_no, context.operator_user_id, context.switch_session_id, context.management_role, context.management_cycle_id, context.management_project_id)
    _request_cache(db, "performance_member_reminder_preload")[key] = {
        "actor": actor if actor is not None else await shared.resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref),
        "snapshots": snapshots, "authorizations": authorizations,
        "members": {(member.snapshot_id, member.employee_no): member for member in members},
        "rows": by_member, "tasks": {task.id: task for task, _node in rows},
        "nodes": {node.id: node for _task, node in rows}, "grants": by_task,
        "latest_snapshot_id": await db.scalar(select(shared._latest_member_snapshot_statement(project.id))),
    }


def _preloaded_edit_allowed(task, actor_ref, preloaded):
    if task.revoked_at is not None:
        return False
    active = preloaded["grants"].get(task.id, [])
    return (not any(item.authorization_type == "TRANSFER" for item in active) and str(task.handler_ref) == str(actor_ref)
            or any(item.recipient_employee_no == str(actor_ref) and not item.read_only for item in active))


def reminder_source_node(node):
    from app.performance import projects_router as shared

    return node.node_type in {"calibration", "result_communication", "result_reconsideration", "reviewer_360_confirm"} or (
        node.node_type == "evaluation" and shared.node_role_code({
            "node_type": node.node_type, **((node.config or {}).get("template") or {}),
        }) in shared.MANAGER_ROLE_CODES
    )


async def _source_allowed(task, node, project, actor, db, preloaded=None):
    from app.performance import projects_router as shared

    if (node is None or node.project_id != project.id or task.node_snapshot_id != node.id
            or task.task_kind != node.node_type or not reminder_source_node(node)
            or not shared._task_is_available(task, node, project)):
        return False
    _start, end = shared._task_window(task, node, project)
    if end is not None and datetime.now(UTC) > end and node.node_type not in {"evaluation", "result_communication"}:
        return False
    if preloaded is None:
        grants = list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
            PerformanceNodeTaskAuthorization.task_id == task.id,
            PerformanceNodeTaskAuthorization.project_id == project.id,
            PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
            PerformanceNodeTaskAuthorization.status == "ACTIVE",
        ))).scalars().all())
        preloaded = {"grants": {task.id: grants}}
    if not _preloaded_edit_allowed(task, actor.actor_ref, preloaded):
        return False
    if node.node_type == "result_reconsideration":
        from app.performance.reconsideration_service import reconsideration_for_task
        try:
            await reconsideration_for_task(db, task)
        except HTTPException as exc:
            if exc.status_code == 404:
                return False
            raise
    if node.node_type == "calibration":
        if not task.phase_id or not shared.calibration_task_scope(task, node):
            return False
        try:
            await shared.PerformanceObjectAuthorizationService(db).authorize(shared.ObjectAuthorizationRequest(
                cycle_ref=task.cycle_ref, employee_no=task.target_employee_no,
                actor_type=actor.actor_type, actor_ref=actor.actor_ref, action="CALIBRATE",
                cycle_status="ACTIVE", node_status="OPEN", record_status="DRAFT",
                project_id=project.id, node_id=node.node_id, phase_id=task.phase_id,
            ))
        except shared.PerformanceObjectAuthorizationDenied:
            return False
    return True


def _handler_manager_allowed(people, handlers, actor_ref):
    for handler in handlers:
        current = people.get(handler)
        visited = {handler}
        while current is not None:
            manager = current.direct_supervisor_employee_no
            if not manager or manager in visited:
                break
            visited.add(manager)
            current = people.get(manager)
            if current is None:
                break
            if manager == str(actor_ref):
                return True
    return False


def _writable_handlers(task, grants):
    from app.performance.task_authorization_service import effective_handlers

    writable = {item.recipient_employee_no for item in grants if not item.read_only}
    if not any(item.authorization_type == "TRANSFER" for item in grants):
        writable.add(str(task.handler_ref))
    return effective_handlers(task.handler_ref, grants) & writable


async def _result_read_allowed(db, project, employee_no, actor):
    from app.performance.authorization_service import (
        ObjectAuthorizationRequest, PerformanceObjectAuthorizationDenied,
        PerformanceObjectAuthorizationService,
    )

    try:
        await PerformanceObjectAuthorizationService(db).authorize(ObjectAuthorizationRequest(
            cycle_ref=project.cycle_ref, employee_no=employee_no,
            actor_type=actor.actor_type, actor_ref=actor.actor_ref, action="RESULT_READ",
            cycle_status="ACTIVE", node_status="OPEN", record_status="DRAFT", project_id=project.id,
        ))
    except PerformanceObjectAuthorizationDenied:
        return False
    return True


async def _reconsideration_manager_scope(project, snapshot, employee_no, actor, db, preloaded):
    from app.performance import projects_router as shared

    if preloaded:
        rows = preloaded["rows"].get((snapshot.id, employee_no), [])
    else:
        rows = (await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot).join(
            PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
        ).where(
            PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id == snapshot.id, PerformanceNodeTask.target_employee_no == employee_no,
            PerformanceNodeTask.task_kind == "result_reconsideration", PerformanceNodeTask.revoked_at.is_(None),
        ))).all()
    people = {person.employee_no: person for person in (await db.execute(
        select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
        )
    )).scalars().all()}
    for task, node in rows:
        if (task.project_id != project.id or task.cycle_ref != project.cycle_ref
                or task.member_snapshot_id != snapshot.id or task.target_employee_no != employee_no
                or task.task_kind != "result_reconsideration" or task.revoked_at is not None
                or node.project_id != project.id or task.node_snapshot_id != node.id):
            continue
        grants = preloaded["grants"].get(task.id, []) if preloaded else await shared._task_delegations(db, task.id)
        if (_handler_manager_allowed(people, _writable_handlers(task, grants), actor.actor_ref)
                and await shared._completion_reconsideration_valid(db, task)):
            return await _result_read_allowed(db, project, employee_no, actor)
    return False


async def _member_scope(project, employee_no, context, db, source_task_id=None, *, preloaded=None, first_only=False):
    from app.performance import projects_router as shared

    if context.management_role:
        scope = await shared._project_data_scope(context, project, db, "performance.frontend.data-view")
        if scope is not None and employee_no not in scope:
            raise HTTPException(403, "PROJECT_MEMBER_REMIND_FORBIDDEN")
    if getattr(project, "status", None) != PROJECT_STATUS_STARTED:
        raise HTTPException(404, "PROJECT_NOT_FOUND")
    actor = preloaded["actor"] if preloaded else await shared.resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref)
    source = None
    if source_task_id is not None:
        source = preloaded["tasks"].get(source_task_id) if preloaded else await db.get(PerformanceNodeTask, source_task_id)
        if (source is None or source.project_id != project.id or source.cycle_ref != project.cycle_ref
                or source.target_employee_no != employee_no or source.revoked_at is not None
                or actor.actor_type != "EMPLOYEE"):
            raise HTTPException(403, "PROJECT_MEMBER_REMIND_FORBIDDEN")
        source_node = preloaded["nodes"].get(source.node_snapshot_id) if preloaded else await db.get(PerformanceProjectNodeSnapshot, source.node_snapshot_id)
        if not await _source_allowed(source, source_node, project, actor, db, preloaded):
            raise HTTPException(403, "PROJECT_MEMBER_REMIND_FORBIDDEN")
    snapshot_id = source.member_snapshot_id if source is not None else (preloaded["latest_snapshot_id"] if preloaded else await db.scalar(select(shared._latest_member_snapshot_statement(project.id))))
    snapshot = preloaded["snapshots"].get(snapshot_id) if preloaded else await db.get(PerformanceProjectMemberSnapshot, snapshot_id) if snapshot_id is not None else None
    if snapshot is None or snapshot.project_id != project.id or snapshot.cycle_ref != project.cycle_ref:
        raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND")
    authorization_snapshot = preloaded["authorizations"].get(snapshot.source_snapshot_id) if preloaded else await db.get(PerformanceAuthorizationSnapshot, snapshot.source_snapshot_id)
    if authorization_snapshot is None or authorization_snapshot.cycle_ref != project.cycle_ref:
        raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND")

    if source is not None:
        member = preloaded["members"].get((snapshot_id, employee_no)) if preloaded else await db.scalar(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == snapshot_id,
            PerformanceProjectMember.employee_no == employee_no,
        ))
        if member is None:
            raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND")
        return actor, snapshot, member, source, "source"

    scope_cache = _request_cache(db, "performance_member_reminder_management") if first_only else {}
    scope_key = (project.id, context.subject_type, context.subject_id, context.effective_employee_no, context.operator_user_id, context.switch_session_id, context.management_role, context.management_cycle_id, context.management_project_id)
    management = scope_cache.get(scope_key)
    if management is None:
        managed = await shared._can_manage_project_like_overview(context, project, db)
        scope = None
        if managed:
            try:
                scope = await shared._project_data_scope(context, project, db, "performance.frontend.data-view")
            except HTTPException as exc:
                if exc.status_code != 403:
                    raise
                managed = False
        management = (managed, scope)
        scope_cache[scope_key] = management
    managed, scope = management
    managed = managed and (scope is None or employee_no in scope)
    manager_task = source
    scope_mode = "management" if managed else "source"
    if not managed and source is None:
        if actor.actor_type != "EMPLOYEE":
            raise HTTPException(403, "PROJECT_MEMBER_REMIND_FORBIDDEN")
        if preloaded:
            manager_task = next((task for task, node in preloaded["rows"].get((snapshot_id, employee_no), [])
                if task.task_kind == "evaluation" and shared.node_role_code({"node_type": node.node_type, **((node.config or {}).get("template") or {})}) in shared.MANAGER_ROLE_CODES
                and str(actor.actor_ref) in shared.effective_handlers(task.handler_ref, preloaded["grants"].get(task.id, []))), None)
        else:
            manager_task = await shared._member_manager_task_for_actor(db, project.id, employee_no, actor.actor_ref, snapshot_id)
        editable = manager_task is not None and (_preloaded_edit_allowed(manager_task, actor.actor_ref, preloaded) if preloaded else await shared._task_edit_allowed(db, manager_task, actor.actor_ref))
        if (manager_task is None or manager_task.project_id != project.id
                or manager_task.member_snapshot_id != snapshot_id or manager_task.cycle_ref != project.cycle_ref
                or manager_task.target_employee_no != employee_no or manager_task.revoked_at is not None
                or not editable):
            if not await _reconsideration_manager_scope(project, snapshot, employee_no, actor, db, preloaded):
                raise HTTPException(403, "PROJECT_MEMBER_REMIND_FORBIDDEN")
            manager_task = None
            scope_mode = "reconsideration_manager"
        else:
            manager_node = preloaded["nodes"].get(manager_task.node_snapshot_id) if preloaded else await db.get(PerformanceProjectNodeSnapshot, manager_task.node_snapshot_id)
            if not await _source_allowed(manager_task, manager_node, project, actor, db, preloaded):
                raise HTTPException(403, "PROJECT_MEMBER_REMIND_FORBIDDEN")
    member = preloaded["members"].get((snapshot_id, employee_no)) if preloaded else await db.scalar(select(PerformanceProjectMember).where(
        PerformanceProjectMember.snapshot_id == snapshot_id,
        PerformanceProjectMember.employee_no == employee_no,
    ))
    if member is None:
        raise HTTPException(404, "PROJECT_MEMBER_NOT_FOUND")
    return actor, snapshot, member, manager_task, scope_mode


async def _member_tasks(project, employee_no, context, db, source_task_id=None, node_id=None, task_id=None, target_kind=None, *, first_only=False):
    from app.performance import projects_router as shared
    from app.integrations.feishu.notification_service import _global_delivery_mode

    from app.performance.self_exclusion import excluded_employee_nos

    if employee_no in await excluded_employee_nos(db, context, project.cycle_ref):
        raise HTTPException(403, "PROJECT_MEMBER_REMIND_FORBIDDEN")
    preload_cache = _request_cache(db, "performance_member_reminder_preload")
    preload_key = (project.id, context.subject_type, context.subject_id, context.effective_employee_no, context.operator_user_id, context.switch_session_id, context.management_role, context.management_cycle_id, context.management_project_id)
    preloaded = preload_cache.get(preload_key) if first_only else None
    scope_cache = _request_cache(db, "performance_member_reminder_scope") if first_only else {}
    scope_key = (project.id, employee_no, source_task_id, context.subject_type, context.subject_id, context.effective_employee_no, context.operator_user_id, context.switch_session_id, context.management_role, context.management_cycle_id, context.management_project_id)
    scoped = scope_cache.get(scope_key)
    if scoped is None:
        scoped = await _member_scope(project, employee_no, context, db, source_task_id, preloaded=preloaded, first_only=first_only)
        scope_cache[scope_key] = scoped
    actor, snapshot, member, manager_task, scope_mode = scoped
    statement = select(PerformanceNodeTask, PerformanceProjectNodeSnapshot).join(
        PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
    ).where(
        PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == snapshot.id,
        PerformanceNodeTask.target_employee_no == employee_no,
        PerformanceNodeTask.revoked_at.is_(None),
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ).order_by(PerformanceProjectNodeSnapshot.node_order, PerformanceNodeTask.id)
    if preloaded:
        rows = preloaded["rows"].get((snapshot.id, employee_no), [])
    else:
        if node_id is not None:
            statement = statement.where(PerformanceProjectNodeSnapshot.node_id == node_id)
        if task_id is not None:
            statement = statement.where(PerformanceNodeTask.id == task_id)
        rows = (await db.execute(statement)).all()
    rows = [(task, node) for task, node in rows if (
        task.project_id == project.id and task.cycle_ref == project.cycle_ref
        and task.member_snapshot_id == snapshot.id and task.target_employee_no == employee_no
        and node.project_id == project.id and task.node_snapshot_id == node.id
        and task.revoked_at is None and (node_id is None or node.node_id == node_id)
        and (task_id is None or task.id == task_id)
        and (target_kind is None or shared.node_role_code({
            "node_type": node.node_type, **((node.config or {}).get("template") or {}),
        }) == shared.ROLE_REVIEWER_360)
    )]
    if manager_task is not None and manager_task.task_kind == "reviewer_360_confirm":
        from app.performance.reviewer_360_task_service import evaluation_node
        source_node = preloaded["nodes"].get(manager_task.node_snapshot_id) if preloaded else await db.get(PerformanceProjectNodeSnapshot, manager_task.node_snapshot_id)
        target_node = await evaluation_node(db, project, source_node)
        rows = [(task, node) for task, node in rows if task.task_kind == "evaluation" and node.id == target_node.id]
    if task_id is not None and not rows:
        raise HTTPException(404, "REMINDER_TARGET_NOT_FOUND")
    people_cache = _request_cache(db, "performance_member_reminder_people") if first_only else {}
    people_key = snapshot.source_snapshot_id
    people_data = people_cache.get(people_key)
    if people_data is None:
        people = list((await db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.source_snapshot_id,
        ))).scalars().all())
        people_by_no = {person.employee_no: person for person in people}
        active_people = {person.employee_no for person in people if person.employment_status not in {"离职", "已离职"}}
        delivery_mode = await _global_delivery_mode(db)
        deliverable = active_people
        if delivery_mode == "normal":
            from app.integrations.feishu.receiver_resolver import deliverable_performance_employees
            deliverable = await deliverable_performance_employees(db, active_people) & active_people
        people_data = (people_by_no, deliverable)
        people_cache[people_key] = people_data
    people_by_no, deliverable = people_data
    if preloaded:
        by_task = preloaded["grants"]
    else:
        delegations = list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
            PerformanceNodeTaskAuthorization.task_id.in_([task.id for task, _node in rows]),
            PerformanceNodeTaskAuthorization.project_id == project.id,
            PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
            PerformanceNodeTaskAuthorization.status == "ACTIVE",
        ))).scalars().all()) if rows else []
        by_task = {}
        for delegation in delegations:
            by_task.setdefault(delegation.task_id, []).append(delegation)
    setting_cache = _request_cache(db, "performance_member_reminder_settings") if first_only else {}
    if "setting" not in setting_cache:
        setting_cache["setting"] = await db.get(shared.PerformanceOtherPermissionSetting, 1)
    setting = setting_cache["setting"]
    candidates = []
    for task, node in rows:
        if scope_mode != "management" and (
            setting is not None and not setting.manager_reminder_enabled
            or node.node_type not in (set(setting.manager_reminder_node_types or []) if setting is not None else shared._DEFAULT_REMINDER_NODE_TYPES)
        ):
            continue
        if scope_mode == "reconsideration_manager" and node.node_type != "result_reconsideration":
            continue
        if not shared._reminder_task_pending(task, node, project):
            continue
        if node.node_type == "calibration" and not shared.calibration_task_scope(task, node):
            continue
        if node.node_type == "result_reconsideration" and not await shared._completion_reconsideration_valid(db, task):
            continue
        active = by_task.get(task.id, [])
        handlers = shared.effective_handlers(task.handler_ref, active)
        if actor.actor_type == "EMPLOYEE" and str(actor.actor_ref) in handlers:
            continue
        handlers = _writable_handlers(task, active)
        if scope_mode != "management" and node.node_type == "result_reconsideration":
            if not _handler_manager_allowed(people_by_no, handlers, actor.actor_ref):
                continue
            if not await _result_read_allowed(db, project, employee_no, actor):
                continue
        receivers = handlers & deliverable
        # Never partially deliver a task whose effective recipients are unavailable.
        selectable = bool(handlers) and receivers == handlers
        candidates.append((task, node, sorted(receivers) if selectable else [], handlers))
        if first_only and selectable:
            break
    return actor, snapshot, member, manager_task, people_by_no, candidates


async def can_remind_member(project, employee_no, context, db, source_task_id=None, node_id=None, task_id=None, target_kind=None) -> bool:
    try:
        *_scope, candidates = await _member_tasks(project, employee_no, context, db, source_task_id, node_id, task_id, target_kind, first_only=True)
    except HTTPException as exc:
        if exc.status_code in {403, 404}:
            return False
        raise
    return any(receivers for _task, _node, receivers, _handlers in candidates)


async def calibration_result_reminder_task_id(project, source, final_node, context, db):
    try:
        *_scope, candidates = await _member_tasks(project, source.target_employee_no, context, db,
            source_task_id=source.id, node_id=final_node.node_id)
    except HTTPException as exc:
        if exc.status_code in {403, 404}:
            return None
        raise
    targets = {task.id for task, node, receivers, _handlers in candidates
               if receivers and node.id == final_node.id and task.task_kind == "evaluation"}
    return targets.pop() if len(targets) == 1 else None


@router.get("/projects/{project_id}/members/{employee_no}/reminder-tasks")
async def project_member_reminder_tasks(
    project_id: int,
    employee_no: str,
    source_task_id: int | None = Query(default=None, ge=1),
    node_id: str | None = Query(default=None, min_length=1, max_length=128),
    task_id: int | None = Query(default=None, ge=1),
    target_kind: Literal["reviewer_360"] | None = None,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance import projects_router as shared

    project = await shared._get_project(db, project_id)
    actor, snapshot, member, manager_task, people, candidates = await _member_tasks(project, employee_no, context, db, source_task_id, node_id, task_id, target_kind)
    if not candidates:
        return {"items": [], "total": 0, "can_remind": False}
    visibility_node = await db.get(PerformanceProjectNodeSnapshot, manager_task.node_snapshot_id) if manager_task is not None else candidates[0][1]
    visibility_role = await shared.resolve_subject_visibility_role(db, context, actor.actor_ref, member, visibility_node, project)
    visible_fields = (await shared.load_subject_visibility_rules(db))[visibility_role]
    names = {no: person.display_name for no, person in people.items()}
    profile = shared.mask_profile_values({
        "department": shared.organization_leaf(member),
        "organization_path": member.organization_ref if "department" in visible_fields else None,
        "position_level": member.position_level,
        "job_sequence": shared.format_job_sequence(member.job_family, member.job_category),
        "direct_supervisor": names.get(member.direct_supervisor_employee_no),
        "hire_date": member.hire_date.isoformat() if member.hire_date else None,
        "employee_type": member.employee_type,
    }, visible_fields)
    items = [{
        **profile,
        "task_id": task.id, "project_id": project.id, "project_name": project.name,
        "employee_no": member.employee_no, "display_name": member.display_name,
        "member_snapshot_id": snapshot.id, "node_id": node.node_id, "node_name": node.name,
        "task_kind": task.task_kind, "status": shared._review_task_status(task, *[
            value.isoformat() if value else None for value in shared._task_window(task, node, project)
        ]),
        "due_at": shared._task_window(task, node, project)[1],
        "reminder_target": "360°评估人" if shared.node_role_code({
            "node_type": node.node_type, **((node.config or {}).get("template") or {}),
        }) == shared.ROLE_REVIEWER_360 else "、".join(names.get(handler, handler) for handler in sorted(handlers)),
        "selectable": bool(receivers), "can_authorize": False,
        "visible_profile_fields": visible_fields,
        "unavailable_reason": None if receivers else "TASK_HANDLER_UNAVAILABLE",
    } for task, node, receivers, handlers in candidates]
    avatar_bindings = [(item, member.employee_no, "") for item in items]
    for item, (_, node, _, handlers) in zip(items, candidates):
        template = (node.config or {}).get("template") or {}
        if shared.node_role_code({"node_type": node.node_type, **template}) == shared.ROLE_REVIEWER_360 or template.get("executor_label") == "360°评估人":
            continue
        targets = []
        for handler in sorted(handlers):
            if names.get(handler):
                target = {"display_name": names[handler]}
                targets.append(target)
                avatar_bindings.append((target, handler, ""))
        if targets:
            item["reminder_targets"] = targets
    await hydrate_avatar_bindings(db, avatar_bindings)
    return {"items": items, "total": len(items), "can_remind": any(item["selectable"] for item in items)}


@router.post("/projects/{project_id}/members/{employee_no}/remind-batch")
async def project_member_remind_batch(
    project_id: int,
    employee_no: str,
    payload: MemberReminderBatchPayload,
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    from app.performance import projects_router as shared

    project = await shared._get_project(db, project_id)
    actor, _snapshot, _member, _manager_task, _people, candidates = await _member_tasks(
        project, employee_no, context, db, payload.source_task_id, payload.node_id,
        target_kind=payload.target_kind,
    )
    allowed = {task.id: (task, node, receivers) for task, node, receivers, _handlers in candidates if receivers}
    task_ids = list(dict.fromkeys(payload.task_ids))
    recent = set()
    if payload.skip_recently_reminded and allowed:
        recent = set((await db.execute(recent_reminder_ids(task_id for task_id in task_ids if task_id in allowed))).scalars().all())
    accepted, skipped, failed, preview, errors = [], [], [], [], []
    for task_id in task_ids:
        if task_id not in allowed or str(task_id) in recent:
            skipped.append(task_id)
            continue
        task, node, receivers = allowed[task_id]
        if (task.status != "pending" or task.revoked_at is not None or shared._task_completed(task)
                or not shared._task_is_available(task, node, project)
                or not set(receivers).issubset(await shared._task_handlers(db, task))):
            skipped.append(task_id)
            continue
        if node.node_type == "result_reconsideration" and not await shared._completion_reconsideration_valid(db, task, lock=True):
            skipped.append(task_id)
            continue
        outcomes = []
        for handler in receivers:
            notification_task = SimpleNamespace(id=task.id, handler_ref=handler, member_snapshot_id=task.member_snapshot_id, target_employee_no=task.target_employee_no, task_kind=task.task_kind, phase_id=getattr(task, "phase_id", ""), available_at=task.available_at, due_at=task.due_at)
            delivery = await shared._send_performance_task_reminder(notification_task, project, node, context, db)
            outcomes.append(delivery[:2])
        if all(ok for ok, _error in outcomes):
            accepted.append(task_id)
            delivery_status = "sent"
        elif all(ok or error == "NOTIFICATION_PREVIEW_ONLY" for ok, error in outcomes):
            preview.append(task_id)
            delivery_status = "preview_only"
        else:
            failed.append(task_id)
            error = next((error for ok, error in outcomes if not ok), None) or "NOTIFICATION_FAILED"
            errors.append({"task_id": task_id, "error": error})
            delivery_status = "failed"
        shared.PerformanceAuditService(db).append_event(shared.AuditEventInput(
            event_type="PERFORMANCE_TASK_REMINDER_REQUESTED", cycle_ref=project.cycle_ref,
            employee_no=task.target_employee_no, actor_type=actor.actor_type, actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id),
            after_state={"action": "remind", "node_id": node.node_id, "delivery_status": delivery_status},
        ))
    await db.commit()
    delivery_status = "preview_only" if preview and not accepted and not failed else "success" if accepted and not failed and not skipped and not preview else "partial_success" if accepted or preview else "failed"
    return {"accepted_task_ids": accepted, "skipped_task_ids": skipped, "failed_task_ids": failed,
            "preview_task_ids": preview, "delivery_status": delivery_status, "errors": errors}
