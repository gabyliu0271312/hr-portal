from collections import defaultdict
from datetime import UTC
from html.parser import HTMLParser
from itertools import zip_longest
import re
from zoneinfo import ZoneInfo

from sqlalchemy import select, tuple_

from app.performance.assessment_roles import MANAGER_ROLE_CODES, ROLE_REVIEWEE, node_role_code
from app.performance.models import (
    PerformanceAuditEvent, PerformanceAuthorizationSnapshotPerson, PerformanceNodeTask,
    PerformanceProjectMember, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot,
    PerformanceResultReconsideration,
)
from app.performance.self_summary_service import hydrate_self_summary_template, project_reference_content, rating_answer_is_unknown, resolve_rating_option

_ID_HEADERS = ('工号', '邮箱', '飞书用户 ID', 'User ID')
_STAGES = ('manager', 'calibration', 'appeal')
_STAGE_LABELS = dict(zip(_STAGES, ('上级评估', '绩效校准', '结果复议处理')))
_STATUS = {'completed': '已完成', 'not_started': '未开始', 'overdue': '已逾期', 'pending': '待完成'}
_QUESTIONS = ('价值贡献', '做得好的', '待改进的', '投入度', '投入度评语', '价值观', '价值观评语')
_ALIASES = {'做得好': '做得好的', '待改进': '待改进的', '需改进的': '待改进的',
            '工作总结': '重点工作', '重点工作总结': '重点工作', '绩效结果反馈': '最终反馈'}
_LOCAL_ZONE = ZoneInfo('Asia/Shanghai')


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in {'p', 'div', 'li', 'blockquote'}:
            self.parts.append('\n')

    def handle_data(self, data):
        self.parts.append(data)


def _text(value, field):
    if isinstance(value, list) and (field['type'] != 'rating' or field.get('allow_multiple')):
        return '\n'.join(text for item in value if (text := _text(item, field)) is not None) or None
    if field['type'] == 'rating':
        option = _rating_text(value, field)
        return option[1] if option is not None else None
    if field['type'] != 'rich_text' or not isinstance(value, (str, int, float, bool)) or value == '':
        return None
    value = str(value)
    if not re.search(r'<[a-zA-Z/]|&(?:#\d+|\w+);', value):
        return value
    parser = _PlainText()
    parser.feed(value)
    parser.close()
    return ''.join(parser.parts).strip() or None


def _question_fields(schema, snapshot_options):
    result = defaultdict(list)
    for section in schema:
        group = (section.get('name') or '').strip()
        for field in section.get('fields') or ():
            label = (field.get('label') or '').strip().rstrip('：:')
            label = _ALIASES.get(label, label)
            if label in {'评分', '评级', '等级'} and group in {'价值贡献', '投入度', '价值观'}:
                label = group
            if label in {'评语', '评价', '说明'} and group in {'投入度', '价值观'}:
                label = group + '评语'
            if label in (*_QUESTIONS, '重点工作', '最终反馈'):
                if field['type'] == 'rating':
                    field = {**field, 'allow_multiple': section.get('allow_multiple'), 'snapshot_options': snapshot_options.get(field['id'], [])}
                result[label].append(field)
    return result


def _rating_fields(schema):
    return {field['id']: {**field, 'allow_multiple': section.get('allow_multiple')}
            for section in schema for field in section.get('fields') or () if field.get('type') == 'rating'}


def _question_values(fields, answers, labels=_QUESTIONS):
    result = []
    for label in labels:
        values = {text for field in fields.get(label, ())
                  if (text := _text(answers.get(field['id']), field)) is not None}
        result.append(next(iter(values)) if len(values) == 1 else None)
    return result


def _time(value):
    if value is None:
        return None
    return (value if value.tzinfo is not None else value.replace(tzinfo=UTC)).astimezone(_LOCAL_ZONE).strftime('%Y-%m-%d %H:%M:%S')


def _submitted(task):
    return task.status == 'completed' and task.submitted_at is not None


def _latest(tasks):
    return max(tasks, key=lambda item: (item.submitted_at.isoformat(), item.id), default=None)


def _role(node):
    return node_role_code((node.config or {}).get('template') or {})


def _stage(node):
    if node.node_type == 'work_summary':
        return 'summary'
    if node.node_type == 'result_communication':
        return 'communication'
    if node.node_type == 'evaluation':
        if _role(node) == ROLE_REVIEWEE:
            return 'self'
        if _role(node) in MANAGER_ROLE_CODES:
            return 'manager'
    return None


def _batches(values):
    values = list(values)
    for start in range(0, len(values), 500):
        yield values[start:start + 500]


async def _select_batches(db, statement, column, values):
    result = []
    for batch in _batches(values):
        result.extend((await db.execute(statement.where(column.in_(batch)))).scalars().all())
    return result


def _actor(event):
    switch = (event.after_state or {}).get('identity_switch') or {}
    if switch.get('business_actor_type', event.actor_type) == 'EMPLOYEE':
        return str(switch.get('business_actor_ref') or event.actor_ref)
    return None


def _task_event(event, task, node):
    after = event.after_state or {}
    return (event.cycle_ref == task.cycle_ref and event.employee_no == task.target_employee_no
            and after.get('project_id') == task.project_id and after.get('node_id') == node.node_id
            and event.event_type == ('CALIBRATION_ADJUSTED' if task.task_kind == 'calibration'
                                     else 'PERFORMANCE_TASK_SUBMITTED'))


def _event_answers(event):
    before, after = event.before_state or {}, event.after_state or {}
    shared = after.get('shared_result_state')
    return before.get('answers'), shared.get('answers') if isinstance(shared, dict) else after.get('answers')


def _employee_identifiers(item):
    # The management projection identifies the employee by number. Portal user IDs are not Feishu IDs;
    # contact values have no approved source in this projection.
    return [item.employee_no, None, None, None]


def _base_row(item, member, project, person):
    visible = set(item.visible_profile_fields)
    columns = item.column_values
    employee_no, email, feishu_id, _ = _employee_identifiers(item)
    return [item.display_name, employee_no, email, feishu_id, columns.get('department'),
            columns.get('employee_type'), columns.get('job_sequence'), None, columns.get('position_level'),
            columns.get('hire_date'), person.live_employment_status if person and 'employment_status' in visible else None,
            person.departure_date if person and 'employment_status' in visible else None,
            columns.get('direct_supervisor'), None,
            member.direct_supervisor_employee_no if 'direct_supervisor' in visible else None, None,
            columns.get('hrbp'), project.name, None]


def _member_list(items, schema, keys, members, people):
    columns = {col['key']: col['label'] for col in schema['columns']}
    columns.update(department='所属部门')
    chosen = list(dict.fromkeys(key for key in (keys if keys is not None else schema['default_column_keys'])
                               if key in columns and key != 'name'))
    if 'current_employment_status' not in chosen:
        chosen.append('current_employment_status')
    headers = ['姓名', *_ID_HEADERS, *(columns.get(key, '当前雇佣状态') if key != 'current_employment_status'
                                     else '当前雇佣状态' for key in chosen)]
    rows = []
    for item in items:
        member, source = members[item.root_review_id]
        person = people.get((source, member.employee_no))
        row = [item.display_name, *_employee_identifiers(item)]
        for key in chosen:
            value = item.column_values.get(key)
            if key == 'current_employment_status':
                value = person.live_employment_status if person and 'employment_status' in item.visible_profile_fields else None
            if isinstance(value, dict):
                value = value.get('label') or _STATUS.get(value.get('status'))
            if key.startswith('stage:') and isinstance(value, str):
                value = _STATUS.get(value, value)
            row.append(value if value is not None else '0/0' if key == 'completion' else None)
        rows.append(row)
    return {'headers': headers, 'rows': rows}


async def _export_inputs(db, projects, items, kind):
    member_model, snapshot = PerformanceProjectMember, PerformanceProjectMemberSnapshot
    members = {}
    for batch in _batches({item.root_review_id for item in items}):
        records = (await db.execute(select(member_model, snapshot.source_snapshot_id, snapshot.project_id)
            .join(snapshot, snapshot.id == member_model.snapshot_id)
            .where(member_model.id.in_(batch), snapshot.project_id.in_(projects)))).all()
        members.update({m.id: (m, source, project_id) for m, source, project_id in records})
    verified = {}
    for item in items:
        record = members.get(item.root_review_id)
        if record and record[2] == item.project_id and record[0].employee_no == item.employee_no:
            verified[item.root_review_id] = record[:2]
    items = [item for item in items if item.root_review_id in verified]
    person_keys = {(source, member.employee_no) for member, source in verified.values()}
    nodes, tasks, appeals, events = defaultdict(list), defaultdict(list), {}, defaultdict(list)
    if kind != 'members' and items:
        for node in await _select_batches(db, select(PerformanceProjectNodeSnapshot).order_by(
                PerformanceProjectNodeSnapshot.node_order), PerformanceProjectNodeSnapshot.project_id, {i.project_id for i in items}):
            nodes[node.project_id].append(node)
        node_map = {node.id: node for related in nodes.values() for node in related}
        subjects = {(item.project_id, verified[item.root_review_id][0].snapshot_id, item.employee_no):
                    verified[item.root_review_id][1] for item in items}
        task = PerformanceNodeTask
        allowed_types = {'evaluation', 'result_communication', 'work_summary' if kind == 'assessment' else 'calibration'}
        source_tasks = {}
        for row in await _select_batches(db, select(task).where(task.revoked_at.is_(None), task.task_kind.in_(allowed_types)),
                                        tuple_(task.project_id, task.member_snapshot_id, task.target_employee_no), subjects):
            node = node_map.get(row.node_snapshot_id)
            if (node is None or node.project_id != row.project_id or row.cycle_ref != projects[row.project_id].cycle_ref
                    or row.task_kind != node.node_type or _stage(node) is None and node.node_type != 'calibration'):
                continue
            key = (row.project_id, row.member_snapshot_id, row.target_employee_no)
            tasks[key].append(row)
            source_tasks[str(row.id)] = row
            person_keys.add((subjects[key], str(row.handler_ref)))
        if kind == 'changes':
            appeal = PerformanceResultReconsideration
            for row in await _select_batches(db, select(appeal).where(appeal.withdrawn_at.is_(None), appeal.closed_at.is_not(None)),
                                            tuple_(appeal.project_id, appeal.member_snapshot_id, appeal.employee_no), subjects):
                if (node := node_map.get(row.node_snapshot_id)) is not None and node.project_id == row.project_id and node.node_type == 'result_reconsideration':
                    appeals[(row.project_id, row.member_snapshot_id, row.employee_no)] = row
        audit = PerformanceAuditEvent
        cycle_refs = {project.cycle_ref for project in projects.values()}
        statement = select(audit).where(audit.cycle_ref.in_(cycle_refs))
        source_appeals = {str(appeal.id): appeal for appeal in appeals.values()}
        for kind_name, sources, event_types in (
            ('PERFORMANCE_NODE_TASK', source_tasks, ('PERFORMANCE_TASK_SUBMITTED', 'CALIBRATION_ADJUSTED')),
            ('PERFORMANCE_RECONSIDERATION', source_appeals, ('PERFORMANCE_RECONSIDERATION_CLOSED',)),
        ):
            for event in await _select_batches(db, statement.where(audit.subject_type == kind_name, audit.event_type.in_(event_types)),
                                               audit.subject_ref, sources):
                row = sources[event.subject_ref]
                node = node_map[row.node_snapshot_id]
                if kind_name == 'PERFORMANCE_NODE_TASK':
                    if not _task_event(event, row, node):
                        continue
                    key = row.project_id, row.member_snapshot_id, row.target_employee_no
                else:
                    after = event.after_state or {}
                    if (event.cycle_ref != projects[row.project_id].cycle_ref or event.employee_no != row.employee_no
                            or after.get('project_id') != row.project_id or after.get('node_id') != node.node_id):
                        continue
                    key = row.project_id, row.member_snapshot_id, row.employee_no
                events[(kind_name, row.id)].append(event)
                if ref := _actor(event):
                    person_keys.add((subjects[key], ref))
        for rows in events.values():
            rows.sort(key=lambda event: (event.event_at.isoformat(), event.id))
    person = PerformanceAuthorizationSnapshotPerson
    people = {(row.snapshot_id, row.employee_no): row for row in await _select_batches(
        db, select(person), tuple_(person.snapshot_id, person.employee_no), person_keys)}
    return items, verified, people, nodes, tasks, appeals, events


def _person_name(people, source, employee_no):
    person = people.get((source, employee_no))
    return person.display_name if person else None


def _assessment_rows(data, base, project, nodes, tasks, events, fields, people, source):
    from app.performance.projects_router import _reference_status

    for stage in ('summary', 'self', 'manager', 'communication'):
        valid = {node.id: node for node in nodes if _stage(node) == stage}
        related = [task for task in tasks if task.node_snapshot_id in valid]
        submitted = [task for task in related if _submitted(task)]
        latest = _latest(submitted)
        if latest is None:
            statuses = [_reference_status(task, valid[task.node_snapshot_id], project) for task in related]
            state = next((value for value in ('overdue', 'pending', 'not_started') if value in statuses), 'not_started')
            data[stage].append(base + [_STATUS[state], None, None, None, None, None, None])
            continue
        timeline = events.get(('PERFORMANCE_NODE_TASK', latest.id), ())
        first = min([task.submitted_at for task in submitted] + [
            event.event_at for task in submitted for event in events.get(('PERFORMANCE_NODE_TASK', task.id), ())
        ], key=lambda time: time.isoformat())
        recorded = _event_answers(timeline[-1])[1] if timeline else None
        answers = recorded if isinstance(recorded, dict) else latest.answers or {}
        name = _person_name(people, source, _actor(timeline[-1]) if timeline else str(latest.handler_ref))
        labels = ('重点工作',) if stage == 'summary' else ('最终反馈',) if stage == 'communication' else _QUESTIONS
        data[stage].append(base + [_STATUS['completed'], _time(first), _time(latest.submitted_at), name, None, None, None]
                           + _question_values(fields.get(latest.node_snapshot_id, {}), answers, labels))


def _rating_text(value, field):
    if field is None:
        return None
    option = resolve_rating_option(value, field.get('options') or [], label_options=field.get('snapshot_options'))
    if option is not None:
        return str(option['id']), str(option.get('label') or option.get('code') or option['id'])
    if field.get('allow_unknown') and rating_answer_is_unknown(value):
        return '__unknown__', '不了解'
    return None


def _audit_ratings(value, field):
    values = value if isinstance(value, list) else [value]
    def blank(item):
        return item is None or isinstance(item, str) and not item.strip()

    if not field or not field.get('allow_multiple'):
        values = [next((item for item in values if not blank(item)), None)]
    return [(None, None) if blank(item) else _rating_text(item, field) for item in values]


def _changes_rows(data, base, nodes, tasks, appeal, events, fields, people, source, *, source_ratings=None):
    from app.performance.projects_router import _final_result_snapshot

    final = _final_result_snapshot([node for node in nodes if node.node_type == 'evaluation'])
    if final is None or _stage(final) != 'manager':
        return
    question_fields = fields.get(final.id, {})
    allowed_fields = {field['id'] for matches in question_fields.values() for field in matches}
    latest = {}
    details = []
    node_by_id = {node.id: node for node in nodes}
    node_ratings = source_ratings if source_ratings is not None else {
        node_id: {field['id']: field for group in columns.values() for field in group if field['type'] == 'rating'}
        for node_id, columns in fields.items()
    }
    task_ratings = {str(task.id): node_ratings.get(task.node_snapshot_id, {}) for task in tasks}
    revisions, event_sources = {}, {}
    chronology = sorted(((event, task) for task in tasks for event in events.get(('PERFORMANCE_NODE_TASK', task.id), ())),
                        key=lambda pair: (pair[0].event_at.isoformat(), pair[0].id))
    for event, task in chronology:
        ratings = task_ratings[str(task.id)]
        shared = (event.after_state or {}).get('shared_result_state')
        if not isinstance(shared, dict):
            event_sources[event.id] = ratings, ratings
            continue
        before = event.before_state or {}
        before_ref, after_ref = before.get('source_task_id'), shared.get('source_task_id')
        exact_ids = {key: {**field, 'snapshot_options': []} for key, field in ratings.items()}
        previous = revisions.get((before.get('revision'), str(before_ref))) if before.get('revision') is not None else None
        before_ratings = previous if previous is not None else exact_ids if before_ref is None else task_ratings.get(str(before_ref), {})
        after_ratings = dict(exact_ids if after_ref is None else ratings if str(after_ref) == str(task.id) else {})
        old, new = _event_answers(event)
        if previous is not None and isinstance(old, dict) and isinstance(new, dict):
            for key, field in before_ratings.items():
                if key in new and key in old and old[key] == new[key]:
                    after_ratings[key] = field
        event_sources[event.id] = before_ratings, after_ratings
        if shared.get('revision') is not None and str(after_ref) == str(task.id):
            revisions[(shared['revision'], str(after_ref))] = after_ratings

    def remember(stage, time, identity, answers, ref, ratings):
        key = (time.isoformat(), identity)
        if stage not in latest or key > latest[stage][0]:
            name = _person_name(people, source, ref)
            display_fields = {label: [ratings.get(field['id'], {**field, 'options': [], 'snapshot_options': [], 'allow_unknown': False})
                                      if field['type'] == 'rating' else field for field in group]
                              for label, group in question_fields.items()}
            latest[stage] = key, [name, None, None, None, _time(time)], _question_values(display_fields, answers)

    def audit_pair(field, old, new, before_ratings, after_ratings):
        key = field['id']
        if field['type'] != 'rating':
            before, after = _text(old.get(key), field), _text(new.get(key), field)
            return before, after, before != after
        before = _audit_ratings(old.get(key), before_ratings.get(key))
        after = _audit_ratings(new.get(key), after_ratings.get(key))
        differences = [(left, right) for left, right in zip_longest(before, after, fillvalue=(None, None))
                       if left is not None and right is not None and left[0] != right[0]]
        if not differences:
            return _text(old.get(key), before_ratings[key]) if key in before_ratings else None, _text(new.get(key), after_ratings[key]) if key in after_ratings else None, False
        texts = [(f'{left[1]} ({left[0]})', f'{right[1]} ({right[0]})') if left[1] == right[1] else (left[1], right[1])
                 for left, right in differences]
        if len(texts) == 1:
            return *texts[0], True
        return *('\n'.join(label if label is not None else '（空白）' for label in side) for side in zip(*texts)), True

    def changed(stage, event, old, new, before_ratings, after_ratings):
        if not isinstance(old, dict) or not isinstance(new, dict):
            return
        before_state = event.before_state or {}
        shared = isinstance((event.after_state or {}).get('shared_result_state'), dict)
        if shared and not before_state.get('source_task_id') and not old:
            return
        complete = shared or (stage == 'appeal' and isinstance(before_state.get('result'), dict))
        audited_fields = ((old.keys() | new.keys()) if complete else (old.keys() & new.keys())) & allowed_fields
        cells = []
        has_changes = False
        for label in _QUESTIONS:
            pairs = [audit_pair(field, old, new, before_ratings, after_ratings)
                     for field in question_fields.get(label, ()) if field['id'] in audited_fields]
            differences = [(before, after) for before, after, differs in pairs if differs]
            if len(differences) > 1:
                cells.extend('\n'.join(f'{index}. {value if value is not None else "（空白）"}'
                                       for index, value in enumerate(side, 1)) for side in zip(*differences))
            else:
                choices = differences or {(before, after) for before, after, _ in pairs}
                cells.extend(next(iter(choices)) if len(choices) == 1 else (None, None))
            has_changes |= bool(differences)
        if not has_changes:
            return
        name = _person_name(people, source, _actor(event))
        details.append(((event.event_at.isoformat(), event.id), base + [name, None, None, None,
                        _STAGE_LABELS[stage], _time(event.event_at)] + cells))

    for task in tasks:
        node = node_by_id[task.node_snapshot_id]
        stage = 'manager' if node.id == final.id else 'calibration' if node.node_type == 'calibration' else None
        if stage is None:
            continue
        timeline = events.get(('PERFORMANCE_NODE_TASK', task.id), ())
        ratings = task_ratings[str(task.id)]
        if _submitted(task):
            recorded = _event_answers(timeline[-1])[1] if timeline else None
            answers = recorded if isinstance(recorded, dict) else task.answers or {}
            effective_ratings = event_sources[timeline[-1].id][1] if isinstance(recorded, dict) else ratings
            remember(stage, task.submitted_at, task.id, answers, _actor(timeline[-1]) if timeline else str(task.handler_ref), effective_ratings)
        for event in timeline:
            changed(stage, event, *_event_answers(event), *event_sources[event.id])
    if appeal is not None:
        ratings = _rating_fields((getattr(appeal, 'result_snapshot', None) or {}).get('form_schema') or [])
        for event in events.get(('PERFORMANCE_RECONSIDERATION', appeal.id), ()):
            old, new = _event_answers(event)
            if isinstance(new, dict):
                remember('appeal', event.event_at, event.id, new, _actor(event), ratings)
                changed('appeal', event, old, new, ratings, ratings)
    if 'calibration' in latest or 'appeal' in latest:
        stages = [latest.get(stage, (None, [None] * 5, [None] * len(_QUESTIONS))) for stage in _STAGES]
        data['overview'].append(base + [value for _, ops, _ in stages for value in ops]
                                + [value for values in zip(*(values for _, _, values in stages)) for value in values])
    data['detail'].extend(values for _, values in sorted(details, reverse=True))


async def member_export_data(db, projects, items, schema, kind, column_keys):
    from app.performance.projects_router import _final_result_snapshot

    items, members, people, nodes, tasks, appeals, events = await _export_inputs(db, projects, items, kind)
    if kind == 'members':
        return _member_list(items, schema, column_keys, members, people)
    data = defaultdict(list)
    templates = {}
    for item in items:
        project = projects[item.project_id]
        member, source = members[item.root_review_id]
        base = _base_row(item, member, project, people.get((source, member.employee_no)))
        project_nodes = nodes[project.id]
        lookup = {node.id: node for node in project_nodes}
        key = project.id, member.snapshot_id, member.employee_no
        member_tasks = tasks[key]
        related = [node for node in project_nodes if _stage(node) is not None]
        final = _final_result_snapshot([node for node in related if node.node_type == 'evaluation'])
        communications = [task for task in member_tasks if _stage(lookup[task.node_snapshot_id]) == 'communication' and _submitted(task)]
        recent = _latest(communications)
        selected = lookup[recent.node_snapshot_id] if recent else final
        if selected is None:
            with_task = {task.node_snapshot_id for task in member_tasks}
            selected = next((node for node in reversed(related) if node.id in with_task), None)
        relations = {}
        if selected is not None:
            content = ((selected.config or {}).get('template') or {}).get('content') or []
            relations = {str(entry.get('reference_value')): entry for entry in content
                         if entry.get('content_slot') == 'reference' and entry.get('reference_kind') == 'node'}
        fields, source_ratings = {}, {}
        for node in related + [node for node in project_nodes if kind == 'changes' and node.node_type == 'calibration']:
            snapshot = (node.config or {}).get('template') or {}
            if node.id not in templates:
                templates[node.id] = await hydrate_self_summary_template(snapshot, db)
            relation = relations.get(node.node_id, {})
            allowed, _ = project_reference_content(templates[node.id], relation, {})
            snapshot_schema, _ = project_reference_content(snapshot, relation, {})
            snapshot_options = {key: field.get('options') or [] for key, field in _rating_fields(snapshot_schema).items()}
            fields[node.id] = _question_fields(allowed, snapshot_options)
            if kind == 'changes':
                source_ratings[node.id] = {key: {**field, 'snapshot_options': snapshot_options.get(key, [])}
                                           for key, field in _rating_fields(allowed).items()}
        if kind == 'assessment':
            _assessment_rows(data, base, project, project_nodes, member_tasks, events, fields, people, source)
        else:
            _changes_rows(data, base, project_nodes, member_tasks, appeals.get(key), events, fields, people, source,
                          source_ratings=source_ratings)
    return dict(data)
