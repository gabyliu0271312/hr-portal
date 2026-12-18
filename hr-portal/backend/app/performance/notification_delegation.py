"""Notifications for changes to existing evaluation and calibration assignments."""
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from sqlalchemy import select, tuple_

from app.performance.calibration_completion_service import distribution_tips, member_key
from app.performance.calibration_service import calibration_task_scope
from app.performance.calibration_workspace_service import group_completed, scope_groups
from app.performance.lifecycle_notifications import PERFORMANCE_CARD_BUTTON, NoticePeople, body_payload, bold_card_name
from app.performance.models import (
    PROJECT_STATUS_STARTED,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceCycle,
    PerformanceNodeTask,
    PerformanceNodeTaskAuthorization,
    PerformanceProject,
    PerformanceProjectMember,
    PerformanceProjectMemberSnapshot,
    PerformanceProjectNodeSnapshot,
)
from app.performance.task_authorization_service import effective_handlers


BEIJING = ZoneInfo("Asia/Shanghai")
GUARD_TYPES = frozenset({"delegation:granted", "delegation:original", "delegation:lost", "delegation:restored",
                         "delegation:cal_parent_granted", "delegation:cal_parent_revoked", "delegation:calibration_result_changed"})


def assignment_notice_settings(task, active, action, recipient, notify_original):
    owner = next((row.recipient_employee_no for row in reversed(active) if row.authorization_type == "TRANSFER"), task.handler_ref)
    originals = set()
    if notify_original:
        writable = {row.recipient_employee_no for row in active if not row.read_only}
        if owner == task.handler_ref and owner:
            writable.add(owner)
        originals = (writable if action == "TRANSFER" else writable & {owner}) - {recipient}
    return {"notice_owner": owner, "notice_originals": sorted(originals)}


def original_assignment_intro(transfer, grantor, delegate):
    if transfer:
        return f"{grantor} 已将你的以下评估任务转交给{delegate}，你已无需完成评估。"
    return f"{grantor} 已将你的任务授权给 {delegate}，你在截止时间之前仍然有任务的操作权限。"


async def enqueue(*args, **kwargs):
    from app.performance.lifecycle_notifications import enqueue as enqueue_lifecycle

    return await enqueue_lifecycle(*args, **kwargs)


def _beijing_date(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=BEIJING)
    return value.astimezone(BEIJING).date().isoformat()


def _utc(value):
    return value if value is None or value.tzinfo is not None else value.replace(tzinfo=UTC)


def _cycle_lines(cycle):
    return f"评估周期：{cycle.name}\n周期范围：{_beijing_date(cycle.start_at)} - {_beijing_date(cycle.end_at)}"


def _review_path(cycle, project, node=None, **query):
    values = {"cycle_id": cycle.id, "project_id": project.id}
    if node is not None:
        values["node"] = node.node_id
    return "/performance/review?" + urlencode({**values, **query})


async def _cycle(db, project):
    return await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))


async def _card_names(db, tasks, refs):
    member = PerformanceProjectMember
    snapshot = PerformanceProjectMemberSnapshot
    person = PerformanceAuthorizationSnapshotPerson
    keys = {member_key(task) for task in tasks}
    members = {(sid, no): name for sid, no, name in (await db.execute(
        select(member.snapshot_id, member.employee_no, member.display_name).where(
            tuple_(member.snapshot_id, member.employee_no).in_(keys)))).all()}
    sources = select(snapshot.source_snapshot_id).where(snapshot.id.in_({task.member_snapshot_id for task in tasks}))
    names = defaultdict(set)
    for no, name in (await db.execute(select(person.employee_no, person.display_name).where(
            person.snapshot_id.in_(sources), person.employee_no.in_(refs), person.display_name != ""))).all():
        names[no].add(name)
    return members, {no: next(iter(values)) for no, values in names.items() if len(values) == 1}


async def _names(db, tasks, actor_ref=None):
    members, names = await _card_names(db, tasks, [actor_ref] if actor_ref else [])
    return members, names.get(actor_ref)


def _stage_lines(rows, members, action, people):
    stages = defaultdict(dict)
    for task, node in rows:
        name = members.get(member_key(task))
        if name and task.target_employee_no not in stages[node.name]:
            stages[node.name][task.target_employee_no] = people.name(task.target_employee_no, name)
    return "\n\n".join(f"{action}任务：{bold_card_name(name)}\n被评估人：{'、'.join(names.values())}" for name, names in stages.items())


async def _active_records(db, tasks):
    keys = {task.id: (task.project_id, task.cycle_ref) for task in tasks}
    if not keys:
        return []
    rows = (await db.execute(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.task_id.in_(keys), PerformanceNodeTaskAuthorization.status == "ACTIVE",
    ).order_by(PerformanceNodeTaskAuthorization.id))).scalars().all()
    return [row for row in rows if keys.get(row.task_id) == (row.project_id, row.cycle_ref) and row.status == "ACTIVE"]


def _handlers(task, node, records):
    rows = [row for row in records if row.task_id == task.id]
    if node.node_type == "calibration":
        from app.performance.projects_router import _calibration_delegation_groups

        if not calibration_task_scope(task, node):
            return set()
        project_ref = SimpleNamespace(id=task.project_id, cycle_ref=task.cycle_ref)
        valid, _ = _calibration_delegation_groups(rows)
        valid_ids = {item.id for person in {row.recipient_employee_no for row in valid}
                     for group in scope_groups(project_ref, node, [task], valid, person) for item in group["authorizations"]}
        rows = [row for row in valid if row.id in valid_ids]
    return {person for person in effective_handlers(task.handler_ref or "", rows) if person}


async def _current_task_context(db, task):
    from app.performance.projects_router import _latest_member_snapshot_statement

    if task is None or task.revoked_at is not None:
        return None
    project = await db.get(PerformanceProject, task.project_id)
    node = await db.get(PerformanceProjectNodeSnapshot, task.node_snapshot_id)
    if (project is None or project.status != PROJECT_STATUS_STARTED or project.cycle_ref != task.cycle_ref
            or node is None or node.project_id != task.project_id or node.node_type != task.task_kind):
        return None
    latest = await db.scalar(select(_latest_member_snapshot_statement(project.id)))
    if latest != task.member_snapshot_id:
        return None
    if not await db.scalar(select(PerformanceProjectMember.employee_no).where(
        PerformanceProjectMember.snapshot_id == latest, PerformanceProjectMember.employee_no == task.target_employee_no,
    )):
        return None
    if node.node_type == "calibration" and not calibration_task_scope(task, node):
        return None
    return project, node


def _cal_parent(task, record, records):
    if (record.task_id, record.project_id, record.cycle_ref) != (task.id, task.project_id, task.cycle_ref):
        return None
    parent_id = (record.authorization_settings or {}).get("parent_authorization_id")
    if parent_id is None:
        return task.handler_ref
    from app.performance.projects_router import _calibration_delegation_groups

    valid, _ = _calibration_delegation_groups([r for r in records if
        (r.task_id, r.project_id, r.cycle_ref) == (task.id, task.project_id, task.cycle_ref)])
    return next((r.recipient_employee_no for r in valid if r.id == parent_id), None)


def _calibration_grant_body(actor, origin, count):
    return f"{actor} 将 {origin} 校准任务中的部分人员授权给你，待校准人数： {count} 人。"


def _grant_guard(rows, *, calibration=False):
    return {"type": "delegation:granted", "items": [[task.id, record.id] for task, _node, _project, record in rows], "calibration": calibration}


def _parent_scopes(groups):
    scopes = defaultdict(set)
    for group in groups:
        key = group["scope_key"]
        if group["authorizations"]:
            for r in group["authorizations"]:
                scopes[r.task_id, r.id, None].add(key)
        else:
            for t in group["tasks"]:
                scopes[t.id, None, group["source_rule_id"]].add(key)
                scopes[t.id, None, None].add(key)
    return {identity: next(iter(keys)) if len(keys) == 1 else None for identity, keys in scopes.items()}


def _scope_identity(grant):
    settings = grant.authorization_settings or {}
    parent_id = settings.get("parent_authorization_id")
    return grant.task_id, parent_id, None if parent_id is not None else settings.get("source_rule_id")


def _cal_parent_path(cycle, project, node, scope):
    options = {"calibration_open": 1, "calibration_scope": scope, "calibration_tab": "members"} if scope else {}
    return _review_path(cycle, project, node, **options)


def _cal_expiry(trigger, end):
    return max(end or trigger, trigger + timedelta(days=7))


def _cal_parent_body(actor, delegates):
    return f"{actor} 将你校准任务中的部分人员授权给 {'、'.join(delegates)} 校准。"


async def _enqueue_cal_parent(db, cycle, project, node, task, record, tasks, records, parent, actor_name, now, start, expires, operation):
    if not parent or parent == record.grantor_employee_no or (record.authorization_settings or {}).get("notify_original") is not True:
        return None
    by_task = {t.id: t for t in tasks}
    scopes = _parent_scopes(scope_groups(project, node, tasks, records, parent))
    identity = _scope_identity(record)
    if identity not in scopes:
        return False
    scope = scopes[identity]
    delayed = start is not None and start > now
    rows = []
    for r in records if delayed else [record]:
        if r.task_id not in by_task:
            continue
        t = by_task[r.task_id]
        if (t.target_employee_no != parent and r.grantor_employee_no == record.grantor_employee_no and (r.authorization_settings or {}).get("notify_original") is True
                and t.handler_ref == task.handler_ref and _scope_identity(r) in scopes and scopes[_scope_identity(r)] == scope):
            rows.append((t, node, project, r))
    if not rows:
        return False
    guard = _grant_guard(rows, calibration=True)
    guard.update(type="delegation:cal_parent_granted", actor_no=record.grantor_employee_no, actor_name=actor_name,
                 delayed=delayed, trigger_at=(start if delayed else now).isoformat())
    _, names = await _card_names(db, tasks, {r.recipient_employee_no for _, _, _, r in rows})
    delegates = list(dict.fromkeys(r.recipient_employee_no for _, _, _, r in rows))
    if not all(names.get(no) for no in delegates):
        return False
    people = NoticePeople()
    body = _cal_parent_body(people.name(record.grantor_employee_no, actor_name), [people.name(no, names[no]) for no in delegates])
    path = _cal_parent_path(cycle, project, node, scope)
    key = [project.id, node.id, task.phase_id, task.member_snapshot_id, task.handler_ref, scope, record.grantor_employee_no] if delayed else record.id
    if operation and not delayed:
        key = _cal_operation_key(operation, task, record, parent, record.grantor_employee_no)
        guard['operation'] = operation
    return await enqueue(db, "cal_parent_granted", key, parent, "校准任务授权提醒", people.render(body), path,
                         due_at=start if delayed else now, expires_at=expires, guard=guard, replace=delayed)


def _valid_parent_grant(project, node, task, records, record_id, parent, actor_no):
    grant = next((r for r in records if r.id == record_id), None)
    if (not grant or grant.grantor_employee_no != actor_no or parent == actor_no
            or (grant.authorization_settings or {}).get("notify_original") is not True
            or _cal_parent(task, grant, records) != parent):
        return None
    if any(r.id == record_id for g in scope_groups(project, node, [task], records, grant.recipient_employee_no)
           for r in g["authorizations"]):
        return grant
    return None


async def refresh_calibration_grant(db, recipient, payload, now):
    """Recount valid grants at dispatch; None means all grants have been lost."""
    from app.performance.projects_router import _task_window

    guard = payload["guard"]
    parent_notice = guard.get("type") == "delegation:cal_parent_granted"
    parent_rows = []
    trigger = datetime.fromisoformat(guard["trigger_at"]) if guard.get("trigger_at") else None
    eligible, members, starts, expirations = [], set(), [], []
    for task_id, record_id in guard["items"]:
        task = await db.get(PerformanceNodeTask, task_id, populate_existing=True)
        context = await _current_task_context(db, task)
        if context is None:
            continue
        project, node = context
        if node.node_type != "calibration" or task.target_employee_no == recipient:
            continue
        records = await _active_records(db, [task])
        if parent_notice:
            grant = _valid_parent_grant(project, node, task, records, record_id, recipient, guard.get("actor_no"))
            if not grant:
                continue
        elif not any(record.id == record_id for group in scope_groups(project, node, [task], records, recipient)
                     for record in group["authorizations"]):
            continue
        start, end = map(_utc, _task_window(task, node, project))
        effective_trigger = start if guard.get("delayed") and start else trigger
        expiry = (_cal_expiry(effective_trigger, end) if effective_trigger
                  else end + timedelta(days=7) if end else None)
        if expiry is not None and now >= expiry:
            continue
        if expiry is not None:
            expirations.append(expiry)
        if parent_notice:
            parent_rows.append((project, node, task, grant))
        eligible.append([task_id, record_id])
        members.add(member_key(task))
        if start is not None:
            starts.append(start)
    if not eligible:
        return None
    if parent_notice:
        project, node, task, grant = parent_rows[0]
        delegates = list(dict.fromkeys(r.recipient_employee_no for _, _, _, r in parent_rows))
        _, names = await _card_names(db, [t for _, _, t, _ in parent_rows], delegates)
        if not all(names.get(no) for no in delegates):
            return None
        people = NoticePeople()
        actor = people.name(guard["actor_no"], guard["actor_name"])
        body = _cal_parent_body(actor, [people.name(no, names[no]) for no in delegates])
        if guard.get('operation'):
            body += f"本次授权：{len(members)} 人。"
        phase_tasks, records = await _phase_rows(db, project, node, task)
        parent_scopes = _parent_scopes(scope_groups(project, node, phase_tasks, records, recipient))
        scopes = {parent_scopes.get(_scope_identity(r)) for _, _, _, r in parent_rows}
        scope = next(iter(scopes)) if len(scopes) == 1 else None
        cycle = await _cycle(db, project)
        if not cycle:
            return None
        path = _cal_parent_path(cycle, project, node, scope)
        payload = {**payload, **body_payload(people.render(body)), "path": path}
    elif guard.get("delayed") or guard.get('operation'):
        people = NoticePeople()
        actor = people.name(guard.get("actor_no"), guard["actor_name"])
        origin = people.name(guard.get("origin_no"), guard["origin"])
        payload = {**payload, **body_payload(people.render(_calibration_grant_body(actor, origin, len(members))))}
    return {**payload, "guard": {**guard, "items": eligible}}, max(starts, default=now), min(expirations, default=None)


def _cal_operation_key(operation, task, record, parent, actor):
    return [operation[0], task.project_id, task.member_snapshot_id, task.node_snapshot_id, task.phase_id,
            task.handler_ref, (record.authorization_settings or {}).get('source_rule_id'), parent,
            record.grantor_employee_no, record.recipient_employee_no, actor]


async def enqueue_delegation_created(db, project, node, task, record, actor_name=None, *, now=None, operation=None):
    """Call after the flushed ACTIVE record and notification settings are final."""
    from app.performance.projects_router import _task_window

    if record.status != "ACTIVE" or record.recipient_employee_no == task.target_employee_no or not await _current_task_context(db, task):
        return
    now = now or datetime.now(UTC)
    cycle = await _cycle(db, project)
    if cycle is None:
        return
    recipient = record.recipient_employee_no
    if node.node_type == "calibration":
        start, end = map(_utc, _task_window(task, node, project))
        if end is not None and end < now:
            return
        phase_tasks, records = await _phase_rows(db, project, node, task)
        phase_tasks = [item for item in phase_tasks if item.target_employee_no != recipient]
        group = next((value for value in scope_groups(project, node, phase_tasks, records, recipient)
                      if any(item.id == record.id for item in value["authorizations"])), None)
        if group is None:
            return
        by_task = {item.id: item for item in group["tasks"]}
        rows = [(by_task[grant.task_id], node, project, grant) for grant in group["authorizations"]]
        parent = _cal_parent(task, record, records)
        _, names = await _card_names(db, [task], {record.grantor_employee_no, parent} - {None})
        actor_name = actor_name or names.get(record.grantor_employee_no)
        if not actor_name or not parent or (record.grantor_employee_no != parent and not names.get(parent)):
            return
        origin_no = None if record.grantor_employee_no == parent else parent
        origin = names[parent] if origin_no else "Ta"
        count = len({member_key(item) for item in group["tasks"]})
        people = NoticePeople()
        body = people.render(_calibration_grant_body(people.name(record.grantor_employee_no, actor_name),
            people.name(origin_no, origin), count))
        delayed = start is not None and start > now
        key = group["scope_key"] if delayed else str(record.id)
        guard = _grant_guard(rows if delayed else [(task, node, project, record)], calibration=True)
        trigger = start if delayed else now
        expires = _cal_expiry(trigger, end)
        guard.update(actor_name=actor_name, actor_no=record.grantor_employee_no, origin=origin, origin_no=origin_no,
                     delayed=delayed, trigger_at=trigger.isoformat())
        if operation and not delayed:
            key = _cal_operation_key(operation, task, record, parent, record.grantor_employee_no)
            guard['operation'] = operation
        await enqueue(db, "cal_authorized", key, recipient, "校准任务授权提醒", body,
                      _review_path(cycle, project, node), due_at=trigger, expires_at=expires, guard=guard, replace=delayed)
        return await _enqueue_cal_parent(db, cycle, project, node, task, record, phase_tasks, records, parent,
                                         actor_name, now, start, expires, operation)

    batch_id = (record.authorization_settings or {}).get("batch_id")
    rows = [(task, node, project, record)]
    if batch_id:
        candidates = (await db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceProject, PerformanceNodeTaskAuthorization).join(
            PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id,
        ).join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id).join(
            PerformanceNodeTaskAuthorization, PerformanceNodeTaskAuthorization.task_id == PerformanceNodeTask.id,
        ).where(
            PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
            PerformanceNodeTaskAuthorization.authorization_settings["batch_id"].astext == str(batch_id),
            PerformanceNodeTaskAuthorization.recipient_employee_no == recipient,
            PerformanceNodeTaskAuthorization.authorization_type == record.authorization_type,
            PerformanceNodeTaskAuthorization.status == "ACTIVE",
        ).order_by(PerformanceProjectNodeSnapshot.node_order, PerformanceNodeTaskAuthorization.id))).all()
        rows = [candidate for candidate in candidates if await _current_task_context(db, candidate[0])]
    if not rows:
        return
    transfer = record.authorization_type == "TRANSFER"
    action = "转交" if transfer else "授权"
    def owner(row):
        return (row[3].authorization_settings or {}).get("notice_owner", row[0].handler_ref)

    by_original = defaultdict(list)
    for row in rows:
        settings = row[3].authorization_settings or {}
        if settings.get("notify_original"):
            for original in settings.get("notice_originals", ()):
                by_original[original].append(row)

    refs = {recipient, record.grantor_employee_no} | {owner(row) for row in rows if owner(row)}
    members, names = await _card_names(db, [row[0] for row in rows], refs)
    actor_name = actor_name or names.get(record.grantor_employee_no)
    if not actor_name or any(not members.get(member_key(row[0])) for row in rows):
        return False
    people = NoticePeople()
    grantor = people.name(record.grantor_employee_no, actor_name)

    def details(group):
        return _stage_lines([(item, stage) for item, stage, _, _ in group], members, action, people)

    def card_body(group, original):
        if original:
            intro = original_assignment_intro(transfer, grantor, people.name(recipient, names[recipient]))
        elif transfer:
            by_owner = defaultdict(list)
            for row in group:
                by_owner[owner(row)].append(row)
            if not all(names.get(no) for no in by_owner):
                return None
            return "\n\n".join(f"{grantor} 已将{people.name(no, names[no])}的以下评估任务转交给你。\n{details(items)}"
                                for no, items in by_owner.items())
        else:
            intro = f"{grantor} 已将以下各被评估人的任务授权给你。"
        return intro + "\n" + details(group)

    async def post(kind, receiver, title, group, key, *, original=False, merge=False):
        group = [row for row in group if row[0].target_employee_no != receiver]
        if not group:
            return None
        body = card_body(group, original)
        if not body:
            return None
        guard = _grant_guard(group)
        path = _review_path(cycle, group[0][2], group[0][1])
        if original:
            guard["type"] = "delegation:original"
            if transfer:
                path = "/performance/workbench?" + urlencode({"cycle_id": cycle.id})
        return await enqueue(db, kind, key, receiver, title, people.render(body + "\n\n" + _cycle_lines(cycle)), path,
                             guard=guard, due_at=now + timedelta(minutes=1) if merge else now,
                             expires_at=now + timedelta(days=7), replace=merge)

    async def queue_card(kind, receiver, title, group, *, original=False):
        if batch_id:
            merged = await post(kind, receiver, title, group, str(batch_id), original=original, merge=True)
            if merged is not False:
                return bool(merged)
        # A batch card already claimed for delivery must not absorb a later task.
        return await post(kind, receiver, title, [(task, node, project, record)], str(record.id), original=original)

    await queue_card("task_transferred" if transfer else "task_authorized", recipient,
                     "绩效任务转交通知" if transfer else "绩效评估授权通知", rows)
    queued = False
    for original in (record.authorization_settings or {}).get("notice_originals", ()):
        if original in by_original and names.get(recipient):
            added = await queue_card("task_transfer_previous" if transfer else "task_auth_original", original,
                                     f"绩效任务{action}通知", by_original[original], original=True)
            queued = added or queued
    return queued


async def capture_delegation_revoke(db, project, node, task):
    """Capture before changing the root grant or any descendant."""
    if not await _current_task_context(db, task):
        return set()
    return _handlers(task, node, await _active_records(db, [task]))


async def enqueue_delegation_revoked(db, actor, changes, revoked_at, actor_name=None, *, operation=None):
    """Each change is (project, node, task, revoked_root_record, previous_handlers)."""
    from app.performance.projects_router import _task_window

    parent_status = "not_requested"
    if not any(change[4] for change in changes):
        return parent_status
    await db.flush()
    grouped = defaultdict(list)
    for project, node, task, record, previous in changes:
        if not previous or record.status != "REVOKED":
            continue
        _before, end = map(_utc, _task_window(task, node, project))
        start = _utc(_before)
        calibration = node.node_type == "calibration"
        if calibration and start is not None and revoked_at < start:
            continue
        if calibration and datetime.now(UTC) >= _cal_expiry(revoked_at, end):
            continue
        records = await _active_records(db, [task])
        active = _handlers(task, node, records)
        transfer = record.authorization_type == "TRANSFER" and not calibration
        kind = "cal_auth_revoked" if calibration else "task_transfer_revoked" if transfer else "task_auth_revoked"
        key = str((record.authorization_settings or {}).get("batch_id") or record.id)
        parent = _cal_parent(task, record, records) if calibration else None
        if calibration and operation:
            key = tuple(_cal_operation_key(operation, task, record, parent, str(actor.actor_ref)))
        if calibration and (record.authorization_settings or {}).get("notify_original") is True:
            if parent in active and parent != str(actor.actor_ref) and record.recipient_employee_no in previous:
                parent_status = "not_queued"
                grouped["cal_parent_revoked", key, parent, False].append((project, node, task, record))
        for recipient in previous - active:
            grouped[kind, key, recipient, False].append((project, node, task, record))
        if transfer and task.handler_ref and task.handler_ref in active - previous:
            grouped[kind, key, task.handler_ref, True].append((project, node, task, record))

    for (kind, key, recipient, restored), rows in grouped.items():
        rows = [row for row in rows if row[2].target_employee_no != recipient]
        if not rows:
            continue
        project, node, _task, record = rows[0]
        members, trusted_actor = await _names(db, [row[2] for row in rows], str(actor.actor_ref))
        display = actor_name or trusted_actor
        if not display:
            continue
        people = NoticePeople()
        display = people.name(actor.actor_ref if actor.actor_type == "EMPLOYEE" else None, display)
        path = None
        guard_kind = "delegation:restored" if restored else "delegation:lost"
        if kind == "cal_parent_revoked":
            _, delegate = await _names(db, [row[2] for row in rows], record.recipient_employee_no)
            if not delegate:
                continue
            title = "校准任务授权已撤销"
            body = f"{display} 协助你撤销了授权给 {people.name(record.recipient_employee_no, delegate)} 的校准任务。"
            guard_kind = "delegation:cal_parent_revoked"
        elif kind == "cal_auth_revoked":
            title = "校准任务授权已撤销"
            body = f"{display} 撤销了授权给你的校准任务。"
        else:
            cycle = await _cycle(db, project)
            if cycle is None or any(not members.get(member_key(row[2])) for row in rows):
                continue
            if restored:
                _members, recipient_name = await _names(db, [row[2] for row in rows], record.recipient_employee_no)
                if not recipient_name:
                    continue
                title = "绩效任务转交已撤销"
                recipient_name = people.name(record.recipient_employee_no, recipient_name)
                body = f"{display} 已撤销转交以下评估任务给{recipient_name}，你需要完成以下人员的评估。"
                path = "/performance/workbench?" + urlencode({"cycle_id": cycle.id})
            elif kind == "task_transfer_revoked":
                title = "绩效任务转交已撤销"
                body = f"{display} 已撤销转交给你的以下评估任务。"
            else:
                title = "绩效任务授权已撤销"
                body = f"{display} 已撤销授权给你的以下评估任务。"
            body += "\n" + _stage_lines([(row[2], row[1]) for row in rows], members, "转交" if kind == "task_transfer_revoked" else "授权", people)
            body += "\n\n" + _cycle_lines(cycle)
        expires = revoked_at + timedelta(days=7)
        if node.node_type == "calibration":
            _, end = _task_window(_task, node, project)
            expires = _cal_expiry(revoked_at, _utc(end))
        event_key = key + ':restored' if restored else key
        guard = {"type": guard_kind, "items": [[row[2].id, row[3].id] for row in rows]}
        if operation and node.node_type == 'calibration':
            guard['operation'] = operation
        queued = await enqueue(db, kind, event_key, recipient, title, people.render(body), path,
                               expires_at=expires, guard=guard)
        if kind == "cal_parent_revoked" and queued:
            parent_status = "queued"
    return parent_status


async def _phase_rows(db, project, node, task):
    rows = (await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.cycle_ref == project.cycle_ref,
        PerformanceNodeTask.node_snapshot_id == node.id, PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id,
        PerformanceNodeTask.phase_id == task.phase_id, PerformanceNodeTask.task_kind == "calibration",
        PerformanceNodeTask.revoked_at.is_(None),
    ).order_by(PerformanceNodeTask.id))).scalars().all()
    tasks = [item for item in rows if calibration_task_scope(item, node)]
    return tasks, await _active_records(db, tasks)


async def _new_distribution_violation(db, project, node, task, group, prior, current, result_cache):
    from app.performance import projects_router as routes

    if not any((prior.get(key) != current.get(key)) for key in set(prior) | set(current)) or group["mode"] == "NONE":
        return False
    template = await routes._self_summary_template(group["tasks"][0], node, db)
    metadata = routes._task_rating_metadata(routes.build_self_summary_schema(template))
    before_rating = routes._rating_values_from_answers(prior, metadata)
    after_rating = routes._rating_values_from_answers(current, metadata)
    if before_rating == after_rating:
        return False
    target = member_key(task)
    before, after = {target: before_rating}, {target: after_rating}
    for key in {member_key(item) for item in group["tasks"]} - {target}:
        if key not in result_cache:
            result_cache[key] = (await routes._effective_member_result(project.id, project.cycle_ref, *key, db))["answers"]
        before[key] = after[key] = routes._rating_values_from_answers(result_cache[key], metadata)

    def conditions(ratings):
        result = distribution_tips(project, node, [group], ratings, metadata)
        return [condition for rule in result["rules"] for condition in rule["conditions"]]

    return any(not was["violated"] and is_now["violated"] and is_now["control_mode"] in {"HARD", "SOFT"}
               for was, is_now in zip(conditions(before), conditions(after), strict=True))


async def enqueue_calibration_result_change(db, project, node, task, actor, previous_answers, current_answers, revision, actor_name=None):
    """Call after a formal shared calibration change, before committing."""
    if not previous_answers or previous_answers == current_answers or not await _current_task_context(db, task):
        return
    cycle = await _cycle(db, project)
    if cycle is None:
        return
    members, trusted_actor = await _names(db, [task], str(actor.actor_ref))
    display = actor_name or trusted_actor
    name = members.get(member_key(task))
    if not display or not name:
        return
    people = NoticePeople()
    display = people.name(actor.actor_ref if actor.actor_type == "EMPLOYEE" else None, display)
    name = people.name(task.target_employee_no, name)
    tasks, records = await _phase_rows(db, project, node, task)
    target = member_key(task)
    overlapping_ids = {item.id for item in tasks if member_key(item) == target}
    recipients = {str(item.handler_ref) for item in tasks if item.id in overlapping_ids} | {
        record.recipient_employee_no for record in records if record.task_id in overlapping_ids
    }
    result_cache = {}
    for recipient in sorted(recipients - {str(actor.actor_ref), task.target_employee_no, ""}):
        candidates = []
        visible_tasks = [item for item in tasks if item.target_employee_no != recipient]
        for group in scope_groups(project, node, visible_tasks, records, recipient):
            if group["read_only"] or not group_completed(group):
                continue
            match = next((item for item in group["tasks"] if member_key(item) == target), None)
            if match is not None:
                candidates.append((group, match, await _new_distribution_violation(
                    db, project, node, task, group, previous_answers, current_answers, result_cache,
                )))
        if not candidates:
            continue
        distribution = any(item[2] for item in candidates)
        affected = [item for item in candidates if not distribution or item[2]]
        group, match, _ = affected[0]
        if len(affected) > 1:
            path = (_review_path(cycle, project, node) if distribution else
                    _review_path(cycle, project, node, calibration_open=1, calibration_scope="__all__", calibration_tab="members"))
        else:
            path = _review_path(cycle, project, node, calibration_open=1, calibration_scope=group["scope_key"],
                                calibration_tab="members", member_project_id=project.id, rootReviewId=match.id, activeTab=node.node_id)
        if distribution:
            title = "绩效结果变更提醒"
            body = f"{display} 修改了 {name} 的绩效结果，此次修改将导致你已完成的校准任务不再满足强制/建议分布，你需要重新完成校准任务。"
        else:
            title = "绩效结果变更"
            body = f"{display} 修改了 {name} 的绩效评估结果。\n{_cycle_lines(cycle)}"
        await enqueue(db, "cal_result_changed", f"{project.id}:{task.member_snapshot_id}:{task.target_employee_no}:{revision}", recipient,
                      title, people.render(body), path, button_text=PERFORMANCE_CARD_BUTTON if distribution else "前往查看",
                      expires_at=datetime.now(UTC) + timedelta(days=7), guard={
                          "type": "delegation:calibration_result_changed", "source": task.id, "scope_keys": [item[0]["scope_key"] for item in affected],
                      })


async def guard_allows(db, recipient, guard):
    """Revalidate recipients and the scope represented in the queued card at delivery."""
    from app.performance.projects_router import _task_window

    kind = guard.get("type")
    if kind == "delegation:calibration_result_changed":
        source = await db.get(PerformanceNodeTask, guard.get("source"), populate_existing=True)
        context = await _current_task_context(db, source)
        if context is None or source.target_employee_no == recipient:
            return False
        project, node = context
        tasks, records = await _phase_rows(db, project, node, source)
        active = {group["scope_key"] for group in scope_groups(project, node, tasks, records, recipient)
                  if not group["read_only"] and group_completed(group)
                  and any(member_key(item) == member_key(source) for item in group["tasks"])}
        scopes = set(guard.get("scope_keys") or ())
        return bool(scopes) and scopes <= active
    items = guard.get("items") or ()
    if kind not in GUARD_TYPES or not items:
        return False
    for task_id, record_id in items:
        task = await db.get(PerformanceNodeTask, task_id, populate_existing=True)
        context = await _current_task_context(db, task)
        if context is None or task.target_employee_no == recipient:
            return False
        project, node = context
        record = await db.get(PerformanceNodeTaskAuthorization, record_id, populate_existing=True)
        if record is None or (record.task_id, record.project_id, record.cycle_ref) != (task.id, project.id, project.cycle_ref):
            return False
        records = await _active_records(db, [task])
        handlers = _handlers(task, node, records)
        if node.node_type == "calibration" and kind in {"delegation:lost", "delegation:cal_parent_revoked"}:
            start, end = map(_utc, _task_window(task, node, project))
            now = datetime.now(UTC)
            trigger = _utc(record.revoked_at)
            if (start is not None and now < start) or (trigger and now >= _cal_expiry(trigger, end)):
                return False
        if kind == "delegation:cal_parent_revoked":
            if (node.node_type != "calibration" or record.status != "REVOKED" or record.authorization_type != "AUTHORIZE"
                    or (record.authorization_settings or {}).get("notify_original") is not True
                    or not record.revoked_by_employee_no or record.revoked_by_employee_no == recipient
                    or recipient not in handlers or _cal_parent(task, record, records) != recipient):
                return False
        elif kind == "delegation:original":
            settings = record.authorization_settings or {}
            if (node.node_type == "calibration" or record.status != "ACTIVE" or not settings.get("notify_original")
                    or recipient not in settings.get("notice_originals", ()) or recipient == record.recipient_employee_no):
                return False
            if record.authorization_type == "TRANSFER":
                if recipient in handlers:
                    return False
            elif recipient not in handlers or recipient != settings.get("notice_owner"):
                return False
        elif kind == "delegation:cal_parent_granted":
            if node.node_type != "calibration" or not _valid_parent_grant(project, node, task, records, record_id, recipient, guard.get("actor_no")):
                return False
            start, _end = map(_utc, _task_window(task, node, project))
            if start is not None and datetime.now(UTC) < start:
                return False
        elif kind == "delegation:granted":
            if record.status != "ACTIVE" or record.recipient_employee_no != recipient or recipient not in handlers:
                return False
            if guard.get("calibration"):
                start, end = map(_utc, _task_window(task, node, project))
                now = datetime.now(UTC)
                if (start is not None and now < start) or (end is not None and now > end + timedelta(days=7)):
                    return False
                if not any(any(value.id == record.id for value in group["authorizations"])
                           for group in scope_groups(project, node, [task], records, recipient)):
                    return False
        elif record.status != "REVOKED" or (kind == "delegation:lost" and recipient in handlers) or (
            kind == "delegation:restored" and (recipient not in handlers or task.handler_ref != recipient)
        ):
            return False
    return True
