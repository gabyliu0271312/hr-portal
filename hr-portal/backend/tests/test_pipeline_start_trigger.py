import pytest
from types import SimpleNamespace

from app.ucp.pipeline_engine import (
    PipelineContext,
    _evaluate_route_condition,
    _execute_approval_step,
    _execute_branch_step,
    _execute_start_trigger_step,
    _should_execute_graph_step,
)
from app.ucp.pipeline_node_catalog import NODE_CATALOG, canonical_node_label, node_type_metadata
from app.ucp.pipeline_template import PipelineTemplateError, topologically_sort_nodes, validate_graph


def _start_node(**config):
    return {
        "id": "start_trigger",
        "type": "START_TRIGGER",
        "x": 0,
        "y": 120,
        "label": "Trigger start",
        "config": {
            "mode": "OR",
            "trigger_types": ["WEBHOOK", "SCHEDULE", "MANUAL"],
            "management_path": "/ucp/events/triggers",
            **config,
        },
    }


def _approval_node():
    return {
        "id": "approval",
        "type": "APPROVAL",
        "x": 300,
        "y": 120,
        "label": "Approval",
        "config": {},
    }


def test_start_trigger_graph_accepts_one_start_without_incoming_edge():
    nodes, edges = validate_graph(
        [_start_node(), _approval_node()],
        [{"from": "start_trigger", "to": "approval"}],
    )

    assert nodes[0]["type"] == "START_TRIGGER"
    assert edges == [{"from": "start_trigger", "to": "approval", "condition": ""}]


@pytest.mark.parametrize(
    ("nodes", "edges", "message"),
    [
        ([_approval_node()], [], "exactly one START_TRIGGER"),
        ([_start_node(), {**_start_node(), "id": "second_start"}], [], "exactly one START_TRIGGER"),
        ([_start_node(), _approval_node()], [{"from": "approval", "to": "start_trigger"}], "cannot have incoming"),
        ([_start_node(secret="not-allowed"), _approval_node()], [], "may only contain"),
    ],
)
def test_start_trigger_graph_rejects_invalid_start_contract(nodes, edges, message):
    with pytest.raises(PipelineTemplateError, match=message):
        validate_graph(nodes, edges)


def test_start_trigger_execution_preserves_trigger_context():
    context = PipelineContext("trace-1", "run-1")
    context.set("trigger", {"event_id": "evt-1"})

    result = _execute_start_trigger_step(
        {"mode": "OR", "trigger_types": ["WEBHOOK"]}, context
    )

    assert result == {
        "status": "success",
        "mode": "OR",
        "trigger_types": ["WEBHOOK"],
        "trigger_context_present": True,
    }
    assert context.get("trigger") == {"event_id": "evt-1"}


def test_node_catalog_exposes_the_draggable_start_trigger_and_executable_types():
    palette = node_type_metadata(palette_only=True)

    assert {item["type"] for item in palette} == set(NODE_CATALOG)
    assert len(NODE_CATALOG["START_TRIGGER"]["label"]) == 4
    assert NODE_CATALOG["START_TRIGGER"]["locked"] is False
    assert all(item["code"].startswith("N") and len(item["label"]) == 4 for item in palette)


@pytest.mark.asyncio
async def test_master_target_only_accepts_approved_direct_map(monkeypatch):
    from fastapi import HTTPException
    from app.ucp import master_target as target
    from app.ucp.pipeline_engine import _is_dry_run_side_effect

    async def approved(*args, **kwargs):
        return (dict(entity_id=1, revision=2, form_key='people_roster', key_field_id=7,
                     fields=[dict(id=7, source_field='no', required=True)]),
                'grant', SimpleNamespace(system_id=1, adapter_code='report'), 'identity')

    monkeypatch.setattr(target, 'target_for', approved)
    origin = dict(system_id=1, resource_id=2, data_object_id=3)
    dest = dict(input_key='${pull.result.data}', entity_id=1, revision=2, form_key='people_roster',
                field_map={'7': 'no'}, write_mode='incremental_upsert')
    nodes = [_start_node(), dict(id='pull', type='CONNECTOR', config=origin),
             dict(id='target', type=target.SINK, config=dest)]
    edges = [{'from': 'start_trigger', 'to': 'pull'}, {'from': 'pull', 'to': 'target'}]
    assert _is_dry_run_side_effect(nodes[-1])
    assert await target.validate_target(None, nodes, edges, None) == ('grant', 'identity', 7)
    for patch in [dict(write_mode='append'), dict(write_mode='period_full_snapshot'), dict(revision=1),
                  dict(field_map={}), dict(field_map={'7': 'name'}), dict(field_map={'7': 'no', '8': 'note'}),
                  dict(primary_key='name'), dict(writer='internal'), dict(input_key='${event.records}')]:
        nodes[-1]['config'] = {**dest, **patch}
        with pytest.raises(HTTPException):
            await target.validate_target(None, nodes, edges, None)
    nodes[-1]['config'] = dest
    for patch in [dict(type='TRANSFORM'), dict(params={'report_id': 'other'}), dict(service_account_code='admin')]:
        nodes[1]['config'] = {**origin, **patch}
        with pytest.raises(HTTPException):
            await target.validate_target(None, nodes, edges, None)


@pytest.fixture
def match_directory():
    from app.ucp.master_match import Directory
    fields = [SimpleNamespace(id=i, field_code=code, display_name=name, data_type=kind, entity_id=owner,
                              is_active=True, value_domain=None, business_definition=name, relation=None)
              for i, code, name, kind, owner in [
                  (1, 'employee_no', '工号', 'string', 1), (2, 'full_name', '姓名', 'string', 1),
                  (3, 'cn_name', '中文姓名', 'string', 1), (4, 'org_name', '名称', 'string', 2),
                  (5, 'label', '名称', 'string', 1), (6, 'secret', '敏感项', 'string', 1),
                  (7, 'location', '工作地', 'enum', 1), (8, 'org_unit_code', '组织编码', 'string', 2),
                  (9, 'org_unit_name', '组织名称', 'string', 2), (10, 'boss', '直属上级', 'relation', 1),
                  (11, 'dotted', '虚线上级', 'relation', 1), (12, 'hrbp', '组织HRBP', 'relation', 2)]]
    for f in fields[-3:]:
        f.relation, f.match_field_id = {'match_field_id': 1}, 1
    return Directory(fields, {f.id: dict(role='派生只读' if f.entity_id == 2 else '自有属性', applied=f.id < 3)
                              for f in fields if f.id != 6}, {1: SimpleNamespace(entity_code='person'),
                              2: SimpleNamespace(entity_code='org_unit')},
                     dict(entity_id=1, fields=[dict(id=1, source_field='uuid', required=True)]))


@pytest.mark.parametrize('name,code,kind,expected', [
    (' 工号 ', 'staff_no', 'string', (1, 'auto')), ('工号', 'full_name', 'string', (None, 'pending')),
    ('工号', 'uuid', 'number', (None, 'pending')), ('中文姓名', 'uuid', 'string', (3, 'auto')),
    ('名称', 'label', 'string', (None, 'pending')), ('工作地', 'uuid', 'string', (None, 'pending')),
    ('部门编码', 'uuid', 'string', (None, 'pending')), ('其它', 'uuid', 'string', (None, 'missing')),
    ('直属上级', 'uuid', 'string', (10, 'auto')), ('虚线上级', 'uuid', 'string', (11, 'auto')),
    ('组织ＨＲＢＰ', 'uuid', 'string', (12, 'auto')),
])
def test_master_match_identity_and_conflicts(match_directory, name, code, kind, expected):
    fid, _, status, _ = match_directory.suggest(dict(name=name, code=code, data_type=kind))
    assert (fid, status) == expected


@pytest.mark.parametrize('change,status', [
    ({}, 200), ({'field_code': 'full_name'}, 409), ({'field_name': ' 姓名 '}, 409),
    ({'field_code': 'hire_days'}, 409), ({'field_name': '入职天数'}, 409),
    ({'field_code': 'Invalid-Code'}, 422), ({'business_definition': ' '}, 422),
    ({'source_id': 'a'}, 409), ({'source_id': 'fake'}, 409),
    ({'field_name': '员工工号'}, 422), ({'business_definition': '工资'}, 422),
    ({'field_code': 'org_unit_name', 'data_type': 'string'}, 422),
])
def test_master_create_direct_definitions(change, status):
    from fastapi import HTTPException
    from app.ucp.master_create import CreateBatch, _definitions, _suggest
    source = dict(source_id='a', code='a', name='入职天数', data_type='number')
    second = dict(source, source_id='b', code='b', name='专属席位')
    assert _suggest(source)['field_code'] == 'hire_days' and not _suggest(second)['field_code']
    item = {**_suggest(second), 'field_code': 'seat_no', **change}
    batch = CreateBatch(match_state={}, entity_id=1, expected_revision=2, group_id=1,
                        category_ids=[], items=[_suggest(source), item])
    args = (batch, dict(system_id=1, resource_id=2, data_object_id=3), {'a': source, 'b': second},
            SimpleNamespace(id=1, entity_code='person'), [], ({'姓名'}, {'full_name'}))
    if status == 200:
        first, last = _definitions(*args)
        assert first[1] != last[1] and last[0].field_code == 'seat_no'
        assert last[0].entity_id == last[0].group_id == 1
    else:
        with pytest.raises(HTTPException) as exc:
            _definitions(*args)
        assert exc.value.status_code == status and '第 2 项' in exc.value.detail


def test_master_match_manual_drift_and_narrowing(match_directory):
    from fastapi import HTTPException
    from app.ucp.master_match import _resolve, _sign, _verify
    key = dict(source_id='uuid', code='uuid', name='工号', data_type='string')
    label = dict(key, source_id='a', code='a', name='名称')
    confirm = dict(action='confirm', source_id='a', target_id=4)
    rows, saved, mapping = _resolve(match_directory, [key, label], {}, 8, confirm, None)
    assert mapping == {'1': 'uuid'} and not rows[1]['writable']
    assert saved['a']['confirmed_by'] == 8 and saved['a']['entity_id'] == 2
    rows, reopened, mapping = _resolve(match_directory, [label, key, dict(label, source_id='b', code='b', name='新增')], saved, 9, None, None)
    assert reopened['a'] == saved['a'] and rows[-1]['status'] == 'missing'
    for changed in (dict(label, name='改名'), dict(label, data_type='number'), dict(label, source_id='replacement')):
        rows, entries, _ = _resolve(match_directory, [changed], saved, 9, None, None)
        assert entries['a']['status'] == 'invalid' and not any(row['included'] for row in rows)
    assert match_directory.suggest(dict(key, name='敏感项')) is None
    for decision in (dict(confirm, target_id=6), dict(confirm, action='include')):
        with pytest.raises(HTTPException):
            _resolve(match_directory, [key, label], saved, 9, decision, None)
    proof = _sign(saved)
    saved['a']['target_id'] = 1
    with pytest.raises(HTTPException):
        _verify(dict(data=saved, proof=proof))


def test_graph_order_follows_edges_not_node_array_order():
    nodes = [_start_node(), {**_approval_node(), "id": "second"}, {**_approval_node(), "id": "first"}]
    edges = [
        {"from": "start_trigger", "to": "first"},
        {"from": "first", "to": "second"},
    ]
    normalized_nodes, normalized_edges = validate_graph(nodes, edges)

    assert [node["id"] for node in topologically_sort_nodes(normalized_nodes, normalized_edges)] == [
        "start_trigger", "first", "second",
    ]


def test_graph_rejects_disconnected_node():
    with pytest.raises(PipelineTemplateError, match="reachable"):
        validate_graph([_start_node(), _approval_node()], [])


def test_legacy_node_label_is_preserved_as_alias_but_type_name_is_canonical():
    nodes, _ = validate_graph(
        [
            {**_start_node(), "label": "Trigger start"},
            {**_approval_node(), "label": "??????"},
        ],
        [{"from": "start_trigger", "to": "approval"}],
    )

    assert nodes[0]["label"] == canonical_node_label("START_TRIGGER")
    assert nodes[0]["config"]["business_alias"] == "Trigger start"
    assert nodes[1]["label"] == canonical_node_label("APPROVAL")
    assert nodes[1]["config"]["business_alias"] == "??????"


def _branch_node():
    return {
        "id": "branch",
        "type": "BRANCH",
        "x": 160,
        "y": 120,
        "label": "Branch",
        "config": {
            "condition_ast": {"version": 1, "mode": "ALL", "rules": [{"left_field_id": "is_employee_offboarded", "operator": "EQ", "right": True}]},
            "condition_field_catalog": [{"field_id": "is_employee_offboarded", "type": "boolean"}],
        },
    }


def test_branch_graph_requires_explicit_true_and_false_routes():
    nodes = [_start_node(), _branch_node(), _approval_node(), {**_approval_node(), "id": "false_target"}]
    edges = [
        {"from": "start_trigger", "to": "branch"},
        {"from": "branch", "to": "approval", "condition": "BRANCH_TRUE:branch"},
        {"from": "branch", "to": "false_target", "condition": "BRANCH_FALSE:branch"},
    ]

    assert validate_graph(nodes, edges)[1] == [
        {"from": "start_trigger", "to": "branch", "condition": ""},
        *edges[1:],
    ]

    edges[2]["condition"] = ""
    with pytest.raises(PipelineTemplateError, match="true and false conditional"):
        validate_graph(nodes, edges)


@pytest.mark.asyncio
async def test_graph_branch_uses_edge_routes_and_safe_context_access():
    context = PipelineContext("trace-1", "run-1")
    context.set("trigger", {"is_employee_offboarded": True})
    context.set("is_employee_offboarded", True)

    assert _should_execute_graph_step({"_incoming_edges": []}, context)

    result = await _execute_branch_step(
        {"step_id": "branch", **_branch_node()["config"], "_graph_routing": True},
        context,
        object(),
    )
    context.set("branch", result)

    assert result["branch_taken"] == "true_branch"
    assert _should_execute_graph_step(
        {"_incoming_edges": [{"from": "branch", "condition": "BRANCH_TRUE:branch"}]},
        context,
    )
    assert not _should_execute_graph_step(
        {"_incoming_edges": [{"from": "branch", "condition": "BRANCH_FALSE:branch"}]},
        context,
    )
    assert not _evaluate_route_condition("ctx.__class__", context)


@pytest.mark.asyncio
async def test_approval_without_approvers_fails_closed():
    with pytest.raises(RuntimeError, match="requires at least one approver"):
        await _execute_approval_step({}, PipelineContext("trace-1", "run-1"), object(), "trace-1", "run-1")


@pytest.mark.asyncio
async def test_approval_creates_request_and_returns_waiting_state(monkeypatch):
    from app.ucp import approval_service

    captured = {}

    async def submit_request(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id=42, request_code="APR-TEST")

    monkeypatch.setattr(approval_service, "submit_request", submit_request)

    result = await _execute_approval_step(
        {"step_id": "approval", "approvers": [{"user_id": "u-1", "user_name": "Approver"}]},
        PipelineContext("trace-1", "run-1"),
        object(),
        "trace-1",
        "run-1",
    )

    assert result["status"] == "waiting_approval"
    assert result["approval_id"] == 42
    assert captured["pipeline_run_id"] == "run-1"


@pytest.mark.asyncio
async def test_approved_pipeline_resumes_after_waiting_step(monkeypatch):
    from app.ucp import pipeline_engine

    execution = SimpleNamespace(
        pipeline_run_id="run-1",
        pipeline_code="OFFBOARDING",
        trace_id="trace-1",
        status="WAITING_APPROVAL",
        success_steps=2,
        failed_steps=0,
    )

    class Result:
        def scalar_one_or_none(self):
            return execution

    class Session:
        async def execute(self, _statement):
            return Result()

    captured = {}

    async def execute_pipeline(*args, **kwargs):
        captured.update(kwargs)
        captured["pipeline_code"] = args[0]
        return SimpleNamespace(status="SUCCESS", error_message=None)

    monkeypatch.setattr(pipeline_engine, "execute_pipeline", execute_pipeline)
    request = SimpleNamespace(
        business_type="pipeline_step",
        action_payload={
            "pipeline_run_id": "run-1",
            "pipeline_code": "OFFBOARDING",
            "trigger_payload": {"employee_id": "E-1"},
            "step_config": {"step_id": "approval"},
        },
    )

    await pipeline_engine.resume_pipeline_after_approval(Session(), request)

    assert captured["pipeline_code"] == "OFFBOARDING"
    assert captured["existing_execution"] is execution
    assert captured["resume_after_step_id"] == "approval"
