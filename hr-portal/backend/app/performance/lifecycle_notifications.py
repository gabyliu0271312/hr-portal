from collections import Counter
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import re
from urllib.parse import urlencode, unquote, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from app.performance.models import PerformanceLifecycleNotification as Notice, PerformanceNotificationSetting


KIND = "performance_lifecycle_notices"
CLAIM_INFO_KEY = "performance_lifecycle_notice_claim"
SCHEDULE_STATS_KEY = "performance_schedule_stats"
BEIJING = ZoneInfo("Asia/Shanghai")
PERFORMANCE_CARD_BUTTON = "前往创梦绩效"
_CARD_NAME_ESCAPE = str.maketrans({char: "\\" + char for char in "\\`*_~[]<>"})


def bold_card_name(name):
    label = " ".join(name.splitlines()).strip().translate(_CARD_NAME_ESCAPE)
    return f"**{label}**" if label else ""


class _NoticeBody(str):
    def __new__(cls, text, mentions=()):
        body = super().__new__(cls, text)
        body.mentions = mentions
        return body


class NoticePeople:
    def __init__(self):
        self._prefix = f"[person:{uuid4().hex}:"
        self._names = []

    def name(self, employee_no, display_name):
        if not employee_no or not display_name:
            return display_name
        token = f"{self._prefix}{len(self._names)}]"
        self._names.append((str(employee_no), display_name))
        return token

    def render(self, body):
        text, mentions, end, offset = [], [], 0, 0
        for match in re.finditer(re.escape(self._prefix) + r"(\d+)\]", body):
            employee_no, display_name = self._names[int(match[1])]
            text.extend((body[end:match.start()], display_name))
            start = offset + match.start() - end
            offset = start + len(display_name)
            mentions.append([start, offset, employee_no])
            end = match.end()
        return _NoticeBody("".join(text) + body[end:], mentions)


def body_payload(body):
    return {"body": str(body), "card_mentions": body.mentions} if getattr(body, "mentions", None) else {"body": str(body)}


def local_date(value):
    return value.astimezone(BEIJING).strftime("%Y-%m-%d") if value else "—"


def local_time(value):
    return value.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M") if value else "—"


def cycle_lines(cycle):
    return f"评估周期：{cycle.name}\n周期范围：{local_date(cycle.start_at)} - {local_date(cycle.end_at)}"


def review_menu_path(cycle_id, project_id, node_id):
    if not (cycle_id and project_id and node_id):
        return None
    return "/performance/review?" + urlencode(dict(cycle_id=cycle_id, project_id=project_id, node=node_id))


def performance_notice_url(path):
    from app.core.config import settings
    from app.integrations.feishu.feishu_client import performance_feishu_enabled

    if not path or not settings.PUBLIC_BASE_URL:
        return None
    if performance_feishu_enabled():
        path = "/performance/feishu/entry?" + urlencode({"redirect": path})
    return settings.PUBLIC_BASE_URL.rstrip("/") + path


def internal_path(path):
    parts = urlsplit(path)
    return (path.startswith("/performance") and not parts.scheme and not parts.netloc
            and (parts.path == "/performance" or parts.path.startswith("/performance/"))
            and "%" not in parts.path and not any(part in {".", ".."} for part in parts.path.split("/"))
            and "\\" not in path and not any(ord(char) < 32 for char in unquote(path)))


async def enqueue(db, kind, key, recipient, title, body, path=None, *, due_at=None, expires_at=None, guard=None, replace=False, button_text=PERFORMANCE_CARD_BUTTON, scoped_link=False):
    recipient = str(recipient or "").strip()
    if not recipient:
        return False
    if path is not None and not internal_path(path):
        raise ValueError("Invalid performance notification destination")
    event_key = sha256(json.dumps([kind, key, recipient], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    if scoped_link and path:
        path += ("&" if "?" in path else "?") + urlencode({"notice": event_key})
    due_at = due_at or datetime.now(UTC)
    payload = {"title": title, **body_payload(body), "path": path, "guard": guard, "button_text": button_text}
    if guard and guard.get('operation') and kind in {'cal_authorized', 'cal_parent_granted', 'cal_auth_revoked', 'cal_parent_revoked'}:
        if not guard['operation'][1]:
            due_at += timedelta(minutes=5)
        while True:
            existing = await db.scalar(select(Notice).where(Notice.event_key == event_key).with_for_update().execution_options(populate_existing=True))
            if not existing or existing.status == 'pending':
                break
            if all(pair in existing.payload['guard']['items'] for pair in guard['items']):
                return False
            event_key = sha256(f'{event_key}:continuation'.encode()).hexdigest()
        if existing:
            previous = existing.payload['guard']['items']
            guard['items'] = previous + [item for item in guard['items'] if item not in previous]
            existing.payload, existing.due_at = payload, due_at
            await db.flush()
            return True
    statement = insert(Notice).values(kind=kind, event_key=event_key, recipient=recipient,
        payload=payload,
        due_at=due_at, expires_at=expires_at or (due_at + timedelta(days=1)))
    if replace:
        statement = statement.on_conflict_do_update(index_elements=[Notice.event_key],
            set_={"payload": statement.excluded.payload, "due_at": statement.excluded.due_at,
                  "expires_at": statement.excluded.expires_at}, where=Notice.status == "pending")
    else:
        statement = statement.on_conflict_do_nothing(index_elements=[Notice.event_key])
    return (await db.scalar(statement.returning(Notice.id))) is not None


async def _landing_notice(db, context, cycle_id, event_key, kinds):
    from app.performance.auth_context import PerformanceIdentityMappingNotFound, resolve_trusted_performance_actor
    from app.performance.models import PerformanceCycle

    cycle = await db.get(PerformanceCycle, cycle_id)
    if cycle is None:
        raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
    try:
        actor = await resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref, require_employee_identity=True)
    except PerformanceIdentityMappingNotFound as exc:
        raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND") from exc
    if actor.actor_type != "EMPLOYEE":
        raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
    notice = await db.scalar(select(Notice).where(Notice.event_key == event_key, Notice.recipient == actor.actor_ref,
        Notice.kind.in_(kinds), Notice.status.in_(("dispatching", "sent", "unknown"))))
    if notice is None:
        raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
    return cycle, notice, notice.payload["guard"]


def limit_notice_members(authorized, scopes):
    return [(project, scopes[project.id] if scope is None else scope & scopes[project.id])
            for project, scope in authorized if project.id in scopes]


async def notice_member_scope(db, context, cycle_id, event_key, role, *, node=None):
    from app.performance.models import PROJECT_STATUS_STARTED, PerformanceProject
    from app.performance.notification_people import leaver_group_scope
    from app.performance.notification_results import _calibration_hrbps, _manager_final_access, _member, _project_manager_task

    kinds = ("calibration_changed_merge", "reviewer_offboarding") if role == "hrbp" else ("calibration_changed_merge",)
    cycle, notice, guard = await _landing_notice(db, context, cycle_id, event_key, kinds)
    from app.performance.self_exclusion import excluded_employee_nos

    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    if notice.kind == "reviewer_offboarding":
        if guard["type"] != "people:leaver_group" or guard["cycle_id"] != cycle_id:
            raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
        visible, _complete = await leaver_group_scope(db, notice.recipient, guard)
        return {pid: employees - excluded for pid, employees in visible.items() if employees - excluded}
    project = await db.get(PerformanceProject, guard["project_id"])
    if (project is None or project.cycle_ref != cycle.cycle_ref or guard["role"] != role
            or role == "project_manager" and node != guard.get("node")):
        raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
    if project.status != PROJECT_STATUS_STARTED:
        return {}
    members = set()
    for target, member_id in guard["members"].items():
        if target in excluded:
            continue
        member = await _member(db, project, target)
        if member is None or member.id != member_id:
            continue
        if role == "hrbp":
            allowed = notice.recipient in await _calibration_hrbps(db, project, cycle, member)
        elif role == "project_manager":
            dest = await _project_manager_task(db, project, member, notice.recipient)
            allowed = dest and dest[1] == node
        else:
            allowed = await _manager_final_access(db, project, cycle, member, notice.recipient)
        if allowed:
            members.add(target)
    return {project.id: members} if members else {}


async def communication_notice_tasks(db, context, cycle_id, event_key, keyword, page, page_size):
    from app.performance.models import PerformanceOtherSetting
    from app.performance.notification_schedule import COMMUNICATION, _handlers, _work
    from app.performance.projects_router import _final_result_locked, _overdue_submission_policy, _self_summary_state

    cycle, notice, guard = await _landing_notice(db, context, cycle_id, event_key, ("communication_executor",))
    if guard.get("cycle_id") != cycle_id:
        raise HTTPException(404, "PERFORMANCE_NOTICE_NOT_FOUND")
    from app.performance.self_exclusion import excluded_employee_nos

    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    ids = set(guard["pending"])
    work = [item for item in await _work(db, ids) if item.cycle.id == cycle.id and item.node.node_type == COMMUNICATION
            and item.task.target_employee_no not in excluded and not item.completed] if ids else []
    handlers = await _handlers(db, work, recipient=notice.recipient)
    setting = await db.get(PerformanceOtherSetting, 1) if work else None
    items = []
    search = (keyword or "").strip().casefold()
    for item in sorted(work, key=lambda item: item.order):
        task, node, project = item.task, item.node, item.project
        if notice.recipient not in handlers.get(task.id, ()) or search not in item.member.display_name.casefold():
            continue
        overdue_allowed = _overdue_submission_policy(cycle, node, setting)
        if not _self_summary_state(task, item.start, item.end, overdue_allowed)[1] or await _final_result_locked(task, node, db):
            continue
        items.append(dict(task_id=task.id, project_id=project.id, display_name=item.member.display_name,
            project_name=project.name, node_name=node.name, node_id=node.node_id, status="pending", due_at=item.end))
    start = (page - 1) * page_size
    return {"items": items[start:start + page_size], "total": len(items)}


async def claim_notifications(db, run_id, now, *, batch_size=50):
    await db.execute(update(Notice).where(Notice.status == "dispatching", Notice.claimed_at < now - timedelta(hours=1))
                     .values(status="unknown", outcome="DELIVERY_UNCONFIRMED"))
    await db.execute(update(Notice).where(Notice.status == "pending", Notice.expires_at <= now)
                     .values(status="skipped", outcome="EXPIRED"))
    rows = (await db.scalars(select(Notice).where(Notice.status == "pending", Notice.due_at <= now,
        Notice.expires_at > now, Notice.kind.not_in(("calibration_merge_source", "late_360_feedback_source")))
        .order_by(Notice.due_at, Notice.id).limit(min(max(batch_size, 1), 100)).with_for_update(skip_locked=True))).all()
    for row in rows:
        row.status, row.claim_run_id, row.claimed_at = "dispatching", run_id, now
    await db.flush()
    return [row.id for row in rows]


async def _allowed(db, row, now):
    guard = row.payload.get("guard") or {}
    kind = guard.get("type", "")
    if kind == "schedule":
        from app.performance.notification_schedule import validate_schedule_guard
        return await validate_schedule_guard(db, row.recipient, guard, now)
    if kind.startswith("result:"):
        from app.performance.notification_results import guard_allows
        return await guard_allows(db, row.recipient, guard)
    if kind.startswith("people:"):
        from app.performance.notification_people import guard_allows
        return await guard_allows(db, row.recipient, guard)
    if kind.startswith("delegation:"):
        from app.performance.notification_delegation import guard_allows
        if row.kind in {'cal_auth_revoked', 'cal_parent_revoked'} and guard.get('operation'):
            items = [pair for pair in guard['items'] if await guard_allows(db, row.recipient, {**guard, 'items': [pair]})]
            if not items:
                return False
            body = guard.get('base_body', row.payload['body'])
            row.payload = {**row.payload, 'body': f'{body}本次撤销：{len(items)} 人。',
                           'guard': {**guard, 'items': items, 'base_body': body}}
            return True
        return await guard_allows(db, row.recipient, guard)
    return not guard


def _retry(row, now, reason):
    row.status, row.outcome = "pending", reason
    row.due_at = now + timedelta(minutes=5)
    row.claim_run_id, row.claimed_at = None, None


async def dispatch_notifications(db, ids, run_id):
    from app.integrations.feishu.models import FeishuNotificationLog
    from app.integrations.feishu.notification_service import _global_delivery_mode, send_notification
    from app.integrations.feishu.receiver_resolver import performance_notification_config
    from app.integrations.feishu.schemas import CardButtonConfig, MessageConfig

    sent = 0
    stats = getattr(db, "info", {}).pop(SCHEDULE_STATS_KEY, Counter())
    for row_id in ids:
        row = await db.scalar(select(Notice).where(Notice.id == row_id, Notice.status == "dispatching",
            Notice.claim_run_id == run_id).with_for_update())
        if row is None:
            continue
        now = datetime.now(UTC)
        settings = await db.get(PerformanceNotificationSetting, 1, populate_existing=True)
        if row.expires_at <= now or (settings is not None and not settings.feishu_push_enabled):
            row.status, row.outcome = "skipped", "EXPIRED_OR_NOT_AUTHORIZED"
            continue
        if (row.payload.get("guard") or {}).get("calibration") and row.kind in ("cal_authorized", "cal_parent_granted"):
            from app.performance.notification_delegation import refresh_calibration_grant
            refreshed = await refresh_calibration_grant(db, row.recipient, row.payload, now)
            if refreshed is None:
                row.status, row.outcome = "skipped", "GRANT_NO_LONGER_ACTIVE"
                continue
            row.payload, due_at, expires_at = refreshed
            if expires_at is not None:
                row.expires_at = expires_at
            if due_at > now:
                row.status, row.outcome, row.due_at = "pending", "WAITING_FOR_STAGE", due_at
                row.claim_run_id, row.claimed_at = None, None
                continue
        if row.kind == "calibration_changed_merge" and (row.payload.get("guard") or {}).get("role") == "project_manager":
            from app.performance.notification_results import refresh_project_report
            refreshed = await refresh_project_report(db, row)
            if refreshed is None:
                row.status, row.outcome = "skipped", "NO_LONGER_AUTHORIZED_OR_INVALID_PATH"
                continue
            row.payload = refreshed
        elif row.kind in ("todo", "progress_daily"):
            from app.performance.notification_schedule import refresh_progress_daily, refresh_todo

            skips = Counter()
            flag = "todo_task_notification_enabled" if row.kind == "todo" else "progress_daily_notification_enabled"
            if settings is not None and not getattr(settings, flag):
                skips["NOTIFICATION_DISABLED"] += 1
                refreshed = None
            elif row.kind == "todo":
                refreshed = await refresh_todo(db, row.recipient, row.payload, now, row.expires_at, skips=skips)
            else:
                refreshed = await refresh_progress_daily(db, row.recipient, row.payload, now, skips=skips)
            if refreshed is None and not skips:
                skips["INVALID_SCHEDULE_GUARD"] += 1
            for reason, count in skips.items():
                stats[f"{row.kind}.refresh.{reason}"] += count
            if refreshed is None:
                row.status = "skipped"
                row.outcome = next(iter(skips)) if len(skips) == 1 else "NO_ELIGIBLE_TASKS"
                continue
            row.payload = refreshed
        elif row.kind in ("stage_start", "late_360_feedback", "key_work_change"):
            if row.kind == "stage_start":
                from app.performance.notification_schedule import refresh_stage_start
                refreshed = (await refresh_stage_start(db, row.recipient, row.payload, now)
                             if settings is None or settings.stage_start_notification_enabled else None)
            elif row.kind == "key_work_change":
                from app.performance.notification_people import refresh_key_work
                refreshed = await refresh_key_work(db, row.recipient, row.payload, now)
            else:
                from app.performance.notification_people import refresh_late_feedback
                refreshed = await refresh_late_feedback(db, row.recipient, row.payload, now)
            if refreshed is None:
                row.status, row.outcome = "skipped", "NO_LONGER_AUTHORIZED_OR_INVALID_PATH"
                continue
            row.payload = refreshed
        elif not await _allowed(db, row, now):
            row.status, row.outcome = "skipped", "NO_LONGER_AUTHORIZED_OR_INVALID_PATH"
            continue
        path = row.payload.get("path")
        if path and not internal_path(path):
            row.status, row.outcome = "skipped", "NO_LONGER_AUTHORIZED_OR_INVALID_PATH"
            continue
        url = performance_notice_url(path) if path else None
        if path and not url:
            _retry(row, now, "PUBLIC_BASE_URL_REQUIRED")
            continue
        button_text = row.payload.get("button_text")
        if not button_text or button_text == "前往飞书绩效":
            button_text = PERFORMANCE_CARD_BUTTON
        config = await performance_notification_config(db, row.recipient,
            message=MessageConfig(title_template="{{title}}", content_template="{{body}}"),
            card_button=CardButtonConfig(enabled=bool(url), text=button_text, url=url or ""))
        if config is None:
            _retry(row, now, "RECIPIENT_UNMAPPED")
            continue
        delivery_mode = await _global_delivery_mode(db)
        mentions = row.payload.get("card_mentions")
        result = await send_notification(config, {"title": row.payload["title"], "body": row.payload["body"]}, db,
            is_test=delivery_mode == "test_receiver", biz_type="performance_lifecycle_notice", biz_id=row.event_key,
            **({"card_mentions": mentions} if mentions else {}))
        row.notification_log_id = result.log_id
        log = await db.get(FeishuNotificationLog, result.log_id) if result.log_id is not None else None
        snapshots = (log.result_snapshot or []) if log is not None else []
        if "NOTIFICATION_PREVIEW_ONLY" in result.errors or delivery_mode == "blocked":
            row.status, row.outcome = "skipped", "NOTIFICATION_PREVIEW_ONLY"
        elif any(item.get("message_id") for item in snapshots):
            row.status, row.outcome = "sent", "TEST_RECEIVER" if delivery_mode == "test_receiver" else "DELIVERED"
            sent += int(delivery_mode != "test_receiver")
        elif snapshots and all(item.get("status") == "resolve_error" for item in snapshots):
            _retry(row, now, "RECIPIENT_UNMAPPED")
        else:
            row.status, row.outcome = "unknown", "DELIVERY_UNCONFIRMED"
    await db.flush()
    message = f"performance lifecycle notices: claimed={len(ids)}, delivered={sent}"
    if stats:
        message += "; " + ", ".join(f"{key}={stats[key]}" for key in sorted(stats))
    return sent, message
