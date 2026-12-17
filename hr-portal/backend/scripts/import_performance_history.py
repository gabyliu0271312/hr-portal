import argparse
import asyncio
import csv
import hashlib
import io
import json
import sys
from collections import Counter
from dataclasses import asdict, fields
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select, text

from app.core.db import AsyncSessionLocal
from app.data.dynamic_loader import register_source_table_model
from app.performance import models as m
from app.performance.authorization_service import AuditEventInput, PerformanceAuditService
from app.performance.cycle_service import PerformanceCycleService
from app.performance.history_archive import HISTORY_CYCLE_REF as CYCLE, HISTORY_PROJECT_REF as PROJECT, is_history
from app.performance.snapshot_service import SnapshotPersonState, build_snapshot_people
from scripts.performance_history_forms import history_answers, history_nodes

NAME = '2026年半年度绩效评估'
START = datetime.fromisoformat('2026-01-01T00:00:00+08:00')
END = datetime.fromisoformat('2026-06-30T23:59:00+08:00')
SOURCE = 'tbl6bfu5d7u1dp1K/vewmU6tCXL'
GRADES = {'自评': {'0': 7, '3星-': 2, '3星': 99, '3星+': 198, '4星': 90, '5星': 11},
          '终评': {'0': 3, '2星': 2, '3星-': 14, '3星': 169, '3星+': 168, '4星': 51}}
COLUMNS = {'工号', '姓名', '绩效周期', '重点工作'} | {
    f'{stage}-{field}' for stage in GRADES for field in ('绩效等级', '做得好的', '待改进的')}


class Blocked(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise Blocked(reason)


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def parse_csv(raw):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''), strict=True)
    header = reader.fieldnames or []
    require(len(set(header)) == len(header) and COLUMNS <= set(header) <= COLUMNS | {'员工', '直属上级', 'HRBP'}, '表头缺失、重复或有未知列')
    rows = {}
    counts = {stage: Counter() for stage in GRADES}
    for index, data in enumerate(reader, 2):
        require(None not in data and all(v is not None and '\x00' not in v for v in data.values()), f'记录 {index} 结构异常')
        require(not any(data[k].strip() for k in set(header) - COLUMNS), f'记录 {index} 人员列已有值，需复核来源')
        row = {k: data[k].strip() if k in ('工号', '姓名', '绩效周期') or k.endswith('等级') else data[k] for k in COLUMNS}
        number = row['工号']
        require(number and row['姓名'] and row['绩效周期'] == '2026年半年度' and number not in rows, f'记录 {index} 工号、姓名、周期或重复校验失败')
        for stage, grades in GRADES.items():
            keys = [f'{stage}-{k}' for k in ('绩效等级', '做得好的', '待改进的')]
            grade = row[keys[0]]
            require(grade in grades, f'记录 {index} {stage}档位异常')
            counts[stage][grade] += 1
            if grade == '0':
                require(all(row[k].strip() in ('', '0') for k in keys), f'记录 {index} 未填写环节仍有评语')
                row.update(dict.fromkeys(keys, ''))
            else:
                require(all(row[k].strip() not in ('', '0') for k in keys), f'记录 {index} 缺少评语')
        require(bool(row['重点工作'].strip()) == bool(row['自评-绩效等级']) and (row['终评-绩效等级'] or row['自评-绩效等级']), f'记录 {index} 未填环节与基线不符')
        if not row['重点工作'].strip():
            row['重点工作'] = ''
        rows[number] = row
    require(len(rows) == 407 and counts == GRADES, '人数或分档与已确认的 407 人基线不符')
    return rows


async def prepare(db, rows, access):
    source = await db.get(m.PerformanceAuthorizationSnapshot, 19)
    project = await db.get(m.PerformanceProject, 53)
    annual = await db.get(m.PerformanceCycle, 21)
    require(annual and annual.status == 'LOCKED' and annual.start_at == START and annual.end_at > END
            and source and source.status == 'LOCKED' and project and project.status == 'STARTED'
            and annual.cycle_ref == project.cycle_ref == source.cycle_ref, '请复核年度周期 21、快照 19 与项目 53')
    nodes = (await db.scalars(select(m.PerformanceProjectNodeSnapshot).where(
        m.PerformanceProjectNodeSnapshot.project_id == project.id, m.PerformanceProjectNodeSnapshot.node_id == 'evaluation-1',
        m.PerformanceProjectNodeSnapshot.node_type == 'evaluation'))).all()
    scales = [q['options'] for node in nodes for content in node.config['template']['content']
              for q in content.get('items', []) if q.get('kind') == 'rating' and q.get('label') == '绩效评级']
    require(len(scales) == 1, '未唯一定位上级评估的绩效评级题')
    node_data = history_nodes(scales[0])
    answers = {number: history_answers(row, scales[0]) for number, row in rows.items()}
    people = {p.employee_no: {f.name: getattr(p, f.name) for f in fields(SnapshotPersonState)}
              for p in await db.scalars(select(m.PerformanceAuthorizationSnapshotPerson).where(
                  m.PerformanceAuthorizationSnapshotPerson.snapshot_id == source.id))}
    missing = rows.keys() - people.keys()
    if missing:
        await register_source_table_model(db, 'emp_realtime_roster')
        inputs = await PerformanceCycleService(db)._load_roster_inputs(None, include_excluded_leavers=True)
        live = [r for r in inputs if r.employee_no in missing]
        require(len(live) == len({r.employee_no for r in live}), '花名册中待补员工工号不唯一')
        combined = [r for r in inputs if r.employee_no in people or r.employee_no in missing]
        unique = Counter(r.employee_no for r in combined)
        for p in build_snapshot_people(r for r in combined if unique[r.employee_no] == 1):
            if p.employee_no in missing:
                people[p.employee_no] = asdict(p)
    errors = Counter()
    for number, row in rows.items():
        if number not in people:
            errors['无法匹配'] += 1
        elif people[number]['display_name'].strip() != row['姓名']:
            errors['姓名不一致'] += 1
        elif not people[number]['organization_ref']:
            errors['缺少组织'] += 1
    require(not errors, f'人员预检失败：{dict(errors)}')
    require(set(access) == {'admins', 'hrbps'}, '权限清单格式错误')
    for values in access.values():
        require(isinstance(values, list) and all(isinstance(v, str) and v in people for v in values)
                and len(set(values)) == len(values), '管理授权名单重复或身份无法匹配')
    require(len(access['admins']) <= 50, '管理员数量超限')
    permissions = [dict(hrbp_employee_no=p.hrbp_employee_no, scope=p.scope, invisible_people=p.invisible_people)
                   for p in await db.scalars(select(m.PerformanceHrbpPermission).where(
                       m.PerformanceHrbpPermission.cycle_ref == source.cycle_ref,
                       m.PerformanceHrbpPermission.hrbp_employee_no.in_(access['hrbps'])
                   ).order_by(m.PerformanceHrbpPermission.id)) if p.scope]
    require(len(permissions) == len(access['hrbps']), 'HRBP 在源周期无对应范围')
    return dict(people=people, nodes=node_data, answers=answers, admins=access['admins'], permissions=permissions,
                matched=407-len(missing), fallback=len(missing))


async def insert_batch(db, plan, token, actor):
    now = datetime.now(UTC)
    people, admins = plan['people'], plan['admins']
    cycle = m.PerformanceCycle(cycle_ref=CYCLE, name=NAME, period_year=2026, period_type='HALF_YEAR', period_subtype='H1',
        start_at=START, end_at=END, lock_rule='IMMEDIATE', status='LOCKED', member_info_frozen_at=now,
        created_by_type='HISTORY_IMPORT', created_by_ref=actor)
    snapshot = m.PerformanceAuthorizationSnapshot(cycle_ref=CYCLE, status='DRAFT', last_synced_at=now)
    db.add_all([cycle, snapshot])
    await db.flush()
    db.add_all(m.PerformanceAuthorizationSnapshotPerson(snapshot_id=snapshot.id, **person) for person in people.values())
    db.add_all(m.PerformanceHrbpPermission(cycle_ref=CYCLE, **permission, created_by_type='HISTORY_IMPORT',
                                         created_by_ref=actor) for permission in plan['permissions'])
    project = m.PerformanceProject(project_ref=PROJECT, cycle_ref=CYCLE, name=NAME, status='ARCHIVED', evaluated_count=407,
        administrator_employee_nos=admins, administrators=[people[n]['display_name'] for n in admins],
        settings={'history_batch': token, 'data_managers': ['HRBP', 'PROJECT_ADMIN']})
    db.add(project)
    await db.flush()
    snapshot.status, snapshot.locked_at = 'LOCKED', now
    members = m.PerformanceProjectMemberSnapshot(project_id=project.id, cycle_ref=CYCLE, snapshot_version=1,
        source_snapshot_id=snapshot.id, source_filter={'source': SOURCE, 'batch': token, 'source_snapshot': 19})
    nodes = [m.PerformanceProjectNodeSnapshot(project_id=project.id, **item) for item in plan['nodes']]
    db.add_all([members, *nodes])
    await db.flush()
    finals = []
    for number, answers in plan['answers'].items():
        person = {k: v for k, v in people[number].items() if k in m.PerformanceProjectMember.__table__.columns}
        db.add(m.PerformanceProjectMember(snapshot_id=members.id, **person))
        for node, answer in zip(nodes[:3], answers, strict=True):
            if answer is None:
                continue
            final = node.node_id == 'final'
            task = m.PerformanceNodeTask(project_id=project.id, cycle_ref=CYCLE, member_snapshot_id=members.id,
                node_snapshot_id=node.id, target_employee_no=number, handler_ref='history:import' if final else number,
                task_kind=node.node_type, source_type='history_import', status='completed', answers=answer,
                submitted_at=now, completed_at=now)
            db.add(task)
            if final:
                finals.append(task)
    await db.flush()
    require(len(finals) == 404, '有效终评数量不符')
    db.add_all(m.PerformanceResultOpening(project_id=project.id, cycle_ref=CYCLE, employee_no=t.target_employee_no,
        opened_at=now, opened_by_type='HISTORY_IMPORT', opened_by_ref=actor, result_version={str(t.id): t.answer_version},
        published_position_level=people[t.target_employee_no]['position_level']) for t in finals)
    await db.flush()
    return project


async def inventory(db, project):
    auth = m.PerformanceAuthorizationSnapshot
    members = m.PerformanceProjectMemberSnapshot
    tables = [m.PerformanceCycle, auth, m.PerformanceAuthorizationSnapshotPerson, m.PerformanceHrbpPermission,
              m.PerformanceProject, members, m.PerformanceProjectMember, m.PerformanceProjectNodeSnapshot,
              m.PerformanceNodeTask, m.PerformanceResultOpening]
    hashes = {}
    for table in tables:
        if table == m.PerformanceAuthorizationSnapshotPerson:
            condition = table.snapshot_id.in_(select(auth.id).where(auth.cycle_ref == CYCLE))
        elif table == m.PerformanceProjectMember:
            condition = table.snapshot_id.in_(select(members.id).where(members.project_id == project.id))
        elif table in (members, m.PerformanceProjectNodeSnapshot, m.PerformanceNodeTask, m.PerformanceResultOpening):
            condition = table.project_id == project.id
        else:
            condition = table.cycle_ref == CYCLE
        records = [dict(row) for row in (await db.execute(select(table.__table__).where(condition).order_by(table.id))).mappings()]
        hashes[table.__tablename__] = digest(records)
        if table == m.PerformanceProjectMember:
            require(len(records) == 407, '成员数不符')
        elif table == m.PerformanceProjectNodeSnapshot:
            nodes = {r['id']: r['node_id'] for r in records}
        elif table == m.PerformanceNodeTask:
            require(all(r['status'] == 'completed' and r['source_type'] == 'history_import' for r in records)
                    and Counter(nodes[r['node_snapshot_id']] for r in records) == {'work': 400, 'self': 400, 'final': 404},
                    '归档任务数量或状态不符')
            versions = {r['target_employee_no']: {str(r['id']): r['answer_version']} for r in records
                        if nodes[r['node_snapshot_id']] == 'final'}
        elif table == m.PerformanceResultOpening:
            require(len(versions) == len(records) == 404 and versions == {r['employee_no']: r['result_version'] for r in records},
                    '开通人数或终评绑定不符')
    return digest(hashes)


async def revert(db, project):
    snapshots = select(m.PerformanceAuthorizationSnapshot.id).where(m.PerformanceAuthorizationSnapshot.cycle_ref == CYCLE)
    for table, condition in (
        (m.PerformanceObjectAuthorizationState, m.PerformanceObjectAuthorizationState.snapshot_id.in_(snapshots)),
        (m.PerformanceDynamicIdentityAssignment, m.PerformanceDynamicIdentityAssignment.snapshot_id.in_(snapshots)),
        (m.PerformanceNodeTaskAuthorization, m.PerformanceNodeTaskAuthorization.project_id == project.id),
        (m.PerformanceResultReconsideration, m.PerformanceResultReconsideration.project_id == project.id),
        (m.PerformanceComparisonNotification, m.PerformanceComparisonNotification.project_id == project.id),
        (m.PerformanceFocusGroup, m.PerformanceFocusGroup.cycle_ref == CYCLE),
        (m.PerformanceCycleProjectManager, m.PerformanceCycleProjectManager.cycle_ref == CYCLE),
        (m.PerformanceReportNote, m.PerformanceReportNote.cycle_id == select(m.PerformanceCycle.id).where(m.PerformanceCycle.cycle_ref == CYCLE).scalar_subquery()),
    ):
        require(await db.scalar(select(table.id).where(condition).limit(1)) is None, '存在后续业务数据，拒绝自动回退')
    await db.execute(delete(m.PerformanceNodeTask).where(m.PerformanceNodeTask.project_id == project.id))
    await db.delete(project)
    await db.flush()
    await db.execute(delete(m.PerformanceAuthorizationSnapshot).where(m.PerformanceAuthorizationSnapshot.cycle_ref == CYCLE))
    await db.execute(delete(m.PerformanceCycle).where(m.PerformanceCycle.cycle_ref == CYCLE))


async def execute(db, args):
    writing = args.action in ('apply', 'rollback')
    await db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ' + ('' if writing else ', READ ONLY')))
    await db.execute(text("SET LOCAL lock_timeout = '4s'"))
    await db.execute(text("SET LOCAL statement_timeout = '30s'"))
    if writing:
        require(args.actor and args.actor.strip() and len(args.actor) <= 64 and args.confirm, '写入需要 --actor 与 --confirm')
        require(await db.scalar(text('SELECT pg_try_advisory_xact_lock(25062026)')), '同一批次正在执行')
    project = await db.scalar(select(m.PerformanceProject).where(m.PerformanceProject.project_ref == PROJECT))
    if project:
        event = await db.scalar(select(m.PerformanceAuditEvent).where(m.PerformanceAuditEvent.cycle_ref == CYCLE,
            m.PerformanceAuditEvent.event_type == 'HISTORY_IMPORTED', m.PerformanceAuditEvent.subject_ref == str(project.id)))
        require(event and is_history(project) and project.cycle_ref == CYCLE, '项目标识冲突')
        state = event.after_state
        require(state['inventory'] == await inventory(db, project), '归档数据已变化，禁止覆盖或自动回退')
        if args.action == 'rollback':
            require(args.confirm == state['batch'], '回退批次不符')
            await revert(db, project)
            audit(db, args.actor, project.id, 'HISTORY_ROLLED_BACK', state)
            return {'status': 'rolled_back', 'batch': args.confirm}
        if args.action != 'verify':
            require(state['input'] == digest([args.rows, args.access]), '与已导入内容不一致，禁止覆盖')
            require(not writing or args.confirm == state['batch'], '批次不符')
        return {'status': 'verified' if args.action == 'verify' else 'already_imported', **state}
    require(args.action in ('preflight', 'apply'), '未找到本批归档项目')
    cycle = m.PerformanceCycle
    conflict = await db.scalar(select(cycle.id).where((cycle.cycle_ref == CYCLE) | (cycle.name == NAME) |
        ((cycle.start_at == START) & (cycle.end_at == END)) |
        ((cycle.period_year == 2026) & (cycle.period_type == 'HALF_YEAR') & (cycle.period_subtype == 'H1'))))
    require(not conflict, '目标周期已存在，禁止覆盖')
    plan = await prepare(db, args.rows, args.access)
    token = digest([SOURCE, args.rows, plan])
    state = dict(batch=token, input=digest([args.rows, args.access]), source=SOURCE, matched=plan['matched'],
                 fallback=plan['fallback'], admins=len(plan['admins']), hrbps=len(plan['permissions']),
                 members=407, work=400, self_reviews=400, finals=404, grades=GRADES)
    if not writing:
        return {'status': 'preview', **state}
    require(args.confirm == token and args.publication_approved, '需确认本次预检批次及原周期完整公开范围')
    require(plan['admins'] or plan['permissions'], '未提供已审批的历史管理范围')
    project = await insert_batch(db, plan, token, args.actor)
    state.update(project_id=project.id, inventory=await inventory(db, project))
    audit(db, args.actor, project.id, 'HISTORY_IMPORTED', state)
    return {'status': 'imported', **state}


def audit(db, actor, project_id, event, state):
    PerformanceAuditService(db).append_event(AuditEventInput(event_type=event, cycle_ref=CYCLE,
        actor_type='HISTORY_IMPORT', actor_ref=actor, subject_type='PERFORMANCE_PROJECT',
        subject_ref=str(project_id), after_state=state))


async def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('action', nargs='?', default='preflight', choices=['preflight', 'apply', 'verify', 'rollback'])
    parser.add_argument('--csv', default='-')
    parser.add_argument('--access', type=Path)
    parser.add_argument('--actor')
    parser.add_argument('--confirm')
    parser.add_argument('--publication-approved', action='store_true')
    args = parser.parse_args()
    try:
        if args.action in ('preflight', 'apply'):
            args.rows = parse_csv(sys.stdin.buffer.read() if args.csv == '-' else Path(args.csv).read_bytes())
            args.access = json.loads(args.access.read_text(encoding='utf-8-sig')) if args.access else {'admins': [], 'hrbps': []}
        async with AsyncSessionLocal.begin() as db:
            result = await execute(db, args)
        print(json.dumps(result, ensure_ascii=False))
    except Blocked as exc:
        sys.exit(str(exc))
    except Exception as exc:
        sys.exit(f'处理失败（{type(exc).__name__}），请检查输入、数据库和批次状态，未输出敏感明细')


if __name__ == '__main__':
    asyncio.run(main())
