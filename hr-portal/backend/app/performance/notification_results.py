from collections import defaultdict
from copy import deepcopy
from datetime import UTC, datetime, timedelta
import json
from urllib.parse import urlencode

from fastapi import HTTPException
from sqlalchemy import select

from app.performance.auth_context import PerformanceAccessContext, PerformanceIdentityMappingNotFound
from app.performance.cycle_service import _parse_node_datetime
from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, member_in_hrbp_scope
from app.performance.lifecycle_notifications import NoticePeople, bold_card_name, body_payload, cycle_lines, enqueue, local_time, review_menu_path
from app.performance.management_scope import named_project_scope
from app.performance.models import (
    PROJECT_STATUS_STARTED, PerformanceAuthorizationSnapshotPerson, PerformanceCycle,
    PerformanceLifecycleNotification, PerformanceNodeTask, PerformanceNodeTaskAuthorization,
    PerformanceNotificationSetting, PerformanceProject, PerformanceProjectMember,
    PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceResultOpening,
    PerformanceResultReconsideration,
)
from app.performance.result_view_scope import resolve_result_view_scope
from app.performance.self_summary_service import build_self_summary_schema, project_self_summary_answers
from app.performance.task_authorization_service import effective_handlers, task_handler_condition


async def _cycle(db, project):
    return await db.scalar(select(PerformanceCycle).where(PerformanceCycle.cycle_ref == project.cycle_ref))


async def _view(db, project):
    return await db.scalar(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
        PerformanceProjectNodeSnapshot.node_type == "result_view",
    ))


def _result_path(cycle, project, view):
    return "/performance/review?" + urlencode(dict(cycle_id=cycle.id, project_id=project.id, node=view.node_id))


def _person_guard(project, employee_no, kind, **details):
    return {"type": f"result:{kind}", "project_id": project.id, "employee_no": employee_no, **details}


async def enqueue_opening(db, project, employee_no, opened_id, *, view=None):
    cycle, view = await _cycle(db, project), view or await _view(db, project)
    if cycle is not None and view is not None:
        await enqueue(db, "result_opened", opened_id, employee_no, "绩效评估结果已开通",
            f"你可以前往绩效系统查看，如果有任何疑问，请尽快和上级或 HRBP 联系反馈。\n\n{cycle_lines(cycle)}",
            _result_path(cycle, project, view), guard=_person_guard(project, employee_no, "personal", opening_id=opened_id))


def _visible_answers(regions):
    return {region["key"]: sorted(json.dumps({"answers": entry.get("answers") or {},
        "reviewer": entry.get("reviewer")}, ensure_ascii=False, sort_keys=True)
        for entry in (region.get("contents") or []) if entry.get("answers"))
        for region in regions if region.get("contents")}


def _visible_final_ratings(result, final_template):
    final_sections = {section["id"] for section in build_self_summary_schema(final_template)}
    fields = {field["id"] for entry in result["contents"] for section in entry["form_schema"]
              if section["id"] in final_sections for field in section.get("fields") or [] if field.get("type") == "rating"}
    return sorted((row["field_id"], row["option_id"], row["label"]) for row in result["results"] if row["field_id"] in fields)


async def capture_result(db, project, task, context):
    from app.performance.projects_router import _published_employee_result

    if project is None or project.status != PROJECT_STATUS_STARTED or task.task_kind == "result_reconsideration":
        return None
    employee_no = task.target_employee_no
    closed = await db.scalar(select(PerformanceResultReconsideration.id).where(
        PerformanceResultReconsideration.project_id == project.id,
        PerformanceResultReconsideration.employee_no == employee_no,
        PerformanceResultReconsideration.withdrawn_at.is_(None),
        PerformanceResultReconsideration.closed_at.is_not(None),
    ))
    if closed is not None:
        return None
    try:
        result, opening, snapshot_id, final_template = await _published_employee_result(
            project, employee_no, context, db, include_external_references=False,
        )
    except HTTPException as exc:
        if exc.status_code in {404, 409}:
            return None
        raise
    if snapshot_id != task.member_snapshot_id:
        return None
    return opening.id, _visible_final_ratings(result, final_template), _visible_answers(result["regions"])


async def enqueue_result_change(db, project, task, context, before):
    if before is None:
        return
    await db.flush()
    current = await capture_result(db, project, task, context)
    if current is None or current[0] != before[0]:
        return
    settings = await db.get(PerformanceNotificationSetting, 1)
    any_content = settings is not None and settings.result_change_notification_scope == "any_content"
    if not any_content and (not before[1] or not current[1]):
        return
    if current[2 if any_content else 1] == before[2 if any_content else 1]:
        return
    cycle, view = await _cycle(db, project), await _view(db, project)
    if cycle is not None and view is not None:
        employee_no = task.target_employee_no
        await enqueue(db, "result_changed", [task.id, task.answer_version], employee_no, "绩效评估结果变更",
            f"你可以前往绩效系统查看。\n\n{cycle_lines(cycle)}", _result_path(cycle, project, view),
            guard=_person_guard(project, employee_no, "personal", opening_id=current[0]))


async def _member(db, project, employee_no, snapshot_id=None):
    from app.performance.projects_router import _latest_member_snapshot_statement

    return await db.scalar(select(PerformanceProjectMember).join(PerformanceProjectMemberSnapshot).where(
        PerformanceProjectMemberSnapshot.project_id == project.id,
        PerformanceProjectMemberSnapshot.cycle_ref == project.cycle_ref,
        PerformanceProjectMember.snapshot_id == (snapshot_id if snapshot_id is not None else _latest_member_snapshot_statement(project.id)),
        PerformanceProjectMember.employee_no == employee_no,
    ))


async def _actor_name(db, member, actor):
    if actor.actor_type != "EMPLOYEE":
        return None
    return await db.scalar(select(PerformanceAuthorizationSnapshotPerson.display_name).join(
        PerformanceProjectMemberSnapshot,
        PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
    ).where(PerformanceProjectMemberSnapshot.id == member.snapshot_id,
        PerformanceAuthorizationSnapshotPerson.employee_no == str(actor.actor_ref)))


async def _appeal_personal_access(db, project, appeal):
    snapshot = appeal.result_snapshot or {}
    result = appeal.effective_result or {}
    if (snapshot.get("member_snapshot_id") != appeal.member_snapshot_id or result.get("project_id") != project.id
            or result.get("employee_no") != appeal.employee_no or not snapshot.get("opening_id")):
        return False
    return bool(await db.scalar(select(PerformanceResultOpening.id).where(
        PerformanceResultOpening.id == snapshot["opening_id"], PerformanceResultOpening.project_id == project.id,
        PerformanceResultOpening.cycle_ref == project.cycle_ref, PerformanceResultOpening.employee_no == appeal.employee_no)))


async def _manager_appeal_node(db, project, cycle, member, recipient, appeal):
    if not recipient or member.direct_supervisor_employee_no != recipient or recipient == appeal.employee_no:
        return None
    if not await _calibration_access(db, project, cycle, member, recipient, "manager"):
        return None
    return await db.scalar(select(PerformanceProjectNodeSnapshot.node_id).join(
        PerformanceNodeTask, PerformanceNodeTask.node_snapshot_id == PerformanceProjectNodeSnapshot.id).where(
        PerformanceProjectNodeSnapshot.id == appeal.node_snapshot_id, PerformanceProjectNodeSnapshot.project_id == project.id,
        PerformanceProjectNodeSnapshot.node_type == "result_reconsideration", PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref, PerformanceNodeTask.member_snapshot_id == member.snapshot_id,
        PerformanceNodeTask.target_employee_no == appeal.employee_no, PerformanceNodeTask.task_kind == "result_reconsideration",
        PerformanceNodeTask.submitted_at.is_not(None), PerformanceNodeTask.revoked_at.is_(None)).limit(1))


def appeal_invitation_card(member, deadline, cycle):
    people = NoticePeople()
    target = people.name(member.employee_no, member.display_name)
    return "结果复议", people.render(f"{target} 发起了结果复议，请尽快前往查看并处理。\n截止时间：{local_time(deadline)}\n{cycle_lines(cycle)}")


def appeal_employee_card(changed, cycle):
    title = "复议结论变更" if changed else "结果复议已处理"
    message = "你提交的复议结论有变更，可前往创梦绩效查看详情。" if changed else "你提交的结果复议已处理完成，你可前往创梦绩效查看详情。"
    return title, f"{message}\n\n{cycle_lines(cycle)}"


async def enqueue_reconsideration_decision(db, project, task, appeal, shared_tasks, actor, context, *, previous_closed, previous_answers):
    if previous_closed and previous_answers == task.answers:
        return
    await db.flush()
    cycle, view = await _cycle(db, project), await _view(db, project)
    actor_no = str(actor.actor_ref) if actor.actor_type == "EMPLOYEE" else None
    guard = _person_guard(project, appeal.employee_no, "appeal", appeal_id=appeal.id, version=appeal.version, actor_no=actor_no)
    if cycle is None:
        return
    title, employee_body = appeal_employee_card(previous_closed, cycle)
    if view is not None and actor_no != appeal.employee_no and await _appeal_personal_access(db, project, appeal):
        await enqueue(db, "reconsideration_decision", [appeal.id, appeal.version], appeal.employee_no, title,
            employee_body, _result_path(cycle, project, view), guard=guard)
    member = await _member(db, project, appeal.employee_no, appeal.member_snapshot_id)
    if member is None:
        return
    people = NoticePeople()
    target = people.name(appeal.employee_no, member.display_name)
    manager = member.direct_supervisor_employee_no
    node_id = await _manager_appeal_node(db, project, cycle, member, manager, appeal) if manager and manager != actor_no else None
    if node_id:
        message = ("你的直属下级的绩效复议结论有变更，可前往绩效系统查看详情。" if previous_closed else
                   "你的直属下级提交的绩效结果复议已处理完成，可前往绩效系统查看详情。")
        details = "" if previous_closed else f"\n评估项目：{bold_card_name(project.name)}"
        path = _calibration_path(cycle, project, "manager", member) + "&" + urlencode({"activeTab": f"management-{node_id}"})
        await enqueue(db, "reconsideration_decision", [appeal.id, appeal.version], manager, "结果复议已处理",
            people.render(f"{message}\n被评估人：{target}{details}\n{cycle_lines(cycle)}"), path,
            guard={**guard, "role": "manager", "member_id": member.id})
    name = await _actor_name(db, member, actor)
    if not name:
        return
    handler = people.name(actor.actor_ref, name)
    action = (f"{handler} 修改了 {target} 复议结果" if previous_closed
              else f"{handler} 提交了 {target} 结果复议处理结果")
    body = people.render(f"{action}，可前往绩效系统查看详情。\n\n{cycle_lines(cycle)}")
    tasks = [row for row in shared_tasks if row.revoked_at is None]
    authorizations = (await db.scalars(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.task_id.in_([row.id for row in tasks]),
        PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
        PerformanceNodeTaskAuthorization.project_id == project.id,
        PerformanceNodeTaskAuthorization.status == "ACTIVE"))).all() if tasks else []
    recipients = {}
    for row in tasks:
        for recipient in effective_handlers(row.handler_ref, [item for item in authorizations if item.task_id == row.id]):
            if recipient and recipient not in {appeal.employee_no, actor_no} and not (node_id and recipient == manager):
                recipients.setdefault(recipient, row.id)
    if not recipients:
        return
    appeal_node_id = await db.scalar(select(PerformanceProjectNodeSnapshot.node_id).where(
        PerformanceProjectNodeSnapshot.id == appeal.node_snapshot_id, PerformanceProjectNodeSnapshot.project_id == project.id))
    path = review_menu_path(cycle.id, project.id, appeal_node_id)
    for recipient, task_id in recipients.items():
        await enqueue(db, "reconsideration_decision", [appeal.id, appeal.version], recipient, title,
            body, path, guard={**guard, "task_id": task_id})


def _appeal_receipts(log):
    original_ids = {item.get("receiver_id") for item in log.receiver_snapshot or []
                    if item.get("receiver_id") and item.get("source") in {"performance_employee", "fixed_users"}}
    for row in log.result_snapshot or []:
        if (row.get("status") == "success" and str(row.get("message_id") or "").strip()
                and row.get("delivery_state", "accepted") == "accepted" and row.get("receiver_id") in original_ids):
            yield log.biz_id, row.get("appeal_transfer_id")


def _active_appeal_transfers(project):
    return select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.project_id == project.id,
        PerformanceNodeTaskAuthorization.cycle_ref == project.cycle_ref,
        PerformanceNodeTaskAuthorization.authorization_type == "TRANSFER",
        PerformanceNodeTaskAuthorization.status == "ACTIVE")


async def appeal_transfers(db, project, task_ids):
    statement = _active_appeal_transfers(project).where(PerformanceNodeTaskAuthorization.task_id.in_(task_ids))
    transfers = {}
    for grant in (await db.execute(statement.execution_options(populate_existing=True))).scalars().all():
        if grant.read_only or grant.task_id in transfers:
            transfers[grant.task_id] = (None, None)
        else:
            transfers[grant.task_id] = (grant.recipient_employee_no, grant.id)
    return transfers


async def _delivered_appeal_invitations(db, appeal, task_ids):
    from app.integrations.feishu.models import FeishuNotificationLog

    logs = (await db.execute(select(FeishuNotificationLog).where(
        FeishuNotificationLog.biz_type == "performance_reconsideration",
        FeishuNotificationLog.biz_id.in_([str(task_id) for task_id in task_ids]),
        FeishuNotificationLog.created_at >= appeal.submitted_at,
        FeishuNotificationLog.is_test.is_(False),
        FeishuNotificationLog.success_count > 0,
    ))).scalars().all()
    return {receipt for log in logs for receipt in _appeal_receipts(log)}


async def enqueue_reconsideration_withdrawal(db, project, appeal, tasks):
    if not tasks:
        return
    delivered = await _delivered_appeal_invitations(db, appeal, [row.id for row in tasks])
    if not delivered:
        return
    cycle = await _cycle(db, project)
    member = await _member(db, project, appeal.employee_no, appeal.member_snapshot_id)
    if cycle is None or member is None:
        return
    people = NoticePeople()
    name = people.name(appeal.employee_no, member.display_name)
    body = people.render(f"{name} 撤回了结果复议。你无需再对 Ta 本次复议进行处理\n\n{cycle_lines(cycle)}")
    transfers = await appeal_transfers(db, project, [row.id for row in tasks])
    for row in tasks:
        recipient, transfer_id = transfers.get(row.id, (row.handler_ref, None))
        if (str(row.id), transfer_id) in delivered and recipient and recipient != appeal.employee_no:
            await enqueue(db, "reconsideration_withdrawn", [appeal.id, appeal.version], recipient, "结果复议已撤回",
                body, guard=_person_guard(project, appeal.employee_no, "withdrawn", appeal_id=appeal.id,
                    version=appeal.version, task_id=row.id, transfer_id=transfer_id))


async def _active_member_calibration(db, project, task):
    from app.performance.projects_router import _task_window

    work, stage = PerformanceNodeTask, PerformanceProjectNodeSnapshot
    rows = (await db.execute(select(work, stage).join(stage, stage.id == work.node_snapshot_id).where(
        work.project_id == project.id, stage.project_id == project.id, work.cycle_ref == project.cycle_ref,
        work.member_snapshot_id == task.member_snapshot_id, work.target_employee_no == task.target_employee_no,
        work.task_kind == "calibration", stage.node_type == "calibration", work.revoked_at.is_(None)))).all()
    now = datetime.now(UTC)
    return any(start and end and start <= now < end for start, end in
               (_task_window(row, node, project) for row, node in rows))


async def capture_final_result(db, project, task, node, *, actor=None):
    from app.performance.projects_router import _effective_member_result, _has_formal_result, _matrix_node_schema, _result_reference_kind

    if getattr(project, "status", None) != PROJECT_STATUS_STARTED:
        return None
    if node.node_type != "calibration":
        if node.node_type != "result_reconsideration" and not (node.node_type == "evaluation"
                and ((node.config or {}).get("template") or {}).get("include_final_result")):
            return None
    if node.node_type == "evaluation" and _result_reference_kind(node) == "reviewer_360":
        return None
    try:
        effective = await _effective_member_result(project.id, project.cycle_ref, task.member_snapshot_id,
            task.target_employee_no, db, include_final_node=True)
    except HTTPException as exc:
        if exc.detail == "CALIBRATION_SOURCE_CONFLICT":
            return None
        raise
    final = effective["final_node"]
    if final is None or not _has_formal_result(effective):
        return None
    if actor is not None and node.node_type != "calibration" and await db.scalar(select(PerformanceNodeTask.id).where(
            PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id, PerformanceNodeTask.node_snapshot_id == final.id,
            PerformanceNodeTask.target_employee_no == task.target_employee_no, PerformanceNodeTask.revoked_at.is_(None),
            PerformanceNodeTask.handler_ref == str(actor.actor_ref)).limit(1)):
        if not await _active_member_calibration(db, project, task):
            return None
    final_schema = await _matrix_node_schema(final, project, db)
    return deepcopy(project_self_summary_answers(final_schema, effective["answers"], include_readonly=True))


def _management_context(recipient, project, cycle, role):
    return PerformanceAccessContext("EMPLOYEE", 0, "", None, ("performance.app",), (), (),
        effective_employee_no=recipient, management_role="hrbp" if role == "hrbp" else None,
        management_cycle_id=cycle.id if role == "hrbp" else None,
        management_project_id=project.id if role == "hrbp" else None)


async def _notice_final_node(db, project):
    node = PerformanceProjectNodeSnapshot
    finals = (await db.scalars(select(node).where(node.project_id == project.id, node.node_type == "evaluation",
        node.config["template"]["include_final_result"].as_boolean().is_(True)))).all()
    return finals[0] if len(finals) == 1 else None


async def _manager_final_access(db, project, cycle, member, recipient):
    from app.performance.projects_router import _reference_template
    from app.performance.self_summary_service import project_reference_content

    if not await _calibration_access(db, project, cycle, member, recipient, "manager"):
        return False
    final = await _notice_final_node(db, project)
    if final is None:
        return False
    task, node = PerformanceNodeTask, PerformanceProjectNodeSnapshot
    selected = (await db.execute(select(task, node).join(node, node.id == task.node_snapshot_id).where(
        node.project_id == project.id, node.node_type == "result_communication", task.project_id == project.id,
        task.cycle_ref == project.cycle_ref, task.member_snapshot_id == member.snapshot_id,
        task.target_employee_no == member.employee_no, task.revoked_at.is_(None), task.submitted_at.is_not(None),
    ).order_by(task.submitted_at.desc(), task.id.desc()).limit(1))).first()
    relation = {}
    if selected:
        template = await _reference_template(*selected, project, db)
        relation = next((item for item in template.get("content") or [] if item.get("content_slot") == "reference"
            and item.get("reference_kind") == "node" and item.get("reference_value") == final.node_id), {})
    projected, _ = project_reference_content(await _reference_template(None, final, project, db), relation, {})
    return any(section.get("fields") for section in projected)


async def _project_manager_task(db, project, member, recipient):
    from app.performance.assessment_roles import ROLE_PROJECT_MANAGER, node_role_code
    from app.performance.projects_router import _reference_template, _task_window, _viewable_node_reference
    from app.performance.self_summary_service import project_reference_content

    if not recipient or recipient != member.project_manager_employee_no or recipient == member.employee_no:
        return None
    task, node = PerformanceNodeTask, PerformanceProjectNodeSnapshot
    final = await _notice_final_node(db, project)
    if final is None:
        return None
    rows = (await db.execute(select(task, node).join(node, node.id == task.node_snapshot_id).where(
        node.project_id == project.id, task.project_id == project.id, task.cycle_ref == project.cycle_ref,
        node.node_type == "evaluation", task.task_kind == "evaluation", task.member_snapshot_id == member.snapshot_id,
        task.target_employee_no == member.employee_no, task_handler_condition(recipient),
    ).order_by(node.node_order, task.id))).all()
    for candidate, stage in rows:
        template = (stage.config or {}).get("template") or {}
        if node_role_code(template) != ROLE_PROJECT_MANAGER:
            continue
        start, _ = _task_window(candidate, stage, project)
        if start and start > datetime.now(UTC):
            continue
        relation = {} if stage.id == final.id else _viewable_node_reference(template, final.node_id)
        if relation is None:
            continue
        projected, _ = project_reference_content(await _reference_template(None, final, project, db), relation, {})
        if any(section.get("fields") for section in projected):
            return stage.node_order, stage.node_id, candidate.id, final.node_id
    return None


async def _calibration_access(db, project, cycle, member, recipient, role):
    if role == "project_manager":
        return bool(await _project_manager_task(db, project, member, recipient))
    context = _management_context(recipient, project, cycle, role)
    try:
        if role == "manager":
            if member.direct_supervisor_employee_no != recipient:
                return False
            scope = await resolve_result_view_scope(db, context, cycle_id=cycle.id, kind="team",
                project_id=project.id, employee_no=member.employee_no)
            return member.employee_no in scope.scopes.get(project.id, set())
        if role != "hrbp":
            return False
        scope = await named_project_scope(context, project, db, "performance.frontend.data-view", candidates=[member])
    except PerformanceIdentityMappingNotFound:
        return False
    except HTTPException as exc:
        if exc.status_code in {401, 403, 404}:
            return False
        raise
    return scope is None or member.employee_no in scope


async def _calibration_hrbps(db, project, cycle, member):
    organization = str(member.organization_ref or "").strip()
    by_depth = defaultdict(set)
    for permission, hidden in await load_cycle_hrbp_scopes(db, project.cycle_ref):
        if member.employee_no in hidden or not member_in_hrbp_scope(member, permission):
            continue
        for path in permission.scope or ():
            if organization == path or organization.startswith(f"{path}/"):
                by_depth[path.count("/")].add(permission.hrbp_employee_no)
    for depth in sorted(by_depth, reverse=True):
        eligible = {recipient for recipient in by_depth[depth] if recipient != member.employee_no
                    and await _calibration_access(db, project, cycle, member, recipient, "hrbp")}
        if eligible:
            return eligible
    return set()


def _calibration_path(cycle, project, role, member=None):
    query = {"cycle_id": cycle.id, "tab": "members"}
    if role == "hrbp":
        path = "/performance/project-management"
        query.update(management_role="hrbp", project_id=project.id)
    else:
        path = "/performance/review"
        query.update(node="__team-results__")
    if member is not None:
        query.update(member_project_id=project.id, employee_no=member.employee_no, rootReviewId=member.id)
    return path + "?" + urlencode(query)


def _project_report_path(cycle, project, destination, *, detail=False):
    _order, node_id, task_id, final_id = destination
    query = dict(cycle_id=cycle.id, project_id=project.id, node=node_id)
    if detail:
        query.update(rootReviewId=task_id, member_project_id=project.id,
                     activeTab=f"management-{final_id}")
    return "/performance/review?" + urlencode(query)


async def _last_calibration_deadline(db, project):
    from app.performance.projects_router import _node_timing

    nodes = (await db.scalars(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
        PerformanceProjectNodeSnapshot.node_type == "calibration"))).all()
    deadlines = []
    for node in nodes:
        timing = _node_timing(project, node) or {}
        times = [phase.get("end_at") for phase in (timing.get("phase_times") or {}).values()] or [timing.get("end_at")]
        deadlines.extend(_parse_node_datetime(str(value)) for value in times)
    return max(deadlines) if deadlines and all(deadlines) else None


async def enqueue_final_result_change(db, project, task, node, actor, before):
    if before is None:
        return
    await db.flush()
    current = await capture_final_result(db, project, task, node)
    if current is None or before == current:
        return
    cycle = await _cycle(db, project)
    member = await _member(db, project, task.target_employee_no)
    if cycle is None or member is None or member.snapshot_id != task.member_snapshot_id:
        return
    settings = await db.get(PerformanceNotificationSetting, 1)
    merge = (settings is not None and settings.calibration_delivery_mode == "after_calibration"
             and (node.node_type == "calibration" or await _active_member_calibration(db, project, task)))
    deadline = await _last_calibration_deadline(db, project) if merge else None
    if merge and (deadline is None or datetime.now(UTC) >= deadline):
        return
    name = await _actor_name(db, member, actor)
    if not name:
        return
    recipients = {"hrbp": await _calibration_hrbps(db, project, cycle, member)}
    manager = member.direct_supervisor_employee_no
    if manager and manager != member.employee_no and await _manager_final_access(db, project, cycle, member, manager):
        recipients["manager"] = {manager}
    destination = await _project_manager_task(db, project, member, member.project_manager_employee_no) if member.project_manager_employee_no else None
    if destination:
        recipients["project_manager"] = {member.project_manager_employee_no}
    people = NoticePeople()
    handler = people.name(actor.actor_ref, name)
    target = people.name(task.target_employee_no, member.display_name)
    body = people.render(f"{handler} 修改了 {target} 的绩效评估结果。\n\n{cycle_lines(cycle)}")
    for role, refs in recipients.items():
        for recipient in sorted(refs - {str(actor.actor_ref)}):
            title = "直属下级的绩效评估结果变更" if role == "manager" else "绩效评估结果变更"
            guard = _person_guard(project, member.employee_no, "calibration", role=role, member_id=member.id)
            key = [project.id, role, member.id] if merge else [task.id, task.answer_version, role]
            if role == "project_manager":
                title = "项目下级的绩效评估结果变更"
                guard.update(actor=str(actor.actor_ref), actor_name=name, target_name=member.display_name, destination=list(destination))
                path = _project_report_path(cycle, project, destination, detail=True)
                if merge:
                    key.append(str(actor.actor_ref))
            else:
                path = _calibration_path(cycle, project, role, member)
            await enqueue(db, "calibration_merge_source" if merge else "calibration_changed", key, recipient,
                title, body, path, due_at=deadline, guard=guard, replace=merge)


def _project_report_summary(project, cycle, guards):
    people = NoticePeople()
    by_actor = defaultdict(dict)
    for guard in guards:
        by_actor[(guard["actor"], guard["actor_name"])][guard["employee_no"]] = guard["target_name"]
    lines = ["在绩效校准期间，你的项目下级的绩效评估结果发生了变更。", "", bold_card_name(project.name)]
    for (actor, label), targets in sorted(by_actor.items()):
        names = "、".join(people.name(no, name) for no, name in sorted(targets.items()))
        lines.append(f"{people.name(actor, label)} 修改了以下人员的绩效评估结果：{names}")
    return people.render("\n".join(lines) + "\n\n" + cycle_lines(cycle))


async def collect_calibration_notices(db, now):
    notice = PerformanceLifecycleNotification
    ready = (notice.kind == "calibration_merge_source", notice.status == "pending",
             notice.due_at <= now, notice.expires_at > now)
    project_key = notice.payload["guard"]["project_id"].as_integer()
    project_ids = (await db.scalars(select(project_key).where(*ready).distinct().limit(25))).all()
    count = 0
    for project_id in sorted(project_ids):
        project = await db.scalar(select(PerformanceProject).where(PerformanceProject.id == project_id).with_for_update(skip_locked=True))
        if project is None:
            continue
        cycle = await _cycle(db, project)
        sources = (await db.scalars(select(notice).where(*ready, project_key == project_id).with_for_update())).all()
        deadline = await _last_calibration_deadline(db, project)
        if deadline is not None and deadline > now:
            for row in sources:
                row.due_at, row.expires_at = deadline, deadline + timedelta(days=1)
            continue
        groups = defaultdict(list)
        for row in sources:
            guard = row.payload["guard"]
            row.status, row.outcome = "skipped", "NOT_AUTHORIZED"
            if cycle is not None and deadline is not None and await guard_allows(db, row.recipient, guard):
                groups[(row.recipient, guard["role"])].append(guard)
                row.outcome = "MERGED"
        for (recipient, role), guards in groups.items():
            members = {item["employee_no"]: item["member_id"] for item in guards}
            if role == "project_manager":
                destination = min(item["destination"] for item in guards)
                count += await enqueue(db, "calibration_changed_merge", [project.id, role, deadline.isoformat()], recipient,
                    "项目下级的绩效评估结果变更", _project_report_summary(project, cycle, guards),
                    _project_report_path(cycle, project, destination), scoped_link=True,
                    guard={"type": "result:calibration_merge", "project_id": project.id, "role": role, "members": members,
                           "node": destination[1], "changes": [
                               {key: item[key] for key in ("actor", "actor_name", "employee_no", "target_name")} for item in guards]})
                continue
            title = "绩效评估结果变更" if role == "manager" else "支持的团队内人员绩效评估结果变更"
            description = (f"绩效校准期间，{len(members)} 名直属下级的绩效结果发生变更。" if role == "manager"
                           else f"绩效校准期间，你支持的团队内 {len(members)} 名人员的绩效评估结果发生变更。")
            count += await enqueue(db, "calibration_changed_merge", [project.id, role, deadline.isoformat()], recipient,
                title, f"{description}\n\n{cycle_lines(cycle)}", _calibration_path(cycle, project, role), scoped_link=True,
                guard={"type": "result:calibration_merge", "project_id": project.id, "role": role, "members": members})
    return count


async def refresh_project_report(db, row):
    guard = row.payload["guard"]
    project = await db.get(PerformanceProject, guard["project_id"], populate_existing=True)
    if not project or project.status != PROJECT_STATUS_STARTED:
        return None
    cycle = await _cycle(db, project)
    if cycle is None:
        return None
    visible, destinations = {}, []
    for employee, member_id in guard["members"].items():
        member = await _member(db, project, employee)
        if member and member.id == member_id:
            dest = await _project_manager_task(db, project, member, row.recipient)
            if dest:
                visible[employee] = member_id
                destinations.append(dest)
    changes = [item for item in guard["changes"] if item["employee_no"] in visible]
    if not changes:
        return None
    dest = min(destinations)
    return {**row.payload, **body_payload(_project_report_summary(project, cycle, changes)),
            "path": _project_report_path(cycle, project, dest) + "&" + urlencode({"notice": row.event_key}),
            "guard": {**guard, "node": dest[1], "members": visible, "changes": changes}}


async def guard_allows(db, recipient, guard):
    kind = guard["type"]
    project = await db.get(PerformanceProject, guard["project_id"], populate_existing=True)
    if project is None or project.status != PROJECT_STATUS_STARTED:
        return False
    employee_no = guard.get("employee_no")
    if kind in {"result:calibration", "result:calibration_merge"}:
        members = guard["members"] if kind == "result:calibration_merge" else {employee_no: guard["member_id"]}
        cycle = await _cycle(db, project)
        if cycle is None or not members or recipient in members:
            return False
        for target, member_id in members.items():
            member = await _member(db, project, target)
            if member is None or member.id != member_id:
                return False
            if guard["role"] == "project_manager" and kind == "result:calibration":
                dest = await _project_manager_task(db, project, member, recipient)
                if not dest or list(dest) != guard.get("destination"):
                    return False
            elif guard["role"] == "manager":
                if not await _manager_final_access(db, project, cycle, member, recipient):
                    return False
            elif guard["role"] == "hrbp":
                if recipient not in await _calibration_hrbps(db, project, cycle, member):
                    return False
            elif not await _calibration_access(db, project, cycle, member, recipient, guard["role"]):
                return False
        return True
    if kind == "result:personal":
        opening = await db.get(PerformanceResultOpening, guard["opening_id"])
        return bool(opening and opening.project_id == project.id and opening.employee_no == recipient == employee_no)
    if kind not in {"result:appeal", "result:withdrawn"}:
        return False
    appeal = await db.get(PerformanceResultReconsideration, guard["appeal_id"], populate_existing=True)
    if appeal is None or appeal.project_id != project.id or appeal.employee_no != employee_no:
        return False
    task_id = guard.get("task_id")
    if task_id is not None and recipient == employee_no:
        return False
    if kind == "result:withdrawn":
        if recipient == employee_no or appeal.withdrawn_at is None or appeal.version != guard["version"] or task_id is None:
            return False
        transfer_id = guard.get("transfer_id")
        if (str(task_id), transfer_id) not in await _delivered_appeal_invitations(db, appeal, [task_id]):
            return False
        condition = PerformanceNodeTask.revoked_at == appeal.withdrawn_at
        if transfer_id is None:
            transferred = _active_appeal_transfers(project).with_only_columns(PerformanceNodeTaskAuthorization.task_id)
            condition &= (PerformanceNodeTask.handler_ref == recipient) & PerformanceNodeTask.id.not_in(transferred)
        elif (await appeal_transfers(db, project, [task_id])).get(task_id) != (recipient, transfer_id):
            return False
    else:
        if (appeal.closed_at is None or appeal.withdrawn_at is not None or appeal.version < guard["version"]
                or recipient == guard.get("actor_no")):
            return False
        if "actor_no" not in guard and (appeal.version != guard["version"] or
                (appeal.closed_by_type == "EMPLOYEE" and recipient == appeal.closed_by_ref)):
            return False
        if guard.get("role") == "manager":
            cycle = await _cycle(db, project)
            member = await _member(db, project, employee_no, appeal.member_snapshot_id)
            return bool(cycle and member and member.id == guard["member_id"]
                        and await _manager_appeal_node(db, project, cycle, member, recipient, appeal))
        if task_id is None:
            return recipient == employee_no and await _appeal_personal_access(db, project, appeal)
        condition = task_handler_condition(recipient)
    return bool(await db.scalar(select(PerformanceNodeTask.id).where(
        PerformanceNodeTask.id == task_id, PerformanceNodeTask.project_id == project.id,
        PerformanceNodeTask.cycle_ref == project.cycle_ref, PerformanceNodeTask.member_snapshot_id == appeal.member_snapshot_id,
        PerformanceNodeTask.node_snapshot_id == appeal.node_snapshot_id, PerformanceNodeTask.target_employee_no == employee_no,
        PerformanceNodeTask.task_kind == "result_reconsideration", condition,
    )))
