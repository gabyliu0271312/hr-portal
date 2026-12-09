from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException, status
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.db import get_session
from app.performance.auth_context import PerformanceAccessContext
from app.performance.template_workflow_service import (
    TemplateWorkflowValidationError,
    default_workflow_nodes,
    normalize_workflow_nodes,
)
from app.performance.executor_config import normalize_executor_config, project_legacy_executor_fields
from app.performance.models import PerformanceTemplate, PerformanceTemplateWorkflow
from app.performance import templates_router
from app.performance.templates_router import WorkflowNode, WorkflowUpdate


def _evaluation(
    node_id: str,
    executor_label: str,
    *,
    allow: bool = False,
    scope: str = "ALL",
    invite_types: list[str] | None = None,
    require_previous: bool = False,
):
    return {
        "node_id": node_id,
        "node_type": "evaluation",
        "name": node_id,
        "description": "",
        "order": 99,
        "executor_types": [],
        "executor_label": executor_label,
        "evaluation_type": "MULTI" if executor_label == "360°评估人" else "SINGLE",
        "include_final_result": False,
        "system": False,
        "allow_invite_other_executors": allow,
        "invite_executor_scope": scope,
        "invite_executor_types": invite_types or [],
        "require_previous_node_completion": require_previous,
    }


def test_reconsideration_settings_round_trip_independent_of_calibration():
    nodes = default_workflow_nodes()
    nodes.append({
        "node_id": "appeal", "node_type": "result_reconsideration", "name": "结果复议处理",
        "order": 3, "executor_types": ["HRBP"], "executor_label": "复议处理人",
        "calibration_settings": {"rating": {"items": {"grade": {"allowModify": False, "hideName": True}}}},
    })
    normalized = normalize_workflow_nodes(nodes)
    settings = normalized[-1]["calibration_settings"]
    assert settings == nodes[-1]["calibration_settings"]
    assert WorkflowNode.model_validate(normalized[-1]).calibration_settings["rating"].items["grade"].allowModify is False
    settings["rating"]["items"]["grade"]["allowModify"] = True
    assert nodes[-1]["calibration_settings"]["rating"]["items"]["grade"]["allowModify"] is False


def test_workflow_contract_defaults_new_invitation_fields():
    payload = WorkflowNode.model_validate(default_workflow_nodes()[0])
    result_view = WorkflowNode.model_validate(default_workflow_nodes()[1])

    assert payload.allow_invite_other_executors is False
    assert payload.invite_executor_scope == "ALL"
    assert payload.invite_executor_types == []
    assert payload.require_previous_node_completion is False
    assert payload.calibration_reason_enabled is False
    assert payload.calibration_reason_required is False
    assert payload.subject_confirm_required is False
    assert result_view.subject_confirm_required is False
    assert WorkflowUpdate(nodes=[payload]).nodes[0].node_id == "evaluation-1"


def test_content_library_preserves_same_name_and_repairs_id_collision():
    from app.performance.template_workflow_service import normalize_content_library

    contents = [
        {"content_id": "duplicate", "type": "work_summary", "name": "同名", "description": "", "items": []},
        {"content_id": "duplicate", "type": "work_summary", "name": "同名", "description": "", "items": []},
    ]

    normalized = normalize_content_library(contents)

    assert len(normalized) == 2
    assert len({content["content_id"] for content in normalized}) == 2
    assert [content["name"] for content in normalized] == ["同名", "同名"]



def test_workflow_content_survives_canonical_normalization():
    content = {
        "id": "work-summary-1",
        "type": "work_summary",
        "name": "工作总结",
        "description": "本周产出",
        "items": [{"id": "item-1", "label": "填写题名称", "hint": "提示", "richText": ""}],
    }
    node = _evaluation("evaluation-1", "实线上级")
    node["content"] = [content]

    normalized = normalize_workflow_nodes([node])

    assert normalized[0]["content"] == [content]
    assert WorkflowNode.model_validate(normalized[0]).content == [content]



def test_normalization_deduplicates_candidates_and_removes_stale_roles():
    nodes = [
        _evaluation(
            "360-1",
            "360°评估人",
            allow=True,
            scope="PARTIAL",
            invite_types=["实线上级", "实线上级", "已删除角色"],
        ),
        _evaluation("manager-1", "实线上级"),
    ]

    normalized = normalize_workflow_nodes(nodes)

    assert normalized[0]["order"] == 1
    assert normalized[0]["invite_executor_types"] == ["实线上级"]


def test_single_partial_360_node_requires_a_role():
    with pytest.raises(TemplateWorkflowValidationError, match="请选择允许邀请的执行人角色") as exc:
        normalize_workflow_nodes([
            _evaluation("360-1", "360°评估人", allow=True, scope="PARTIAL")
        ])

    assert exc.value.node_id == "360-1"


def test_two_empty_partial_360_nodes_report_only_the_first():
    with pytest.raises(TemplateWorkflowValidationError) as exc:
        normalize_workflow_nodes([
            _evaluation("360-1", "360°评估人", allow=True, scope="PARTIAL"),
            _evaluation("360-2", "360°评估人", allow=True, scope="PARTIAL"),
        ])

    assert exc.value.node_id == "360-1"


def test_one_valid_360_node_allows_another_partial_node_to_remain_empty():
    normalized = normalize_workflow_nodes([
        _evaluation("360-1", "360°评估人", allow=True, scope="PARTIAL"),
        _evaluation("360-2", "360°评估人", allow=True, scope="ALL"),
    ])

    assert normalized[0]["invite_executor_types"] == []


def test_one_selected_partial_role_allows_another_partial_node_to_remain_empty():
    normalized = normalize_workflow_nodes([
        _evaluation("360-1", "360°评估人", allow=True, scope="PARTIAL"),
        _evaluation(
            "360-2",
            "360°评估人",
            allow=True,
            scope="PARTIAL",
            invite_types=["360°评估人"],
        ),
    ])

    assert normalized[0]["invite_executor_types"] == []
    assert normalized[1]["invite_executor_types"] == ["360°评估人"]


def test_switching_executor_keeps_node_scoped_invitation_configuration():
    node = _evaluation(
        "evaluation-1",
        "被评估人",
        allow=True,
        scope="PARTIAL",
        invite_types=["实线上级"],
    )
    normalized = normalize_workflow_nodes([node, _evaluation("manager-1", "实线上级")])

    assert normalized[0]["allow_invite_other_executors"] is True
    assert normalized[0]["invite_executor_scope"] == "PARTIAL"
    assert normalized[0]["invite_executor_types"] == ["实线上级"]


def test_360_invitation_uses_fixed_subject_executor_and_previous_requirement_only_after_first_node():
    first = {
        "node_id": "invite-1", "node_type": "reviewer_360_invite", "name": "invite-1", "description": "", "order": 1,
        "executor_types": ["DIRECT_MANAGER"], "executor_label": "实线上级", "evaluation_type": None,
        "include_final_result": False, "system": False, "allow_invite_other_executors": False,
        "invite_executor_scope": "ALL", "invite_executor_types": [], "require_previous_node_completion": True,
    }
    second = {**first, "node_id": "invite-2", "order": 2}

    normalized = normalize_workflow_nodes([first, _evaluation("evaluation-1", "实线上级"), second])

    assert normalized[0]["executor_label"] == "被评估人"
    assert normalized[0]["executor_types"] == ["SUBJECT"]
    assert normalized[0]["require_previous_node_completion"] is False
    assert normalized[2]["executor_label"] == "被评估人"
    assert normalized[2]["executor_types"] == ["SUBJECT"]
    assert normalized[2]["require_previous_node_completion"] is True


def test_non_360_nodes_cannot_retain_previous_requirement():
    normalized = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级", require_previous=True)])

    assert normalized[0]["require_previous_node_completion"] is False
    assert normalized[0]["calibration_reason_enabled"] is False
    assert normalized[0]["calibration_reason_required"] is False


def test_result_view_subject_confirmation_defaults_off_and_is_scoped_to_result_view():
    result_view = {
        "node_id": "result-view-1", "node_type": "result_view", "name": "结果查看", "description": "", "order": 2,
        "executor_types": ["DIRECT_MANAGER"], "executor_label": "实线上级", "evaluation_type": None,
        "include_final_result": False, "system": True, "subject_confirm_required": True,
        "allow_invite_other_executors": False, "invite_executor_scope": "ALL", "invite_executor_types": [],
        "require_previous_node_completion": False,
    }
    evaluation = _evaluation("evaluation-1", "实线上级")

    normalized = normalize_workflow_nodes([evaluation, result_view])

    assert normalized[1]["executor_label"] == "被评估人"
    assert normalized[1]["executor_types"] == ["SUBJECT"]
    assert normalized[1]["subject_confirm_required"] is True
    assert normalized[0]["subject_confirm_required"] is False


def test_360_confirmation_reuses_manager_executor_contract_and_limits_real_line_levels():
    confirmation = {
        "node_id": "confirm-1", "node_type": "reviewer_360_confirm", "name": "confirm-1", "description": "", "order": 2,
        "executor_types": ["DIRECT_MANAGER", "LEVEL_1_MANAGER", "LEVEL_2_MANAGER", "LEVEL_3_MANAGER_PLUS", "LEVEL_2_MANAGER"],
        "executor_label": "不支持的执行人", "evaluation_type": None, "include_final_result": False, "system": False,
        "allow_invite_other_executors": False, "invite_executor_scope": "ALL", "invite_executor_types": [],
        "require_previous_node_completion": False,
    }

    normalized = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级"), confirmation])

    assert normalized[1]["executor_label"] == "实线上级"
    assert normalized[1]["executor_types"] == ["DIRECT_MANAGER", "LEVEL_1_MANAGER", "LEVEL_2_MANAGER"]


def test_360_confirmation_preserves_virtual_manager_and_defaults_empty_real_line_to_direct_manager():
    base = {
        "node_id": "confirm-1", "node_type": "reviewer_360_confirm", "name": "confirm-1", "description": "", "order": 2,
        "executor_types": [], "executor_label": "虚线上级", "evaluation_type": None, "include_final_result": False,
        "system": False, "allow_invite_other_executors": False, "invite_executor_scope": "ALL",
        "invite_executor_types": [], "require_previous_node_completion": False,
    }

    virtual = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级"), base])[1]
    real = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级"), {**base, "executor_label": "实线上级"}])[1]

    assert virtual["executor_label"] == "虚线上级"
    assert virtual["executor_types"] == ["VIRTUAL_LINE_MANAGER"]
    assert real["executor_types"] == ["DIRECT_MANAGER"]


def test_calibration_executor_is_a_project_configured_placeholder_for_template_api():
    calibration = {
        "node_id": "calibration-1", "node_type": "calibration", "name": "calibration-1", "description": "", "order": 2,
        "executor_types": ["DIRECT_MANAGER", "PROJECT_CONFIGURED"], "executor_label": "旧执行人", "evaluation_type": None,
        "include_final_result": False, "system": False, "allow_invite_other_executors": False,
        "invite_executor_scope": "ALL", "invite_executor_types": [], "require_previous_node_completion": False,
    }

    normalized = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级"), calibration])

    assert normalized[1]["executor_label"] == "在项目配置时指定"
    assert normalized[1]["executor_types"] == ["PROJECT_CONFIGURED"]
    assert normalized[1]["calibration_reason_enabled"] is True
    assert normalized[1]["calibration_reason_required"] is False


def test_calibration_reason_settings_round_trip_and_clear_required_when_disabled():
    calibration = {
        "node_id": "calibration-1", "node_type": "calibration", "name": "calibration-1", "description": "", "order": 2,
        "executor_types": ["PROJECT_CONFIGURED"], "executor_label": "在项目配置时指定", "evaluation_type": None,
        "include_final_result": False, "system": False, "allow_invite_other_executors": False,
        "invite_executor_scope": "ALL", "invite_executor_types": [], "require_previous_node_completion": False,
        "calibration_reason_enabled": True, "calibration_reason_required": True,
    }

    enabled = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级"), calibration])[1]
    disabled = normalize_workflow_nodes([
        _evaluation("evaluation-1", "实线上级"),
        {**calibration, "calibration_reason_enabled": False},
    ])[1]

    assert enabled["calibration_reason_enabled"] is True
    assert enabled["calibration_reason_required"] is True
    assert disabled["calibration_reason_enabled"] is False
    assert disabled["calibration_reason_required"] is False


def test_migration_is_based_on_current_single_head_and_is_reversible():
    migration = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0205_performance_template_workflows.py"
    ).read_text(encoding="utf-8")

    assert 'down_revision = "0204_remove_merge_key_mapping_source_dimension"' in migration
    assert 'op.create_table(\n        "performance_template_workflows"' in migration
    assert 'op.drop_table("performance_template_workflows")' in migration
    assert "'[]'::jsonb" in migration


@pytest.mark.asyncio
async def test_service_save_writes_workflow_and_audit_in_one_commit(monkeypatch):
    from app.performance.template_workflow_service import PerformanceTemplateWorkflowService

    class FakeDb:
        def __init__(self):
            self.added = []
            self.commits = 0

        def add(self, value):
            self.added.append(value)

        async def commit(self):
            self.commits += 1

        async def execute(self, _statement):
            return SimpleNamespace()

        async def scalar(self, _statement):
            return 0

        async def refresh(self, _value):
            return None

    db = FakeDb()
    service = PerformanceTemplateWorkflowService(db)

    async def no_record(_template_id):
        return None

    monkeypatch.setattr(service, "get_record", no_record)
    record = await service.save_nodes(
        77,
        [{**_evaluation("evaluation-1", "实线上级"), "include_final_result": True}],
        actor_type="PORTAL_USER",
        actor_ref="9",
    )

    assert record.template_id == 77
    assert record.nodes[0]["executor_label"] == "实线上级"
    assert db.commits == 1
    assert len(db.added) == 2
    audit = next(value for value in db.added if value is not record)
    assert audit.subject_type == "PERFORMANCE_TEMPLATE"
    assert audit.subject_ref == "77"


@pytest.mark.asyncio
async def test_service_rejects_zero_or_multiple_final_result_nodes_before_writing():
    from app.performance.template_workflow_service import PerformanceTemplateWorkflowService

    class FakeDb:
        def add(self, _value):
            raise AssertionError("invalid workflow must not write")

    service = PerformanceTemplateWorkflowService(FakeDb())
    for nodes in (
        [_evaluation("evaluation-1", "实线上级")],
        [
            {**_evaluation("evaluation-1", "实线上级"), "include_final_result": True},
            {**_evaluation("evaluation-2", "实线上级"), "include_final_result": True},
        ],
    ):
        with pytest.raises(TemplateWorkflowValidationError, match="请且仅请选择一个环节作为最终结果"):
            await service.save_nodes(77, nodes, actor_type="PORTAL_USER", actor_ref="9")


@pytest.mark.asyncio
@pytest.mark.parametrize('source_type', ['reviewer_360_invite', 'reviewer_360_confirm', 'result_view', 'missing', 'self'])
async def test_service_rejects_invalid_reference_source_before_writing(workflow_save_setup, source_type):
    service, db = workflow_save_setup
    source = {**_evaluation('source', '实线上级'), 'include_final_result': True}
    target = _evaluation('target', '360°评估人')
    source_id = 'target' if source_type == 'self' else 'missing' if source_type == 'missing' else 'excluded'
    target['content'] = [{
        'content_id': 'reference-source', 'content_slot': 'reference', 'type': 'reference',
        'name': '来源', 'items': [], 'reference_kind': 'node', 'reference_value': source_id,
    }]
    nodes = [source, target]
    if source_type not in {'self', 'missing'}:
        nodes.append({**_evaluation('excluded', '实线上级'), 'node_type': source_type})
    with pytest.raises(TemplateWorkflowValidationError, match='参考内容来源环节不合法'):
        await service.save_nodes(77, nodes, actor_type='PORTAL_USER', actor_ref='9')
    assert db.commits == 0
    assert db.added == []


@pytest.mark.asyncio
@pytest.mark.parametrize('bad_settings', [[], {'content_settings': []}, {'content_settings': {'c': {'items': []}}}, {'content_settings': {'c': {'root': {'allowView': 'false'}}}}, {'content_settings': {'c': {'items': {'i': {'mode': 'fill'}}}}}])
async def test_service_rejects_invalid_reference_display_settings(workflow_save_setup, bad_settings):
    service, db = workflow_save_setup
    source = {**_evaluation('source', '实线上级'), 'include_final_result': True}
    target = {**_evaluation('target', '实线上级'), 'content': [{
        'content_id': 'ref', 'content_slot': 'reference', 'type': 'reference', 'items': [],
        'reference_kind': 'node', 'reference_value': 'source', 'reference_settings': bad_settings,
    }]}
    with pytest.raises(TemplateWorkflowValidationError):
        await service.save_nodes(77, [source, target], actor_type='PORTAL_USER', actor_ref='9')
    assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize('page_name', ['', '   ', 'x' * 101, 123, None])
async def test_service_rejects_invalid_reference_page_name(workflow_save_setup, page_name):
    service, db = workflow_save_setup
    source = {**_evaluation('source', '实线上级'), 'include_final_result': True}
    target = {**_evaluation('target', '实线上级'), 'content': [{
        'content_id': 'ref', 'content_slot': 'reference', 'type': 'reference', 'items': [],
        'reference_kind': 'node', 'reference_value': 'source',
        'reference_settings': {'page_name': page_name, 'content_settings': {}},
    }]}
    if page_name is None:
        await service.save_nodes(77, [source, target], actor_type='PORTAL_USER', actor_ref='9')
        assert db.commits == 1
        return
    with pytest.raises(TemplateWorkflowValidationError, match='参考内容页面名称长度必须为 1-100'):
        await service.save_nodes(77, [source, target], actor_type='PORTAL_USER', actor_ref='9')
    assert db.commits == 0


@pytest.mark.asyncio
async def test_reference_page_name_belongs_to_relation_only(workflow_save_setup, monkeypatch):
    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[], cycle_count=0, project_count=0)
    monkeypatch.setattr(templates_router, 'PerformanceTemplateWorkflowService', lambda _db: service)
    source = {**_evaluation('source', '实线上级'), 'include_final_result': True, 'name': '来源环节'}
    target = {**_evaluation('target', '360°评估人'), 'content': [{
        'content_id': 'ref', 'content_slot': 'reference', 'type': 'reference', 'items': [],
        'reference_kind': 'node', 'reference_value': 'source',
        'reference_settings': {'page_name': '  引用视图页面  ', 'content_settings': {}},
    }]}
    payload = WorkflowUpdate.model_validate({'nodes': [source, target]})
    await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    record = db.workflow
    assert isinstance(record, PerformanceTemplateWorkflow)
    record.cycle_count = 0
    record.project_count = 0
    db.workflow = record
    reopened = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    relation = reopened.nodes[1].content[0]
    assert relation['reference_settings']['page_name'] == '引用视图页面'
    assert relation['name'] == '来源环节'
    assert reopened.nodes[0].content_page_name is None
    assert reopened.nodes[1].content_page_name is None


@pytest.mark.asyncio
async def test_workflow_reference_patch_get_preserves_relation_overrides_and_source(workflow_save_setup, monkeypatch):
    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[], cycle_count=0, project_count=0)
    monkeypatch.setattr(templates_router, 'PerformanceTemplateWorkflowService', lambda _db: service)
    content = _view_source_content(content_type='custom', name='当前局部内容')
    overrides = {'content_settings': {content['content_id']: {'root': {'allowView': True, 'hideDescription': True}, 'items': {'item-1': {'allowView': False, 'hideName': True}}}}, 'future': {'keep': True}}
    source = {**_evaluation('source', '实线上级'), 'include_final_result': True, 'name': '真实流程名称', 'content': [content]}
    target = {**_evaluation('target', '360°评估人'), 'content': [{
        'content_id': 'ref', 'content_slot': 'reference', 'type': 'reference', 'name': '旧名称', 'items': [],
        'reference_kind': 'node', 'reference_value': 'source', 'reference_settings': overrides,
    }]}
    payload = WorkflowUpdate.model_validate({'nodes': [source, target]})
    response = await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    record = db.workflow
    assert isinstance(record, PerformanceTemplateWorkflow)
    record.cycle_count = 0
    record.project_count = 0
    db.workflow = record
    reopened = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    relation = reopened.nodes[1].content[0]
    assert relation['name'] == '真实流程名称'
    assert relation['reference_settings'] == overrides
    assert relation['items'] == []
    assert reopened.nodes[0].content[0] == content
    assert response.nodes[1].content == reopened.nodes[1].content
    assert db.commits == 1
    audit = next(value for value in db.added if isinstance(value, templates_router.PerformanceAuditEvent))
    assert audit.after_state['nodes'][1]['content'][0]['reference_settings'] == overrides


@pytest.mark.asyncio
@pytest.mark.parametrize('item_type', ['work_summary', 'custom', 'rating'])
async def test_reference_relation_roundtrips_only_display_settings_and_keeps_source_unchanged(workflow_save_setup, monkeypatch, item_type):
    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[], cycle_count=0, project_count=0)
    monkeypatch.setattr(templates_router, 'PerformanceTemplateWorkflowService', lambda _db: service)
    source_content = _view_source_content('source-content', item_type, items=[{
        'id': 'source-item', 'label': 'Source question', 'hint': 'Source hint',
        'settings': {'mode': 'hidden', 'required': True, 'hideName': False},
    }])
    original = __import__('copy').deepcopy(source_content)
    source = {**_evaluation('source', '实线上级'), 'include_final_result': True, 'name': 'Source stage', 'content': [source_content]}
    reference_settings = {'content_settings': {'source-content': {'root': {'allowView': False, 'hideDescription': True}, 'items': {'source-item': {'allowView': True, 'hideName': True, 'hideDescription': False}}}}, 'future': {'preserve': True}}
    target = {**_evaluation('target', '直属上级'), 'content': [{
        'content_id': 'source-link', 'content_slot': 'reference', 'type': 'reference', 'name': 'Old label', 'description': '', 'items': [],
        'reference_kind': 'node', 'reference_value': 'source', 'reference_settings': reference_settings,
    }]}
    payload = WorkflowUpdate.model_validate({'nodes': [source, target]})
    patched = await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    fetched = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    for response in (patched, fetched):
        relation = response.nodes[1].content[0]
        assert relation['type'] == 'reference'
        assert relation['name'] == 'Source stage'
        assert relation['items'] == []
        assert relation['reference_value'] == 'source'
        assert relation['reference_settings'] == reference_settings
        assert response.nodes[0].content == [original]
        assert response.content_library == [original]
    assert db.commits == 1
    assert db.added[0].after_state['nodes'][1]['content'][0]['reference_settings'] == reference_settings


def _more_reference(**overrides):
    return {
        "content_id": "more-ref", "content_slot": "reference", "type": "reference",
        "name": "更多参考", "items": [], "reference_kind": "more", "reference_value": "more_reference",
        **overrides,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("defaults", [{}, {"import": {}}, {"import": {"viewable": True}}])
async def test_more_reference_units_patch_get_normalizes_node_local_settings(workflow_save_setup, monkeypatch, defaults):
    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[])
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    units = {
        "performance": {"name": f"  {'绩' * 100}  ", "viewable": False},
        "transaction": {"viewable": False},
        **defaults,
    }
    settings = {"more_reference_units": units, "page_name": "  参考页  ", "future": {"keep": True}}
    final = {**_evaluation("final", "实线上级"), "include_final_result": True}
    calibration = {**_evaluation("calibration", "实线上级"), "node_type": "calibration",
                   "content": [_more_reference(reference_settings=settings)]}
    payload = WorkflowUpdate.model_validate({"nodes": [final, calibration]})

    patched = await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    fetched = await templates_router.get_template_workflow(77, _template_admin_context(), db)

    expected = {**settings, "page_name": "参考页", "more_reference_units": {
        **units, "performance": {"name": "绩" * 100, "viewable": False},
    }}
    for response in (patched, fetched):
        assert response.nodes[1].content == [_more_reference(reference_settings=expected)]
        assert not response.nodes[0].content
        assert response.content_library == []
    assert db.workflow.nodes[1]["content"][0]["reference_settings"] == expected
    assert db.added[0].after_state["nodes"][1]["content"][0]["reference_settings"] == expected
    assert db.commits == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("units, message", [
    (None, "更多参考设置不合法"),
    ([], "更多参考设置不合法"),
    ({"unknown": {}}, "更多参考单元配置不合法"),
    ({"import": []}, "更多参考单元配置不合法"),
    ({"performance": {"name": "  "}}, "更多参考单元名称长度必须为 1-100"),
    ({"performance": {"name": "x" * 101}}, "更多参考单元名称长度必须为 1-100"),
    ({"performance": {"name": 123}}, "更多参考单元名称长度必须为 1-100"),
    ({"performance": {"name": None}}, "更多参考单元名称长度必须为 1-100"),
    ({"transaction": {"viewable": "false"}}, "更多参考单元查看设置不合法"),
    ({"transaction": {"viewable": 0}}, "更多参考单元查看设置不合法"),
    ({"transaction": {"viewable": None}}, "更多参考单元查看设置不合法"),
    ({unit_id: {"viewable": False} for unit_id in ("performance", "transaction", "import")}, "更多参考至少保留一个可查看单元"),
])
async def test_more_reference_units_patch_rejects_invalid_settings_without_writes(workflow_save_setup, monkeypatch, units, message):
    service, db = workflow_save_setup
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    final = {**_evaluation("final", "实线上级"), "include_final_result": True,
             "content": [_more_reference(reference_settings={"more_reference_units": units})]}
    payload = WorkflowUpdate.model_validate({"nodes": [final]})

    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)

    assert exc.value.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert exc.value.detail == {"code": "TEMPLATE_WORKFLOW_INVALID", "message": message, "node_id": "final"}
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("reference", [
    _more_reference(),
    _more_reference(reference_settings={"more_reference_units": {}}),
    _more_reference(reference_kind="node", reference_value="final", reference_settings={"more_reference_units": ["legacy"]}),
    _more_reference(reference_value="other", reference_settings={"more_reference_units": ["legacy"]}),
    _more_reference(content_slot="fill", reference_settings={"more_reference_units": ["legacy"]}),
])
async def test_more_reference_units_keeps_legacy_and_out_of_scope_references(workflow_save_setup, monkeypatch, reference):
    service, db = workflow_save_setup
    final = {**_evaluation("final", "实线上级"), "include_final_result": True}
    calibration = {**_evaluation("calibration", "实线上级"), "node_type": "calibration", "content": [reference]}
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[final, calibration], content_library=[])
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)

    legacy = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    payload = WorkflowUpdate.model_validate({"nodes": [node.model_dump(exclude_unset=True) for node in legacy.nodes]})
    patched = await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    fetched = await templates_router.get_template_workflow(77, _template_admin_context(), db)

    expected = {**reference, "name": "final", "description": ""} if reference["reference_kind"] == "node" else reference
    assert legacy.nodes[1].content == [reference]
    assert patched.nodes[1].content == fetched.nodes[1].content == [expected]
    assert db.commits == 1


@pytest.mark.asyncio
async def test_reference_patch_rejects_used_template_before_mutation(workflow_save_setup, monkeypatch):
    service, db = workflow_save_setup
    db.cycle_usage = 1
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[], cycle_count=1, project_count=0)
    monkeypatch.setattr(templates_router, 'PerformanceTemplateWorkflowService', lambda _db: service)
    payload = WorkflowUpdate.model_validate({'nodes': [
        {**_evaluation('source', '实线上级'), 'include_final_result': True},
        {**_evaluation('target', '直属上级'), 'content': [{'content_id': 'r', 'content_slot': 'reference', 'type': 'reference', 'name': 'Source', 'items': [], 'reference_kind': 'node', 'reference_value': 'source'}]},
    ]})
    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    assert exc.value.status_code == status.HTTP_409_CONFLICT
    assert exc.value.detail['code'] == 'TEMPLATE_WORKFLOW_LOCKED'
    assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("existing_ids", [[101], []])
async def test_template_save_locks_question_references_and_rejects_deleted_questions(workflow_save_setup, existing_ids):
    service, db = workflow_save_setup
    statements = []

    async def execute(statement):
        statements.append(statement)
        if "performance_review_questions" in str(statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: existing_ids))
        return SimpleNamespace()

    db.execute = execute
    final = {
        **_evaluation("final", "实线上级"),
        "include_final_result": True,
        "content": [{"type": "rating", "content_id": "rating-content", "ratingOptionId": "101", "items": []}],
    }
    if existing_ids:
        await service.save_nodes(77, [final], actor_type="PORTAL_USER", actor_ref="9")
        assert db.commits == 1
    else:
        with pytest.raises(TemplateWorkflowValidationError, match="评估题不存在或已被删除"):
            await service.save_nodes(77, [final], actor_type="PORTAL_USER", actor_ref="9")
        assert db.commits == 0
        assert db.added == []
    from sqlalchemy.dialects import postgresql
    assert any("FOR SHARE" in str(statement.compile(dialect=postgresql.dialect())) for statement in statements)


@pytest.fixture
def workflow_save_setup(monkeypatch):
    from app.performance.template_workflow_service import PerformanceTemplateWorkflowService

    db = _TemplateMetadataDb(None)
    service = PerformanceTemplateWorkflowService(db)

    async def get_record(_template_id):
        return db.workflow

    monkeypatch.setattr(service, "get_record", get_record)
    return service, db


def _view_source_content(content_id="final-content", content_type="rating", **overrides):
    return {
        "content_id": content_id,
        "type": content_type,
        "name": "终评内容",
        "items": [{"id": "item-1", "settings": {"mode": "fill"}}],
        **overrides,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("content_type", ["rating", "work_summary", "custom"])
@pytest.mark.parametrize("source_form", ["inline", "default-fill", "bindings"])
@pytest.mark.parametrize("view_form", ["inline", "bindings"])
async def test_service_saves_result_view_only_from_final_fill_and_reopens(
    workflow_save_setup, content_type, source_form, view_form,
):
    service, db = workflow_save_setup
    content = _view_source_content(content_type=content_type, items=[
        {"id": "hidden", "settings": {"mode": "hidden"}},
        {"id": "visible"},
    ])
    final = {**_evaluation("final", "实线上级"), "include_final_result": True}
    if source_form == "bindings":
        final["content_bindings"] = {"fill": [content["content_id"]]}
    else:
        final["content"] = [
            {**content, "content_slot": "fill"} if source_form == "inline" else content
        ]
    view = default_workflow_nodes()[1]
    if view_form == "inline":
        view["content"] = [{**content, "content_slot": "view"}]
    else:
        view["content_bindings"] = {"view": [content["content_id"]]}

    record = await service.save_nodes(
        77, [final, view], content_library=[content],
        actor_type="PORTAL_USER", actor_ref="9",
    )
    db.workflow = record
    reopened, _, _ = await service.get_nodes(77)
    library = await service.get_content_library(77)

    assert reopened[0]["content_bindings"]["fill"] == [content["content_id"]]
    assert reopened[1]["content_bindings"]["view"] == [content["content_id"]]
    assert record.content_library == [content]
    assert next(item for item in library if item["content_id"] == content["content_id"]) == content
    assert db.commits == 1
    assert len(db.added) == 2
    assert db.added[1].after_state["nodes"] == record.nodes


@pytest.mark.asyncio
@pytest.mark.parametrize("source_form", ["inline", "bindings"])
@pytest.mark.parametrize("view_form", ["inline", "bindings"])
@pytest.mark.parametrize("levels", [["DIRECT_MANAGER"], ["DIRECT_MANAGER", "LEVEL_2_MANAGER"]])
async def test_result_view_saves_matching_executor_communication_contents(workflow_save_setup, source_form, view_form, levels):
    service, db = workflow_save_setup
    content = _view_source_content("communication", "custom")
    final = {**_evaluation("final", "实线上级"), "include_final_result": True,
             "executor_role_code": "assessment.line_manager", "executor_types": levels}
    source = {**_evaluation("communication", "实线上级"), "node_type": "result_communication",
              "executor_role_code": "assessment.line_manager", "executor_types": list(reversed(levels))}
    if source_form == "inline":
        source["content"] = [content]
    else:
        source["content_bindings"] = {"fill": ["communication"]}
    view = default_workflow_nodes()[1]
    if view_form == "inline":
        view["content"] = [{**content, "content_slot": "view"}]
    else:
        view["content_bindings"] = {"view": ["communication"]}
    record = await service.save_nodes(77, [final, source, view], content_library=[content], actor_type="PORTAL_USER", actor_ref="9")
    db.workflow = record
    reopened, _, _ = await service.get_nodes(77)
    assert reopened[2]["content_bindings"]["view"] == ["communication"]
    assert reopened[1]["content"][0]["content_id"] == "communication"
    assert db.commits == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("denial", ["role", "level", "extra-level", "system", "hidden", "reference", "view", "prompt"])
async def test_result_view_rejects_nonmatching_or_nonfill_communication_sources(workflow_save_setup, denial):
    service, db = workflow_save_setup
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "executor_types": ["DIRECT_MANAGER"]}
    content = _view_source_content("communication", "custom")
    source = {**_evaluation("communication", "实线上级"), "node_type": "result_communication", "executor_types": ["DIRECT_MANAGER"], "content": [content]}
    if denial == "role":
        source.update(executor_role_code="assessment.dotted_manager", executor_label="虚线上级", executor_types=["VIRTUAL_LINE_MANAGER"])
    elif denial == "level":
        source["executor_types"] = ["LEVEL_1_MANAGER"]
    elif denial == "extra-level":
        source["executor_types"] += ["LEVEL_1_MANAGER"]
    elif denial == "system":
        source["system"] = True
    elif denial == "hidden":
        content["items"][0]["settings"]["mode"] = "hidden"
    elif denial == "prompt":
        source["content"] = [_prompt_content("communication")]
    else:
        content["content_slot"] = denial
    view = {**default_workflow_nodes()[1], "content_bindings": {"view": ["communication"]}}
    with pytest.raises(TemplateWorkflowValidationError, match="仅可选择终评环节"):
        await service.save_nodes(77, [final, source, view], actor_type="PORTAL_USER", actor_ref="9")
    assert db.commits == 0 and db.added == []


@pytest.mark.asyncio
async def test_result_view_duplicate_source_prefers_final_even_when_hidden(workflow_save_setup):
    service, db = workflow_save_setup
    hidden = _view_source_content("shared", "custom", items=[{"id": "text", "settings": {"mode": "hidden"}}])
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [hidden]}
    other = {**_evaluation("communication", "实线上级"), "node_type": "result_communication", "content": [_view_source_content("shared", "custom")]}
    view = {**default_workflow_nodes()[1], "content_bindings": {"view": ["shared"]}}
    with pytest.raises(TemplateWorkflowValidationError):
        await service.save_nodes(77, [other, final, view], actor_type="PORTAL_USER", actor_ref="9")
    assert db.commits == 0


def _prompt_content(content_id="notice", **overrides):
    return {"content_id": content_id, "type": "prompt", "items": [], "name": "提示", "description": "", "prompt": {"title": "", "content": "请如实填写", "color": "#3B82F6", "scope": "all"}, **overrides}


@pytest.mark.asyncio
async def test_mixed_content_and_prompts_patch_get_preserve_order_and_unknown_fields(workflow_save_setup, monkeypatch):
    from copy import deepcopy

    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[], cycle_count=0, project_count=0)
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    prompt = _prompt_content()
    prompt["prompt"].update(showIcon=True, allowView=True, onlyWhenFilling=True)
    mixed = _view_source_content(items=[
        {"id": "text", "kind": "fill", "questionType": "text", "future": {"keep": True}},
        {"id": "notice-item", "kind": "prompt", "label": "原标签", "hint": "原提示", "prompt": {**prompt["prompt"], "scope": "cycle", "allowView": False, "onlyWhenFilling": False, "extra": "保留"}},
        {"id": "101", "kind": "rating", "ratingOptionId": "101"},
        {"id": "tag", "kind": "fill", "questionType": "tag", "options": []},
    ], ratingOptionId="101", future_content={"keep": True})
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [prompt, mixed]}
    view = {**default_workflow_nodes()[1], "content": [{**mixed, "content_slot": "view"}, _prompt_content("page-notice", content_slot="view")], "content_bindings": {"view": [mixed["content_id"], "page-notice"]}}
    original = deepcopy([final, view])
    payload = WorkflowUpdate.model_validate({"nodes": [final, view], "content_library": [mixed, prompt]})
    patched = await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    fetched = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    for response in (patched, fetched):
        assert response.nodes[0].content == original[0]["content"]
        assert response.nodes[1].content == original[1]["content"]
        assert response.content_library == [mixed, prompt, _prompt_content("page-notice")]
    assert db.commits == 1
    assert db.added[0].after_state["nodes"] == db.workflow.nodes
    assert [final, view] == original


@pytest.mark.parametrize("color", ["#3B82F6", "#F97316", "#EF4444", "#10B981", "#abc", "#abcd", "#112233", "#11223344"])
def test_prompt_normalizes_content_title_and_safe_colors(color):
    node = _evaluation("final", "实线上级")
    node["content"] = [_prompt_content(prompt={"content": "  提示正文  ", "scope": "cycle", "color": color, "showIcon": True, "future": True})]
    content = normalize_workflow_nodes([node])[0]["content"][0]
    assert content["prompt"] == {"title": "", "content": "提示正文", "scope": "cycle", "color": color, "showIcon": True, "future": True}
    assert content["name"] == "提示"
    assert content["description"] == ""
    assert content["items"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("location", ["top", "item", "library"])
@pytest.mark.parametrize("changes", [
    {"content": " \t\n "}, {"content": "字" * 2001}, {"content": None}, {"title": []},
    {"scope": "unknown"}, {"scope": None}, {"color": "red"}, {"color": "url(https://bad)"},
    {"color": "#fff; background:red"}, {"color": "#gggggg"}, {"color": None},
])
async def test_prompt_invalid_input_uses_existing_422_without_writes(workflow_save_setup, monkeypatch, location, changes):
    service, db = workflow_save_setup
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    prompt = _prompt_content()
    prompt["prompt"].update(changes)
    node = {**_evaluation("final", "实线上级"), "include_final_result": True}
    library = []
    if location == "top":
        node["content"] = [prompt]
    elif location == "item":
        node["content"] = [_view_source_content(items=[{"id": "notice", "kind": "prompt", "prompt": prompt["prompt"]}])]
    else:
        library = [prompt]
    payload = WorkflowUpdate.model_validate({"nodes": [node], "content_library": library})
    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    assert exc.value.status_code == 422
    assert exc.value.detail["code"] == "TEMPLATE_WORKFLOW_INVALID"
    assert exc.value.detail["node_id"] == (None if location == "library" else "final")
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("source_form", ["inline", "bindings"])
@pytest.mark.parametrize("prompt_form", ["top", "item"])
async def test_result_view_rejects_prompt_as_final_answer_source(workflow_save_setup, source_form, prompt_form):
    service, db = workflow_save_setup
    content = _prompt_content() if prompt_form == "top" else _view_source_content(items=[{"id": "notice", "kind": "prompt", "prompt": _prompt_content()["prompt"]}])
    final = {**_evaluation("final", "实线上级"), "include_final_result": True}
    if source_form == "inline":
        final["content"] = [content]
    else:
        final["content_bindings"] = {"fill": [content["content_id"]]}
    view = {**default_workflow_nodes()[1], "content_bindings": {"view": [content["content_id"]]}}
    with pytest.raises(TemplateWorkflowValidationError, match="仅可选择终评环节"):
        await service.save_nodes(77, [final, view], content_library=[content], actor_type="PORTAL_USER", actor_ref="9")
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_service_preserves_rating_level_rule_toggle(workflow_save_setup, enabled):
    service, db = workflow_save_setup
    content = _view_source_content(content_type="rating", items=[{
        "id": "rating", "label": "季度评级", "hint": "",
        "settings": {"levelRulesEnabled": enabled, "hideName": True, "required": False, "futureRules": {"keep": True}},
    }])
    content["settings"] = {"allowUnknown": enabled}
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [content]}
    record = await service.save_nodes(77, [final], actor_type="PORTAL_USER", actor_ref="9")
    db.workflow = record
    reopened, _, _ = await service.get_nodes(77)
    assert reopened[0]["content"][0]["settings"]["allowUnknown"] is enabled
    assert reopened[0]["content"][0]["items"][0]["settings"] == content["items"][0]["settings"]


@pytest.mark.asyncio
@pytest.mark.parametrize("content_type", ["work_summary", "custom"])
@pytest.mark.parametrize("mode", ["fill", "hidden", "view"])
async def test_service_preserves_evaluation_item_modes(workflow_save_setup, content_type, mode):
    service, db = workflow_save_setup
    settings = {"mode": mode, "required": False, "hideName": True, "hideDescription": True, "allowView": False, "futureSetting": {"keep": True}}
    content = _view_source_content(content_type=content_type, items=[
        {"id": "first", "questionType": "tag", "settings": settings},
        {"id": "second", "questionType": "tag", "settings": {"mode": "fill", "required": True}},
    ])
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [content]}
    record = await service.save_nodes(77, [final], actor_type="PORTAL_USER", actor_ref="9")
    db.workflow = record
    reopened, _, _ = await service.get_nodes(77)
    assert reopened[0]["content"][0]["items"][0]["settings"] == settings
    assert reopened[0]["content"][0]["items"][1]["settings"] == {"mode": "fill", "required": True}
    assert db.commits == 1
    assert db.added[1].after_state["nodes"] == record.nodes


@pytest.mark.asyncio
async def test_service_shares_library_definition_across_nodes_and_keeps_node_settings(workflow_save_setup):
    """方案C：内容库是唯一权威，节点只保留引用与环节级设置。"""
    from copy import deepcopy

    service, db = workflow_save_setup
    seed = _view_source_content(content_type="custom", name="库定义", items=[{
        "id": "item-1", "label": "库题目", "hint": "库提示", "options": [{"id": "a", "label": "库选项"}],
    }])
    local = deepcopy(seed)
    local["name"] = "环节一局部定义"
    local["items"][0].update(label="局部题目", options=[{"id": "b", "label": "局部选项"}])
    local["items"][0]["settings"] = {"required": True, "hideName": True, "extra": {"keep": True}}
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [local]}
    other = {**_evaluation("other", "被评估人"), "content_bindings": {"fill": [seed["content_id"]]}}
    record = await service.save_nodes(77, [final, other], content_library=[seed], actor_type="PORTAL_USER", actor_ref="9")
    db.workflow = record

    # 库内只保留共享定义，节点上的环节级设置不会回流污染内容库
    assert record.content_library == [seed]
    # 两个环节看到同一份定义
    assert record.nodes[0]["content"][0]["name"] == "库定义"
    assert record.nodes[0]["content"][0]["items"][0]["label"] == "库题目"
    assert record.nodes[0]["content"][0]["items"][0]["options"] == [{"id": "a", "label": "库选项"}]
    assert record.nodes[1]["content"][0]["name"] == "库定义"
    assert record.nodes[1]["content"][0]["items"][0]["label"] == "库题目"
    # 环节级设置各自保留
    assert record.nodes[0]["content"][0]["items"][0]["settings"] == {"required": True, "hideName": True, "extra": {"keep": True}}
    assert "settings" not in record.nodes[1]["content"][0]["items"][0]

    reopened, _, _ = await service.get_nodes(77)
    reopened[0]["content"][0]["items"][0]["options"][0]["label"] = "再改"
    assert reopened[1]["content"][0]["items"][0]["options"][0]["label"] == "库选项"
    assert record.nodes[0]["content"][0]["items"][0]["options"][0]["label"] == "库选项"
    assert await service.get_content_library(77) == [seed]


@pytest.mark.asyncio
async def test_service_propagates_updated_library_definition_to_all_bound_nodes(workflow_save_setup):
    """任一环节改了内容定义后，其他绑定同一内容的环节读取时同步到新定义。"""
    service, db = workflow_save_setup
    old = _view_source_content(content_type="custom", name="旧名称", items=[{"id": "item-1", "label": "旧题目", "hint": ""}])
    updated = {**old, "name": "新名称", "description": "新描述", "items": [{"id": "item-1", "label": "新题目", "hint": ""}]}
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [{**old, "content_slot": "fill"}]}
    other = {**_evaluation("other", "被评估人"), "content_bindings": {"fill": [old["content_id"]]}}
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[final, other], content_library=[old])

    record = await service.save_nodes(
        77, [final, other], content_library=[updated], actor_type="PORTAL_USER", actor_ref="9",
    )

    assert record.content_library == [updated]
    assert record.nodes[0]["content"][0]["name"] == "新名称"
    assert record.nodes[1]["content"][0]["name"] == "新名称"
    reopened, _, _ = await service.get_nodes(77)
    assert reopened[0]["content"][0]["items"][0]["label"] == "新题目"
    assert reopened[1]["content"][0]["items"][0]["label"] == "新题目"
    assert (await service.get_content_library(77))[0]["description"] == "新描述"


@pytest.mark.asyncio
@pytest.mark.parametrize('used', [False, True])
async def test_workflow_delete_removes_shared_content_and_rejects_used_templates(workflow_save_setup, monkeypatch, used):
    service, db = workflow_save_setup
    db.cycle_usage = int(used)
    removed = _view_source_content('removed', 'custom')
    kept = _view_source_content('kept', 'custom')
    final = {**_evaluation('final', '实线上级'), 'include_final_result': True, 'content': [removed, kept]}
    view = {**default_workflow_nodes()[1], 'content_bindings': {'view': ['removed', 'kept']}}
    reference = {'content_id': 'ref', 'content_slot': 'reference', 'type': 'reference', 'items': [],
                 'reference_kind': 'node', 'reference_value': 'final',
                 'reference_settings': {'content_settings': {'removed': {'root': {'allowView': False}}, 'kept': {'root': {'allowView': True}}}}}
    other = {**_evaluation('other', '实线上级'), 'content': [reference], 'content_bindings': {'fill': ['removed']}}
    nodes = [final, view, other]
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=deepcopy(nodes), content_library=[removed, kept], cycle_count=int(used), project_count=0)
    monkeypatch.setattr(templates_router, 'PerformanceTemplateWorkflowService', lambda _db: service)
    payload = WorkflowUpdate.model_validate({'nodes': nodes, 'content_library': [kept], 'deleted_content_ids': ['removed']})
    if used:
        with pytest.raises(HTTPException) as exc:
            await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
        assert exc.value.status_code == status.HTTP_409_CONFLICT
        assert db.workflow.content_library == [removed, kept]
        assert db.commits == 0
        return

    await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    reopened = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    assert [content['content_id'] for content in reopened.content_library] == ['kept']
    assert [content['content_id'] for content in reopened.nodes[0].content] == ['kept']
    assert reopened.nodes[1].content_bindings == {'view': ['kept']}
    assert [content['content_id'] for content in reopened.nodes[2].content] == ['ref']
    assert reopened.nodes[2].content[0]['reference_settings']['content_settings'] == {'kept': {'root': {'allowView': True}}}
    assert db.commits == 1


@pytest.mark.asyncio
async def test_service_resolves_final_fill_binding_from_existing_library(workflow_save_setup):
    service, db = workflow_save_setup
    content = _view_source_content()
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[content])
    final = {
        **_evaluation("final", "实线上级"), "include_final_result": True,
        "content_bindings": {"fill": [content["content_id"]]},
    }
    view = {**default_workflow_nodes()[1], "content_bindings": {"view": [content["content_id"]]}}

    record = await service.save_nodes(
        77, [final, view], actor_type="PORTAL_USER", actor_ref="9",
    )

    assert record.content_library == [content]
    assert db.commits == 1
    assert len(db.added) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("library_source", ["existing", "request"])
@pytest.mark.parametrize("source_visible", [True, False])
async def test_service_final_fill_binding_ignores_other_node_inline_settings(
    workflow_save_setup, library_source, source_visible,
):
    service, db = workflow_save_setup
    source = _view_source_content(items=[{
        "id": "item-1", "settings": {"mode": "fill" if source_visible else "hidden"},
    }])
    other_content = _view_source_content(items=[{
        "id": "item-1", "settings": {"mode": "hidden" if source_visible else "fill"},
    }])
    existing = PerformanceTemplateWorkflow(
        template_id=77, nodes=[],
        content_library=[source] if library_source == "existing" else [],
    )
    db.workflow = existing
    final = {
        **_evaluation("final", "实线上级"), "include_final_result": True,
        "executor_types": ["DIRECT_MANAGER"],
        "content_bindings": {"fill": [source["content_id"]]},
    }
    other = {**_evaluation("other", "被评估人"), "content": [other_content]}
    view = {**default_workflow_nodes()[1], "content_bindings": {"view": [source["content_id"]]}}
    library = [source] if library_source == "request" else []

    if source_visible:
        record = await service.save_nodes(
            77, [final, other, view], content_library=library,
            actor_type="PORTAL_USER", actor_ref="9",
        )
        assert record.nodes[2]["content_bindings"] == {"view": [source["content_id"]]}
        assert db.commits == 1
        assert len(db.added) == 1
    else:
        with pytest.raises(TemplateWorkflowValidationError) as exc:
            await service.save_nodes(
                77, [final, other, view], content_library=library,
                actor_type="PORTAL_USER", actor_ref="9",
            )
        assert str(exc.value) == "仅可选择终评环节执行人「直属上级」填写的内容"
        assert exc.value.node_id == view["node_id"]
        assert existing.nodes == []
        assert existing.content_library == ([source] if library_source == "existing" else [])
        assert db.added == []
        assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_source", [
    "other-node", "final-reference", "final-adjustment", "final-view", "unbound-library",
    "no-fill", "missing-library", "empty-items", "hidden-items", "hidden-inline-copy",
])
@pytest.mark.parametrize("view_form", ["inline", "bindings", "mixed-inline", "mixed-bindings"])
async def test_service_rejects_invalid_result_view_before_mutating_or_committing(
    workflow_save_setup, invalid_source, view_form,
):
    service, db = workflow_save_setup
    content = _view_source_content()
    old_nodes = [{
        **_evaluation("old-final", "实线上级"), "include_final_result": True,
        "content": [content],
    }]
    old_library = [content]
    existing = SimpleNamespace(
        nodes=old_nodes, content_library=old_library,
        updated_by_type="SYSTEM_ACCOUNT", updated_by_ref="old-actor",
    )
    db.workflow = existing
    final = {
        **_evaluation("new-final", "实线上级"), "include_final_result": True,
        "executor_types": ["LEVEL_1_MANAGER"],
    }
    other = _evaluation("other", "被评估人")
    library = [content]
    if invalid_source == "other-node":
        other["content"] = [content]
    elif invalid_source.startswith("final-"):
        final["content"] = [{**content, "content_slot": invalid_source.removeprefix("final-")}]
    elif invalid_source == "unbound-library":
        library = []
    elif invalid_source == "missing-library":
        existing.content_library = []
        old_library = existing.content_library
        library = []
        final["content_bindings"] = {"fill": [content["content_id"]]}
    elif invalid_source in {"empty-items", "hidden-items", "hidden-inline-copy"}:
        items = [] if invalid_source == "empty-items" else [
            {"id": "hidden", "settings": {"mode": "hidden"}},
        ]
        hidden = {**content, "items": items}
        if invalid_source == "hidden-inline-copy":
            final["content"] = [hidden]
        else:
            final["content_bindings"] = {"fill": [content["content_id"]]}
            library = [hidden]
    view = default_workflow_nodes()[1]
    valid = _view_source_content("valid-content")
    if view_form.startswith("mixed-"):
        final.setdefault("content", []).append(valid)
    if view_form in {"inline", "mixed-inline"}:
        view["content"] = [{**content, "content_slot": "view"}]
        if view_form == "mixed-inline":
            view["content_bindings"] = {"view": [valid["content_id"]]}
    else:
        view["content_bindings"] = {"view": [content["content_id"]]}
        if view_form == "mixed-bindings":
            view["content"] = [{**valid, "content_slot": "view"}]

    with pytest.raises(TemplateWorkflowValidationError) as exc:
        await service.save_nodes(
            77, [other, final, view], content_library=library,
            actor_type="PORTAL_USER", actor_ref="9",
        )

    assert exc.value.node_id == view["node_id"]
    assert str(exc.value) == "仅可选择终评环节执行人「隔 1 级上级」填写的内容"
    assert existing.nodes is old_nodes
    assert existing.content_library is old_library
    assert existing.updated_by_type == "SYSTEM_ACCOUNT"
    assert existing.updated_by_ref == "old-actor"
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(("executor_label", "executor_types", "expected_label"), [
    ("实线上级", ["DIRECT_MANAGER"], "直属上级"),
    ("实线上级", ["LEVEL_1_MANAGER"], "隔 1 级上级"),
    ("实线上级", ["LEVEL_2_MANAGER"], "隔 2 级上级"),
    ("实线上级", ["LEVEL_3_MANAGER_PLUS"], "隔 3 级上级及以上"),
    ("实线上级", ["DIRECT_MANAGER", "LEVEL_2_MANAGER", "DIRECT_MANAGER"], "直属上级、隔 2 级上级"),
    ("实线上级", [], "直属上级"),
    ("指标评价人", [], "指标评价人"),
])
async def test_service_result_view_error_uses_final_executor_label(
    workflow_save_setup, executor_label, executor_types, expected_label,
):
    service, db = workflow_save_setup
    final = {
        **_evaluation("final", executor_label), "include_final_result": True,
        "executor_types": executor_types,
    }
    view = {**default_workflow_nodes()[1], "content_bindings": {"view": ["missing"]}}

    with pytest.raises(TemplateWorkflowValidationError) as exc:
        await service.save_nodes(77, [final, view], actor_type="PORTAL_USER", actor_ref="9")

    assert str(exc.value) == f"仅可选择终评环节执行人「{expected_label}」填写的内容"
    assert exc.value.node_id == view["node_id"]
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
async def test_service_keeps_other_node_slots_and_legacy_result_view_without_view(
    workflow_save_setup,
):
    service, db = workflow_save_setup
    content = _view_source_content("legacy-content")
    final = {**_evaluation("final", "实线上级"), "include_final_result": True}
    other = {
        **_evaluation("other", "被评估人"),
        "content": [{**content, "content_slot": "view"}],
        "content_bindings": {"view": ["unresolved-other-node"]},
    }
    view = {**default_workflow_nodes()[1], "content": [content]}

    record = await service.save_nodes(
        77, [final, other, view], actor_type="PORTAL_USER", actor_ref="9",
    )

    assert record.nodes[1]["content"] == other["content"]
    assert record.nodes[1]["content_bindings"] == other["content_bindings"]
    assert record.nodes[2]["content"] == [content]
    assert record.nodes[2]["content_bindings"] == {"fill": [content["content_id"]]}
    assert db.commits == 1


class _EmptyWorkflowResult:
    def scalar_one_or_none(self):
        return None


class _EmptyWorkflowDb:
    async def scalar(self, _statement):
        return 0

    async def execute(self, _statement):
        return _EmptyWorkflowResult()


def _workflow_api_client(*, allowed: bool) -> TestClient:
    app = FastAPI()
    app.include_router(templates_router.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: _EmptyWorkflowDb()

    route = next(
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path == "/api/v1/performance/templates/{template_id}/workflow"
        and "GET" in route.methods
    )
    permission_dependency = next(
        dependency.call
        for dependency in route.dependant.dependencies
        if dependency.call is not get_session
    )

    if allowed:
        app.dependency_overrides[permission_dependency] = lambda: PerformanceAccessContext(
            subject_type="SYSTEM_ACCOUNT",
            subject_id=7,
            display_name="workflow-admin",
            account_type="PERFORMANCE_ADMIN",
            portal_entry_permissions=(),
            role_grants=(),
            permission_codes=("performance.configuration.manage",),
        )
    else:
        async def deny():
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="missing permission")

        app.dependency_overrides[permission_dependency] = deny
    return TestClient(app)


def test_workflow_api_allows_configuration_manager():
    response = _workflow_api_client(allowed=True).get(
        "/api/v1/performance/templates/901/workflow"
    )

    assert response.status_code == status.HTTP_200_OK
    assert response.json()["template_id"] == 901


def test_workflow_api_rejects_caller_without_configuration_permission():
    response = _workflow_api_client(allowed=False).get(
        "/api/v1/performance/templates/901/workflow"
    )

    assert response.status_code == status.HTTP_403_FORBIDDEN


class _NoDuplicateResult:
    def scalar_one_or_none(self):
        return None


class _TemplateMetadataDb:
    def __init__(self, template, workflow=None):
        self.template = template
        self.workflow = workflow
        self.added = []
        self.deleted = []
        self.commits = 0
        self.cycle_usage = 0
        self.project_usage = 0
        self.snapshots = []
        self.statements = []

    async def scalar(self, statement):
        self.statements.append(statement)
        if "STARTING" in statement.compile().params.values():
            return None
        return self.cycle_usage if "performance_cycles" in str(statement) else self.project_usage

    async def get(self, model, template_id):
        if model is PerformanceTemplate:
            return self.template if self.template.id == template_id else None
        if model is PerformanceTemplateWorkflow:
            return self.workflow if self.workflow is not None and self.workflow.template_id == template_id else None
        return None

    async def execute(self, _statement):
        self.statements.append(_statement)
        if "performance_project_node_snapshots" in str(_statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self.snapshots))
        if "performance_review_questions" in str(_statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [101]))
        return _NoDuplicateResult()

    def add(self, value):
        if isinstance(value, PerformanceTemplate) and value.id is None:
            value.id = 43
        self.added.append(value)

    async def delete(self, value):
        self.deleted.append(value)

    async def commit(self):
        self.commits += 1

    async def flush(self):
        return None

    async def rollback(self):
        return None

    async def refresh(self, _value):
        return None


def _template_metadata():
    now = datetime(2026, 8, 31, tzinfo=timezone.utc)
    return SimpleNamespace(
        id=42,
        name="已有模板",
        description="已有描述",
        status="inactive",
        language="zh-CN",
        english_enabled=False,
        calculation_enabled=False,
        selected_rules=[],
        created_at=now,
        updated_at=now,
    )


def _template_admin_context():
    return PerformanceAccessContext(
        subject_type="SYSTEM_ACCOUNT",
        subject_id=7,
        display_name="template-admin",
        account_type="PERFORMANCE_ADMIN",
        portal_entry_permissions=(),
        role_grants=(),
        permission_codes=("performance.configuration.manage",),
    )


@pytest.mark.asyncio
async def test_workflow_patch_maps_invalid_result_view_to_422(workflow_save_setup, monkeypatch):
    service, db = workflow_save_setup
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    final = {
        **_evaluation("final", "实线上级"), "include_final_result": True,
        "executor_types": ["DIRECT_MANAGER"],
    }
    view = {**default_workflow_nodes()[1], "content_bindings": {"view": ["unbound"]}}
    payload = WorkflowUpdate.model_validate({"nodes": [final, view]})

    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)

    assert exc.value.status_code == status.HTTP_422_UNPROCESSABLE_ENTITY
    assert exc.value.detail == {
        "code": "TEMPLATE_WORKFLOW_INVALID",
        "message": "仅可选择终评环节执行人「直属上级」填写的内容",
        "node_id": view["node_id"],
    }
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
async def test_metric_template_create_persists_kind_and_audience_setting_with_audit():
    db = _TemplateMetadataDb(None)
    created = await templates_router.create_template(
        templates_router.TemplateCreateRequest(
            name="指标模板",
            description="指标描述",
            language="zh-CN",
            audience_settings_enabled=True,
            template_kind="metric",
            score_method="dimension_weighted",
        ),
        _template_admin_context(),
        db,
    )

    template = next(value for value in db.added if isinstance(value, PerformanceTemplate))
    audit = next(value for value in db.added if isinstance(value, templates_router.PerformanceAuditEvent))
    assert created.template_id == 43
    assert template.template_kind == "metric"
    assert template.audience_settings_enabled is True
    assert template.score_method == "dimension_weighted"
    assert audit.event_type == "PERFORMANCE_TEMPLATE_CREATED"
    assert audit.after_state["template_kind"] == "metric"


@pytest.mark.asyncio
async def test_template_metadata_get_and_update_round_trip_without_creating_a_new_template():
    db = _TemplateMetadataDb(_template_metadata())
    before = await templates_router.get_template(42, _template_admin_context(), db)

    updated = await templates_router.update_template(
        42,
        templates_router.TemplateCreateRequest(
            name="修改后的模板",
            description="修改后的描述",
            language="zh-CN",
            english_enabled=True,
            audience_settings_enabled=True,
            calculation_enabled=True,
            selected_rules=["content"],
        ),
        _template_admin_context(),
        db,
    )

    assert before.name == "已有模板"
    assert updated.template_id == 42
    assert updated.name == "修改后的模板"
    assert updated.description == "修改后的描述"
    assert updated.english_enabled is True
    assert updated.audience_settings_enabled is True
    assert updated.calculation_enabled is True
    assert updated.selected_rules == ["content"]
    assert db.commits == 1
    assert len(db.added) == 1
    assert db.added[0].event_type == "PERFORMANCE_TEMPLATE_UPDATED"
    assert db.added[0].before_state["name"] == "已有模板"
    assert db.added[0].after_state["name"] == "修改后的模板"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,expected", [("performance", "DRAFT"), ("metric", "inactive")])
async def test_new_template_configuration_status(kind, expected):
    db = _TemplateMetadataDb(None)
    await templates_router.create_template(
        templates_router.TemplateCreateRequest(name="新模板", template_kind=kind),
        _template_admin_context(), db,
    )
    template = next(value for value in db.added if isinstance(value, PerformanceTemplate))
    assert template.status == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("initial", ["DRAFT", "inactive", "active"])
@pytest.mark.parametrize("completed", [False, True])
async def test_template_completion_preserves_existing_availability_and_reopens(initial, completed):
    template = _template_metadata()
    template.status = initial
    db = _TemplateMetadataDb(template)
    result = await templates_router.update_template(
        42, templates_router.TemplateUpdateRequest(name=template.name, configuration_completed=completed),
        _template_admin_context(), db,
    )
    expected = "inactive" if initial == "DRAFT" and completed else initial
    assert result.status == expected
    assert (await templates_router.get_template(42, _template_admin_context(), db)).status == expected
    assert db.added[0].before_state["status"] == initial
    assert db.added[0].after_state["status"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["active", "inactive"])
async def test_draft_cannot_bypass_completion_through_status_endpoint(target):
    template = _template_metadata()
    template.status = "DRAFT"
    db = _TemplateMetadataDb(template)
    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_status(42, {"status": target}, _template_admin_context(), db)
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "PERFORMANCE_TEMPLATE_CONFIGURATION_INCOMPLETE"
    assert template.status == "DRAFT"
    assert db.commits == 0
    assert db.added == []


@pytest.mark.asyncio
async def test_completed_template_can_enable_disable_and_enable_again():
    template = _template_metadata()
    db = _TemplateMetadataDb(template)
    for target in ["active", "inactive", "active"]:
        result = await templates_router.update_template_status(42, {"status": target}, _template_admin_context(), db)
        assert result.status == target
        assert (await templates_router.get_template(42, _template_admin_context(), db)).status == target
    assert db.commits == 3


@pytest.mark.asyncio
async def test_performance_template_draft_migration_upgrade_and_downgrade():
    import importlib.util
    from uuid import uuid4

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from app.core.config import settings

    assert make_url(settings.db_url_async).host in {"localhost", "127.0.0.1"}
    schema = f"pm_template_status_{uuid4().hex}"
    engine = create_async_engine(settings.db_url_async, poolclass=NullPool)
    import socket
    url = make_url(settings.db_url_async)
    try:
        with socket.create_connection((url.host, url.port or 5432), timeout=1):
            pass
    except OSError:
        await engine.dispose()
        pytest.skip("本地 PostgreSQL 未运行，迁移升降级验证未执行")
    migration_path = Path(__file__).resolve().parents[1] / "alembic/versions/0283_performance_template_draft.py"
    module_spec = importlib.util.spec_from_file_location("performance_template_draft_migration", migration_path)
    migration = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(migration)

    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            await connection.execute(text(f'SET LOCAL search_path TO "{schema}", public'))
            await connection.execute(text("""
                CREATE TABLE performance_templates (
                    id bigint PRIMARY KEY,
                    status varchar(16) NOT NULL DEFAULT 'inactive',
                    CONSTRAINT ck_performance_templates_status CHECK (status IN ('active', 'inactive'))
                )
            """))
            await connection.execute(text("INSERT INTO performance_templates (id, status) VALUES (1, 'active'), (2, 'inactive')"))

            def apply(sync_connection, method):
                with Operations.context(MigrationContext.configure(sync_connection)):
                    getattr(migration, method)()

            await connection.run_sync(lambda sync_connection: apply(sync_connection, "upgrade"))
            await connection.execute(text("INSERT INTO performance_templates (id, status) VALUES (3, 'DRAFT')"))
            assert (await connection.execute(text("SELECT status FROM performance_templates ORDER BY id"))).scalars().all() == ["active", "inactive", "DRAFT"]

            await connection.run_sync(lambda sync_connection: apply(sync_connection, "downgrade"))
            assert (await connection.execute(text("SELECT status FROM performance_templates ORDER BY id"))).scalars().all() == ["active", "inactive", "inactive"]
            with pytest.raises(IntegrityError):
                await connection.execute(text("INSERT INTO performance_templates (id, status) VALUES (4, 'DRAFT')"))
        finally:
            await transaction.rollback()
        assert (await connection.execute(text("SELECT 1 FROM pg_namespace WHERE nspname=:schema"), {"schema": schema})).first() is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_template_metadata_get_returns_not_found_for_unknown_template():
    db = _TemplateMetadataDb(_template_metadata())

    with pytest.raises(HTTPException) as exc:
        await templates_router.get_template(99, _template_admin_context(), db)

    assert exc.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc.value.detail["code"] == "TEMPLATE_NOT_FOUND"


@pytest.mark.asyncio
async def test_template_delete_removes_metadata_and_workflow_and_writes_audit():
    template = _template_metadata()
    workflow = SimpleNamespace(template_id=42, cycle_count=2, project_count=3)
    db = _TemplateMetadataDb(template, workflow)

    await templates_router.delete_template(42, _template_admin_context(), db)

    assert db.deleted == [workflow, template]
    assert db.commits == 1
    assert len(db.added) == 1
    audit = db.added[0]
    assert audit.event_type == "PERFORMANCE_TEMPLATE_DELETED"
    assert audit.subject_ref == "42"
    assert audit.before_state["name"] == "已有模板"
    assert audit.before_state["usage_summary"] == {"cycle_count": 0, "project_count": 0}
    assert audit.after_state == {"deleted": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("cycle_usage,project_usage", [(1, 0), (0, 1), (2, 3)])
async def test_used_template_cannot_be_deleted_even_without_workflow(cycle_usage, project_usage):
    db = _TemplateMetadataDb(_template_metadata())
    db.cycle_usage = cycle_usage
    db.project_usage = project_usage
    with pytest.raises(HTTPException) as exc:
        await templates_router.delete_template(42, _template_admin_context(), db)
    assert exc.value.status_code == 409
    assert exc.value.detail == {"code": "PERFORMANCE_TEMPLATE_USED", "message": "此模板已被使用，不允许删除"}
    assert db.deleted == []
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
async def test_template_list_returns_real_usage_and_deletion_policy():
    template = _template_metadata()
    template.created_by_ref = "7"
    unused = deepcopy(template)
    unused.id = 43
    db = _TemplateMetadataDb(template)
    responses = iter([
        SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [template, unused])),
        SimpleNamespace(all=lambda: [(42, False, True), (43, False, False)]),
    ])
    async def execute(statement):
        db.statements.append(statement)
        return next(responses)
    db.execute = execute
    rows = await templates_router.list_templates(_template_admin_context(), db, "performance")
    assert rows[0].is_used is True
    assert rows[0].deletable is False
    assert rows[0].delete_reason == "此模板已被使用，不允许删除"
    assert rows[1].deletable is True
    assert rows[1].delete_reason == ""
    from sqlalchemy.dialects import postgresql
    query = str(db.statements[1].compile(dialect=postgresql.dialect()))
    assert "jsonb_build_array(performance_templates.id)" in query
    assert "performance_projects.settings" in query


@pytest.mark.asyncio
@pytest.mark.parametrize("with_workflow", [False, True])
async def test_copy_template_persists_independent_metadata_workflow_and_content(with_workflow):
    source = _template_metadata()
    source.english_enabled = True
    source.calculation_enabled = True
    source.selected_rules = ["content"]
    nodes = default_workflow_nodes()
    nodes[0]["content"] = [{"content_id": "content-1", "type": "work_summary", "items": [{"id": "item-1", "label": "产出"}]}]
    workflow = SimpleNamespace(template_id=42, nodes=nodes, content_library=deepcopy(nodes[0]["content"]), cycle_count=2, project_count=3) if with_workflow else None
    db = _TemplateMetadataDb(source, workflow)
    result = await templates_router.copy_template(42, _template_admin_context(), db)
    copied = next(value for value in db.added if isinstance(value, PerformanceTemplate))
    assert result.template_id == 43
    assert result.name == "已有模板副本"
    assert copied.status == "DRAFT"
    assert copied.description == source.description
    assert copied.english_enabled is True
    assert copied.calculation_enabled is True
    assert copied.selected_rules == source.selected_rules
    copied.selected_rules.append("role")
    assert source.selected_rules == ["content"]
    if with_workflow:
        copied_workflow = next(value for value in db.added if isinstance(value, PerformanceTemplateWorkflow))
        assert copied_workflow.template_id == 43
        assert copied_workflow.nodes == workflow.nodes
        assert copied_workflow.content_library == workflow.content_library
        assert copied_workflow.cycle_count == copied_workflow.project_count == 0
        copied_workflow.nodes[0]["content"][0]["items"][0]["label"] = "副本产出"
        copied_workflow.content_library[0]["name"] = "副本内容"
        assert workflow.nodes[0]["content"][0]["items"][0]["label"] == "产出"
        assert "name" not in workflow.content_library[0]
    else:
        assert not any(isinstance(value, PerformanceTemplateWorkflow) for value in db.added)
    assert db.commits == 1
    assert db.deleted == []
    audit = db.added[-1]
    assert audit.event_type == "PERFORMANCE_TEMPLATE_COPIED"
    assert audit.before_state == {"source_template_id": 42}


@pytest.mark.asyncio
async def test_copy_template_avoids_existing_copy_name_and_limits_length():
    source = _template_metadata()
    source.name = "模" * 100
    db = _TemplateMetadataDb(source)
    original_execute = db.execute
    checked_names = []
    async def execute(statement):
        if "performance_templates.name =" in str(statement):
            checked_names.append(statement.compile().params["name_1"])
            return SimpleNamespace(scalar_one_or_none=lambda: 98 if len(checked_names) == 1 else None)
        return await original_execute(statement)
    db.execute = execute
    result = await templates_router.copy_template(42, _template_admin_context(), db)
    assert len(result.name) == 100
    assert result.name.endswith("（2）副本")
    assert len(checked_names) == 2


@pytest.mark.asyncio
async def test_copy_unknown_template_has_no_writes():
    db = _TemplateMetadataDb(_template_metadata())
    with pytest.raises(HTTPException) as exc:
        await templates_router.copy_template(99, _template_admin_context(), db)
    assert exc.value.status_code == 404
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
async def test_template_delete_returns_not_found_without_side_effects():
    db = _TemplateMetadataDb(_template_metadata())

    with pytest.raises(HTTPException) as exc:
        await templates_router.delete_template(99, _template_admin_context(), db)

    assert exc.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc.value.detail["code"] == "TEMPLATE_NOT_FOUND"
    assert db.deleted == []
    assert db.added == []
    assert db.commits == 0


def _template_metadata_api_client(*, allowed: bool) -> TestClient:
    app = FastAPI()
    app.include_router(templates_router.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: _TemplateMetadataDb(_template_metadata())
    routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute)
        and route.path in {"/api/v1/performance/templates/{template_id}", "/api/v1/performance/templates/{template_id}/status", "/api/v1/performance/templates/{template_id}/copy"}
    ]
    for route in routes:
        permission_dependency = next(
            dependency.call
            for dependency in route.dependant.dependencies
            if dependency.call is not get_session
        )
        if allowed:
            app.dependency_overrides[permission_dependency] = _template_admin_context
        else:
            async def deny():
                raise HTTPException(status.HTTP_403_FORBIDDEN, detail="missing permission")

            app.dependency_overrides[permission_dependency] = deny
    return TestClient(app)


def test_template_copy_api_requires_configuration_permission():
    allowed = _template_metadata_api_client(allowed=True).post("/api/v1/performance/templates/42/copy")
    denied = _template_metadata_api_client(allowed=False).post("/api/v1/performance/templates/42/copy")
    assert allowed.status_code == 201
    assert allowed.json() == {"template_id": 43, "name": "已有模板副本"}
    assert denied.status_code == 403


def test_template_metadata_api_requires_configuration_permission():
    allowed = _template_metadata_api_client(allowed=True).get(
        "/api/v1/performance/templates/42"
    )
    denied_get = _template_metadata_api_client(allowed=False).get(
        "/api/v1/performance/templates/42"
    )
    denied_patch = _template_metadata_api_client(allowed=False).patch(
        "/api/v1/performance/templates/42",
        json={
            "name": "修改后的模板",
            "description": "",
            "language": "zh-CN",
            "english_enabled": False,
            "calculation_enabled": False,
            "selected_rules": [],
        },
    )
    allowed_delete = _template_metadata_api_client(allowed=True).delete(
        "/api/v1/performance/templates/42"
    )
    denied_delete = _template_metadata_api_client(allowed=False).delete(
        "/api/v1/performance/templates/42"
    )

    assert allowed.status_code == status.HTTP_200_OK
    assert denied_get.status_code == status.HTTP_403_FORBIDDEN
    assert denied_patch.status_code == status.HTTP_403_FORBIDDEN
    assert allowed_delete.status_code == status.HTTP_204_NO_CONTENT
    assert denied_delete.status_code == status.HTTP_403_FORBIDDEN


def test_template_status_api_permissions_and_completion_round_trip():
    client = _template_metadata_api_client(allowed=True)
    template = _template_metadata()
    template.status = "DRAFT"
    db = _TemplateMetadataDb(template)
    client.app.dependency_overrides[get_session] = lambda: db
    url = "/api/v1/performance/templates/42"
    assert client.get(url).json()["status"] == "DRAFT"
    rejected = client.patch(url + "/status", json={"status": "active"})
    assert rejected.status_code == 409
    assert rejected.json()["detail"]["code"] == "PERFORMANCE_TEMPLATE_CONFIGURATION_INCOMPLETE"
    assert client.patch(url, json={"name": template.name}).json()["status"] == "DRAFT"
    completed = client.patch(url, json={"name": template.name, "configuration_completed": True})
    assert completed.status_code == 200
    assert completed.json()["status"] == "inactive"
    assert client.get(url).json()["status"] == "inactive"
    assert client.patch(url + "/status", json={"status": "active"}).json()["status"] == "active"
    assert client.patch(url, json={"name": template.name, "configuration_completed": True}).json()["status"] == "active"
    assert client.patch(url + "/status", json={"status": "inactive"}).json()["status"] == "inactive"
    denied = _template_metadata_api_client(allowed=False)
    assert denied.patch(url + "/status", json={"status": "active"}).status_code == 403
    assert denied.patch(url, json={"name": template.name, "configuration_completed": True}).status_code == 403


def test_result_reconsideration_executor_config_defaults_to_hrbp_and_projects_legacy_fields():
    config = normalize_executor_config(None)

    assert config == {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]}
    assert project_legacy_executor_fields(config) == (["HRBP"], "HRBP")


def test_result_reconsideration_workflow_round_trips_canonical_executor_config():
    nodes = normalize_workflow_nodes([
        _evaluation("evaluation-1", "实线上级"),
        {
            "node_id": "result-view-1", "node_type": "result_view", "name": "结果查看",
            "description": "", "order": 2, "executor_types": ["SUBJECT"], "executor_label": "被评估人",
            "evaluation_type": None, "include_final_result": False, "system": True,
            "allow_invite_other_executors": False, "invite_executor_scope": "ALL", "invite_executor_types": [],
            "require_previous_node_completion": False,
        },
        {
            "node_id": "reconsider-1", "node_type": "result_reconsideration", "name": "结果复议处理",
            "description": "", "order": 3, "executor_types": [], "executor_label": "",
            "evaluation_type": None, "include_final_result": False, "system": False,
            "allow_invite_other_executors": False, "invite_executor_scope": "ALL", "invite_executor_types": [],
            "require_previous_node_completion": False,
            "appeal_prompt_content": "请说明复议事实与依据",
            "appeal_reason_instruction": "请填写具体复议理由",
            "executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]},
        },
    ])

    reconsideration = nodes[-1]
    assert reconsideration["executor_config"] == {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]}
    assert reconsideration["executor_types"] == ["HRBP"]
    assert reconsideration["executor_label"] == "HRBP"
    assert reconsideration["appeal_prompt_content"] == "请说明复议事实与依据"
    assert reconsideration["appeal_reason_instruction"] == "请填写具体复议理由"


def test_result_reconsideration_prompt_defaults_and_rejects_over_limit_content():
    base = {
        "node_id": "reconsider-1", "node_type": "result_reconsideration", "name": "结果复议处理",
        "description": "", "order": 3, "executor_types": ["HRBP"], "executor_label": "HRBP",
        "evaluation_type": None, "include_final_result": False, "system": False,
        "allow_invite_other_executors": False, "invite_executor_scope": "ALL", "invite_executor_types": [],
        "require_previous_node_completion": False,
        "executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]},
    }
    result_view = {
        "node_id": "result-view-1", "node_type": "result_view", "name": "结果查看", "description": "",
        "order": 2, "executor_types": ["SUBJECT"], "executor_label": "被评估人", "evaluation_type": None,
        "include_final_result": False, "system": True, "allow_invite_other_executors": False,
        "invite_executor_scope": "ALL", "invite_executor_types": [], "require_previous_node_completion": False,
    }

    normalized = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级"), result_view, base])
    assert normalized[-1]["appeal_prompt_content"] == "如果你不认可本次绩效结果，请详细说明复议原因并提供事实依据"
    assert normalized[-1]["appeal_reason_instruction"] == "请输入复议理由"

    with pytest.raises(TemplateWorkflowValidationError, match="发起复议提示最多 1500 个字符"):
        normalize_workflow_nodes([
            _evaluation("evaluation-1", "实线上级"), result_view,
            {**base, "appeal_prompt_content": "字" * 1501},
        ])

    with pytest.raises(TemplateWorkflowValidationError, match="复议填写说明最多 1000 个字符"):
        normalize_workflow_nodes([
            _evaluation("evaluation-1", "实线上级"), result_view,
            {**base, "appeal_reason_instruction": "字" * 1001},
        ])


def test_result_reconsideration_executor_config_normalizes_people_and_levels():
    config = normalize_executor_config({
        "mode": "MULTI_ROLE",
        "roles": [
            {"type": "SPECIFIED_PERSON", "people": [
                {"employee_no": "E1", "display_name": "张三"},
                {"employee_no": "E1", "display_name": "张三（重复）"},
            ]},
            {"type": "DEPARTMENT_HEAD", "levels": ["LEVEL_1_DEPARTMENT", "CURRENT_DEPARTMENT"]},
            {"type": "REAL_LINE_MANAGER", "levels": ["LEVEL_1_MANAGER", "DIRECT_MANAGER"]},
        ],
    })

    assert config["roles"] == [
        {"type": "REAL_LINE_MANAGER", "levels": ["DIRECT_MANAGER", "LEVEL_1_MANAGER"]},
        {"type": "DEPARTMENT_HEAD", "levels": ["CURRENT_DEPARTMENT", "LEVEL_1_DEPARTMENT"]},
        {"type": "SPECIFIED_PERSON", "people": [{"employee_no": "E1", "display_name": "张三"}]},
    ]


@pytest.mark.parametrize("config", [
    {"mode": "MULTI_ROLE", "roles": []},
    {"mode": "MULTI_ROLE", "roles": [{"type": "REAL_LINE_MANAGER", "levels": []}]},
    {"mode": "MULTI_ROLE", "roles": [{"type": "DEPARTMENT_HEAD", "levels": ["UNKNOWN"]}]},
    {"mode": "MULTI_ROLE", "roles": [{"type": "SPECIFIED_PERSON", "people": []}]},
])
def test_result_reconsideration_executor_config_requires_valid_selection(config):
    with pytest.raises(ValueError):
        normalize_executor_config(config)


def test_workflow_accepts_more_than_nine_nodes():
    normalized = normalize_workflow_nodes([
        _evaluation(f"evaluation-{index}", "实线上级")
        for index in range(10)
    ])

    assert len(normalized) == 10
    assert [node["order"] for node in normalized] == list(range(1, 11))


@pytest.mark.parametrize("page_name", [None, "页面名称", "字" * 100])
def test_content_page_name_dto_accepts_nullable_name_with_max_length(page_name):
    node = WorkflowNode.model_validate({
        **_evaluation("evaluation-1", "实线上级"), "content_page_name": page_name,
    })

    assert node.content_page_name == page_name
    assert node.model_dump(exclude_unset=True)["content_page_name"] == page_name


def test_content_page_name_dto_distinguishes_omission_from_explicit_null():
    node = WorkflowNode.model_validate(_evaluation("evaluation-1", "实线上级"))

    assert node.content_page_name is None
    assert node.model_dump()["content_page_name"] is None
    assert "content_page_name" not in node.model_dump(exclude_unset=True)
    with pytest.raises(ValidationError):
        WorkflowNode.model_validate({**node.model_dump(), "content_page_name": "字" * 101})


@pytest.mark.parametrize("page_name", [None, "  页面名称 \t", "字" * 100])
def test_content_page_name_normalization_is_independent_of_node_and_content_names(page_name):
    raw = {
        **_evaluation("evaluation-1", "实线上级"),
        "name": "环节名称",
        "content_page_name": page_name,
        "content": [{"id": "content-1", "name": "内容名称", "items": []}],
    }

    node = normalize_workflow_nodes([raw])[0]

    assert node["content_page_name"] == (page_name.strip() if page_name is not None else None)
    assert node["name"] == "环节名称"
    assert node["content"][0]["name"] == "内容名称"
    assert raw["content_page_name"] == page_name
    assert normalize_workflow_nodes([_evaluation("legacy", "实线上级")])[0]["content_page_name"] is None


@pytest.mark.parametrize("page_name", ["", " \t\n ", "字" * 101])
def test_content_page_name_normalization_rejects_empty_or_overlong_name(page_name):
    with pytest.raises(TemplateWorkflowValidationError, match="页面名称长度必须为 1-100") as exc:
        normalize_workflow_nodes([{
            **_evaluation("evaluation-1", "实线上级"), "content_page_name": page_name,
        }])

    assert exc.value.node_id == "evaluation-1"


@pytest.mark.asyncio
async def test_content_page_name_service_save_reopen_and_audit(workflow_save_setup):
    service, db = workflow_save_setup
    raw = {
        **_evaluation("evaluation-1", "实线上级"), "include_final_result": True,
        "content_page_name": "  自定义页面  ",
        "content": [{"id": "content-1", "name": "内容名称", "items": []}],
    }

    record = await service.save_nodes(77, [raw], actor_type="PORTAL_USER", actor_ref="9")
    db.workflow = record
    record.cycle_count = 0
    record.project_count = 0
    reopened, _, _ = await service.get_nodes(77)

    assert record.nodes[0]["content_page_name"] == "自定义页面"
    assert reopened[0]["content_page_name"] == "自定义页面"
    assert reopened[0]["name"] == "evaluation-1"
    assert reopened[0]["content"][0]["name"] == "内容名称"
    assert db.commits == 1
    assert len(db.added) == 2
    audit = db.added[1]
    assert audit.event_type == "PERFORMANCE_TEMPLATE_WORKFLOW_UPDATED"
    assert audit.before_state == {"nodes": []}
    assert audit.after_state["nodes"][0]["content_page_name"] == "自定义页面"


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit_null", [False, True])
async def test_content_page_name_service_omission_preserves_and_null_resets(workflow_save_setup, explicit_null):
    service, db = workflow_save_setup
    old = {
        **_evaluation("evaluation-1", "实线上级"), "include_final_result": True,
        "content_page_name": "已有页面名称",
    }
    db.workflow = PerformanceTemplateWorkflow(
        template_id=77, nodes=[old], content_library=[], cycle_count=0, project_count=0,
    )
    incoming = {**_evaluation("evaluation-1", "实线上级"), "include_final_result": True, "name": "新环节名称"}
    if explicit_null:
        incoming["content_page_name"] = None

    record = await service.save_nodes(77, [incoming], actor_type="PORTAL_USER", actor_ref="9")
    reopened, _, _ = await service.get_nodes(77)
    expected = None if explicit_null else "已有页面名称"

    assert record.nodes[0]["content_page_name"] == expected
    assert reopened[0]["content_page_name"] == expected
    assert reopened[0]["name"] == "新环节名称"
    assert db.added[0].before_state["nodes"][0]["content_page_name"] == "已有页面名称"
    assert db.added[0].after_state["nodes"][0]["content_page_name"] == expected
    assert db.commits == 1


@pytest.mark.asyncio
async def test_content_page_name_patch_get_preserves_omitted_and_resets_null(workflow_save_setup, monkeypatch):
    service, db = workflow_save_setup
    final = {**_evaluation("evaluation-1", "实线上级"), "include_final_result": True}
    legacy = _evaluation("legacy", "被评估人")
    db.workflow = PerformanceTemplateWorkflow(
        template_id=77, nodes=[final, legacy], content_library=[], cycle_count=0, project_count=0,
    )
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    for supplied, expected in (({"content_page_name": "  页面一  "}, "页面一"), ({}, "页面一"), ({"content_page_name": None}, None)):
        payload = WorkflowUpdate.model_validate({"nodes": [{**final, **supplied}, legacy]})
        patched = await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
        fetched = await templates_router.get_template_workflow(77, _template_admin_context(), db)

        assert patched.model_dump()["nodes"][0]["content_page_name"] == expected
        assert fetched.model_dump()["nodes"][0]["content_page_name"] == expected
        assert fetched.model_dump()["nodes"][1]["content_page_name"] is None
        assert fetched.nodes[0].name == final["name"]
    assert db.commits == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("page_name", ["", " \t\n ", "字" * 101])
async def test_content_page_name_service_rejects_without_write(workflow_save_setup, page_name):
    service, db = workflow_save_setup
    old = {**_evaluation("evaluation-1", "实线上级"), "include_final_result": True, "content_page_name": "原页面"}
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[old], content_library=[])

    with pytest.raises(TemplateWorkflowValidationError):
        await service.save_nodes(77, [{**old, "content_page_name": page_name}], actor_type="PORTAL_USER", actor_ref="9")

    assert db.workflow.nodes == [old]
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("page_name", ["", " \t "])
async def test_content_page_name_patch_rejects_blank_with_canonical_422(workflow_save_setup, monkeypatch, page_name):
    service, db = workflow_save_setup
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    payload = WorkflowUpdate.model_validate({"nodes": [{
        **_evaluation("evaluation-1", "实线上级"), "include_final_result": True, "content_page_name": page_name,
    }]})

    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)

    assert exc.value.status_code == 422
    assert exc.value.detail == {
        "code": "TEMPLATE_WORKFLOW_INVALID", "message": "页面名称长度必须为 1-100", "node_id": "evaluation-1",
    }
    assert db.added == []
    assert db.commits == 0


@pytest.mark.asyncio
async def test_content_page_name_patch_allows_cycle_used_workflow_edit(workflow_save_setup, monkeypatch):
    """页面名称是展示配置，不属 workflow 结构——模板使用后仍可编辑（REA 实测可编辑）"""
    service, db = workflow_save_setup
    old = {**_evaluation("evaluation-1", "实线上级"), "include_final_result": True, "content_page_name": "原页面"}
    db.cycle_usage = 1
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[old], content_library=[], cycle_count=1, project_count=0)
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    payload = WorkflowUpdate.model_validate({"nodes": [{**old, "content_page_name": "新页面"}]})

    await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)

    assert db.workflow.nodes[0]["content_page_name"] == "新页面"
    assert db.added and db.added[0].after_state["nodes"][0]["content_page_name"] == "新页面"
    assert db.commits == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_modify", [False, True])
async def test_calibration_settings_patch_get_roundtrip_without_copying_final_content(workflow_save_setup, monkeypatch, allow_modify):
    from copy import deepcopy

    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[], content_library=[], cycle_count=0, project_count=0)
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    source = _view_source_content(content_type="work_summary", items=[{"id": "item", "settings": {"mode": "view", "required": False}}])
    original = deepcopy(source)
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [source]}
    overrides = {source["content_id"]: {"settings": {"hideDescription": True}, "items": {"item": {"allowModify": allow_modify, "hideName": True, "hideDescription": False, "levelRulesEnabled": True}}}}
    calibration = {**_evaluation("cal", "在项目配置时指定"), "node_type": "calibration", "content": [], "calibration_settings": overrides}
    payload = WorkflowUpdate.model_validate({"nodes": [final, calibration]})
    patched = await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    fetched = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    for response in (patched, fetched):
        assert response.nodes[1].model_dump()["calibration_settings"] == overrides
        assert response.nodes[1].content == []
        assert response.nodes[0].content == [original]
        assert response.content_library == [original]
    assert db.commits == 1
    assert db.added[0].after_state["nodes"][1]["calibration_settings"] == overrides
    assert source == original


@pytest.mark.asyncio
@pytest.mark.parametrize("clear", [False, True])
async def test_calibration_settings_omission_preserves_and_empty_resets(workflow_save_setup, clear):
    service, db = workflow_save_setup
    final = {**_evaluation("final", "实线上级"), "include_final_result": True}
    overrides = {"summary": {"items": {"item": {"allowModify": False}}}}
    calibration = {**_evaluation("cal", "在项目配置时指定"), "node_type": "calibration", "calibration_settings": overrides}
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[final, calibration], content_library=[], cycle_count=0, project_count=0)
    incoming = {key: value for key, value in calibration.items() if key != "calibration_settings"}
    if clear:
        incoming["calibration_settings"] = {}
    record = await service.save_nodes(77, [final, incoming], actor_type="PORTAL_USER", actor_ref="9")
    reopened, _, _ = await service.get_nodes(77)
    assert record.nodes[1]["calibration_settings"] == ({} if clear else overrides)
    assert reopened[1]["calibration_settings"] == ({} if clear else overrides)


@pytest.mark.parametrize("settings", [
    {"summary": {"items": {"item": {"allowModify": "false"}}}},
    {"summary": {"items": {"item": {"mode": "fill"}}}},
    {"summary": {"items": {"item": {"required": True}}}},
])
def test_calibration_settings_contract_rejects_inherited_fields_and_non_boolean(settings):
    with pytest.raises(ValidationError):
        WorkflowNode.model_validate({**_evaluation("cal", "在项目配置时指定"), "node_type": "calibration", "calibration_settings": settings})


@pytest.mark.asyncio
async def test_calibration_settings_patch_keeps_cycle_used_workflow_locked(workflow_save_setup, monkeypatch):
    service, db = workflow_save_setup
    final = {**_evaluation("final", "实线上级"), "include_final_result": True}
    calibration = {**_evaluation("cal", "在项目配置时指定"), "node_type": "calibration"}
    db.cycle_usage = 1
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[final, calibration], content_library=[], cycle_count=1, project_count=0)
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    payload = WorkflowUpdate.model_validate({"nodes": [final, {**calibration, "calibration_settings": {"summary": {"items": {"item": {"allowModify": False}}}}}]})
    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_workflow(77, payload, _template_admin_context(), db)
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "TEMPLATE_WORKFLOW_LOCKED"
    assert db.commits == 0
    assert db.added == []

@pytest.mark.asyncio
async def test_result_view_content_region_order_round_trips_and_rejects_invalid_order(workflow_save_setup):
    service, db = workflow_save_setup
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": []}
    reference_one = {"content_id": "reference-one", "type": "reference", "name": "来源一", "description": "", "items": [], "content_slot": "reference", "reference_kind": "more", "reference_value": "okr"}
    reference_two = {"content_id": "reference-two", "type": "reference", "name": "来源二", "description": "", "items": [], "content_slot": "reference", "reference_kind": "more", "reference_value": "more_reference"}
    view = {**default_workflow_nodes()[1], "content": [reference_one, reference_two], "content_region_order": ["reference:reference-two", "result", "reference:reference-one"]}

    record = await service.save_nodes(77, [final, view], actor_type="PORTAL_USER", actor_ref="9")
    assert record.nodes[1]["content_region_order"] == view["content_region_order"]
    with pytest.raises(TemplateWorkflowValidationError, match="内容区域顺序不合法"):
        await service.save_nodes(77, [final, {**view, "content_region_order": ["result", "result", "reference:reference-one"]}], actor_type="PORTAL_USER", actor_ref="9")


@pytest.mark.parametrize(("label", "role_code", "executor_type"), [("360°评估人", "assessment.reviewer_360", "REVIEWER_360"), ("指标评价人", "assessment.metric_evaluator", "INDICATOR_EVALUATOR"), ("虚线上级", "assessment.dotted_manager", "VIRTUAL_LINE_MANAGER"), ("被评估人", "assessment.reviewee", "SUBJECT")])
def test_executor_identity_repairs_stale_manager_type(label, role_code, executor_type):
    node = {**_evaluation("evaluation-1", label), "executor_types": ["DIRECT_MANAGER"]}
    normalized = normalize_workflow_nodes([node])[0]
    assert normalized["executor_role_code"] == role_code
    assert normalized["executor_types"] == [executor_type]


def test_calibration_identity_is_the_directory_calibrator_not_a_new_role():
    normalized = normalize_workflow_nodes([_evaluation("evaluation-1", "实线上级"), {"node_type": "calibration", "node_id": "calibration-1", "name": "校准", "order": 2}])[1]
    assert normalized["executor_role_code"] == "assessment.calibrator"
    assert normalized["executor_types"] == ["PROJECT_CONFIGURED"]
    assert normalized["executor_label"] == "在项目配置时指定"


def test_workflow_rejects_unknown_role_code_and_uses_stable_identity_over_label():
    node = {**_evaluation("evaluation-1", "实线上级"), "executor_role_code": "custom.unknown"}
    with pytest.raises(TemplateWorkflowValidationError, match="角色编码"):
        normalize_workflow_nodes([node])
    node["executor_role_code"] = "assessment.reviewer_360"
    normalized = normalize_workflow_nodes([node])[0]
    assert normalized["executor_label"] == "360°评估人"
    assert normalized["executor_types"] == ["REVIEWER_360"]


def _used_display_workflow(db):
    content = _view_source_content(content_type="custom", name="原内容", items=[
        {"id": "question", "kind": "fill", "questionType": "tag", "label": "原题目", "hint": "原提示", "options": [{"id": "a", "label": "A"}], "settings": {"mode": "fill", "required": True}},
        {"id": "notice-item", "kind": "prompt", "prompt": _prompt_content()["prompt"]},
    ])
    final = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [deepcopy(content), _prompt_content()]}
    other = {**_evaluation("other", "被评估人"), "content": [{**deepcopy(content), "settings": {"hideDescription": True}, "items": [{**deepcopy(content["items"][0]), "settings": {"mode": "hidden", "required": False}}, deepcopy(content["items"][1])]}]}
    view = {**default_workflow_nodes()[1], "content": [{"content_id": "ref", "type": "reference", "items": [], "name": "final", "description": "", "content_slot": "reference", "reference_kind": "node", "reference_value": "final"}]}
    reconsider = {**_evaluation("appeal", "HRBP"), "node_type": "result_reconsideration"}
    calibration = {**_evaluation("cal", "在项目配置时指定"), "node_type": "calibration", "calibration_settings": {content["content_id"]: {"items": {"question": {"allowModify": False}}}}}
    nodes = [final, other, view, reconsider, calibration]
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=deepcopy(nodes), content_library=[deepcopy(content), _prompt_content()], cycle_count=0, project_count=0)
    db.project_usage = 1
    return nodes, deepcopy(db.workflow.content_library)


@pytest.mark.asyncio
async def test_used_template_display_leaves_save_get_and_sync_only_matching_snapshot(workflow_save_setup, monkeypatch):
    from app.performance.calibration_service import calibration_template
    from app.performance.self_summary_service import build_self_summary_schema
    from app.performance.template_workflow_service import normalize_workflow_nodes

    service, db = workflow_save_setup
    nodes, library = _used_display_workflow(db)
    snapshot_node = normalize_workflow_nodes(nodes)[0]
    snapshot_node["content"][0]["items"][0]["hydrated_question"] = {"schema": ["keep"]}
    snapshot_node["content"][0]["items"][0]["settings"]["hideName"] = True
    snapshot_node["content"].append(_view_source_content("unrelated"))
    schema = build_self_summary_schema(snapshot_node)
    answers = {"question": ["a"]}
    snapshot = SimpleNamespace(node_id="final", config={"template": deepcopy(snapshot_node), "time": {"end_at": "old"}, "answers": deepcopy(answers), "schema": deepcopy(schema), "future": {"keep": True}})
    calibration_snapshot = SimpleNamespace(node_id="cal", config={"template": calibration_template(nodes[-1], nodes[0], library), "calibration": {"assignments": ["keep"]}})
    db.snapshots = [snapshot, calibration_snapshot]
    before = deepcopy(snapshot.config)
    cal_before = deepcopy(calibration_snapshot.config)
    library[0]["name"] = "新内容"
    library[0]["items"][0].update(label="新题目", hint="新提示")
    library[0]["items"][1]["prompt"].update(content="新题间提示", color="#fff")
    library[1]["prompt"].update(content="新页面提示", title="标题", showIcon=False)
    nodes[0]["content"][0]["settings"] = {"hideDescription": True}
    nodes[0]["content"][0]["items"][0]["settings"]["allowView"] = False
    nodes[0]["content"][1]["prompt"]["onlyWhenFilling"] = True
    nodes[2]["content"][0]["reference_settings"] = {"page_name": "参考页", "content_settings": {library[0]["content_id"]: {"root": {"hideDescription": True}, "items": {"question": {"allowView": False, "onlyWhenFilling": True}}}}}
    nodes[3].update(appeal_prompt_content="新复议提示", appeal_reason_instruction="新填写说明", show_result_and_modify=False)
    nodes[-1]["calibration_settings"][library[0]["content_id"]]["items"]["question"]["hideName"] = True
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    patched = await templates_router.update_template_workflow(77, WorkflowUpdate.model_validate({"nodes": nodes, "content_library": library}), _template_admin_context(), db)
    fetched = await templates_router.get_template_workflow(77, _template_admin_context(), db)
    assert patched.model_dump() == fetched.model_dump()
    assert fetched.usage_summary.project_count == 1
    assert fetched.editable_scope.workflow is False
    assert fetched.editable_scope.reference_and_prompt_content is True
    assert fetched.nodes[3].show_result_and_modify is False
    assert fetched.nodes[0].content[0]["name"] == "新内容"
    assert fetched.nodes[1].content[0]["name"] == "新内容"
    assert fetched.nodes[1].content[0]["items"][0]["settings"] == {"mode": "hidden", "required": False}
    assert fetched.nodes[1].content[0]["settings"] == {"hideDescription": True}
    synced = snapshot.config["template"]["content"][0]
    assert synced["items"][0]["label"] == "新题目"
    assert synced["items"][0]["hint"] == "新提示"
    assert synced["items"][0]["settings"] == {"mode": "fill", "required": True, "hideName": True, "allowView": False}
    assert synced["items"][0]["hydrated_question"] == {"schema": ["keep"]}
    assert snapshot.config["template"]["content"][-1] == before["template"]["content"][-1]
    assert {key: value for key, value in snapshot.config.items() if key != "template"} == {key: value for key, value in before.items() if key != "template"}
    cal_item = calibration_snapshot.config["template"]["content"][0]["items"][0]
    assert cal_item["label"] == "新题目"
    assert cal_item["settings"]["allowModify"] is False
    assert cal_item["settings"]["mode"] == "view"
    assert cal_item["settings"]["hideName"] is True
    assert calibration_snapshot.config["calibration"] == cal_before["calibration"]
    assert db.commits == 1
    sql = [str(statement) for statement in db.statements]
    assert sql[0].startswith("SELECT performance_templates.id") and "FOR UPDATE" in sql[0]
    assert "performance_template_workflows" in sql[1] and "FOR UPDATE" in sql[1]
    project_lock = next(i for i, statement in enumerate(sql) if statement.startswith("SELECT performance_projects.id") and "FOR UPDATE" in statement)
    snapshot_lock = next(i for i, statement in enumerate(sql) if statement.startswith("SELECT performance_project_node_snapshots") and "FOR UPDATE" in statement)
    assert project_lock < snapshot_lock
    assert not any("LOCK TABLE" in statement for statement in sql)


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["executor", "write", "node-order", "node-add", "item-add", "item-remove", "content-add", "content-remove", "rating-reference", "type", "options", "mode", "required", "allowModify", "binding", "unknown", "library-remove"])
async def test_used_template_locked_changes_fail_whole_patch(workflow_save_setup, monkeypatch, target):
    service, db = workflow_save_setup
    nodes, library = _used_display_workflow(db)
    before_nodes, before_library = deepcopy(db.workflow.nodes), deepcopy(db.workflow.content_library)
    library[0]["name"] = "合法展示修改也不得部分保存"
    item = nodes[0]["content"][0]["items"][0]
    if target == "executor":
        nodes[0]["executor_types"] = ["LEVEL_2_MANAGER"]
    elif target == "write":
        nodes[0]["include_final_result"], nodes[1]["include_final_result"] = False, True
    elif target == "node-order":
        nodes[0], nodes[1] = nodes[1], nodes[0]
    elif target == "node-add":
        nodes.append(_evaluation("added", "实线上级"))
    elif target == "item-add":
        nodes[0]["content"][0]["items"].append({"id": "new"})
    elif target == "item-remove":
        nodes[0]["content"][0]["items"].pop(0)
    elif target == "content-add":
        nodes[0]["content"].append(_view_source_content("added"))
    elif target == "content-remove":
        nodes[0]["content"].pop(0)
    elif target == "rating-reference":
        nodes[0]["content"][0]["ratingOptionId"] = "999"
    elif target == "type":
        item["questionType"] = "text"
    elif target == "options":
        item["options"][0]["label"] = "变更选项"
    elif target in {"mode", "required"}:
        item["settings"][target] = "view" if target == "mode" else False
    elif target == "allowModify":
        nodes[-1]["calibration_settings"][library[0]["content_id"]]["items"]["question"]["allowModify"] = True
    elif target == "binding":
        nodes[0]["content_bindings"] = {"fill": ["notice"]}
    elif target == "unknown":
        item["settings"]["futureWriteSetting"] = True
    else:
        library.pop(0)
    monkeypatch.setattr(templates_router, "PerformanceTemplateWorkflowService", lambda _db: service)
    with pytest.raises(HTTPException) as exc:
        await templates_router.update_template_workflow(77, WorkflowUpdate.model_validate({"nodes": nodes, "content_library": library}), _template_admin_context(), db)
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "TEMPLATE_WORKFLOW_LOCKED"
    assert exc.value.detail["message"]
    assert db.workflow.nodes == before_nodes
    assert db.workflow.content_library == before_library
    assert db.added == [] and db.commits == 0


@pytest.mark.asyncio
async def test_used_template_legacy_default_expansion_is_noop(workflow_save_setup):
    service, db = workflow_save_setup
    content = _view_source_content(content_type="custom", items=[{"id": "question", "label": "题目"}])
    node = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [deepcopy(content)]}
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[node], content_library=[content])
    db.project_usage = 1
    db.snapshots = [SimpleNamespace(node_id="final", config={"template": deepcopy(node), "answers": {"question": "keep"}})]
    before_snapshot = deepcopy(db.snapshots[0].config)
    incoming = deepcopy(node)
    incoming["content"][0]["settings"] = {"allowMultiple": False, "hideDescription": False}
    incoming["content"][0]["items"][0]["settings"] = {"mode": "fill", "required": True, "hideName": False}
    record = await service.save_nodes(77, [incoming], content_library=[content], actor_type="SYSTEM_ACCOUNT", actor_ref="7")
    assert record.nodes[0]["content"][0]["items"][0]["settings"]["required"] is True
    assert db.snapshots[0].config == before_snapshot
    assert db.commits == 1


@pytest.mark.asyncio
async def test_usage_uses_cycle_json_legacy_fk_and_project_reference_not_cached_counts(workflow_save_setup):
    from sqlalchemy.dialects import postgresql

    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=default_workflow_nodes(), content_library=[], cycle_count=99, project_count=99)
    assert (await service.get_nodes(77))[1:] == (0, 0)
    db.cycle_usage, db.project_usage = 2, 3
    assert (await service.get_nodes(77))[1:] == (2, 3)
    sql = [str(statement.compile(dialect=postgresql.dialect())) for statement in db.statements]
    assert any("performance_cycles.template_id =" in value and "performance_cycles.template_ids @>" in value for value in sql)
    assert any("performance_projects.settings ->>" in value and "count(*)" in value for value in sql)
    assert templates_router._response(77, default_workflow_nodes(), 0, 1).editable_scope.workflow is False


@pytest.mark.asyncio
async def test_ref_semester_activity_guard_returns_empty_without_scalars(workflow_save_setup):
    """测试替身 execute 无 scalars 时，明细查询返回空列表而非抛错（真实 DB 分组逻辑另行验证）。"""
    service, db = workflow_save_setup
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=default_workflow_nodes(), content_library=[])
    assert await service.ref_semester_activity(77) == []
    # guard 分支应提前返回，不追加 project 查询
    assert all("performance_projects" not in str(statement) for statement in db.statements)


@pytest.mark.asyncio
async def test_ref_semester_activity_response_model_roundtrip():
    payload = [
        {"semester_id": 1, "semester_name": "2025年全年度绩效考核", "activities": [
            {"project_id": 10, "project_name": "新疆项目", "status": "STARTED"},
            {"project_id": 11, "project_name": "海南项目", "status": "ARCHIVED"},
        ]},
    ]
    response = templates_router.WorkflowResponse(
        template_id=77,
        usage_summary=templates_router.UsageSummary(cycle_count=1, project_count=2),
        editable_scope=templates_router.EditableScope(workflow=False, data_write_settings=False, reference_and_prompt_content=True),
        nodes=default_workflow_nodes(),
        ref_semester_activity=payload,
    )
    data = response.model_dump()
    assert data["ref_semester_activity"][0]["semester_name"] == "2025年全年度绩效考核"
    assert data["ref_semester_activity"][0]["activities"][0]["status"] == "STARTED"
    assert data["usage_summary"] == {"cycle_count": 1, "project_count": 2}


@pytest.mark.asyncio
async def test_display_sync_failure_does_not_commit_template_or_audit(workflow_save_setup, monkeypatch):
    service, db = workflow_save_setup
    nodes, library = _used_display_workflow(db)
    library[0]["name"] = "新名称"

    async def fail_sync(*_args):
        raise RuntimeError("snapshot write failed")

    monkeypatch.setattr(service, "sync_project_display", fail_sync)
    with pytest.raises(RuntimeError, match="snapshot write failed"):
        await service.save_nodes(77, nodes, content_library=library, actor_type="SYSTEM_ACCOUNT", actor_ref="7")
    assert db.commits == 0


@pytest.mark.asyncio
async def test_executor_directory_must_contain_active_system_assessment_roles():
    from app.performance.assessment_roles import validate_executor_roles
    class Db:
        def __init__(self, role):
            self.role = role
        async def execute(self, _query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [self.role]))
    role = SimpleNamespace(code="assessment.calibrator", is_system=True, is_active=True, role_type="ASSESSMENT")
    nodes = [{"executor_role_code": role.code}]
    await validate_executor_roles(Db(role), nodes)
    for changes in ({"is_active": False}, {"is_system": False}, {"role_type": "MANAGEMENT"}):
        with pytest.raises(ValueError, match="角色目录"):
            await validate_executor_roles(Db(SimpleNamespace(**{**vars(role), **changes})), nodes)


@pytest.mark.asyncio
async def test_used_template_reference_prompt_membership_order_syncs_finished_and_legacy_snapshots(workflow_save_setup):
    from app.performance.self_summary_service import build_self_summary_schema

    service, db = workflow_save_setup
    nodes, library = _used_display_workflow(db)
    snapshot_template = normalize_workflow_nodes(nodes)[0]
    snapshot_template["content"][0]["items"][0]["hydrated"] = {"keep": True}
    snapshot_template["content_bindings"] = {"fill": [library[0]["content_id"], "notice"]}
    snapshot = SimpleNamespace(node_id="final", name="final", status="completed", config={"template": snapshot_template, "time": "keep", "answers": {"question": ["a"]}})
    view_snapshot = SimpleNamespace(node_id=nodes[2]["node_id"], config={"template": deepcopy(nodes[2])})
    legacy = SimpleNamespace(node_id="final", config={"template": {"content": [], "future": "keep"}, "answers": {"question": "keep"}})
    db.snapshots = [snapshot, view_snapshot, legacy]
    frozen_answers = deepcopy(snapshot.config["answers"])
    nodes[0].update(name="新环节名", description="新描述", content_page_name="新页面")
    library[0].update(name="新内容名", description="新内容描述")
    library[0]["items"].insert(0, {"id": "intro", "kind": "prompt", "prompt": {**_prompt_content()["prompt"], "scope": "cycle"}})
    library[0]["items"] = [item for item in library[0]["items"] if item.get("kind") != "prompt" or item["id"] == "intro"]
    prompt = _prompt_content("new-notice", prompt={**_prompt_content()["prompt"], "scope": "cycle", "showIcon": False})
    okr = {"content_id": "okr", "type": "reference", "content_slot": "reference", "reference_kind": "more", "reference_value": "okr", "items": []}
    nodes[0]["content"] = [okr, prompt, nodes[0]["content"][0]]
    nodes[2]["content"] = [deepcopy(okr)]
    library = [library[0], prompt]
    await service.save_nodes(77, nodes, content_library=library, actor_type="SYSTEM_ACCOUNT", actor_ref="7")
    synced = snapshot.config["template"]
    assert [content["content_id"] for content in synced["content"]] == ["okr", "new-notice", library[0]["content_id"]]
    assert [item["id"] for item in synced["content"][2]["items"]] == ["intro", "question"]
    assert synced["content"][2]["items"][1]["hydrated"] == {"keep": True}
    assert synced["content"][2]["description"] == "新内容描述"
    assert synced["content_bindings"]["reference"] == ["okr"]
    assert "notice" not in synced["content_bindings"]["fill"]
    assert snapshot.name == "新环节名" and snapshot.status == "completed"
    assert synced["content_page_name"] == "新页面"
    assert snapshot.config["answers"] == frozen_answers and snapshot.config["time"] == "keep"
    assert [content["content_id"] for content in view_snapshot.config["template"]["content"]] == ["okr"]
    assert [content["content_id"] for content in legacy.config["template"]["content"]] == ["okr", "new-notice"]
    assert build_self_summary_schema(legacy.config["template"]) == []
    assert legacy.config["template"]["future"] == "keep"
    assert legacy.config["answers"] == {"question": "keep"}
    sql = [str(statement) for statement in db.statements]
    assert not any("performance_projects.status" in statement for statement in sql if "FOR UPDATE" in statement)
    assert db.commits == 1


@pytest.mark.asyncio
async def test_used_template_more_reference_reopens_from_synced_display_snapshot(workflow_save_setup):
    from app.performance import projects_router as routes

    service, db = workflow_save_setup
    nodes, library = _used_display_workflow(db)
    snapshot = SimpleNamespace(node_id="final", name="final", node_type="evaluation", config={"template": deepcopy(nodes[0]), "answers": {"question": "keep"}})
    db.snapshots = [snapshot]
    assert routes._snapshot_more_reference(snapshot) is None

    units = {"performance": {"viewable": False}, "transaction": {"name": "新版资料"}, "import": {"viewable": False}}
    nodes[0]["content"].append(_more_reference(reference_settings={"page_name": "协作资料", "more_reference_units": units}))
    await service.save_nodes(77, nodes, content_library=library, actor_type="SYSTEM_ACCOUNT", actor_ref="7")
    assert routes._snapshot_more_reference(snapshot) == ("协作资料", units)
    assert snapshot.config["answers"] == {"question": "keep"}

    nodes[0]["content"].pop()
    await service.save_nodes(77, nodes, content_library=library, actor_type="SYSTEM_ACCOUNT", actor_ref="7")
    assert routes._snapshot_more_reference(snapshot) is None


@pytest.mark.asyncio
async def test_used_template_reorders_stable_business_fields_without_replacing_snapshot_rules(workflow_save_setup):
    service, db = workflow_save_setup
    content = _view_source_content(content_type="custom", items=[
        {"id": "a", "questionType": "text", "settings": {"required": True}},
        {"id": "b", "questionType": "text", "settings": {"required": False}},
    ])
    other_content = _view_source_content("second", "custom", items=[{"id": "c"}])
    node = {**_evaluation("final", "实线上级"), "include_final_result": True, "content": [deepcopy(content), deepcopy(other_content)]}
    db.workflow = PerformanceTemplateWorkflow(template_id=77, nodes=[deepcopy(node)], content_library=[deepcopy(content), deepcopy(other_content)])
    db.project_usage = 1
    db.snapshots = [SimpleNamespace(node_id="final", config={"template": deepcopy(node), "answers": {"a": "A", "b": "B"}})]
    content["items"].reverse()
    node["content"][0]["items"].reverse()
    node["content"].reverse()
    await service.save_nodes(77, [node], content_library=[other_content, content], actor_type="SYSTEM_ACCOUNT", actor_ref="7")
    synced = db.snapshots[0].config
    assert [item["content_id"] for item in synced["template"]["content"]] == ["second", "final-content"]
    assert [item["id"] for item in synced["template"]["content"][1]["items"]] == ["b", "a"]
    assert synced["template"]["content"][1]["items"][1]["settings"] == {"required": True}
    assert synced["answers"] == {"a": "A", "b": "B"}


@pytest.mark.asyncio
@pytest.mark.parametrize("node_type,expected", [("work_summary", ["reference-okr"]), ("evaluation", []), ("calibration", [])])
async def test_work_summary_default_okr_is_readonly_and_does_not_apply_to_other_nodes(monkeypatch, node_type, expected):
    from app.performance import projects_router

    node = SimpleNamespace(node_id="current", node_type=node_type, config={"template": {"content": []}})
    task = SimpleNamespace(id=5, target_employee_no="E1")
    tabs = await projects_router._reference_tabs(task, node, SimpleNamespace(), "E1", object())
    assert [tab["key"] for tab in tabs] == expected
    if tabs:
        assert tabs[0]["okr"] is None and tabs[0]["can_remind"] is False
        assert tabs[0]["form_schema"] == [] and tabs[0]["answers"] == {}


@pytest.mark.asyncio
async def test_reference_tabs_preserve_configured_order_and_okr_policy(monkeypatch):
    from app.performance import projects_router, okr_policy

    more = _more_reference(reference_settings={"page_name": "资料", "more_reference_units": {
        "performance": {"viewable": False}, "transaction": {"name": "变动记录"}, "import": {"viewable": False},
    }})
    contents = [
        {"content_slot": "reference", "reference_kind": "node", "reference_value": "first"},
        more,
        {"content_slot": "reference", "reference_kind": "more", "reference_value": "okr"},
        {"content_slot": "reference", "reference_kind": "node", "reference_value": "last"},
        {**more, "name": "重复项"},
    ]
    async def node_tabs(*args, **kwargs):
        return [{"key": "reference-first"}, {"key": "reference-last"}]
    monkeypatch.setattr(projects_router, "_node_reference_tabs", node_tabs)
    task = SimpleNamespace(id=5, target_employee_no="E1")
    node = SimpleNamespace(node_type="evaluation", node_id="current", config={"template": {"content": contents}})
    project, db = object(), object()
    tabs = await projects_router._reference_tabs(task, node, project, "E2", db)
    assert [tab["key"] for tab in tabs] == ["reference-first", "reference-more_reference", "reference-okr", "reference-last"]
    assert tabs[1]["node_name"] == "资料" and tabs[1]["task_id"] is None
    assert tabs[1]["more_reference_units"] == more["reference_settings"]["more_reference_units"]
    async def deny(actual_db, actual_task, actual_node, actual_project):
        assert (actual_db, actual_task, actual_node, actual_project) == (db, task, node, project)
        return False
    monkeypatch.setattr(okr_policy, "task_okr_access_allowed", deny)
    tabs = await projects_router._reference_tabs(task, node, project, "E2", db)
    assert [tab["key"] for tab in tabs] == ["reference-first", "reference-more_reference", "reference-last"]
    node.config["template"]["content"] = [content for content in contents if content.get("reference_value") != "more_reference"]
    tabs = await projects_router._reference_tabs(task, node, project, "E2", db)
    assert [tab["key"] for tab in tabs] == ["reference-first", "reference-last"]


@pytest.mark.asyncio
async def test_empty_snapshot_template_never_refills_business_fields_from_current_workflow():
    from app.performance.projects_router import _self_summary_template

    class Db:
        async def get(self, *_args):
            raise AssertionError("snapshot must not load current workflow")
    node = SimpleNamespace(node_type="work_summary", config={"template": {"content": [], "future": "keep"}})
    assert await _self_summary_template(SimpleNamespace(), node, Db()) == {"content": [], "future": "keep"}
