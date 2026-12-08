"""Resolve submitted performance results without database access or mutations."""
from copy import deepcopy
from datetime import UTC, datetime
from html import unescape
from itertools import zip_longest

from fastapi import HTTPException

from app.performance.self_summary_service import (
    build_self_summary_schema,
    project_self_summary_answers,
    rating_answer_slots,
    self_summary_value_empty,
)


def _get(value, key, default=None):
    return value.get(key, default) if isinstance(value, dict) else getattr(value, key, default)


def _conflict():
    raise HTTPException(409, "CALIBRATION_SOURCE_CONFLICT")


def _submitted(task):
    return (_get(task, "revoked_at") is None and _get(task, "status") == "completed"
            and _get(task, "submitted_at") is not None)


def _fields(schema):
    result = {}
    for section in schema:
        for field in section.get("fields") or []:
            if field["id"] in result:
                _conflict()
            result[field["id"]] = (section, field)
    return result


def _compatible(schema, source_schema):
    source = _fields(source_schema)
    for key, (section, field) in _fields(schema).items():
        if key not in source:
            _conflict()
        other_section, other = source[key]
        if (section["id"] != other_section["id"]
                or bool(section.get("allow_multiple")) != bool(other_section.get("allow_multiple"))
                or any(field.get(name) != other.get(name) for name in ("type", "allow_unknown"))
                or {str(option["id"]) for option in field.get("options") or []}
                != {str(option["id"]) for option in other.get("options") or []}):
            _conflict()


def _project(schema, answers, *, writable=False):
    answers = answers or {}
    projected = project_self_summary_answers(schema, answers, include_readonly=not writable, historical_ratings=True)
    for key, (_, field) in _fields(schema).items():
        if key not in answers or writable and field.get("readonly"):
            continue
        if answers[key] in (None, ""):
            projected[key] = answers[key]
        elif field.get("type") == "rating" and key not in projected:
            projected[key] = None
    return deepcopy(projected)


def _unresolved_ratings(schema, raw, keys):
    for key, (section, field) in _fields(schema).items():
        if field.get("type") == "rating" and key in keys and any(
            slot is None for slot in rating_answer_slots(raw[key], {**field, "allow_multiple": section.get("allow_multiple")})
        ):
            yield key


def _consensus(values):
    if not values:
        return {}
    if any(value != values[0] for value in values[1:]):
        _conflict()
    return deepcopy(values[0])


def _merge_partial(values):
    merged = {}
    for value in values:
        for key, candidate in value.items():
            if key in merged and merged[key] != candidate:
                _conflict()
            merged[key] = deepcopy(candidate)
    return merged


def _contents_answers(result, full_schema, *, allowed_schema=None):
    values = []
    for content in (result or {}).get("contents") or []:
        schema = content.get("form_schema") or []
        if allowed_schema is not None:
            allowed = _fields(allowed_schema)
            schema = [{**section, "fields": [field for field in section.get("fields") or []
                       if field["id"] in allowed and not allowed[field["id"]][1].get("readonly")]}
                      for section in schema]
        _compatible(schema, full_schema)
        values.append(_project(schema, content.get("answers")))
    return _consensus(values)


def _unique_tasks(tasks):
    result = []
    seen = set()
    for task in tasks:
        key = _get(task, "id")
        if key not in seen:
            seen.add(key)
            result.append(task)
    return result


def _final_result_nodes(nodes):
    return [node for node in nodes if ((_get(node, "config") or {}).get("template") or {}).get("include_final_result")]


def _final_result_schema(final):
    template = deepcopy((_get(final, "config") or {}).get("template") or {})
    for content in template.get("content") or []:
        for item in content.get("items") or []:
            (item.get("settings") or {}).pop("mode", None)
    return build_self_summary_schema(template)


def legacy_rating_baseline(nodes, tasks, source_id, submitted_at, *, exclude=()):
    at = _calibration_time(submitted_at)
    if at is None:
        return None
    prior = [task for task in tasks if str(_get(task, "id")) not in exclude and _submitted(task)
             and (when := _calibration_time(_get(task, "submitted_at"))) is not None and when < at]
    if source_id is not None and not any(str(_get(task, "id")) == str(source_id) for task in prior):
        return None
    try:
        baseline = resolve_effective_result(nodes, prior)
    except HTTPException as exc:
        if exc.detail != "CALIBRATION_SOURCE_CONFLICT":
            raise
        return None
    return baseline if source_id is None or str(_get(baseline["source_task"], "id")) == str(source_id) else None


def _inherited_rating_evidence(nodes, tasks, source, final, answers):
    source_node = next((node for node in nodes if _get(node, "id") == _get(source, "node_snapshot_id")), None)
    if _get(source_node, "node_type") != "calibration":
        return [], set()
    fields = _fields(build_self_summary_schema((_get(source_node, "config") or {}).get("template") or {}))
    inherited = {key for key, (_, field) in _fields(_final_result_schema(final)).items()
                 if field.get("type") == "rating" and key in answers
                 and (key not in fields or fields[key][1].get("readonly"))}
    legacy = legacy_rating_baseline(nodes, tasks, None, _get(source, "submitted_at")) if inherited else None
    if legacy is None:
        return [], set()
    unresolved = inherited.intersection(legacy.get("unresolved_rating_fields", ()))
    return sorted(key for key in inherited - unresolved if key in legacy["answers"] and legacy["answers"][key] == answers[key]), unresolved


def resolve_effective_result(nodes, tasks, appeal=None, *, before_calibration=None, shared_state=None, unresolved_ratings=None) -> dict:
    nodes = sorted(nodes, key=lambda node: _get(node, "node_order", 0))
    tasks = [task for task in tasks if _get(task, "revoked_at") is None]
    finals = _final_result_nodes(nodes)
    if len(finals) != 1:
        _conflict()
    final = finals[0]
    full_schema = _final_result_schema(final)
    final_fields = _fields(full_schema)
    closed = (before_calibration is None and appeal is not None and _get(appeal, "closed_at") is not None
              and _get(appeal, "withdrawn_at") is None)
    snapshot = (_get(appeal, "result_snapshot") or {}) if closed else {}
    if shared_state is not None and not closed:
        state = shared_state
        if before_calibration is not None:
            key = f"{before_calibration[0]}:{before_calibration[1]}"
            state = (state.get("checkpoints") or {}).get(key)
        if state is not None and (state.get("revision") != 0 or before_calibration is not None and shared_state.get("revision")):
            source = next((task for task in tasks if _get(task, "id") == state.get("source_task_id") and _submitted(task)), None)
            answers = deepcopy(state.get("answers") or {})
            result = {"answers": answers, "calibrated": bool(state.get("calibrated")),
                      "source_task": source, "source_kind": state.get("source_kind"),
                      "source_tasks": [source] if source else [], "shared_state": deepcopy(state)}
            inherited, uncertain = _inherited_rating_evidence(nodes, tasks, source, final, answers) if source is not None else ([], set())
            uncertain.update(state.get("unresolved_rating_fields", ()))
            if uncertain:
                result["unresolved_rating_fields"] = sorted(uncertain)
            if inherited:
                result["inherited_rating_fields"] = inherited
            return result
    if unresolved_ratings is None:
        unresolved_ratings = set()
    frozen = snapshot.get("full_result_answers")
    has_frozen = isinstance(frozen, dict)
    sources = [task for task in tasks if _get(task, "node_snapshot_id") == _get(final, "id")
               and _get(task, "task_kind") == _get(final, "node_type") and _submitted(task)]
    answers = ({key: deepcopy(value) for key, value in frozen.items() if key in final_fields} if has_frozen else
               _consensus([{key: deepcopy(value) for key, value in (_get(task, "answers") or {}).items()
                            if key in final_fields} for task in sources]))
    source_task = sources[0] if sources else None
    source_kind = "evaluation" if sources else None
    source_tasks = list(sources)
    calibrated = False
    cutoff_found = before_calibration is None
    for node in nodes:
        if _get(node, "node_type") != "calibration":
            continue
        config = _get(node, "config") or {}
        schema = build_self_summary_schema(config.get("template") or {})
        phases = (config.get("calibration") or {}).get("phases") or []
        for phase in phases:
            if before_calibration == (_get(node, "id"), phase.get("phase_id")):
                cutoff_found = True
                break
            submitted = [task for task in tasks if _get(task, "node_snapshot_id") == _get(node, "id")
                         and _get(task, "task_kind") == "calibration"
                         and _get(task, "phase_id") == phase.get("phase_id") and _submitted(task)]
            if not submitted:
                continue
            _compatible(schema, full_schema)
            if not has_frozen:
                readonly = {key for key, (_, field) in _fields(schema).items() if field.get("readonly") and key not in answers}
                baseline = _merge_partial([{key: value for key, value in _project(schema, _get(task, "answers")).items() if key in readonly} for task in submitted])
                answers.update(baseline)
                patch = _merge_partial([_project(schema, _get(task, "answers"), writable=True) for task in submitted])
                answers.update(patch)
                applied = baseline.keys() | patch.keys()
                unresolved_ratings.difference_update(applied)
                for task in submitted:
                    raw = _get(task, "answers") or {}
                    unresolved_ratings.update(_unresolved_ratings(schema, raw, raw.keys() & applied))
            calibrated = True
            source_task, source_kind = submitted[0], "calibration"
            source_tasks.extend(submitted)
        if before_calibration is not None and cutoff_found:
            break
    if not cutoff_found:
        _conflict()
    if closed:
        decision_schema = snapshot.get("form_schema") or []
        _compatible(decision_schema, full_schema)
        if has_frozen:
            frozen_ids = {str(value) for value in snapshot.get("full_result_source_task_ids") or []}
            source_tasks = [task for task in tasks if str(_get(task, "id")) in frozen_ids and _submitted(task)]
        else:
            answers.update(_contents_answers(snapshot.get("source_result"), full_schema))
        decisions = [task for task in tasks if _get(task, "task_kind") == "result_reconsideration"
                     and _get(task, "node_snapshot_id") == _get(appeal, "node_snapshot_id") and _submitted(task)]
        choices = {_get(task, "answers", {}).get("keep_result") for task in decisions}
        if len(choices) > 1:
            _conflict()
        if choices != {"keep"}:
            effective = _get(appeal, "effective_result")
            patches = [_project(decision_schema, _get(task, "answers"), writable=True) for task in decisions]
            patch = _consensus(patches)
            if effective is not None:
                effective_patch = _contents_answers(effective, full_schema, allowed_schema=decision_schema)
                if any(key in effective_patch and value != effective_patch[key] for key, value in patch.items()):
                    _conflict()
                patch = {**effective_patch, **patch}
            answers.update(patch)
            unresolved_ratings.difference_update(patch)
            for task in decisions:
                raw = _get(task, "answers") or {}
                unresolved_ratings.update(_unresolved_ratings(decision_schema, raw, raw.keys() & patch.keys()))
        source_tasks.extend(decisions)
        source_task = decisions[0] if decisions else (source_tasks[-1] if source_tasks else None)
        source_kind = "result_reconsideration"
    result = {"answers": deepcopy(answers), "calibrated": calibrated, "source_task": source_task,
              "source_kind": source_kind, "source_tasks": _unique_tasks(source_tasks)}
    if unresolved_ratings:
        result["unresolved_rating_fields"] = sorted(unresolved_ratings)
    return result


def _calibration_time(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)) if isinstance(value, datetime) else None


def shared_rating_endpoints(nodes, tasks, events, fields_by_node):
    task_ids = {str(_get(task, "id")): task for task in tasks if _submitted(task)}
    task_fields = {ref: fields_by_node.get(_get(task, "node_snapshot_id"), {}) for ref, task in task_ids.items()}
    timeline = []
    for event, task in events:
        state = (_get(event, "after_state") or {}).get("shared_result_state")
        if isinstance(state, dict):
            at = _calibration_time(state.get("submitted_at") or _get(event, "event_at"))
            timeline.append((at, _get(event, "id") or 0, event, str(_get(task, "id")), state))
    timeline.sort(key=lambda item: (item[0] or datetime.min.replace(tzinfo=UTC), item[1]))
    shared_tasks = {item[3] for item in timeline}
    revisions, endpoints = {}, {}

    def exact_only(fields):
        return {key: {**field, "snapshot_options": []} for key, field in fields.items() if field is not None}

    for at, _event_id, event, task_id, state in timeline:
        fields = task_fields.get(task_id, {})
        before = _get(event, "before_state") or {}
        before_ref, after_ref = before.get("source_task_id"), state.get("source_task_id")
        previous = revisions.get((before.get("revision"), str(before_ref)))
        old, new = before.get("answers"), state.get("answers")
        source_fields = task_fields.get(str(before_ref), {}) if before_ref is not None else fields
        if previous is not None:
            before_fields = {key: field for key, field in previous[1].items()
                             if isinstance(old, dict) and isinstance(previous[0], dict)
                             and key in old and key in previous[0] and old[key] == previous[0][key]}
            before_fields = {**exact_only(source_fields), **before_fields}
        elif before.get("revision") or before_ref is None:
            before_fields = exact_only(source_fields)
        else:
            before_fields = dict(source_fields)
        after_fields = dict(fields if str(after_ref) == task_id else exact_only(fields) if after_ref is None else {})
        if before.get("revision") == 0 and before_ref is not None and "unresolved_rating_fields" not in before:
            baseline = legacy_rating_baseline(nodes, tasks, before_ref, at, exclude=shared_tasks)
            if baseline is not None:
                before_fields.update(dict.fromkeys(baseline.get("unresolved_rating_fields", ())))
        before_fields.update(dict.fromkeys(before.get("unresolved_rating_fields") or ()))
        if isinstance(old, dict) and isinstance(new, dict) and str(after_ref) == task_id:
            for key, field in before_fields.items():
                if key in new and key in old and old[key] == new[key] and (
                    previous is not None or key not in fields or fields[key].get("readonly") or field is None
                ):
                    after_fields[key] = field
        after_fields.update(dict.fromkeys(state.get("unresolved_rating_fields") or ()))
        endpoints[id(event)] = before_fields, after_fields
        if state.get("revision") is not None and str(after_ref) == task_id:
            revisions[(state["revision"], str(after_ref))] = new, after_fields
    return endpoints


def final_rating_modified_at(nodes, tasks, effective, audit_events, rating_signature, *, shared_state=None, appeal=None,
                             rating_fields_by_node=None, rating_fields=()):
    """Latest provable formal rating change; keep decisions and non-rating edits do not advance it."""
    final = next(node for node in nodes if ((_get(node, "config") or {}).get("template") or {}).get("include_final_result"))
    phases = [(_get(node, "id"), phase.get("phase_id")) for node in sorted(nodes, key=lambda node: _get(node, "node_order", 0))
              if _get(node, "node_type") == "calibration"
              for phase in (((_get(node, "config") or {}).get("calibration") or {}).get("phases") or [])]
    frozen = _calibration_time(_get(appeal, "submitted_at")) if _get(appeal, "closed_at") else None
    changed = []
    unknown = []

    def record(at, before, after):
        if at is None or not isinstance(before, dict) or not isinstance(after, dict):
            unknown.append(at)
            return
        previous, current = rating_signature(before), rating_signature(after)
        if previous is None or current is None:
            unknown.append(at)
        elif previous != current:
            changed.append(at)

    submissions = {}
    decisions = []
    for event in audit_events:
        if _get(event, "subject_type") == "PERFORMANCE_RECONSIDERATION":
            decisions.append(event)
        else:
            submissions.setdefault(str(_get(event, "subject_ref")), []).append(event)
    endpoints = shared_rating_endpoints(nodes, tasks, (
        (event, task) for task in tasks for event in submissions.get(str(_get(task, "id")), ())
    ), rating_fields_by_node) if rating_fields_by_node is not None else {}

    def record_shared(event, at, before, after):
        evidence = endpoints.get(id(event))
        if evidence is None or not isinstance(before, dict) or not isinstance(after, dict):
            record(at, before, after)
            return isinstance(before, dict) and isinstance(after, dict) and rating_signature(before) == rating_signature(after)
        has_unknown = False
        for key in rating_fields:
            prior = rating_answer_slots(before.get(key), evidence[0].get(key))
            current = rating_answer_slots(after.get(key), evidence[1].get(key))
            for left, right in zip_longest(prior, current, fillvalue=(None, None)):
                if left is None or right is None:
                    has_unknown = True
                elif left[0] != right[0]:
                    if at is None:
                        unknown.append(at)
                    else:
                        changed.append(at)
                    return False
        if has_unknown:
            unknown.append(at)
        return not has_unknown

    legacy = {}
    shared_revisions = set()
    shared_noops = []
    shared_times = set()
    for task in tasks:
        if not _submitted(task):
            continue
        key = (_get(task, "node_snapshot_id"), _get(task, "phase_id"))
        is_final = key[0] == _get(final, "id") and _get(task, "task_kind") == _get(final, "node_type")
        is_calibration = key in phases and _get(task, "task_kind") == "calibration"
        if not (is_final or is_calibration):
            continue
        at = _calibration_time(_get(task, "submitted_at"))
        events = submissions.get(str(_get(task, "id")), ())
        formal = [event for event in events if isinstance((_get(event, "after_state") or {}).get("shared_result_state"), dict)]
        if not formal:
            legacy.setdefault(None if is_final else key, []).append((task, at, len(events)))
            continue
        task_times = set()
        for event in formal:
            state = _get(event, "after_state")["shared_result_state"]
            submitted_at = _calibration_time(state.get("submitted_at"))
            if submitted_at is not None and frozen is not None and submitted_at > frozen:
                continue
            task_times.add(submitted_at)
            before = _get(event, "before_state") or {}
            after = state.get("answers")
            unchanged = record_shared(event, submitted_at, before.get("answers"), after)
            shared_revisions.add(state.get("revision"))
            if before.get("revision") and unchanged:
                shared_noops.append((before["revision"], submitted_at))
        shared_times.update(task_times)
        if at not in task_times and (frozen is None or at is None or at <= frozen):
            unknown.append(at)
    unknown.extend(at for revision, at in shared_noops if revision not in shared_revisions)
    first_shared = min((at for at in shared_times if at is not None), default=None)
    shared_at = _calibration_time(_get(shared_state, "submitted_at"))
    if shared_at is not None and (frozen is None or shared_at <= frozen) and shared_at not in shared_times:
        unknown.append(shared_at)

    # A single legacy submission per phase can be compared using the same effective-result resolver.
    prefix = []
    baseline = {}
    baseline_unresolved = set()
    previous_at = None
    incomplete = False
    for phase in (None, *phases):
        candidates = legacy.get(phase, ())
        if not candidates:
            continue
        task, at, event_count = candidates[0]
        if (incomplete or len(candidates) != 1 or event_count > 1 or at is None
                or previous_at is not None and at <= previous_at or first_shared is not None and at >= first_shared
                or frozen is not None and at > frozen):
            unknown.extend(min(time, frozen) if time is not None and frozen is not None else time for _, time, _ in candidates)
            incomplete = True
            continue
        prefix.append(task)
        unresolved = set()
        try:
            after = resolve_effective_result(nodes, prefix, unresolved_ratings=unresolved)["answers"]
        except HTTPException as exc:
            if exc.detail != "CALIBRATION_SOURCE_CONFLICT":
                raise
            unknown.append(at)
            incomplete = True
            continue
        if baseline_unresolved or unresolved:
            unknown.append(at)
        else:
            record(at, baseline, after)
        baseline, baseline_unresolved, previous_at = after, unresolved, at
    if not shared_times and not frozen and rating_signature(baseline) != rating_signature(effective["answers"]):
        unknown.append(None)

    if _get(appeal, "closed_at"):
        closed_at = _calibration_time(_get(appeal, "closed_at"))
        audited_times = set()
        for event in decisions:
            after = _get(event, "after_state") or {}
            at = _calibration_time(after.get("submitted_at"))
            audited_times.add(at)
            if after.get("decision") != "keep":
                record(at, _get(_get(event, "before_state"), "answers"), after.get("answers"))
        source = effective.get("source_task")
        if closed_at not in audited_times and _get(_get(source, "answers"), "keep_result") != "keep":
            unknown.append(closed_at)
    last = max(changed, default=None)
    if last is None or any(at is None or at >= last for at in unknown):
        return None
    return last.astimezone(UTC).isoformat()


def _calibration_answer_blank(value, field):
    if isinstance(value, str):
        return self_summary_value_empty(field, value) if field.get("type") == "rich_text" else not value.strip()
    if isinstance(value, list):
        return all(_calibration_answer_blank(item, field) for item in value)
    if isinstance(value, dict):
        return not value or (value.get("tags") == [] and value.keys() <= {"tags", "note", "notes"})
    return value is None


def _calibration_untyped_content(value):
    if isinstance(value, list):
        parts = [_calibration_untyped_content(item) for item in value]
        return [part for part, _ in parts], any(unknown for _, unknown in parts)
    if isinstance(value, str) and self_summary_value_empty({}, unescape(value)):
        return None, bool(value.strip())
    return value, False


def _calibration_without_blank_slots(value):
    if not isinstance(value, list):
        return value
    parts = (_calibration_without_blank_slots(item) for item in value)
    return [part for part in parts if not _calibration_answer_blank(part, {})]


def calibration_result_changed(nodes, tasks, audit_events=()) -> str | None:
    nodes = list(nodes)
    tasks = list(tasks)
    formal = {str(_get(task, "id")): task for task in tasks
              if _get(task, "task_kind") == "calibration" and _submitted(task) and _get(task, "id") is not None}
    if not formal:
        return None
    events = [event for event in audit_events if _get(event, "event_type") == "CALIBRATION_ADJUSTED"
              and _get(event, "subject_type", "PERFORMANCE_NODE_TASK") == "PERFORMANCE_NODE_TASK"
              and str(_get(event, "subject_ref")) in formal]
    if all(_get(event, "id") is not None for event in events):
        events.sort(key=lambda event: _get(event, "id"))
    elif all(_calibration_time(_get(event, "event_at")) is not None for event in events):
        events.sort(key=lambda event: _calibration_time(_get(event, "event_at")))

    before = after = None
    exact_before = False
    shared = any(isinstance(state := _get(event, "after_state"), dict) and "shared_result_state" in state
                 for event in events)
    if shared:
        first, last = events[0], events[-1]
        first_state = _get(_get(first, "after_state"), "shared_result_state")
        last_state = _get(_get(last, "after_state"), "shared_result_state")
        if not isinstance(last_state, dict):
            return None
        exact_before = isinstance(first_state, dict)
        before = _get(_get(first, "before_state"), "answers") if exact_before else None
        after = last_state.get("answers")
        audited_ids = {str(_get(event, "subject_ref")) for event in events}
        unaudited = [task for key, task in formal.items() if key not in audited_ids]
        if unaudited:
            first_at = _calibration_time(_get(first_state, "submitted_at")) or _calibration_time(_get(first, "event_at"))
            last_at = _calibration_time(last_state.get("submitted_at")) or _calibration_time(_get(last, "event_at"))
            times = [_calibration_time(_get(task, "submitted_at")) for task in unaudited]
            if last_at is None or any(at is None or at >= last_at for at in times):
                return None
            if exact_before:
                if first_at is None or first_at in times:
                    return None
                exact_before = not any(at < first_at for at in times)
        if not exact_before and not isinstance(first_state, dict):
            first_after = _get(first, "after_state")
            if not isinstance(_get(first_after, "answers"), dict) or "shared_result_state" in first_after:
                return None

    if not exact_before:
        nodes = sorted(nodes, key=lambda node: _get(node, "node_order", 0))
        phases = [(_get(node, "id"), phase.get("phase_id")) for node in nodes
                  if _get(node, "node_type") == "calibration"
                  for phase in (((_get(node, "config") or {}).get("calibration") or {}).get("phases") or [])]
        formal_phases = {(_get(task, "node_snapshot_id"), _get(task, "phase_id")) for task in formal.values()}
        cutoff = next((phase for phase in phases if phase in formal_phases), None)
        if cutoff is None or not formal_phases.issubset(phases):
            return None
        submitted_times = [_calibration_time(_get(task, "submitted_at")) for task in formal.values()]
        submitted_times.extend(_calibration_time(_get(event, "event_at")) for event in events)
        first_at = min((at for at in submitted_times if at is not None), default=None)
        if first_at is None:
            return None
        legacy_tasks = [task for task in tasks if _get(task, "task_kind") != "evaluation"
                        or ((at := _calibration_time(_get(task, "submitted_at"))) is not None and at <= first_at)]
        try:
            before = resolve_effective_result(nodes, legacy_tasks, before_calibration=cutoff)["answers"]
            if not shared:
                after = resolve_effective_result(nodes, legacy_tasks)["answers"]
        except HTTPException as error:
            if error.detail != "CALIBRATION_SOURCE_CONFLICT":
                raise
            return None

    if not isinstance(before, dict) or (not before and not exact_before) or not isinstance(after, dict) or not after:
        return None
    finals = _final_result_nodes(nodes)
    schema = _final_result_schema(finals[0]) if len(finals) == 1 else []
    fields = {field["id"]: field for section in schema for field in section.get("fields") or []}
    uncertain = False
    before_content, after_content = {}, {}
    for key in before.keys() | after.keys():
        field = fields.get(key)
        left, right = before.get(key), after.get(key)
        if field is None and left != right:
            left, uncertain_left = _calibration_untyped_content(left)
            right, uncertain_right = _calibration_untyped_content(right)
            if uncertain_left or uncertain_right:
                uncertain = True
                left = _calibration_without_blank_slots(left)
                right = _calibration_without_blank_slots(right)
        if not _calibration_answer_blank(left, field or {}):
            before_content[key] = left
        if not _calibration_answer_blank(right, field or {}):
            after_content[key] = right
    if not before_content:
        if not exact_before or not after_content:
            return None
        last_at = _calibration_time(last_state.get("submitted_at"))
        task_times = {key: _calibration_time(_get(task, "submitted_at")) for key, task in formal.items()}
        if (last_at is None or task_times[str(_get(last, "subject_ref"))] != last_at
                or any(at is None or at > last_at for at in task_times.values())):
            return None
    return "yes" if before_content != after_content else None if uncertain else "no"
