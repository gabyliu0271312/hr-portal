import csv
import io
import os
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.performance import models as m, projects_router as routes
from app.performance.project_service import PerformanceProjectService, ProjectValidationError
from scripts import import_performance_history as migration


def sample():
    grades = {s: list(migration.Counter(v).elements()) for s, v in migration.GRADES.items()}
    grades['终评'].reverse()
    rows = []
    for i in range(407):
        row = {'工号': f'{i:05d}', '姓名': f'模拟{i}', '绩效周期': '2026年半年度', '重点工作': '工作\n内容' if i >= 7 else ''}
        for stage, values in grades.items():
            row[f'{stage}-绩效等级'] = values[i]
            for field in ('做得好的', '待改进的'):
                row[f'{stage}-{field}'] = '0' if values[i] == '0' else '测试样本'
        rows.append(row)
    return rows


def encode(rows):
    file = io.StringIO()
    writer = csv.DictWriter(file, fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
    return file.getvalue().encode('utf-8-sig')


def test_csv_contract():
    rows = sample()
    parsed = migration.parse_csv(encode(rows))
    assert len(parsed) == 407 and not parsed['00000']['自评-绩效等级'] and not parsed['00406']['终评-绩效等级']
    for change in ({'工号': '00001'}, {'姓名': ''}, {'绩效周期': '2026年全年度'}, {'终评-绩效等级': '未知'},
                   {'自评-做得好的': '不能丢失'}, {'重点工作': '非空'}):
        with pytest.raises(migration.Blocked):
            migration.parse_csv(encode([{**rows[0], **change}, *rows[1:]]))
    with pytest.raises(migration.Blocked):
        migration.parse_csv(encode(rows[:-1]))


@pytest.mark.asyncio
async def test_archived_project_cannot_be_managed():
    project = m.PerformanceProject(cycle_ref=migration.CYCLE, project_ref=migration.PROJECT, status='ARCHIVED')
    service = PerformanceProjectService(None)
    assert not await routes._can_manage_project_like_overview(None, project, None)
    actor = dict(actor_type='EMPLOYEE', actor_id=1)
    for action, args in [(service.create_project, (migration.CYCLE, {})), (service.update_project, (project, {})),
                         (service.copy_project, (project,)), (service.delete_project, (project,))]:
        with pytest.raises(ProjectValidationError):
            await action(*args, **actor)


async def seed(db, rows):
    source = m.PerformanceCycle(id=21, cycle_ref='annual', name='annual', period_type='YEAR', period_year=2026,
        start_at=migration.START, end_at=migration.END + timedelta(days=184), lock_rule='IMMEDIATE',
        status='LOCKED', created_by_type='SYSTEM', created_by_ref='test')
    snapshot = m.PerformanceAuthorizationSnapshot(id=19, cycle_ref='annual', status='DRAFT')
    db.add_all([source, snapshot])
    await db.flush()
    db.add(m.PerformanceProject(id=53, project_ref='source', cycle_ref='annual', name='source', status='STARTED'))
    db.add_all(m.PerformanceAuthorizationSnapshotPerson(snapshot_id=19, employee_no=no, display_name=row['姓名'],
        organization_ref='测试部门') for no, row in rows.items() if no != '00406')
    db.add(m.PerformanceHrbpPermission(cycle_ref='annual', hrbp_employee_no='00012', scope=['测试部门'], invisible_people=['00010']))
    await db.flush()
    snapshot.status = 'LOCKED'
    options = [{'id': f'opt-{i}', 'label': code, 'code': code} for i, code in enumerate(['1星','2星','3星-','3星','3星+','4星','5星'])]
    db.add(m.PerformanceProjectNodeSnapshot(project_id=53, node_id='evaluation-1', name='上级评估', node_type='evaluation',
        node_order=1, config={'template': {'content': [{'items': [{'label': '绩效评级', 'kind': 'rating', 'options': options}]}]}}))


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv('CR025_TEST_PORT'), reason='requires disposable local PostgreSQL')
async def test_postgres_migration(monkeypatch):
    from fastapi import HTTPException
    from sqlalchemy import URL, Column, MetaData, Table, Text
    from app.data.employee_roster_contract import DATA_TABLES, EMPLOYEE_ROSTER_FIELDS
    from app.performance.reconsideration_service import submission_context
    roster = Table('emp_realtime_roster', MetaData(), *(Column(f.source_column, Text)
                   for f in EMPLOYEE_ROSTER_FIELDS.values() if f.source_column))
    monkeypatch.setitem(DATA_TABLES, roster.name, SimpleNamespace(__table__=roster))
    schema = 'cr025_' + uuid4().hex
    engine = create_async_engine(URL.create('postgresql+asyncpg', username='cr025', password=os.environ['CR025_TEST_PASSWORD'],
        host='127.0.0.1', port=int(os.environ['CR025_TEST_PORT']), database='postgres'), connect_args={'server_settings': {'search_path': schema}})
    session = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    tables = [model.__table__ for model in (m.PerformanceTemplate, m.PerformanceCycle, m.PerformanceAuthorizationSnapshot,
        m.PerformanceAuthorizationSnapshotPerson, m.PerformanceProject, m.PerformanceProjectMemberSnapshot, m.PerformanceProjectMember,
        m.PerformanceProjectNodeSnapshot, m.PerformanceNodeTask, m.PerformanceResultOpening, m.PerformanceAuditEvent,
        m.PerformanceHrbpPermission, m.PerformanceNodeTaskAuthorization, m.PerformanceResultReconsideration,
        m.PerformanceObjectAuthorizationState, m.PerformanceDynamicIdentityAssignment, m.PerformanceLifecycleNotification,
        m.PerformanceComparisonNotification, m.PerformanceFocusGroup, m.PerformanceCycleProjectManager, m.PerformanceReportNote)]
    async with engine.begin() as conn:
        await conn.execute(text(f'CREATE SCHEMA {schema}'))
        await conn.run_sync(roster.create)
        await conn.execute(roster.insert().values(employee_no='00406', full_name='模拟406', department='测试部门'))
        await conn.run_sync(lambda c: m.Base.metadata.create_all(c, tables=tables))
        guard = (Path(__file__).parents[1] / 'alembic/versions/0321_pm_pre_lock_adjustment.py').read_text(encoding='utf8')
        await conn.exec_driver_sql(guard.split('op.execute("""')[1].split('"""')[0])
        await conn.exec_driver_sql('CREATE TRIGGER guard BEFORE INSERT OR UPDATE OR DELETE ON performance_authorization_snapshot_people FOR EACH ROW EXECUTE FUNCTION performance_guard_snapshot_person_mutation()')
    try:
        rows = migration.parse_csv(encode(sample()))
        async with session.begin() as db:
            await seed(db, rows)
        async def run(action, confirm=None, approved=True):
            args = SimpleNamespace(action=action, rows=rows, access={'admins':['00010'], 'hrbps':['00012']},
                confirm=confirm, actor='test', publication_approved=approved)
            async with session.begin() as db:
                return await migration.execute(db, args)
        preview = await run('preflight')
        token = preview['batch']
        with pytest.raises(migration.Blocked):
            await run('apply', token, False)
        with pytest.raises(migration.Blocked):
            await run('apply', 'wrong')
        assert (preview['matched'], preview['fallback'], preview['hrbps']) == (406, 1, 1)
        with monkeypatch.context() as patch:
            def fail_audit(*args):
                raise RuntimeError('audit unavailable')
            patch.setattr(migration, 'audit', fail_audit)
            with pytest.raises(RuntimeError, match='audit unavailable'):
                await run('apply', token)
        assert (await run('preflight'))['status'] == 'preview'
        result = await run('apply', token)
        assert result['status'] == 'imported'
        assert (await run('apply', token))['status'] == 'already_imported'
        assert (await run('verify'))['inventory'] == result['inventory']
        async with session.begin() as db:
            project = await db.get(m.PerformanceProject, result['project_id'])
            for model, count in [(m.PerformanceResultOpening, 404), (m.PerformanceNodeTask, 1204), (m.PerformanceProjectMember, 407)]:
                assert await db.scalar(select(func.count()).select_from(model)) == count
            assert not await db.scalar(select(m.PerformanceNodeTask.id).where(m.PerformanceNodeTask.status != 'completed'))
            assert not await db.scalar(select(m.PerformanceResultOpening.id).where(m.PerformanceResultOpening.employee_no == '00406'))
            personal, *_ = await routes._published_employee_result(project, '00010', None, db)
            assert len(personal['regions']) == 3
            assert (await routes._published_employee_result(project, '00001', None, db))[0]['results']
            assert not await db.scalar(select(m.PerformanceLifecycleNotification.id))
            permission = await db.scalar(select(m.PerformanceHrbpPermission).where(m.PerformanceHrbpPermission.cycle_ref == migration.CYCLE))
            assert permission.scope == ['测试部门'] and permission.invisible_people == ['00010']
            for number, lock, reason in [('00010', False, 'RECONSIDERATION_NOT_CONFIGURED'),
                                         ('00406', False, 'RESULT_NOT_FOUND'), ('00010', True, 'RESULT_NOT_FOUND')]:
                with pytest.raises(HTTPException, match=reason):
                    await submission_context(db, project.id, number, lock=lock)
        with pytest.raises(migration.Blocked):
            await run('rollback', 'wrong')
        with pytest.raises(migration.Blocked, match='后续业务数据'):
            async with session.begin() as db:
                snapshot_id = await db.scalar(select(m.PerformanceAuthorizationSnapshot.id).where(m.PerformanceAuthorizationSnapshot.cycle_ref == migration.CYCLE))
                db.add(m.PerformanceObjectAuthorizationState(snapshot_id=snapshot_id, employee_no='00010', cycle_status='LOCKED', node_status='completed', record_status='completed'))
                await db.flush()
                await migration.revert(db, project)
        assert (await run('rollback', token))['status'] == 'rolled_back'
        async with session.begin() as db:
            assert await db.scalar(select(func.count()).select_from(m.PerformanceProject)) == 1
            assert await db.get(m.PerformanceProject, 53)
            assert await db.scalar(select(func.count()).select_from(m.PerformanceAuditEvent)) == 2
            assert await db.scalar(select(func.count()).select_from(m.PerformanceAuthorizationSnapshotPerson)) == 406
            assert await db.scalar(select(func.count()).select_from(m.PerformanceHrbpPermission)) == 1
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA {schema} CASCADE'))
        await engine.dispose()
