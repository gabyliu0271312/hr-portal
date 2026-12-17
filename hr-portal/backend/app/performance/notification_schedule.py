"""Timed performance notices, collected by the shared scheduler in Beijing time."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select, tuple_
from sqlalchemy.orm import load_only

from app.performance.assessment_roles import ROLE_REVIEWEE, ROLE_REVIEWER_360, node_role_code
from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
from app.performance.lifecycle_notifications import bold_card_name
from app.performance.models import (
    PROJECT_STATUS_STARTED,
    PerformanceAuditEvent,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceCycle,
    PerformanceLifecycleNotification,
    PerformanceNodeTask,
    PerformanceNodeTaskAuthorization,
    PerformanceNotificationSetting,
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    PerformanceProjectNodeSnapshot,
    PerformanceRole,
)
from app.performance.notification_settings_router import ProgressDailyRule, TodoTaskRule
from app.performance.task_authorization_service import effective_handlers, task_handler_condition

BEIJING = ZoneInfo("Asia/Shanghai")
GRACE = timedelta(minutes=30)
START_TASK_CREATION_WINDOW = timedelta(minutes=3)
COMMUNICATION = "result_communication"
STAGE_START_TYPES = {
    "work_summary", "evaluation", "reviewer_360_invite", "reviewer_360_confirm",
    "calibration", COMMUNICATION,
}
SUPPORTED = STAGE_START_TYPES | {"result_reconsideration"}


def rule_slot(rule, now):
    return datetime.combine(now.astimezone(BEIJING).date(), time.fromisoformat(rule.time), BEIJING)


def _latest_rule_slot(rule, now):
    slot = rule_slot(rule, now)
    return slot - timedelta(days=1) if slot > now else slot


def _schedule_skip(rule, start, end, slot, now, *, todo=False):
    if not start or not end:
        return "MISSING_WINDOW"
    if slot < start:
        return "STAGE_NOT_STARTED"
    if slot == end:
        return "SCHEDULE_AT_DEADLINE"
    if slot > end or now >= end:
        return "STAGE_DEADLINE_REACHED"
    if todo and start.astimezone(BEIJING).date() == slot.date():
        return "STAGE_START_DAY"
    if not _frequency_matches(rule, end, slot):
        return "RULE_NOT_MATCHED"


def _rule_matches(rule, start, end, slot):
    return _schedule_skip(rule, start, end, slot, slot) is None


def _frequency_matches(rule, end, slot):
    today, deadline = slot.date(), end.astimezone(BEIJING).date()
    days = (deadline - today).days
    if rule.frequency == "daily":
        return days % rule.interval == 0
    if rule.frequency == "weekly":
        weeks = (days + today.weekday() - deadline.weekday()) // 7
        return slot.isoweekday() in rule.weekdays and weeks % rule.interval == 0
    if rule.day_kind == "working_day":
        if today.weekday() >= 5:
            return False
        weeks, remainder = divmod(days, 7)
        days = weeks * 5 + sum((today.weekday() + offset) % 7 < 5 for offset in range(remainder))
    return days in rule.days_before


def _communication_slot(deadline):
    local = deadline.astimezone(BEIJING)
    at_ten = datetime.combine(local.date(), time(10), BEIJING)
    return at_ten + timedelta(days=1) if at_ten < local else at_ten


def _due(slot, now, enabled_since):
    return enabled_since <= slot <= now < slot + GRACE


def _href(path, **query):
    return path + "?" + urlencode(query)


def _cycle_dates(cycle):
    return f"评估周期：{cycle.name}\n周期范围：{cycle.start_at.astimezone(BEIJING):%Y-%m-%d} - {cycle.end_at.astimezone(BEIJING):%Y-%m-%d}"


def _deadline(value):
    return value.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M（GMT+8）") if value else "未配置"


@dataclass(frozen=True)
class Work:
    task: PerformanceNodeTask
    node: PerformanceProjectNodeSnapshot
    project: PerformanceProject
    cycle: PerformanceCycle
    member: PerformanceProjectMember
    snapshot: PerformanceProjectMemberSnapshot
    start: datetime | None
    end: datetime | None
    completed: bool

    @property
    def order(self):
        return self.project.id, self.node.node_order, self.task.id


async def _work(db, ids=None, *, condition=None):
    from app.performance import projects_router as perf
    from app.performance.reconsideration_service import valid_reconsideration_task

    latest = select(
        PerformanceProjectMemberSnapshot.project_id,
        func.max(PerformanceProjectMemberSnapshot.id).label("snapshot_id"),
    ).group_by(PerformanceProjectMemberSnapshot.project_id).subquery()
    legacy_switch_start = select(PerformanceAuditEvent.id).where(
        PerformanceAuditEvent.event_type == "PERFORMANCE_PROJECT_STARTED",
        PerformanceAuditEvent.subject_type == "PERFORMANCE_PROJECT",
        PerformanceAuditEvent.subject_ref == PerformanceProject.project_ref,
        PerformanceAuditEvent.cycle_ref == PerformanceProject.cycle_ref,
        PerformanceAuditEvent.after_state.has_key("identity_switch"),
        ~PerformanceAuditEvent.after_state.contains({"identity_switch": {"formal_notifications": True}}),
    ).exists()
    stmt = select(
        PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject,
        PerformanceCycle, PerformanceProjectMember, PerformanceProjectMemberSnapshot,
    ).join(PerformanceProjectNodeSnapshot, and_(
        PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
        PerformanceProjectNodeSnapshot.project_id == PerformanceNodeTask.project_id,
        PerformanceProjectNodeSnapshot.node_type == PerformanceNodeTask.task_kind,
    )).join(PerformanceProject, and_(
        PerformanceProject.id == PerformanceNodeTask.project_id,
        PerformanceProject.cycle_ref == PerformanceNodeTask.cycle_ref,
    )).join(PerformanceCycle, PerformanceCycle.cycle_ref == PerformanceProject.cycle_ref).join(latest, and_(
        latest.c.project_id == PerformanceProject.id,
        latest.c.snapshot_id == PerformanceNodeTask.member_snapshot_id,
    )).join(PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == latest.c.snapshot_id
    ).join(PerformanceProjectMember, and_(
        PerformanceProjectMember.snapshot_id == latest.c.snapshot_id,
        PerformanceProjectMember.employee_no == PerformanceNodeTask.target_employee_no,
    )).where(
        PerformanceProject.status == PROJECT_STATUS_STARTED,
        ~legacy_switch_start,
        PerformanceNodeTask.revoked_at.is_(None),
        PerformanceNodeTask.status.in_(("pending", "completed")),
        PerformanceNodeTask.task_kind.in_(SUPPORTED),
        (PerformanceNodeTask.task_kind != "result_reconsideration") | valid_reconsideration_task(),
    ).options(load_only(
        PerformanceNodeTask.id, PerformanceNodeTask.project_id, PerformanceNodeTask.cycle_ref,
        PerformanceNodeTask.member_snapshot_id, PerformanceNodeTask.node_snapshot_id,
        PerformanceNodeTask.task_kind, PerformanceNodeTask.handler_ref, PerformanceNodeTask.target_employee_no,
        PerformanceNodeTask.status, PerformanceNodeTask.source_type, PerformanceNodeTask.phase_id,
        PerformanceNodeTask.available_at, PerformanceNodeTask.due_at, PerformanceNodeTask.created_at,
        PerformanceNodeTask.revoked_at, PerformanceNodeTask.submitted_at, PerformanceNodeTask.calibration_completed_at,
        PerformanceNodeTask.calibration_rule_completions,
    )).execution_options(populate_existing=True)
    if ids is not None:
        stmt = stmt.where(PerformanceNodeTask.id.in_(ids))
    if condition is not None:
        stmt = stmt.where(condition)
    result = []
    for task, node, project, cycle, member, snapshot in (await db.execute(stmt)).all():
        if node.node_type == "calibration" and not perf.calibration_task_scope(task, node):
            continue
        start, end = perf._task_window(task, node, project)
        completed = perf._calibration_completed(task, node) if node.node_type == "calibration" else perf._task_completed(task)
        result.append(Work(task, node, project, cycle, member, snapshot, start, end, completed))
    return result


async def _handlers(db, work, recipient=None):
    if not work:
        return {}
    task_ids = [item.task.id for item in work]
    grants = defaultdict(list)
    for grant in (await db.execute(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.task_id.in_(task_ids), PerformanceNodeTaskAuthorization.status == "ACTIVE",
    ))).scalars().all():
        grants[grant.task_id].append(grant)
    eligible = {}
    for item in work:
        task = item.task
        active = [grant for grant in grants[task.id] if grant.project_id == task.project_id and grant.cycle_ref == task.cycle_ref]
        writable = {grant.recipient_employee_no for grant in active if not grant.read_only and (
            task.task_kind != "calibration" or not (grant.authorization_settings or {}).get("calibration_completed_at"))}
        if not any(grant.authorization_type == "TRANSFER" for grant in active):
            writable.add(str(task.handler_ref))
        people = effective_handlers(task.handler_ref, active) & writable
        template = (item.node.config or {}).get("template") or {}
        if node_role_code({**template, "node_type": item.node.node_type}) != ROLE_REVIEWEE or task.handler_ref != task.target_employee_no:
            people.discard(task.target_employee_no)
        eligible[task.id] = ({recipient} & people) if recipient else people
    return await _active_people_by_task(db, work, eligible)


async def _active_people_by_task(db, work, eligible):
    all_people = {employee for people in eligible.values() for employee in people}
    active_people = defaultdict(set)
    if all_people:
        person = PerformanceAuthorizationSnapshotPerson
        rows = (await db.execute(select(person.snapshot_id, person.employee_no, person.employment_status, person.live_employment_status).where(
            person.snapshot_id.in_({item.snapshot.source_snapshot_id for item in work}), person.employee_no.in_(all_people),
        ))).all()
        for snapshot_id, employee, frozen_status, live_status in rows:
            if (live_status or frozen_status) not in {"离职", "已离职", "dismissed", "dimissed", "departed", "terminated", "offboarded"}:
                active_people[snapshot_id].add(employee)
    return {item.task.id: set(eligible[item.task.id]) & active_people[item.snapshot.source_snapshot_id] for item in work}


async def _management(db, work, *, include_admin=True, recipient=None):
    from app.performance.project_administrators import confirmed_project_administrator

    wanted = ("performance.hrbp", "performance.project_admin") if include_admin else ("performance.hrbp",)
    roles = (await db.execute(select(PerformanceRole).where(
        PerformanceRole.code.in_(wanted), PerformanceRole.role_type == "MANAGEMENT", PerformanceRole.is_active.is_(True),
    ))).scalars().all()
    progress_roles = {role.code.removeprefix("performance.") for role in roles
                      if "performance.frontend.progress" in (role.function_permission_keys or [])}
    scopes = {}
    verified = {}
    output = {}
    for item in work:
        project = item.project
        data_managers = (project.settings or {}).get("data_managers", ["HRBP"])
        hrbps, admins = set(), set()
        if "hrbp" in progress_roles and "HRBP" in data_managers:
            if project.cycle_ref not in scopes:
                scopes[project.cycle_ref] = await load_cycle_hrbp_scopes(db, project.cycle_ref, employee_no=recipient)
            hrbps = matching_hrbp_employee_nos(item.member, scopes[project.cycle_ref])
        if "project_admin" in progress_roles and "PROJECT_ADMIN" in data_managers:
            if project.id not in verified:
                verified[project.id] = {employee for employee in (project.administrator_employee_nos or [])
                                        if (recipient is None or employee == recipient)
                                        and await confirmed_project_administrator(db, project, employee)}
            admins = verified[project.id] - hrbps
        output[item.task.id] = {**dict.fromkeys(admins, "project_admin"), **dict.fromkeys(hrbps, "hrbp")}
        output[item.task.id].pop(item.task.target_employee_no, None)
    active = await _active_people_by_task(db, work, output)
    return {task_id: {employee: roles[employee] for employee in active[task_id]} for task_id, roles in output.items()}


async def _active_pending(db, work):
    from app.performance import projects_router as perf
    from app.performance.reviewer_360_task_service import previous_ready

    if work.completed:
        return False
    if work.node.node_type == "result_reconsideration":
        return await perf._completion_reconsideration_valid(db, work.task)
    if work.node.node_type in {"reviewer_360_invite", "reviewer_360_confirm"}:
        return await previous_ready(db, work.task, work.node)
    return work.node.node_type != "evaluation" or not await perf._final_result_locked(work.task, work.node, db)


def _groups(items, key):
    grouped = defaultdict(list)
    for item in items:
        grouped[key(item)].append(item)
    return grouped


def _unique_members(items):
    return {(item.project.id, item.task.target_employee_no) for item in items}


async def _progress_grants(db, items):
    from app.performance.projects_router import _calibration_progress_grants

    snapshots = {item.task.member_snapshot_id for item in items if item.node.node_type == "calibration"}
    return await _calibration_progress_grants(db, snapshots) if snapshots else {}


def _progress(items, grants):
    from app.performance import projects_router as perf
    from app.performance.calibration_workspace_service import management_progress

    completed = total = 0
    pending = []
    for group in _groups(items, lambda item: (item.project.id, item.node.id, item.task.phase_id)).values():
        first, tasks = group[0], [item.task for item in group]
        if first.node.node_type == "calibration":
            done, size, outstanding = management_progress(first.project, first.node, tasks, grants)
            pending.extend(item for item in group if item.task.id in outstanding)
        else:
            done, size = perf._completion_task_counts(tasks)
            pending.extend(item for item in group if not item.completed)
        completed += done
        total += size
    return pending, f"{100 * completed / total:.2f}%" if total else "0.00%"


def _daily_content(items, grants):
    included, pending = [], []
    lines = ["截至现在，你支持团队的绩效评估完成情况如下，请根据实际情况，提醒你支持的团队尽快完成。"]
    for project_items in _groups(sorted(items, key=lambda item: item.order), lambda item: item.project.id).values():
        stage_lines = []
        for grp in _groups(project_items, lambda item: (item.node.id, item.task.phase_id)).values():
            outstanding, rate = _progress(grp, grants)
            if outstanding:
                stage_lines.extend([f"• {bold_card_name(grp[0].node.name)}", f"待完成：{len(_unique_members(outstanding))} 人 完成率：{rate}"])
                included.extend(grp)
                pending.extend(outstanding)
        if stage_lines:
            lines.extend(["", bold_card_name(project_items[0].project.name), *stage_lines])
    if not included:
        return None
    lines.extend(["", _cycle_dates(items[0].cycle)])
    return {"body": "\n".join(lines), "guard": _guard("progress_daily", included, pending=pending, role="hrbp")}


def _guard(mode, items, *, pending=None, role=None):
    return {"type": "schedule", "mode": mode, "ids": sorted({item.task.id for item in items}),
            "pending": sorted({item.task.id for item in (items if pending is None else pending)}),
            "windows": {str(item.task.id): _window_key(item) for item in items}, "role": role}


def _window_key(item):
    return [value.timestamp() if value is not None else None for value in (item.start, item.end)]


async def _current_items(db, recipient, guard, now, skips, *, daily):
    ids = set(guard["ids"])
    work = await _work(db, ids)
    if not work or len({item.cycle.id for item in work}) != 1:
        if skips is not None:
            skips["TASK_SCOPE_INVALID"] += 1
        return []
    if skips is not None and len(work) < len(ids):
        skips["TASK_NO_LONGER_ELIGIBLE"] += len(ids) - len(work)
    if daily:
        roles = await _management(db, work, include_admin=False, recipient=recipient)
        permitted = {key for key, people in roles.items() if people.get(recipient) == "hrbp"}
    else:
        handlers = await _handlers(db, work, recipient=recipient)
        permitted = {key for key, people in handlers.items() if recipient in people}
    items = []
    for item in work:
        task_id = item.task.id
        if task_id not in ids or (guard.get("windows") or {}).get(str(task_id)) != _window_key(item):
            reason = "TASK_WINDOW_CHANGED"
        elif not item.end or (daily and not item.start):
            reason = "MISSING_WINDOW"
        elif item.start and now < item.start:
            reason = "STAGE_NOT_STARTED"
        elif now >= item.end:
            reason = "STAGE_DEADLINE_REACHED"
        elif task_id not in permitted:
            reason = "PERMISSION_REVOKED"
        elif not daily and not await _active_pending(db, item):
            reason = "TASK_COMPLETED_BEFORE_SEND" if item.completed else "TASK_NOT_ACTIONABLE"
        else:
            items.append(item)
            continue
        if skips is not None:
            skips[reason] += 1
    return items


async def refresh_progress_daily(db, recipient, payload, now, *, skips=None):
    guard = payload.get("guard") or {}
    ids = set(guard.get("ids") or ())
    pending = set(guard.get("pending") or ())
    if (guard.get("type") != "schedule" or guard.get("mode") != "progress_daily" or guard.get("role") != "hrbp"
            or not pending or not pending <= ids):
        return None
    items = await _current_items(db, recipient, guard, now, skips, daily=True)
    if not items:
        return None
    content = _daily_content(items, await _progress_grants(db, items))
    if not content:
        if skips is not None:
            skips["NO_PENDING_TASKS"] += 1
        return None
    return {**payload, **content}


async def validate_schedule_guard(db, recipient, guard, now):
    mode = guard.get("mode")
    ids, pending = set(guard.get("ids") or []), set(guard.get("pending") or [])
    if mode not in {"progress_daily", "communication_executor", "communication_management"} or not ids or not pending:
        return False
    settings = await db.get(PerformanceNotificationSetting, 1)
    if settings is not None and (not settings.feishu_push_enabled or mode == "progress_daily" and not settings.progress_daily_notification_enabled):
        return False
    if mode == "progress_daily":
        refreshed = await refresh_progress_daily(db, recipient, {"guard": guard}, now)
        return refreshed is not None and refreshed["guard"] == guard
    work = await _work(db, ids)
    if {item.task.id for item in work} != ids or not pending <= ids:
        return False
    if any(guard.get("windows", {}).get(str(item.task.id)) != _window_key(item) for item in work):
        return False
    is_management = mode == "communication_management"
    access = await (_management(db, work, recipient=recipient)
                    if is_management else _handlers(db, work, recipient=recipient))
    for item in work:
        task_id = item.task.id
        if recipient not in access.get(task_id, {}):
            return False
        if is_management and access[task_id][recipient] != guard.get("role"):
            return False
        if task_id in pending and (item.completed or not is_management and not await _active_pending(db, item)):
            return False
        if task_id not in pending and not item.completed:
            return False
        if item.node.node_type != COMMUNICATION or item.end is None or item.end > now:
            return False
    return True


def _stage_eligible(item):
    if item.node.node_type not in STAGE_START_TYPES:
        return False
    return not (item.task.source_type == "VOLUNTARY" and item.node.node_type == "evaluation"
                and node_role_code((item.node.config or {}).get("template") or {}) == ROLE_REVIEWER_360)


def _body_for_stages(items):
    lines = []
    for project_items in _groups(sorted(items, key=lambda item: item.order), lambda item: item.project.id).values():
        lines.extend(["", bold_card_name(project_items[0].project.name)])
        for node_items in _groups(project_items, lambda item: (item.node.id, item.task.phase_id)).values():
            ends = [item.end for item in node_items if item.end]
            lines.extend([f"• {bold_card_name(node_items[0].node.name)}", f"截止时间：{_deadline(min(ends) if ends else None)}"])
    return "请尽快前往绩效系统，依次完成以下环节。" + "\n".join(lines) + "\n\n" + _cycle_dates(items[0].cycle)


async def refresh_stage_start(db, recipient, payload, now):
    guard = payload.get("guard") or {}
    ids = set(guard.get("ids") or ())
    if guard.get("type") != "schedule" or guard.get("mode") != "stage_start" or not ids or set(guard.get("pending") or ()) != ids:
        return None
    work = await _work(db, ids)
    items = [item for item in work if _stage_eligible(item)]
    if not items or len({item.cycle.id for item in items}) != 1:
        return None
    missing = ids - {item.task.id for item in work}
    if missing:
        task = PerformanceNodeTask
        revoked = await db.scalars(select(task.id).where(
            task.id.in_(missing), task.revoked_at.is_not(None),
            or_(task.task_kind == "result_reconsideration",
                and_(task.task_kind == "evaluation", task.source_type == "VOLUNTARY")),
        ))
        if set(revoked.all()) != missing:
            return None
    access = await _handlers(db, items, recipient=recipient)
    for item in items:
        if (recipient not in access.get(item.task.id, ())
                or (guard.get("windows") or {}).get(str(item.task.id)) != _window_key(item)
                or (item.start is not None and item.start > now)
                or (item.end is not None and item.end < now)
                or not await _active_pending(db, item)):
            return None
    if {item.task.id for item in items} == ids:
        return payload
    return {**payload, "body": _body_for_stages(items), "guard": _guard("stage_start", items)}


async def _recorded_stage_tasks(db, since):
    notice = PerformanceLifecycleNotification
    rows = (await db.execute(select(notice.recipient, notice.payload["guard"]["ids"]).where(
        notice.kind == "stage_start", notice.due_at >= since,
        notice.status.in_(("pending", "dispatching", "sent", "skipped", "unknown")),
    ))).all()
    recorded = defaultdict(set)
    for recipient, task_ids in rows:
        recorded[recipient].update(task_ids or ())
    return recorded


async def _project_start_times(db, work):
    audit = PerformanceAuditEvent
    projects = {item.project.project_ref for item in work}
    rows = (await db.execute(select(audit.cycle_ref, audit.subject_ref, func.min(audit.event_at)).where(
        audit.event_type == "PERFORMANCE_PROJECT_STARTED", audit.subject_type == "PERFORMANCE_PROJECT",
        audit.subject_ref.in_(projects),
    ).group_by(audit.cycle_ref, audit.subject_ref))).all()
    return {(cycle_ref, project_ref): started for cycle_ref, project_ref, started in rows}


def _effective_start(item, project_started):
    launched = project_started.get((item.project.cycle_ref, item.project.project_ref))
    if launched is None or item.start is None:
        return launched or item.start
    return max(launched, item.start)


async def _collect_stage(db, work, handlers, project_started, now, enabled_since, post):
    stages = defaultdict(list)
    for item in work:
        if (item.project.cycle_ref, item.project.project_ref) not in project_started or not _stage_eligible(item):
            continue
        effective_start = _effective_start(item, project_started)
        if (_due(effective_start, now, enabled_since) and (item.end is None or effective_start <= item.end)
                and item.task.created_at <= effective_start + START_TASK_CREATION_WINDOW):
            stages[item.cycle.id, effective_start].append(item)
    if not stages:
        return
    recorded = await _recorded_stage_tasks(db, min(start for _, start in stages))
    for (cycle_id, start), cohort in sorted(stages.items()):
        by_person = defaultdict(list)
        for item in cohort:
            if (item.end is None or item.end >= now) and await _active_pending(db, item):
                for recipient in handlers.get(item.task.id, ()):
                    if item.task.id not in recorded.get(recipient, ()):
                        by_person[recipient].append(item)
        stages_key = tuple(sorted({(item.project.id, item.node.id, item.task.phase_id) for item in cohort}))
        for recipient, items in by_person.items():
            await post("stage_start", f"{cycle_id}:{stages_key}", recipient, "绩效环节已启动", _body_for_stages(items),
                       _href("/performance/workbench", cycle_id=cycle_id), expires_at=start + GRACE, guard=_guard("stage_start", items))


def _todo_line(items, person_work, completed_invites, slot):
    from app.performance import projects_router as perf

    node = items[0].node
    ends = [item.end for item in items if item.end]
    deadline = _deadline(min(ends) if ends else None)
    pending = len(_unique_members(items))
    key = perf._completion_node_key(node)
    if node.node_type == "evaluation" and key == "review-360":
        invitations = [item for item in person_work if item.node.id == node.id and item.task.source_type == "INVITE"]
        new = _unique_members(item for item in invitations if slot - timedelta(days=1) < item.task.created_at <= slot)
        invited_pending = _unique_members(item for item in items if item.task.source_type == "INVITE")
        other_pending = pending - len(invited_pending)
        other = f"，另有 {other_pending} 人待评估" if other_pending else ""
        return f"• **360°环评**\n新增 {len(new)} 个邀请，共收到 {len(_unique_members(invitations))} 个邀请，还有 {len(invited_pending)} 人待评估{other}\n截止时间：{deadline}"
    if node.node_type == "reviewer_360_confirm":
        finished = len(completed_invites & _unique_members(items))
        return f"• **360°确认**\n{pending} 位下属的邀请关系待确认，其中 {finished} 人已完成邀请。\n最近截止时间：{deadline}"
    stage = bold_card_name(node.name)
    if key == "manager-review":
        return f"• {stage}\n还有 {pending} 人待评估\n最近截止时间：{deadline}"
    if node.node_type == COMMUNICATION:
        return f"• {stage}\n还有 {pending} 人待提交最终反馈\n最近截止时间：{deadline}"
    return f"• {stage}\n截止时间：{deadline}"


def _todo_body(items, person_work, completed_invites, slot):
    lines = ["你有未完成的绩效评估任务，请前往绩效系统完成。"]
    for project_items in _groups(sorted(items, key=lambda item: item.order), lambda item: item.project.id).values():
        lines.extend(["", bold_card_name(project_items[0].project.name)])
        lines.extend(_todo_line(group, person_work, completed_invites, slot)
                     for group in _groups(project_items, lambda item: (item.node.id, item.task.phase_id)).values())
    return "\n".join(lines) + "\n\n" + _cycle_dates(items[0].cycle)


async def refresh_todo(db, recipient, payload, now, expires_at, *, skips=None):
    from app.performance.projects_router import _completion_node_key

    guard = payload.get("guard") or {}
    ids = set(guard.get("ids") or ())
    if guard.get("type") != "schedule" or guard.get("mode") != "todo" or not ids or set(guard.get("pending") or ()) != ids:
        return None
    items = await _current_items(db, recipient, guard, now, skips, daily=False)
    if not items:
        return None

    task = PerformanceNodeTask
    nodes = {item.node.id for item in items if item.node.node_type == "evaluation" and _completion_node_key(item.node) == "review-360"}
    members = _unique_members(item for item in items if item.node.node_type == "reviewer_360_confirm")
    conditions = []
    if nodes:
        conditions.append(and_(task.node_snapshot_id.in_(nodes), task.source_type == "INVITE", task_handler_condition(recipient)))
    if members:
        conditions.append(and_(task.task_kind == "reviewer_360_invite", tuple_(task.project_id, task.target_employee_no).in_(members)))
    context = await _work(db, condition=or_(*conditions)) if conditions else []
    reviews = [item for item in context if item.node.id in nodes]
    reviewers = await _handlers(db, reviews, recipient=recipient) if reviews else {}
    visible_reviews = [item for item in reviews if recipient in reviewers.get(item.task.id, ())]
    completed_invites = _unique_members(item for item in context if item.node.node_type == "reviewer_360_invite" and item.completed)
    body = _todo_body(items, visible_reviews, completed_invites, expires_at - GRACE)
    return {**payload, "body": body, "guard": _guard("todo", items)}


async def _collect_todo(db, work, handlers, project_started, rule, slot, now, post, stats=None):
    if stats is None:
        stats = Counter()
    by_person = defaultdict(list)
    possible = defaultdict(list)
    for item in work:
        task_handlers = handlers.get(item.task.id, ())
        for recipient in task_handlers:
            possible[(item.cycle.id, recipient)].append(item)
        start = _effective_start(item, project_started)
        reason = _schedule_skip(rule, start, item.end, slot, now, todo=True)
        if not reason and not task_handlers:
            reason = "NO_ELIGIBLE_HANDLER"
        if not reason and not await _active_pending(db, item):
            reason = "NO_PENDING_TASKS" if item.completed else "TASK_NOT_ACTIONABLE"
        if reason:
            stats[f"todo.task.{reason}"] += 1
            continue
        for recipient in task_handlers:
            by_person[(item.cycle.id, recipient)].append(item)
    completed_invites = _unique_members(item for item in work if item.node.node_type == "reviewer_360_invite" and item.completed)
    for (cycle_id, recipient), items in by_person.items():
        body = _todo_body(items, possible[(cycle_id, recipient)], completed_invites, slot)
        await post("todo", f"{cycle_id}:{slot:%Y-%m-%d}", recipient, "创梦绩效任务提醒", body,
                   _href("/performance/workbench", cycle_id=cycle_id), expires_at=slot + GRACE, guard=_guard("todo", items))


async def _collect_progress(db, work, rule, slot, now, post, stats=None):
    if stats is None:
        stats = Counter()
    current = []
    for item in work:
        reason = _schedule_skip(rule, item.start, item.end, slot, now)
        if reason:
            stats[f"progress_daily.task.{reason}"] += 1
        else:
            current.append(item)
    if not current:
        return
    allowed = await _management(db, current, include_admin=False)
    by_person = defaultdict(list)
    for item in current:
        if not allowed[item.task.id]:
            stats["progress_daily.task.NO_HRBP_SCOPE"] += 1
        for recipient in allowed[item.task.id]:
            by_person[(item.cycle.id, recipient)].append(item)
    grants = await _progress_grants(db, (item for item in current if allowed[item.task.id]))
    for (cycle_id, recipient), items in by_person.items():
        content = _daily_content(items, grants)
        if not content:
            stats["progress_daily.notice.NO_PENDING_TASKS"] += 1
            continue
        await post("progress_daily", f"{cycle_id}:{slot:%Y-%m-%d}", recipient, "绩效进度日报", content["body"],
                   _href("/performance/project-management", cycle_id=cycle_id, management_role="hrbp", tab="overview"),
                   expires_at=slot + GRACE, guard=content["guard"])


async def _collect_communication(db, work, handlers, now, enabled_since, post):
    communication = [item for item in work if item.node.node_type == COMMUNICATION]
    if not communication:
        return
    management = await _management(db, communication)
    executors, managers = defaultdict(list), defaultdict(list)
    for item in communication:
        for recipient in handlers.get(item.task.id, ()):
            executors[(item.cycle.id, recipient)].append(item)
        for recipient in management[item.task.id]:
            managers[(item.cycle.id, recipient)].append(item)
    for kind, groups in (("communication_executor", executors), ("communication_management", managers)):
        for (cycle_id, recipient), items in groups.items():
            role = None
            if kind == "communication_management":
                role = "hrbp" if any(management[item.task.id][recipient] == "hrbp" for item in items) else "project_admin"
                items = [item for item in items if management[item.task.id][recipient] == role]
            if any(item.end is None or item.end > now for item in items):
                continue
            last = max(item.end for item in items)
            slot = _communication_slot(last)
            pending = sorted((item for item in items if not item.completed), key=lambda item: item.order)
            if not pending or last < enabled_since or not _due(slot, now, enabled_since):
                continue
            first = pending[0]
            names = dict.fromkeys(item.node.name for item in pending)
            stages = "、".join(map(bold_card_name, names))
            if kind == "communication_executor":
                lines = [f"{stages}已截止，你还有 {len({item.task.id for item in pending})} 个沟通任务待完成。请前往绩效系统完成。"]
                path = _href("/performance/project-management/reminder", cycle_id=cycle_id, node_key="communicate", source="communication-executor")
            else:
                lines = [f"{stages}已截止，你支持的团队的完成情况如下。请根据实际情况，提醒相关人员尽快完成。"]
                for project_items in _groups(sorted(items, key=lambda item: item.order), lambda item: item.project.id).values():
                    outstanding, rate = _progress(project_items, {})
                    if outstanding:
                        lines.extend([bold_card_name(project_items[0].project.name), f"待完成：{len(_unique_members(outstanding))} 人 完成率：{rate}"])
                path = _href("/performance/project-management/reminder", cycle_id=cycle_id, management_role=role, node_key="communicate")
            lines.extend(["", f"截止时间：{_deadline(last)}", _cycle_dates(first.cycle)])
            guard = _guard(kind, items, pending=pending, role=role)
            guard["cycle_id"] = cycle_id
            await post(kind, str(cycle_id), recipient, f"{'、'.join(names)}截止提醒", "\n".join(lines), path,
                       expires_at=slot + GRACE, guard=guard, scoped_link=kind == "communication_executor")


async def collect_due_notifications(db, now, *, enabled_since):
    from app.performance.lifecycle_notifications import SCHEDULE_STATS_KEY, enqueue

    stats = Counter()
    getattr(db, "info", {})[SCHEDULE_STATS_KEY] = stats
    settings = await db.get(PerformanceNotificationSetting, 1)
    if settings is not None and not settings.feishu_push_enabled:
        return 0
    stage_enabled = settings is None or settings.stage_start_notification_enabled
    todo = TodoTaskRule.model_validate((getattr(settings, "todo_task_rule", None) or {}))
    progress = ProgressDailyRule.model_validate((getattr(settings, "progress_daily_rule", None) or {}))
    todo_slot, progress_slot = _latest_rule_slot(todo, now), _latest_rule_slot(progress, now)
    todo_due = (settings is None or settings.todo_task_notification_enabled) and _due(todo_slot, now, enabled_since)
    progress_due = (settings is None or settings.progress_daily_notification_enabled) and _due(progress_slot, now, enabled_since)
    communication_due = _due(now.astimezone(BEIJING).replace(hour=10, minute=0, second=0, microsecond=0), now, enabled_since)
    if not any((stage_enabled, todo_due, progress_due, communication_due)):
        return 0
    work = await _work(db)
    if not work:
        for kind, due in (("todo", todo_due), ("progress_daily", progress_due)):
            if due:
                stats[f"{kind}.run.NO_ELIGIBLE_TASKS"] += 1
        return 0
    handlers = await _handlers(db, work) if stage_enabled or todo_due or communication_due else {}
    count = 0

    async def post(kind, *args, **kwargs):
        nonlocal count
        created = await enqueue(db, kind, *args, due_at=now, **kwargs)
        if kind in ("todo", "progress_daily"):
            result = "ENQUEUED" if created else "DUPLICATE_NOTIFICATION"
            stats[f"{kind}.notice.{result}"] += 1
        if created:
            count += 1

    started = await _project_start_times(db, work) if stage_enabled or todo_due else {}
    if stage_enabled:
        await _collect_stage(db, work, handlers, started, now, enabled_since, post)
    if todo_due:
        await _collect_todo(db, work, handlers, started, todo, todo_slot, now, post, stats)
    if progress_due:
        await _collect_progress(db, work, progress, progress_slot, now, post, stats)
    if communication_due:
        await _collect_communication(db, work, handlers, now, enabled_since, post)
    return count
