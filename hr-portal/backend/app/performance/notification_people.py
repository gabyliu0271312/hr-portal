"""Transactional 360° and people-management notification producers."""
from datetime import UTC, datetime, time, timedelta
from urllib.parse import urlencode
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from app.performance.assessment_roles import ROLE_LINE_MANAGER, ROLE_REVIEWER_360, node_role_code
from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
from app.performance.lifecycle_notifications import BEIJING as SHANGHAI, NoticePeople, bold_card_name, cycle_lines, local_date as _day
from app.performance.models import (
    PerformanceAuditEvent, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson,
    PerformanceCycle, PerformanceHrbpPermission, PerformanceLifecycleNotification,
    PerformanceNodeTask, PerformanceProject, PerformanceProjectMember, PerformanceProjectNodeSnapshot,
    PerformanceRole, PROJECT_STATUS_STARTED,
)
from app.performance.project_administrators import confirmed_project_administrator

def _review_path(cycle, project, node):
    return "/performance/review?" + urlencode({"cycle_id": cycle.id, "project_id": project.id, "node": node.node_id})


def _management_path(cycle, **values):
    return "/performance/project-management?" + urlencode({"cycle_id": cycle.id, "management_role": "hrbp", **values})


async def _cycle(db, project):
    return await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))


async def _snapshot_person(db, cycle_ref, employee_no):
    return await db.scalar(select(PerformanceAuthorizationSnapshotPerson).join(
        PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshot.id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
    ).where(PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref,
            PerformanceAuthorizationSnapshotPerson.employee_no == employee_no))


def _role(node):
    return node_role_code({**((node.config or {}).get("template") or {}), "node_type": node.node_type})


async def _can_manage(db, project, role, permission):
    if role.upper() not in (project.settings or {}).get("data_managers", ["HRBP"]):
        return False
    role_row = await db.scalar(select(PerformanceRole).where(
        PerformanceRole.code == f"performance.{role}", PerformanceRole.role_type == "MANAGEMENT",
        PerformanceRole.is_active.is_(True),
    ))
    return role_row is not None and permission in (role_row.function_permission_keys or [])


async def _has_hrbp_team(db, cycle, recipient):
    from app.performance import projects_router as shared

    scopes = await load_cycle_hrbp_scopes(db, cycle.cycle_ref, recipient)
    if not scopes:
        return False
    projects = (await db.execute(select(PerformanceProject).where(
        PerformanceProject.cycle_ref == cycle.cycle_ref, PerformanceProject.status == PROJECT_STATUS_STARTED,
    ))).scalars().all()
    for project in projects:
        if not await _can_manage(db, project, "hrbp", "performance.frontend.data-view"):
            continue
        members = (await db.execute(select(PerformanceProjectMember).where(
            PerformanceProjectMember.snapshot_id == shared._latest_member_snapshot_statement(project.id),
        ))).scalars().all()
        if any(recipient in matching_hrbp_employee_nos(member, scopes) for member in members):
            return True
    return False


async def hrbp_permission_notice(db, cycle, context, permission, action, *, before=None):
    from app.performance.auth_context import PerformanceIdentityMappingConflict, resolve_performance_employee_no
    from app.performance.lifecycle_notifications import enqueue

    recipient = before["hrbp"] if action == "remove" else permission.hrbp_employee_no
    old_scope = "、".join((before or {}).get("scope") or []) or "—"
    current_scope = "、".join(permission.scope or []) or "—"
    try:
        actor_no = await resolve_performance_employee_no(db, context)
    except PerformanceIdentityMappingConflict:
        actor_no = None
    people = NoticePeople()
    actor = people.name(actor_no, context.display_name)
    if action == "change":
        body = f"{actor}已修改你的 HRBP 权限\n周期：{cycle.name}\n修改前权限范围：{old_scope}\n修改后权限范围：{current_scope}"
    else:
        verb, scope = ("删除你的", old_scope) if action == "remove" else ("为你新增", current_scope)
        body = f"{actor}已{verb} HRBP 权限\n周期：{cycle.name}\n权限范围：{scope}"
    path = _management_path(cycle) if action != "remove" and await _has_hrbp_team(db, cycle, recipient) else None
    await enqueue(db, "hrbp_permission", f"{permission.id}:{action}:{uuid4().hex}", recipient,
        "HRBP 权限变更通知", people.render(body), path, guard={"type": "people:hrbp", "cycle_ref": cycle.cycle_ref,
            "cycle_id": cycle.id, "requires_team": path is not None, "active": action != "remove",
            "scope": list(permission.scope or []) if action != "remove" else [],
            "invisible_people": list(permission.invisible_people or []) if action != "remove" else []})


def snapshot_reply(cycle_name, fields, success):
    if fields is None:
        return "你已成功更新人员与部门信息", f"{cycle_name}周期内的人员与部门信息已更新，可前往查看。"
    labels = {"job_family": "序列", "position_level": "职级", "direct_supervisor": "直属上级", "department": "部门"}
    label = "、".join(labels[field] for field in dict.fromkeys(fields))
    if success:
        return "人员信息更新成功", f"{cycle_name} 周期内指定人员的{label}已更新，可前往查看。"
    return "人员信息更新失败", f"{cycle_name} 周期内指定人员的{label}更新失败，可前往飞书绩效重试。"


async def snapshot_notice(db, cycle, context, *, success=True, fields=None):
    from app.performance.auth_context import PerformanceIdentityMappingConflict, resolve_performance_employee_no
    from app.performance.lifecycle_notifications import enqueue

    try:
        recipient = await resolve_performance_employee_no(db, context)
    except PerformanceIdentityMappingConflict:
        return
    if not recipient:
        return
    title, body = snapshot_reply(cycle.name, fields, success)
    path = f"/performance/settings/cycles/{cycle.id}/people-and-departments"
    await enqueue(db, "snapshot_update", f"{cycle.id}:{uuid4().hex}", recipient, title, body, path,
        guard={"type": "people:cycle", "cycle_id": cycle.id})


async def snapshot_failure(db, cycle, context, fields):
    from sqlalchemy.exc import SQLAlchemyError

    await db.rollback()
    try:
        await snapshot_notice(db, cycle, context, fields=fields, success=False)
        await db.commit()
    except SQLAlchemyError:
        await db.rollback()


def digest_window(now, enabled_since):
    local = now.astimezone(SHANGHAI)
    end = datetime.combine(local.date(), time(19), SHANGHAI)
    if not end <= local < end + timedelta(minutes=30):
        return None
    start = max(end - timedelta(days=1), enabled_since)
    return (start, end) if start < end else None


async def collect_daily_member_changes(db, now, *, enabled_since):
    from app.performance.lifecycle_notifications import enqueue

    window = digest_window(now, enabled_since)
    if window is None:
        return 0
    start, end = window
    audit, project = PerformanceAuditEvent, PerformanceProject
    rows = (await db.execute(select(audit, project).join(project,
        (project.project_ref == audit.subject_ref) & (project.cycle_ref == audit.cycle_ref),
    ).where(audit.event_type.in_(("PROJECT_REVIEWEE_ADDED", "PROJECT_REVIEWEE_REMOVED")),
        audit.subject_type == "PERFORMANCE_PROJECT", audit.event_at >= start, audit.event_at < end,
        project.status == PROJECT_STATUS_STARTED).order_by(audit.event_at, audit.id))).all()
    changes = {}
    projects = {}
    for event, row in rows:
        state = event.after_state or {}
        if (state.get("identity_switch") or state.get("project_id") != row.id or not event.employee_no):
            continue
        projects[row.id] = row
        changes.setdefault(row.id, []).append(event)
    count = 0
    for project_id, events in changes.items():
        row = projects[project_id]
        if not await _can_manage(db, row, "project_admin", "performance.frontend.data-view"):
            continue
        person = PerformanceAuthorizationSnapshotPerson
        snapshot = PerformanceAuthorizationSnapshot
        people = (await db.execute(select(person).join(snapshot, snapshot.id == person.snapshot_id).where(
            snapshot.cycle_ref == row.cycle_ref,
            (person.employee_no.in_({event.employee_no for event in events} | {event.actor_ref for event in events})) |
            person.portal_user_id.in_({int(event.actor_ref) for event in events if event.actor_type == "PORTAL_USER" and event.actor_ref.isdigit()}),
        ))).scalars().all()
        names = {item.employee_no: item.display_name for item in people}
        portal_names = {str(item.portal_user_id): item.display_name for item in people if item.portal_user_id}
        portal_refs = {}
        for item in people:
            if item.portal_user_id:
                portal_refs.setdefault(str(item.portal_user_id), set()).add(item.employee_no)
        notice_people = NoticePeople()
        lines = []
        for event in events:
            member_name = (event.after_state or {}).get("display_name") or names.get(event.employee_no)
            if not member_name:
                continue
            actor = names.get(event.actor_ref) if event.actor_type == "EMPLOYEE" else portal_names.get(event.actor_ref)
            refs = portal_refs.get(event.actor_ref, ()) if event.actor_type == "PORTAL_USER" else ()
            actor_no = event.actor_ref if event.actor_type == "EMPLOYEE" else next(iter(refs)) if len(refs) == 1 else None
            action = "新增了" if event.event_type == "PROJECT_REVIEWEE_ADDED" else "删除了"
            by = notice_people.name(actor_no, actor) if actor else ("系统" if event.actor_type == "SYSTEM" else "管理员")
            person_name = notice_people.name(event.employee_no, member_name)
            lines.append(f"• {by}{action}{person_name}")
        cycle = await _cycle(db, row)
        if not lines or cycle is None:
            continue
        path = "/performance/workbench?" + urlencode({"cycle_id": cycle.id, "project_id": row.id})
        for recipient in row.administrator_employee_nos or []:
            if not await confirmed_project_administrator(db, row, recipient):
                continue
            count += await enqueue(db, "member_change", f"{row.id}:{_day(end)}", recipient, f"{_day(end)}绩效人员变动",
                notice_people.render(f"{bold_card_name(row.name)} 发生 {len(lines)} 次人员变动：\n" + "\n".join(lines)), path,
                due_at=end, expires_at=end + timedelta(hours=2), guard={"type": "people:admin", "project_id": row.id})
    return count


async def _latest_member(db, project, employee_no):
    from app.performance import projects_router as shared

    return await db.scalar(select(PerformanceProjectMember).where(
        PerformanceProjectMember.snapshot_id == shared._latest_member_snapshot_statement(project.id),
        PerformanceProjectMember.employee_no == employee_no,
    ))


async def _can_receive_late_feedback(db, source, target, target_node, source_node, project, recipient, now, submitted_at):
    from app.performance import projects_router as shared

    if (target is None or target_node is None or source_node is None or target.revoked_at is not None
            or source.status != "completed" or source.task_kind != "evaluation"
            or target.task_kind != "evaluation" or not target.submitted_at
            or target.project_id != source.project_id or target.node_snapshot_id != target_node.id
            or target_node.project_id != project.id or source_node.project_id != project.id
            or source.node_snapshot_id != source_node.id or _role(source_node) != ROLE_REVIEWER_360
            or source.project_id != project.id or source.cycle_ref != project.cycle_ref
            or target.cycle_ref != project.cycle_ref or target.target_employee_no != source.target_employee_no
            or target.member_snapshot_id != source.member_snapshot_id
            or not await shared._task_handler_allowed(db, target, recipient)):
        return False
    start, end = shared._task_window(target, target_node, project)
    if end is None or now > end or (start is not None and now < start):
        return False
    submitted = await db.scalar(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.cycle_ref == project.cycle_ref,
        PerformanceAuditEvent.employee_no == target.target_employee_no,
        PerformanceAuditEvent.event_type == "PERFORMANCE_TASK_SUBMITTED",
        PerformanceAuditEvent.subject_type == "PERFORMANCE_NODE_TASK",
        PerformanceAuditEvent.subject_ref == str(target.id),
        PerformanceAuditEvent.actor_type == "EMPLOYEE",
        PerformanceAuditEvent.actor_ref == recipient,
        PerformanceAuditEvent.event_at <= submitted_at,
    ).limit(1))
    if submitted is None:
        return False
    template = await shared._self_summary_template(target, target_node, db)
    relation = shared._viewable_node_reference(template, source_node.node_id)
    if not relation:
        return False
    payload = await shared._reviewer_360_reference(project, source.member_snapshot_id,
        source.target_employee_no, source_node, [source], relation, db, viewer_ref=recipient)
    return bool(payload["reviewers"])


def _late_feedback_slot(submitted_at):
    local = submitted_at.astimezone(SHANGHAI)
    due = datetime.combine(local.date(), time(11), SHANGHAI)
    return due if local < due else due + timedelta(days=1)


async def enqueue_late_feedback(db, task, node, project, *, first_submission, actor_ref=None):
    from app.identity_switch.service import current_switch
    from app.performance import projects_router as shared
    from app.performance.lifecycle_notifications import enqueue

    if (not first_submission or project is None or project.status != PROJECT_STATUS_STARTED
            or task.task_kind != "evaluation" or node is None or _role(node) != ROLE_REVIEWER_360
            or current_switch.get() is not None):
        return
    _, deadline = shared._task_window(task, node, project)
    if deadline is None or task.submitted_at is None or task.submitted_at <= deadline:
        return
    due = _late_feedback_slot(task.submitted_at)
    await enqueue(db, "late_360_feedback_source", str(task.id), actor_ref or task.handler_ref,
        "", "", due_at=due, expires_at=due + timedelta(hours=2),
        guard={"project_id": project.id, "source_task": task.id, "submitted_at": task.submitted_at.isoformat()})


async def _late_feedback_targets(db, source, project, source_node, submitter, submitted_at, now):
    from app.performance import projects_router as shared

    audit, task, node = PerformanceAuditEvent, PerformanceNodeTask, PerformanceProjectNodeSnapshot
    submitted_before_source = select(audit.id).where(
        audit.event_type == "PERFORMANCE_TASK_SUBMITTED", audit.subject_type == "PERFORMANCE_NODE_TASK",
        audit.cycle_ref == project.cycle_ref, audit.employee_no == source.target_employee_no,
        audit.subject_ref == task.id.cast(audit.subject_ref.type), audit.event_at <= submitted_at,
    ).correlate(task).exists()
    rows = (await db.execute(select(task, node).join(node, node.id == task.node_snapshot_id)
        .where(task.project_id == project.id, task.cycle_ref == project.cycle_ref,
            task.member_snapshot_id == source.member_snapshot_id, task.target_employee_no == source.target_employee_no,
            task.task_kind == "evaluation", task.revoked_at.is_(None), task.submitted_at.is_not(None),
            task.id != source.id, submitted_before_source).order_by(node.node_order, task.id))).all()
    targets = {}
    for previous, previous_node in rows:
        for recipient in await shared._task_handlers(db, previous):
            if recipient != submitter and recipient not in targets and await _can_receive_late_feedback(
                    db, source, previous, previous_node, source_node, project, recipient, now, submitted_at):
                targets[recipient] = (previous.id, previous_node)
    return targets


async def collect_late_feedback_notices(db, now):
    from app.performance.lifecycle_notifications import enqueue

    notice = PerformanceLifecycleNotification
    project_key = notice.payload["guard"]["project_id"].as_integer()
    ready = (notice.kind == "late_360_feedback_source", notice.status == "pending", notice.due_at <= now, notice.expires_at > now)
    project_ids = (await db.scalars(select(project_key).where(*ready).distinct().limit(25))).all()
    count = 0
    for project_id in sorted(project_ids):
        project = await db.scalar(select(PerformanceProject).where(PerformanceProject.id == project_id).with_for_update(skip_locked=True))
        if project is None:
            continue
        cycle = await _cycle(db, project)
        sources = (await db.scalars(select(notice).where(*ready, project_key == project_id)
            .order_by(notice.due_at, notice.id).with_for_update())).all()
        groups = {}
        for row in sources:
            row.status, row.outcome = "skipped", "NOT_AUTHORIZED"
            if cycle is None or project.status != PROJECT_STATUS_STARTED:
                continue
            guard = row.payload["guard"]
            source = await db.get(PerformanceNodeTask, guard["source_task"])
            if (source is None or source.project_id != project.id or source.cycle_ref != project.cycle_ref
                    or source.task_kind != "evaluation" or source.revoked_at is not None or source.submitted_at is None):
                continue
            source_node = await db.get(PerformanceProjectNodeSnapshot, source.node_snapshot_id)
            member = await _latest_member(db, project, source.target_employee_no)
            if source_node is None or member is None or member.snapshot_id != source.member_snapshot_id:
                continue
            submitted_at = datetime.fromisoformat(guard["submitted_at"])
            for recipient, (task_id, node) in (await _late_feedback_targets(
                    db, source, project, source_node, row.recipient, submitted_at, now)).items():
                group = groups.setdefault((recipient, row.due_at), {"members": {}, "pairs": [], "node": node})
                employee, name, total = group["members"].get(member.id, (source.target_employee_no, member.display_name, 0))
                group["members"][member.id] = (employee, name, total + 1)
                group["pairs"].append([source.id, task_id, guard["submitted_at"]])
                if (node.node_order, node.id) < (group["node"].node_order, group["node"].id):
                    group["node"] = node
                row.outcome = "MERGED"
        for (recipient, due), group in groups.items():
            people = NoticePeople()
            lines = "\n".join(f"{people.name(employee, name)}收到 {total} 条新评价" for employee, name, total in group["members"].values())
            body = people.render(f"有成员收到新的 360 评价，可前往查看评价详情。\n{lines}\n\n{cycle_lines(cycle)}")
            count += await enqueue(db, "late_360_feedback", [project.id, due.isoformat()], recipient,
                "被评估人收到新的 360 评价", body,
                _review_path(cycle, project, group["node"]), due_at=due, expires_at=due + timedelta(hours=2),
                guard={"type": "people:late_360", "project_id": project.id, "pairs": group["pairs"]})
    return count


async def invite_notice(db, project, task, node, actor, evaluation, invite_due, now):
    from app.performance.lifecycle_notifications import enqueue

    if invite_due is None or evaluation.submitted_at is not None:
        return
    if now < invite_due and not await _last_day_todo_sent(db, project, node, evaluation.handler_ref, invite_due, now):
        return
    cycle = await _cycle(db, project)
    inviter = await _snapshot_person(db, project.cycle_ref, actor.actor_ref)
    reviewee = await _latest_member(db, project, task.target_employee_no)
    if not getattr(cycle, "id", None) or inviter is None or reviewee is None or reviewee.snapshot_id != evaluation.member_snapshot_id:
        return
    due_label = invite_due.astimezone(SHANGHAI).strftime("%Y-%m-%d %H:%M")
    people = NoticePeople()
    sender = people.name(actor.actor_ref, inviter.display_name)
    target = people.name(task.target_employee_no, reviewee.display_name)
    await enqueue(db, "late_360_invite", str(evaluation.id), str(evaluation.handler_ref), "360° 评估邀请",
        people.render(f"{sender} 邀请你对 {target} 进行 360° 评估。\n截止时间：{due_label}\n{cycle_lines(cycle)}"),
        _review_path(cycle, project, node), guard={"type": "people:invite", "project_id": project.id, "task_id": evaluation.id})


async def _last_day_todo_sent(db, project, node, reviewer, invite_due, now):
    from app.performance.models import PerformanceLifecycleNotification as Notice

    if _day(invite_due) != _day(now):
        return False
    start = datetime.combine(now.astimezone(SHANGHAI).date(), time.min, SHANGHAI)
    covered = select(PerformanceNodeTask.id).where(
        PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.node_snapshot_id == node.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref,
        Notice.payload["guard"]["ids"].contains(func.jsonb_build_array(PerformanceNodeTask.id)),
    ).correlate(Notice).exists()
    return await db.scalar(select(Notice.id).where(Notice.kind == "todo", Notice.recipient == reviewer,
        Notice.status == "sent", Notice.outcome == "DELIVERED", Notice.claimed_at >= start, covered).limit(1)) is not None


async def removed_reviewer_notice(db, project, task, node, actor, evaluation, event, revoked_at):
    from app.performance.lifecycle_notifications import enqueue

    original = (event.after_state or {}).get("assigned_by_ref") if event is not None else None
    if not original or original in {actor.actor_ref, task.target_employee_no} or event.actor_type == "SYSTEM":
        return
    cycle = await _cycle(db, project)
    operator = await _snapshot_person(db, project.cycle_ref, actor.actor_ref)
    reviewer = await _snapshot_person(db, project.cycle_ref, str(evaluation.handler_ref))
    member = await _latest_member(db, project, task.target_employee_no)
    if not all((cycle, operator, reviewer, member)):
        return
    people = NoticePeople()
    sender = people.name(actor.actor_ref, operator.display_name)
    target = people.name(task.target_employee_no, member.display_name)
    removed = people.name(evaluation.handler_ref, reviewer.display_name)
    body = people.render(f"{sender} 删除了你为 {target} 邀请的 360° 评估人 {removed} ，如有疑问，请与删除操作人沟通或再次邀请。\n{cycle_lines(cycle)}")
    await enqueue(db, "removed_360_reviewer", f"{evaluation.id}:{revoked_at.isoformat()}", original, "360° 评估人被删除",
        body,
        "/performance/workbench?" + urlencode({"cycle_id": cycle.id}), button_text="前往查看", guard={"type": "people:removed_invite",
            "project_id": project.id, "task_id": evaluation.id, "source_event": event.id, "node_id": node.node_id})


async def _leaver_members(db, project, reviewer, task_ids, now):
    from app.performance import projects_router as shared
    from app.performance.member_reminders import _writable_handlers

    if not task_ids:
        return {}
    person = await _snapshot_person(db, project.cycle_ref, reviewer)
    if person is None or person.live_employment_status != "离职":
        return {}
    snapshot = await db.scalar(select(PerformanceAuthorizationSnapshot).where(
        PerformanceAuthorizationSnapshot.cycle_ref == project.cycle_ref,
        PerformanceAuthorizationSnapshot.status == "LOCKED",
    ))
    if snapshot is None or snapshot.locked_at is None or snapshot.locked_at > now:
        return {}
    nodes = (await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
    ))).scalars().all()
    from app.performance.reconsideration_service import submission_window
    result_view = next((node for node in nodes if node.node_type == "result_view"), None)
    reconsideration = next((node for node in nodes if node.node_type == "result_reconsideration"), None)
    cutoff = shared._parse_time((shared._node_timing(project, reconsideration) or {}).get("end_at")) if reconsideration else None
    if cutoff is None and result_view is not None:
        cutoff = submission_window(project, reconsideration or result_view, result_view_node=result_view)[1]
    if cutoff is None or now > cutoff:
        return {}
    active_nodes = {node.id for node in nodes if node.node_type in {"evaluation", "result_communication"} and _role(node) == ROLE_LINE_MANAGER}
    tasks = (await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.cycle_ref == project.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == shared._latest_member_snapshot_statement(project.id),
        PerformanceNodeTask.node_snapshot_id.in_(active_nodes), PerformanceNodeTask.revoked_at.is_(None),
        PerformanceNodeTask.id.in_(task_ids), PerformanceNodeTask.handler_ref == reviewer,
        PerformanceNodeTask.status == "pending", PerformanceNodeTask.submitted_at.is_(None),
    ))).scalars().all()
    affected = {}
    for task in tasks:
        member = await _latest_member(db, project, task.target_employee_no)
        if member is None:
            continue
        peer_tasks = (await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id, PerformanceNodeTask.node_snapshot_id == task.node_snapshot_id,
            PerformanceNodeTask.target_employee_no == task.target_employee_no, PerformanceNodeTask.revoked_at.is_(None),
        ))).scalars().all()
        if any(shared._task_completed(peer) for peer in peer_tasks):
            continue
        has_other = False
        for peer in peer_tasks:
            for alternate in _writable_handlers(peer, await shared._task_delegations(db, peer.id)) - {reviewer}:
                employee = await _snapshot_person(db, project.cycle_ref, alternate)
                if employee is not None and (employee.live_employment_status or employee.employment_status) not in {"离职", "已离职", "dismissed", "dimissed", "departed"}:
                    has_other = True
                    break
            if has_other:
                break
        if not has_other:
            affected[task.id] = member
    return affected


async def collect_leaver_notices(db, now, *, enabled_since):
    from app.performance import projects_router as shared
    from app.performance.lifecycle_notifications import enqueue

    local = now.astimezone(SHANGHAI)
    if local.minute != 0 or now < enabled_since:
        return 0
    task, project = PerformanceNodeTask, PerformanceProject
    person = aliased(PerformanceAuthorizationSnapshotPerson)
    snapshot = PerformanceAuthorizationSnapshot
    rows = (await db.execute(select(task.id, task.handler_ref, project).join(project, project.id == task.project_id)
        .join(snapshot, snapshot.cycle_ref == project.cycle_ref)
        .join(person, (person.snapshot_id == snapshot.id) & (person.employee_no == task.handler_ref))
        .where(project.status == PROJECT_STATUS_STARTED, snapshot.status == "LOCKED", snapshot.locked_at <= now,
            task.cycle_ref == project.cycle_ref, task.member_snapshot_id == shared._latest_member_snapshot_statement(project.id),
            task.revoked_at.is_(None), task.status == "pending", task.submitted_at.is_(None),
            task.task_kind.in_(("evaluation", "result_communication")), person.live_employment_status == "离职",
            person.employment_status.is_distinct_from("离职"),
            person.updated_at >= enabled_since, person.updated_at >= snapshot.locked_at,
        ).order_by(project.id, task.handler_ref, task.id))).all()
    batches = {}
    for task_id, reviewer, row in rows:
        batches.setdefault((row.id, reviewer), (row, []))[1].append(task_id)
    groups = {}
    for (_, reviewer), (row, ids) in batches.items():
        if not await _can_manage(db, row, "hrbp", "performance.frontend.data-view"):
            continue
        affected = await _leaver_members(db, row, reviewer, ids, now)
        if not affected:
            continue
        cycle = await _cycle(db, row)
        handler = await _snapshot_person(db, row.cycle_ref, reviewer)
        if cycle is None or handler is None:
            continue
        scopes = await load_cycle_hrbp_scopes(db, row.cycle_ref)
        for task_id, member in affected.items():
            for recipient in matching_hrbp_employee_nos(member, scopes):
                group = groups.setdefault((cycle.id, reviewer, recipient), (cycle, handler, {}, {}))
                group[2][member.employee_no] = member.display_name
                group[3].setdefault(str(row.id), {})[str(task_id)] = member.employee_no
    count = 0
    for (cycle_id, reviewer, recipient), (cycle, handler, members, projects) in groups.items():
        people = NoticePeople()
        names = "、".join(people.name(employee, name) for employee, name in sorted(members.items()))
        leaver = people.name(reviewer, handler.display_name)
        body = people.render(f"{leaver}已离职，Ta 的 {len(members)} 名下级有绩效任务待完成，请将这些员工的绩效任务授权给他人完成。\n被评估人：{names}")
        count += await enqueue(db, "reviewer_offboarding", [cycle_id, reviewer], recipient, "评估人离职提醒",
            body,
            _management_path(cycle, tab="members"), due_at=now, expires_at=now + timedelta(hours=2), replace=True, scoped_link=True,
            guard={"type": "people:leaver_group", "cycle_id": cycle_id, "reviewer": reviewer, "projects": projects})
    return count


async def leaver_group_scope(db, recipient, guard):
    cycle = await db.get(PerformanceCycle, guard["cycle_id"])
    if cycle is None:
        return {}, False
    now = datetime.now(UTC)
    scopes = await load_cycle_hrbp_scopes(db, cycle.cycle_ref, recipient)
    visible, complete = {}, True
    for raw_id, tasks in guard["projects"].items():
        project_id = int(raw_id)
        project = await db.get(PerformanceProject, project_id)
        if (project is None or project.cycle_ref != cycle.cycle_ref or project.status != PROJECT_STATUS_STARTED
                or not await _can_manage(db, project, "hrbp", "performance.frontend.data-view")):
            complete = False
            continue
        affected = await _leaver_members(db, project, guard["reviewer"], {int(key) for key in tasks}, now)
        allowed = {str(task_id): member.employee_no for task_id, member in affected.items()
                   if tasks.get(str(task_id)) == member.employee_no and recipient in matching_hrbp_employee_nos(member, scopes)}
        complete = complete and allowed == tasks
        if allowed:
            visible[project_id] = set(allowed.values())
    return visible, complete


async def guard_allows(db, recipient, guard):
    from app.performance import projects_router as shared

    kind = guard["type"]
    if kind == "people:cycle":
        return await db.get(PerformanceCycle, guard["cycle_id"]) is not None
    if kind == "people:hrbp":
        row = await db.scalar(select(PerformanceHrbpPermission).where(
            PerformanceHrbpPermission.cycle_ref == guard["cycle_ref"], PerformanceHrbpPermission.hrbp_employee_no == recipient,
        ))
        if not guard["active"]:
            return row is None
        if (row is None or list(row.scope or []) != guard["scope"]
                or list(row.invisible_people or []) != guard["invisible_people"]):
            return False
        if not guard["requires_team"]:
            return True
        cycle = await db.get(PerformanceCycle, guard["cycle_id"])
        return cycle is not None and await _has_hrbp_team(db, cycle, recipient)
    if kind == "people:leaver_group":
        visible, complete = await leaver_group_scope(db, recipient, guard)
        return bool(visible) and complete
    project = await db.get(PerformanceProject, guard["project_id"])
    if project is None or project.status != PROJECT_STATUS_STARTED:
        return False
    if kind == "people:admin":
        return (await _can_manage(db, project, "project_admin", "performance.frontend.data-view")
            and await confirmed_project_administrator(db, project, recipient))
    if kind == "people:late_360":
        now = datetime.now(UTC)
        for source_id, target_id, submitted_at in guard["pairs"]:
            source = await db.get(PerformanceNodeTask, source_id)
            target = await db.get(PerformanceNodeTask, target_id)
            if not source or not target or source.revoked_at is not None or source.submitted_at is None:
                return False
            member = await _latest_member(db, project, source.target_employee_no)
            if member is None or member.snapshot_id != source.member_snapshot_id:
                return False
            if not await _can_receive_late_feedback(db, source, target,
                    await db.get(PerformanceProjectNodeSnapshot, target.node_snapshot_id),
                    await db.get(PerformanceProjectNodeSnapshot, source.node_snapshot_id),
                    project, recipient, now, datetime.fromisoformat(submitted_at)):
                return False
        return bool(guard["pairs"])
    if kind == "people:leaver":
        if not await _can_manage(db, project, "hrbp", "performance.frontend.data-view"):
            return False
        affected = await _leaver_members(db, project, guard["reviewer"], guard["task_ids"], datetime.now(UTC))
        scopes = await load_cycle_hrbp_scopes(db, project.cycle_ref, recipient)
        return any(member.id == guard["member_id"] and recipient in matching_hrbp_employee_nos(member, scopes)
            for member in affected.values())
    if kind not in {"people:invite", "people:removed_invite"}:
        return False
    task = await db.get(PerformanceNodeTask, guard["task_id"])
    if task is None or task.project_id != project.id or task.cycle_ref != project.cycle_ref or task.submitted_at is not None:
        return False
    node = await db.get(PerformanceProjectNodeSnapshot, task.node_snapshot_id)
    member = await _latest_member(db, project, task.target_employee_no)
    if (node is None or node.project_id != project.id or _role(node) != ROLE_REVIEWER_360
            or member is None or member.snapshot_id != task.member_snapshot_id):
        return False
    if kind == "people:invite":
        return (task.revoked_at is None and task.source_type == "INVITE"
            and recipient in await shared._task_handlers(db, task))
    event = await db.get(PerformanceAuditEvent, guard["source_event"])
    if (event is None or event.event_type != "REVIEWER_360_INVITED" or event.cycle_ref != project.cycle_ref
            or event.employee_no != task.target_employee_no or event.subject_ref != task.handler_ref):
        return False
    state = event.after_state or {}
    return (state.get("assigned_by_ref") == recipient and state.get("project_id") == project.id
        and state.get("node_id") == node.node_id == guard["node_id"]
        and (task.revoked_at is not None or task.source_type == "VOLUNTARY"))
