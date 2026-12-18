import asyncio
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import Column, MetaData, String, Table, create_engine, update

from app.core.config import settings
from app.identity_switch import notifications as switch_notifications
from app.identity_switch.models import IdentitySwitchSetting
from app.identity_switch.service import current_switch
from app.integrations.feishu import feishu_client, notification_service as service, receiver_resolver as resolver
from app.integrations.feishu.schemas import FixedUsersRule, MessageConfig, NotificationConfig
from app.performance.models import PerformanceIdentityLink
from app.users.models import User


@pytest.fixture
def env(monkeypatch):
    roster = Table('emp_realtime_roster', MetaData(), *(Column(key, String) for key in ('employee_no', 'corporate_email', 'mobile_phone', 'employment_status')))
    engine = create_engine('sqlite://')
    conn = engine.connect()
    for table in (roster, User.__table__, PerformanceIdentityLink.__table__, IdentitySwitchSetting.__table__):
        table.create(conn)
    conn.execute(roster.insert(), [
        dict(employee_no='NOUSER', corporate_email=' N@example.invalid ', mobile_phone=None),
        dict(employee_no='DISABLED', corporate_email=None, mobile_phone='13800000000'),
        dict(employee_no='TEST', corporate_email='tester@example.invalid', mobile_phone=None),
    ])
    conn.execute(roster.update().values(employment_status='在职'))
    for uid, emp, enabled in ((1, 'DISABLED', False), (2, 'TEST', True)):
        conn.execute(User.__table__.insert().values(id=uid, login_name=emp, display_name=emp, password_hash='dummy', is_active=enabled,
            email='tester@example.invalid' if enabled else None, feishu_user_id=f'ou_old_{emp}'))
        conn.execute(PerformanceIdentityLink.__table__.insert().values(id=uid, employee_no=emp, portal_user_id=uid, is_active=True))
    conn.execute(IdentitySwitchSetting.__table__.insert().values(id=1, test_receiver_user_id=2, delivery_mode='normal'))
    monkeypatch.setattr(resolver, 'employee_roster_table', lambda: roster)
    for key, value in dict(PERFORMANCE_FEISHU_ENABLED=True, PERFORMANCE_FEISHU_APP_ID='perf', PERFORMANCE_FEISHU_APP_SECRET='fixture',
                           FEISHU_NOTIFICATION_DELIVERY_ENABLED=True, PUBLIC_BASE_URL='https://app.invalid').items():
        monkeypatch.setattr(settings, key, value)
    legacy = Mock(side_effect=AssertionError('legacy app must not be used'))
    monkeypatch.setattr(service, 'get_feishu_client', legacy)
    requests = []

    def response(request):
        body = json.loads(request.content)
        requests.append((request.url.path, body))
        if request.url.path.endswith('/internal'):
            assert body == {'app_id': 'perf', 'app_secret': 'fixture'}
            return httpx.Response(200, json={'code': 0, 'tenant_access_token': 'fixture-new-token'})
        assert request.headers['authorization'] == 'Bearer fixture-new-token'
        if request.url.path.endswith('/batch_get_id'):
            assert request.url.params['user_id_type'] == 'open_id'
            field, value = next((key[:-1], vals[0]) for key, vals in body.items())
            no = {'n@example.invalid': 'NOUSER', '+8613800000000': 'DISABLED', 'tester@example.invalid': 'TEST'}[value]
            data = {'user_list': [{field: value, 'user_id': 'ou_new_' + no}]}
        else:
            assert request.url.path.endswith('/im/v1/messages') and request.url.params['receive_id_type'] == 'open_id'
            data = {'message_id': 'mock-message'}
        return httpx.Response(200, json={'code': 0, 'data': data})

    feishu_client._performance_client.cache_clear()
    actual_client = httpx.AsyncClient
    monkeypatch.setattr(feishu_client.httpx, 'AsyncClient', lambda **kwargs: actual_client(transport=httpx.MockTransport(response), **kwargs))
    logs = []

    @asynccontextmanager
    async def begin_nested():
        with conn.begin_nested():
            yield

    db = SimpleNamespace(execute=AsyncMock(side_effect=conn.execute), scalar=AsyncMock(side_effect=conn.scalar),
                         add=logs.append, flush=AsyncMock(), begin_nested=begin_nested)
    yield SimpleNamespace(db=db, conn=conn, roster=roster, requests=requests, logs=logs, legacy=legacy)
    feishu_client._performance_client.cache_clear()
    conn.close()
    engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize('mode,reply,status,state', [
    ('normal', 'receipt', 'success', 'accepted'), ('blocked', None, 'success', 'blocked'),
    ('test_receiver', 'receipt', 'success', 'test_receiver'), ('normal', '', 'success', 'unknown'),
    ('normal', TimeoutError('private-timeout-detail'), 'failed', 'unknown'), ('normal', feishu_client.FeishuClientError('private-provider-detail', 230001), 'failed', 'failed'),
    ('normal', feishu_client.FeishuClientError('missing response code', -1), 'failed', 'unknown'),
])
async def test_persisted_receipt_drives_reminder_dedup_without_changing_response(env, monkeypatch, caplog, mode, reply, status, state):
    from sqlalchemy.orm import Session
    from app.performance.batch_reminders import recent_reminder_ids

    env.conn.execute(update(IdentitySwitchSetting).values(delivery_mode=mode))
    transport = AsyncMock(side_effect=reply if isinstance(reply, Exception) else None,
                          return_value={'data': {'message_id': reply}})
    monkeypatch.setattr(feishu_client.FeishuClient, 'send_interactive_card_to_user', transport)
    result = await send(env, 'TEST')
    assert (result.status, result.success_count) == (status, int(status == 'success'))
    assert 'delivery_state' not in result.model_dump()
    if status == 'success':
        assert not result.errors
    if isinstance(reply, Exception):
        assert 'stage=send' in caplog.text
        assert str(reply) not in caplog.text and 'ou_new_TEST' not in caplog.text
    assert transport.await_count == int(mode != 'blocked')
    log, = env.logs
    assert log.result_snapshot[0]['delivery_state'] == state
    log.id = 1
    service.FeishuNotificationLog.__table__.create(env.conn)
    with Session(env.conn) as session:
        session.add(log)
        session.commit()
    with Session(env.conn) as session:
        assert session.scalars(recent_reminder_ids([1])).all() == (['1'] if state == 'accepted' else [])


@pytest.mark.parametrize('source,receipt,receiver,is_test,state,expected', [
    ('fixed_users', 'msg', 'r', False, None, True), ('performance_employee', 'msg', 'r', False, None, True),
    ('global_test_receiver', 'msg', 'r', False, None, False), ('fixed_users', None, 'r', False, None, False),
    ('fixed_users', 'msg', 'other', False, None, False), ('fixed_users', 'msg', 'r', True, None, False),
    (None, 'msg', 'r', False, None, False), ('fixed_users', 'msg', 'r', False, 'unknown', False),
])
def test_old_logs_require_a_matching_original_receiver_and_receipt(env, source, receipt, receiver, is_test, state, expected):
    from datetime import UTC, datetime, timedelta
    from app.performance.batch_reminders import recent_reminder_ids

    table = service.FeishuNotificationLog.__table__
    table.create(env.conn)
    result = {'status': 'success', 'message_id': receipt, 'receiver_id': receiver}
    if state:
        result['delivery_state'] = state
    env.conn.execute(table.insert().values(id=1, biz_id='1', biz_type='performance_task_reminder', is_test=is_test,
        status='success', success_count=1, receiver_snapshot=[{'source': source, 'receiver_id': 'r'}], result_snapshot=[result]))
    assert env.conn.scalars(recent_reminder_ids([1])).all() == (['1'] if expected else [])
    if expected:
        assert not env.conn.scalars(recent_reminder_ids([2])).all()
        env.conn.execute(table.update().values(created_at=datetime.now(UTC) - timedelta(hours=6, minutes=1)))
        assert not env.conn.scalars(recent_reminder_ids([1])).all()


@pytest.mark.asyncio
async def test_generic_notification_queries_exclude_performance_before_pagination(env, monkeypatch):
    from datetime import UTC, datetime
    from sqlalchemy.orm import Session
    from app.core import deps
    from app.integrations.feishu import router

    monkeypatch.setattr(deps, 'require_op', lambda *args: AsyncMock())
    for model in (service.FeishuNotificationLog, service.FeishuNotificationCompletion):
        model.__table__.create(env.conn)
    with Session(env.conn) as session:
        kinds = ('report', None, 'performance_task_reminder')
        for i, kind in enumerate(kinds, 1):
            session.add(service.FeishuNotificationLog(id=i, biz_type=kind, status='success', created_at=datetime(2026, 1, i, tzinfo=UTC)))
            session.add(service.FeishuNotificationCompletion(id=i, notification_log_id=i, open_id=f'ou_fixture_{i}'))
        session.add(service.FeishuNotificationCompletion(id=4, notification_log_id=1, biz_type=kinds[2], open_id='ou_fixture_4'))
        session.flush()
        db = SimpleNamespace(execute=AsyncMock(side_effect=session.execute))

        async def logs(kind=None, page=1):
            return (await router.get_notification_logs(kind, None, None, page, 1, db, None))['items']

        assert [row['id'] for row in await logs()] == [2]
        assert [row['id'] for row in await logs(page=2)] == [1]
        assert not await logs(kind=kinds[2])
        assert (await router.list_completions(None, None, 3, db, None))['items'] == []
        completions = await router.list_completions(None, None, None, db, None)
        assert completions['total'] == 2 and {row['id'] for row in completions['items']} == {1, 2}
        assert len(await service.get_completions(db, notification_log_id=3)) == 1


@pytest.mark.asyncio
async def test_reminder_receipts_separate_mode_target_and_business_handler(env):
    from app.performance.batch_reminders import check_reminder, reminder_scope
    from sqlalchemy.orm import Session

    project, node = SimpleNamespace(id=3, cycle_ref='c'), SimpleNamespace(id=4)
    def scope(handler, phase='p'):
        return reminder_scope(project, node, SimpleNamespace(handler_ref=handler, phase_id=phase))

    service.FeishuNotificationLog.__table__.create(env.conn)
    env.db.get_bind = lambda: env.conn
    env.conn.execute(update(IdentitySwitchSetting).values(delivery_mode='test_receiver'))
    config = await resolver.performance_notification_config(env.db, 'NOUSER', message=MessageConfig(content_template='催办'))
    async def deliver(task_id, skip):
        return await service.send_notification(config, {}, env.db, reminder=(scope('NOUSER'), skip, None),
                                               biz_type='performance_task_reminder', biz_id=str(task_id))
    assert (await deliver(1, False)).status == 'success'
    log, = env.logs
    log.id = 1
    with Session(env.conn) as session:
        session.add(log)
        session.commit()
    assert (await deliver(2, True)).errors == ['RECENTLY_REMINDED']
    assert len([path for path, _ in env.requests if path.endswith('/messages')]) == 1
    async def recent(key, receiver='ou_new_TEST', mode='test_receiver'):
        return await check_reminder(env.db, (key, True, None), {'receiver_id': receiver}, mode, 1)
    assert not await recent(scope('DISABLED'))
    assert not await recent(scope('NOUSER', 'p2'))
    assert not await recent(scope('NOUSER'), receiver='other')
    assert not await recent(scope('NOUSER'), mode='normal')
    target = {'receiver_id': 'ou_new_TEST'}
    env.conn.execute(update(service.FeishuNotificationLog).values(receiver_snapshot=[{
        **target, 'source': 'global_test_receiver', 'reminder_scope': scope('NOUSER'), 'reminder_job': '42'}]))
    assert await check_reminder(env.db, (scope('NOUSER'), False, 42), target.copy(), 'test_receiver', 3)
    assert not await check_reminder(env.db, (scope('NOUSER'), False, 43), target.copy(), 'test_receiver', 3)
    assert (await deliver(2, False)).status == 'success'
    env.conn.execute(update(IdentitySwitchSetting).values(delivery_mode='normal'))
    assert (await deliver(3, True)).status == 'success'
    log = env.logs[-1]
    log.id = 2
    with Session(env.conn) as session:
        session.add(log)
        session.commit()
    assert (await deliver(4, True)).errors == ['RECENTLY_REMINDED']
    assert not await recent(scope('DISABLED'), mode='normal')
    env.conn.execute(update(service.FeishuNotificationLog).values(created_at=datetime.now(UTC) - timedelta(hours=7)))
    assert (await deliver(4, True)).status == 'success'


async def send(env, no='NOUSER'):
    config = await resolver.performance_notification_config(env.db, no, message=MessageConfig(content_template='待办'))
    return await service.send_notification(config, {}, env.db, biz_type='performance_task_reminder', biz_id='1')


@pytest.mark.asyncio
@pytest.mark.parametrize('no', ['NOUSER', 'DISABLED'])
async def test_independent_credentials_and_delivery_without_enabled_portal_account(env, no):
    assert await resolver.deliverable_performance_employees(env.db, [no]) == {no}
    result = await send(env, no)
    assert result.status == 'success' and result.success_count == 1
    assert env.requests[-1][1]['receive_id'] == 'ou_new_' + no
    assert env.logs[0].receiver_snapshot[0]['receiver_id'] == 'ou_new_' + no
    assert all('users' not in str(call.args[0]).split('FROM')[-1] for call in env.db.execute.await_args_list)
    env.legacy.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('action', [False, True])
async def test_card_names_resolve_by_slot_not_display_name(env, action):
    from app.integrations.feishu.schemas import CardButtonConfig
    from app.performance.lifecycle_notifications import NoticePeople, body_payload

    people = NoticePeople()
    first = people.name('TEST', '同名😀')
    second = people.name('DISABLED', '同名😀')
    missing = people.name('FORMER', '历史姓名')
    body = people.render(f'名称字段：同名😀\n{first} 与 {second} 和 {missing}；{second}')
    persisted = json.loads(json.dumps(body_payload(body)))
    config = await resolver.performance_notification_config(env.db, 'NOUSER',
        message=MessageConfig(title_template='测试', content_template='{{body}}'),
        card_button=CardButtonConfig(enabled=action, text='前往创梦绩效', url='https://app.invalid/detail'))
    result = await service.send_notification(config, {'body': persisted['body']}, env.db,
        card_mentions=persisted['card_mentions'])
    assert result.status == 'success'
    request = env.requests[-1][1]
    assert request['receive_id'] == 'ou_new_NOUSER'
    card = json.loads(request['content'])
    assert card['schema'] == '2.0'
    elements = card['body']['elements']
    assert elements[0]['content'] == ('名称字段：同名😀\n<at id=ou_new_TEST></at> 与 <at id=ou_new_DISABLED></at>'
                                      ' 和 历史姓名；<at id=ou_new_DISABLED></at>')
    assert env.logs[0].rendered_content == '名称字段：同名😀\n同名😀 与 同名😀 和 历史姓名；同名😀'
    assert [payload for path, payload in env.requests if path.endswith('/batch_get_id')] == [
        {'emails': ['n@example.invalid']}, {'emails': ['tester@example.invalid']}, {'mobiles': ['+8613800000000']},
    ]
    if action:
        assert [row['tag'] for row in elements] == ['markdown', 'hr', 'button']
        assert elements[2]['text']['content'] == '前往创梦绩效'
        assert elements[2]['behaviors'] == [{'type': 'open_url', 'default_url': 'https://app.invalid/detail'}]
    else:
        assert len(elements) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('scenario', ['blocked', 'preview', 'test_receiver', 'explicit_test'])
async def test_native_card_people_do_not_escape_test_and_preview_modes(env, monkeypatch, scenario):
    if scenario in ('blocked', 'test_receiver'):
        env.conn.execute(update(IdentitySwitchSetting).values(delivery_mode=scenario))
    if scenario == 'preview':
        monkeypatch.setattr(settings, 'FEISHU_NOTIFICATION_DELIVERY_ENABLED', False)
    config = await resolver.performance_notification_config(env.db, 'NOUSER', message=MessageConfig(content_template='原姓名'))
    await service.send_notification(config, {}, env.db, is_test=scenario == 'explicit_test', card_mentions=[[0, 3, 'DISABLED']])
    if scenario in ('blocked', 'preview'):
        assert not env.requests
    else:
        lookups = [payload for path, payload in env.requests if path.endswith('/batch_get_id')]
        assert lookups == [{'emails': ['tester@example.invalid' if scenario == 'test_receiver' else 'n@example.invalid']}]
        card = json.loads(env.requests[-1][1]['content'])
        assert card['elements'][0]['text']['content'] == '原姓名'
        assert 'schema' not in card


@pytest.mark.asyncio
@pytest.mark.parametrize('conflict', ['recipient', 'other_person', 'database'])
async def test_optional_mention_conflicts_and_lookup_failure_keep_plain_delivery(env, monkeypatch, conflict):
    from sqlalchemy.exc import SQLAlchemyError

    replies = {
        'recipient': ['ou_recipient', 'ou_recipient', 'ou_recipient'],
        'other_person': ['ou_recipient', 'ou_shared', 'ou_shared'],
        'database': ['ou_recipient', 'ou_first', SQLAlchemyError('mock query failed')],
    }
    monkeypatch.setattr(service, 'resolve_performance_open_id', AsyncMock(side_effect=replies[conflict]))
    text = '甲和乙'
    config = await resolver.performance_notification_config(env.db, 'NOUSER', message=MessageConfig(content_template=text))
    result = await service.send_notification(config, {}, env.db, card_mentions=[[0, 1, 'TEST'], [2, 3, 'DISABLED']])
    assert result.status == 'success'
    sent = env.requests[-1][1]
    assert sent['receive_id'] == 'ou_recipient'
    card = json.loads(sent['content'])
    assert 'schema' not in card and card['elements'][0]['text']['content'] == text


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['blocked', 'test_receiver'])
async def test_mention_resolution_honors_new_restrictive_delivery_mode(env, monkeypatch, mode):
    resolve = service.resolve_performance_open_id

    async def change_mode_during_lookup(db, employee, client):
        result = await resolve(db, employee, client)
        if employee == 'DISABLED':
            env.conn.execute(update(IdentitySwitchSetting).values(delivery_mode=mode))
        return result

    monkeypatch.setattr(service, 'resolve_performance_open_id', change_mode_during_lookup)
    config = await resolver.performance_notification_config(env.db, 'NOUSER', message=MessageConfig(content_template='原姓名'))
    result = await service.send_notification(config, {}, env.db, card_mentions=[[0, 3, 'DISABLED']])
    assert result.status == 'skipped' and 'NOTIFICATION_PREVIEW_ONLY' in result.errors
    assert env.logs[0].result_snapshot[0]['status'] == 'preview_only'
    assert not any(path.endswith('/im/v1/messages') for path, _ in env.requests)


@pytest.mark.asyncio
@pytest.mark.parametrize('reply,expected', [({'data': {'message_id': 'msg'}}, 'accepted'), ({'data': None}, 'unknown')])
async def test_text_receipt_keeps_existing_success_response(env, monkeypatch, reply, expected):
    client = SimpleNamespace(send_text_to_user=AsyncMock(return_value=reply))
    monkeypatch.setattr(service, 'get_feishu_client', lambda: client)
    env.db.get = AsyncMock(return_value=SimpleNamespace(feishu_user_id='ou_mock', display_name='test'))
    config = NotificationConfig(receivers=[FixedUsersRule(type='fixed_users', user_ids=[2])],
                                message=MessageConfig(message_format='text', content_template='text'))
    result = await service.send_notification(config, {}, env.db)
    client.send_text_to_user.assert_awaited_once_with('ou_mock', 'text')
    assert result.status == 'success' and env.logs[0].result_snapshot[0]['delivery_state'] == expected


@pytest.mark.asyncio
async def test_generic_chat_card_does_not_trigger_with_structured_people(env, monkeypatch):
    from app.integrations.feishu.schemas import FixedChatsRule

    chat = SimpleNamespace(send_interactive_card_to_chat=AsyncMock(return_value={'data': {'message_id': 'generic'}}))
    monkeypatch.setattr(service, 'get_feishu_client', lambda: chat)
    config = NotificationConfig(receivers=[FixedChatsRule(type='fixed_chats', chat_ids=['oc_chat'])],
        message=MessageConfig(content_template='原姓名'))
    assert (await service.send_notification(config, {}, env.db, card_mentions=[[0, 3, 'DISABLED']])).ok
    assert env.requests == []
    chat_id, payload = chat.send_interactive_card_to_chat.await_args.args
    assert chat_id == 'oc_chat' and json.loads(payload)['elements'][0]['text']['content'] == '原姓名'


def test_shared_card_builder_requires_a_typed_valid_open_id_for_new_mentions():
    parts = [feishu_client.CardPerson('没有有效 ID', 'ou_bad><at id=all'), ' <at id=all></at> ',
             feishu_client.CardPerson('真实姓名', 'ou_valid_user')]
    card = json.loads(feishu_client.build_markdown_card('标题', parts))
    content = card['body']['elements'][0]['content']
    assert content.count('<at ') == 1 and '<at id=ou_valid_user></at>' in content
    assert content.startswith('没有有效 ID') and '<at id=all>' not in content
    legacy = json.loads(feishu_client.build_action_card('标题', '普通报表正文', '打开报表', 'https://app.invalid/report'))
    assert 'schema' not in legacy and legacy['elements'][2]['actions'][0]['url'] == 'https://app.invalid/report'


@pytest.mark.asyncio
@pytest.mark.parametrize('scenario', ['preview', 'blocked', 'test_only', 'missing_test_receiver', 'test_unresolvable', 'switch'])
async def test_delivery_protections_before_original_contact_lookup(env, monkeypatch, scenario):
    mode = {'test_only': 'test_receiver', 'missing_test_receiver': 'test_receiver', 'test_unresolvable': 'test_receiver', 'blocked': 'blocked'}.get(scenario, 'normal')
    env.conn.execute(update(IdentitySwitchSetting).values(delivery_mode=mode, test_receiver_user_id=1 if scenario == 'missing_test_receiver' else 2))
    if scenario == 'test_unresolvable':
        env.conn.execute(env.roster.delete().where(env.roster.c.employee_no == 'TEST'))
    if scenario == 'preview':
        monkeypatch.setattr(settings, 'FEISHU_NOTIFICATION_DELIVERY_ENABLED', False)
    record = AsyncMock(return_value=SimpleNamespace(id='run'))
    monkeypatch.setattr(switch_notifications, 'record_notification', record)
    token = current_switch.set(object() if scenario == 'switch' else None)
    try:
        result = await send(env)
    finally:
        current_switch.reset(token)
    if scenario == 'test_only':
        assert result.status == 'success' and env.requests[-1][1]['receive_id'] == 'ou_new_TEST'
        assert env.requests[1][1] == {'emails': ['tester@example.invalid']}
    else:
        assert env.requests == []
        if scenario == 'switch':
            assert record.await_args.args[2] == ['employee:NOUSER'] and result.status == 'skipped'
        elif scenario == 'preview':
            assert 'NOTIFICATION_PREVIEW_ONLY' in result.errors and result.status == 'skipped'
        elif scenario == 'test_unresolvable':
            assert result.status == 'failed'
        else:
            assert result.status == 'success'
    env.legacy.assert_not_called()


@pytest.mark.asyncio
async def test_switched_scheduler_wakeup_does_not_intercept_formal_result_notification(env, monkeypatch):
    from app.identity_switch.service import SwitchCall
    from app.integrations.feishu.models import FeishuNotificationLog
    from app.performance.lifecycle_notifications import dispatch_notifications
    from app.performance.models import PerformanceLifecycleNotification, PerformanceProject, PerformanceResultOpening
    from app.performance.notification_results import enqueue_opening
    from app.scheduler.engine import SchedulerEngine

    now = datetime.now(UTC)
    cycle = SimpleNamespace(id=1, name='周期', cycle_ref='C1', start_at=now, end_at=now + timedelta(days=1))
    target = SimpleNamespace(id=2, cycle_ref='C1', status='STARTED')
    view = SimpleNamespace(node_id='result')
    enqueue_db = SimpleNamespace(scalar=AsyncMock(side_effect=[cycle, 11]))
    await enqueue_opening(enqueue_db, target, 'NOUSER', 10, view=view)
    queue_insert = enqueue_db.scalar.await_args.args[0].compile().params
    row = SimpleNamespace(status='dispatching', **{key: queue_insert[key]
        for key in ('kind', 'recipient', 'event_key', 'payload', 'expires_at')})
    opening = SimpleNamespace(project_id=2, employee_no='NOUSER')

    def lookup(model, key, **_kwargs):
        if model is FeishuNotificationLog:
            return env.logs[key - 1]
        return {PerformanceProject: target, PerformanceResultOpening: opening}.get(model)

    def add_log(log):
        env.logs.append(log)
        log.id = len(env.logs)

    def scalar(statement):
        if statement.column_descriptions[0].get('entity') is PerformanceLifecycleNotification:
            return row
        return env.conn.scalar(statement)

    env.db.scalar = AsyncMock(side_effect=scalar)
    env.db.get = AsyncMock(side_effect=lookup)
    env.db.add = add_log
    record = AsyncMock(return_value=SimpleNamespace(id='preview'))
    monkeypatch.setattr(switch_notifications, 'record_notification', record)
    engine = SchedulerEngine(lambda: env.db)
    for method in ('_ensure_internal_jobs', 'reload_all_jobs', 'recover_project_starts'):
        monkeypatch.setattr(engine, method, AsyncMock())
    runs = asyncio.Queue()

    async def run(job_id, triggered_by):
        if job_id == 1 and row.status == 'dispatching':
            await dispatch_notifications(env.db, [11], 1)
        runs.put_nowait((job_id, current_switch.get()))

    monkeypatch.setattr(engine, 'run_job_now', run)
    await engine.start()
    try:
        engine._scheduler.add_job(engine._cron_trigger_callback, 'interval', args=[1], seconds=0.05,
                                  next_run_time=datetime.now(UTC) + timedelta(milliseconds=150))
        switch = SwitchCall('session', 8, 'TEST', 'request', 'open-result')
        token = current_switch.set(switch)
        try:
            switch_db = SimpleNamespace(scalar=AsyncMock(side_effect=[cycle, 12]))
            await enqueue_opening(switch_db, target, 'TEST', 12, view=view)
            switched_insert = switch_db.scalar.await_args.args[0].compile().params
            assert (switched_insert['kind'], switched_insert['recipient']) == ('result_opened', 'TEST')
            assert switched_insert['payload']['guard']['opening_id'] == 12
            engine.trigger_job_soon(2, require_running=True)
            assert current_switch.get() is switch
        finally:
            current_switch.reset(token)
        observed = [await asyncio.wait_for(runs.get(), timeout=3) for _ in range(3)]
    finally:
        await engine.shutdown()
        await asyncio.sleep(0)

    assert observed.count((1, None)) == 2 and (2, None) in observed, observed
    assert (row.status, row.outcome, row.notification_log_id) == ('sent', 'DELIVERED', 1)
    assert [body['receive_id'] for path, body in env.requests if path.endswith('/im/v1/messages')] == ['ou_new_NOUSER']
    record.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('switched', [False, True])
@pytest.mark.parametrize('mode,recipient', [('blocked', None), ('test_receiver', 'ou_new_TEST'), ('normal', 'ou_new_NOUSER')])
async def test_formal_performance_delivery_uses_global_mode_for_both_identities(env, monkeypatch, switched, mode, recipient):
    env.conn.execute(update(IdentitySwitchSetting).values(delivery_mode=mode))
    record = AsyncMock()
    monkeypatch.setattr(switch_notifications, 'record_notification', record)
    config = await resolver.performance_notification_config(env.db, 'NOUSER', message=MessageConfig(content_template='正式绩效通知'))
    identity = object() if switched else None
    token = current_switch.set(identity)
    try:
        await service.send_formal_performance_notification(config, {}, env.db, biz_type='performance_task_reminder', biz_id='1')
        assert current_switch.get() is identity
    finally:
        current_switch.reset(token)
    assert [body['receive_id'] for path, body in env.requests if path.endswith('/im/v1/messages')] == ([recipient] if recipient else [])
    assert env.logs[0].result_snapshot[0]['delivery_state'] == ('accepted' if mode == 'normal' else mode)
    record.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('scenario', ['no_secret', 'no_id', 'missing', 'duplicate_no', 'shared_email', 'shared_mobile', 'two_ids', 'foreign_contact', 'no_match', 'lookup_error'])
async def test_unresolved_identity_never_sends_or_uses_legacy_binding(env, monkeypatch, scenario):
    no = 'DISABLED' if scenario == 'shared_mobile' else 'NOUSER'
    if scenario in ('no_secret', 'no_id'):
        monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_APP_SECRET' if scenario == 'no_secret' else 'PERFORMANCE_FEISHU_APP_ID', '')
    elif scenario == 'missing':
        no = 'UNKNOWN'
    elif scenario in ('duplicate_no', 'shared_email', 'shared_mobile'):
        env.conn.execute(env.roster.insert().values(employee_no=no if scenario == 'duplicate_no' else 'OTHER', corporate_email='n@example.invalid', mobile_phone='+8613800000000'))
    else:
        rows = {'two_ids': [{'email': 'n@example.invalid', 'user_id': i} for i in ('ou_one', 'ou_two')],
                'foreign_contact': [{'email': 'other@example.invalid', 'user_id': 'ou_other'}]}.get(scenario, [])
        monkeypatch.setattr(feishu_client.FeishuClient, 'resolve_user_ids', AsyncMock(return_value={'data': {'user_list': rows}},
                            side_effect=feishu_client.FeishuClientError('sensitive API detail') if scenario == 'lookup_error' else None))
    result = await send(env, no)
    assert result.status == 'failed' and result.failed_count == 1 and env.requests == []
    assert result.errors[0].startswith('PERFORMANCE_FEISHU_') and 'sensitive' not in str(env.logs[0].result_snapshot)
    env.legacy.assert_not_called()


@pytest.mark.asyncio
async def test_new_app_id_must_not_equal_portal_app_id(env, monkeypatch):
    monkeypatch.setattr(settings, 'FEISHU_APP_ID', 'perf')
    result = await send(env)
    assert result.status == 'failed' and result.errors == ['PERFORMANCE_FEISHU_APP_NOT_INDEPENDENT']
    assert env.requests == []
    env.legacy.assert_not_called()


@pytest.mark.asyncio
async def test_nonperformance_and_generic_request_cannot_select_new_robot(env, monkeypatch):
    legacy = SimpleNamespace(send_interactive_card_to_user=AsyncMock(return_value={'data': {'message_id': 'legacy'}}))
    monkeypatch.setattr(service, 'get_feishu_client', lambda: legacy)
    env.db.get = AsyncMock(return_value=SimpleNamespace(feishu_user_id='ou_old_TEST', display_name='TEST'))
    config = NotificationConfig(receivers=[FixedUsersRule(type='fixed_users', user_ids=[2])], message=MessageConfig(content_template='message'))
    for biz in ('report', 'performance_task_reminder'):
        assert (await service.send_notification(config, {}, env.db, biz_type=biz)).status == 'success'
    assert env.requests == [] and legacy.send_interactive_card_to_user.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize('live_status', ['离职', '已离职', '', None, '未知'])
async def test_live_roster_blocks_former_or_unverified_employee_before_any_feishu_call(env, live_status):
    assert await resolver.deliverable_performance_employees(env.db, ['NOUSER']) == {'NOUSER'}
    config = await resolver.performance_notification_config(env.db, 'NOUSER', message=MessageConfig(content_template='冻结项目提醒'))
    env.conn.execute(env.roster.update().where(env.roster.c.employee_no == 'NOUSER').values(employment_status=live_status))
    assert await resolver.deliverable_performance_employees(env.db, ['NOUSER']) == set()
    result = await service.send_notification(config, {}, env.db, biz_type='performance_task_reminder')
    assert result.status == 'failed' and result.errors == ['PERFORMANCE_FEISHU_ACTIVE_EMPLOYEE_UNRESOLVED']
    assert env.requests == []
    env.legacy.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('stored,echoed', [('13800000000', '+8613800000000'), ('+8613800000000', '13800000000')])
@pytest.mark.parametrize('reverse', [True, False])
async def test_phone_round_trip_normalizes_and_never_uses_result_order(env, monkeypatch, stored, echoed, reverse):
    env.conn.execute(env.roster.update().where(env.roster.c.employee_no == 'DISABLED').values(mobile_phone=stored, corporate_email='employee@example.invalid'))
    rows = [{'email': 'employee@example.invalid'}, {'mobile': echoed, 'user_id': 'ou_new_DISABLED'}]
    lookup = AsyncMock(return_value={'data': {'user_list': rows[::-1] if reverse else rows}})
    monkeypatch.setattr(feishu_client.FeishuClient, 'resolve_user_ids', lookup)
    result = await send(env, 'DISABLED')
    lookup.assert_awaited_once_with({'emails': ['employee@example.invalid'], 'mobiles': ['+8613800000000']})
    assert result.status == 'success' and env.requests[-1][1]['receive_id'] == 'ou_new_DISABLED'


@pytest.mark.asyncio
async def test_revoked_calibrator_receives_via_new_robot(env):
    from app.performance.calibration_service import notify_revoked_calibrators
    env.db.commit, env.db.rollback = AsyncMock(), AsyncMock()
    results = await notify_revoked_calibrators(env.db, SimpleNamespace(id=1), ['DISABLED', 'NOUSER'], actor_name='管理员甲', cycle_id=73)
    assert [r['status'] for r in results] == ['success', 'success']
    messages = [body for path, body in env.requests if path.endswith('/messages')]
    assert [body['receive_id'] for body in messages] == ['ou_new_DISABLED', 'ou_new_NOUSER']
    for message in messages:
        card = json.loads(message['content'])
        assert card['header']['title']['content'] == '校准任务已被删除'
        assert card['elements'][0]['text']['content'] == '管理员甲 删除了你的校准任务，你无需再完成该任务，但已修改的绩效结果仍然生效。'
        button, = card['elements'][-1]['actions']
        assert button['text']['content'] == '前往创梦绩效'
        url = urlsplit(button['url'])
        assert url.path == '/performance/feishu/entry'
        assert parse_qs(url.query)['redirect'] == ['/performance/workbench?cycle_id=73']


@pytest.mark.asyncio
async def test_contactable_employee_outside_task_snapshot_is_not_a_reminder_target(env):
    from sqlalchemy import literal, select
    config = await resolver.performance_notification_config(env.db, 'NOUSER', snapshot_people=select(literal('NOUSER')).where(False),
                                                           message=MessageConfig(content_template='任务提醒'))
    assert config is None and env.requests == []


def test_task_links_use_employee_entry_only_for_new_robot(env, monkeypatch):
    from app.performance.lifecycle_notifications import performance_notice_url, review_menu_path
    path = review_menu_path(7, 9, 'self-review')
    assert path == '/performance/review?cycle_id=7&project_id=9&node=self-review'
    parts = urlsplit(performance_notice_url(path))
    assert parts.path == '/performance/feishu/entry' and parse_qs(parts.query)['redirect'] == [path]
    monkeypatch.setattr(settings, 'PERFORMANCE_FEISHU_ENABLED', False)
    assert performance_notice_url(path) == settings.PUBLIC_BASE_URL + path
