"""Authorized business scopes over frozen calibration tasks and delegation chains."""
import hashlib
import json
from collections import Counter
from copy import deepcopy
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select

from app.core.request_trace import trace_stage
from app.performance.authorization_service import PerformanceObjectAuthorizationDenied, PerformanceObjectAuthorizationService
from app.performance.calibration_service import calibration_task_scope, visible_calibration_rule
from app.performance.self_exclusion import excluded_employee_nos
from app.performance.models import PerformanceNodeTask, PerformanceNodeTaskAuthorization, PerformanceProject, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceAuthorizationSnapshotPerson, PROJECT_STATUS_STARTED
from app.performance.task_authorization_service import effective_handlers, task_handler_condition


def rule_ids(task, node):
    phase = next((item for item in ((node.config or {}).get("calibration") or {}).get("phases", []) if item.get("phase_id") == task.phase_id), {})
    return next((list(item.get("source_rule_ids") or []) for item in phase.get("assignments") or [] if item.get("handler_ref") == task.handler_ref and item.get("employee_no") == task.target_employee_no), [])


def rule_completed(task, source_rule_id):
    state = getattr(task, "calibration_rule_completions", None)
    if source_rule_id is None:
        return bool(getattr(task, "calibration_completed_at", None)) if state is None else bool(state.get("rules")) and all(state["rules"].values())
    return bool(state and state.get("rules", {}).get(source_rule_id))


def responsibility_completed(task, node=None):
    state = getattr(task, "calibration_rule_completions", None)
    if state is None:
        return getattr(task, "calibration_completed_at", None) is not None
    sources = rule_ids(task, node) if node is not None else list(state.get("rules", {}))
    if not sources and "__legacy__" in state.get("rules", {}):
        sources = ["__legacy__"]
    return bool(sources) and all(rule_completed(task, identity) for identity in sources)


def complete_rule(task, node, source_rule_id, actor_ref, now):
    state = deepcopy(getattr(task, "calibration_rule_completions", None))
    if state is None:
        state = {"rules": {identity: None for identity in rule_ids(task, node)}, "history_ambiguous": getattr(task, "calibration_completed_at", None) is not None}
    selected = [source_rule_id] if source_rule_id is not None else list(state["rules"]) or ["__legacy__"]
    for identity in selected:
        if not state["rules"].get(identity):
            state["rules"][identity] = {"completed_at": now.isoformat(), "completed_by": str(actor_ref)}
    task.calibration_rule_completions = state
    if getattr(task, "calibration_completed_at", None) is None:
        task.calibration_completed_at = now
        task.calibration_completed_by = str(actor_ref)


async def visible_adjusters(db, task, node, actor_ref):
    from app.performance.projects_router import _calibration_delegation_groups

    if not task.phase_id or not calibration_task_scope(task, node):
        return []
    tasks = (await db.execute(select(PerformanceNodeTask).where(
        PerformanceNodeTask.project_id == task.project_id,
        PerformanceNodeTask.cycle_ref == task.cycle_ref,
        PerformanceNodeTask.member_snapshot_id == task.member_snapshot_id,
        PerformanceNodeTask.node_snapshot_id == task.node_snapshot_id,
        PerformanceNodeTask.target_employee_no == task.target_employee_no,
        PerformanceNodeTask.phase_id == task.phase_id,
        PerformanceNodeTask.task_kind == "calibration",
        PerformanceNodeTask.revoked_at.is_(None),
    ).order_by(PerformanceNodeTask.id))).scalars().all()
    by_id = {item.id: item for item in tasks if calibration_task_scope(item, node)}
    if task.id not in by_id:
        return []
    records = (await db.execute(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.task_id.in_(by_id),
        PerformanceNodeTaskAuthorization.project_id == task.project_id,
        PerformanceNodeTaskAuthorization.cycle_ref == task.cycle_ref,
        PerformanceNodeTaskAuthorization.status == "ACTIVE",
    ).order_by(PerformanceNodeTaskAuthorization.id))).scalars().all()
    transfers = [record for record in records if record.authorization_type == "TRANSFER"]
    delegated, _ = _calibration_delegation_groups(records)
    transferred = {record.task_id for record in transfers}
    parents = {record.id: record for record in delegated}
    responsibilities = {}
    allowed = False
    for item in by_id.values():
        if item.id in transferred:
            continue
        allowed |= item.id == task.id and str(item.handler_ref) == actor_ref
        completed = responsibility_completed(item, node)
        state = item.calibration_rule_completions
        sources = rule_ids(item, node) or ["__legacy__"]
        times = [state["rules"][source].get("completed_at") for source in sources] if completed and state else []
        date = (max(times) if times and all(times) else None) if state else item.calibration_completed_at
        responsibilities.setdefault(str(item.handler_ref), []).append((completed, date))
    for record in [*transfers, *delegated]:
        settings = record.authorization_settings or {}
        sources = {settings.get("source_rule_id")} - {None}
        read_only = record.read_only
        parent = parents.get(settings.get("parent_authorization_id"))
        while parent is not None:
            parent_settings = parent.authorization_settings or {}
            sources.update({parent_settings.get("source_rule_id")} - {None})
            read_only |= parent.read_only
            parent = parents.get(parent_settings.get("parent_authorization_id"))
        if len(sources) > 1 or not sources.issubset(rule_ids(by_id[record.task_id], node)):
            continue
        person = str(record.recipient_employee_no)
        allowed |= record.task_id == task.id and person == actor_ref
        if not read_only:
            date = settings.get("calibration_completed_at")
            responsibilities.setdefault(person, []).append((bool(date), date))
    if not allowed or len(responsibilities) < 2:
        return []
    people = (await db.execute(select(PerformanceAuthorizationSnapshotPerson).join(
        PerformanceProjectMemberSnapshot,
        PerformanceProjectMemberSnapshot.source_snapshot_id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
    ).where(
        PerformanceProjectMemberSnapshot.id == task.member_snapshot_id,
        PerformanceProjectMemberSnapshot.project_id == task.project_id,
        PerformanceProjectMemberSnapshot.cycle_ref == task.cycle_ref,
        PerformanceAuthorizationSnapshotPerson.employee_no.in_(responsibilities),
    ))).scalars().all()
    names = {str(person.employee_no): person.display_name for person in people if person.display_name}
    result = []
    for person, entries in responsibilities.items():
        if person not in names:
            continue
        completed = all(done for done, _ in entries)
        dates = [date if isinstance(date, str) else date.isoformat() for _, date in entries if date]
        result.append({"adjuster_id": person, "display_name": names[person], "adjust_finished": completed,
                       "finished_time": max(dates) if completed and len(dates) == len(entries) else None})
    return result if len(result) >= 2 else []


def scope_key(project, node, phase_id, handler, rule_id, records=()):
    identity = [project.id, node.id, phase_id, handler, rule_id, min((record.id for record in records), default=None)]
    return "cal-" + hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


_ALL_CALIBRATORS = object()


def scope_groups(project, node, tasks, records, actor_ref):
    from app.performance import projects_router as routes
    by_id = {task.id: task for task in tasks}
    records = [record for record in records if record.task_id in by_id and record.project_id == project.id and record.cycle_ref == project.cycle_ref and record.status == "ACTIVE"]
    transferred = {record.task_id for record in records if record.authorization_type == "TRANSFER"}
    owned = [task for task in tasks if (actor_ref is _ALL_CALIBRATORS or str(task.handler_ref) == actor_ref) and task.id not in transferred]
    result = []
    for (phase_id, handler, rule_id), values in routes._calibration_rule_task_groups(node, owned, None).items():
        result.append({"scope_key": scope_key(project, node, phase_id, handler, rule_id), "tasks": values, "authorizations": [], "source_rule_ids": [rule_id] if rule_id is not None else None, "source_rule_id": rule_id, "mode": "INHERIT", "read_only": False})
    partitions = {}
    for record in records:
        task = by_id[record.task_id]
        partitions.setdefault((task.phase_id, task.handler_ref), []).append(record)
    for (phase_id, handler), partition in partitions.items():
        active, delegated = routes._calibration_delegation_groups(partition)
        by_record = {record.id: record for record in active}
        for group in delegated:
            first = group[0]
            if actor_ref is not _ALL_CALIBRATORS and first.recipient_employee_no != actor_ref:
                continue
            chain = [first]
            while (chain[-1].authorization_settings or {}).get("parent_authorization_id") is not None:
                chain.append(by_record[chain[-1].authorization_settings["parent_authorization_id"]])
            sources_in_chain = {record.authorization_settings.get("source_rule_id") for record in chain if (record.authorization_settings or {}).get("source_rule_id") is not None}
            if len(sources_in_chain) > 1:
                continue
            source = next(iter(sources_in_chain), None)
            values = list({record.task_id: by_id[record.task_id] for record in group}.values())
            if source is not None:
                values = [task for task in values if source in rule_ids(task, node)]
                group = [record for record in group if record.task_id in {task.id for task in values}]
            if not group:
                continue
            mode = (first.authorization_settings or {}).get("distribution_mode", "INHERIT")
            sources = [source] if source is not None else list(dict.fromkeys(identity for task in values for identity in rule_ids(task, node))) or None
            result.append({"scope_key": scope_key(project, node, phase_id, handler, source, group), "tasks": values, "authorizations": group, "source_rule_ids": sources, "source_rule_id": source, "mode": mode, "read_only": any(record.read_only for record in chain)})
    return result


def task_handler_allowed(task, actor_ref, records):
    active = [record for record in records if record.task_id == task.id and record.status == "ACTIVE"]
    transferred = any(record.authorization_type == "TRANSFER" for record in active)
    return (str(task.handler_ref) == actor_ref and not transferred) or any(record.recipient_employee_no == actor_ref for record in active)


async def project_scopes(db, project, node, actor_ref, context, *, tasks=None, records=None, allowed_targets=None, excluded=None):
    from app.performance import projects_router as routes
    if excluded is None:
        excluded = await excluded_employee_nos(db, context, project.cycle_ref)
    preloaded = tasks is not None
    if preloaded:
        tasks = [task for task in tasks if task.node_snapshot_id == node.id and task_handler_allowed(task, actor_ref, records or [])]
    else:
        tasks = list((await db.execute(select(PerformanceNodeTask).where(
            PerformanceNodeTask.project_id == project.id, PerformanceNodeTask.cycle_ref == project.cycle_ref,
            PerformanceNodeTask.node_snapshot_id == node.id, PerformanceNodeTask.task_kind == "calibration",
            PerformanceNodeTask.revoked_at.is_(None), task_handler_condition(actor_ref),
            PerformanceNodeTask.target_employee_no.not_in(excluded),
        ).order_by(PerformanceNodeTask.id).execution_options(populate_existing=True))).scalars().all())
        records = list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
            PerformanceNodeTaskAuthorization.task_id.in_([task.id for task in tasks]),
            PerformanceNodeTaskAuthorization.status == "ACTIVE",
        ).order_by(PerformanceNodeTaskAuthorization.id).execution_options(populate_existing=True))).scalars().all()) if tasks else []
        handlers = {}
        for record in records:
            handlers.setdefault(record.task_id, []).append(record)
        counts = Counter((task.phase_id, task.target_employee_no) for task in tasks)
    visible = []
    for task in tasks:
        if task.target_employee_no in excluded or (allowed_targets is not None and task.target_employee_no not in allowed_targets):
            continue
        if not calibration_task_scope(task, node):
            continue
        if not preloaded:
            if not node.node_id or not task.phase_id or actor_ref not in effective_handlers(task.handler_ref, handlers.get(task.id, ())):
                continue
            if counts[task.phase_id, task.target_employee_no] > 1:
                try:
                    await routes._self_summary_task(task.id, context, db, "evaluation")
                except HTTPException as error:
                    if error.status_code in {403, 404}:
                        continue
                    raise
        visible.append(task)
    visible_ids = {task.id for task in visible}
    records = [record for record in (records or []) if record.task_id in visible_ids and record.status == "ACTIVE"
               and record.project_id == project.id and record.cycle_ref == project.cycle_ref]
    return scope_groups(project, node, visible, records, actor_ref), records


async def resolve_scope(db, project_id, node_id, key, context, *, lock=False, phase_id=None):
    from app.performance import projects_router as routes
    trace_stage("lock" if lock else "scope")
    if lock:
        cycle_ref = await db.scalar(select(PerformanceProject.cycle_ref).where(PerformanceProject.id == project_id))
        if cycle_ref is not None:
            await db.scalar(select(routes.PerformanceCycle).where(routes.PerformanceCycle.cycle_ref == cycle_ref).with_for_update().execution_options(populate_existing=True))
    statement = select(PerformanceProject).where(PerformanceProject.id == project_id)
    if lock:
        statement = statement.with_for_update()
    project = await db.scalar(statement.execution_options(populate_existing=True))
    trace_stage("scope")
    if project is None or project.status != PROJECT_STATUS_STARTED:
        raise HTTPException(404, "PROJECT_NOT_FOUND")
    actor = await routes.resolve_trusted_performance_actor(db, context, cycle_ref=project.cycle_ref, require_employee_identity=True)
    nodes = select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id == project.id,
        PerformanceProjectNodeSnapshot.node_type == "calibration",
    ).execution_options(populate_existing=True)
    if node_id is not None:
        node = await db.scalar(nodes.where(PerformanceProjectNodeSnapshot.node_id == node_id))
        candidates = [node] if node is not None else []
    else:
        candidates = (await db.execute(nodes.order_by(PerformanceProjectNodeSnapshot.id))).scalars().all()
    if not candidates or actor.actor_type != "EMPLOYEE":
        raise HTTPException(404, "TASK_NOT_FOUND")
    try:
        await PerformanceObjectAuthorizationService(db).require_locked_snapshot(project.cycle_ref)
        allowed_targets = await routes._project_data_scope(context, project, db, "performance.frontend.data-view") if getattr(context, "management_role", None) else None
    except PerformanceObjectAuthorizationDenied:
        raise HTTPException(404, "TASK_NOT_FOUND") from None
    except HTTPException as error:
        if error.status_code not in {403, 404}:
            raise
        raise HTTPException(404, "TASK_NOT_FOUND") from None
    for node in candidates:
        groups, records = await project_scopes(db, project, node, str(actor.actor_ref), context, allowed_targets=allowed_targets)
        for group in groups:
            if group["scope_key"] == key and (phase_id is None or group["tasks"][0].phase_id == phase_id):
                return project, node, actor, group, records
    raise HTTPException(404, "TASK_NOT_FOUND")


def _group_entries(group):
    if group["authorizations"]:
        for record in group["authorizations"]:
            yield record.task_id, record.recipient_employee_no, bool((record.authorization_settings or {}).get("calibration_completed_at"))
    else:
        for task in group["tasks"]:
            yield task.id, task.handler_ref, rule_completed(task, group["source_rule_id"])


def group_completed(group):
    return all(done for _, _, done in _group_entries(group))


def management_progress(project, node, tasks, grants_by_task):
    tasks = [task for task in tasks if calibration_task_scope(task, node)]
    records = [record for task in tasks for record in grants_by_task.get(task.id, ())]
    completed = total = 0
    pending = {}
    for group in scope_groups(project, node, tasks, records, _ALL_CALIBRATORS):
        if group["read_only"]:
            continue
        total += 1
        finished = True
        for task_id, handler, done in _group_entries(group):
            if not done:
                pending.setdefault(task_id, set()).add(handler)
                finished = False
        completed += finished
    return completed, total, pending


async def analysis_scope(db, cycle_id, keys, context):
    from app.performance import projects_router as routes
    if not isinstance(keys, list) or not keys or any(not isinstance(key, str) or not key.strip() or len(key) > 128 for key in keys):
        raise HTTPException(422, "INVALID_CALIBRATION_SCOPE_KEYS")
    cycle = await routes._get_cycle(db, cycle_id)
    available = {item["scope_key"]: item for item in (await list_scopes(db, cycle_id, context))["tasks"]}
    if any(key not in available for key in keys):
        raise HTTPException(404, "TASK_NOT_FOUND")
    projects, scopes, task_contexts = {}, {}, {}
    for key in dict.fromkeys(keys):
        item = available[key]
        project, node, _actor, group, _records = await resolve_scope(db, item["project_id"], item["node_id"], key, context, phase_id=item["phase_id"])
        snapshot_id = await db.scalar(select(routes._latest_member_snapshot_statement(project.id)))
        members = set((await db.execute(select(routes.PerformanceProjectMember.employee_no).where(
            routes.PerformanceProjectMember.snapshot_id == snapshot_id,
        ))).scalars().all()) if snapshot_id is not None else set()
        projects[project.id] = project
        scopes.setdefault(project.id, set())
        for task in group["tasks"]:
            if task.member_snapshot_id != snapshot_id or task.target_employee_no not in members or task.revoked_at is not None:
                continue
            scopes[project.id].add(task.target_employee_no)
            start_at, due_at = routes._task_window(task, node, project)
            task_contexts.setdefault((project.id, task.target_employee_no), {
                "project_id": project.id, "task_id": task.id, "node_id": node.node_id,
                "phase_id": task.phase_id, "scope_key": key, "can_view_detail": True,
                "status": "completed" if routes._task_completed(task) else routes._review_task_status(
                    task,
                    start_at.isoformat() if start_at else None,
                    due_at.isoformat() if due_at else None,
                ),
                "due_at": due_at,
            })
    return (cycle, list(projects.values()), scopes), task_contexts


async def history_analysis_scope(db, cycle_id, context):
    rows = (await list_scopes(db, cycle_id, context))["tasks"]
    if not rows:
        raise HTTPException(403, "CALIBRATION_ANALYSIS_FORBIDDEN")
    authorized, _contexts = await analysis_scope(db, cycle_id, [row["scope_key"] for row in rows], context)
    return authorized


async def filtered_analysis_scope(db, authorized, context, filters, *, options=False, fields_only=False, field_key=None):
    from app.performance import projects_router as routes
    from app.performance.member_filters_service import parse_member_filters, filter_member_rows
    from app.performance.member_identity_service import inject_current_employment_filter_values
    parsed = parse_member_filters(filters)
    if parsed is None and not options:
        return authorized, [], {}
    keys = {condition["key"] for condition in parsed["conditions"]} if parsed else set()
    cycle, projects, scopes = authorized
    schema = await routes._management_member_schema(context, db, authorized=[(project, scopes[project.id]) for project in projects], readonly=True)
    items = []
    if not fields_only:
        permitted = [(project, scopes[project.id]) for project in projects]
        routes._enable_member_read_reuse(db)
        projection = {} if options else {"filter_keys": keys}
        items, _, _ = await routes._authorized_member_rows(permitted, None, None, None, context, db, schema, readonly=True, **projection)
        if options:
            await routes.hydrate_project_member_rows(db, items, context=context, verified_view=True)
    if any(key.startswith("history_rating:") for key in keys) or (
        options and (field_key is None or field_key.startswith("history_rating:"))
    ):
        from app.performance.member_filters_service import member_filter_values
        candidates = list((await db.execute(select(routes.PerformanceCycle).where(
            routes.PerformanceCycle.end_at < cycle.end_at,
        ).order_by(routes.PerformanceCycle.end_at.desc(), routes.PerformanceCycle.id.desc()))).scalars().all())
        for previous in candidates:
            try:
                _cycle, previous_projects, previous_scopes = await history_analysis_scope(db, previous.id, context)
            except HTTPException as error:
                if error.status_code in {403, 404}:
                    continue
                raise
            historical_schema = await routes._management_member_schema(context, db, authorized=[(project, previous_scopes[project.id]) for project in previous_projects], readonly=True)
            for field in historical_schema.get("_filter_fields", []):
                if field["key"].startswith("rating:"):
                    schema.setdefault("_filter_fields", []).append({**field, "key": f"history_rating:{previous.id}:{field['key'].removeprefix('rating:')}", "group": ["历史周期绩效结果", previous.name]})
            if fields_only:
                continue
            previous_authorized = [(project, previous_scopes[project.id]) for project in previous_projects]
            rating_keys = {field["key"] for field in historical_schema.get("_filter_fields", []) if field["key"].startswith("rating:")}
            historical, _, _ = await routes._authorized_member_rows(previous_authorized, None, None, None, context, db,
                historical_schema, readonly=True, filter_keys=rating_keys)
            by_employee, ambiguous = {}, set()
            for item in historical:
                if item.employee_no in by_employee:
                    ambiguous.add(item.employee_no)
                by_employee[item.employee_no] = {f"history_rating:{previous.id}:{key.removeprefix('rating:')}": value for key, value in member_filter_values(item).items() if key.startswith("rating:")}
            for item in items:
                if item.employee_no not in ambiguous:
                    item.filter_values.update(by_employee.get(item.employee_no, {}))
    if fields_only:
        return authorized, [], schema
    if (options and field_key == "hrbp") or "hrbp" in keys:
        await routes._inject_management_filter_values(db, items, schema, {"hrbp"}, cycle_ref=cycle.cycle_ref, management=False)
    if items and "is_manager" in keys:
        await routes._inject_is_manager_values(db, items)
    if "current_employment_status" in keys:
        await inject_current_employment_filter_values(db, items)
    items = filter_member_rows(items, parsed, schema)
    selected = {(item.project_id, item.employee_no) for item in items}
    return (cycle, projects, {project.id: {employee for employee in scopes[project.id] if (project.id, employee) in selected} for project in projects}), items, schema


async def _allowed_targets(db, project, context):
    from app.performance import projects_router as routes
    if getattr(context, "management_role", None):
        try:
            return await routes._project_data_scope(context, project, db, "performance.frontend.data-view")
        except HTTPException as error:
            if error.status_code != 403:
                raise
            return set()
    return None


async def workbench_completion(db, rows, projects, actors, context, now):
    from app.performance import projects_router as routes
    by_node, node_for_task = {}, {}
    for node, task in rows:
        if (node.node_type == "calibration" and task.task_kind == "calibration"
                and task.project_id == node.project_id and task.cycle_ref == projects[node.project_id].cycle_ref):
            by_node.setdefault(node.id, (node, []))[1].append(task)
            node_for_task[task.id] = node.id
    if not by_node:
        return {}
    grants = (await db.execute(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.task_id.in_(node_for_task.keys()),
        PerformanceNodeTaskAuthorization.status == "ACTIVE",
    ).order_by(PerformanceNodeTaskAuthorization.id))).scalars().all()
    by_node_grants = {}
    for grant in grants:
        node_id = node_for_task[grant.task_id]
        node, _ = by_node[node_id]
        if grant.project_id == node.project_id and grant.cycle_ref == projects[node.project_id].cycle_ref:
            by_node_grants.setdefault(node_id, []).append(grant)
    completed, allowed = {}, {}
    for node, tasks in by_node.values():
        project = projects[node.project_id]
        if project.id not in allowed:
            allowed[project.id] = await _allowed_targets(db, project, context)
        groups, _ = await project_scopes(db, project, node, actors[project.id], context,
            tasks=tasks, records=by_node_grants.get(node.id, []), allowed_targets=allowed[project.id])
        for group in groups:
            if group["read_only"] or not all(routes._task_is_available(t, node, project, now) for t in group["tasks"]):
                continue
            done = group_completed(group)
            for task in group["tasks"]:
                completed[task.id] = completed.get(task.id, True) and done
    return completed


async def list_scopes(db, cycle_id, context):
    from sqlalchemy import tuple_
    from app.performance import projects_router as routes
    cycle = await routes._get_cycle(db, cycle_id)
    projects = list((await db.execute(select(PerformanceProject).where(PerformanceProject.cycle_ref == cycle.cycle_ref, PerformanceProject.status == PROJECT_STATUS_STARTED).order_by(PerformanceProject.id))).scalars().all())
    if not projects:
        return {"tasks": [], "pending_member_count": 0}
    actor = await routes.resolve_trusted_performance_actor(db, context, cycle_ref=cycle.cycle_ref, require_employee_identity=True)
    excluded = await excluded_employee_nos(db, context, cycle.cycle_ref)
    project_ids = [project.id for project in projects]
    nodes = list((await db.execute(select(PerformanceProjectNodeSnapshot).where(
        PerformanceProjectNodeSnapshot.project_id.in_(project_ids), PerformanceProjectNodeSnapshot.node_type == "calibration",
    ).order_by(PerformanceProjectNodeSnapshot.project_id, PerformanceProjectNodeSnapshot.node_order, PerformanceProjectNodeSnapshot.id))).scalars().all())
    task_rows = (await db.execute(select(PerformanceNodeTask, PerformanceProjectMemberSnapshot.source_snapshot_id).outerjoin(
        PerformanceProjectMemberSnapshot, PerformanceProjectMemberSnapshot.id == PerformanceNodeTask.member_snapshot_id,
    ).where(
        PerformanceNodeTask.project_id.in_(project_ids), PerformanceNodeTask.cycle_ref == cycle.cycle_ref,
        PerformanceNodeTask.node_snapshot_id.in_([node.id for node in nodes]), PerformanceNodeTask.task_kind == "calibration",
        PerformanceNodeTask.revoked_at.is_(None), task_handler_condition(str(actor.actor_ref)),
        PerformanceNodeTask.target_employee_no.not_in(excluded),
    ).order_by(PerformanceNodeTask.id).execution_options(populate_existing=True))).all() if nodes else []
    records = list((await db.execute(select(PerformanceNodeTaskAuthorization).where(
        PerformanceNodeTaskAuthorization.project_id.in_(project_ids),
        PerformanceNodeTaskAuthorization.cycle_ref == cycle.cycle_ref,
        PerformanceNodeTaskAuthorization.task_id.in_([task.id for task, _ in task_rows]),
        PerformanceNodeTaskAuthorization.status == "ACTIVE",
    ).order_by(PerformanceNodeTaskAuthorization.id).execution_options(populate_existing=True))).scalars().all()) if task_rows else []
    nodes_by_project = {}
    tasks_by_project = {}
    records_by_project = {}
    source_by_member = {}
    for node in nodes:
        nodes_by_project.setdefault(node.project_id, []).append(node)
    for task, source_id in task_rows:
        tasks_by_project.setdefault(task.project_id, []).append(task)
        source_by_member[task.member_snapshot_id] = source_id
    for record in records:
        records_by_project.setdefault(record.project_id, []).append(record)

    name_requests, requested_pairs = [], set()
    result, pending_members = [], set()
    now = datetime.now(UTC)
    for project in projects:
        project_tasks = tasks_by_project.get(project.id, [])
        project_records = records_by_project.get(project.id, [])
        allowed_targets = await _allowed_targets(db, project, context)
        for node in nodes_by_project.get(project.id, []):
            groups, _records = await project_scopes(
                db, project, node, str(actor.actor_ref), context,
                tasks=project_tasks, records=project_records, allowed_targets=allowed_targets, excluded=excluded,
            )
            for group in groups:
                task = group["tasks"][0]
                phase = next((phase for phase in ((node.config or {}).get("calibration") or {}).get("phases", []) if phase.get("phase_id") == task.phase_id), {})
                rules = [visible_calibration_rule(rule, excluded) for rule in routes._calibration_source_rules(phase, group["tasks"]) if group["source_rule_id"] is None or rule["rule_id"] == group["source_rule_id"]]
                referenced_people = {item.target_employee_no for item in group["tasks"]}
                for rule in rules:
                    referenced_people.update(value for key in ("subject_groups", "scope_groups") for block in rule.get(key) or [] for condition in block.get("conditions") or [] if condition.get("field") in {"employee", "person"} for value in condition.get("values") or [])
                last_position = {source_by_member[item.member_snapshot_id]: index for index, item in enumerate(group["tasks"])}
                last_position.pop(None, None)
                requested_pairs.update((source, employee) for source in last_position for employee in referenced_people)
                names = []
                name_requests.append((names, last_position, referenced_people))
                start, end = routes._task_window(task, node, project)
                completed = group_completed(group)
                status = "completed" if completed else "overdue" if end is not None and end < now else "pending"
                if not completed:
                    pending_members.update((project.id, item.member_snapshot_id, item.target_employee_no) for item in group["tasks"])
                ambiguous = any((getattr(item, "calibration_rule_completions", None) or {}).get("history_ambiguous") or getattr(item, "calibration_completed_at", None) is not None and getattr(item, "calibration_rule_completions", None) is None for item in group["tasks"]) and not group["authorizations"]
                result.append({"scope_key": group["scope_key"], "project_id": project.id, "project_name": project.name, "node_id": node.node_id, "node_name": node.name, "phase_id": task.phase_id, "source_rule_id": group["source_rule_id"], "task_number": len(result) + 1, "scope_label": routes._calibration_scope_label(rules), "rule": rules[0] if len(rules) == 1 else None, "people_options": names, "scope_note": "以冻结校准任务范围为准，后续组织和汇报关系更新不改变已有范围。", "status": status, "start_at": start, "end_at": end, "member_count": len({(item.member_snapshot_id, item.target_employee_no) for item in group["tasks"]}), "can_complete": not group["read_only"] and (start is None or start <= now), "read_only": group["read_only"], "history_ambiguous": bool(ambiguous)})
    person = PerformanceAuthorizationSnapshotPerson
    people = {}
    pairs = list(requested_pairs)
    for start in range(0, len(pairs), 1000):
        rows = await db.execute(select(person.snapshot_id, person.employee_no, person.display_name, person.id).where(
            tuple_(person.snapshot_id, person.employee_no).in_(pairs[start:start + 1000]),
        ))
        people.update(((row.snapshot_id, row.employee_no), row) for row in rows)
    for names, last_position, referenced_people in name_requests:
        first_seen, latest = {}, {}
        for first, (source, last) in enumerate(last_position.items()):
            for employee in referenced_people:
                row = people.get((source, employee))
                if row is None:
                    continue
                first_seen.setdefault(employee, (first, row.id))
                if employee not in latest or last > latest[employee][0]:
                    latest[employee] = (last, row.display_name)
        names.extend({"employee_no": employee, "display_name": latest[employee][1]} for employee in sorted(first_seen, key=first_seen.__getitem__))
    return {"tasks": result, "pending_member_count": len(pending_members)}
