from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.config import settings
from app.performance.projects_router import ProjectPayload, _can_manage_project, _review_node_category, _review_node_status
from app.performance.models import PerformanceCycle, PerformanceOtherPermissionSetting
from app.performance.auth_context import PerformanceAccessContext, PerformanceRoleGrant, performance_admin_preview_enabled
from app.performance.project_service import PerformanceProjectService, ProjectValidationError, _parse_time


@pytest.fixture
def reviewer_360_backend(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes, review_360_invites_router as invites, reviewer_360_task_service as service
    from app.performance.models import PerformanceNodeTask, PerformanceProject, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot
    task = PerformanceNodeTask(id=601, project_id=1, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=11,
        task_kind="reviewer_360_invite", target_employee_no="E1", handler_ref="E1", status="pending", answer_version=1,
        answers={}, draft_answers=None, available_at=None, due_at=None, revoked_at=None)
    node = PerformanceProjectNodeSnapshot(id=11, project_id=1, node_id="invite", node_type=task.task_kind, name="邀请", config={})
    target = PerformanceProjectNodeSnapshot(id=12, project_id=1, node_id="feedback", node_type="evaluation", config={"template": {"executor_role_code": "assessment.reviewer_360"}})
    project = PerformanceProject(id=1, cycle_ref="C1", status="STARTED", settings={"flow_settings": {"node_settings": {"feedback": {"invite": {"minimum_invited_count": 2, "exclude_default_invite_from_limit": True}}}}})
    snapshot = PerformanceProjectMemberSnapshot(id=10, project_id=1, cycle_ref="C1", source_snapshot_id=100)
    evaluations = [PerformanceNodeTask(id=701 + i, project_id=1, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=12,
        task_kind="evaluation", target_employee_no="E1", handler_ref=no, status="pending", answer_version=1, revoked_at=None) for i, no in enumerate(["D1", "R1"])]
    events = [SimpleNamespace(id=i, event_type="REVIEWER_360_INVITED", subject_ref=no, actor_ref="E1", event_at=datetime(2026, 1, 1, tzinfo=UTC),
        before_state=None, after_state={"project_id": 1, "node_id": "feedback", "source_type": source, "assigned_by_type": "EMPLOYEE", "assigned_by_ref": "E1"})
        for i, (no, source) in enumerate([("D1", "DEFAULT"), ("R1", "SELF")], 1)]
    people = [SimpleNamespace(employee_no=no, display_name=no, department=None, job_family=None, job_category=None, position_level=None,
        direct_supervisor_employee_no=None, live_employment_status=None, employment_status="在职") for no in ["E1", "D1", "R1", "N1", "N2", "M1"]]
    cycle = SimpleNamespace(allow_delete_360=False)
    class Db:
        commit = AsyncMock()
        refresh = AsyncMock()
        flush = AsyncMock()
        async def get(self, model, key):
            return {PerformanceProject: project, PerformanceProjectMemberSnapshot: snapshot}.get(model)
        async def scalar(self, statement):
            if "performance_cycles" in str(statement):
                return cycle
            return SimpleNamespace(id=10, employee_no="E1", display_name="E1", snapshot_id=snapshot.id)
        async def execute(self, statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        def add(self, event):
            if isinstance(event, PerformanceNodeTask):
                event.id = 800 + len(evaluations)
                event.answer_version = 1
                evaluations.append(event)
    db = Db()
    monkeypatch.setattr(invites, "hydrate_member_identities", AsyncMock())
    monkeypatch.setattr(invites, "_project_nodes", AsyncMock(return_value=[node, target]))
    monkeypatch.setattr(invites, "_invite_tasks", AsyncMock(return_value=evaluations))
    monkeypatch.setattr(invites, "_invite_audit_events", AsyncMock(return_value=events))
    monkeypatch.setattr(invites, "_snapshot_people", AsyncMock(return_value=people))
    monkeypatch.setattr(routes, "_self_summary_task", AsyncMock(return_value=(task, node)))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1")))
    monkeypatch.setattr(routes, "_lock_task_context", AsyncMock())
    monkeypatch.setattr(routes, "_task_edit_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(routes, "_final_result_locked", AsyncMock(return_value=False))
    overdue_policy = routes._overdue_submission_allowed
    monkeypatch.setattr(routes, "_overdue_submission_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(routes, "_self_summary_template", AsyncMock(return_value={"content": []}))
    monkeypatch.setattr(service, "submissions", AsyncMock(return_value=[{"display_name": "真实提交人", "submitted_at": "2026-01-01"}]))
    audits = []
    def append_event(self, event):
        audits.append(event)
        if event.event_type in {"REVIEWER_360_INVITED", "REVIEWER_360_REVOKED"}:
            events.append(SimpleNamespace(id=100 + len(events), event_type=event.event_type, subject_ref=event.subject_ref,
                actor_ref=event.actor_ref, event_at=datetime.now(UTC), before_state=event.before_state, after_state=event.after_state))
    monkeypatch.setattr(routes.PerformanceAuditService, "append_event", append_event)
    return SimpleNamespace(service=service, routes=routes, invites=invites, task=task, node=node, project=project,
        target=target, snapshot=snapshot, db=db, evaluations=evaluations, events=events, people=people, audits=audits, cycle=cycle,
        overdue_policy=overdue_policy)


@pytest.mark.asyncio
async def test_reviewer_360_roster_counts_sources_and_readonly_snapshot(reviewer_360_backend):
    data = reviewer_360_backend
    roster = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert (roster["total"], roster["count"], roster["manual_count"]) == (2, 1, 1)
    assert not roster["items"][0]["can_revoke"] and roster["items"][0]["revoke_disabled_reason"]
    assert roster["items"][1]["can_revoke"] and roster["task_kind"] == "reviewer_360_invite"
    assert roster["can_invite"]
    data.task.answers = {data.service.SNAPSHOT_KEY: roster}
    data.evaluations.clear()
    snapshot = await data.service.roster(data.db, data.task, data.node, data.project, snapshot=True)
    assert snapshot["total"] == 2 and not snapshot["editable"] and not snapshot["can_invite"]
    assert (await data.service.roster(data.db, data.task, data.node, data.project, editable=True))["total"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
async def test_reviewer_360_draft_does_not_complete_and_submit_uses_server_snapshot(reviewer_360_backend, kind):
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = kind
    roster = await data.service.roster(data.db, data.task, data.node, data.project)
    payload = data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=roster["version"], answers={data.service.SNAPSHOT_KEY: {"items": ["forged"]}})
    draft = await data.routes._save_self_summary(601, payload, False, context(), data.db, "evaluation")
    assert data.task.status == "pending" and data.task.submitted_at is None and draft["has_draft"]
    payload.version = 2
    submitted = await data.routes._save_self_summary(601, payload, True, context(), data.db, "evaluation")
    assert data.task.status == "completed" and data.task.completed_at == data.task.submitted_at
    assert submitted["version"] == 3 and not submitted["reviewer_360"]["can_invite"]
    assert data.task.answers[data.service.SNAPSHOT_KEY]["items"][0]["employee_no"] == "D1"
    assert data.audits[-1].event_type == "PERFORMANCE_TASK_SUBMITTED" and data.audits[-1].actor_ref == "E1"
    assert all(task.status == "pending" for task in data.evaluations)


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", ["missing", "list_changed", "evaluation_submitted", "task_version"])
async def test_reviewer_360_submit_rejects_stale_versions_before_writes(reviewer_360_backend, conflict):
    from fastapi import HTTPException
    data = reviewer_360_backend
    roster = await data.service.roster(data.db, data.task, data.node, data.project)
    if conflict == "list_changed": data.events[1].after_state = {**data.events[1].after_state, "source_type": "MANUAL"}
    if conflict == "evaluation_submitted": data.evaluations[0].submitted_at = datetime.now(UTC)
    if conflict == "task_version": data.task.answer_version = 2
    payload = data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=None if conflict == "missing" else roster["version"])
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(601, payload, True, context(), data.db, "evaluation")
    assert error.value.status_code == 409
    data.db.commit.assert_not_awaited()
    assert not data.audits and data.task.status == "pending"


@pytest.mark.asyncio
async def test_reviewer_360_node_ambiguity_and_audit_scope(reviewer_360_backend):
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.invites._project_nodes.return_value.append(SimpleNamespace(id=13, node_id="other", node_type="evaluation", config=data.target.config))
    with pytest.raises(HTTPException) as error:
        await data.service.evaluation_node(data.db, data.project, data.node)
    assert error.value.detail == "REVIEWER_360_NODE_AMBIGUOUS"
    data.node.config = {"template": {"reviewer_360_node_id": "feedback"}}
    assert await data.service.evaluation_node(data.db, data.project, data.node) is data.target
    data.events.append(SimpleNamespace(after_state={"project_id": 2, "node_id": "feedback"}))
    assert len(data.service.scoped_events(data.events, 1, "feedback")) == 2
    assert not data.service.scoped_events(data.events[:2], 1, "other")


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["other_project", "readonly", "not_started", "expired", "snapshot"])
async def test_reviewer_360_task_mutation_context_denies_unsafe_scope(reviewer_360_backend, reason):
    from fastapi import HTTPException
    data = reviewer_360_backend
    if reason == "other_project": data.task.project_id = 2
    if reason == "readonly": data.routes._task_edit_allowed.return_value = False
    if reason == "not_started": data.task.available_at = datetime(2099, 1, 1, tzinfo=UTC)
    if reason == "expired":
        data.task.due_at = datetime(2000, 1, 1, tzinfo=UTC)
        data.routes._overdue_submission_allowed.return_value = False
    if reason == "snapshot": data.snapshot.cycle_ref = "OTHER"
    with pytest.raises(HTTPException):
        await data.service.task_context(data.db, context(), 1, 601, write=True)
    data.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_reviewer_360_delete_remains_denied_without_deleting_drafts(reviewer_360_backend):
    from fastapi import HTTPException
    data = reviewer_360_backend
    roster = await data.service.roster(data.db, data.task, data.node, data.project)
    with pytest.raises(HTTPException) as error:
        await data.invites.revoke_invite(1, "D1", context(), data.db, source_task_id=601, reviewer_360_version=roster["version"])
    assert error.value.status_code == 403 and error.value.detail == "REVIEWER_360_REVOKE_NOT_ENABLED"
    assert len(data.evaluations) == 2 and not data.audits
    data.db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
async def test_reviewer_360_legacy_bindings_keep_frozen_node_and_resolve_content(monkeypatch, kind):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProject, PerformanceTemplateWorkflow
    frozen = {"node_id": "invite", "content_page_name": "冻结标题", "executor_types": ["SUBJECT"], "content_bindings": {"fill": ["notice"]}}
    node = SimpleNamespace(node_type=kind, node_id="invite", config={"template": frozen})
    workflow = SimpleNamespace(nodes=[{"node_id": "invite", "content_page_name": "新标题"}], content_library=[{"id": "notice", "type": "prompt", "prompt": {"content": "配置提示"}}])
    async def get(model, key):
        return SimpleNamespace(settings={"template_id": 2}) if model is PerformanceProject else workflow if model is PerformanceTemplateWorkflow else None
    hydrate = AsyncMock(side_effect=lambda value, db: value)
    monkeypatch.setattr(routes, "hydrate_self_summary_template", hydrate)
    resolved = await routes._self_summary_template(SimpleNamespace(project_id=1), node, SimpleNamespace(get=get))
    assert resolved["content_page_name"] == "冻结标题"
    assert resolved["executor_types"] == ["SUBJECT"]
    assert resolved["content"][0]["prompt"]["content"] == "配置提示"
    assert "content" not in frozen


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
async def test_reviewer_360_detail_snapshot_and_edit_share_task_contract(reviewer_360_backend, monkeypatch, kind):
    from unittest.mock import AsyncMock
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = kind
    data.node.name = "名单确认"
    data.node.config = {"template": {"content_page_name": "名单页面"}}
    stored = await data.service.roster(data.db, data.task, data.node, data.project)
    data.task.answers = {data.service.SNAPSHOT_KEY: stored}
    data.task.submitted_at = datetime(2026, 1, 1, tzinfo=UTC)
    data.task.status = "completed"
    data.evaluations.pop()
    monkeypatch.setattr(data.db, "scalar", AsyncMock(return_value=None))
    monkeypatch.setattr(data.routes, "resolve_subject_visibility_role", AsyncMock(return_value="other"))
    monkeypatch.setattr(data.routes, "load_subject_visibility_rules", AsyncMock(return_value={"other": []}))
    monkeypatch.setattr(data.routes, "_reference_tabs", AsyncMock(return_value=[]))
    monkeypatch.setattr(data.routes.comparison_service, "evaluate_task", AsyncMock(return_value=(None, None)))
    for view, count, writable in [("drawer", 2, False), ("edit", 1, True)]:
        detail = await data.routes._template_task_detail(data.task, data.node, context(), data.db, view=view)
        assert detail["entry_mode"] == "template_task" and detail["task_kind"] == kind
        assert detail["content_page_name"] == "名单页面" and detail["editable"]
        assert detail["reviewer_360"]["total"] == count
        assert detail["reviewer_360"]["editable"] is writable
        assert detail["form_schema"][0]["elements"][0]["data"] == detail["reviewer_360"]
        assert detail["answer_submissions"][0]["display_name"] == "真实提交人"
        assert detail["answers"] == {} and "management_tabs" not in detail
    data.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_reviewer_360_draft_add_reopen_remove_and_form_save_preserves_private_delta(reviewer_360_backend):
    data = reviewer_360_backend
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    result = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1", "N2"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    assert result.accepted_count == 2 and len(data.evaluations) == 2 and not data.audits
    assert data.task.answer_version == 1 and data.task.submitted_at is None
    reopened = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    draft = next(item for item in reopened.items if item.employee_no == "N1")
    assert draft.is_draft and draft.can_revoke and draft.inviter_ref == "E1"
    saved = await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
        reviewer_360_version=reopened.version, answers={data.service.SNAPSHOT_KEY: {"add": {"FORGED": {}}}}), False, context(), data.db, "evaluation")
    assert set(data.service.draft_delta(data.task)["add"]) == {"N1", "N2"}
    assert saved["reviewer_360"]["version"] == reopened.version
    removed = await data.invites.revoke_invite(1, "N1", context(), data.db, source_task_id=601, reviewer_360_version=reopened.version)
    assert data.task.answer_version == 2 and set(data.service.draft_delta(data.task)["add"]) == {"N2"}
    assert removed["version"] != reopened.version and len(data.evaluations) == 2
    payload = data.routes.SelfSummaryAnswersPayload(version=2, reviewer_360_version=removed["version"])
    formal = await data.routes._save_self_summary(601, payload, True, context(), data.db, "evaluation")
    assert {item.handler_ref for item in data.evaluations} == {"D1", "R1", "N2"}
    assert all(not item["is_draft"] for item in formal["reviewer_360"]["items"])
    assert data.task.draft_answers is None
    assert any(event.event_type == "REVIEWER_360_INVITED" and event.subject_ref == "N2" for event in data.audits)


@pytest.mark.asyncio
@pytest.mark.parametrize("denial", [None, "disabled", "invite_node", "not_handler", "not_manager", "submitted", "default", "expired"])
async def test_reviewer_360_effective_revoke_requires_cycle_real_confirmation_window_and_unsubmitted(reviewer_360_backend, denial):
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = "reviewer_360_confirm"
    data.task.handler_ref = "M1"
    data.people[0].direct_supervisor_employee_no = "M1"
    data.node.config = {"template": {"executor_role_code": "assessment.line_manager"}}
    data.cycle.allow_delete_360 = denial != "disabled"
    data.routes.resolve_trusted_performance_actor.return_value.actor_ref = "M1"
    evaluation = data.evaluations[1]
    evaluation.draft_answers = {"text": "保留草稿"}
    if denial == "invite_node": data.task.task_kind = data.node.node_type = "reviewer_360_invite"
    if denial == "not_handler": data.task.handler_ref = "OTHER"
    if denial == "not_manager": data.node.config["template"]["executor_role_code"] = "assessment.reviewee"
    if denial == "submitted": evaluation.submitted_at = datetime.now(UTC)
    if denial == "expired": data.task.due_at = datetime(2000, 1, 1, tzinfo=UTC)
    no = "D1" if denial == "default" else "R1"
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True, actor_ref="M1")
    if denial:
        with pytest.raises(HTTPException):
            await data.invites.revoke_invite(1, no, context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
        assert evaluation.revoked_at is None and evaluation.draft_answers == {"text": "保留草稿"}
        return
    result = await data.invites.revoke_invite(1, no, context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
    assert evaluation.revoked_at is None and data.task.answer_version == 1
    payload = data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=result["version"])
    await data.routes._save_self_summary(601, payload, True, context(), data.db, "evaluation")
    assert evaluation.revoked_at is not None and evaluation.draft_answers == {"text": "保留草稿"}
    assert len(data.evaluations) == 2
    assert any(event.event_type == "REVIEWER_360_REVOKED" for event in data.audits)


@pytest.mark.asyncio
@pytest.mark.parametrize("first,second,enabled,expected", [(4, 2, True, 2), (2, 4, True, 2), (4, 2, False, 4), (None, 2, True, 2), (None, None, True, None)])
async def test_reviewer_360_effective_limits_and_voluntary_exclusion(reviewer_360_backend, first, second, enabled, expected):
    from app.performance.models import PerformanceNodeTask
    data = reviewer_360_backend
    config = data.project.settings["flow_settings"]["node_settings"]["feedback"]["invite"]
    config.update(maximum_invited_count=first, maximum_invite_mode="LIMIT", second_prompt_enabled=enabled,
                  second_prompt_count=second, second_prompt_mode="LIMIT")
    data.evaluations.append(PerformanceNodeTask(id=999, project_id=1, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=12,
        target_employee_no="E1", handler_ref="V1", task_kind="evaluation", status="pending", source_type="VOLUNTARY", answer_version=1))
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert current["effective_limit"] == expected and current["count"] == 1 and current["total"] == 2
    result = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1", "N2"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    assert result.accepted_count == (1 if expected == 2 else 2)
    if expected == 2:
        assert result.reviewer_360["can_invite"] is False and result.reviewer_360["invite_disabled_reason"]


@pytest.mark.asyncio
async def test_reviewer_360_suggested_limits_are_not_submission_gates(reviewer_360_backend):
    data = reviewer_360_backend
    data.project.settings["flow_settings"]["node_settings"]["feedback"]["invite"].update(
        minimum_invited_count=100, maximum_invited_count=1, maximum_invite_mode="SUGGESTED",
        second_prompt_enabled=True, second_prompt_count=1, second_prompt_mode="SUGGESTED")
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    result = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1", "N2"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    assert result.accepted_count == 2 and result.reviewer_360["effective_limit"] is None
    await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
        reviewer_360_version=result.version), True, context(), data.db, "evaluation")
    assert data.task.status == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
@pytest.mark.parametrize("allow,scope,types,manager_allowed", [(False, "ALL", [], False), (True, "ALL", [], True),
    (True, "PARTIAL", ["实线上级"], True), (True, "PARTIAL", ["assessment.project_manager"], False)])
async def test_reviewer_360_executor_policy_applies_candidates_post_and_submit(reviewer_360_backend, kind, allow, scope, types, manager_allowed):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = kind
    data.target.config["template"].update(allow_invite_other_executors=allow, invite_executor_scope=scope, invite_executor_types=types)
    data.people[0].direct_supervisor_employee_no = "M1"
    data.people[3].direct_supervisor_employee_no = "M1"
    manager = SimpleNamespace(id=14, node_id="manager", node_type="evaluation", config={"template": {"executor_role_code": "assessment.line_manager"}})
    data.invites._project_nodes.return_value.append(manager)
    row = SimpleNamespace(node_snapshot_id=14, handler_ref="M1", revoked_at=None)
    data.db.execute = AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [row])))
    candidates = await data.invites.list_candidates(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    assert ("M1" in {item.employee_no for item in candidates.items}) is manager_allowed
    assert "N1" in {item.employee_no for item in candidates.items}
    assert next(item for item in candidates.items if item.employee_no == "N1").relationship
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    result = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["M1", "N1"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    assert result.accepted_count == (2 if manager_allowed else 1)
    if manager_allowed:
        data.target.config["template"]["allow_invite_other_executors"] = False
        with pytest.raises(HTTPException) as error:
            await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=result.version), True, context(), data.db, "evaluation")
        assert error.value.detail == "REVIEWER_360_CANDIDATE_NOT_ALLOWED" and len(data.evaluations) == 2


@pytest.mark.asyncio
async def test_reviewer_360_deltas_isolate_other_confirmers_and_form_versions(reviewer_360_backend):
    from copy import deepcopy
    from app.performance.models import PerformanceNodeTask
    data = reviewer_360_backend
    other = PerformanceNodeTask(id=602, project_id=1, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=11,
        target_employee_no="E1", handler_ref="M1", task_kind="reviewer_360_confirm", status="pending", answer_version=1,
        answers={}, draft_answers={data.service.SNAPSHOT_KEY: {"add": {"N2": {"source_type": "MANUAL", "assigned_by_ref": "M1"}}, "remove": []}})
    preserved = deepcopy(other.draft_answers)
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    added = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    assert other.draft_answers == preserved
    assert "N2" not in {item["employee_no"] for item in added.reviewer_360["items"]}
    await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=added.version), True, context(), data.db, "evaluation")
    assert other.draft_answers == preserved
    after = await data.service.roster(data.db, other, data.node, data.project, editable=True, actor_ref="M1")
    assert {item["employee_no"] for item in after["items"]} == {"D1", "R1", "N1", "N2"}


@pytest.mark.asyncio
@pytest.mark.parametrize("ready", [False, True])
async def test_reviewer_360_previous_completion_guards_reads_and_writes(reviewer_360_backend, ready):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    data = reviewer_360_backend
    previous = SimpleNamespace(id=9, node_id="summary", node_type="work_summary", node_order=1, config={})
    data.node.node_order, data.target.node_order = 2, 3
    data.node.config = {"template": {"require_previous_node_completion": True}}
    data.invites._project_nodes.return_value.insert(0, previous)
    row = SimpleNamespace(status="completed" if ready else "pending", submitted_at=datetime.now(UTC) if ready else None)
    data.db.execute = AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [row])))
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert current["editable"] is ready and current["can_invite"] is ready
    if not ready:
        with pytest.raises(HTTPException):
            await data.service.task_context(data.db, context(), 1, 601, write=True)
        with pytest.raises(HTTPException):
            await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=current["version"]), True, context(), data.db, "evaluation")


@pytest.mark.asyncio
async def test_reviewer_360_default_submit_timing_and_legacy_not_recomputed(reviewer_360_backend):
    data = reviewer_360_backend
    data.people[1].direct_supervisor_employee_no = "E1"
    data.evaluations.clear()
    data.events.clear()
    legacy = await data.service.roster(data.db, data.task, data.node, data.project)
    assert legacy["items"] == []
    data.project.settings["reviewer_360_default_on_submit"] = True
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert current["total"] == 1 and current["items"][0]["is_draft"] and not current["items"][0]["can_revoke"]
    await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
        reviewer_360_version=current["version"]), True, context(), data.db, "evaluation")
    assert len(data.evaluations) == 1 and data.evaluations[0].available_at is None
    assert data.evaluations[0].source_type == "DEFAULT"


@pytest.mark.asyncio
@pytest.mark.parametrize("source,inviter,expected", [("DEFAULT", "E1", "DEFAULT"), ("MANUAL", "E1", "SELF"),
    ("MANUAL", "M1", "MANAGER"), ("MANUAL", "G1", "MANAGER"), ("MANUAL", "N1", "OTHER")])
async def test_reviewer_360_stable_source_codes_use_frozen_supervisor_chain(reviewer_360_backend, source, inviter, expected):
    data = reviewer_360_backend
    data.people[0].direct_supervisor_employee_no = "M1"
    data.people[-1].direct_supervisor_employee_no = "G1"
    data.events[1].after_state.update(source_type=source, assigned_by_ref=inviter)
    current = await data.service.roster(data.db, data.task, data.node, data.project)
    assert next(item for item in current["items"] if item["employee_no"] == "R1")["source_type"] == expected


@pytest.mark.asyncio
async def test_reviewer_360_revoke_submit_detects_evaluation_completion_race(reviewer_360_backend):
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = "reviewer_360_confirm"
    data.task.handler_ref = "M1"
    data.people[0].direct_supervisor_employee_no = "M1"
    data.node.config = {"template": {"executor_role_code": "assessment.line_manager"}}
    data.cycle.allow_delete_360 = True
    data.routes.resolve_trusted_performance_actor.return_value.actor_ref = "M1"
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True, actor_ref="M1")
    removed = await data.invites.revoke_invite(1, "R1", context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
    data.evaluations[1].submitted_at = datetime.now(UTC)
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
            reviewer_360_version=removed["version"]), True, context(), data.db, "evaluation")
    assert error.value.detail == "REVIEWER_360_VERSION_CONFLICT" and data.evaluations[1].revoked_at is None
    refreshed = await data.service.roster(data.db, data.task, data.node, data.project, editable=True, actor_ref="M1")
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
            reviewer_360_version=refreshed["version"]), True, context(), data.db, "evaluation")
    assert error.value.detail == "INVITE_ALREADY_COMPLETED" and data.task.status == "pending"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
@pytest.mark.parametrize("submitted", [False, True])
async def test_reviewer_360_formal_invite_reuses_voluntary_task_and_restores_original_right_on_revoke(reviewer_360_backend, kind, submitted):
    from app.performance.models import PerformanceNodeTask
    from fastapi import HTTPException
    data = reviewer_360_backend
    voluntary = PerformanceNodeTask(id=999, project_id=1, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=12,
        target_employee_no="E1", handler_ref="N1", task_kind="evaluation", status="completed" if submitted else "pending",
        source_type="VOLUNTARY", answer_version=4, answers={"text": "原评价"}, draft_answers={"text": "原草稿"},
        submitted_at=datetime.now(UTC) if submitted else None)
    data.evaluations.append(voluntary)
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert "N1" not in {item["employee_no"] for item in current["items"]}
    result = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    assert voluntary.source_type == "VOLUNTARY" and result.reviewer_360["count"] == 2
    await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=result.version), True, context(), data.db, "evaluation")
    assert len(data.evaluations) == 3 and voluntary.id == 999 and voluntary.source_type == "INVITE"
    assert voluntary.answers == {"text": "原评价"} and voluntary.draft_answers == {"text": "原草稿"} and voluntary.answer_version == 4
    assert (voluntary.submitted_at is not None) is submitted
    if kind == "reviewer_360_confirm":
        data.task.task_kind = data.node.node_type = kind
        data.task.handler_ref = "M1"
        data.people[0].direct_supervisor_employee_no = "M1"
        data.node.config = {"template": {"executor_role_code": "assessment.line_manager"}}
        data.cycle.allow_delete_360 = True
        data.routes.resolve_trusted_performance_actor.return_value.actor_ref = "M1"
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True, actor_ref=data.task.handler_ref)
    if submitted:
        with pytest.raises(HTTPException):
            await data.invites.revoke_invite(1, "N1", context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
        assert voluntary.source_type == "INVITE" and voluntary.revoked_at is None
    else:
        result = await data.invites.revoke_invite(1, "N1", context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
        await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=2,
            reviewer_360_version=result["version"]), True, context(), data.db, "evaluation")
        assert voluntary.source_type == "VOLUNTARY" and voluntary.revoked_at is None
        assert voluntary.draft_answers == {"text": "原草稿"} and voluntary.answers == {"text": "原评价"}
        roster = await data.service.roster(data.db, data.task, data.node, data.project)
        assert "N1" not in {item["employee_no"] for item in roster["items"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
@pytest.mark.parametrize("late_source", [False, True])
async def test_reviewer_360_submit_creates_overdue_evaluation_with_original_window(reviewer_360_backend, kind, late_source):
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = kind
    if late_source:
        data.task.due_at = datetime(2000, 1, 1, tzinfo=UTC)
    data.project.settings["flow_settings"]["node_times"] = {"feedback": {"start_at": "2000-01-01T00:00:00+00:00", "end_at": "2000-01-02T00:00:00+00:00"}}
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    result = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    submitted = await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
        reviewer_360_version=result.version), True, context(), data.db, "evaluation")
    evaluation = next(item for item in data.evaluations if item.handler_ref == "N1")
    assert evaluation.available_at == datetime(2000, 1, 1, tzinfo=UTC)
    assert evaluation.due_at == datetime(2000, 1, 2, tzinfo=UTC)
    assert data.routes._self_summary_state(evaluation, evaluation.available_at, evaluation.due_at, True) == (True, True)
    assert data.routes._self_summary_state(evaluation, evaluation.available_at, evaluation.due_at, False) == (False, False)
    evaluation.submitted_at = datetime.now(UTC)
    evaluation.status = "completed"
    assert data.routes._self_summary_state(evaluation, evaluation.available_at, evaluation.due_at, True) == (False, False)
    assert len(data.evaluations) == 3 and data.task.status == "completed"
    assert submitted["editable"] is (not late_source)
    assert submitted["submit_allowed"] is (not late_source)
    if late_source:
        with pytest.raises(HTTPException) as error:
            await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=2,
                reviewer_360_version=submitted["reviewer_360"]["version"]), True, context(), data.db, "evaluation")
        assert error.value.detail == "SUBMISSION_NOT_ALLOWED"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
@pytest.mark.parametrize("late", [False, True])
async def test_reviewer_360_shared_submission_lifecycle_across_all_entries(reviewer_360_backend, monkeypatch, kind, late):
    from datetime import timedelta
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = kind
    data.task.available_at = datetime.now(UTC) - timedelta(days=2)
    data.task.due_at = datetime.now(UTC) + timedelta(days=-1 if late else 1)
    monkeypatch.setattr(data.routes, "resolve_subject_visibility_role", AsyncMock(return_value="other"))
    monkeypatch.setattr(data.routes, "load_subject_visibility_rules", AsyncMock(return_value={"other": []}))
    monkeypatch.setattr(data.routes, "_reference_tabs", AsyncMock(return_value=[]))
    monkeypatch.setattr(data.routes.comparison_service, "evaluate_task", AsyncMock(return_value=(None, None)))
    async def add(no, version):
        return await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=[no], reviewer_360_version=version), context(), data.db, source_task_id=601)
    async def remove(no, version):
        return await data.invites.revoke_invite(1, no, context(), data.db, source_task_id=601, reviewer_360_version=version)
    async def save(version, roster_version, submit):
        return await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=version, reviewer_360_version=roster_version), submit, context(), data.db, "evaluation")
    candidates = await data.invites.list_candidates(1, keyword="N", context=context(), db=data.db, source_task_id=601)
    assert {item.employee_no for item in candidates.items} == {"N1", "N2"}
    current = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    added = await add("N1", current.version)
    reopened = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    own_draft = next(item for item in reopened.items if item.employee_no == "N1")
    assert own_draft.can_revoke and not next(item for item in reopened.items if item.employee_no == "D1").can_revoke
    assert reopened.editable and own_draft.is_draft
    removed = await remove("N1", added.version)
    added = await add("N2", removed["version"])
    draft = await save(1, added.version, False)
    assert draft["editable"] and draft["submit_allowed"] and data.task.submitted_at is None
    assert len(data.evaluations) == 2
    submitted = await save(2, draft["reviewer_360"]["version"], True)
    assert submitted["editable"] is (not late) and submitted["submit_allowed"] is (not late)
    assert not submitted["reviewer_360"]["editable"]
    assert len(data.evaluations) == 3 and data.task.answer_version == 3
    detail = await data.routes._template_task_detail(data.task, data.node, context(), data.db)
    editing = await data.routes._template_task_detail(data.task, data.node, context(), data.db, view="edit")
    assert detail["editable"] is (not late) and not detail["reviewer_360"]["editable"]
    assert editing["reviewer_360"]["editable"] is (not late)
    data.evaluations.pop()
    viewing = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    editing = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601, view="edit")
    assert viewing.total == 3 and not viewing.editable
    assert editing.total == 2 and editing.editable is (not late)
    if late:
        before = (data.task.answer_version, len(data.audits), data.db.commit.await_count)
        actions = [
            lambda: data.invites.list_candidates(1, keyword=None, context=context(), db=data.db, source_task_id=601),
            lambda: add("N1", editing.version), lambda: remove("R1", editing.version),
            lambda: save(3, editing.version, False), lambda: save(3, editing.version, True),
        ]
        for action in actions:
            with pytest.raises(HTTPException) as error:
                await action()
            assert error.value.detail == "SUBMISSION_NOT_ALLOWED"
        assert (data.task.answer_version, len(data.audits), data.db.commit.await_count) == before
    else:
        added = await add("N1", editing.version)
        draft = await save(3, added.version, False)
        resubmitted = await save(4, draft["reviewer_360"]["version"], True)
        assert resubmitted["editable"] and data.task.answer_version == 5
        assert any(item.handler_ref == "N1" for item in data.evaluations)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
@pytest.mark.parametrize("guard", ["policy", "previous", "readonly", "final", "completed", "submitted"])
async def test_reviewer_360_live_guards_match_read_search_roster_and_save(reviewer_360_backend, monkeypatch, kind, guard):
    from datetime import timedelta
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = kind
    data.project.settings["flow_settings"]["node_settings"]["feedback"]["invite"].update(
        maximum_invited_count=1, maximum_invite_mode="LIMIT", second_prompt_enabled=True,
        second_prompt_count=1, second_prompt_mode="LIMIT")
    data.task.due_at = datetime.now(UTC) - timedelta(days=1)
    if guard == "policy": data.routes._overdue_submission_allowed.return_value = False
    if guard == "previous": monkeypatch.setattr(data.service, "previous_ready", AsyncMock(return_value=False))
    if guard == "readonly": data.routes._task_edit_allowed.return_value = False
    if guard == "final": data.routes._final_result_locked.return_value = True
    if guard == "completed": data.task.status = "completed"
    if guard == "submitted": data.task.submitted_at = datetime.now(UTC)
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert not current["editable"] and not current["can_invite"]
    assert not (await data.service.task_context(data.db, context(), 1, 601))[-1]
    with pytest.raises(HTTPException):
        await data.invites.list_candidates(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    with pytest.raises(HTTPException):
        await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1"], reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    with pytest.raises(HTTPException):
        await data.invites.revoke_invite(1, "R1", context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
    for submit in [False, True]:
        with pytest.raises(HTTPException):
            await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=current["version"]), submit, context(), data.db, "evaluation")
    assert not data.audits and len(data.evaluations) == 2
    data.db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
@pytest.mark.parametrize("guard", [None, "policy", "previous", "readonly", "final", "submitted"])
async def test_reviewer_360_overview_uses_current_policy_and_shared_guards(reviewer_360_backend, monkeypatch, kind, guard):
    from datetime import timedelta
    from unittest.mock import AsyncMock
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = kind
    data.node.node_order = 1
    data.task.due_at = datetime.now(UTC) - timedelta(days=1)
    cycle = SimpleNamespace(id=1, cycle_ref="C1", name="周期", start_at=None, end_at=None)
    access = _frontend_access(cycles=[cycle], review_projects=[(data.project, cycle)], visible={1: {11}}, tasks={1: {601}})
    monkeypatch.setattr(data.routes, "resolve_frontend_access", AsyncMock(return_value=access))
    if guard == "policy": data.routes._overdue_submission_allowed.return_value = False
    if guard == "previous": monkeypatch.setattr(data.service, "previous_ready", AsyncMock(return_value=False))
    if guard == "readonly": data.routes._task_edit_allowed.return_value = False
    if guard == "final": data.routes._final_result_locked.return_value = True
    if guard == "submitted":
        data.task.status = "completed"
        data.task.submitted_at = datetime.now(UTC)
        data.task.answers = {data.service.SNAPSHOT_KEY: await data.service.roster(data.db, data.task, data.node, data.project)}
    async def execute(query):
        model = query.column_descriptions[0]["entity"]
        rows = [data.node] if model is data.routes.PerformanceProjectNodeSnapshot else [data.task]
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    monkeypatch.setattr(data.db, "execute", execute)
    monkeypatch.setattr(data.routes.comparison_service, "evaluate_task", AsyncMock(return_value=(None, None)))
    result = await data.routes.review_overview(1, context(), data.db)
    assert result["categories"][0]["nodes"][0]["editable"] is (guard is None)
    if guard == "policy":
        data.routes._overdue_submission_allowed.return_value = True
        result = await data.routes.review_overview(1, context(), data.db)
        assert result["categories"][0]["nodes"][0]["editable"]


@pytest.mark.asyncio
@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("audit_owner", ["assigned_by_ref", "actor_ref"])
async def test_reviewer_360_self_effective_remove_at_limit_is_draft_until_submit(reviewer_360_backend, late, audit_owner):
    from copy import deepcopy
    from datetime import timedelta
    data = reviewer_360_backend
    config = data.project.settings["flow_settings"]["node_settings"]["feedback"]["invite"]
    config.update(maximum_invited_count=1, maximum_invite_mode="LIMIT", second_prompt_enabled=True,
                  second_prompt_count=1, second_prompt_mode="LIMIT")
    evaluation = data.evaluations[1]
    evaluation.draft_answers = {"text": "保留评价草稿"}
    if audit_owner == "actor_ref":
        data.events[1].after_state.pop("assigned_by_ref")
    if late:
        data.task.due_at = datetime.now(UTC) - timedelta(days=1)
    else:
        current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
        await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
            reviewer_360_version=current["version"]), True, context(), data.db, "evaluation")
    history = deepcopy(data.task.answers)
    viewing = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    editing = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601, view="edit")
    assert editing.count == 1 and not editing.can_invite and editing.editable
    assert editing.task_kind == "reviewer_360_invite" and editing.effective_limit == 1
    assert next(item for item in editing.items if item.employee_no == "R1").can_revoke
    if not late:
        assert not viewing.editable and all(not item.can_revoke for item in viewing.items)
    version, audit_count = data.task.answer_version, len(data.audits)
    removed = await data.invites.revoke_invite(1, "R1", context(), data.db, source_task_id=601, reviewer_360_version=editing.version)
    assert removed["reviewer_360"]["count"] == 0 and removed["reviewer_360"]["can_invite"]
    assert data.service.draft_delta(data.task) == {"add": {}, "remove": ["R1"]}
    assert data.task.answer_version == version and evaluation.revoked_at is None and len(data.audits) == audit_count
    assert data.task.answers == history
    candidates = await data.invites.list_candidates(1, keyword="R1", context=context(), db=data.db, source_task_id=601)
    assert [item.employee_no for item in candidates.items] == ["R1"]
    reopened = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601, view="edit")
    assert reopened.version == removed["version"] and reopened.can_invite
    formal = await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=version,
        reviewer_360_version=reopened.version), True, context(), data.db, "evaluation")
    assert evaluation.revoked_at is not None and evaluation.draft_answers == {"text": "保留评价草稿"}
    assert len(data.evaluations) == 2 and formal["reviewer_360"]["count"] == 0
    assert any(event.event_type == "REVIEWER_360_REVOKED" and event.subject_ref == "R1" for event in data.audits)


@pytest.mark.asyncio
@pytest.mark.parametrize("denial", ["other", "default", "submitted", "missing_audit", "revoked_audit", "readonly", "late_submitted"])
async def test_reviewer_360_self_effective_remove_rejects_unowned_protected_or_closed(reviewer_360_backend, denial):
    from datetime import timedelta
    from fastapi import HTTPException
    data = reviewer_360_backend
    no = "D1" if denial == "default" else "R1"
    if denial == "other":
        data.events[1].after_state["assigned_by_ref"] = "M1"
    if denial == "submitted":
        data.evaluations[1].submitted_at = datetime.now(UTC)
    if denial == "missing_audit":
        data.events.pop()
    if denial == "revoked_audit":
        data.events[1].event_type = "REVIEWER_360_REVOKED"
    if denial == "readonly":
        data.routes._task_edit_allowed.return_value = False
    if denial == "late_submitted":
        data.task.due_at = datetime.now(UTC) - timedelta(days=1)
        data.task.submitted_at = datetime.now(UTC)
        data.task.status = "completed"
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert not next(item for item in current["items"] if item["employee_no"] == no)["can_revoke"]
    with pytest.raises(HTTPException):
        await data.invites.revoke_invite(1, no, context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
    assert all(item.revoked_at is None for item in data.evaluations)
    assert not data.service.draft_delta(data.task)["remove"] and not data.audits
    data.db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["other", "default", "submitted", "missing_audit", "revoked_audit", "wrong_kind", "wrong_target"])
async def test_reviewer_360_self_effective_remove_revalidates_at_formal_submit(reviewer_360_backend, change):
    from fastapi import HTTPException
    data = reviewer_360_backend
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    removed = await data.invites.revoke_invite(1, "R1", context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
    if change == "other":
        data.events[1].after_state["assigned_by_ref"] = "M1"
    if change == "default":
        data.events[1].after_state["source_type"] = "DEFAULT"
    if change == "submitted":
        data.evaluations[1].submitted_at = datetime.now(UTC)
    if change == "missing_audit":
        data.events.pop()
    if change == "revoked_audit":
        data.events[1].event_type = "REVIEWER_360_REVOKED"
    if change == "wrong_kind":
        data.task.task_kind = data.node.node_type = "reviewer_360_confirm"
    if change == "wrong_target":
        data.routes.resolve_trusted_performance_actor.return_value.actor_ref = "M1"
    if change in {"other", "default", "submitted", "missing_audit", "revoked_audit"}:
        with pytest.raises(HTTPException) as stale:
            await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
                reviewer_360_version=removed["version"]), True, context(), data.db, "evaluation")
        assert stale.value.detail == "REVIEWER_360_VERSION_CONFLICT"
    fresh = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    data.db.commit.reset_mock()
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
            reviewer_360_version=fresh["version"]), True, context(), data.db, "evaluation")
    assert error.value.detail == ("INVITE_ALREADY_COMPLETED" if change == "submitted" else "REVIEWER_360_REVOKE_NOT_ENABLED")
    assert data.evaluations[1].revoked_at is None and not data.audits and data.task.status == "pending"
    data.db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("first,second", [(1, 1), (0, 1), (1, 0)])
async def test_reviewer_360_confirmation_ignores_both_limits_without_changing_invite_configuration(reviewer_360_backend, first, second):
    from copy import deepcopy
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = "reviewer_360_confirm"
    data.task.handler_ref = "M1"
    data.routes.resolve_trusted_performance_actor.return_value.actor_ref = "M1"
    config = data.project.settings["flow_settings"]["node_settings"]["feedback"]["invite"]
    config.update(maximum_invited_count=first, maximum_invite_mode="LIMIT", second_prompt_enabled=True,
                  second_prompt_count=second, second_prompt_mode="LIMIT")
    settings_before = deepcopy(data.project.settings)
    current = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    assert current.task_kind == "reviewer_360_confirm" and current.effective_limit is None and current.can_invite
    assert current.maximum_invited_count == first and current.second_prompt_count == second
    candidates = await data.invites.list_candidates(1, keyword="N", context=context(), db=data.db, source_task_id=601)
    assert {item.employee_no for item in candidates.items} == {"N1", "N2"}
    added = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1", "N2"],
        reviewer_360_version=current.version), context(), data.db, source_task_id=601)
    assert added.accepted_count == 2 and added.reviewer_360["count"] == 3 and added.reviewer_360["can_invite"]
    formal = await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
        reviewer_360_version=added.version), True, context(), data.db, "evaluation")
    assert data.task.status == "completed" and len(data.evaluations) == 4
    assert formal["reviewer_360"]["effective_limit"] is None and formal["reviewer_360"]["task_kind"] == "reviewer_360_confirm"
    assert data.project.settings == settings_before
    data.task.task_kind = data.node.node_type = "reviewer_360_invite"
    data.task.handler_ref = "E1"
    data.routes.resolve_trusted_performance_actor.return_value.actor_ref = "E1"
    invitation = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    assert invitation["effective_limit"] == min(first, second) and not invitation["can_invite"]
    with pytest.raises(HTTPException) as error:
        await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["M1"],
            reviewer_360_version=invitation["version"]), context(), data.db, source_task_id=601)
    assert error.value.detail == "INVITE_LIMIT_REACHED"


@pytest.mark.asyncio
async def test_reviewer_360_confirmation_old_snapshot_keeps_history_with_current_task_context(reviewer_360_backend):
    from copy import deepcopy
    data = reviewer_360_backend
    stored = await data.service.roster(data.db, data.task, data.node, data.project)
    stored.pop("task_kind")
    stored["effective_limit"] = 1
    data.task.answers = {data.service.SNAPSHOT_KEY: stored}
    data.task.submitted_at = datetime.now(UTC)
    data.task.status = "completed"
    data.task.task_kind = data.node.node_type = "reviewer_360_confirm"
    history = deepcopy(data.task.answers)
    current = await data.invites.list_invites(1, keyword=None, context=context(), db=data.db, source_task_id=601)
    assert current.task_kind == "reviewer_360_confirm" and current.effective_limit is None
    assert current.total == 2 and not current.editable and not current.can_invite
    assert all(not item.can_revoke for item in current.items) and data.task.answers == history


@pytest.mark.asyncio
async def test_reviewer_360_invitation_limit_is_rechecked_on_formal_submit(reviewer_360_backend):
    from fastapi import HTTPException
    data = reviewer_360_backend
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True)
    added = await data.invites.submit_invites(1, data.invites.InvitePayload(employee_nos=["N1"],
        reviewer_360_version=current["version"]), context(), data.db, source_task_id=601)
    data.project.settings["flow_settings"]["node_settings"]["feedback"]["invite"].update(
        maximum_invited_count=1, maximum_invite_mode="LIMIT")
    data.db.commit.reset_mock()
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1,
            reviewer_360_version=added.version), True, context(), data.db, "evaluation")
    assert error.value.detail == "INVITE_LIMIT_REACHED"
    assert len(data.evaluations) == 2 and not data.audits and data.task.status == "pending"
    data.db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_reviewer_360_overdue_confirmation_cannot_commit_previously_staged_effective_revoke(reviewer_360_backend):
    from datetime import timedelta
    from fastapi import HTTPException
    data = reviewer_360_backend
    data.task.task_kind = data.node.node_type = "reviewer_360_confirm"
    data.task.handler_ref = "M1"
    data.people[0].direct_supervisor_employee_no = "M1"
    data.node.config = {"template": {"executor_role_code": "assessment.line_manager"}}
    data.cycle.allow_delete_360 = True
    data.routes.resolve_trusted_performance_actor.return_value.actor_ref = "M1"
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True, actor_ref="M1")
    removed = await data.invites.revoke_invite(1, "R1", context(), data.db, source_task_id=601, reviewer_360_version=current["version"])
    data.task.due_at = datetime.now(UTC) - timedelta(days=1)
    current = await data.service.roster(data.db, data.task, data.node, data.project, editable=True, actor_ref="M1")
    assert current["editable"] and not await data.service.can_revoke_effective(data.db, data.task, data.node, "M1", True)
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(601, data.routes.SelfSummaryAnswersPayload(version=1, reviewer_360_version=removed["version"]), True, context(), data.db, "evaluation")
    assert error.value.detail == "REVIEWER_360_REVOKE_NOT_ENABLED"
    assert data.evaluations[1].revoked_at is None and not data.audits


@pytest.mark.asyncio
async def test_calibration_first_project_uses_start_audit_not_project_id():
    from unittest.mock import AsyncMock
    from app.performance.projects_router import _first_started_calibration_project
    projects = [(SimpleNamespace(id=1, project_ref="created-first", cycle_ref="C1"), {"A"}),
                (SimpleNamespace(id=9, project_ref="started-first", cycle_ref="C1"), {"B"}),
                (SimpleNamespace(id=3, project_ref="legacy", cycle_ref="C1"), {"C"})]
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [
        ("created-first", datetime(2026, 11, 19, tzinfo=UTC)), ("started-first", datetime(2026, 11, 1, tzinfo=UTC)),
    ])))
    assert await _first_started_calibration_project(projects, db) == [projects[1]]
    db.execute.return_value = SimpleNamespace(all=lambda: [])
    assert await _first_started_calibration_project(projects, db) == [projects[0]]
    db.execute.return_value = SimpleNamespace(all=lambda: [("created-first", datetime(2026, 11, 1, tzinfo=UTC)), ("started-first", datetime(2026, 11, 1, tzinfo=UTC))])
    assert await _first_started_calibration_project(projects, db) == [projects[0]]
    db.execute.reset_mock()
    assert await _first_started_calibration_project([projects[1]], db) == [projects[1]]
    db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_calibration_first_project_does_not_fall_through_when_no_tasks(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    first = SimpleNamespace(id=9, project_ref="P9", cycle_ref="C1", settings={})
    second = SimpleNamespace(id=1, project_ref="P1", cycle_ref="C1", settings={})
    monkeypatch.setattr(routes, "_task_authorization_projects", AsyncMock(return_value=[(second, None), (first, None)]))
    monkeypatch.setattr(routes, "_task_management_scope_or_empty", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "_get_cycle", AsyncMock(return_value=SimpleNamespace(name="周期")))
    class Db:
        def __init__(self): self.queries = []
        async def execute(self, statement):
            return SimpleNamespace(all=lambda: [("P9", datetime(2026, 1, 1, tzinfo=UTC)), ("P1", datetime(2026, 2, 1, tzinfo=UTC))])
        async def scalar(self, statement):
            self.queries.append(str(statement.compile(compile_kwargs={"literal_binds": True})))
            return None
    db = Db()
    result = await routes.project_management_calibration_authorization(1, context(), db)
    assert result["items"] == []
    assert len(db.queries) == 1 and "project_id = 9" in db.queries[0]


def test_calibration_people_groups_use_masked_snapshot_identity_and_parent_groups():
    from app.performance.projects_router import _calibration_people_groups
    people = [
        {"employee_no": "E1", "direct_supervisor_employee_no": "M1", "direct_supervisor_name": "同名"},
        {"employee_no": "E2", "direct_supervisor_employee_no": "M2", "direct_supervisor_name": "同名"},
        {"employee_no": "M2", "direct_supervisor_employee_no": "M1", "direct_supervisor_name": "同名"},
        {"employee_no": "E3", "direct_supervisor_employee_no": None, "direct_supervisor_name": None},
    ]
    assert _calibration_people_groups(people) == [
        {"id": "M1", "parent_id": None, "label": "同名", "employee_nos": ["E1", "M2"]},
        {"id": "M2", "parent_id": "M1", "label": "同名", "employee_nos": ["E2"]},
        {"id": "", "parent_id": None, "label": "未分配上级", "employee_nos": ["E3"]},
    ]
    assert _calibration_people_groups([]) == []
    assert _calibration_people_groups([people[1]])[0]["parent_id"] is None


@pytest.mark.asyncio
async def test_calibration_same_handler_rules_stay_separate_with_overlap(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    a = {"rule_id": "a", "scope": "PROJECT_ALL", "allow_authorize": True}
    b = {"rule_id": "b", "scope": "RULE", "allow_authorize": False, "scope_groups": [{"conditions": [{"field": "department", "operator": "INCLUDE", "values": ["研发"]}]}]}
    phase = {"phase_id": "p1", "rule_sources": [{"rule_id": r["rule_id"], "rule": r} for r in [a, b]], "assignments": [
        {"handler_ref": "H", "employee_no": "E1", "allow_authorize": True, "source_rule_ids": ["a", "b"]},
        {"handler_ref": "H", "employee_no": "E2", "allow_authorize": True, "source_rule_ids": ["a"]},
    ]}
    distributions = [{"assessment_item_id": "grade", "conditions": [{"control_mode": "HARD", "grade_codes": [grade], "operator": "LTE", "value": 25, "unit": "PERCENT"}]} for grade in ["A", "B"]]
    for rule, distribution in zip([a, b], distributions): rule["distribution_rules"] = [distribution]
    project = SimpleNamespace(id=3, cycle_ref="C1", project_ref="P3", settings={"flow_settings": {"node_settings": {"cal": {"calibration": {"force_distribution_enabled": True, "phases": [{"phase_id": "p1", "rules": [a, b]}]}}}}})
    node = SimpleNamespace(id=4, project_id=3, node_id="cal", node_type="calibration", config={"calibration": {"role_code": "assessment.calibrator", "phases": [phase]}})
    tasks = [SimpleNamespace(id=i, project_id=3, phase_id="p1", handler_ref="H", target_employee_no=key, task_kind="calibration", status="pending") for i, key in enumerate(["E1", "E2"], 7)]
    record = SimpleNamespace(id=20, task_id=7, recipient_employee_no="R", grantor_employee_no="H", status="ACTIVE", authorization_type="AUTHORIZE", read_only=False, created_at=None, authorization_settings={"source_rule_id": "a", "allow_reauthorize": False})
    monkeypatch.setattr(routes, "_task_authorization_projects", AsyncMock(return_value=[(project, None)]))
    monkeypatch.setattr(routes, "_task_management_scope_or_empty", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "_get_cycle", AsyncMock(return_value=SimpleNamespace(name="周期")))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"activity_manager": []}))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="VIEWER")))
    class Db:
        async def scalar(self, statement): return 1
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=2)
        async def execute(self, statement):
            rows = {routes.PerformanceAuthorizationSnapshotPerson: [], routes.PerformanceAuditEvent: [], routes.PerformanceProjectNodeSnapshot: [node], routes.PerformanceNodeTask: tasks, routes.PerformanceNodeTaskAuthorization: [record]}[statement.column_descriptions[0]["entity"]]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    rows = (await routes.project_management_calibration_authorization(1, context(), Db()))["items"]
    roots = [row for row in rows if row["source"] == "BACKEND"]
    assert [row["source_rule_id"] for row in roots] == ["a", "b"]
    assert len({row["id"] for row in roots}) == 2 and [row["calibrator"] for row in roots] == ["H", "H"]
    assert [row["task_ids"] for row in roots] == [[7, 8], [7]]
    assert [row["authorized_count"] for row in roots] == [2, 1]
    assert [row["allow_authorize"] for row in roots] == [True, False]
    assert [row["can_authorize"] for row in roots] == [True, False]
    assert [row["scope_rules"] for row in roots] == [[a], [b]]
    assert [row["distribution_info"]["rules"] for row in roots] == [[distributions[0]], [distributions[1]]]
    children = [row for row in rows if row["source"] == "DELEGATION"]
    assert len(children) == 1 and children[0]["source_rule_id"] == "a" and children[0]["task_ids"] == [7]
    assert roots[0]["parent_id"] is None and children[0]["parent_id"] == roots[0]["id"]
    assert roots[0]["unauthorized_task_ids"] == [8]
    assert roots[1]["unauthorized_count"] == 1 and roots[1]["unauthorized_task_ids"] == [7]


@pytest.mark.asyncio
async def test_result_opening_candidates_filter_before_pagination_and_post(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    project = SimpleNamespace(id=1, project_ref="p1", name="项目", settings={})
    other = SimpleNamespace(id=2, project_ref="p2", name="其他项目", settings={})
    members = [SimpleNamespace(snapshot_id=10, employee_no=no, display_name=no, organization_ref="集团/研发", employment_status="在职") for no in ["READY", "MISSING", "OPENED", "FUTURE", "MANUAL_OFF", "DUP"]]
    rows = [(project, member) for member in members] + [(other, members[-1])]
    role = SimpleNamespace(code="custom.open", is_active=True, function_permission_keys=["performance.frontend.result-open"])
    grants = [(role, SimpleNamespace(scope_type="PROJECT", scope_ref="p1"))]
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=rows))
    monkeypatch.setattr(router, "_opening_access_grants", AsyncMock(return_value=grants))
    monkeypatch.setattr(router, "_opening_state", AsyncMock(return_value=(None, "final", None, [], [], [])))
    async def identity_rows(eligible, states, context, db):
        return [router.ResultOpeningPerson(employee_no=member.employee_no, display_name=member.display_name,
                project_id=project.id, project_name=project.name, can_open=True) for project, member in eligible], []
    monkeypatch.setattr(router, "_result_opening_rows", identity_rows)
    reasons = {"MISSING": "RESULT_NOT_READY", "FUTURE": "RESULT_VIEW_NOT_STARTED", "MANUAL_OFF": "MANUAL_OPENING_DISABLED"}
    monkeypatch.setattr(router, "_manual_openable", lambda project, member, state, now: reasons.get(member.employee_no))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")))
    opening = AsyncMock(return_value=True)
    monkeypatch.setattr(router, "_open_result", opening)
    async def execute(query):
        return SimpleNamespace(all=lambda: [(1, "OPENED")] if query.column_descriptions[0]["entity"] is router.PerformanceResultOpening else [])
    db = SimpleNamespace(execute=AsyncMock(side_effect=execute), commit=AsyncMock())
    page = await router.result_opening_people(1, page=1, page_size=1, keyword=None, context=context(), db=db)
    assert page.total == 5 and [item.employee_no for item in page.items] == ["DUP"]
    assert not page.items[0].can_open and page.items[0].unavailable_reason == "MULTIPLE_PROJECT_MEMBERSHIPS"
    ready = await router.result_opening_people(1, page=5, page_size=1, keyword=None, context=context(), db=db)
    assert ready.items[0].employee_no == "READY" and ready.items[0].can_open and ready.items[0].unavailable_reason is None
    empty = await router.result_opening_people(1, page=6, page_size=1, keyword=None, context=context(), db=db)
    assert empty.total == 5 and empty.items == []
    all_people = await router.result_opening_people(1, page=1, page_size=50, keyword=None, context=context(), db=db)
    assert {item.employee_no: item.unavailable_reason for item in all_people.items} == {
        **reasons, "DUP": "MULTIPLE_PROJECT_MEMBERSHIPS", "READY": None,
    }
    assert [item.employee_no for item in all_people.items if item.can_open] == ["READY"]
    result = await router.open_cycle_results(1, router.ResultOpeningBatchPayload(employee_nos=[member.employee_no for member in members] + ["OUTSIDE"]), context(), db)
    assert result.accepted_employee_nos == ["READY"]
    assert result.skipped_reasons == {**reasons, "OPENED": "ALREADY_OPENED", "DUP": "MULTIPLE_PROJECT_MEMBERSHIPS", "OUTSIDE": "PERSON_NOT_FOUND"}
    opening.assert_awaited_once()
    grants.clear()
    eligible, _ = await router._result_opening_candidates(rows, grants, db, now=datetime.now(UTC))
    assert eligible == []


@pytest.mark.asyncio
@pytest.mark.parametrize("live,frozen,member_status,can_open", [
    ("在职", "离职", "离职", True),
    ("离职", "在职", "在职", False),
    ("已离职", "在职", "在职", False),
    ("未知", "在职", "在职", False),
    (None, "在职", "离职", True),
    (None, "离职", "在职", False),
    (None, None, "在职", True),
    (None, None, None, False),
    ("", "", "未知", False),
])
async def test_result_opening_live_employment_controls_get_post_and_overview(monkeypatch, live, frozen, member_status, can_open):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    cycle = _pm_cycle(1, "周期")
    project = _pm_project(1, "项目", 1)
    member = SimpleNamespace(snapshot_id=10, employee_no="E1", display_name="员工", organization_ref="集团/研发", employment_status=member_status)
    rows = [(project, member)]
    grants = [(SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"]), SimpleNamespace(scope_type="GLOBAL"))]
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=rows))
    monkeypatch.setattr(router, "_opening_access_grants", AsyncMock(return_value=grants))
    monkeypatch.setattr(router, "_opening_state", AsyncMock(return_value=(None, "final", None, [], [], [])))
    monkeypatch.setattr(router, "_manual_openable", lambda *args: None)
    async def identity_rows(rows, *args):
        return [router.ResultOpeningPerson(employee_no=member.employee_no, display_name=member.display_name,
            project_id=project.id, project_name=project.name, can_open=True) for project, member in rows], []
    monkeypatch.setattr(router, "_result_opening_rows", identity_rows)
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")))
    opening = AsyncMock(return_value=True)
    monkeypatch.setattr(router, "_open_result", opening)
    async def execute(query):
        sql = str(query)
        if query.column_descriptions[0]["entity"] is router.PerformanceResultOpening:
            return SimpleNamespace(all=lambda: [])
        if query.column_descriptions[0]["entity"] is router.PerformanceNodeTaskAuthorization:
            return SimpleNamespace(all=lambda: [])
        from app.performance.models import PerformanceFocusGroup
        if query.column_descriptions[0]["entity"] is PerformanceFocusGroup:
            assert "show_group_tag IS true" in sql and "performance_project_members" in sql
            return SimpleNamespace(all=lambda: [])
        assert "source_snapshot_id" in sql and "live_employment_status" in sql
        values = [(1, 10, "E1", live, frozen)] if "performance_projects" in sql else [(10, "E1", live, frozen)]
        return SimpleNamespace(all=lambda: values)
    db = SimpleNamespace(execute=AsyncMock(side_effect=execute), commit=AsyncMock())
    page = await router.result_opening_people(1, page=1, page_size=50, keyword=None, context=context(), db=db)
    assert page.total == 1 and page.items[0].can_open is can_open
    assert page.items[0].unavailable_reason == (None if can_open else "EMPLOYEE_NOT_ACTIVE")
    assert db.execute.await_count == 5
    result = await router.open_cycle_results(1, router.ResultOpeningBatchPayload(employee_nos=["E1"]), context(), db)
    assert result.accepted_employee_nos == (["E1"] if can_open else [])
    assert result.skipped_reasons == ({} if can_open else {"E1": "EMPLOYEE_NOT_ACTIVE"})
    assert opening.await_count == int(can_open)
    access = _frontend_access(cycles=[cycle], manage_projects=[(project, cycle)], scopes={1: None}, features={1: {"performance.frontend.result-open"}}, manageable={cycle.cycle_ref})
    monkeypatch.setattr(router, "resolve_frontend_access", AsyncMock(return_value=access))
    monkeypatch.setattr(router, "_project_completion_nodes", AsyncMock(return_value=[{"key": "view-result"}]))
    overview = await router.project_management_overview(1, context(), db)
    assert overview["completion_nodes"][0]["openable_count"] == int(can_open)
    assert overview["completion_nodes"][0]["can_open_result"] is can_open


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_state", [True, False])
async def test_result_opening_people_without_final_result_keeps_masked_snapshot_profile(monkeypatch, missing_state):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.performance.models import PerformanceProjectMember
    project = SimpleNamespace(id=1, project_ref="p1", cycle_ref="cycle:1", name="项目", administrators=[])
    member = PerformanceProjectMember(snapshot_id=10, employee_no="E1", display_name="快照姓名", employment_status="在职",
        company_org="集团", department="研发", organization_ref="集团/研发", job_family="技术", job_category="研发")
    state = None if missing_state else (SimpleNamespace(config={}), None, None, [], [], [{"fields": [{"id": "grade", "type": "rating"}]}])
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=[(project, member)]))
    grants = [(SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"]), SimpleNamespace(scope_type="GLOBAL"))]
    monkeypatch.setattr(router, "_opening_access_grants", AsyncMock(return_value=grants))
    monkeypatch.setattr(router, "_opening_state", AsyncMock(return_value=state))
    monkeypatch.setattr(router, "load_subject_visibility_rules", AsyncMock(return_value={"other": ["department"]}))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="OPENER")))
    monkeypatch.setattr(router, "_communication_progress", AsyncMock(return_value={"E1": "1/2"}))
    monkeypatch.setattr(router, "_previous_published_position_levels", AsyncMock(return_value={"E1": "P5"}))
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [])), scalar=AsyncMock(return_value=None))
    result = await router.result_opening_people(1, page=1, page_size=50, keyword=None, context=context(), db=db)
    assert result.total == 1 and result.rating_columns == []
    person = result.items[0]
    assert not person.can_open and person.unavailable_reason == "RESULT_NOT_READY"
    assert person.ratings == {} and person.display_name == "快照姓名" and person.completion == "1/2"
    assert person.department == "研发" and person.organization_path == "集团/研发"
    assert person.job_sequence is None and person.previous_position_level is None


def test_result_opening_response_schema_keeps_legacy_defaults():
    from fastapi import FastAPI
    from app.performance import projects_router as router
    person = router.ResultOpeningPerson(employee_no="E1", display_name="员工", project_id=1, project_name="项目", can_open=True)
    page = router.ResultOpeningPeoplePage(items=[person], total=1, page=1, page_size=50)
    assert person.ratings == {} and person.completion == "0/0"
    assert person.visible_profile_fields == [] and page.rating_columns == []
    assert person.hrbp is None and person.organization_path is None and person.previous_position_level is None
    assert "ProjectRatingValue" in router.ResultOpeningPeoplePage.model_json_schema()["$defs"]
    app = FastAPI()
    app.include_router(router.router)
    response = app.openapi()["paths"]["/performance/cycles/{cycle_id}/result-opening/people"]["get"]["responses"]["200"]
    assert response["content"]["application/json"]["schema"]["$ref"].endswith("/ResultOpeningPeoplePage")


@pytest.mark.asyncio
@pytest.mark.parametrize("visible_fields", [
    ["department", "position_level", "job_sequence", "direct_supervisor", "hire_date", "employee_type"],
    ["department"],
    ["position_level"],
    [],
])
async def test_result_opening_people_returns_snapshot_profiles_and_multiple_ratings(monkeypatch, visible_fields):
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.performance.models import PerformanceProjectMember
    from app.performance.subject_visibility_service import resolve_subject_visibility_role
    view = SimpleNamespace(id=12, node_id="view", node_type="result_view", config={"time": {"start_at": "2020-01-01T00:00:00Z"}})
    final = SimpleNamespace(id=11)
    project = SimpleNamespace(id=1, project_ref="p1", cycle_ref="cycle:1", name="项目", administrators=[],
        settings={"flow_settings": {"node_settings": {"view": {"result_view": {"manual_enabled": True}}}}})
    members = [PerformanceProjectMember(id=i, snapshot_id=10, employee_no=f"E{i}", display_name=f"员工{i}",
        company_org="集团", department="研发", department_2="平台", organization_ref="集团/研发/平台",
        direct_supervisor_employee_no="M1", hrbp_employee_no="H1" if i == 1 else "MISSING",
        job_family="技术", job_category="研发", hire_date=date(2020, 5, 6), employee_type="正式") for i in [1, 2]]
    schema = [{"id": "assessment", "fields": [
        {"id": "grade", "type": "rating", "label": "年度绩效", "options": [{"id": "a", "code": "A", "color": "#123456", "foreground": "#ffffff"}, {"id": "b", "code": "B"}]},
        {"id": "value", "type": "rating", "label": "价值贡献", "options": [{"id": "high", "code": "优秀"}]},
    ]}]
    submitted = datetime.now(UTC)
    def task(task_id, employee_no, answers, when=submitted, **kwargs):
        return SimpleNamespace(id=task_id, member_snapshot_id=10, target_employee_no=employee_no, node_snapshot_id=11,
            status="completed", submitted_at=when, revoked_at=None, answers=answers, **kwargs)
    tasks = [task(1, "E1", {"grade": "b", "value": "high"}, submitted - timedelta(days=1)),
        task(2, "E1", {"grade": "a", "value": "high"}), task(3, "E2", {"grade": "b", "value": "high"})]
    state = AsyncMock(return_value=(view, final, None, members, tasks, schema))
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=[(project, member) for member in members]))
    grants = [(SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"]), SimpleNamespace(scope_type="PROJECT", scope_ref="p1"))]
    monkeypatch.setattr(router, "_opening_access_grants", AsyncMock(return_value=grants))
    monkeypatch.setattr(router, "_opening_state", state)
    monkeypatch.setattr(router, "load_subject_visibility_rules", AsyncMock(return_value={"other": visible_fields}))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="OPENER")))
    progress = AsyncMock(return_value={"E1": "2/3"})
    previous = AsyncMock(return_value={"E1": "P6", "E2": "P5"})
    monkeypatch.setattr(router, "_communication_progress", progress)
    monkeypatch.setattr(router, "_previous_published_position_levels", previous)
    role = AsyncMock(side_effect=resolve_subject_visibility_role)
    monkeypatch.setattr(router, "resolve_subject_visibility_role", role)
    forbidden = AsyncMock(side_effect=AssertionError("opening must not require progress/data-view or first-rating helper"))
    monkeypatch.setattr(router, "_project_member_rows", forbidden)
    monkeypatch.setattr(router, "_project_data_scope", forbidden)
    monkeypatch.setattr(router, "_project_final_ratings", forbidden)
    async def execute(query):
        entity = query.column_descriptions[0]["entity"]
        if entity is router.PerformanceResultOpening:
            return SimpleNamespace(all=lambda: [])
        if "live_employment_status" in str(query):
            values = [(10, "E1", "在职", "在职"), (10, "E2", None, "在职")]
            if "performance_projects" in str(query):
                values = [(1, *row) for row in values]
            return SimpleNamespace(all=lambda: values)
        if entity is router.PerformanceNodeTaskAuthorization:
            return SimpleNamespace(all=lambda: [])
        from app.performance.models import PerformanceFocusGroup
        if entity is PerformanceFocusGroup:
            assert "show_group_tag IS true" in str(query) and "performance_project_members" in str(query)
            return SimpleNamespace(all=lambda: [])
        assert entity is router.PerformanceProjectMemberSnapshot
        assert "performance_authorization_snapshot_people" in str(query)
        assert "source_snapshot_id" in str(query)
        return SimpleNamespace(all=lambda: [(10, "M1", "快照上级"), (10, "H1", "快照HRBP")])
    db = SimpleNamespace(execute=AsyncMock(side_effect=execute), scalar=AsyncMock(return_value=None))
    result = await router.result_opening_people(1, page=1, page_size=50, keyword=None, context=context("performance.cycles.manage"), db=db)
    assert result.total == 2 and all(item.can_open for item in result.items)
    assert [column.model_dump() for column in result.rating_columns] == [{"key": "rating:grade", "label": "年度绩效"}, {"key": "rating:value", "label": "价值贡献"}]
    first, second = result.items
    assert first.ratings["rating:grade"].model_dump() == {"label": "A", "color": "#123456", "foreground": "#ffffff"}
    assert first.ratings["rating:value"].label == "优秀" and second.ratings["rating:grade"].label == "B"
    assert first.display_name == "员工1" and first.completion == "2/3" and second.completion == "0/0"
    assert first.hrbp == "快照HRBP" and second.hrbp is None
    assert first.visible_profile_fields == visible_fields
    expected = {"direct_supervisor": "快照上级", "job_sequence": "技术-研发", "hire_date": "2020-05-06", "department": "平台", "organization_path": "集团/研发/平台", "previous_position_level": "P6", "employee_type": "正式"}
    field_by_key = {"direct_supervisor": "direct_supervisor", "job_sequence": "job_sequence", "hire_date": "hire_date", "department": "department", "organization_path": "department", "previous_position_level": "position_level", "employee_type": "employee_type"}
    for key, value in expected.items():
        assert getattr(first, key) == (value if field_by_key[key] in visible_fields else None)
    state.assert_awaited_once()
    progress.assert_awaited_once_with(db, project, {"E1", "E2"})
    previous.assert_awaited_once_with(db, project, {"E1", "E2"})
    assert role.await_count == 2
    forbidden.assert_not_awaited()


@pytest.mark.asyncio
async def test_result_opening_people_rating_columns_stable_across_pages_and_keyword(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.performance.models import PerformanceProjectMember
    projects = [SimpleNamespace(id=i, project_ref=f"p{i}", cycle_ref="cycle:1", name=f"项目{i}") for i in [1, 2, 3]]
    members = [PerformanceProjectMember(id=i, snapshot_id=i * 10, employee_no=f"E{i}", display_name=f"员工{i}", employment_status="在职") for i in [1, 2, 3]]
    rows = list(zip(projects, members))
    states = {}
    for project, member in rows:
        schema = [{"fields": [{"id": f"grade{project.id}", "type": "rating", "label": f"评级{project.id}", "options": [{"id": "a", "label": "A"}]}]}]
        submitted = datetime.now(UTC)
        submitted_task = dict(member_snapshot_id=member.snapshot_id, node_snapshot_id=11,
            target_employee_no=member.employee_no, status="pending", submitted_at=submitted, revoked_at=None)
        tasks = [SimpleNamespace(id=project.id, **submitted_task, answers={f"grade{project.id}": "a"})]
        for override in [
            {"id": 0}, {"submitted_at": None}, {"revoked_at": submitted},
            {"node_snapshot_id": 99}, {"member_snapshot_id": 999},
        ]:
            tasks.append(SimpleNamespace(**({"id": 100, **submitted_task, "answers": {}, **override})))
        states[project.id] = (SimpleNamespace(node_type="result_view", config={}), SimpleNamespace(id=11), None, [member], tasks, schema)
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=rows))
    grants = [(SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"]), SimpleNamespace(scope_type="GLOBAL"))]
    monkeypatch.setattr(router, "_opening_access_grants", AsyncMock(return_value=grants))
    state = AsyncMock(side_effect=lambda project, db: states[project.id])
    monkeypatch.setattr(router, "_opening_state", state)
    monkeypatch.setattr(router, "_manual_openable", lambda project, member, state, now: "RESULT_NOT_READY" if project.id == 3 else None)
    monkeypatch.setattr(router, "load_subject_visibility_rules", AsyncMock(return_value={"other": []}))
    monkeypatch.setattr(router, "resolve_subject_visibility_role", AsyncMock(return_value="other"))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="OPENER")))
    progress = AsyncMock(return_value={})
    previous = AsyncMock(return_value={})
    monkeypatch.setattr(router, "_communication_progress", progress)
    monkeypatch.setattr(router, "_previous_published_position_levels", previous)
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
    pages = [await router.result_opening_people(1, page=page, page_size=1, keyword=None, context=context(), db=db) for page in [1, 2, 3]]
    expected = [{"key": f"rating:grade{i}", "label": f"评级{i}"} for i in [1, 2, 3]]
    assert all([column.model_dump() for column in page.rating_columns] == expected for page in pages)
    assert all(page.total == 3 for page in pages)
    assert [page.items[0].employee_no for page in pages] == ["E1", "E2", "E3"]
    assert not pages[2].items[0].can_open and pages[2].items[0].unavailable_reason == "RESULT_NOT_READY"
    assert pages[0].items[0].ratings["rating:grade1"].label == "A"
    assert state.await_count == 9
    progress.reset_mock()
    previous.reset_mock()
    filtered = await router.result_opening_people(1, page=1, page_size=1, keyword="e2", context=context(), db=db)
    assert filtered.total == 1 and filtered.items[0].employee_no == "E2"
    assert [column.key for column in filtered.rating_columns] == ["rating:grade2"]
    progress.assert_awaited_once_with(db, projects[1], {"E2"})
    previous.assert_awaited_once_with(db, projects[1], {"E2"})


@pytest.mark.asyncio
@pytest.mark.parametrize("keyword,has_rows", [(None, False), (None, True), ("no-match", True)])
async def test_result_opening_empty_list_skips_profile_queries(monkeypatch, keyword, has_rows):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    project = SimpleNamespace(id=1, project_ref="p1")
    member = SimpleNamespace(snapshot_id=10, employee_no="E1", display_name="员工")
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=[(project, member)] if has_rows else []))
    grants = [(SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"]), SimpleNamespace(scope_type="GLOBAL"))]
    monkeypatch.setattr(router, "_opening_access_grants", AsyncMock(return_value=grants))
    monkeypatch.setattr(router, "_opening_state", AsyncMock(return_value=None))
    if keyword:
        monkeypatch.setattr(router, "_manual_openable", lambda *args: None)
    unused = AsyncMock(side_effect=AssertionError("empty query must not load profile data"))
    for name in ["load_subject_visibility_rules", "resolve_trusted_performance_actor", "_communication_progress", "_previous_published_position_levels", "resolve_subject_visibility_role"]:
        monkeypatch.setattr(router, name, unused)
    async def execute(query):
        return SimpleNamespace(all=lambda: [(1, "E1")] if has_rows and not keyword and query.column_descriptions[0]["entity"] is router.PerformanceResultOpening else [])
    result = await router.result_opening_people(1, page=1, page_size=50, keyword=keyword, context=context(),
        db=SimpleNamespace(execute=AsyncMock(side_effect=execute)))
    assert result.items == [] and result.total == 0 and result.rating_columns == []
    unused.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("selected,feature,identity,expected", [
    (["PROJECT_ADMIN"], True, ["ADMIN"], True),
    (["PROJECT_ADMIN"], False, ["ADMIN"], False),
    (["HRBP"], True, ["ADMIN"], False),
    (["PROJECT_ADMIN"], True, ["ADMIN", "OTHER"], False),
])
async def test_result_opening_implicit_project_admin_requires_independent_permission(monkeypatch, selected, feature, identity, expected):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.performance.models import PerformanceRole
    role = SimpleNamespace(code="performance.project_admin", is_active=True, function_permission_keys=["performance.frontend.result-open"] if feature else [])
    project = SimpleNamespace(id=1, project_ref="p1", cycle_ref="cycle:1", administrators=["管理员"], settings={"data_managers": selected})
    monkeypatch.setattr(router, "_opening_role_grants", AsyncMock(return_value=[(role, SimpleNamespace(scope_type="GLOBAL"))]))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")))
    class Scalars:
        def __init__(self, values): self.values = values
        def all(self): return self.values
        def __iter__(self): return iter(self.values)
    async def execute(query):
        values = [role] if query.column_descriptions[0]["entity"] is PerformanceRole else identity
        return SimpleNamespace(scalars=lambda: Scalars(values))
    grants = await router._opening_access_grants(SimpleNamespace(execute=execute), context("performance.cycles.manage"), [project])
    member = SimpleNamespace(employee_no="E1", organization_ref="集团/研发")
    assert router._result_opening_scope(context(), grants, project, member) is expected
    assert not router._result_opening_scope(context(), grants, SimpleNamespace(project_ref="p2"), member)


@pytest.mark.asyncio
async def test_result_opening_hrbp_preserves_project_scope_and_invisible_people(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    role = SimpleNamespace(code="performance.hrbp", is_active=True, function_permission_keys=["performance.frontend.result-open"])
    project = SimpleNamespace(id=1, project_ref="p1", cycle_ref="cycle:1", administrators=[], settings={"data_managers": ["HRBP"]})
    monkeypatch.setattr(router, "_opening_role_grants", AsyncMock(return_value=[]))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="H1")))
    monkeypatch.setattr(router, "_person_hrbp_permissions", AsyncMock(return_value=[SimpleNamespace(scope=["集团/研发"], invisible_people=["HIDDEN"])]))
    monkeypatch.setattr(router, "_global_hrbp_invisible_people", AsyncMock(return_value={"GLOBAL_HIDDEN"}))
    db = SimpleNamespace(execute=AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [role]))))
    grants = await router._opening_access_grants(db, context(), [project])
    def allowed(no, org="集团/研发", target=project):
        return router._result_opening_scope(context(), grants, target, SimpleNamespace(employee_no=no, organization_ref=org))
    assert allowed("VISIBLE")
    assert not allowed("HIDDEN") and not allowed("GLOBAL_HIDDEN") and not allowed("OUTSIDE", "集团/销售")
    assert not allowed("VISIBLE", target=SimpleNamespace(project_ref="p2"))


@pytest.mark.asyncio
async def test_result_opening_overview_does_not_leak_progress_nodes(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    cycle = _pm_cycle(1, "周期")
    project = _pm_project(1, "项目", 1)
    member = SimpleNamespace(employee_no="E1", organization_ref="集团/研发")
    access = _frontend_access(cycles=[cycle], manage_projects=[(project, cycle)], scopes={1: None}, features={1: {"performance.frontend.result-open"}}, manageable={cycle.cycle_ref})
    grants = [(SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"]), SimpleNamespace(scope_type="PROJECT", scope_ref=project.project_ref))]
    monkeypatch.setattr(router, "resolve_frontend_access", AsyncMock(return_value=access))
    monkeypatch.setattr(router, "_opening_project_members", AsyncMock(return_value=[(project, member)]))
    monkeypatch.setattr(router, "_opening_access_grants", AsyncMock(return_value=grants))
    candidates = AsyncMock(return_value=([(project, member)], {}))
    monkeypatch.setattr(router, "_result_opening_candidates", candidates)
    nodes = AsyncMock(return_value=[{"key": "view-result", "configured": True, "total_count": 1}, {"key": "manager-review", "configured": True, "total_count": 99}])
    monkeypatch.setattr(router, "_project_completion_nodes", nodes)
    result = await router.project_management_overview(1, context(), object())
    assert result["completion_nodes"] == [{"key": "view-result", "configured": True, "total_count": 1, "openable_count": 1, "can_open_result": True}]
    assert nodes.await_args.kwargs["scopes"] == {1: {"E1"}}
    candidates.return_value = ([], {})
    result = await router.project_management_overview(1, context(), object())
    assert not result["completion_nodes"][0]["can_open_result"]
    assert result["completion_nodes"][0]["openable_count"] == 0


@pytest.mark.asyncio
async def test_result_opening_metrics_use_opened_appeals_and_separate_deadlines():
    from datetime import UTC, datetime
    from app.performance import projects_router as router
    from app.performance.models import PerformanceNodeTask, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceResultOpening, PerformanceResultReconsideration
    project = _pm_project(1, "项目", 1)
    project.settings = {"flow_settings": {}}
    members = [SimpleNamespace(employee_no=no) for no in ["E1", "E2", "E3", "E4"]]
    nodes = [SimpleNamespace(id=i, node_id=str(i), node_type=kind, config={"time": {"start_at": "2020-01-01T00:00:00Z", "end_at": "2020-01-02T00:00:00Z", "appeal_deadline": "2020-01-03T00:00:00Z"}}) for i, kind in [(1, "result_view"), (2, "result_reconsideration")]]
    appeals = [SimpleNamespace(node_snapshot_id=2, employee_no=no, withdrawn_at=withdrawn, closed_at=closed) for no, withdrawn, closed in [("E1", None, None), ("E1", None, None), ("E2", None, datetime.now(UTC)), ("E3", datetime.now(UTC), None), ("OUTSIDE", None, None)]]
    tasks = [SimpleNamespace(node_snapshot_id=2, target_employee_no=no, submitted_at=None, status="pending", task_kind="result_reconsideration", available_at=None, due_at=None) for no in ["E1", "E1", "E2", "E3", "E4"]]
    values = {PerformanceProjectMember: members, PerformanceProjectNodeSnapshot: nodes, PerformanceNodeTask: tasks, PerformanceResultOpening: ["E1"], PerformanceResultReconsideration: appeals}
    class Db:
        async def scalar(self, query): return 10
        async def execute(self, query): return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    result = {item["key"]: item for item in await router._project_completion_nodes([project], Db())}
    assert result["view-result"]["deadline_at"] is None
    assert result["view-result"]["status"] == "active"
    assert result["view-result"]["reconsidered_count"] == 1
    assert result["view-result"]["completed_count"] == 1
    assert result["view-result"]["reconsideration_deadline_at"] == datetime(2020, 1, 3, tzinfo=UTC)
    assert result["result-reconsideration"]["deadline_at"] == datetime(2020, 1, 2, tzinfo=UTC)
    assert result["view-result"]["total_count"] == 4
    assert result["result-reconsideration"]["total_count"] == 3
    assert result["result-reconsideration"]["can_remind"]
    values[PerformanceResultOpening] = ["E1", "E2", "E4", "OUTSIDE"]
    result = {item["key"]: item for item in await router._project_completion_nodes([project], Db())}
    assert result["view-result"]["reconsidered_count"] == 2
    assert result["view-result"]["completed_count"] == 3
    values[PerformanceResultOpening] = []
    result = {item["key"]: item for item in await router._project_completion_nodes([project], Db())}
    assert result["view-result"]["reconsidered_count"] == 0
    assert result["view-result"]["completed_count"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("view_time,overrides,has_node,expected", [
    ({"appeal_deadline": "2026-11-20T12:00:00Z"}, {}, True, datetime(2026, 11, 20, 12, tzinfo=UTC)),
    ({}, {}, True, datetime(2026, 11, 22, tzinfo=UTC)),
    ({"appeal_deadline": None}, {}, True, None),
    ({"appeal_deadline": "2026-11-20T12:00:00Z"}, {"view": {"appeal_deadline": "2026-11-21T00:00:00Z"}}, True, datetime(2026, 11, 21, tzinfo=UTC)),
    ({"appeal_deadline": "2026-11-20T12:00:00Z"}, {"view": {"appeal_deadline": None}}, True, None),
    ({"appeal_deadline": "2026-11-20T12:00:00Z"}, {}, False, None),
])
async def test_completion_reconsideration_deadline_reuses_submission_window(view_time, overrides, has_node, expected):
    from app.performance import projects_router as router
    project = _pm_project(1, "项目", 1)
    project.settings = {"flow_settings": {"node_times": overrides}}
    view = SimpleNamespace(id=1, node_id="view", node_type="result_view", config={"time": view_time})
    appeal_node = SimpleNamespace(id=2, node_id="appeal", node_type="result_reconsideration", config={"time": {"end_at": "2026-11-22T00:00:00Z"}})
    values = {router.PerformanceProjectMember: [SimpleNamespace(employee_no="E1")], router.PerformanceProjectNodeSnapshot: [view, appeal_node] if has_node else [view], router.PerformanceNodeTask: [], router.PerformanceResultOpening: ["E1"], router.PerformanceResultReconsideration: []}
    class Db:
        async def scalar(self, query): return 10
        async def execute(self, query): return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    result = {item["key"]: item for item in await router._project_completion_nodes([project], Db())}
    assert result["view-result"]["deadline_at"] is None
    assert result["view-result"]["reconsideration_deadline_at"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("state,expected", [("active", True), ("closed", False), ("withdrawn", False), ("orphan", False), ("revoked", False)])
async def test_reconsideration_reminder_post_revalidates_before_delivery(monkeypatch, state, expected):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.performance import reconsideration_service
    project = SimpleNamespace(id=1, cycle_ref="cycle:1", settings={})
    node = SimpleNamespace(id=2, node_id="reconsideration", project_id=1, node_type="result_reconsideration", config={})
    task = SimpleNamespace(id=3, task_kind="result_reconsideration", revoked_at=1 if state == "revoked" else None, project_id=1, cycle_ref="cycle:1", member_snapshot_id=10, node_snapshot_id=2, target_employee_no="E1", handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None)
    appeal = None if state == "orphan" else SimpleNamespace(withdrawn_at=1 if state == "withdrawn" else None, closed_at=1 if state == "closed" else None)
    monkeypatch.setattr(router, "_managed_completion_projects", AsyncMock(return_value=[(project, {"E1"})]))
    monkeypatch.setattr(router, "_completion_reminder_rows", AsyncMock(return_value=[{"task_id": 3, "selectable": True}]))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")))
    monkeypatch.setattr(router, "_task_handlers", AsyncMock(return_value={"TRANSFERRED"}))
    send = AsyncMock(return_value=(True, None))
    monkeypatch.setattr(router, "_send_performance_task_reminder", send)
    from app.performance.models import PerformanceResultReconsideration
    class Db:
        async def scalar(self, query): return appeal if query.column_descriptions[0]["entity"] is PerformanceResultReconsideration else 10
        async def execute(self, query): return SimpleNamespace(all=lambda: [(task, node, project)])
        async def commit(self): pass
        def add(self, event): pass
    result = await router.project_management_remind(router.CycleReminderTasksPayload(cycle_id=1, node_key="result-reconsideration", task_ids=[3]), context(), Db())
    assert result["accepted_task_ids"] == ([3] if expected else [])
    assert result["skipped_task_ids"] == ([] if expected else [3])
    assert send.await_count == int(expected)
    if expected: assert send.await_args.args[0].handler_ref == "TRANSFERRED"


@pytest.mark.asyncio
@pytest.mark.parametrize("state,expected", [("active", True), ("closed", False), ("withdrawn", False), ("orphan", False), ("revoked", False)])
async def test_reconsideration_reminder_list_filters_invalid_applications(monkeypatch, state, expected):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.performance.models import PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceNodeTaskAuthorization, PerformanceAuthorizationSnapshotPerson, PerformanceIdentityLink, PerformanceResultReconsideration
    monkeypatch.setattr("app.integrations.feishu.notification_service._global_delivery_mode", AsyncMock(return_value="blocked"))
    project = SimpleNamespace(id=1, name="项目", cycle_ref="cycle:1", settings={})
    node = SimpleNamespace(id=2, node_id="appeal", node_type="result_reconsideration", config={})
    task = SimpleNamespace(id=3, task_kind="result_reconsideration", revoked_at=1 if state == "revoked" else None, project_id=1, cycle_ref="cycle:1", member_snapshot_id=10, node_snapshot_id=2, target_employee_no="E1", handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None)
    member = PerformanceProjectMember(snapshot_id=10, employee_no="E1", display_name="成员", organization_ref="集团/研发")
    appeal = None if state == "orphan" else SimpleNamespace(withdrawn_at=1 if state == "withdrawn" else None, closed_at=1 if state == "closed" else None)
    for name, value in [("_managed_completion_projects", [(project, {"E1"})]), ("load_subject_visibility_rules", {"activity_manager": []}), ("resolve_trusted_performance_actor", SimpleNamespace(actor_ref="ADMIN")), ("_communication_progress", {}), ("_previous_published_position_levels", {}), ("_project_final_ratings", ([], {}, [])), ("_delegatable_stages", {}), ("resolve_subject_visibility_role", "activity_manager"), ("_task_handlers", {"M1"})]:
        monkeypatch.setattr(router, name, AsyncMock(return_value=value))
    values = {PerformanceProjectMember: [member], PerformanceProjectNodeSnapshot: [node], PerformanceNodeTask: [task], PerformanceNodeTaskAuthorization: [], PerformanceAuthorizationSnapshotPerson: [SimpleNamespace(employee_no="M1", display_name="处理人", employment_status="在职")], PerformanceIdentityLink: []}
    class Db:
        async def scalar(self, query): return appeal if query.column_descriptions[0]["entity"] is PerformanceResultReconsideration else 10
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=20)
        async def execute(self, query): return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    rows = await router._completion_reminder_rows(1, "result-reconsideration", context(), Db())
    assert [row["task_id"] for row in rows] == ([3] if expected else [])
    if expected: assert rows[0]["selectable"]


@pytest.mark.parametrize("status,old_start,new_start,new_end,blocked", [
    ("STARTED", -2, -1, 2, True),
    ("STARTED", -2, None, 2, True),
    ("STARTED", -2, -2, -1, False),
    ("STARTED", 2, -2, -1, True),
    ("STARTED", 2, -2, 3, False),
    ("DRAFT", -2, -1, -1, True),
    ("DRAFT", -2, -2, 2, False),
    ("ARCHIVED", -2, -1, 2, False),
])
def test_project_schedule_uses_saved_start_baseline(status, old_start, new_start, new_end, blocked):
    from datetime import UTC, datetime, timedelta
    now = datetime(2026, 11, 11, tzinfo=UTC)
    def stamp(days): return (now + timedelta(days=days)).isoformat() if days is not None else ""
    old = {"node_times": {"review": {"start_at": stamp(old_start), "end_at": stamp(1)}}}
    new = {"node_times": {"review": {"start_at": stamp(new_start), "end_at": stamp(new_end)}}}
    if blocked:
        with pytest.raises(ProjectValidationError):
            PerformanceProjectService._validate_schedule(status, old, new, now=now)
    else:
        PerformanceProjectService._validate_schedule(status, old, new, now=now)


def test_project_schedule_preserves_unchanged_historical_drafts_and_ordinary_overlap():
    from copy import deepcopy
    from datetime import UTC, datetime
    now = datetime(2026, 11, 11, tzinfo=UTC)
    old = {"node_times": {"review": {"start_at": "2020-01-02T00:00:00Z", "end_at": "2020-01-01T00:00:00Z"}}}
    PerformanceProjectService._validate_schedule("DRAFT", old, deepcopy(old), now=now)
    assert PerformanceProjectService._validate_flow_settings({"node_settings": {}, **old}, old)["node_times"] == old["node_times"]
    PerformanceProjectService._validate_schedule("DRAFT", {}, {"node_times": {"partial": {"start_at": "2020-01-01T00:00:00Z"}}}, now=now)
    flow = {"node_times": {key: {"start_at": "2099-01-01T00:00:00Z", "end_at": "2099-01-02T00:00:00Z"} for key in ("self", "manager")}}
    PerformanceProjectService._validate_schedule("DRAFT", {}, flow, now=now)
    with pytest.raises(ProjectValidationError):
        PerformanceProjectService._validate_schedule("DRAFT", old, old, complete=True, now=now)


@pytest.mark.parametrize("second_start,blocked", [("2099-01-01T12:00:00Z", True), ("2099-01-02T00:00:00Z", False), ("2099-01-03T00:00:00Z", False)])
def test_project_schedule_calibration_overlap_and_adjoining_boundaries(second_start, blocked):
    from datetime import UTC, datetime
    flow = {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": key, "rules": []} for key in ("first", "second")]}}}, "node_times": {"cal": {"phase_times": {
        "first": {"start_at": "2099-01-01T00:00:00Z", "end_at": "2099-01-02T00:00:00Z"},
        "second": {"start_at": second_start, "end_at": "2099-01-04T00:00:00Z"},
    }}}}
    if blocked:
        with pytest.raises(ProjectValidationError, match="不得重叠"):
            PerformanceProjectService._validate_schedule("DRAFT", {}, flow, now=datetime(2026, 11, 11, tzinfo=UTC))
    else:
        PerformanceProjectService._validate_schedule("DRAFT", {}, flow, now=datetime(2026, 11, 11, tzinfo=UTC))


def test_project_schedule_existing_overlap_is_idempotent_but_new_past_phase_is_blocked():
    from copy import deepcopy
    from datetime import UTC, datetime
    now = datetime(2026, 11, 11, tzinfo=UTC)
    flow = {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": "first", "rules": []}]}}}, "node_times": {"cal": {"phase_times": {
        "first": {"start_at": "2020-01-01T00:00:00Z", "end_at": "2020-01-02T00:00:00Z"},
    }}}}
    PerformanceProjectService._validate_schedule("STARTED", flow, deepcopy(flow), now=now)
    new = deepcopy(flow)
    new["node_settings"]["cal"]["calibration"]["phases"].append({"phase_id": "second", "rules": []})
    new["node_times"]["cal"]["phase_times"]["second"] = {"start_at": "2020-02-01T00:00:00Z", "end_at": "2020-02-02T00:00:00Z"}
    with pytest.raises(ProjectValidationError, match="当前时间"):
        PerformanceProjectService._validate_schedule("STARTED", flow, new, now=now)
    new["node_times"]["cal"]["phase_times"]["second"]["end_at"] = now.isoformat()
    PerformanceProjectService._validate_schedule("STARTED", flow, new, now=now)
    PerformanceProjectService._validate_schedule("ARCHIVED", flow, new, now=now)
    new["node_times"]["cal"]["phase_times"]["second"]["end_at"] = "2099-01-01T00:00:00Z"
    PerformanceProjectService._validate_schedule("STARTED", flow, new, now=now)
    overlapping = deepcopy(flow)
    overlapping["node_settings"]["cal"]["calibration"]["phases"].append({"phase_id": "second", "rules": []})
    overlapping["node_times"]["cal"]["phase_times"]["second"] = deepcopy(overlapping["node_times"]["cal"]["phase_times"]["first"])
    PerformanceProjectService._validate_schedule("STARTED", overlapping, deepcopy(overlapping), now=now)
    with pytest.raises(ProjectValidationError, match="开始时间不可修改"):
        PerformanceProjectService._validate_schedule("STARTED", {"node_times": {"review": flow["node_times"]["cal"]["phase_times"]["first"]}}, {"node_times": {}}, now=now)


@pytest.mark.parametrize("appeal,end,blocked", [
    ("2099-01-01T00:00:00Z", "2099-01-03T00:00:00Z", True),
    ("2099-01-02T00:00:00Z", "2099-01-02T00:00:00Z", True),
    ("2099-01-03T00:00:00Z", "2099-01-02T00:00:00Z", True),
    ("2099-01-02T00:00:00Z", "2099-01-03T00:00:00Z", False),
])
def test_project_schedule_reconsideration_submission_and_processing_order(appeal, end, blocked):
    flow = {"node_settings": {"view": {"result_view": {}}, "appeal": {"result_reconsideration": {}}}, "node_times": {
        "view": {"start_at": "2099-01-01T00:00:00Z", "appeal_deadline": appeal}, "appeal": {"end_at": end},
    }}
    if blocked:
        with pytest.raises(ProjectValidationError):
            PerformanceProjectService._validate_schedule("DRAFT", {}, flow)
    else:
        PerformanceProjectService._validate_schedule("DRAFT", {}, flow, complete=True)


@pytest.mark.asyncio
async def test_project_empty_calibration_rule_draft_saves_despite_previous_completion(monkeypatch):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from app.performance.calibration_service import canonical_flow, resolve_calibration
    flow = canonical_flow(_calibration_rules("PROJECT_ALL"), 1)
    flow["node_times"] = {"calibration-1": {"phase_times": {"first": {"start_at": "2099-01-01T00:00:00Z", "end_at": "2099-01-02T00:00:00Z"}}}}
    target = project("STARTED")
    target.settings = {"configuration_completed": True, "flow_settings": flow}
    updated = deepcopy(flow)
    removed = updated["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"].pop()
    db = SimpleNamespace(add=lambda row: None, commit=AsyncMock(), refresh=AsyncMock())
    service = PerformanceProjectService(db)
    monkeypatch.setattr(service, "_validate_manual_opening_policy", AsyncMock())
    monkeypatch.setattr(service, "_sync_node_task_times", AsyncMock())
    delta = AsyncMock(return_value=({"revoked_tasks": 1}, set()))
    monkeypatch.setattr("app.performance.project_service.apply_calibration_delta", delta)
    payload = {"flow_settings": updated, "calibration_operations": [{"operation": "delete_rule", "node_id": "calibration-1", "phase_id": "first", "rule_id": removed["rule_id"]}]}
    await service.update_project(target, payload, actor_type="PORTAL_USER", actor_id=1)
    assert target.settings["flow_settings"]["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"] == []
    assert target.settings["configuration_completed"] is True
    db.commit.assert_awaited_once()
    delta.assert_awaited_once()
    with pytest.raises(ValueError, match="校准规则"):
        resolve_calibration({"node_id": "calibration-1"}, updated, {}, [], require_complete=True)
    with pytest.raises(ProjectValidationError, match="校准规则"):
        await service.update_project(target, {"configuration_completed": True}, actor_type="PORTAL_USER", actor_id=1)
    assert db.commit.await_count == 1


@pytest.mark.asyncio
async def test_project_unrelated_patch_does_not_revalidate_or_rewrite_historical_times(monkeypatch):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    target = project()
    flow = {"node_settings": {}, "node_times": {"old": {"start_at": "2020-01-02T00:00:00Z", "end_at": "2020-01-01T00:00:00Z"}}}
    target.settings = {"configuration_completed": True, "flow_settings": deepcopy(flow)}
    db = SimpleNamespace(add=lambda row: None, commit=AsyncMock(), refresh=AsyncMock())
    service = PerformanceProjectService(db)
    monkeypatch.setattr(service, "_validate_manual_opening_policy", AsyncMock())
    await service.update_project(target, {"description": "更新说明"}, actor_type="PORTAL_USER", actor_id=1)
    assert target.description == "更新说明" and target.settings["flow_settings"] == flow
    await service.update_project(target, {"flow_settings": deepcopy(flow)}, actor_type="PORTAL_USER", actor_id=1)
    assert target.settings["flow_settings"] == flow and db.commit.await_count == 2


def test_reconsideration_handlers_merge_roles_without_duplicate_tasks():
    from app.performance.reconsideration_service import resolve_handlers
    member = SimpleNamespace(employee_no="E1", direct_supervisor_employee_no="M1", hrbp_employee_no="H1")
    manager = SimpleNamespace(employee_no="M1", direct_supervisor_employee_no=None)
    template = {"executor_config": {"mode": "MULTI_ROLE", "roles": [
        {"type": "HRBP"}, {"type": "REAL_LINE_MANAGER", "levels": ["DIRECT_MANAGER"]},
        {"type": "SPECIFIED_PERSON", "people": [{"employee_no": "H1", "display_name": "HR"}, {"employee_no": "P1", "display_name": "指定处理人"}]},
    ]}}
    assert resolve_handlers(template, member, {"M1": manager}) == ["H1", "M1", "P1"]
    missing_hrbp = {"executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]}}
    assert resolve_handlers(missing_hrbp, SimpleNamespace(employee_no="E1", direct_supervisor_employee_no=None, hrbp_employee_no=None), {"F1": SimpleNamespace(employee_no="F1")}, ["F1"]) == ["F1"]
    partial = {"executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}, {"type": "REAL_LINE_MANAGER", "levels": ["DIRECT_MANAGER"]}]}}
    assert resolve_handlers(partial, SimpleNamespace(employee_no="E1", direct_supervisor_employee_no="M1", hrbp_employee_no=None), {"M1": manager}, ["F1"]) == ["M1"]


def test_reconsideration_fallback_people_round_trip_and_legacy_handler_compatibility():
    flow = {"node_settings": {"reconsideration-1": {"result_reconsideration": {"handler_employee_nos": ["E1", "E1", "E2"]}}}}
    normalized = PerformanceProjectService._validate_flow_settings(flow)
    assert normalized["node_settings"]["reconsideration-1"]["result_reconsideration"] == {"handler_employee_nos": ["E1", "E2"]}
    legacy = {"node_settings": {"reconsideration-1": {"result_reconsideration": {"handler": "E1"}}}}
    assert PerformanceProjectService._validate_flow_settings(legacy)["node_settings"]["reconsideration-1"]["result_reconsideration"] == {"handler_employee_nos": ["E1"]}


@pytest.mark.asyncio
async def test_reconsideration_submission_creates_tasks_and_durable_notifications_once(monkeypatch):
    from datetime import UTC, datetime, timedelta
    from fastapi import HTTPException
    from app.performance import reconsideration_service as service
    from app.performance.models import PerformanceNodeTask, PerformanceReconsiderationNotification, PerformanceResultReconsideration
    project_row = SimpleNamespace(id=1, cycle_ref="cycle:one", settings={"flow_settings": {"node_settings": {"appeal": {"result_reconsideration": {"handler_employee_nos": ["P1", "P2"]}}}}})
    node = SimpleNamespace(id=4, node_id="appeal", config={"time": {"appeal_deadline": (datetime.now(UTC) + timedelta(days=1)).isoformat()}, "template": {"executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]}}})
    values = [project_row, SimpleNamespace(id=2, source_snapshot_id=3), SimpleNamespace(employee_no="E1"), SimpleNamespace(result_version={"v": 2}), node, None]
    async def submission(*args, **kwargs):
        assert kwargs.get("lock") is True
        return values
    async def tasks(*args):
        return []
    monkeypatch.setattr(service, "submission_context", submission)
    from unittest.mock import AsyncMock
    monkeypatch.setattr(service, "freeze_published_result", AsyncMock(return_value=({"task_versions": {"v": 2}}, 2)))
    monkeypatch.setattr(service, "reconsideration_tasks", tasks)
    class Db:
        def __init__(self):
            self.rows = []
            self.commits = 0
            self.people = [SimpleNamespace(employee_no="P1"), SimpleNamespace(employee_no="P2")]
        def add(self, row):
            row.id = len(self.rows) + 1
            self.rows.append(row)
        async def flush(self):
            pass
        async def execute(self, statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: self.people))
        async def commit(self):
            self.commits += 1
    db = Db()
    actor = SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1")
    result = await service.submit_reconsideration(db, 1, "E1", "核对事实", actor)
    assert result["task_count"] == 2
    assert db.commits == 1
    assert len([row for row in db.rows if isinstance(row, PerformanceNodeTask)]) == 2
    assert len([row for row in db.rows if isinstance(row, PerformanceReconsiderationNotification)]) == 2
    appeal = next(row for row in db.rows if isinstance(row, PerformanceResultReconsideration))
    assert appeal.reason == "核对事实" and appeal.result_version == {"v": 2}
    values[-1] = appeal
    with pytest.raises(HTTPException) as error:
        await service.submit_reconsideration(db, 1, "E1", "重复", actor)
    assert error.value.detail == "RECONSIDERATION_ALREADY_SUBMITTED"
    assert db.commits == 1
    values[-1] = None
    node.config["time"]["appeal_deadline"] = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    with pytest.raises(HTTPException) as error:
        await service.submit_reconsideration(db, 1, "E1", "过期", actor)
    assert error.value.detail == "RECONSIDERATION_WINDOW_CLOSED"


@pytest.mark.asyncio
async def test_reconsideration_notification_failure_retries_same_task(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import reconsideration_service as service
    from app.performance.models import PerformanceNodeTask, PerformanceProject
    from app.integrations.feishu import notification_service
    row = SimpleNamespace(id=1, task_id=5, status="pending", attempts=0, last_error=None, next_retry_at=datetime.now(UTC))
    task = SimpleNamespace(id=5, project_id=1, handler_ref="P1", status="pending", revoked_at=None)
    class Savepoint:
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
    class Db:
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [row]))
        def begin_nested(self):
            return Savepoint()
        async def get(self, model, key):
            if model is PerformanceNodeTask:
                return task
            if model is PerformanceProject:
                return SimpleNamespace(id=1, name="项目", status="STARTED")
            return None
        async def refresh(self, row):
            pass
        async def scalar(self, query):
            if "performance_projects" in str(query):
                return SimpleNamespace(id=1, name="项目", status="STARTED")
            return SimpleNamespace(id=9, feishu_user_id="ou_1")
    async def appeal(*args):
        return SimpleNamespace(id=2)
    deliveries = []
    async def send(*args, **kwargs):
        deliveries.append(kwargs["biz_id"])
        if len(deliveries) == 1:
            raise RuntimeError("飞书暂时不可用")
        return SimpleNamespace(status="success", success_count=1, errors=[])
    monkeypatch.setattr(service, "reconsideration_for_task", appeal)
    monkeypatch.setattr(notification_service, "send_notification", send)
    await service.dispatch_notifications(Db())
    assert row.status == "retrying" and row.attempts == 1
    assert row.next_retry_at > datetime.now(UTC)
    row.next_retry_at = datetime.now(UTC)
    await service.dispatch_notifications(Db())
    assert row.status == "sent" and row.last_error is None
    assert deliveries == ["5", "5"]


def context(*permissions: str, refs: tuple[str, ...] = (), portal_entry_permissions: tuple[str, ...] = ()) -> PerformanceAccessContext:
    return PerformanceAccessContext(
        subject_type="PORTAL_USER",
        subject_id=1,
        display_name="管理员",
        account_type=None,
        portal_entry_permissions=portal_entry_permissions,
        role_grants=tuple(PerformanceRoleGrant("project-admin", "PROJECT", ref) for ref in refs),
        permission_codes=permissions,
    )


def project(status="DRAFT", project_ref="project:one"):
    return SimpleNamespace(
        id=1,
        project_ref=project_ref,
        cycle_ref="cycle:one",
        name="项目一",
        description="说明",
        administrators=["张三"],
        status=status,
        evaluated_count=0,
        settings={"flow_settings": {"node_settings": {}}},
        template_id=None,
    )


def test_audience_adjustment_uses_union_and_excludes_every_branch():
    rules = {"groups": [{"conditions": [{"field": "department", "operator": "include", "values": ["研发"]}]}, {"conditions": [{"field": "employee", "operator": "include", "values": ["E2"]}]}]}
    people = [SimpleNamespace(employee_no=no, department=department) for no, department in [("E1", "研发"), ("E2", "销售"), ("E3", "销售"), ("E4", "其他")]]
    added = PerformanceProjectService.adjust_evaluator_rules(rules, include=["E3"])
    removed = PerformanceProjectService.adjust_evaluator_rules(added, exclude=["E1", "E3"])
    assert len(rules["groups"]) == 2
    assert {p.employee_no for p in PerformanceProjectService._matching_people(people, {"evaluator_rules": added})} == {"E1", "E2", "E3"}
    assert {p.employee_no for p in PerformanceProjectService._matching_people(people, {"evaluator_rules": removed})} == {"E2"}


@pytest.mark.parametrize("state", ["STARTED", "ARCHIVED"])
@pytest.mark.parametrize("field,value", [("evaluator_rules", {"groups": []}), ("scope_rules", {"groups": [{"conditions": []}]}), ("scope_limited", True), ("scope_employee_nos", ["E2"])])
def test_started_audience_patch_locked(state, field, value):
    from app.performance.calibration_service import CalibrationConflict
    target = project(state)
    target.settings["evaluator_rules"] = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]}]}
    with pytest.raises(CalibrationConflict) as exc:
        PerformanceProjectService.validate_audience_change(target, {field: value})
    assert exc.value.code == "PROJECT_AUDIENCE_LOCKED"
    PerformanceProjectService.validate_audience_change(target, {"evaluator_rules": target.settings["evaluator_rules"]})
    PerformanceProjectService.validate_audience_change(target, {"name": "新名称"})


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["STARTED", "ARCHIVED"])
async def test_started_preview_uses_actual_members_not_posted_rules(monkeypatch, state):
    from app.performance import projects_router as routes
    target = project(state)
    target.settings["evaluator_rules"] = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]}]}
    person = SimpleNamespace(employee_no="E1", display_name="员工一", direct_supervisor_source_value=None, company_org=None, department=None, department_2=None, department_3=None, job_family=None, job_category=None, standard_position=None, employment_status="在职")
    async def audience(self, project, *, group_index=None): return [person], [person], []
    async def unexpected(*args, **kwargs): raise AssertionError("启动后不得按客户端规则重算成员")
    monkeypatch.setattr(routes, "_get_cycle", lambda *args: _resolved(SimpleNamespace(cycle_ref=target.cycle_ref)))
    monkeypatch.setattr(routes, "_get_project", lambda *args: _resolved(target))
    monkeypatch.setattr(routes, "_assert_cycle_project_view", lambda *args: _resolved(None))
    monkeypatch.setattr(PerformanceProjectService, "project_audience", audience)
    monkeypatch.setattr(PerformanceProjectService, "preview_people", unexpected)
    payload = routes.EvaluatorPreviewPayload(project_id=1)
    result = await routes.evaluator_preview(1, payload, context("performance.cycles.manage"), object())
    assert result.task_generation_count == 1 and result.group_counts == [1]
    page = await routes.evaluator_preview_people(1, payload, 1, 50, None, context("performance.cycles.manage"), object())
    assert page.total == 1 and page.items[0].employee_no == "E1"


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["active", "report_only", "outside_scope", "ineligible", "duplicate", "other_project", "missing_manager", "denied", "archived", "calibration_legacy", "calibration_override", "calibration_missing", "calibration_explicit_empty"])
async def test_reviewee_add_syncs_rules_members_tasks_and_classification(monkeypatch, scenario):
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceCycle, PerformanceProjectMemberSnapshot, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask
    report_only = scenario == "report_only"
    target = project("STARTED")
    target.evaluated_count = 1
    target.settings["evaluator_rules"] = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]}]}
    if scenario == "outside_scope":
        target.settings["scope_rules"] = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]}]}
    cycle = SimpleNamespace(cycle_ref=target.cycle_ref, leaver_enabled=scenario != "ineligible", leaver_start_date=date(2026, 1, 1), leaver_end_date=date(2026, 12, 31), leaver_participation_mode="REPORT_ONLY")
    person = SimpleNamespace(employee_no="E2", portal_user_id=None, display_name="员工二", company_org="集团", department="研发", department_2=None, department_3=None, department_4=None, department_5=None, organization_ref="集团/研发", direct_supervisor_employee_no=None, hrbp_employee_no=None, employee_type="正式", employment_status="离职" if report_only else "在职", departure_date=date(2026, 5, 1) if report_only else None, job_family=None, job_category=None, standard_position=None, position_level=None, hire_date=None)
    if scenario == "ineligible":
        person.employment_status = "离职"
    snapshot = SimpleNamespace(id=7, source_filter={"task_generation_employee_nos": ["E1"]})
    nodes = [SimpleNamespace(id=10, node_id="self", node_type="evaluation", config={"template": {"executor_role_code": "assessment.project_manager" if scenario == "missing_manager" else "assessment.reviewee"}})]
    if scenario.startswith("calibration_"):
        from app.performance.calibration_service import resolve_calibration
        phase_window = {"start_at": "2026-11-06T16:00:00.000Z", "end_at": "2026-11-08T15:59:00.000Z"}
        rule = {"rule_id": "r1", "subject_groups": [{"conditions": [{"operator": "INCLUDE", "values": ["E2"]}]}], "scope": "PROJECT_ALL", "allow_authorize": False}
        flow = {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": "phase-1", "rules": [rule]}]}}}, "node_times": {"cal": dict(phase_window)}}
        if scenario == "calibration_override":
            flow["node_times"]["cal"]["phase_times"] = {"phase-1": {"start_at": "2026-11-07T16:00:00.000Z", "end_at": "2026-11-08T16:59:00.000Z"}}
        if scenario == "calibration_explicit_empty":
            flow["node_times"]["cal"]["phase_times"] = {"phase-1": {"start_at": "", "end_at": ""}}
        frozen = resolve_calibration({"node_id": "cal"}, flow, {"E2": person}, ["E1"])
        snapshot_time = dict(phase_window) if scenario == "calibration_missing" else {**phase_window, "phase_times": {"phase-1": dict(phase_window)}}
        nodes.append(SimpleNamespace(id=11, node_id="cal", node_type="calibration", config={"template": {}, "time": snapshot_time, "calibration": frozen}))
        target.settings["flow_settings"] = flow
    class Db:
        def __init__(self): self.rows = []; self.refreshed = False; self.commits = 0
        async def refresh(self, row, **kwargs):
            assert row is target and kwargs["with_for_update"] is True
            self.refreshed = True
            if scenario == "archived": target.status = "ARCHIVED"
        async def scalar(self, stmt):
            entity = stmt.column_descriptions[0]["entity"]
            if entity is PerformanceCycle: return cycle
            if entity is PerformanceProjectMemberSnapshot:
                assert self.refreshed
                return snapshot
            if entity is PerformanceProjectMember:
                return 99 if scenario == "duplicate" else "E2" if scenario == "other_project" and "JOIN performance_projects" in str(stmt) else None
            return None
        async def execute(self, stmt):
            entity = stmt.column_descriptions[0]["entity"]
            values = nodes if entity is PerformanceProjectNodeSnapshot else ["E2"] if entity is PerformanceProjectMember and scenario == "other_project" else []
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
        def add(self, row): self.rows.append(row)
        async def commit(self): self.commits += 1
    db = Db()
    monkeypatch.setattr(routes, "_project_started", lambda *args: _resolved(target))
    monkeypatch.setattr(routes, "_can_manage_project_like_overview", lambda *args: _resolved(scenario != "denied"))
    monkeypatch.setattr(PerformanceProjectService, "_cycle_snapshot_people", lambda *args: _resolved((SimpleNamespace(status="LOCKED"), [person])))
    monkeypatch.setattr(PerformanceProjectService, "project_audience", lambda *args: _resolved(([SimpleNamespace(employee_no="E1")], [SimpleNamespace(employee_no="E1")], [])))
    if scenario not in {"active", "report_only", "calibration_legacy", "calibration_override"}:
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as rejected:
            await routes.add_project_reviewee(1, routes.RevieweeAddPayload(employee_no="E2"), context("performance.cycles.manage"), db)
        if scenario in {"calibration_missing", "calibration_explicit_empty"}:
            assert rejected.value.detail["code"] == "CALIBRATION_PHASE_TIME_REQUIRED"
        assert not db.rows and db.commits == 0 and target.evaluated_count == 1
        assert len(target.settings["evaluator_rules"]["groups"]) == 1
        return
    result = await routes.add_project_reviewee(1, routes.RevieweeAddPayload(employee_no="E2"), context("performance.cycles.manage"), db)
    assert result.value == "E2" and db.commits == 1
    assert any(isinstance(row, PerformanceProjectMember) for row in db.rows)
    assert len([row for row in db.rows if isinstance(row, PerformanceNodeTask)]) == (0 if report_only else 2 if scenario.startswith("calibration_") else 1)
    if scenario in {"calibration_legacy", "calibration_override"}:
        from datetime import UTC, datetime
        task = next(row for row in db.rows if isinstance(row, PerformanceNodeTask) and row.task_kind == "calibration")
        expected_window = flow["node_times"]["cal"].get("phase_times", {"phase-1": phase_window})["phase-1"]
        assert task.available_at == _parse_time(expected_window["start_at"])
        assert task.due_at == _parse_time(expected_window["end_at"])
        start, end = routes._task_window(task, nodes[-1], target)
        assert routes._review_task_status(task, start.isoformat(), end.isoformat(), datetime(2026, 11, 9, tzinfo=UTC)) == "overdue"
        assert task.status == "pending"
        assert flow["node_times"]["cal"].get("phase_times") == (None if scenario == "calibration_legacy" else {"phase-1": expected_window})
    assert target.evaluated_count == (1 if report_only else 2)
    assert snapshot.source_filter["task_generation_employee_nos"] == (["E1"] if report_only else ["E1", "E2"])
    assert target.settings["evaluator_rules"]["groups"][-1]["conditions"] == [{"field": "employee", "operator": "include", "values": ["E2"]}]


@pytest.mark.parametrize("configured,expected", [
    ({}, "snapshot"),
    ({"start_at": "legacy", "end_at": "legacy"}, "snapshot"),
    ({"phase_times": {"p1": {"start_at": "new-start", "end_at": "new-end"}}}, "project"),
    ({"phase_times": {"p1": {"start_at": "", "end_at": ""}}}, "empty"),
    ({"phase_times": {"other": {"start_at": "other", "end_at": "other"}}}, "missing"),
])
def test_calibration_phase_window_falls_back_only_for_legacy_shape(configured, expected):
    from app.performance.calibration_service import calibration_phase_window
    snapshot = {"start_at": "old-start", "end_at": "old-end"}
    node = SimpleNamespace(node_id="cal", config={"time": {"phase_times": {"p1": snapshot}}})
    flow = {"node_times": {"cal": configured}}
    window = calibration_phase_window(flow, node, "p1")
    assert window == {"snapshot": snapshot, "project": {"start_at": "new-start", "end_at": "new-end"}, "empty": {"start_at": "", "end_at": ""}, "missing": None}[expected]
    assert calibration_phase_window(flow, node, "unrelated") is None


def test_distribution_summary_prefers_phase_level_rules_over_node_level():
    from app.performance.calibration_service import distribution_summary
    node_level_rule = {"assessment_item_id": "node-item", "min_people_operator": "GTE", "min_people_count": 3, "conditions": [{"control_mode": "HARD", "grade_codes": ["S"], "operator": "LTE", "value": 20, "unit": "PERCENT"}], "rounding_method": "ROUND"}
    phase_level_rule = {"assessment_item_id": "phase-item", "min_people_operator": "GTE", "min_people_count": 2, "conditions": [{"control_mode": "SOFT", "grade_codes": ["D"], "operator": "GTE", "value": 10, "unit": "PERCENT"}], "rounding_method": "FLOOR"}
    node = SimpleNamespace(node_id="cal", config={})
    flow = {"node_settings": {"cal": {"calibration": {
        "force_distribution_enabled": True,
        "distribution": {"mode": "UNIFIED", "rules": [node_level_rule], "scope_configured": False},
        "phases": [
            {"phase_id": "p1", "rules": [{"scope": "PROJECT_ALL", "allow_authorize": False, "distribution_rules": [phase_level_rule]}]},
            {"phase_id": "p2", "rules": [{"scope": "PROJECT_ALL", "allow_authorize": False}]},
        ],
    }}}}
    summary = distribution_summary(flow, node, "p1")
    assert summary["force_distribution_enabled"] is True
    assert summary["mode"] == "UNIFIED"
    assert summary["rules"] == [phase_level_rule]
    assert any("phase-item" in line and "适用人数大于等于2人时生效" in line for line in summary["lines"])
    assert any("建议：D 大于等于 10%" in line for line in summary["lines"])
    assert any("取整方式：向下取整" in line for line in summary["lines"])
    # 未配置 phase 级 distribution_rules 时回退节点级
    fallback = distribution_summary(flow, node, "p2")
    assert fallback["rules"] == [node_level_rule]
    # 未开启强制分布
    flow["node_settings"]["cal"]["calibration"]["force_distribution_enabled"] = False
    assert distribution_summary(flow, node, "p2")["force_distribution_enabled"] is False


def test_distribution_summary_uses_assessment_names_when_provided():
    from app.performance.calibration_service import distribution_summary
    rule = {"assessment_item_id": "item-123", "min_people_operator": "GTE", "min_people_count": 3, "conditions": [{"control_mode": "HARD", "grade_codes": ["S"], "operator": "LTE", "value": 20, "unit": "PERCENT"}], "rounding_method": "ROUND"}
    node = SimpleNamespace(node_id="cal", config={})
    flow = {"node_settings": {"cal": {"calibration": {"force_distribution_enabled": True, "distribution": {"mode": "UNIFIED", "rules": [rule], "scope_configured": False}, "phases": []}}}}
    summary = distribution_summary(flow, node, "p1", {"item-123": "绩效得分"})
    assert any("绩效得分：适用人数大于等于3人时生效" in line for line in summary["lines"])
    assert not any("item-123" in line for line in summary["lines"])
    # 无映射时兜底 id
    fallback = distribution_summary(flow, node, "p1", {})
    assert any("item-123：适用人数大于等于3人时生效" in line for line in fallback["lines"])


@pytest.mark.asyncio
async def test_workbench_distribution_tips_disabled_when_force_distribution_off(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProject

    flow = {"node_settings": {"calibration": {"calibration": {
        "force_distribution_enabled": False,
        "distribution": {"mode": "UNIFIED", "rules": [{"assessment_item_id": "grade", "min_people_operator": "GTE", "min_people_count": 3, "conditions": [{"control_mode": "HARD", "grade_codes": ["S"], "operator": "LTE", "value": 20, "unit": "PERCENT"}], "rounding_method": "ROUND"}], "scope_configured": False},
        "phases": [],
    }}}}
    project = SimpleNamespace(id=1, cycle_ref="C1", settings={"flow_settings": flow, "template_id": ""})
    node = SimpleNamespace(id=11, project_id=1, node_id="calibration", node_type="calibration", config={
        "calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": "E1"}]}]},
        "template": {"content": [{"content_id": "assessment", "type": "rating", "name": "综合评估", "items": [{"id": "grade", "kind": "rating", "label": "绩效评级", "options": [{"id": "S", "code": "S", "label": "S"}]}]}]},
    })
    task = SimpleNamespace(id=20, project_id=1, cycle_ref="C1", task_kind="calibration", phase_id="phase-1", handler_ref="M1", status="pending", submitted_at=None, target_employee_no="E1", available_at=None, due_at=None, answers={})
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="M1")
    answers = AsyncMock(return_value={"grade": "S"})
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(routes, "_calibration_answers", answers)
    class Db:
        async def get(self, model, key): return project if model is PerformanceProject else None
        async def execute(self, query): return SimpleNamespace(all=lambda: [(task, node)])
    result = await routes.workbench_task_distribution_tips("calibration", 1, context(), Db(), None)
    assert result["enabled"] is False
    assert result["total_people"] == 1
    assert result["rated_people"] == 0
    answers.assert_not_awaited()
    assert result["rules"] == []


@pytest.mark.asyncio
async def test_workbench_distribution_tips_computes_percent_target_and_diff(monkeypatch):
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProject

    flow = {"node_settings": {"calibration": {"calibration": {
        "force_distribution_enabled": True,
        "distribution": {"mode": "UNIFIED", "rules": [
            {"assessment_item_id": "grade", "min_people_operator": "GTE", "min_people_count": 3, "conditions": [{"control_mode": "HARD", "grade_codes": ["S"], "operator": "LTE", "value": 20, "unit": "PERCENT"}], "rounding_method": "ROUND"},
            {"assessment_item_id": "grade", "min_people_operator": "GTE", "min_people_count": 3, "conditions": [{"control_mode": "SOFT", "grade_codes": ["D"], "operator": "LTE", "value": 20, "unit": "PERCENT"}], "rounding_method": "ROUND"},
        ], "scope_configured": False},
        "phases": [],
    }}}}
    project = SimpleNamespace(id=1, cycle_ref="C1", settings={"flow_settings": flow, "template_id": ""})
    node = SimpleNamespace(id=11, project_id=1, node_id="calibration", node_type="calibration", config={
        "calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": no} for no in ("E1", "E2", "E3", "E4", "E5")]}]},
        "template": {"content": [{"content_id": "assessment", "type": "rating", "name": "综合评估", "items": [{"id": "grade", "kind": "rating", "label": "绩效评级", "options": [{"id": "S", "code": "S", "label": "S"}, {"id": "D", "code": "D", "label": "D"}]}]}]},
    })
    tasks = []
    for index, no in enumerate(("E1", "E2", "E3", "E4", "E5")):
        tasks.append(SimpleNamespace(id=20 + index, member_snapshot_id=1, project_id=1, cycle_ref="C1", task_kind="calibration", phase_id="phase-1", handler_ref="M1", status="pending", submitted_at=None, target_employee_no=no, available_at=None, due_at=None, answers={}))
    grade = {"E1": "S", "E2": "S", "E3": "D", "E4": "A", "E5": "A"}
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="M1")
    async def answers(task, *args, **kwargs): return {"grade": grade[task.target_employee_no]}
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(routes, "_calibration_answers", answers)
    class Db:
        async def get(self, model, key): return project if model is PerformanceProject else None
        async def execute(self, query): return SimpleNamespace(all=lambda: [(task, node) for task in tasks], scalars=lambda: SimpleNamespace(all=lambda: []))
    result = await routes.workbench_task_distribution_tips("calibration", 1, context(), Db(), None)
    assert result["enabled"] is True
    assert result["total_people"] == 5
    # E4/E5 的答案 "A" 不在模板 options 内，未解析出评级 → 不计入 rated_people
    assert result["rated_people"] == 3
    assert result["rules"][0]["assessment_label"] == "绩效评级"
    hard = result["rules"][0]["conditions"][0]
    assert hard["control_mode"] == "HARD"
    assert hard["grades"] == ["S"]
    assert hard["unit"] == "PERCENT"
    assert hard["value"] == 20
    assert hard["target_people"] == 1
    assert hard["current_people"] == 2
    assert hard["diff"] == 1
    assert hard["violated"] is True
    soft = result["rules"][1]["conditions"][0]
    assert soft["control_mode"] == "SOFT"
    assert soft["current_people"] == 1
    assert soft["target_people"] == 1
    assert soft["diff"] == 0
    assert soft["violated"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("control_mode", ["HARD", "SOFT"])
@pytest.mark.parametrize("unit", ["PERCENT", "PEOPLE"])
@pytest.mark.parametrize("operator, current_people, violated", [
    ("EQ", 0, True), ("EQ", 1, False), ("EQ", 2, True),
    ("LT", 0, False), ("LT", 1, True), ("LT", 2, True),
    ("LTE", 0, False), ("LTE", 1, False), ("LTE", 2, True),
    ("GT", 0, True), ("GT", 1, True), ("GT", 2, False),
    ("GTE", 0, True), ("GTE", 1, False), ("GTE", 2, False),
])
async def test_workbench_distribution_tips_respects_comparison_operator(monkeypatch, control_mode, unit, operator, current_people, violated):
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProject

    rule = {"assessment_item_id": "grade", "min_people_operator": "GTE", "min_people_count": 1,
            "conditions": [{"control_mode": control_mode, "grade_codes": ["S"], "operator": operator,
                            "value": 20 if unit == "PERCENT" else 1, "unit": unit}], "rounding_method": "ROUND"}
    flow = {"node_settings": {"calibration": {"calibration": {
        "force_distribution_enabled": True,
        "distribution": {"mode": "UNIFIED", "rules": [rule], "scope_configured": False}, "phases": [],
    }}}}
    project = SimpleNamespace(id=1, cycle_ref="C1", settings={"flow_settings": flow, "template_id": ""})
    node = SimpleNamespace(id=11, project_id=1, node_id="calibration", node_type="calibration", config={
        "calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": f"E{index}"} for index in range(5)]}]},
        "template": {"content": [{"content_id": "assessment", "type": "rating", "name": "综合评估", "items": [{"id": "grade", "kind": "rating", "label": "绩效评级", "options": [{"id": "S", "code": "S", "label": "S"}]}]}]},
    })
    tasks = [SimpleNamespace(id=20 + index, member_snapshot_id=1, project_id=1, task_kind="calibration", handler_ref="M1", phase_id="phase-1", target_employee_no=f"E{index}", answers={}) for index in range(5)]
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="M1")
    async def answers(task, *args, **kwargs): return {"grade": "S"} if task.id < 20 + current_people else {}
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(routes, "_calibration_answers", answers)
    class Db:
        async def get(self, model, key): return project if model is PerformanceProject else None
        async def execute(self, query): return SimpleNamespace(all=lambda: [(task, node) for task in tasks], scalars=lambda: SimpleNamespace(all=lambda: []))

    result = await routes.workbench_task_distribution_tips("calibration", 1, context(), Db(), None)
    condition = result["rules"][0]["conditions"][0]
    assert condition["control_mode"] == control_mode
    assert condition["operator"] == operator
    assert condition["unit"] == unit
    assert condition["target_people"] == 1
    assert condition["current_people"] == current_people
    assert condition["diff"] == current_people - 1
    assert condition["violated"] is violated


@pytest.mark.asyncio
async def test_workbench_distribution_tips_phase_rules_override_node_and_people_unit(monkeypatch):
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProject

    node_rule = {"assessment_item_id": "grade", "min_people_operator": "GTE", "min_people_count": 3, "conditions": [{"control_mode": "HARD", "grade_codes": ["S"], "operator": "LTE", "value": 20, "unit": "PERCENT"}], "rounding_method": "ROUND"}
    phase_rule = {"assessment_item_id": "grade", "min_people_operator": "GTE", "min_people_count": 2, "conditions": [{"control_mode": "HARD", "grade_codes": ["S"], "operator": "LTE", "value": 1, "unit": "PEOPLE"}], "rounding_method": "FLOOR"}
    flow = {"node_settings": {"calibration": {"calibration": {
        "force_distribution_enabled": True,
        "distribution": {"mode": "UNIFIED", "rules": [node_rule], "scope_configured": False},
        "phases": [{"phase_id": "phase-1", "rules": [{"scope": "PROJECT_ALL", "allow_authorize": False, "distribution_rules": [phase_rule]}]}],
    }}}}
    project = SimpleNamespace(id=1, cycle_ref="C1", settings={"flow_settings": flow, "template_id": ""})
    node = SimpleNamespace(id=11, project_id=1, node_id="calibration", node_type="calibration", config={
        "calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": no} for no in ("E1", "E2", "E3")]}]},
        "template": {"content": [{"content_id": "assessment", "type": "rating", "name": "综合评估", "items": [{"id": "grade", "kind": "rating", "label": "绩效评级", "options": [{"id": "S", "code": "S", "label": "S"}]}]}]},
    })
    tasks = []
    for index, no in enumerate(("E1", "E2", "E3")):
        tasks.append(SimpleNamespace(id=30 + index, member_snapshot_id=1, project_id=1, cycle_ref="C1", task_kind="calibration", phase_id="phase-1", handler_ref="M1", status="pending", submitted_at=None, target_employee_no=no, available_at=None, due_at=None, answers={}))
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="M1")
    async def answers(task, *args, **kwargs): return {"grade": "S"}
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(routes, "_calibration_answers", answers)
    class Db:
        async def get(self, model, key): return project if model is PerformanceProject else None
        async def execute(self, query): return SimpleNamespace(all=lambda: [(task, node) for task in tasks], scalars=lambda: SimpleNamespace(all=lambda: []))
    result = await routes.workbench_task_distribution_tips("calibration", 1, context(), Db(), None)
    assert result["enabled"] is True
    # phase 级 distribution_rules 覆盖节点级：PEOPLE 单位直接取目标值
    condition = result["rules"][0]["conditions"][0]
    assert condition["unit"] == "PEOPLE"
    assert condition["value"] == 1
    assert condition["target_people"] == 1
    assert condition["current_people"] == 3
    assert condition["diff"] == 2
    assert condition["violated"] is True
    assert condition["rounding"] == "FLOOR"


def test_calibration_member_increment_keeps_old_assignments_and_adds_all_handlers():
    from app.performance.calibration_service import resolve_calibration, extend_calibration_member
    people = {no: SimpleNamespace(employee_no=no, direct_supervisor_employee_no=None) for no in ["E1", "E2", "M1", "M2"]}
    rule = {"rule_id": "r1", "subject_groups": [{"conditions": [{"operator": "INCLUDE", "values": ["M1", "M2"]}]}], "scope": "PROJECT_ALL", "allow_authorize": True}
    flow = {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": "p1", "rules": [rule]}]}}}}
    frozen = resolve_calibration({"node_id": "cal"}, flow, people, ["E1"], require_complete=True)
    result, delta = extend_calibration_member(SimpleNamespace(node_id="cal", config={"calibration": frozen}), flow, people, ["E1"], "E2")
    assert frozen["evaluated_count"] == 1
    assert result["evaluated_count"] == result["assigned_count"] == 2
    assert len(result["phases"][0]["assignments"]) == 4
    assert {(item["handler_ref"], item["employee_no"]) for item in delta[0]["assignments"]} == {("M1", "E2"), ("M2", "E2")}
    assert len(result["phases"][0]["rule_sources"][0]["assignments"]) == 4


def test_admin_preview_requires_dev_debug_and_admin_permission(monkeypatch):
    admin = context("performance.cycles.manage")
    portal_admin = context(portal_entry_permissions=("performance.admin",))
    ordinary = context()
    monkeypatch.setattr(settings, "APP_ENV", "dev")
    monkeypatch.setattr(settings, "PERFORMANCE_DEV_ADMIN_DEBUG", False)
    assert not performance_admin_preview_enabled(admin)
    assert not performance_admin_preview_enabled(portal_admin)
    monkeypatch.setattr(settings, "PERFORMANCE_DEV_ADMIN_DEBUG", True)
    assert performance_admin_preview_enabled(admin)
    assert performance_admin_preview_enabled(portal_admin)
    assert not performance_admin_preview_enabled(ordinary)
    monkeypatch.setattr(settings, "APP_ENV", "prod")
    assert not performance_admin_preview_enabled(admin)


    with pytest.raises(ValidationError):
        ProjectPayload(name="")
    with pytest.raises(ValidationError):
        ProjectPayload(name="项目一", unknown="value")


def test_result_opening_requires_complete_tasks_and_configured_rating_answers():
    from datetime import UTC, datetime
    from app.performance.projects_router import _result_ready, _previous_finished, _manual_openable, _result_opening_scope

    schema = [{"fields": [{"id": "rating-a", "type": "rating", "options": [{"id": "A", "label": "优秀"}]}, {"id": "rating-b", "type": "rating", "options": [{"id": "B", "label": "良好"}]}]}]
    submitted = datetime(2026, 10, 19, tzinfo=UTC)
    first = SimpleNamespace(id=1, status="completed", submitted_at=submitted, answers={"rating-a": "A", "rating-b": "B"}, target_employee_no="E001", node_snapshot_id=11)
    second = SimpleNamespace(id=2, status="pending", submitted_at=None, answers={}, target_employee_no="E001", node_snapshot_id=11)
    assert not _result_ready([first, second], schema)
    second.status = "completed"
    second.submitted_at = submitted
    second.answers = {"rating-a": "A"}
    assert not _result_ready([first, second], schema)
    second.answers["rating-b"] = "B"
    assert _result_ready([first, second], schema)
    assert not _result_ready([], schema)
    assert not _result_ready([first], [{"fields": [{"id": "score", "type": "rich_text"}]}])
    previous = SimpleNamespace(id=12, node_type="calibration")
    assert not _previous_finished("E001", previous, [])
    assert not _previous_finished("E001", previous, [SimpleNamespace(target_employee_no="E001", node_snapshot_id=12, status="pending", submitted_at=None)])
    assert _previous_finished("E001", previous, [SimpleNamespace(target_employee_no="E001", node_snapshot_id=12, status="completed", submitted_at=submitted, calibration_completed_at=submitted)])

    project = SimpleNamespace(project_ref="project:one", settings={"flow_settings": {"node_settings": {"view": {"result_view": {"manual_enabled": True}}}, "node_times": {"view": {"start_at": "2026-10-19T00:00:00Z"}}}})
    view = SimpleNamespace(node_id="view", config={})
    member = SimpleNamespace(employee_no="E001", organization_ref="总部/研发")
    state = (view, SimpleNamespace(id=11), None, [member], [first, second], schema)
    assert _manual_openable(project, member, state, submitted) is None
    project.settings["flow_settings"]["node_settings"]["view"]["result_view"]["manual_enabled"] = False
    assert _manual_openable(project, member, state, submitted) == "MANUAL_OPENING_DISABLED"
    grant = SimpleNamespace(scope_type="ORG", scope_ref="总部", is_active=True)
    role = SimpleNamespace(is_active=True, function_permission_keys=["performance.frontend.result-open"])
    assert _result_opening_scope(context(), [(role, grant)], project, member)
    assert not _result_opening_scope(context(), [(role, grant)], project, SimpleNamespace(organization_ref="分部/研发"))


def test_result_opening_batch_contract_is_bounded_and_forbids_unexpected_fields():
    from app.performance.projects_router import ResultOpeningBatchPayload

    assert ResultOpeningBatchPayload.model_validate({"employee_nos": ["E001"]}).employee_nos == ["E001"]
    with pytest.raises(ValidationError):
        ResultOpeningBatchPayload.model_validate({"employee_nos": []})
    with pytest.raises(ValidationError):
        ResultOpeningBatchPayload.model_validate({"employee_nos": ["E001"], "actor_ref": "forged"})


@pytest.mark.asyncio
async def test_result_opening_list_and_batch_deny_roles_without_function_key(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router

    async def grants(_db, _context):
        return [(SimpleNamespace(is_active=True, function_permission_keys=[]), SimpleNamespace(scope_type="GLOBAL", scope_ref="GLOBAL"))]

    from unittest.mock import AsyncMock
    monkeypatch.setattr(projects_router, "_opening_role_grants", grants)
    monkeypatch.setattr(projects_router, "_opening_project_members", AsyncMock(return_value=[]))
    with pytest.raises(HTTPException) as listed:
        await projects_router.result_opening_people(1, context=context(), db=object())
    assert listed.value.status_code == 403
    with pytest.raises(HTTPException) as opened:
        await projects_router.open_cycle_results(1, projects_router.ResultOpeningBatchPayload(employee_nos=["E001"]), context=context(), db=object())
    assert opened.value.status_code == 403


def test_project_payload_normalizes_duplicate_administrators():
    name, description, administrators, settings = PerformanceProjectService._validate_payload({
        "name": " 项目一 ",
        "description": " 说明 ",
        "administrators": ["张三", " 张三 ", ""],
    })
    assert (name, description, administrators) == ("项目一", "说明", ["张三"])


def test_project_delete_allows_started_with_audit():
    import asyncio

    class _RecordingDB:
        def __init__(self):
            self.deleted = []
            self.committed = 0

        def add(self, *_args):
            pass

        async def delete(self, obj):
            self.deleted.append(obj)

        async def commit(self):
            self.committed += 1

    class _RecordingAudit:
        def __init__(self):
            self.events = []

        def append_event(self, event):
            self.events.append(event)

    async def run(status):
        db = _RecordingDB()
        service = PerformanceProjectService(db)  # type: ignore[arg-type]
        service.audit = _RecordingAudit()
        target = project(status)
        await service.delete_project(target, actor_type="PORTAL_USER", actor_id=7)
        return db, service, target

    for status in ("DRAFT", "STARTED"):
        db, service, target = asyncio.run(run(status))
        assert db.deleted == [target]
        assert db.committed == 1
        assert service.audit.events[0].event_type == "PERFORMANCE_PROJECT_DELETED"
        assert service.audit.events[0].subject_ref == "project:one"


def test_project_delete_removes_draft_and_writes_audit():
    import asyncio

    class _RecordingDB:
        def __init__(self):
            self.deleted = []
            self.committed = 0

        def add(self, *_args):
            pass

        async def delete(self, obj):
            self.deleted.append(obj)

        async def commit(self):
            self.committed += 1

    class _RecordingAudit:
        def __init__(self):
            self.events = []

        def append_event(self, event):
            self.events.append(event)

    async def run():
        db = _RecordingDB()
        service = PerformanceProjectService(db)  # type: ignore[arg-type]
        service.audit = _RecordingAudit()
        draft = project("DRAFT")
        await service.delete_project(draft, actor_type="PORTAL_USER", actor_id=7)
        return db, service, draft

    db, service, draft = asyncio.run(run())
    assert db.deleted == [draft]
    assert db.committed == 1
    assert service.audit.events[0].event_type == "PERFORMANCE_PROJECT_DELETED"
    assert service.audit.events[0].subject_ref == "project:one"




@pytest.mark.asyncio
async def test_template_task_rejects_unmapped_or_other_employee(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router

    task = SimpleNamespace(id=1, cycle_ref="cycle:one", handler_ref="EMP-1", task_kind="evaluation", target_employee_no="EMP-2")
    node = SimpleNamespace(node_type="evaluation")

    class Result:
        def scalars(self):
            return SimpleNamespace(all=lambda: [])
        def first(self):
            return (task, node)

    class Db:
        async def execute(self, _statement):
            return Result()

    async def trusted(_db, _context, *, cycle_ref, require_employee_identity):
        assert cycle_ref == "cycle:one" and require_employee_identity
        return SimpleNamespace(actor_ref="EMP-3")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", trusted)
    with pytest.raises(HTTPException) as denied:
        await projects_router._self_summary_task(1, context(), Db(), "evaluation")
    assert denied.value.status_code == 404

    async def unmapped(*_args, **_kwargs):
        raise projects_router.PerformanceIdentityMappingNotFound("no identity")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", unmapped)
    with pytest.raises(HTTPException) as denied:
        await projects_router._self_summary_task(1, context(), Db(), "evaluation")
    assert denied.value.status_code == 404


def test_real_line_handlers_follow_selected_snapshot_levels():
    from app.performance.project_service import _resolve_node_handlers

    people = {
        "subject": SimpleNamespace(employee_no="subject", direct_supervisor_employee_no="m1", hrbp_employee_no=None),
        "m1": SimpleNamespace(employee_no="m1", direct_supervisor_employee_no="m2"),
        "m2": SimpleNamespace(employee_no="m2", direct_supervisor_employee_no="m3"),
        "m3": SimpleNamespace(employee_no="m3", direct_supervisor_employee_no="m4"),
        "m4": SimpleNamespace(employee_no="m4", direct_supervisor_employee_no="m5"),
        "m5": SimpleNamespace(employee_no="m5", direct_supervisor_employee_no=None),
    }
    node = {"node_type": "evaluation", "executor_label": "实线上级", "executor_types": ["DIRECT_MANAGER", "LEVEL_2_MANAGER", "LEVEL_3_MANAGER_PLUS"]}
    assert _resolve_node_handlers(node, people["subject"], people) == {"m1", "m3", "m4", "m5"}
    assert _resolve_node_handlers({**node, "executor_label": "虚线上级"}, people["subject"], people) == set()
    project_member = SimpleNamespace(employee_no="subject", direct_supervisor_employee_no="m1", hrbp_employee_no=None, project_manager_employee_no="m2")
    assert _resolve_node_handlers({"node_type": "evaluation", "executor_types": ["PROJECT_MANAGER"]}, project_member, people) == {"m2"}
    project_member.project_manager_employee_no = None
    assert _resolve_node_handlers({"node_type": "evaluation", "executor_types": ["PROJECT_MANAGER"]}, project_member, people) == set()


def test_real_line_handlers_stop_at_cyclic_supervisor_chain():
    from app.performance.project_service import _resolve_node_handlers

    people = {
        "subject": SimpleNamespace(employee_no="subject", direct_supervisor_employee_no="m1", hrbp_employee_no=None),
        "m1": SimpleNamespace(employee_no="m1", direct_supervisor_employee_no="m2"),
        "m2": SimpleNamespace(employee_no="m2", direct_supervisor_employee_no="m1"),
    }
    node = {"node_type": "reviewer_360_confirm", "executor_label": "实线上级", "executor_types": ["DIRECT_MANAGER", "LEVEL_1_MANAGER", "LEVEL_3_MANAGER_PLUS"]}
    assert _resolve_node_handlers(node, people["subject"], people) == {"m1", "m2"}


def test_review_nodes_follow_template_executor_mapping():
    from app.performance.assessment_roles import ROLE_LINE_MANAGER, ROLE_METRIC_EVALUATOR, ROLE_PROJECT_MANAGER, ROLE_REVIEWEE, ROLE_REVIEWER_360

    assert _review_node_category("work_summary", None, has_task=False) == "mine"
    assert _review_node_category("evaluation", ROLE_REVIEWEE, has_task=False) == "mine"
    assert _review_node_category("evaluation", ROLE_LINE_MANAGER, has_task=False) == "team"
    assert _review_node_category("evaluation", ROLE_PROJECT_MANAGER, has_task=False) == "team"
    assert _review_node_category("reviewer_360_confirm", None, has_task=False) == "team"
    assert _review_node_category("result_reconsideration", None, has_task=False) is None
    assert _review_node_category("evaluation", ROLE_REVIEWER_360, has_task=False) is None
    assert _review_node_category("evaluation", ROLE_REVIEWER_360, has_task=True) == "others"
    assert _review_node_category("evaluation", ROLE_METRIC_EVALUATOR, has_task=True) == "others"


def test_review_node_status_has_three_time_based_states():
    from datetime import UTC, datetime

    now = datetime(2026, 9, 10, 12, 0, tzinfo=UTC)
    assert _review_node_status("2026-09-11T00:00:00Z", "2026-09-12T00:00:00Z", now) == "not_started"
    assert _review_node_status("2026-09-10T00:00:00Z", "2026-09-10T11:00:00Z", now) == "overdue"
    assert _review_node_status("2026-09-10T00:00:00Z", "2026-09-12T00:00:00Z", now) == "pending"


def test_review_overview_keeps_preferred_task_and_completed_state():
    from datetime import UTC, datetime

    from app.performance.projects_router import _review_task_status, _select_review_task, _task_entry_mode

    pending = SimpleNamespace(id=145, submitted_at=None, task_kind="evaluation")
    completed = SimpleNamespace(id=146, submitted_at=datetime(2026, 9, 17, tzinfo=UTC), task_kind="work_summary")

    assert _select_review_task([pending, completed], 146) is completed
    assert _select_review_task([completed, pending]) is pending
    assert _review_task_status(completed, None, None) == "completed"
    assert _review_task_status(pending, None, None) == "pending"
    assert _task_entry_mode(completed) == "template_task"
    assert _task_entry_mode(pending) == "template_task"
    assert _task_entry_mode(None) == "route"


def test_evaluation_self_task_uses_completed_template_overview_contract():
    from datetime import UTC, datetime

    from app.performance.projects_router import _TASK_ENTRY_MODES, _review_task_status, _task_entry_mode

    completed = SimpleNamespace(id=147, submitted_at=datetime(2026, 9, 17, tzinfo=UTC), task_kind="evaluation")

    assert "evaluation" in _TASK_ENTRY_MODES
    assert _task_entry_mode(completed) == "template_task"
    assert _review_task_status(completed, "2026-09-01T00:00:00Z", "2026-09-30T00:00:00Z") == "completed"


def _pm_project(project_id, name, cycle_id, *, administrators=("张三",), status="STARTED", project_ref="project:x"):
    return SimpleNamespace(
        id=project_id,
        project_ref=f"{project_ref}:{project_id}",
        cycle_ref=f"cycle:{cycle_id}",
        name=name,
        administrators=list(administrators),
        status=status,
        settings={"data_managers": ["PROJECT_ADMIN", "HRBP"]},
    )


def _pm_cycle(cycle_id, name="周期"):
    from datetime import UTC, datetime
    return SimpleNamespace(id=cycle_id, cycle_ref=f"cycle:{cycle_id}", name=name, start_at=datetime(2026, 1, 1, tzinfo=UTC), end_at=datetime(2026, 12, 31, tzinfo=UTC))


def _frontend_access(*, cycles=(), review_projects=(), manage_projects=(), workbench_projects=(), actor_ref="E001", visible=None, tasks=None, voluntary=None, scopes=None, features=None, manageable=()):
    from app.performance.navigation_service import FrontendAccess
    return FrontendAccess(
        cycles=list(cycles),
        review_projects=list(review_projects),
        manage_projects=list(manage_projects),
        workbench_projects=list(workbench_projects),
        actor_ref=actor_ref,
        actor_refs_by_cycle={cycle.cycle_ref: actor_ref for cycle in cycles},
        visible_node_ids_by_project=visible or {},
        task_ids_by_project=tasks or {},
        voluntary_node_ids_by_project=voluntary or {},
        management_scopes=scopes or {},
        management_features=features or {},
        manageable_cycle_refs=set(manageable),
    )


@pytest.mark.asyncio
async def test_project_management_overview_filters_cycles_and_projects_by_involvement(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router
    from app.performance.models import PerformanceNodeTask, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceResultOpening

    cycle_one = _pm_cycle(1, "周期一")
    cycle_two = _pm_cycle(2, "周期二")
    project_one = _pm_project(1, "乙项目", 1, administrators=["张三"])
    project_two = _pm_project(2, "丙项目", 2, administrators=["张三"])
    access = _frontend_access(
        cycles=[cycle_one, cycle_two],
        manage_projects=[(project_one, cycle_one), (project_two, cycle_two)],
        scopes={1: None, 2: None},
        features={1: {"performance.frontend.progress"}, 2: {"performance.frontend.progress"}},
        manageable={cycle_one.cycle_ref, cycle_two.cycle_ref},
    )

    async def resolve(_db, _context):
        return access

    monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)
    from unittest.mock import AsyncMock
    monkeypatch.setattr(projects_router, "_opening_project_members", AsyncMock(return_value=[]))
    monkeypatch.setattr(projects_router, "_opening_role_grants", AsyncMock(return_value=[]))

    class Db:
        async def scalar(self, _query):
            return None

        async def execute(self, query):
            model = query.column_descriptions[0].get("entity")
            if model in {PerformanceNodeTask, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceResultOpening}:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            raise AssertionError(model)

    result = await projects_router.project_management_overview(None, context(), Db())
    assert [cycle["cycle_id"] for cycle in result["cycles"]] == [1, 2]
    assert result["active_cycle"]["cycle_id"] == 1
    assert [item["project_name"] for item in result["projects"]] == ["乙项目"]
    assert result["hrbp_scope"] == []
    assert result["category"] == {"key": "admin", "label": "项目管理员"}
    assert len(result["completion_nodes"]) == 8

    explicit = await projects_router.project_management_overview(2, context(), Db())
    assert explicit["active_cycle"]["cycle_id"] == 2
    assert [item["project_name"] for item in explicit["projects"]] == ["丙项目"]

    with pytest.raises(HTTPException) as denied:
        empty_access = _frontend_access(cycles=[cycle_one])
        async def no_identity(_db, _context):
            return empty_access
        monkeypatch.setattr(projects_router, "resolve_frontend_access", no_identity)
        await projects_router.project_management_overview(None, context("performance.cycles.manage"), Db())
    assert denied.value.status_code == 404


@pytest.mark.asyncio
async def test_project_management_overview_empty_and_missing_cycle(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router

    async def empty_access(_db, _context):
        return _frontend_access()

    monkeypatch.setattr(projects_router, "resolve_frontend_access", empty_access)
    empty = await projects_router.project_management_overview(None, context(), object())
    assert empty == {"cycles": [], "active_cycle": None, "projects": [], "completion_nodes": [], "hrbp_scope": [], "category": {"key": "admin", "label": "项目管理员"}}

    with pytest.raises(HTTPException) as exc_info:
        await projects_router.project_management_overview(99, context(), object())
    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_project_completion_nodes_aggregate_real_deadlines_and_task_progress():
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceNodeTask, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceResultOpening, PerformanceResultReconsideration

    project = _pm_project(1, "项目", 1)
    project.settings = {"flow_settings": {}}
    members = [SimpleNamespace(snapshot_id=10, employee_no="E001"), SimpleNamespace(snapshot_id=10, employee_no="E002")]
    nodes = [
        SimpleNamespace(id=11, project_id=1, node_id="summary", node_type="work_summary", node_order=1, name="工作总结", config={"template": {"executor_types": ["SUBJECT"]}, "time": {"start_at": "2026-09-01T00:00:00Z", "end_at": "2026-10-01T15:59:00Z"}}),
        SimpleNamespace(id=12, project_id=1, node_id="self", node_type="evaluation", node_order=2, name="自评", config={"template": {"executor_types": ["SUBJECT"]}, "time": {"start_at": "2026-10-01T00:00:00Z", "end_at": "2026-10-10T15:59:00Z"}}),
        SimpleNamespace(id=13, project_id=1, node_id="reconsider", node_type="result_reconsideration", node_order=3, name="结果复议处理", config={"template": {}, "time": {"start_at": "2026-09-01T00:00:00Z", "end_at": "2026-10-10T15:59:00Z"}}),
    ]
    tasks = [
        SimpleNamespace(project_id=1, node_snapshot_id=11, submitted_at=datetime(2026, 9, 20, tzinfo=UTC), status="completed"),
        SimpleNamespace(project_id=1, node_snapshot_id=11, submitted_at=None, status="pending"),
        SimpleNamespace(project_id=1, node_snapshot_id=12, submitted_at=None, status="pending"),
        SimpleNamespace(project_id=1, node_snapshot_id=13, target_employee_no="E001", submitted_at=None, status="pending"),
    ]

    class Db:
        async def scalar(self, _query):
            return 10

        async def execute(self, query):
            model = query.column_descriptions[0]["entity"]
            if model is PerformanceResultReconsideration:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            if model is PerformanceProjectMember:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: members))
            if model is PerformanceProjectNodeSnapshot:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: nodes))
            if model is PerformanceNodeTask:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: tasks))
            if model is PerformanceResultOpening:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            raise AssertionError(model)

    result = await projects_router._project_completion_nodes([project], Db(), datetime(2026, 9, 23, tzinfo=UTC))
    by_key = {item["key"]: item for item in result}
    assert by_key["work-summary"]["status"] == "active"
    assert (by_key["work-summary"]["completed_count"], by_key["work-summary"]["total_count"], by_key["work-summary"]["completion_rate"]) == (1, 2, 50.0)
    assert by_key["work-summary"]["deadline_at"] == datetime(2026, 10, 1, 15, 59, tzinfo=UTC)
    assert by_key["self-review"]["status"] == "not_started"
    assert by_key["self-review"]["completion_rate"] == 0
    assert by_key["result-reconsideration"]["total_count"] == 0
    assert by_key["result-reconsideration"]["completed_count"] == 0
    assert by_key["result-reconsideration"]["completion_rate"] == 0


def test_person_in_project_administrators_matches_by_display_name():
    from app.performance.projects_router import _person_in_project_administrators

    target = _pm_project(1, "项目", 1)
    assert _person_in_project_administrators(target, "张三")
    assert not _person_in_project_administrators(target, "李四")
    assert not _person_in_project_administrators(target, None)



def test_project_scope_permissions_are_limited_to_granted_project():
    target = project(project_ref="project:one")
    assert _can_manage_project(context("performance.projects.manage", refs=("project:one",)), target)
    assert not _can_manage_project(context("performance.projects.manage", refs=("project:two",)), target)
    assert _can_manage_project(context("performance.cycles.manage"), target)
    assert not _can_manage_project(context(), target)


@pytest.mark.asyncio
@pytest.mark.parametrize("with_payload", [False, True])
@pytest.mark.parametrize("audience_payload", [
    {},
    {"evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E2"]}]}]}, "configuration_completed": True},
    {"evaluator_rules": {"groups": "invalid"}, "configuration_completed": True},
])
async def test_copy_project_preserves_configuration_and_resets_history_in_one_commit(with_payload, audience_payload):
    from copy import deepcopy
    from unittest.mock import AsyncMock, Mock
    from app.performance.models import PerformanceProject

    source = project(status="STARTED")
    source.evaluated_count = 123
    source.settings.update({
        "template_id": 7,
        "data_managers": ["HRBP"],
        "scope_limited": True,
        "scope_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]}]},
        "evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]}]},
        "flow_settings": {"node_settings": {"summary": {"work_summary": {"review_enabled": True}}}, "node_times": {"summary": {"start_at": "2026-01-01T00:00:00Z", "end_at": "2026-01-02T00:00:00Z"}}},
        "extra_configuration": {"values": ["keep"]},
        "configuration_completed": True,
        "comparison_rules_snapshot": {"version": 1, "rules": []},
        "anonymous_360_snapshot": {"version": 1, "config": {"enable": True, "anonymous_object": "all"}},
    })
    before = deepcopy(source.settings)
    db = SimpleNamespace(add=Mock(side_effect=lambda row: setattr(row, "id", 2)), flush=AsyncMock(), commit=AsyncMock(), refresh=AsyncMock(), get=AsyncMock(return_value=None))
    service = PerformanceProjectService(db)
    service.audit.append_event = Mock()
    service.validate_template = AsyncMock()
    service._validate_distribution_template_options = AsyncMock()
    payload = {"name": "复制名称", "description": None, "administrators": ["E2", "E2"], "data_managers": ["PROJECT_ADMIN"], "scope_limited": False, "scope_rules": {"groups": []}} if with_payload else None
    if audience_payload:
        payload = {**(payload or {}), **deepcopy(audience_payload)}
    payload_before = deepcopy(payload)
    copied = await service.copy_project(source, payload, target_cycle_ref="cycle:target" if with_payload else None, actor_type="PORTAL_USER", actor_id=1)

    assert copied.cycle_ref == ("cycle:target" if with_payload else source.cycle_ref)
    assert copied.name == ("复制名称" if with_payload else "项目一（副本）")
    assert copied.description == (None if with_payload else source.description)
    assert copied.administrators == (["E2"] if with_payload else source.administrators)
    assert copied.settings["data_managers"] == (["PROJECT_ADMIN"] if with_payload else ["HRBP"])
    assert copied.settings["scope_limited"] is (not with_payload)
    assert copied.settings["scope_rules"] == ({"groups": []} if with_payload else before["scope_rules"])
    assert copied.project_ref != source.project_ref
    assert copied.status == "DRAFT" and copied.evaluated_count == 0
    assert copied.settings["template_id"] == 7
    assert "anonymous_360_snapshot" not in copied.settings
    assert "comparison_rules_snapshot" not in copied.settings
    assert copied.settings["evaluator_rules"] == {"groups": []}
    assert copied.settings["configuration_completed"] is False
    assert payload == payload_before
    assert copied.settings["flow_settings"]["node_times"]["summary"]["end_at"] == "2026-01-02T00:00:00Z"
    service.validate_template.assert_awaited_once_with(copied.cycle_ref, 7)
    service._validate_distribution_template_options.assert_awaited_once_with(7, copied.settings["flow_settings"])
    assert [type(call.args[0]) for call in db.add.call_args_list] == [PerformanceProject]
    db.commit.assert_awaited_once()
    event = service.audit.append_event.call_args.args[0]
    assert event.event_type == "PERFORMANCE_PROJECT_COPIED" and event.cycle_ref == copied.cycle_ref
    assert event.before_state["project_ref"] == source.project_ref
    assert event.after_state["name"] == copied.name
    copied.settings["extra_configuration"]["values"].append("copy-only")
    assert source.settings == before and source.status == "STARTED" and source.evaluated_count == 123


@pytest.mark.asyncio
@pytest.mark.parametrize("source_status", ["DRAFT", "STARTED", "ARCHIVED"])
@pytest.mark.parametrize("cross_cycle", [False, True])
async def test_copy_project_empty_audience_does_not_occupy_source_and_normal_save_checks_conflicts(cycle_adjustment_sqlite, source_status, cross_cycle):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from sqlalchemy import select

    data = cycle_adjustment_sqlite
    source = data.projects[0]
    source.status = source_status
    source.settings = {**source.settings,
                       "evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["A", "KEEP1", "REPORT"]}]}]},
                       "configuration_completed": True}
    data.session.flush()
    before = deepcopy(source.settings)
    db = SimpleNamespace(scalar=data.db.scalar, execute=data.db.execute, add=data.db.add,
                         flush=data.db.flush, get=AsyncMock(return_value=None),
                         commit=AsyncMock(side_effect=data.session.flush),
                         refresh=AsyncMock(side_effect=lambda row, **kwargs: data.session.refresh(row)))
    service = PerformanceProjectService(db)
    copied = await service.copy_project(source, target_cycle_ref="other-cycle" if cross_cycle else None,
                                        actor_type="PORTAL_USER", actor_id=1)
    data.session.expire(copied)
    data.session.refresh(copied)
    assert copied.settings["evaluator_rules"] == {"groups": []}
    assert copied.settings["configuration_completed"] is False
    assert copied.status == "DRAFT" and copied.evaluated_count == 0
    assert await service.occupied_employee_nos(source.cycle_ref, ["A", "KEEP1", "REPORT"], project_id=source.id) == set()
    assert await service.occupied_employee_nos(copied.cycle_ref, ["A", "KEEP1", "REPORT"], project_id=source.id) == set()
    for model in (data.pm.PerformanceProjectMemberSnapshot, data.pm.PerformanceProjectNodeSnapshot, data.pm.PerformanceNodeTask):
        assert data.session.scalar(select(model).where(model.project_id == copied.id)) is None
    assert not data.orm_mutations
    assert source.settings == before
    db.commit.assert_awaited_once()

    if not cross_cycle:
        rules = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["NEW"]}]}]}
        await service.update_project(copied, {"evaluator_rules": rules}, actor_type="PORTAL_USER", actor_id=1)
        data.session.expire(copied)
        data.session.refresh(copied)
        assert copied.settings["evaluator_rules"] == rules
        assert copied.settings["configuration_completed"] is False
        assert await service.occupied_employee_nos(source.cycle_ref, ["NEW"], project_id=source.id) == {"NEW"}
        with pytest.raises(ProjectValidationError, match="排除重复人员"):
            await service.update_project(copied, {"evaluator_rules": before["evaluator_rules"]}, actor_type="PORTAL_USER", actor_id=1)
        assert copied.settings["evaluator_rules"] == rules and source.settings == before
        assert db.commit.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("changes", [
    {"name": "   "},
    {"data_managers": []},
    {"data_managers": ["UNKNOWN"]},
    {"scope_limited": True, "scope_rules": {"groups": []}},
    {"scope_rules": {"groups": [{"conditions": [{"field": "job_family", "operator": "include", "values": ["研发"]}]}]}},
])
async def test_copy_project_reuses_create_field_and_scope_validation(changes):
    from unittest.mock import AsyncMock, Mock

    db = SimpleNamespace(add=Mock(), commit=AsyncMock())
    with pytest.raises(ProjectValidationError):
        await PerformanceProjectService(db).copy_project(project(), changes, actor_type="PORTAL_USER", actor_id=1)
    db.add.assert_not_called()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_copy_project_rejects_target_template_and_disabled_manual_opening():
    from unittest.mock import AsyncMock, Mock

    source = project()
    source.settings["template_id"] = 7
    db = SimpleNamespace(add=Mock(), commit=AsyncMock(), scalar=AsyncMock(return_value=SimpleNamespace(template_ids=[8], template_id=8)))
    with pytest.raises(ProjectValidationError, match="当前绩效周期"):
        await PerformanceProjectService(db).copy_project(source, target_cycle_ref="cycle:target", actor_type="PORTAL_USER", actor_id=1)
    source.settings = {"flow_settings": {"node_settings": {"view": {"result_view": {"manual_enabled": True, "manual_role_codes": ["PROJECT_ADMIN"]}}}}}
    db.get = AsyncMock(return_value=SimpleNamespace(manual_result_opening_enabled=False))
    with pytest.raises(ProjectValidationError, match="不允许手动开通"):
        await PerformanceProjectService(db).copy_project(source, actor_type="PORTAL_USER", actor_id=1)
    db.add.assert_not_called()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_copy_project_http_optional_payload_permissions_and_rollback(monkeypatch):
    from fastapi import FastAPI, HTTPException
    from httpx import ASGITransport, AsyncClient
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes

    source = project()
    copied = project(project_ref="project:copy")
    copied.id = 2
    db = SimpleNamespace(rollback=AsyncMock())
    active_context = context("performance.cycles.manage")
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_session] = lambda: db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: active_context
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=source))
    get_cycle = AsyncMock(return_value=SimpleNamespace(cycle_ref="cycle:target"))
    monkeypatch.setattr(routes, "_get_cycle", get_cycle)
    copy = AsyncMock(return_value=copied)
    monkeypatch.setattr(PerformanceProjectService, "copy_project", copy)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        url = "/performance/projects/1/copy"
        result = await client.post(url)
        assert result.status_code == 201 and result.json()["project_ref"] == "project:copy"
        assert copy.await_args.args == (source, {})
        assert copy.await_args.kwargs["target_cycle_ref"] == source.cycle_ref
        payload = {"target_cycle_id": 12, "name": "新名称", "description": None, "administrators": ["E2"], "data_managers": ["HRBP"], "scope_limited": False, "scope_rules": {"groups": []}}
        assert (await client.post(url, json=payload)).status_code == 201
        get_cycle.assert_awaited_once_with(db, 12)
        assert copy.await_args.kwargs["target_cycle_ref"] == "cycle:target"
        assert copy.await_args.args[1] == {key: value for key, value in payload.items() if key != "target_cycle_id"}
        for invalid in [{"target_cycle_id": 0}, {"target_cycle_id": "cycle:ref"}, {"settings": {}}, {"status": "STARTED"}, {"data_managers": []}]:
            assert (await client.post(url, json=invalid)).status_code == 422
        assert copy.await_count == 2
        for denied in [context(), context("performance.projects.manage", refs=(source.project_ref,)), context("performance.projects.manage", refs=("project:other",))]:
            active_context = denied
            assert (await client.post(url, json=payload)).status_code == 403
        assert copy.await_count == 2
        active_context = context("performance.cycles.manage")
        get_cycle.side_effect = HTTPException(status_code=404, detail="绩效周期不存在")
        assert (await client.post(url, json=payload)).status_code == 404
        assert copy.await_count == 2
        copy.side_effect = ProjectValidationError("开启限定考核范围后至少需要配置一条条件")
        result = await client.post(url)
        assert result.status_code == 422
        db.rollback.assert_awaited_once()


def _distribution_rule(assessment_item_id="grade", grade_codes=None):
    return {
        "assessment_item_id": assessment_item_id,
        "min_people_operator": "GTE",
        "min_people_count": 8,
        "conditions": [{"control_mode": "HARD", "grade_codes": grade_codes or ["A"], "operator": "GTE", "value": 20, "unit": "PERCENT"}],
        "rounding_method": "ROUND",
    }


def test_project_distribution_accepts_all_comparison_operators():
    for operator in ("EQ", "LT", "LTE", "GT", "GTE"):
        rule = _distribution_rule()
        rule["conditions"][0]["operator"] = operator
        flow = {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": {"mode": "UNIFIED", "rules": [rule], "scope_configured": False}, "phases": []}}}}
        assert PerformanceProjectService._validate_flow_settings(flow)["node_settings"]["calibration-1"]["calibration"]["distribution"]["rules"][0]["conditions"][0]["operator"] == operator


def test_project_distribution_applicable_people_accepts_all_operators_and_rejects_invalid():
    for operator in ("EQ", "LT", "LTE", "GT", "GTE"):
        rule = _distribution_rule()
        rule["min_people_operator"] = operator
        flow = {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": {"mode": "UNIFIED", "rules": [rule], "scope_configured": False}, "phases": []}}}}
        assert PerformanceProjectService._validate_flow_settings(flow)["node_settings"]["calibration-1"]["calibration"]["distribution"]["rules"][0]["min_people_operator"] == operator
    invalid = _distribution_rule()
    invalid["min_people_operator"] = "LIKE"
    with pytest.raises(ProjectValidationError, match="分布规则适用人数比较符不合法"):
        PerformanceProjectService._validate_flow_settings({"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": {"mode": "UNIFIED", "rules": [invalid], "scope_configured": False}, "phases": []}}}})


def test_project_distribution_accepts_no_rounding_method():
    rule = _distribution_rule()
    rule["rounding_method"] = "NONE"
    flow = {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": {"mode": "UNIFIED", "rules": [rule], "scope_configured": False}, "phases": []}}}}
    assert PerformanceProjectService._validate_flow_settings(flow)["node_settings"]["calibration-1"]["calibration"]["distribution"]["rules"][0]["rounding_method"] == "NONE"


def test_project_distribution_rules_round_trip_and_reject_duplicate_assessment_item():
    distribution = {"mode": "UNIFIED", "rules": [_distribution_rule()], "scope_configured": False}
    flow = {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": distribution, "phases": []}}}}
    assert PerformanceProjectService._validate_flow_settings(flow)["node_settings"]["calibration-1"]["calibration"]["distribution"] == distribution
    legacy_rule = {key: value for key, value in _distribution_rule().items() if key != "min_people_operator"}
    legacy = {"mode": "UNIFIED", "rules": [legacy_rule], "scope_configured": False}
    normalized = PerformanceProjectService._validate_flow_settings({"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": legacy, "phases": []}}}})["node_settings"]["calibration-1"]["calibration"]["distribution"]["rules"][0]
    assert normalized["min_people_operator"] == "GTE"
    assert normalized["min_people_count"] == 8
    duplicate = {**distribution, "rules": [_distribution_rule(), _distribution_rule()]}
    with pytest.raises(ProjectValidationError, match="同一评估项只能配置一套分布规则"):
        PerformanceProjectService._validate_flow_settings({"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": duplicate, "phases": []}}}})


def test_calibration_rule_distribution_accepts_multiple_execution_scopes_and_rejects_incomplete_scope():
    rule = _distribution_rule()
    rule["execution_scope"] = {
        "calibration_scope": True,
        "department": True,
        "other_dimension": True,
        "rules": [
            {"type": "DEPARTMENT", "values": ["研发部"]},
            {"type": "DEPARTMENT_LEVEL", "values": ["department_2"]},
            {"type": "POSITION_LEVEL", "values": ["P6"]},
        ],
    }
    calibration_rule = {
        "subject_type": "PERSON",
        "operator": "INCLUDE",
        "scope": "PROJECT_ALL",
        "allow_authorize": False,
        "distribution_rules": [rule],
    }
    flow = {"node_settings": {"calibration-1": {"calibration": {"phases": [{"rules": [calibration_rule]}]}}}}
    normalized = PerformanceProjectService._validate_flow_settings(flow)
    saved = normalized["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    assert saved["distribution_rules"][0]["execution_scope"] == rule["execution_scope"]

    incomplete = {**rule, "execution_scope": {**rule["execution_scope"], "department": True, "rules": [{"type": "POSITION_LEVEL", "values": ["P6"]}]}}
    with pytest.raises(ProjectValidationError, match="指定部门"):
        PerformanceProjectService._validate_flow_settings({"node_settings": {"calibration-1": {"calibration": {"phases": [{"rules": [{**calibration_rule, "distribution_rules": [incomplete]}]}]}}}})


@pytest.mark.parametrize("distribution,error", [
    ({"mode": "UNIFIED", "rules": [], "scope_configured": False}, "请至少添加一条"),
    ({"mode": "BY_CALIBRATION_SCOPE", "rules": [], "scope_configured": False}, "请完善绩效结果强制 / 建议分布"),
])
def test_project_distribution_incomplete_configuration_blocks_start(distribution, error):
    flow = {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": distribution}}}}
    with pytest.raises(ProjectValidationError, match=error):
        PerformanceProjectService._validate_distribution_start_readiness(flow, [{"node_id": "calibration-1", "node_type": "calibration"}])


def test_project_distribution_disabled_keeps_configuration_without_blocking_start():
    flow = {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": False, "distribution": {"mode": "BY_CALIBRATION_SCOPE", "rules": [_distribution_rule()], "scope_configured": False}}}}}
    PerformanceProjectService._validate_distribution_start_readiness(flow, [{"node_id": "calibration-1", "node_type": "calibration"}])


@pytest.mark.asyncio
async def test_project_distribution_template_options_reject_unknown_assessment_and_grade():
    from app.performance.models import PerformanceTemplateWorkflow
    workflow = SimpleNamespace(nodes=[{"node_id": "final", "include_final_result": True, "content_bindings": {"fill": ["rating"]}}], content_library=[{
        "content_id": "rating", "type": "rating", "name": "评级", "items": [{"id": "grade", "label": "等级"}], "options": [{"id": "level-1", "code": "A", "label": "优秀"}],
    }])
    class Db:
        async def get(self, model, _key): return workflow if model is PerformanceTemplateWorkflow else None
    service = PerformanceProjectService(Db())
    def flow(rule): return {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "distribution": {"mode": "UNIFIED", "scope_configured": False, "rules": [rule]}}}}}
    with pytest.raises(ProjectValidationError, match="评估项不属于当前模板"):
        await service._validate_distribution_template_options(11, flow(_distribution_rule("missing")))
    with pytest.raises(ProjectValidationError, match="等级不属于所选评估项"):
        await service._validate_distribution_template_options(11, flow(_distribution_rule("grade", ["B"])))
    await service._validate_distribution_template_options(11, flow(_distribution_rule("grade", ["A"])))
    await service._validate_distribution_template_options(11, flow(_distribution_rule("grade", ["level-1"])))
    nested = {"node_settings": {"calibration-1": {"calibration": {"force_distribution_enabled": True, "phases": [{"rules": [{"subject_type": "PERSON", "operator": "INCLUDE", "scope": "PROJECT_ALL", "allow_authorize": False, "distribution_rules": [_distribution_rule("missing")]}]}]}}}}
    with pytest.raises(ProjectValidationError, match="评估项不属于当前模板"):
        await service._validate_distribution_template_options(11, nested)


def test_project_flow_settings_validate_supported_editable_variants():
    settings = {
        "node_settings": {
            "invite-1": {
                "invite": {
                    "default_invite": "DIRECT_SUBORDINATES",
                    "minimum_invited_count": 5,
                    "exclude_default_invite_from_limit": True,
                    "recommended_invite": ["HRBP"],
                    "allow_voluntary_evaluation": False,
                    "allow_voluntary_okr_access": False,
                }
            },
            "calibration-1": {
                "calibration": {
                    "force_distribution_enabled": True,
                    "phases": [{"rules": [{"subject_type": "PERSON", "operator": "INCLUDE", "scope": "PROJECT_ALL", "allow_authorize": False}]}],
                }
            },
            "result-view-1": {"result_view": {"automatic_enabled": False, "manual_enabled": True, "automatic_rule": "PREVIOUS_AND_START"}},
            "reconsideration-1": {"result_reconsideration": {"handler_employee_nos": ["HRBP"]}},
        }
    }
    normalized = PerformanceProjectService._validate_flow_settings(settings)
    assert normalized["node_settings"] == settings["node_settings"]
    assert normalized["node_times"] == {}


def test_project_result_view_modes_round_trip_and_reject_invalid_rule():
    for automatic, manual in [(True, False), (False, True), (True, True), (False, False)]:
        result_view = {"automatic_enabled": automatic, "manual_enabled": manual, "automatic_rule": "PREVIOUS_IMMEDIATE"}
        flow = {"node_settings": {"view-1": {"result_view": result_view}}}
        assert PerformanceProjectService._validate_flow_settings(flow)["node_settings"]["view-1"]["result_view"] == result_view
    with pytest.raises(ProjectValidationError, match="结果开通方式不合法"):
        PerformanceProjectService._validate_flow_settings({"node_settings": {"view-1": {"result_view": {"automatic_enabled": True, "manual_enabled": False, "automatic_rule": "UNKNOWN"}}}})


@pytest.mark.asyncio
async def test_new_project_manual_opening_follows_global_setting_but_existing_selection_is_preserved(monkeypatch):
    async def disabled(_cls, _db):
        return False

    monkeypatch.setattr(PerformanceProjectService, "_manual_opening_allowed_for_new_project", classmethod(disabled))
    service = PerformanceProjectService(object())
    flow = {"node_settings": {"view-1": {"result_view": {"automatic_enabled": False, "manual_enabled": True}}}}
    with pytest.raises(ProjectValidationError, match="组织内暂不允许手动开通绩效结果"):
        await service._validate_manual_opening_policy(flow)
    await service._validate_manual_opening_policy(flow, {"flow_settings": flow})


def test_project_invite_counts_round_trip_and_legacy_compatibility():
    invite = {
        "default_invite": "DIRECT_SUBORDINATES", "minimum_invited_count": 5,
        "maximum_invited_count": 8, "maximum_invite_mode": "SUGGESTED",
        "second_prompt_enabled": True, "second_prompt_count": 10, "second_prompt_mode": "SUGGESTED",
        "exclude_default_invite_from_limit": True, "recommended_invite": [], "allow_voluntary_evaluation": False,
        "allow_voluntary_okr_access": False,
    }
    flow = {"node_settings": {"invite-1": {"invite": invite}}}
    normalized = PerformanceProjectService._validate_flow_settings(flow)
    assert normalized["node_settings"]["invite-1"]["invite"] == invite
    assert PerformanceProjectService._validate_flow_settings(normalized) == normalized
    _, _, _, settings = PerformanceProjectService._validate_payload({"name": "360项目", "flow_settings": flow})
    target = project()
    target.settings = settings
    assert PerformanceProjectService.serialize(target)["flow_settings"]["node_settings"]["invite-1"]["invite"] == invite

    limited = {**invite, "maximum_invite_mode": "LIMIT", "second_prompt_mode": "LIMIT"}
    flow["node_settings"]["invite-1"]["invite"] = limited
    assert PerformanceProjectService._validate_flow_settings(flow)["node_settings"]["invite-1"]["invite"] == limited

    legacy = {key: value for key, value in invite.items() if key not in {
        "maximum_invited_count", "maximum_invite_mode", "second_prompt_enabled", "second_prompt_count", "second_prompt_mode",
    }}
    old_flow = {"node_settings": {"invite-1": {"invite": legacy}}}
    assert PerformanceProjectService._validate_flow_settings(old_flow)["node_settings"]["invite-1"]["invite"] == legacy


@pytest.mark.parametrize(("updates", "error"), [
    ({"maximum_invited_count": 5}, "需大于最少邀请人数"),
    ({"maximum_invited_count": 4}, "需大于最少邀请人数"),
    ({"maximum_invited_count": True}, "需大于最少邀请人数"),
    ({"maximum_invited_count": 8, "second_prompt_enabled": True}, "需大于最多邀请人数"),
    ({"maximum_invited_count": 8, "second_prompt_enabled": True, "second_prompt_count": 8}, "需大于最多邀请人数"),
    ({"maximum_invited_count": 8, "second_prompt_enabled": True, "second_prompt_count": 101}, "需大于最多邀请人数"),
    ({"maximum_invited_count": 8, "second_prompt_enabled": False, "second_prompt_count": 9}, "二次触发提示人数不合法"),
    ({"maximum_invited_count": 8, "maximum_invite_mode": "UNKNOWN"}, "最多邀请人数提示方式不合法"),
    ({"second_prompt_mode": "UNKNOWN"}, "二次触发提示方式不合法"),
    ({"second_prompt_enabled": "true"}, "二次触发提示设置不合法"),
])
def test_project_invite_count_validation(updates, error):
    flow = {"node_settings": {"invite-1": {"invite": {"minimum_invited_count": 5, **updates}}}}
    with pytest.raises(ProjectValidationError, match=error):
        PerformanceProjectService._validate_flow_settings(flow)


def _calibration_rule_settings(rule):
    return {"node_settings": {"calibration-1": {"calibration": {"phases": [{"rules": [rule]}]}}}}


def test_project_calibration_rule_groups_round_trip_without_mutating_input():
    rule = {
        "subject_type": "PERSON", "operator": "EXCLUDE", "scope": "RULE", "allow_authorize": True,
        "subject_source": "RULE", "description": "  按指定人员校准  ",
        "subject_groups": [
            {"conditions": [
                {"field": "employee", "operator": "INCLUDE", "values": [" E001 ", "E002"]},
                {"field": "employee", "operator": "EXCLUDE", "values": ["E003"]},
            ]},
            {"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["E004"]}]},
        ],
        "scope_groups": [
            {"conditions": [
                {"field": "department", "operator": "INCLUDE", "values": [" 新疆事业部 "]},
                {"field": "employee", "operator": "EXCLUDE", "values": ["E003"]},
                {"field": "hire_date", "operator": "not_before", "values": ["2026-01-01"]},
            ]},
            {"conditions": [{"field": "calibrator_relation", "operator": "INCLUDE", "values": ["INDIRECT_SUBORDINATES"]}]},
        ],
    }
    payload = _calibration_rule_settings(rule)
    normalized = PerformanceProjectService._validate_flow_settings(payload)
    saved = normalized["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    assert saved == {**rule, "description": "按指定人员校准", "subject_groups": [
        {"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["E001", "E002"]},
                        {"field": "employee", "operator": "EXCLUDE", "values": ["E003"]}]},
        rule["subject_groups"][1],
    ], "scope_groups": [
        {"conditions": [{"field": "department", "operator": "INCLUDE", "values": ["新疆事业部"]},
                        {"field": "employee", "operator": "EXCLUDE", "values": ["E003"]},
                        {"field": "hire_date", "operator": "not_before", "values": ["2026-01-01"]}]},
        rule["scope_groups"][1],
    ]}
    assert rule["subject_groups"][0]["conditions"][0]["values"][0] == " E001 "
    assert PerformanceProjectService._validate_flow_settings(normalized) == normalized
    _, _, _, settings = PerformanceProjectService._validate_payload({"name": "校准项目", "flow_settings": payload})
    assert settings["flow_settings"] == normalized
    target = project()
    target.settings = settings
    from app.performance.calibration_service import canonical_flow
    assert PerformanceProjectService.serialize(target)["flow_settings"] == canonical_flow(normalized, target.id)


def test_project_calibration_legacy_rule_keeps_four_fields():
    rule = {"subject_type": "PERSON", "operator": "INCLUDE", "scope": "PROJECT_ALL", "allow_authorize": False}
    normalized = PerformanceProjectService._validate_flow_settings(_calibration_rule_settings(rule))
    assert normalized["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"] == [rule]


@pytest.mark.parametrize("changes", [
    {"scope": "RULE"},
    {"scope": "RULE", "scope_groups": []},
    {"scope_groups": []},
    {"subject_groups": []},
    {"subject_groups": [{"conditions": []}]},
    {"scope": "RULE", "scope_groups": [{"conditions": []}]},
    {"subject_groups": [{"conditions": [{"field": "department", "operator": "INCLUDE", "values": ["研发"]}]}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E001"]}]}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": []}]}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": [" "]}]}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": "E001"}]}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": [123]}]}]},
    {"subject_groups": [{"conditions": "bad"}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["E001", ""]}]}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["x" * 129]}]}]},
    {"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["E001"], "extra": 1}]}]},
    {"scope": "RULE", "scope_groups": [{"conditions": [{"field": "hire_date", "operator": "INCLUDE", "values": ["2026-01-01"]}]}]},
    {"scope": "RULE", "scope_groups": [{"conditions": [{"field": "hire_date", "operator": "before", "values": ["bad-date"]}]}]},
    {"scope": "RULE", "scope_groups": [{"conditions": [{"field": "department", "operator": "before", "values": ["新疆"]}]}]},
    {"scope_groups": [{"conditions": [{"field": "unknown", "operator": "INCLUDE", "values": ["E001"]}]}]},
    {"scope": "RULE", "scope_groups": [{"conditions": [{"field": "calibrator_relation", "operator": "INCLUDE", "values": [""]}]}]},
    {"scope": "RULE", "scope_groups": [{"conditions": [{"field": "calibrator_relation", "operator": "INCLUDE", "values": ["HRBP"]}]}]},
    {"subject_source": "IMPORT"},
    {"subject_source": ""},
    {"description": "x" * 501},
    {"description": 123},
    {"unknown": "lost"},
])
def test_project_calibration_rejects_invalid_rule_fields(changes):
    rule = {"subject_type": "PERSON", "operator": "INCLUDE", "scope": "PROJECT_ALL", "allow_authorize": False, **changes}
    with pytest.raises(ProjectValidationError):
        PerformanceProjectService._validate_flow_settings(_calibration_rule_settings(rule))


@pytest.mark.parametrize("rule", [{}, None, {"subject_type": "PERSON", "scope": None}])
def test_project_calibration_rejects_empty_or_malformed_rule(rule):
    with pytest.raises(ProjectValidationError):
        PerformanceProjectService._validate_flow_settings(_calibration_rule_settings(rule))


def test_project_calibration_optional_project_all_fields():
    rule = {"subject_source": "RULE", "subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["E001"]}]}], "description": "备注"}
    normalized = PerformanceProjectService._validate_flow_settings(_calibration_rule_settings(rule))
    saved = normalized["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    assert saved == {"subject_type": "PERSON", "operator": "INCLUDE", "scope": "PROJECT_ALL", "allow_authorize": False, **rule}


def test_project_node_time_parser_interprets_naive_value_as_shanghai_wall_time():
    from datetime import UTC, datetime

    assert _parse_time("2026-11-04T16:40") == datetime(2026, 11, 4, 8, 40, tzinfo=UTC)
    assert _parse_time("2026-11-04T16:40:00+08:00") == datetime(2026, 11, 4, 8, 40, tzinfo=UTC)
    assert _parse_time("2026-11-04T08:40:00Z") == datetime(2026, 11, 4, 8, 40, tzinfo=UTC)


def test_project_flow_settings_normalizes_node_time_without_changing_wall_time():
    normalized = PerformanceProjectService._validate_flow_settings({
        "node_settings": {},
        "node_times": {
            "evaluation-1": {
                "start_at": "2026-11-04T16:40",
                "end_at": "2026-11-06T23:59",
            },
        },
    })

    assert normalized["node_times"]["evaluation-1"] == {
        "start_at": "2026-11-04T16:40",
        "end_at": "2026-11-06T23:59",
    }


def test_project_flow_settings_accepts_template_node_limit():
    node_settings = {str(index): {} for index in range(100)}
    node_times = {
        str(index): {"start_at": "2026-09-18T09:00", "end_at": "2026-09-18T18:00"}
        for index in range(100)
    }

    normalized = PerformanceProjectService._validate_flow_settings({
        "node_settings": node_settings,
        "node_times": node_times,
    })

    assert normalized["node_settings"] == node_settings
    assert normalized["node_times"] == node_times


@pytest.mark.parametrize(("field", "message"), [
    ("node_settings", "流程环节配置不能超过 100 个"),
    ("node_times", "节点时间设置不能超过 100 个"),
])
def test_project_flow_settings_rejects_more_than_template_node_limit(field, message):
    settings = {"node_settings": {}}
    settings[field] = {str(index): {} for index in range(101)}

    with pytest.raises(ProjectValidationError, match=message):
        PerformanceProjectService._validate_flow_settings(settings)


def test_self_summary_schema_preserves_content_sections_and_item_rules():
    from app.performance.self_summary_service import build_self_summary_schema, resolve_self_summary_content, sanitize_self_summary_answers, self_summary_field_requires_value, self_summary_value_empty

    resolved = resolve_self_summary_content(
        {"content_bindings": {"fill": ["summary"], "reference": ["reference"]}},
        [
            {"content_id": "summary", "type": "work_summary", "name": "工作总结", "items": [{"id": "work", "label": "填写题名称"}]},
            {"content_id": "reference", "type": "custom", "name": "参考内容", "items": [{"id": "ref", "label": "参考"}]},
        ],
    )
    assert [content["content_slot"] for content in resolved["content"]] == ["fill", "reference"]
    assert [section["name"] for section in build_self_summary_schema(resolved)] == ["工作总结"]

    schema = build_self_summary_schema({
        "content": [
            {
                "content_id": "summary",
                "type": "work_summary",
                "name": "工作总结",
                "description": "描述",
                "items": [
                    {"id": "work", "label": "填写题名称", "hint": "提示", "settings": {"mode": "fill", "required": True}},
                    {"id": "hidden", "label": "隐藏题", "settings": {"mode": "hidden", "required": True}},
                ],
            },
            {
                "content_id": "value",
                "type": "custom",
                "questionType": "tag",
                "name": "标签型填写题",
                "description": "标签说明",
                "items": [{
                    "id": "contribution",
                    "label": "价值贡献",
                    "settings": {"mode": "fill", "required": True},
                    "options": [
                        {"id": "good", "label": "做得好的", "placeholder": "填写亮点", "required": True},
                        {"id": "improve", "label": "待改进的", "placeholder": "填写改进项"},
                    ],
                }],
            },
        ]
    })

    assert [section["name"] for section in schema] == ["工作总结", "标签型填写题"]
    assert schema[0]["fields"] == [{
        "id": "work", "type": "rich_text", "label": "填写题名称", "required": True,
        "placeholder": "提示", "options": [],
    }]
    assert [option["label"] for option in schema[1]["fields"][0]["options"]] == ["做得好的", "待改进的"]
    assert self_summary_value_empty(schema[0]["fields"][0], "<p><br></p>")
    assert self_summary_value_empty(schema[1]["fields"][0], {"tags": ["good"], "note": "<p>​</p>"})
    assert self_summary_field_requires_value(schema[1]["fields"][0], {"tags": ["good"], "notes": {}})
    assert self_summary_value_empty(schema[1]["fields"][0], {"tags": ["good"], "notes": {}})
    assert not self_summary_value_empty(schema[1]["fields"][0], {"tags": ["good"], "note": "完成重点项目"})
    assert not self_summary_value_empty(schema[1]["fields"][0], {"tags": ["good"], "notes": {"good": "完成重点项目"}})
    sanitized = sanitize_self_summary_answers(schema, {
        "work": '<script>alert(1)</script><b onclick="bad()">安全内容</b><a href="javascript:bad()">链接</a>',
        "contribution": {"tags": ["good"], "note": '<img src=x onerror="bad()"><p>说明</p>'},
    })
    assert sanitized["work"] == "<b>安全内容</b><a>链接</a>"
    assert sanitized["contribution"]["note"] == "<p>说明</p>"
    sanitized = sanitize_self_summary_answers(schema, {
        "contribution": {"tags": ["good", "improve"], "notes": {"good": "<p>亮点</p>", "improve": '<script>x</script><p>改进</p>'}},
    })
    assert sanitized["contribution"]["notes"] == {"good": "<p>亮点</p>", "improve": "<p>改进</p>"}


def test_readonly_schema_omits_item_description_for_text_tag_and_rating():
    from app.performance.self_summary_service import build_self_summary_schema

    schema = build_self_summary_schema({"content": [
        {"content_id": "text", "type": "work_summary", "name": "文本", "items": [
            {"id": "text-item", "label": "文本", "hint": "不可返回的题目描述", "settings": {"mode": "view"}},
        ]},
        {"content_id": "tag", "type": "custom", "questionType": "tag", "name": "标签", "items": [
            {"id": "tag-item", "label": "标签", "hint": "标签说明", "settings": {"mode": "view"}, "options": [{"id": "a", "label": "A"}]},
        ]},
        {"content_id": "rating", "type": "rating", "name": "评级", "items": [
            {"id": "rating-item", "label": "评级", "hint": "评级说明", "settings": {"mode": "view"}},
        ], "options": [{"id": "a", "code": "A", "label": "优秀", "color": "#3370ff"}]},
    ]})

    fields = [field for section in schema for field in section["fields"]]
    assert [field["type"] for field in fields] == ["rich_text", "tag_with_followup", "rating"]
    assert all(field["readonly"] is True and field["required"] is False for field in fields)
    assert all("description" not in field for field in fields)


@pytest.mark.parametrize("legacy_question_type", [None, "text", "tag"])
def test_self_summary_schema_maps_each_custom_item_independently(legacy_question_type):
    from copy import deepcopy
    from app.performance.self_summary_service import build_self_summary_schema
    content = {
        "type": "custom",
        "defaultAll": True,
        "options": [{"id": "legacy-option", "label": "旧选项"}],
        "items": [
            {"id": "text", "questionType": "text", "settings": {"hideName": True}},
            {"id": "tag", "questionType": "tag", "defaultAll": False,
             "options": [{"id": "item-option", "label": "题目选项"}]},
            {"id": "tag-fallback", "questionType": "tag"},
            {"id": "legacy"},
        ],
        "future_content": {"enabled": True},
    }
    if legacy_question_type is not None:
        content["questionType"] = legacy_question_type
    template = {"content": [content]}
    original = deepcopy(template)

    fields = build_self_summary_schema(template)[0]["fields"]

    assert [field["type"] for field in fields] == [
        "rich_text", "tag_with_followup", "tag_with_followup",
        "tag_with_followup" if legacy_question_type == "tag" else "rich_text",
    ]
    assert fields[0]["options"] == []
    assert fields[0]["hide_name"] is True
    assert fields[1]["hide_name"] is False
    assert fields[1]["hide_description"] is False
    assert fields[1]["default_all"] is False
    assert fields[2]["default_all"] is True
    assert fields[2]["hide_name"] is False
    assert fields[2]["description"] == ""
    assert "default_all" not in fields[0]
    assert [option["id"] for option in fields[2]["options"]] == ["legacy-option"]
    assert fields[3]["options"] == (fields[2]["options"] if legacy_question_type == "tag" else [])
    assert all("hideName" not in field and "defaultAll" not in field for field in fields)
    assert template == original


@pytest.mark.parametrize("hide_name,hide_description", [(False, False), (True, False), (False, True), (True, True)])
def test_self_summary_tag_display_flags_preserve_description_options_and_source(hide_name, hide_description):
    from copy import deepcopy
    from app.performance.self_summary_service import build_self_summary_schema

    template = {"content": [{"type": "custom", "questionType": "tag", "items": [
        {"id": "tag", "label": "标签题", "hint": "标签题描述", "settings": {"hideName": hide_name, "hideDescription": hide_description},
         "options": [{"id": "a", "label": "选项A", "placeholder": "补充提示"}]},
        {"id": "text", "questionType": "text", "hint": "文本提示"},
        {"id": "hidden", "settings": {"mode": "hidden"}},
    ]}]}
    original = deepcopy(template)
    fields = build_self_summary_schema(template)[0]["fields"]
    assert [field["id"] for field in fields] == ["tag", "text"]
    assert fields[0]["hide_name"] is hide_name
    assert fields[0]["hide_description"] is hide_description
    assert fields[0]["label"] == ("" if hide_name else "标签题")
    assert fields[0]["description"] == ("" if hide_description else "标签题描述")
    assert fields[0]["placeholder"] == ("" if hide_description else "请输入补充说明")
    assert fields[0]["options"][0]["placeholder"] == "补充提示"
    assert "hide_description" not in fields[1]
    assert template == original


def test_readonly_schema_crops_tag_description_and_preserves_existing_field_types():
    from copy import deepcopy
    from app.performance.self_summary_service import build_self_summary_schema

    template = {"content": [
        {"content_id": "summary", "type": "work_summary", "items": [
            {"id": "summary-text", "hint": "只读文本提示", "settings": {"mode": "view", "required": True}},
        ]},
        {"content_id": "custom", "type": "custom", "items": [
            {"id": "tag", "questionType": "tag", "hint": "不应返回的标签题描述", "settings": {"mode": "view", "required": True},
             "options": [{"id": "a", "label": "标签A", "placeholder": "选项补充提示"}]},
            {"id": "text", "questionType": "text", "hint": "只读自定义文本提示", "settings": {"mode": "view"}},
        ]},
        {"content_id": "rating", "type": "rating", "items": [
            {"id": "rating-item", "hint": "只读评级提示", "settings": {"mode": "view", "required": True}},
        ], "options": [{"id": "excellent", "label": "优秀"}]},
    ]}
    before = deepcopy(template)

    fields = {field["id"]: field for section in build_self_summary_schema(template) for field in section["fields"]}

    assert {key: field["type"] for key, field in fields.items()} == {
        "summary-text": "rich_text", "tag": "tag_with_followup", "text": "rich_text", "rating-item": "rating",
    }
    assert all(field["readonly"] is True and field["required"] is False for field in fields.values())
    assert "description" not in fields["tag"]
    assert "不应返回的标签题描述" not in str(fields)
    assert fields["tag"]["options"][0]["placeholder"] == "选项补充提示"
    assert fields["summary-text"]["placeholder"] == ""
    assert fields["text"]["placeholder"] == ""
    assert fields["rating-item"]["placeholder"] == ""
    assert template == before


def test_tag_schema_keeps_description_separate_from_empty_option_prompt():
    from copy import deepcopy
    from app.performance.self_summary_service import build_self_summary_schema

    template = {"content": [{"content_id": "tags", "type": "custom", "questionType": "tag", "items": [
        {"id": "tag", "label": "标签题", "hint": "可见题目描述", "options": [
            {"id": "missing", "label": "缺少提示"},
            {"id": "empty", "label": "显式空提示", "placeholder": ""},
            {"id": "prompt", "label": "独立提示", "placeholder": "专属标签提示"},
        ]},
    ]}]}
    before = deepcopy(template)
    field = build_self_summary_schema(template)[0]["fields"][0]
    assert field["description"] == "可见题目描述"
    assert field["placeholder"] == "请输入补充说明"
    assert [option["placeholder"] for option in field["options"]] == ["", "", "专属标签提示"]
    assert template == before


def test_self_summary_schema_defaults_display_and_tag_selection_flags():
    from app.performance.self_summary_service import build_self_summary_schema

    fields = build_self_summary_schema({"content": [{
        "type": "custom", "items": [{"id": "text"}, {"id": "tag", "questionType": "tag"}],
    }]})[0]["fields"]

    assert all(
        field.get("hide_name", False) is False and field.get("default_all", False) is False
        for field in fields
    )


def test_self_summary_content_completes_partial_inline_bindings_without_losing_unknown_fields():
    from copy import deepcopy
    from app.performance.self_summary_service import build_self_summary_schema, resolve_self_summary_content

    inline = {
        "id": "shared", "type": "custom", "name": "环节内填写内容",
        "items": [{"id": "inline", "future_item": {"value": 1}}],
        "future_content": {"value": 2},
    }
    template = {
        "content": [inline, {"id": "inline-only", "type": "reference", "content_slot": "reference"}],
        "content_bindings": {"reference": ["shared"], "fill": ["shared", "missing", "missing", "absent"]},
        "future_node": {"value": 3},
    }
    library = [
        {"content_id": "shared", "type": "custom", "name": "内容库版本", "items": [{"id": "library"}]},
        {"content_id": "missing", "type": "custom", "items": [{"id": "added"}], "future_library": {"value": 4}},
    ]
    original_template, original_library = deepcopy(template), deepcopy(library)

    resolved = resolve_self_summary_content(template, library)

    assert resolved["content"] == [
        inline, template["content"][1],
        {**library[1], "content_slot": "fill"},
    ]
    assert resolved["future_node"] == template["future_node"]
    assert resolved["content_bindings"] == template["content_bindings"]
    assert [section["fields"][0]["id"] for section in build_self_summary_schema(resolved)] == ["inline", "added"]
    assert resolve_self_summary_content(resolved, library) == resolved
    resolved["content"][0]["future_content"]["value"] = 99
    resolved["content"][2]["future_library"]["value"] = 99
    assert template == original_template
    assert library == original_library


@pytest.mark.asyncio
async def test_self_summary_template_expands_rating_rule_options():
    from app.performance.self_summary_service import hydrate_self_summary_template

    class Result:
        def all(self):
            question = SimpleNamespace(id=101, description="评级说明", display_mode="下拉样式")
            rule = SimpleNamespace(config={"levels": [
                {"id": "one", "name": "1星", "color": "#f54a45"},
                {"id": "five", "name": "5星", "color": "#3370ff"},
            ]})
            return [(question, rule)]

    class Db:
        async def execute(self, _statement):
            return Result()

    hydrated = await hydrate_self_summary_template({
        "content": [{
            "type": "rating", "name": "评分评级",
            "items": [{"id": "101", "label": "绩效评级"}],
        }]
    }, Db())

    content = hydrated["content"][0]
    assert content["description"] == "评级说明"
    assert content["ratingDisplayMode"] == "下拉样式"
    assert content["options"] == [
        {"id": "one", "name": "1星", "label": "1星", "color": "#f54a45", "placeholder": "", "required": False},
        {"id": "five", "name": "5星", "label": "5星", "color": "#3370ff", "placeholder": "", "required": False},
    ]


@pytest.mark.asyncio
async def test_self_summary_rating_hydration_preserves_inline_display_and_content_fields():
    from app.performance.self_summary_service import hydrate_self_summary_template

    class Result:
        def all(self):
            question = SimpleNamespace(id=101, description="全局说明", display_mode="下拉样式")
            rule = SimpleNamespace(config={"levels": [
                {"id": "one", "name": "全局名称", "color": "#f54a45", "code": "ONE"},
                {"id": "five", "name": "五星", "color": "#3370ff"},
            ]})
            return [(question, rule)]

    class Db:
        async def execute(self, _statement):
            return Result()

    template = {
        "content": [{
            "type": "rating", "ratingOptionId": "101", "ratingDisplayMode": "标签样式",
            "description": "局部说明", "settings": {"required": False},
            "items": [{"id": "101", "label": "局部评级名称", "hint": "局部提示", "settings": {"required": True}}],
            "options": [{"id": "one", "label": "局部名称", "placeholder": "局部提示", "required": True}, {"id": "five"}],
        }]
    }

    content = (await hydrate_self_summary_template(template, Db()))["content"][0]

    assert content["ratingDisplayMode"] == "标签样式"
    assert content["description"] == "局部说明"
    assert content["settings"] == {"required": False}
    assert content["items"] == [{"id": "101", "label": "局部评级名称", "hint": "局部提示", "settings": {"required": True}}]
    assert content["options"][0] == {"id": "one", "label": "局部名称", "name": "全局名称", "placeholder": "局部提示", "required": True, "code": "ONE", "color": "#f54a45"}
    assert content["options"][1]["label"] == "五星"
    assert content["options"][1]["color"] == "#3370ff"
    template["content"][0]["options"] = []
    template["content"][0]["description"] = ""
    empty = (await hydrate_self_summary_template(template, Db()))["content"][0]
    assert empty["options"] == []
    assert empty["description"] == ""


@pytest.mark.asyncio
async def test_self_summary_rating_hydration_backfills_by_code_without_overwriting_local_values():
    from app.performance.self_summary_service import hydrate_self_summary_template

    levels = [
        {"id": "one", "code": "ONE", "name": "全局名称", "description": "全局说明", "color": "#f54a45"},
        {"id": "five", "code": "FIVE", "name": "五星", "level_description": "旧字段说明", "color": "#3370ff"},
    ]

    class Db:
        async def execute(self, _statement):
            question = SimpleNamespace(id=101, description="", display_mode="标签样式")
            return SimpleNamespace(all=lambda: [(question, SimpleNamespace(config={"levels": levels}))])

    template = {"content": [{
        "type": "rating", "ratingOptionId": "101", "items": [{"id": "101"}],
        "options": [
            {"code": "ONE", "label": "", "name": "", "description": [], "color": "", "placeholder": ""},
            {"id": "five", "code": "历史编码", "level_description": "局部旧字段说明"},
        ],
    }]}

    options = (await hydrate_self_summary_template(template, Db()))["content"][0]["options"]

    assert options[0] == {
        "id": "one", "code": "ONE", "label": "", "name": "", "description": [],
        "color": "", "placeholder": "", "required": False,
    }
    assert options[1] == {
        "id": "five", "code": "历史编码", "name": "五星", "label": "五星",
        "level_description": "局部旧字段说明", "description": "局部旧字段说明",
        "color": "#3370ff", "placeholder": "", "required": False,
    }
    assert template["content"][0]["options"][0] == {
        "code": "ONE", "label": "", "name": "", "description": [], "color": "", "placeholder": "",
    }



def test_self_summary_legacy_rating_keeps_mixed_item_order():
    from app.performance.self_summary_service import build_self_summary_schema

    schema = build_self_summary_schema({"content": [{
        "content_id": "rating",
        "type": "rating",
        "name": "评分评级",
        "ratingOptionId": "new",
        "options": [{"id": "a", "label": "优秀", "color": "#3370ff"}],
        "items": [
            {"id": "old", "label": "旧评估项"},
            {"id": "new", "label": "新评估项"},
            {"id": "fill", "kind": "fill", "label": "自定义填写", "questionType": "text"},
            {"id": "notice", "kind": "prompt", "label": "提示", "prompt": {"title": "提示", "content": "说明", "color": "#3B82F6", "scope": "all"}},
        ],
    }]})

    assert [field["id"] for field in schema[0]["fields"]] == ["old", "new", "fill"]
    assert [field["type"] for field in schema[0]["fields"]] == ["rating", "rating", "rich_text"]
    assert schema[0]["fields"][1]["label"] == "新评估项"
    assert schema[0]["fields"][0]["options"] == [{"id": "a", "label": "优秀", "color": "#3370ff", "placeholder": "", "required": False}]


@pytest.mark.asyncio
async def test_mixed_content_hydration_and_answers_exclude_prompts():
    from copy import deepcopy
    from app.performance.self_summary_service import (
        build_self_summary_schema, hydrate_self_summary_template, project_self_summary_answers,
        sanitize_self_summary_answers, self_summary_field_requires_value,
    )

    prompt = {"title": "提醒", "content": "请如实填写", "color": "#3B82F6", "scope": "all"}
    template = {"content": [
        {"type": "prompt", "prompt": prompt, "items": [{"id": "bad", "settings": {"required": True}}]},
        {"content_id": "mixed", "type": "rating", "ratingOptionId": "101", "items": [
            {"id": "text", "kind": "fill", "questionType": "text", "settings": {"required": True}},
            {"id": "notice", "kind": "prompt", "prompt": prompt, "settings": {"required": True}},
            {"id": "local-rating", "kind": "rating", "ratingOptionId": "102"},
            {"id": "101", "label": "原评估项"},
            {"id": "tag", "kind": "fill", "questionType": "tag", "options": [{"id": "t", "label": "标签"}]},
        ]},
    ]}
    before = deepcopy(template)

    class Db:
        async def execute(self, _statement):
            return SimpleNamespace(all=lambda: [
                (SimpleNamespace(id=101, description="原题", display_mode="标签样式"), SimpleNamespace(config={"levels": [{"id": "a", "name": "原评级"}]})),
                (SimpleNamespace(id=102, description="新增题", display_mode="下拉样式"), SimpleNamespace(config={"levels": [{"id": "b", "name": "新评级"}]})),
            ])

    hydrated = await hydrate_self_summary_template(template, Db())
    items = hydrated["content"][1]["items"]
    assert [item["id"] for item in items] == ["text", "notice", "local-rating", "101", "tag"]
    assert items[0] == template["content"][1]["items"][0]
    assert items[1] == template["content"][1]["items"][1]
    assert items[-1] == template["content"][1]["items"][-1]
    assert items[2]["options"][0]["id"] == "b"
    schema = build_self_summary_schema(hydrated)
    fields = schema[0]["fields"]
    assert [field["id"] for field in fields] == ["text", "local-rating", "101", "tag"]
    assert [field["type"] for field in fields] == ["rich_text", "rating", "rating", "tag_with_followup"]
    assert fields[1]["display_mode"] == "下拉样式"
    assert [field["options"][0]["id"] for field in fields[1:]] == ["b", "a", "t"]
    assert self_summary_field_requires_value(fields[0], "")
    answers = {"notice": "must not persist", "bad": "must not persist", "text": "正文", "local-rating": "b", "101": "a", "tag": {"tags": ["t"]}}
    expected = {key: value for key, value in answers.items() if key not in {"notice", "bad"}}
    assert sanitize_self_summary_answers(schema, answers) == expected
    assert project_self_summary_answers(schema, answers) == expected
    assert template == before


def test_prompt_elements_keep_page_and_inline_order_without_answer_fields():
    from app.performance.self_summary_service import build_self_summary_schema

    schema = build_self_summary_schema({"content": [
        {"type": "prompt", "id": "page-prompt", "prompt": {"title": "页面提示", "content": "先看这里", "allowView": True}},
        {"content_id": "mixed", "type": "custom", "name": "工作内容", "items": [
            {"id": "first", "kind": "fill", "questionType": "text", "label": "第一题"},
            {"id": "inline-prompt", "kind": "prompt", "prompt": {"title": "题间提示", "content": "补充说明", "allowView": True}},
            {"id": "second", "kind": "fill", "questionType": "text", "label": "第二题"},
        ]},
    ]}, include_prompts=True, filling=True)

    assert [section["id"] for section in schema] == ["page-prompt", "mixed"]
    assert schema[0]["elements"][0]["kind"] == "prompt"
    assert [(element["kind"], element["id"]) for element in schema[1]["elements"]] == [
        ("field", "first"), ("prompt", "inline-prompt"), ("field", "second"),
    ]
    assert all("prompt" not in field for section in schema for field in section["fields"])


def test_prompt_visibility_respects_allow_view_and_only_when_filling():
    from app.performance.self_summary_service import build_self_summary_schema

    template = {"content": [{"type": "prompt", "id": "p", "prompt": {"title": "提示", "content": "内部", "allowView": True, "onlyWhenFilling": True}}]}
    assert build_self_summary_schema(template, include_prompts=True, filling=True)[0]["elements"]
    assert build_self_summary_schema(template, include_prompts=True, filling=False) == []
    denied = {"content": [{"type": "prompt", "id": "p", "prompt": {"title": "提示", "content": "不可见", "allowView": False}}]}
    assert build_self_summary_schema(denied, include_prompts=True, filling=True) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("filling", [True, False])
async def test_task_visible_content_projects_prompts_from_snapshot_with_context(filling):
    from app.performance.projects_router import _task_visible_content

    node = SimpleNamespace(node_type="evaluation", config={"template": {"content": [
        {"id": "allowed", "type": "prompt", "prompt": {"content": "通用说明"}},
        {"id": "fill-only", "type": "prompt", "prompt": {"content": "填写说明", "onlyWhenFilling": True}},
        {"id": "denied", "type": "prompt", "prompt": {"content": "不可见提示", "allowView": False}},
        {"id": "reference", "type": "prompt", "content_slot": "reference", "prompt": {"content": "错误槽位"}},
        {"id": "block", "type": "custom", "items": [{"id": "answer", "kind": "fill", "label": "填写内容"}]},
    ]}})
    task = SimpleNamespace(answers={"answer": "真实答案", "allowed": "伪造提示答案"})
    schema, answers = await _task_visible_content(task, node, SimpleNamespace(), filling=filling)
    assert [section["id"] for section in schema] == (["allowed", "fill-only", "block"] if filling else ["allowed", "block"])
    assert "不可见提示" not in str(schema)
    assert "错误槽位" not in str(schema)
    assert answers == {"answer": "真实答案"}


def test_reference_prompt_projection_preserves_order_and_filters_fill_only_overrides():
    from copy import deepcopy
    from app.performance.self_summary_service import project_reference_content, sanitize_self_summary_answers

    source = {"content": [
        {"content_id": "page", "type": "prompt", "prompt": {"content": "公共说明"}},
        {"content_id": "mixed", "type": "custom", "name": "反馈", "items": [
            {"id": "first", "kind": "fill", "label": "第一题"},
            {"id": "notice", "kind": "prompt", "prompt": {"content": "题间说明"}},
            {"id": "fill-only", "kind": "prompt", "prompt": {"content": "仅填写秘密", "onlyWhenFilling": True}},
            {"id": "hidden", "kind": "fill", "settings": {"mode": "hidden"}},
        ]},
    ]}
    original = deepcopy(source)
    relation = {"reference_settings": {"content_settings": {
        "page": {"root": {"allowView": False}},
        "mixed": {"items": {"fill-only": {"allowView": True}}},
    }}}
    schema, answers = project_reference_content(source, relation, {"first": "答案", "notice": "伪造答案"})
    assert [section["id"] for section in schema] == ["mixed"]
    assert [(element["kind"], element["id"]) for element in schema[0]["elements"]] == [("field", "first"), ("prompt", "notice")]
    assert "仅填写秘密" not in str(schema)
    assert answers == {"first": "答案"}
    assert sanitize_self_summary_answers(schema, {"first": "答案", "notice": "伪造答案"}) == {"first": "答案"}
    assert source == original
    relation["reference_settings"]["content_settings"]["mixed"]["items"]["notice"] = {"allowView": False}
    assert all(element["kind"] != "prompt" for section in project_reference_content(source, relation, {})[0] for element in section["elements"])


@pytest.mark.parametrize("source_only,local_only", [(False, False), (False, True), (True, False), (True, True)])
def test_reference_prompt_only_when_filling_uses_explicit_local_override(source_only, local_only):
    from copy import deepcopy
    from app.performance.self_summary_service import project_reference_content
    source = {"content": [
        {"content_id": "page", "type": "prompt", "prompt": {"content": "Page notice", "onlyWhenFilling": source_only}},
        {"content_id": "mixed", "type": "custom", "items": [
            {"id": "answer", "kind": "fill"},
            {"id": "notice", "kind": "prompt", "prompt": {"content": "Inline notice", "onlyWhenFilling": source_only}},
        ]},
    ]}
    relation = {"reference_settings": {"content_settings": {
        "page": {"root": {"onlyWhenFilling": local_only}},
        "mixed": {"items": {"notice": {"onlyWhenFilling": local_only}}},
    }}}
    original = deepcopy((source, relation))
    schema, answers = project_reference_content(source, relation, {"answer": "Safe"})
    visible = not local_only
    assert ("Page notice" in str(schema)) is visible
    assert ("Inline notice" in str(schema)) is visible
    assert answers == {"answer": "Safe"}
    assert (source, relation) == original


def test_prompt_only_schema_has_no_answer_fields():
    from app.performance.self_summary_service import build_self_summary_schema

    assert build_self_summary_schema({"content": [
        {"type": "prompt", "items": [{"id": "fake", "kind": "rating"}]},
        {"type": "rating", "items": [{"id": "notice", "kind": "prompt", "settings": {"required": True}}]},
    ]}) == []


@pytest.fixture
def reference_task_data(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes, member_reminders
    from app.performance.models import PerformanceNodeTask, PerformanceNodeTaskAuthorization, PerformanceProjectNodeSnapshot

    project = SimpleNamespace(id=3, cycle_ref="C1", status="STARTED", settings={})
    node = PerformanceProjectNodeSnapshot(id=32, project_id=3, node_id="source", node_type="work_summary", name="来源", config={"template": {}})
    entry = PerformanceNodeTask(id=10, project_id=3, cycle_ref="C1", member_snapshot_id=21, node_snapshot_id=31,
        target_employee_no="E1", handler_ref="ACTOR", task_kind="evaluation", status="pending")
    def task(task_id, handler="ACTOR", **changes):
        values = dict(id=task_id, project_id=3, cycle_ref="C1", member_snapshot_id=21, node_snapshot_id=32,
            target_employee_no="E1", handler_ref=handler, task_kind="work_summary", status="pending", submitted_at=None,
            available_at=None, due_at=None, revoked_at=None, phase_id="", answers={"secret": "未提交答案"}, draft_answers={"secret": "私有草稿"})
        return PerformanceNodeTask(**{**values, **changes})
    tasks = [task(11)]
    grants, queries = [], []
    class Db:
        async def execute(self, query):
            queries.append(query)
            entity = query.column_descriptions[0]["entity"]
            params = query.compile().params
            if entity is PerformanceNodeTaskAuthorization:
                values = [grant for grant in grants if grant.task_id == params["task_id_1"]]
            elif entity is PerformanceProjectNodeSnapshot:
                values = [node]
            else:
                assert entity is PerformanceNodeTask
                if len(query.column_descriptions) == 2:
                    values = [(item, node) for item in tasks if item.id == params["id_2"]]
                else:
                    values = tasks
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values), first=lambda: values[0] if values else None)
    identity = AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ACTOR"))
    overdue = AsyncMock(return_value=True)
    locked = AsyncMock(return_value=False)
    reminder = AsyncMock(return_value=False)
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", identity)
    monkeypatch.setattr(routes, "_overdue_submission_allowed", overdue)
    monkeypatch.setattr(routes, "_final_result_locked", locked)
    monkeypatch.setattr(member_reminders, "can_remind_member", reminder)
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=project))
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(return_value=None))
    return SimpleNamespace(routes=routes, project=project, node=node, entry=entry, task=task, tasks=tasks, grants=grants,
        db=Db(), queries=queries, identity=identity, overdue=overdue, locked=locked, reminder=reminder,
        template={"content": [{"content_slot": "reference", "reference_kind": "node", "reference_value": "source"}]})


@pytest.mark.asyncio
@pytest.mark.parametrize("permission,allowed", [("owner", True), ("delegate", True), ("readonly", False), ("transferred", False), ("other", False), ("unmapped", False), ("system", False), ("management_scope", False)])
async def test_reference_can_fill_uses_trusted_identity_and_task_authorization(reference_task_data, permission, allowed):
    from unittest.mock import AsyncMock
    from app.performance.auth_context import PerformanceIdentityMappingNotFound
    data = reference_task_data
    task = data.tasks[0]
    if permission in {"delegate", "readonly", "other", "transferred"}:
        task.handler_ref = "ORIGINAL"
    if permission in {"delegate", "readonly", "transferred"}:
        data.grants.append(SimpleNamespace(task_id=11, status="ACTIVE", authorization_type="TRANSFER" if permission == "transferred" else "AUTHORIZE",
            recipient_employee_no="RECIPIENT" if permission == "transferred" else "ACTOR", read_only=permission == "readonly"))
    if permission == "transferred":
        data.identity.return_value.actor_ref = "ORIGINAL"
    if permission == "unmapped":
        data.identity.side_effect = PerformanceIdentityMappingNotFound("missing")
    if permission == "system":
        data.identity.return_value.actor_type = "SYSTEM_ACCOUNT"
    actor_context = context()
    if permission == "management_scope":
        actor_context = SimpleNamespace(management_role="activity_manager")
        data.routes._project_data_scope = AsyncMock(return_value={"OTHER"})
    assert await data.routes._reference_task_can_fill(task, data.node, data.project, actor_context, data.db) is allowed
    if permission == "owner":
        assert all(call.kwargs == {"cycle_ref": "C1", "require_employee_identity": True} for call in data.identity.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("state,allowed", [("open", True), ("not_started", False), ("late_allowed", True), ("late_denied", False),
    ("completed", False), ("submitted", False), ("revoked", False), ("locked", False), ("calibration_completed", False)])
async def test_reference_can_fill_obeys_window_completion_and_final_lock(reference_task_data, state, allowed):
    from datetime import timedelta
    data = reference_task_data
    task = data.tasks[0]
    if state == "not_started": task.available_at = datetime.now(UTC) + timedelta(days=1)
    if state.startswith("late_"):
        task.due_at = datetime.now(UTC) - timedelta(days=1)
        data.overdue.return_value = state == "late_allowed"
    if state == "completed": task.status = "completed"
    if state == "submitted": task.submitted_at = datetime.now(UTC)
    if state == "revoked": task.revoked_at = datetime.now(UTC)
    if state == "locked": data.locked.return_value = True
    if state == "calibration_completed": task.calibration_completed_at = datetime.now(UTC)
    assert await data.routes._reference_task_can_fill(task, data.node, data.project, context(), data.db) is allowed


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["calibration", "result_reconsideration"])
async def test_reference_special_tasks_never_use_general_late_submission(reference_task_data, kind):
    from datetime import timedelta
    data = reference_task_data
    task = data.tasks[0]
    task.task_kind = data.node.node_type = kind
    task.due_at = datetime.now(UTC) - timedelta(days=1)
    assert not await data.routes._reference_task_can_fill(task, data.node, data.project, context(), data.db)
    data.overdue.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["reviewer_360_invite", "reviewer_360_confirm"])
@pytest.mark.parametrize("ready", [False, True])
async def test_reference_reviewer_tasks_use_live_late_policy_and_previous_readiness(reference_task_data, monkeypatch, kind, ready):
    from datetime import timedelta
    from unittest.mock import AsyncMock
    from app.performance import reviewer_360_task_service
    data = reference_task_data
    task = data.tasks[0]
    task.task_kind = data.node.node_type = kind
    task.due_at = datetime.now(UTC) - timedelta(days=1)
    monkeypatch.setattr(reviewer_360_task_service, "previous_ready", AsyncMock(return_value=ready))
    assert await data.routes._reference_task_can_fill(task, data.node, data.project, context(), data.db) is ready
    data.overdue.return_value = False
    assert not await data.routes._reference_task_can_fill(task, data.node, data.project, context(), data.db)
    data.overdue.return_value = True
    assert await data.routes._reference_task_can_fill(task, data.node, data.project, context(), data.db) is ready


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["calibration", "result_reconsideration"])
@pytest.mark.parametrize("valid", [False, True])
async def test_reference_special_tasks_preserve_scope_and_withdrawal_checks(reference_task_data, monkeypatch, kind, valid):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import reconsideration_service
    data = reference_task_data
    task = data.tasks[0]
    task.task_kind = data.node.node_type = kind
    task.phase_id = "phase-2"
    if kind == "calibration":
        monkeypatch.setattr(data.routes, "calibration_task_scope", lambda *_args: valid)
        authorize = AsyncMock()
        monkeypatch.setattr(data.routes, "PerformanceObjectAuthorizationService", lambda _db: SimpleNamespace(authorize=authorize))
    else:
        monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", AsyncMock(return_value=object(), side_effect=None if valid else HTTPException(404, "TASK_NOT_FOUND")))
    assert await data.routes._reference_task_can_fill(task, data.node, data.project, context(), data.db) is valid
    if kind == "calibration" and valid:
        request = authorize.await_args.args[0]
        assert (request.employee_no, request.project_id, request.node_id, request.phase_id) == ("E1", 3, "source", "phase-2")


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", ["fill", "remind", "fallback", "empty"])
async def test_reference_targets_prefer_fill_then_exact_reminder_then_display(reference_task_data, monkeypatch, selection):
    from unittest.mock import AsyncMock
    data = reference_task_data
    completed = data.task(11, "OTHER", status="completed", submitted_at=datetime.now(UTC))
    other, own = data.task(12, "OTHER"), data.task(13, phase_id="selected-phase")
    data.tasks[:] = [] if selection == "empty" else [completed, other, own]
    if selection != "fill": own.handler_ref = "OTHER"
    data.reminder.side_effect = lambda *_args, **kwargs: selection == "remind" and kwargs["task_id"] == 13
    monkeypatch.setattr(data.routes, "_task_visible_content", AsyncMock(return_value=([], {"secret": "不可见"})))
    monkeypatch.setattr(data.routes, "_self_summary_template", AsyncMock(return_value={"content": []}))
    monkeypatch.setattr(data.routes.comparison_service, "evaluate_task", AsyncMock(return_value=(None, None)))
    tabs = await data.routes._node_reference_tabs(data.entry, data.node, data.project, "FORGED", data.db, data.template, ["source"], context=context())
    tab = tabs[0]
    expected = None if selection == "empty" else 11 if selection == "fallback" else 13
    assert tab["task_id"] == expected
    assert (tab["can_fill"], tab["can_remind"]) == (selection == "fill", selection == "remind")
    assert tab["project_id"] == 3 and tab["employee_no"] == "E1"
    assert tab["task_kind"] == ("work_summary" if expected else None)
    assert tab["phase_id"] == ("selected-phase" if expected == 13 else "" if expected else None)
    assert tab["answers"] == {} and tab["form_schema"] == [] and "私有草稿" not in str(tab)
    if selection == "fill": data.reminder.assert_not_awaited()
    for call in data.reminder.await_args_list:
        assert call.kwargs["source_task_id"] == 10 and call.kwargs["node_id"] == "source"
    if selection == "remind":
        assert data.reminder.await_args.kwargs["task_id"] == tab["task_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("field,value", [("project_id", 99), ("cycle_ref", "OTHER"), ("member_snapshot_id", 99),
    ("target_employee_no", "OTHER"), ("node_snapshot_id", 99), ("task_kind", "evaluation"), ("revoked_at", "revoked")])
async def test_reference_targets_reject_tasks_outside_frozen_scope(reference_task_data, field, value):
    data = reference_task_data
    setattr(data.tasks[0], field, value)
    tabs = await data.routes._node_reference_tabs(data.entry, data.node, data.project, "ACTOR", data.db, data.template, ["source"], context=context())
    assert tabs[0]["task_id"] is None and tabs[0]["can_fill"] is tabs[0]["can_remind"] is False
    query = next(query for query in data.queries if query.column_descriptions[0]["entity"] is data.routes.PerformanceNodeTask)
    sql = str(query.compile(compile_kwargs={"literal_binds": True}))
    assert all(fragment in sql for fragment in ["cycle_ref = 'C1'", "project_id = 3", "member_snapshot_id = 21", "target_employee_no = 'E1'", "node_snapshot_id = 32", "task_kind = 'work_summary'", "revoked_at IS NULL"])


@pytest.mark.asyncio
async def test_reference_final_lock_applies_before_lazy_content_load(reference_task_data):
    data = reference_task_data
    data.locked.return_value = True
    tabs = await data.routes._node_reference_tabs(data.entry, data.node, data.project, "ACTOR", data.db, data.template, ["source"], context=context(), view="drawer", tab="other")
    tab = tabs[0]
    assert tab["final_result_locked"] is True and tab["content_loaded"] is False
    assert tab["can_fill"] is tab["can_remind"] is False
    assert tab["answers"] == {} and tab["form_schema"] == []
    data.reminder.assert_not_awaited()


@pytest.mark.asyncio
async def test_reference_tabs_include_unsubmitted_node_and_manager_reminder(monkeypatch):
    from app.performance import projects_router
    from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot

    task = SimpleNamespace(
        id=10,
        project_id=3,
        member_snapshot_id=21,
        target_employee_no="E001",
        handler_ref="M001",
        task_kind="evaluation",
        submitted_at=None,
        answers={},
    )
    node = SimpleNamespace(
        id=31,
        project_id=3,
        node_id="manager-review",
        node_type="evaluation",
        name="上级评估",
        config={"template": {"executor_types": ["DIRECT_MANAGER"]}},
    )
    reference_node = SimpleNamespace(
        id=32,
        project_id=3,
        node_id="work-summary",
        node_type="work_summary",
        name="工作总结环节",
        config={"template": {}},
    )
    reference_task = SimpleNamespace(
        id=11,
        project_id=3,
        member_snapshot_id=21,
        node_snapshot_id=32,
        target_employee_no="E001",
        handler_ref="E001",
        available_at=None,
        due_at=None,
        submitted_at=None,
        answers={"work": "草稿"},
    )
    project = SimpleNamespace(id=3, cycle_ref="C1", settings={"template_id": 77})
    reference_task.cycle_ref = "C1"
    reference_task.task_kind = "work_summary"
    reference_task.status = "pending"

    async def current_template(*_args):
        return {"content": [{"content_slot": "reference", "reference_kind": "node", "reference_value": "work-summary"}]}

    async def reference_template(*_args):
        return {"content": [{"content_slot": "fill", "type": "work_summary", "name": "工作总结", "items": [{"id": "work", "label": "总结"}]}]}

    class Result:
        def __init__(self, values):
            self.values = values

        def scalars(self):
            return SimpleNamespace(all=lambda: self.values)

    class Db:
        async def get(self, model, _identity):
            return None

        async def execute(self, query):
            model = query.column_descriptions[0]["entity"]
            if model is PerformanceProjectNodeSnapshot:
                return Result([reference_node])
            if model is PerformanceNodeTask:
                return Result([reference_task])
            raise AssertionError(model)

    monkeypatch.setattr(projects_router, "_self_summary_template", current_template)
    monkeypatch.setattr(projects_router, "_reference_template", reference_template)
    from app.performance import member_reminders
    from unittest.mock import AsyncMock
    monkeypatch.setattr(projects_router, "_reference_task_can_fill", AsyncMock(return_value=False))
    reminder = AsyncMock(return_value=True)
    monkeypatch.setattr(member_reminders, "can_remind_member", reminder)
    tabs = await projects_router._reference_tabs(task, node, project, "M001", Db(), context=context())
    reminder.assert_awaited_once()
    assert reminder.await_args.kwargs == {"source_task_id": 10, "node_id": "work-summary", "task_id": 11}

    assert len(tabs) == 1
    assert tabs[0]["node_name"] == "工作总结环节"
    assert tabs[0]["status"] == "pending"
    assert tabs[0]["form_schema"] == []
    assert tabs[0]["answers"] == {}
    assert tabs[0]["can_remind"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("page_name", [None, "快照页面名称"])
async def test_self_summary_detail_keeps_template_title_and_returns_snapshot_person(monkeypatch, page_name):
    from app.performance import projects_router

    task = SimpleNamespace(
        id=9,
        project_id=3,
        task_kind="work_summary",
        member_snapshot_id=21,
        target_employee_no="E001",
        available_at=None,
        due_at=None,
        submitted_at=None,
        answer_version=3,
        answers={"work": "已完成"},
    )
    node = SimpleNamespace(node_id="summary", name="模板手动维护名称", config={"template": {
        "content_page_name": page_name,
        "content": [{
            "content_id": "summary", "type": "work_summary", "name": "工作总结", "description": "描述",
            "items": [{"id": "work", "label": "填写题名称", "settings": {"required": True}}],
        }]
    }})
    member = SimpleNamespace(snapshot_id=21, display_name="刘琦", company_org="产品中心", organization_ref="产品中心", direct_supervisor_employee_no="M001")

    async def fake_task(*_args):
        return task, node

    class Db:
        async def scalar(self, _statement):
            return member

        async def execute(self, statement):
            sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_authorization_snapshot_people.snapshot_id = performance_project_member_snapshots.source_snapshot_id" in sql
            assert "performance_project_member_snapshots.id IN (21)" in sql
            assert "performance_authorization_snapshot_people.employee_no IN ('M001')" in sql
            return SimpleNamespace(all=lambda: [(21, "M001", "刘芝萍")])

        async def get(self, _model, _id):
            return SimpleNamespace(settings={"flow_settings": {"node_times": {"summary": {"start_at": "2026-09-16T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"}}}})

    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    async def allow_overdue(*_args):
        return True
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow_overdue)
    result = await projects_router.get_self_summary(9, context(), Db())

    assert result["task_id"] == 9
    assert result["task_kind"] == "work_summary"
    assert result["entry_mode"] == "template_task"
    assert result["node_name"] == "模板手动维护名称"
    assert result["content_page_name"] == (page_name or "模板手动维护名称")
    assert result["deadline_at"].isoformat() == "2026-09-30T00:00:00+00:00"
    assert {key: result["person"][key] for key in ("employee_no", "display_name", "department", "direct_supervisor_name")} == {
        "employee_no": "E001",
        "display_name": "刘琦",
        "department": "产品中心",
        "direct_supervisor_name": "刘芝萍",
    }
    assert result["person"]["visibility_role"] == "other"
    assert result["person"]["profile_fields"] == [
        {"key": "department", "label": "部门", "value": "产品中心"},
        {"key": "direct_supervisor", "label": "直属上级", "value": "刘芝萍"},
    ]
    assert result["form_schema"][0]["name"] == "工作总结"
    assert result["answers"] == {"work": "已完成"}

    task.task_kind = "evaluation"
    node.config["template"]["executor_role_code"] = "assessment.line_manager"
    member.id = 21
    from unittest.mock import AsyncMock
    management_detail = {
        "management_tabs": [{"key": "management-summary", "result_history": [{"id": 1, "node_name": "校准", "display_name": "真实提交人", "submitted_at": "2026-11-16T12:50:00Z", "adjustments": []}]}],
        "default_active_tab": "management-summary",
        "stage_views": [{"node_id": "summary", "reminder_target": "刘芝萍"}],
        "root_review_id": 21,
        "opened_at": None,
        "opened_by": "真实开通人",
        "cycle": {"name": "测试周期"},
    }
    detail = AsyncMock(return_value=management_detail)
    monkeypatch.setattr(projects_router, "_project_member_detail", detail)
    evaluation = await projects_router.get_template_task(9, context(), Db())
    assert detail.await_count == 1
    assert detail.await_args.args[1] == "E001"
    assert detail.await_args.kwargs == {"root_review_id": 21, "skip_scope": True, "visibility_role": "leader", "reference_node_id": "summary", "source_task_id": 9}
    assert all(evaluation[key] == value for key, value in management_detail.items())
    assert evaluation["task_kind"] == "evaluation"
    assert evaluation["entry_mode"] == "template_task"
    assert evaluation["node_name"] == "模板手动维护名称"
    assert evaluation["content_page_name"] == (page_name or "模板手动维护名称")
    assert evaluation["answers"] == {"work": "已完成"}

    task.task_kind = "result_communication"
    detail.reset_mock()
    communication = await projects_router.get_template_task(9, context(), Db(), view="drawer")
    detail.assert_awaited_once()
    assert detail.await_args.kwargs["source_task_id"] == 9
    assert detail.await_args.kwargs["reference_node_id"] == "summary"
    assert detail.await_args.kwargs["view"] == "drawer"
    assert all(communication[key] == value for key, value in management_detail.items())
    assert communication["task_kind"] == "result_communication"


@pytest.mark.asyncio
async def test_reconsideration_template_task_passes_show_result_and_keep_result(monkeypatch):
    """复议处理任务透传模板节点开关 + 处理人选择（keep_result），供前端联动隐藏绩效结果内容"""
    from app.performance import projects_router

    task = SimpleNamespace(
        id=9,
        project_id=3,
        task_kind="result_reconsideration",
        member_snapshot_id=21,
        target_employee_no="E001",
        available_at=None,
        due_at=None,
        submitted_at=None,
        answer_version=3,
        answers={"keep_result": "keep"},
    )
    node = SimpleNamespace(node_id="recon", name="结果复议处理", config={"template": {
        "show_result_and_modify": False,
        "content": [{
            "content_id": "recon-result", "type": "work_summary", "name": "复议处理结果",
            "items": [{"id": "feedback", "label": "反馈说明", "settings": {"required": True}}],
        }],
    }})
    member = SimpleNamespace(snapshot_id=21, display_name="刘琦", company_org="产品中心", organization_ref="产品中心", direct_supervisor_employee_no="M001")
    page_name = None

    async def fake_task(*_args):
        return task, node

    class Db:
        async def scalar(self, _statement):
            return member

        async def execute(self, statement):
            sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_authorization_snapshot_people.snapshot_id = performance_project_member_snapshots.source_snapshot_id" in sql
            assert "performance_project_member_snapshots.id IN (21)" in sql
            assert "performance_authorization_snapshot_people.employee_no IN ('M001')" in sql
            return SimpleNamespace(all=lambda: [(21, "M001", "刘芝萍")])

        async def get(self, _model, _id):
            return SimpleNamespace(settings={"flow_settings": {"node_times": {"recon": {"start_at": "2026-09-16T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"}}}})

    from app.performance import reconsideration_service
    async def fake_reconsideration(db, t, **kwargs):
        return SimpleNamespace(reason="对评级有异议", result_snapshot={"schema_version": 1, "source_result": {}, "form_schema": [], "answers": {}})
    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    from unittest.mock import AsyncMock
    monkeypatch.setattr(projects_router, "_reconsideration_detail", AsyncMock(return_value=(None, None)))
    monkeypatch.setattr(reconsideration_service, "reconsideration_tasks", AsyncMock(return_value=[]))
    monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", fake_reconsideration)

    result = await projects_router.get_template_task(9, context(), Db())
    assert result["task_kind"] == "result_reconsideration"
    assert result["reconsideration_reason"] == "对评级有异议"
    assert result["show_result_and_modify"] is False
    assert result["keep_result"] == "keep"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["新内容", '<div class="ace-line list-div"><ol class="list-number1 r-list r-list-number" start="2"><li data-start="2"><strong>第二项</strong></li></ol></div>'])
async def test_self_summary_partial_draft_merges_existing_answers(monkeypatch, answer):
    from app.performance import projects_router

    task = SimpleNamespace(
        id=9,
        project_id=3,
        available_at=None,
        due_at=None,
        submitted_at=None,
        answer_version=1,
        answers={"work": "原内容", "other": "保留内容"},
        status="pending",
        completed_at=None,
    )
    node = SimpleNamespace(node_id="summary", config={"template": {"content": [{
        "content_id": "summary", "type": "work_summary", "name": "工作总结",
        "items": [{"id": "work", "label": "填写题名称", "settings": {"required": False}}],
    }]}})

    async def fake_task(*_args):
        return task, node

    class Db:
        async def get(self, _model, _id):
            return None

        async def commit(self):
            return None

    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    async def allow_overdue(*_args):
        return True
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow_overdue)
    result = await projects_router._save_self_summary(
        9,
        projects_router.SelfSummaryAnswersPayload(answers={"work": answer}, version=1),
        False,
        context(),
        Db(),
    )

    assert task.answers == {"work": "原内容", "other": "保留内容"}
    assert task.draft_answers == {"work": answer}
    assert result["answers"]["work"] == "原内容"
    assert result["has_draft"] is True
    assert result["version"] == 2


@pytest.mark.asyncio
async def test_reconsideration_submit_persists_keep_result(monkeypatch):
    """复议处理人选择「保持原结果/变更结果」随提交持久化（answers.keep_result），前端联动读取"""
    from app.performance import projects_router

    task = SimpleNamespace(
        id=9,
        project_id=3,
        task_kind="result_reconsideration",
        member_snapshot_id=21,
        node_snapshot_id=31,
        target_employee_no="E001",
        cycle_ref="cycle:one",
        available_at=None,
        due_at=None,
        submitted_at=None,
        answer_version=1,
        status="pending",
        completed_at=None,
        answers={"keep_result": "change"},
    )
    node = SimpleNamespace(node_id="recon", config={"template": {"content": [{
        "content_id": "recon", "type": "work_summary", "name": "复议处理结果",
        "items": [{"id": "feedback", "label": "反馈说明", "settings": {"required": True}}],
    }]}})

    async def fake_task(*_args):
        return task, node

    class Db:
        def add(self, row):
            pass

        async def get(self, _model, _id):
            return None

        async def commit(self):
            return None

    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    async def allow_overdue(*_args):
        return True
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow_overdue)
    from app.performance import reconsideration_service
    async def fake_reconsideration(db, t, **kwargs):
        return SimpleNamespace(id=1, reason="对评级有异议", version=1, result_snapshot={"schema_version": 1, "source_result": {}, "form_schema": [], "answers": {}})
    monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", fake_reconsideration)
    async def fake_reconsideration_tasks(db, appeal, **kwargs):
        return []
    monkeypatch.setattr(reconsideration_service, "reconsideration_tasks", fake_reconsideration_tasks)
    result = await projects_router._save_self_summary(
        9,
        projects_router.SelfSummaryAnswersPayload(answers={"feedback": "<p>已变更</p>", "keep_result": "keep"}, version=1),
        True,
        context(),
        Db(),
    )

    assert task.answers["keep_result"] == "keep"
    assert "feedback" not in task.answers
    assert not result["reconsideration_closed"] and result["editable"]


@pytest.mark.asyncio
async def test_self_summary_legacy_empty_snapshot_falls_back_to_matching_template_node():
    from app.performance import projects_router
    from app.performance.models import PerformanceProject, PerformanceTemplateWorkflow

    task = SimpleNamespace(project_id=3)
    node = SimpleNamespace(node_id="summary", config={"template": {"node_id": "summary", "content_bindings": {"fill": []}}})
    project = SimpleNamespace(settings={"template_id": 77})
    workflow = SimpleNamespace(
        nodes=[{"node_id": "summary", "content_bindings": {"fill": ["content-1"]}}],
        content_library=[{"content_id": "content-1", "type": "work_summary", "name": "工作总结", "items": [{"id": "work", "label": "填写题名称"}]}],
    )

    class Db:
        async def get(self, model, identity):
            if model is PerformanceProject and identity == 3:
                return project
            if model is PerformanceTemplateWorkflow and identity == 77:
                return workflow
            return None

    template = await projects_router._self_summary_template(task, node, Db())
    assert template == {"node_id": "summary", "content_bindings": {"fill": []}}


@pytest.mark.asyncio
async def test_self_summary_legacy_snapshot_without_template_falls_back_to_matching_template_node():
    from app.performance import projects_router
    from app.performance.models import PerformanceProject, PerformanceTemplateWorkflow

    task = SimpleNamespace(project_id=3)
    node = SimpleNamespace(node_id="summary", config={})
    project = SimpleNamespace(settings={"template_id": 77})
    workflow = SimpleNamespace(
        nodes=[{"node_id": "summary", "content_bindings": {"fill": ["content-1"]}}],
        content_library=[{"content_id": "content-1", "type": "work_summary", "name": "工作总结", "items": [{"id": "work", "label": "填写题名称"}]}],
    )

    class Db:
        async def get(self, model, identity):
            if model is PerformanceProject and identity == 3:
                return project
            if model is PerformanceTemplateWorkflow and identity == 77:
                return workflow
            return None

    template = await projects_router._self_summary_template(task, node, Db())
    assert template["content"][0]["content_id"] == "content-1"
    assert template["content"][0]["content_slot"] == "fill"

def test_self_summary_repeatable_section_uses_aligned_answer_arrays():
    from app.performance.self_summary_service import (
        build_self_summary_schema,
        iter_self_summary_field_instances,
        sanitize_self_summary_answers,
        self_summary_instance_count,
    )

    schema = build_self_summary_schema({"content": [{
        "content_id": "summary",
        "type": "work_summary",
        "name": "工作总结",
        "settings": {"allowMultiple": True},
        "items": [
            {"id": "work", "label": "总结", "settings": {"required": True}},
            {"id": "result", "label": "结果", "settings": {"required": False}},
        ],
    }]})
    section = schema[0]
    assert section["allow_multiple"] is True
    answers = {"work": ["<b>第一条</b>", "<script>x</script><p>第二条</p>"], "result": ["完成"]}
    sanitized = sanitize_self_summary_answers(schema, answers)

    assert sanitized["work"] == ["<b>第一条</b>", "<p>第二条</p>"]
    assert sanitized["result"] == ["完成"]
    assert self_summary_instance_count(section, sanitized) == 2
    instances = list(iter_self_summary_field_instances(schema, sanitized))
    assert [(field["id"], index, value) for _section, field, index, value in instances] == [
        ("work", 0, "<b>第一条</b>"),
        ("result", 0, "完成"),
        ("work", 1, "<p>第二条</p>"),
        ("result", 1, None),
    ]


@pytest.mark.parametrize("enabled", [False, True])
def test_rating_unknown_is_template_driven_and_not_a_real_grade(enabled):
    from copy import deepcopy
    from fastapi import HTTPException
    from app.performance.self_summary_service import build_self_summary_schema, sanitize_self_summary_answers, self_summary_instance_unknown

    template = {"content": [{"type": "rating", "content_id": "rating", "settings": {"allowUnknown": enabled, "allowMultiple": True},
        "items": [{"id": "grade", "label": "评级", "settings": {"required": True}}], "options": [{"id": "a", "label": "A"}]}]}
    original = deepcopy(template)
    schema = build_self_summary_schema(template)
    field = schema[0]["fields"][0]
    assert field["allow_unknown"] is enabled
    assert [option["id"] for option in field["options"]] == ["a"]
    answers = {"grade": ["__unknown__", "a"], "unrelated": "保留"}
    if enabled:
        assert sanitize_self_summary_answers(schema, answers) == {"grade": answers["grade"]}
        assert self_summary_instance_unknown(schema[0], answers, 0)
        assert not self_summary_instance_unknown(schema[0], answers, 1)
    else:
        with pytest.raises(HTTPException) as exc:
            sanitize_self_summary_answers(schema, answers)
        assert exc.value.status_code == 400
        assert exc.value.detail == {"code": "VALIDATION_FAILED", "field_id": "grade"}
    assert template == original


def test_unknown_skip_is_scoped_to_content_instance_and_keeps_other_answers():
    from app.performance.self_summary_service import self_summary_instance_unknown, sanitize_self_summary_answers

    section = {"allow_multiple": True, "fields": [
        {"id": "grade", "type": "rating", "allow_unknown": True},
        {"id": "note", "type": "rich_text", "required": True},
    ]}
    other = {"fields": [{"id": "other", "type": "rich_text", "required": True}]}
    answers = {"grade": ["__unknown__", "a"], "note": ["保留说明", ""], "other": ""}
    assert self_summary_instance_unknown(section, answers, 0)
    assert not self_summary_instance_unknown(section, answers, 1)
    assert not self_summary_instance_unknown(other, answers, 0)
    assert sanitize_self_summary_answers([section, other], answers) == answers
    assert not self_summary_instance_unknown({"fields": [{"id": "grade", "type": "rating"}]}, {"grade": "__unknown__"}, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("other_value,success", [("", False), ("其他内容已填", True)])
async def test_submit_unknown_skips_only_its_content(monkeypatch, other_value, success):
    from fastapi import HTTPException
    from app.performance import projects_router

    task = SimpleNamespace(id=9, project_id=3, available_at=None, due_at=None, submitted_at=None, answer_version=1, answers={}, status="pending", completed_at=None)
    node = SimpleNamespace(node_id="summary", config={"template": {"content": [
        {"content_id": "rating", "type": "rating", "settings": {"allowUnknown": True}, "items": [{"id": "grade", "settings": {"required": True}}]},
        {"content_id": "other", "type": "work_summary", "items": [{"id": "other", "settings": {"required": True}}]},
    ]}})
    async def fake_task(*_args):
        return task, node
    async def allow_overdue(*_args):
        return True
    class Db:
        async def get(self, *_args):
            return None
        async def commit(self):
            return None
    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow_overdue)
    payload = projects_router.SelfSummaryAnswersPayload(answers={"grade": "__unknown__", "other": other_value}, version=1)
    if success:
        result = await projects_router._save_self_summary(9, payload, True, context(), Db())
        assert result["answers"] == payload.answers
        assert task.status == "completed"
    else:
        with pytest.raises(HTTPException) as exc:
            await projects_router._save_self_summary(9, payload, True, context(), Db())
        assert exc.value.detail == {"code": "VALIDATION_FAILED", "field_id": "other"}
        assert task.answer_version == 1


@pytest.mark.asyncio
async def test_self_summary_repeatable_required_field_validates_every_instance(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router

    task = SimpleNamespace(
        id=9,
        project_id=3,
        available_at=None,
        due_at=None,
        submitted_at=None,
        answer_version=1,
        answers={},
        status="pending",
        completed_at=None,
    )
    node = SimpleNamespace(node_id="summary", config={"template": {"content": [{
        "content_id": "summary",
        "type": "work_summary",
        "name": "工作总结",
        "settings": {"allowMultiple": True},
        "items": [{"id": "work", "label": "总结", "settings": {"required": True}}],
    }]}})

    async def fake_task(*_args):
        return task, node

    class Db:
        async def get(self, _model, _id):
            return None

    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    with pytest.raises(HTTPException) as exc:
        await projects_router._save_self_summary(
            9,
            projects_router.SelfSummaryAnswersPayload(answers={"work": ["第一条", ""]}, version=1),
            True,
            context(),
            Db(),
        )
    assert exc.value.status_code == 400
    assert exc.value.detail == {"code": "VALIDATION_FAILED", "field_id": "work"}


@pytest.mark.asyncio
async def test_live_project_time_replaces_stale_snapshot_and_task_deadline():
    from datetime import UTC, datetime
    from app.performance.projects_router import _node_timing, _task_window

    old = {"start_at": "2026-09-20T00:00:00+08:00", "end_at": "2026-09-30T23:59:00+08:00"}
    updated = {"start_at": "2026-09-16T00:00:00+08:00", "end_at": old["end_at"]}
    node = SimpleNamespace(node_id="manager-review", config={"template": {"name": "上级评估"}, "time": old})
    task = SimpleNamespace(available_at=datetime(2026, 9, 19, 16, tzinfo=UTC), due_at=datetime(2026, 9, 30, 15, 59, tzinfo=UTC))
    target = SimpleNamespace(settings={"flow_settings": {"node_times": {"manager-review": updated}}})
    now = datetime(2026, 9, 17, 12, tzinfo=UTC)
    assert _review_node_status(**old, now=now) == "not_started"
    assert _review_node_status(**_node_timing(target, node), now=now) == "pending"
    assert _task_window(task, node, target) == (datetime(2026, 9, 15, 16, tzinfo=UTC), datetime(2026, 9, 30, 15, 59, tzinfo=UTC))
    assert node.config["time"] == old
    assert task.available_at == datetime(2026, 9, 19, 16, tzinfo=UTC)


def test_live_project_time_controls_task_opening_and_late_submission(monkeypatch):
    from datetime import UTC, datetime, timedelta
    from app.performance.projects_router import _self_summary_state, _task_window

    current = datetime(2026, 9, 17, 12, tzinfo=UTC)
    monkeypatch.setattr('app.performance.projects_router.datetime', SimpleNamespace(now=lambda _tz: current))
    task = SimpleNamespace(available_at=None, due_at=None, submitted_at=None)
    node = SimpleNamespace(node_id="summary", node_type="work_summary", config={"time": {"start_at": "2026-09-16T00:00:00Z"}})
    project = SimpleNamespace(settings={"flow_settings": {"node_times": {"summary": {"start_at": "2026-09-18T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"}}}})
    assert _self_summary_state(task, *_task_window(task, node, project)) == (False, False)
    project.settings["flow_settings"]["node_times"]["summary"]["start_at"] = "2026-09-16T00:00:00Z"
    assert _self_summary_state(task, *_task_window(task, node, project)) == (True, True)
    project.settings["flow_settings"]["node_times"]["summary"]["end_at"] = "2026-09-16T23:59:00Z"
    assert _self_summary_state(task, *_task_window(task, node, project), False) == (False, False)
    task.submitted_at = None
    assert _self_summary_state(task, *_task_window(task, node, project), True) == (True, True)
    task.submitted_at = current - timedelta(days=1)
    assert _self_summary_state(task, *_task_window(task, node, project)) == (False, False)


def test_missing_live_project_time_falls_back_to_historical_node_or_task():
    from datetime import UTC, datetime
    from app.performance.projects_router import _node_timing, _task_window

    task = SimpleNamespace(available_at=datetime(2026, 9, 16, tzinfo=UTC), due_at=datetime(2026, 9, 30, tzinfo=UTC))
    node = SimpleNamespace(node_id="summary", config={"time": {"start_at": "2026-09-18T00:00:00Z"}})
    project = SimpleNamespace(settings={"flow_settings": {"node_times": {}}})
    assert _node_timing(project, node) == node.config["time"]
    assert _task_window(task, node, project)[0] == datetime(2026, 9, 18, tzinfo=UTC)
    node.config = {}
    assert _task_window(task, node, project) == (task.available_at, task.due_at)
    project.settings["flow_settings"]["node_times"]["summary"] = {}
    assert _task_window(task, node, project) == (None, None)

@pytest.mark.asyncio
async def test_rescheduled_project_overview_and_timeline_read_current_settings(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceProject

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 9, 17, 12, tzinfo=tz)

    monkeypatch.setattr(projects_router, "datetime", Clock)
    monkeypatch.setattr("app.performance.project_service.datetime", Clock)
    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="E001")
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    target = project("STARTED")
    target.name = "绩效项目"
    target.settings = {"flow_settings": {"node_settings": {}, "node_times": {"manager-review": {"start_at": "2026-09-20T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"}}}}
    node = SimpleNamespace(id=10, project_id=1, node_id="manager-review", node_type="evaluation", node_order=1, name="上级评估", config={"time": {"start_at": "2026-09-20T00:00:00Z"}, "template": {"executor_types": ["DIRECT_MANAGER"]}})
    cycle = SimpleNamespace(id=1, cycle_ref=target.cycle_ref, name="周期", start_at=Clock(2026, 9, 1, tzinfo=UTC), end_at=Clock(2026, 10, 1, tzinfo=UTC))
    task = SimpleNamespace(id=20, project_id=1, node_snapshot_id=10, handler_ref="E001", task_kind="evaluation", submitted_at=None, available_at=Clock(2026, 9, 20, tzinfo=UTC), due_at=Clock(2026, 9, 30, tzinfo=UTC))
    access = _frontend_access(cycles=[cycle], review_projects=[(target, cycle)], workbench_projects=[(target, cycle)], visible={1: {10}}, tasks={1: {20}})
    async def resolve(_db, _context):
        return access
    monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)

    class Db:
        def __init__(self):
            self.calls = 0

        async def scalar(self, _query):
            return 20

        async def get(self, model, identity):
            return target if model is PerformanceProject and identity == 1 else None

        async def execute(self, query):
            from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot
            model = query.column_descriptions[0].get("entity")
            if model is PerformanceProjectNodeSnapshot:
                rows = [node]
            elif model is PerformanceNodeTask:
                rows = [task]
            else:
                rows = []
            return SimpleNamespace(all=lambda: rows, scalars=lambda: SimpleNamespace(all=lambda: rows))

        def add(self, _record):
            pass

        async def commit(self):
            pass

        async def refresh(self, _project):
            pass

    db = Db()
    db.calls = 1
    old = await projects_router.review_overview(1, context("performance.cycles.manage"), db)
    assert old["categories"][0]["nodes"][0]["status"] == "not_started"
    await PerformanceProjectService(db).update_project(target, {"flow_settings": {"node_settings": {}, "node_times": {"manager-review": {"start_at": "2026-09-16T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"}}}}, actor_type="PORTAL_USER", actor_id=1)
    db.calls = 1
    current = await projects_router.review_overview(1, context("performance.cycles.manage"), db)
    review_node = current["categories"][0]["nodes"][0]
    assert (review_node["status"], review_node["start_at"]) == ("pending", "2026-09-16T00:00:00Z")
    db.calls = 1
    timeline = await projects_router.workbench_timeline(1, context("performance.cycles.manage"), db)
    assert (timeline[0]["status"], timeline[0]["start_at"]) == ("in_progress", "2026-09-16T00:00:00Z")
    assert node.config["time"]["start_at"] == "2026-09-20T00:00:00Z"
    assert task.available_at == Clock(2026, 9, 16, tzinfo=UTC)
    assert task.due_at == Clock(2026, 9, 30, tzinfo=UTC)

@pytest.mark.asyncio
async def test_self_summary_save_uses_live_project_window_not_frozen_task(monkeypatch):
    from datetime import UTC, datetime
    from fastapi import HTTPException
    from app.performance import projects_router
    from app.performance.models import PerformanceProject

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 9, 17, 12, tzinfo=tz)

    monkeypatch.setattr(projects_router, "datetime", Clock)
    target = SimpleNamespace(settings={"flow_settings": {"node_times": {"summary": {"start_at": "2026-09-20T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"}}}})
    task = SimpleNamespace(project_id=1, available_at=Clock(2026, 9, 20, tzinfo=UTC), due_at=Clock(2026, 9, 30, tzinfo=UTC), submitted_at=None, status="pending", completed_at=None, answers={}, answer_version=1)
    node = SimpleNamespace(node_id="summary", node_type="work_summary", config={"time": {"start_at": "2026-09-20T00:00:00Z"}, "template": {"content": [{"content_id": "summary", "type": "work_summary", "name": "工作总结", "items": [{"id": "work", "label": "总结", "settings": {"required": False}}]}]}})

    async def fake_task(*_args):
        return task, node

    class Db:
        def __init__(self):
            self.commits = 0

        async def get(self, model, identity):
            return target if model is PerformanceProject and identity == 1 else None

        async def commit(self):
            self.commits += 1

    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    async def allow_overdue(*_args):
        return True
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow_overdue)
    db = Db()
    payload = projects_router.SelfSummaryAnswersPayload(answers={"work": "完成"}, version=1)
    with pytest.raises(HTTPException) as exc:
        await projects_router._save_self_summary(1, payload, False, context(), db)
    assert exc.value.status_code == 409
    assert db.commits == 0
    target.settings["flow_settings"]["node_times"]["summary"]["start_at"] = "2026-09-16T00:00:00Z"
    result = await projects_router._save_self_summary(1, payload, False, context(), db)
    assert task.draft_answers["work"] == "完成"
    assert result["answers"] == {}
    assert result["editable"] and result["submit_allowed"]
    assert db.commits == 1
    assert task.available_at == Clock(2026, 9, 20, tzinfo=UTC)
    assert node.config["time"]["start_at"] == "2026-09-20T00:00:00Z"

@pytest.mark.asyncio
async def test_workbench_tasks_and_people_return_live_due_date(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceProject
    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="E001")
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)

    target = SimpleNamespace(id=1, cycle_ref="cycle:one", settings={"flow_settings": {"node_times": {"manager-review": {"start_at": "2026-09-16T00:00:00Z", "end_at": "2026-09-25T00:00:00Z"}}}})
    node = SimpleNamespace(id=10, project_id=1, node_id="manager-review", node_type="evaluation", node_order=1, name="上级评估", config={"time": {"end_at": "2026-10-01T00:00:00Z"}})
    task = SimpleNamespace(id=20, project_id=1, member_snapshot_id=7, target_employee_no="E001", status="pending", available_at=None, due_at=datetime(2026, 10, 1, tzinfo=UTC), handler_ref="M1")
    member = SimpleNamespace(snapshot_id=7, employee_no="E001", display_name="员工甲")

    class Db:
        async def execute(self, query):
            if query.column_descriptions[0].get("entity") is projects_router.PerformanceProjectMemberSnapshot:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []), all=lambda: [])
            if "performance_node_tasks.cycle_ref =" in str(query):
                return SimpleNamespace(all=lambda: [])
            if "performance_project_members" in str(query):
                return SimpleNamespace(all=lambda: [(task, node, member)])
            return SimpleNamespace(all=lambda: [(node, task)])

        async def scalar(self, _query):
            return task

        async def get(self, model, identity):
            return target if model is PerformanceProject and identity == 1 else None

    db = Db()
    summary = await projects_router.workbench_tasks(1, 'pending', context('performance.cycles.manage'), db)
    people = await projects_router.workbench_task_people('manager-review', 1, 'pending', context(), db)
    assert summary[0]['available_at'] == datetime(2026, 9, 16, tzinfo=UTC)
    assert summary[0]['due_at'] == datetime(2026, 9, 25, tzinfo=UTC)
    assert people[0]['due_at'] == datetime(2026, 9, 25, tzinfo=UTC)
    assert task.due_at == datetime(2026, 10, 1, tzinfo=UTC)

@pytest.mark.asyncio
async def test_task_people_returns_dynamic_ratings_from_the_current_task(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProject

    project = SimpleNamespace(id=1, cycle_ref="C1", settings={})
    node = SimpleNamespace(id=10, node_id="manager", node_type="evaluation", config={"template": {"content": [{
        "content_id": "assessment", "type": "rating", "name": "综合评估", "items": [
            {"id": "grade", "kind": "rating", "label": "年度绩效", "options": [{"id": "good", "code": "3星+", "label": "符合预期+", "color": "#d9f5d6"}]},
            {"id": "value", "kind": "rating", "label": "价值贡献", "options": [{"id": "high", "code": "A", "label": "优秀"}]},
        ],
    }]}})
    member = SimpleNamespace(snapshot_id=7, employee_no="E1", display_name="员工")
    task = SimpleNamespace(id=20, project_id=1, member_snapshot_id=7, status="completed", submitted_at=datetime.now(UTC), target_employee_no="E1", available_at=None, due_at=None, answers={"grade": "good", "value": "high"})
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="M1")
    async def rules(*args): return {"leader": []}
    async def role(*args): return "leader"
    async def progress(*args, **kwargs): return {}
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(routes, "load_subject_visibility_rules", rules)
    monkeypatch.setattr(routes, "resolve_subject_visibility_role", role)
    monkeypatch.setattr(routes, "_communication_progress", progress)
    monkeypatch.setattr(routes, "_communication_progress_detail", progress)
    class Db:
        async def get(self, model, key): return project if model is PerformanceProject else None
        async def execute(self, query):
            values = [] if query.column_descriptions[0]["entity"] is routes.PerformanceProjectMemberSnapshot else [(task, node, member)]
            return SimpleNamespace(all=lambda: values)
    result = await routes.workbench_task_people("manager", 1, "all", context(), Db(), None)
    row = result[0]
    assert row["rating_columns"] == [{"key": "rating:grade", "label": "年度绩效"}, {"key": "rating:value", "label": "价值贡献"}]
    assert row["ratings"]["rating:grade"] == {"label": "3星+", "color": "#d9f5d6", "foreground": None}
    assert row["ratings"]["rating:value"]["label"] == "A"
    assert row["rating"] is None
    for sort_key in ("name", "rating:grade", "completion", "status"):
        paged = await routes.workbench_task_people("manager", 1, "all", context(), Db(), None, page=1, page_size=1, sort_by=sort_key, sort_order="asc")
        assert paged["total"] == 1 and paged["items"][0]["employee_no"] == "E1"
        assert len(paged["rating_columns"]) == 2
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as invalid_sort:
        await routes.workbench_task_people("manager", 1, "all", context(), Db(), None, page=1, sort_by="rating:missing")
    assert invalid_sort.value.status_code == 422
    task.submitted_at = None
    task.status = "pending"
    row = (await routes.workbench_task_people("manager", 1, "all", context(), Db(), None))[0]
    assert row["ratings"] == {"rating:grade": None, "rating:value": None}
    task.submitted_at = datetime.now(UTC)
    task.answers = {"grade": "unknown-option"}
    row = (await routes.workbench_task_people("manager", 1, "all", context(), Db(), None))[0]
    assert row["ratings"] == {"rating:grade": None, "rating:value": None}
    task.answers = {"grade": "good", "value": "high"}
    node.config["template"]["content"][0]["items"][1]["settings"] = {"mode": "view"}
    row = (await routes.workbench_task_people("manager", 1, "all", context(), Db(), None))[0]
    assert row["rating_columns"] == [{"key": "rating:grade", "label": "年度绩效"}]
    assert row["rating"] == "3星+"
    node.config["template"]["content"][0]["items"][0]["settings"] = {"mode": "hidden"}
    row = (await routes.workbench_task_people("manager", 1, "all", context(), Db(), None))[0]
    assert row["rating_columns"] == []
    assert row["ratings"] == {}
    assert row["rating"] is None


@pytest.mark.asyncio
async def test_calibration_people_returns_inherited_rating_before_calibration_submission(monkeypatch):
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProject

    project = SimpleNamespace(id=1, cycle_ref="C1", settings={})
    node = SimpleNamespace(id=10, project_id=1, node_id="calibration", node_type="calibration", config={"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "phase-1", "assignments": [{"handler_ref": "M1", "employee_no": "E1"}]}]}, "template": {"content": [{
        "content_id": "assessment", "type": "rating", "name": "综合评估", "items": [
            {"id": "grade", "kind": "rating", "label": "绩效评级", "options": [{"id": "good", "code": "A", "label": "优秀", "color": "#d9f5d6"}]},
        ],
    }]}})
    member = SimpleNamespace(snapshot_id=7, employee_no="E1", display_name="员工")
    task = SimpleNamespace(id=20, project_id=1, cycle_ref="C1", member_snapshot_id=7, node_snapshot_id=10, task_kind="calibration", phase_id="phase-1", handler_ref="M1", status="pending", submitted_at=None, target_employee_no="E1", available_at=None, due_at=None, answers={})
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="M1")
    async def rules(*args): return {"leader": []}
    async def role(*args): return "leader"
    async def progress(*args, **kwargs): return {}
    async def inherited(*args): return {"grade": "good"}
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(routes, "load_subject_visibility_rules", rules)
    monkeypatch.setattr(routes, "resolve_subject_visibility_role", role)
    monkeypatch.setattr(routes, "_communication_progress", progress)
    monkeypatch.setattr(routes, "_communication_progress_detail", progress)
    async def effective(*args, **kwargs): return {"answers": {"grade": "good"}, "calibrated": False, "source_task": None, "source_kind": None, "source_tasks": []}
    async def effective_results(*args, **kwargs):
        return {(7, "E1"): await effective()}
    monkeypatch.setattr(routes, "_effective_project_results", effective_results)
    monkeypatch.setattr(routes, "_calibration_answers", inherited)
    class Db:
        async def get(self, model, key): return project if model is PerformanceProject else None
        async def execute(self, query):
            entity = query.column_descriptions[0]["entity"]
            if entity is routes.PerformanceProjectMemberSnapshot:
                return SimpleNamespace(all=lambda: [])
            values = [node] if entity is routes.PerformanceProjectNodeSnapshot else [task]
            return SimpleNamespace(all=lambda: [(task, node, member)], scalars=lambda: SimpleNamespace(all=lambda: values))
    row = (await routes.workbench_task_people("calibration", 1, "all", context(), Db(), None))[0]
    assert row["rating_columns"] == [{"key": "rating:grade", "label": "绩效评级"}]
    assert row["ratings"]["rating:grade"] == {"label": "A", "color": "#d9f5d6", "foreground": None}
    assert row["rating"] == "A"


@pytest.mark.asyncio
async def test_result_communication_people_use_submitted_final_result_rating_without_calibration(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot

    project = SimpleNamespace(id=1, cycle_ref="cycle:1")
    schema = [{"id": "assessment", "fields": [{"id": "grade", "type": "rating", "label": "绩效评级", "options": [{"id": "good", "code": "A", "label": "优秀", "color": "#d9f5d6"}]}]}]
    final_node = SimpleNamespace(id=10, node_type="evaluation", node_order=1, config={"template": {
        "include_final_result": True, "content": [{"content_id": "assessment", "type": "rating",
        "items": [{"id": "grade", "kind": "rating", "options": schema[0]["fields"][0]["options"]}]}],
    }})
    communication_node = SimpleNamespace(id=20, node_type="result_communication", node_order=2, config={})
    communication_task = SimpleNamespace(member_snapshot_id=7, target_employee_no="E1")
    final_task = SimpleNamespace(id=11, project_id=1, cycle_ref="cycle:1", node_snapshot_id=10,
        task_kind="evaluation", status="completed", member_snapshot_id=7, target_employee_no="E1",
        submitted_at=datetime(2026, 11, 10, tzinfo=UTC), answers={"grade": "good"})
    queries = []
    class Db:
        async def execute(self, query):
            queries.append(query)
            entity = query.column_descriptions[0]["entity"]
            rows = [final_node, communication_node] if entity is PerformanceProjectNodeSnapshot else [final_task]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    monkeypatch.setattr(routes, "_matrix_node_schema", AsyncMock(return_value=schema))
    metadata, values = await routes._communication_final_rating_values(project, [(communication_task, communication_node, SimpleNamespace())], Db())
    assert metadata == [{"key": "rating:grade", "answer_key": "grade", "label": "绩效评级", "options": schema[0]["fields"][0]["options"]}]
    assert values[(7, "E1")]["rating:grade"] == {"label": "A", "color": "#d9f5d6", "foreground": None}
    task_sql = str(queries[1].compile(compile_kwargs={"literal_binds": True}))
    assert "performance_node_tasks.node_snapshot_id IN (10, 20)" in task_sql
    assert "performance_node_tasks.member_snapshot_id IN (7)" in task_sql
    assert "performance_node_tasks.target_employee_no IN ('E1')" in task_sql
    assert "performance_node_tasks.revoked_at IS NULL" in task_sql
    _, filter_values = await routes._communication_final_rating_values(
        project, [(communication_task, communication_node, SimpleNamespace())], Db(), for_filter=True)
    assert filter_values[(7, "E1")]["rating:grade"] == "good"


@pytest.mark.asyncio
@pytest.mark.parametrize("admin_preview", [True, False])
async def test_task_people_preserves_project_node_and_target_scope(monkeypatch, admin_preview):
    from app.performance import projects_router

    monkeypatch.setattr(settings, "APP_ENV", "dev")
    monkeypatch.setattr(settings, "PERFORMANCE_DEV_ADMIN_DEBUG", True)

    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="MANAGER-1")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)

    class Db:
        def __init__(self):
            self.queries = []

        async def scalar(self, query):
            self.queries.append(query)
            return None

        async def execute(self, query):
            self.queries.append(query)
            return SimpleNamespace(all=lambda: [])

        async def get(self, _model, _id):
            return None

    db = Db()
    account = context("performance.cycles.manage") if admin_preview else context()
    result = await projects_router.workbench_task_people("manager-review", 7, "pending", account, db, None)
    assert result == []
    for query in db.queries:
        sql = str(query.compile(compile_kwargs={"literal_binds": True}))
        where = sql.split("WHERE", 1)[1]
        assert "performance_node_tasks.project_id = 7" in where
        assert "performance_project_node_snapshots.project_id = 7" in where
        assert "performance_project_node_snapshots.node_id = 'manager-review'" in where
        assert "performance_node_tasks.status = 'pending'" not in where
        assert "performance_node_tasks.handler_ref = 'MANAGER-1'" in where
    member_sql = str(db.queries[0])
    assert "performance_project_members.snapshot_id = performance_node_tasks.member_snapshot_id" in member_sql
    assert "performance_project_members.employee_no = performance_node_tasks.target_employee_no" in member_sql


@pytest.mark.asyncio
async def test_review_overview_lightweight_reuses_status_and_editability_without_content(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes

    cycle = _pm_cycle(1)
    project = _pm_project(1, "项目一", 1)
    project.settings["flow_settings"] = {"node_times": {"future": {"start_at": "2099-01-01T00:00:00Z"}}}
    completed_node = SimpleNamespace(id=11, node_id="done", node_type="evaluation", name="已完成", config={"template": {"executor_role_code": "assessment.metric_evaluator"}})
    future_node = SimpleNamespace(id=12, node_id="future", node_type="evaluation", name="未来任务", config={"template": {"executor_role_code": "assessment.metric_evaluator"}})
    completed = SimpleNamespace(id=21, node_snapshot_id=11, task_kind="evaluation", status="completed", submitted_at=datetime(2026, 9, 20, tzinfo=UTC), phase_id=None, available_at=None, due_at=None)
    future = SimpleNamespace(id=22, node_snapshot_id=12, task_kind="evaluation", status="pending", submitted_at=None, phase_id=None, available_at=None, due_at=None)
    access = _frontend_access(cycles=[cycle], review_projects=[(project, cycle)], visible={1: {11, 12}}, tasks={1: {21, 22}})
    visible_content = AsyncMock(side_effect=AssertionError("轻量模式不得加载答案/表单"))
    comparison = AsyncMock(side_effect=AssertionError("轻量模式不得计算比较详情"))
    monkeypatch.setattr(routes, "_task_visible_content", visible_content)
    monkeypatch.setattr(routes.comparison_service, "evaluate_task", comparison)
    response = await routes._build_review_overview(
        project, cycle, [routes.project_payload(project, cycle)], access, [completed_node, future_node],
        [completed, future], None, None, context(), SimpleNamespace(), include_content=False,
        overdue_policy=(cycle, SimpleNamespace(overdue_single_submission_enabled=True, cycle_overdue_submission_override_enabled=False)),
    )
    menu_nodes = [node for category in response["categories"] for node in category["nodes"]]
    assert [(node["node_id"], node["status"]) for node in menu_nodes] == [("done", "completed"), ("future", "not_started")]
    assert all("form_schema" not in node and "answers" not in node and "comparison" not in node and "reviewer_360" not in node for node in menu_nodes)
    visible_content.assert_not_awaited()
    comparison.assert_not_awaited()


@pytest.mark.asyncio
async def test_review_navigation_batches_all_project_menus(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes

    cycle = _pm_cycle(1)
    first, second = _pm_project(1, "项目一", 1), _pm_project(2, "项目二", 1)
    first.settings.update({"template_id": 101, "flow_settings": {}})
    second.settings.update({"template_id": 102, "flow_settings": {}})
    first_node = SimpleNamespace(id=11, project_id=1, node_id="review", node_type="evaluation", node_order=1, name="评估", config={"template": {"executor_role_code": "assessment.metric_evaluator"}})
    second_node = SimpleNamespace(id=12, project_id=2, node_id="summary", node_type="work_summary", node_order=1, name="总结", config={})
    first_task = SimpleNamespace(id=21, project_id=1, node_snapshot_id=11, task_kind="evaluation", status="completed", submitted_at=datetime(2026, 9, 20, tzinfo=UTC), phase_id=None, available_at=None, due_at=None)
    second_task = SimpleNamespace(id=22, project_id=2, node_snapshot_id=12, task_kind="work_summary", status="pending", submitted_at=None, phase_id=None, available_at=None, due_at=None)
    workflows = [SimpleNamespace(template_id=101, nodes=[]), SimpleNamespace(template_id=102, nodes=[])]
    templates = [SimpleNamespace(id=101, name="模板一"), SimpleNamespace(id=102, name="模板二")]
    access = _frontend_access(cycles=[cycle], review_projects=[(first, cycle), (second, cycle)], visible={1: {11}, 2: {12}}, tasks={1: {21}, 2: {22}})
    monkeypatch.setattr(routes, "resolve_frontend_access", AsyncMock(return_value=access))
    monkeypatch.setattr(routes, "_task_visible_content", AsyncMock(side_effect=AssertionError("导航不得加载重内容")))
    monkeypatch.setattr(routes.comparison_service, "evaluate_task", AsyncMock(side_effect=AssertionError("导航不得计算比较")))

    class Db:
        def __init__(self): self.queries = []
        async def execute(self, statement):
            self.queries.append(statement)
            sql = str(statement)
            if "performance_project_node_snapshots" in sql:
                values = [first_node, second_node]
            elif "performance_template_workflows" in sql:
                values = workflows
            elif "performance_templates" in sql:
                values = templates
            else:
                values = [first_task, second_task]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
        async def get(self, model, identity):
            assert model is routes.PerformanceOtherSetting and identity == 1
            return SimpleNamespace(overdue_single_submission_enabled=True, cycle_overdue_submission_override_enabled=False)

    db = Db()
    response = await routes.review_navigation(1, context(), db)
    assert [item["project_id"] for item in response["projects"]] == [1, 2]
    assert [(item["active_project"]["project_id"], item["categories"][0]["nodes"][0]["status"]) for item in response["overviews"]] == [(1, "completed"), (2, "pending")]
    assert all("answers" not in item["categories"][0]["nodes"][0] for item in response["overviews"])
    assert len(db.queries) == 4


@pytest.mark.asyncio
async def test_workbench_summary_empty_cycle_and_cycle_scope(monkeypatch):
    from fastapi import HTTPException
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes

    cycle = _pm_cycle(1)
    empty_cycle = _pm_cycle(2)
    project = _pm_project(1, "项目一", 1)
    access = _frontend_access(cycles=[cycle, empty_cycle], workbench_projects=[(project, cycle)])
    monkeypatch.setattr(routes, "resolve_frontend_access", AsyncMock(return_value=access))
    db = SimpleNamespace(execute=AsyncMock(), get=AsyncMock())
    with pytest.raises(HTTPException) as denied:
        await routes.workbench_summary(3, context(), db)
    assert denied.value.status_code == 404 and denied.value.detail == "CYCLE_NOT_FOUND"
    db.execute.assert_not_awaited()
    response = await routes.workbench_summary(2, context(), db)
    assert response == {"projects": [], "snapshots": {}}
    assert db.execute.await_count == 0


@pytest.mark.asyncio
async def test_workbench_summary_batches_projects_timelines_and_task_groups(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes

    cycle = _pm_cycle(1)
    first, second = _pm_project(1, "项目一", 1), _pm_project(2, "项目二", 1)
    first.settings.update({"template_id": 101, "flow_settings": {}})
    second.settings.update({"template_id": 102, "flow_settings": {}})
    first_node = SimpleNamespace(id=11, project_id=1, node_id="review", node_type="evaluation", node_order=1, name="旧名称", config={})
    second_node = SimpleNamespace(id=12, project_id=2, node_id="cal", node_type="calibration", node_order=1, name="校准", config={})
    pending = SimpleNamespace(id=21, project_id=1, status="pending", submitted_at=None, task_kind="evaluation", phase_id=None, available_at=None, due_at=None)
    completed = SimpleNamespace(id=22, project_id=2, status="completed", submitted_at=datetime(2026, 9, 20, tzinfo=UTC), task_kind="calibration", phase_id=None, available_at=None, due_at=None)
    workflows = [SimpleNamespace(template_id=101, nodes=[{"node_id": "review", "name": "上级评估"}]), SimpleNamespace(template_id=102, nodes=[])]
    access = _frontend_access(cycles=[cycle], workbench_projects=[(first, cycle), (second, cycle)])
    monkeypatch.setattr(routes, "resolve_frontend_access", AsyncMock(return_value=access))

    class Db:
        def __init__(self): self.queries = []
        async def execute(self, statement):
            self.queries.append(statement)
            sql = str(statement)
            if "performance_audit_events" in sql:
                return SimpleNamespace(all=lambda: [])
            if "performance_result_openings" in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [1]))
            if "performance_template_workflows" in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: workflows))
            if "performance_project_node_snapshots" in sql and "performance_node_tasks" not in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [first_node, second_node]))
            return SimpleNamespace(all=lambda: [(first_node, pending), (second_node, completed)])

    db = Db()
    response = await routes.workbench_summary(1, context(), db)
    assert [item["project_id"] for item in response["projects"]] == [1, 2]
    assert response["projects"][0]["result_published"] and not response["projects"][1]["result_published"]
    assert response["snapshots"]["1"]["timeline"][0]["node_name"] == "上级评估"
    assert response["snapshots"]["1"]["pending"][0]["task_id"] == 21
    assert response["snapshots"]["2"]["completed"][0]["task_id"] == 22
    task_query = next(query for query in db.queries if "performance_node_tasks" in str(query))
    task_sql = str(task_query.compile(compile_kwargs={"literal_binds": True}))
    assert "performance_node_task_authorizations" in task_sql and "TRANSFER" in task_sql
    assert len(db.queries) == 5


@pytest.mark.asyncio
async def test_batch_navigation_http_requires_positive_cycle_id(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes

    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: SimpleNamespace()
    app.dependency_overrides[routes.get_performance_access_context] = lambda: context()
    monkeypatch.setattr(routes, "resolve_frontend_access", AsyncMock(return_value=_frontend_access(cycles=[_pm_cycle(1)])))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for path in ["/api/v1/performance/workbench/summary", "/api/v1/performance/review/navigation"]:
            assert (await client.get(path)).status_code == 422
            assert (await client.get(path, params={"cycle_id": 0})).status_code == 422
            response = await client.get(path, params={"cycle_id": 1})
            assert response.status_code == 200
            assert response.json()["projects"] == []


@pytest.mark.asyncio
async def test_workbench_task_groups_keep_pending_future_and_calibration_semantics():
    from datetime import UTC, datetime
    from app.performance import projects_router as routes

    project = SimpleNamespace(id=1, settings={"flow_settings": {"node_times": {"future": {"start_at": "2099-01-01T00:00:00Z"}}}})
    open_node = SimpleNamespace(id=10, project_id=1, node_id="open", node_type="evaluation", node_order=1, name="评估", config={})
    future_node = SimpleNamespace(id=11, project_id=1, node_id="future", node_type="work_summary", node_order=2, name="未来总结", config={})
    calibration_node = SimpleNamespace(id=12, project_id=1, node_id="cal", node_type="calibration", node_order=3, name="校准", config={})
    open_task = SimpleNamespace(id=20, project_id=1, status="pending", submitted_at=None, task_kind="evaluation", phase_id=None, available_at=None, due_at=None)
    future_task = SimpleNamespace(id=21, project_id=1, status="pending", submitted_at=None, task_kind="work_summary", phase_id=None, available_at=None, due_at=None)
    complete_task = SimpleNamespace(id=22, project_id=1, status="completed", submitted_at=datetime(2026, 9, 20, tzinfo=UTC), task_kind="calibration", phase_id=None, available_at=None, due_at=None, calibration_completed_at=datetime(2026, 9, 20, tzinfo=UTC), calibration_rule_completions=None)
    rows = [(open_node, open_task), (future_node, future_task), (calibration_node, complete_task)]
    now = datetime(2026, 9, 20, tzinfo=UTC)
    pending = routes._workbench_task_groups(rows, "pending", {1: project}, {}, now)
    completed = routes._workbench_task_groups(rows, "completed", {1: project}, {}, now)
    assert [item["node_id"] for item in pending] == ["open"]
    assert [item["node_id"] for item in completed] == ["cal"]
    assert completed[0]["completed_count"] == 1


@pytest.mark.asyncio
async def test_workbench_projects_uses_employee_identity_and_member_visibility(monkeypatch):
    from app.performance import projects_router

    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="E001")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    rows = [(_pm_project(1, "项目一", 1), _pm_cycle(1, "周期一"))]

    class Db:
        statement = None

        async def scalar(self, statement):
            raise AssertionError("结果开通状态应批量查询")

        async def execute(self, statement):
            self.statement = statement
            if "performance_result_openings" in str(statement):
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            return SimpleNamespace(all=lambda: [])

    db = Db()
    access = _frontend_access(cycles=[_pm_cycle(1, "周期一")], workbench_projects=rows)
    async def resolve(_db, _context):
        return access
    monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)
    result = await projects_router.workbench_projects(None, 1, 20, context(), db)
    assert result[0]["project_id"] == 1
    assert result[0]["project_started_at"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("keyword,page,page_size,cycle_id,expected_ids", [
    (None, 1, 20, None, [1, 9, 5]),
    (None, 2, 1, None, [9]),
    ("无审计", 1, 20, None, [5]),
    (None, 1, 20, 1, [1, 9]),
    (None, 1, 20, 2, [5]),
    ("不存在", 1, 20, None, []),
    (None, 4, 1, None, []),
])
async def test_workbench_projects_first_started_audit_contract(monkeypatch, keyword, page, page_size, cycle_id, expected_ids):
    from unittest.mock import AsyncMock
    from sqlalchemy import create_engine, text
    from app.performance import projects_router

    first_cycle, second_cycle = _pm_cycle(1), _pm_cycle(2)
    projects = [_pm_project(1, "晚启动", 1), _pm_project(9, "早启动", 1), _pm_project(5, "无审计", 2)]
    for project in projects:
        project.created_at = datetime(2026, 1, 1, tzinfo=UTC)
        project.updated_at = datetime(2026, 11, 1, tzinfo=UTC)
    access = _frontend_access(cycles=[first_cycle, second_cycle], workbench_projects=[
        (projects[0], first_cycle), (projects[1], first_cycle), (projects[2], second_cycle),
    ])
    monkeypatch.setattr(projects_router, "resolve_frontend_access", AsyncMock(return_value=access))
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE performance_audit_events (cycle_ref TEXT, subject_ref TEXT, event_type TEXT, subject_type TEXT, event_at DATETIME)"))
            connection.execute(text("CREATE TABLE performance_result_openings (project_id INTEGER, employee_no TEXT)"))
            connection.execute(text("INSERT INTO performance_result_openings VALUES (1, 'E001')"))
            events = [
                ("cycle:1", "project:x:1", "PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_PROJECT", "2026-10-03 00:00:00"),
                ("cycle:1", "project:x:9", "PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_PROJECT", "2026-10-04 00:00:00"),
                ("cycle:1", "project:x:9", "PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_PROJECT", "2026-10-01 00:00:00"),
                ("cycle:2", "project:x:9", "PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_PROJECT", "2026-09-01 00:00:00"),
                ("cycle:1", "project:x:5", "PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_PROJECT", "2026-09-01 00:00:00"),
                ("cycle:1", "project:x:1", "PERFORMANCE_PROJECT_UPDATED", "PERFORMANCE_PROJECT", "2026-09-01 00:00:00"),
                ("cycle:1", "project:x:1", "PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_CYCLE", "2026-09-01 00:00:00"),
                ("cycle:1", "project:hidden", "PERFORMANCE_PROJECT_STARTED", "PERFORMANCE_PROJECT", "2026-08-01 00:00:00"),
            ]
            connection.execute(text("INSERT INTO performance_audit_events VALUES (:cycle, :project, :event, :subject, :at)"), [
                dict(zip(("cycle", "project", "event", "subject", "at"), event)) for event in events
            ])
            audit_queries, opening_queries = [], []

            class Db:
                async def execute(self, statement):
                    if "performance_result_openings" in str(statement):
                        opening_queries.append(statement)
                    else:
                        audit_queries.append(statement)
                    return connection.execute(statement)

                async def scalar(self, statement):
                    raise AssertionError("结果开通状态应批量查询")

            result = await projects_router.workbench_projects(keyword, page, page_size, context(), Db(), cycle_id)
            assert [item["project_id"] for item in result] == expected_ids
            expected_times = {1: "2026-10-03T00:00:00", 9: "2026-10-01T00:00:00", 5: None}
            assert [item["project_started_at"] for item in result] == [expected_times[key] for key in expected_ids]
            assert [item["result_published"] for item in result] == [key == 1 for key in expected_ids]
            assert len(opening_queries) == int(bool(expected_ids))
            assert len(audit_queries) == int(bool(expected_ids))
            if opening_queries:
                opening_sql = str(opening_queries[0].compile(compile_kwargs={"literal_binds": True}))
                assert "performance_result_openings" in opening_sql
                for project in projects:
                    assert (f"project_id = {project.id}" in opening_sql) is (project.id in expected_ids)
            if audit_queries:
                sql = str(audit_queries[0].compile(compile_kwargs={"literal_binds": True}))
                assert "min(performance_audit_events.event_at)" in sql
                assert "project:hidden" not in sql
                for project in projects:
                    assert (f"'{project.project_ref}'" in sql) is (project.id in expected_ids)
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_workbench_projects_rejects_unauthorized_cycle_before_audit_query(monkeypatch):
    from fastapi import HTTPException
    from unittest.mock import AsyncMock
    from app.performance import projects_router

    monkeypatch.setattr(projects_router, "resolve_frontend_access", AsyncMock(return_value=_frontend_access()))
    db = SimpleNamespace(execute=AsyncMock(), scalar=AsyncMock())
    with pytest.raises(HTTPException) as error:
        await projects_router.workbench_projects(None, 1, 20, context(), db, 99)
    assert error.value.status_code == 404 and error.value.detail == "CYCLE_NOT_FOUND"
    db.execute.assert_not_awaited()
    db.scalar.assert_not_awaited()


@pytest.mark.asyncio
async def test_workbench_pending_group_uses_current_handler_task(monkeypatch):
    from app.performance import projects_router

    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="E001")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    node = SimpleNamespace(id=10, project_id=1, node_id="summary", node_type="work_summary", node_order=1, name="工作总结", config={})
    task = SimpleNamespace(id=20, available_at=None, due_at=None)

    class Db:
        async def execute(self, query):
            assert "performance_node_tasks.handler_ref" in str(query)
            return SimpleNamespace(all=lambda: [(node, task)])

        async def get(self, _model, _id):
            return None

    result = await projects_router.workbench_tasks(1, 'pending', context(), Db())
    assert result[0]['task_id'] == 20


@pytest.mark.asyncio
async def test_workbench_pending_excludes_tasks_before_live_project_start(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceProject

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 9, 21, 6, tzinfo=tz)

    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="E001")

    monkeypatch.setattr(projects_router, "datetime", Clock)
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    target = SimpleNamespace(id=1, settings={"flow_settings": {"node_times": {
        "open": {"start_at": "2026-09-20T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"},
        "future": {"start_at": "2026-09-22T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"},
    }}})
    open_node = SimpleNamespace(id=10, project_id=1, node_id="open", node_type="work_summary", node_order=1, name="已开始", config={})
    future_node = SimpleNamespace(id=11, project_id=1, node_id="future", node_type="evaluation", node_order=2, name="未开始", config={})
    open_task = SimpleNamespace(id=20, available_at=None, due_at=None)
    future_task = SimpleNamespace(id=21, available_at=None, due_at=None)

    class Db:
        async def execute(self, _query):
            return SimpleNamespace(all=lambda: [(open_node, open_task), (future_node, future_task)])

        async def get(self, model, identity):
            return target if model is PerformanceProject and identity == 1 else None

    result = await projects_router.workbench_tasks(1, "pending", context(), Db())

    assert [item["node_id"] for item in result] == ["open"]
    assert result[0]["pending_count"] == 1


@pytest.mark.parametrize("start,end", [("not-a-date", "2026-09-30T00:00:00Z"), ("2026-09-20T00:00:00Z", "2026-09-16T00:00:00Z")])
def test_project_time_rejects_invalid_live_schedule(start, end):
    with pytest.raises(ProjectValidationError):
        PerformanceProjectService._validate_flow_settings({"node_settings": {}, "node_times": {"manager-review": {"start_at": start, "end_at": end}}})

async def test_review_project_visibility_uses_semi_joins_for_admin_and_participant(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router

    cycle = _pm_cycle(1)
    target = _pm_project(1, "已启动项目", 1)
    access = _frontend_access(cycles=[cycle], review_projects=[(target, cycle)], visible={1: {11}}, tasks={1: {21}})
    async def resolve(_db, _context):
        return access
    monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)

    class Db:
        calls = 0
        async def get(self, model, identity):
            if model is projects_router.PerformanceProject:
                return target if identity == 1 else None
            return SimpleNamespace(name="模板")
        async def execute(self, query):
            model = query.column_descriptions[0].get("entity")
            if model is projects_router.PerformanceProjectNodeSnapshot:
                self.calls += 1
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            if model is projects_router.PerformanceNodeTask:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            return SimpleNamespace(all=lambda: [])

    response = await projects_router.review_overview(1, context(), Db())
    assert response["active_project"]["project_id"] == 1
    assert response["projects"] == [projects_router.project_payload(target, cycle)]

    with pytest.raises(HTTPException) as denied:
        empty = _frontend_access(cycles=[cycle])
        async def no_project(_db, _context):
            return empty
        monkeypatch.setattr(projects_router, "resolve_frontend_access", no_project)
        await projects_router.review_overview(1, context(), Db())
    assert denied.value.status_code == 404


@pytest.mark.asyncio
async def test_frontend_navigation_uses_selected_related_cycle_and_rejects_unrelated(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router

    cycle_one = _pm_cycle(1, "周期一")
    cycle_two = _pm_cycle(2, "周期二")
    review_project = _pm_project(11, "评估项目", 1)
    manage_project = _pm_project(22, "管理项目", 2)
    access = _frontend_access(
        cycles=[cycle_two, cycle_one],
        review_projects=[(review_project, cycle_one)],
        manage_projects=[(manage_project, cycle_two)],
        manageable={cycle_two.cycle_ref},
    )
    access.management_projects_by_role = {"hrbp": [(manage_project, cycle_two)]}
    async def resolve(_db, _context):
        return access
    monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)

    async def permitted(cycle_id, selected_context, _db):
        if cycle_id == 2 and selected_context.management_role == "hrbp":
            return [(manage_project, None)]
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")

    monkeypatch.setattr("app.performance.management_scope.management_projects", permitted)
    default = await projects_router.frontend_navigation(None, context("performance.cycles.manage"), object())
    assert default["active_cycle"]["cycle_id"] == 2
    assert default["can_manage"] is True
    assert default["management_roles"] == ["hrbp"]
    assert default["can_review"] is False
    assert default["review_projects"] == []

    selected = await projects_router.frontend_navigation(1, context(), object())
    assert selected["can_review"] is True
    assert selected["can_manage"] is False
    assert selected["management_roles"] == []
    assert selected["review_projects"] == [projects_router.project_payload(review_project, cycle_one)]

    with pytest.raises(HTTPException) as denied:
        await projects_router.frontend_navigation(99, context(), object())
    assert (denied.value.status_code, denied.value.detail) == (404, "CYCLE_NOT_FOUND")


@pytest.mark.asyncio
async def test_frontend_navigation_returns_result_view_capabilities(monkeypatch):
    from app.performance import projects_router

    cycle = _pm_cycle(1, "周期")
    access = _frontend_access(cycles=[cycle])
    access.team_result_cycle_refs.add(cycle.cycle_ref)
    access.focus_result_cycle_refs.add(cycle.cycle_ref)
    monkeypatch.setattr(projects_router, "resolve_frontend_access", lambda _db, _context: _async_value(access))
    async def deny_role(*_args, **_kwargs):
        raise projects_router.HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    monkeypatch.setattr("app.performance.management_scope.management_projects", deny_role)
    result = await projects_router.frontend_navigation(1, context(), object())
    assert result["can_review"] is True
    assert result["can_view_team_results"] is True
    assert result["can_view_focus_results"] is True
    assert result["management_roles"] == []


@pytest.mark.parametrize("roles,expected", [
    ({"hrbp": [1]}, ["hrbp"]),
    ({"project_admin": [1]}, ["project_admin"]),
    ({"hrbp": [1], "project_admin": [1]}, ["hrbp", "project_admin"]),
    ({"other": [1]}, []),
])
@pytest.mark.asyncio
async def test_frontend_navigation_management_roles_are_cycle_specific(roles, expected, monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router
    from app.performance.management_scope import management_projects

    cycle = _pm_cycle(1, "周期")
    unrelated_cycle = _pm_cycle(2, "无关周期")
    access = _frontend_access(cycles=[cycle, unrelated_cycle], manageable={cycle.cycle_ref, unrelated_cycle.cycle_ref})
    calls = []

    async def permitted(cycle_id, selected_context, _db, _functions=management_projects.__defaults__[0]):
        role = selected_context.management_role
        calls.append((cycle_id, role))
        if cycle_id == 1 and role in roles:
            return [(SimpleNamespace(id=role), cycle)]
        raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")

    monkeypatch.setattr(projects_router, "resolve_frontend_access", lambda _db, _context: _async_value(access))
    monkeypatch.setattr("app.performance.management_scope.management_projects", permitted)
    result = await projects_router.frontend_navigation(1, context("performance.cycles.manage"), SimpleNamespace())
    assert result["can_manage"] is True
    assert result["management_roles"] == expected
    assert calls == [(1, "hrbp"), (1, "project_admin")]

    other = await projects_router.frontend_navigation(2, context(), object())
    assert other["active_cycle"]["cycle_id"] == 2
    assert other["management_roles"] == []
    access.cycles = []
    empty = await projects_router.frontend_navigation(None, context(), object())
    assert empty["active_cycle"] is None
    assert empty["management_roles"] == []


@pytest.mark.asyncio
async def test_frontend_navigation_management_roles_do_not_follow_other_management_permissions(monkeypatch):
    from app.performance import projects_router

    cycle = _pm_cycle(1, "周期")
    access = _frontend_access(cycles=[cycle], manageable={cycle.cycle_ref})
    monkeypatch.setattr(projects_router, "resolve_frontend_access", lambda _db, _context: _async_value(access))
    async def deny_role(*_args, **_kwargs):
        raise projects_router.HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    monkeypatch.setattr("app.performance.management_scope.management_projects", deny_role)
    result = await projects_router.frontend_navigation(1, context("performance.cycles.manage", "performance.projects.manage"), SimpleNamespace())
    assert result["can_manage"] is True
    assert result["management_roles"] == []




def _async_value(value):
    async def resolve():
        return value
    return resolve()


def test_result_view_focus_group_modes_and_project_binding():
    from app.performance.result_view_scope import focus_group_members_for_project, visible_focus_groups

    groups = [
        SimpleNamespace(id=1, view_permission=0, followee_user_ids=["M1"], tab="semester", employee_nos=["E1"], activity_ids=[], project_ref=None),
        SimpleNamespace(id=2, view_permission=1, followee_user_ids=[], tab="project", employee_nos=["E2"], activity_ids=["11"], project_ref=None),
        SimpleNamespace(id=3, view_permission=2, followee_user_ids=["M1"], tab="semester", employee_nos=["E3"], activity_ids=[], project_ref=None),
        SimpleNamespace(id=4, view_permission=2, followee_user_ids=["OTHER"], tab="semester", employee_nos=["E4"], activity_ids=[], project_ref=None),
        SimpleNamespace(id=5, view_permission=99, followee_user_ids=["M1"], tab="semester", employee_nos=["LEAK"], activity_ids=[], project_ref=None),
    ]
    visible = visible_focus_groups(groups, "M1")
    assert [group.id for group in visible] == [1, 2, 3]
    assert focus_group_members_for_project(visible, SimpleNamespace(id=11, project_ref="P11")) == {"E1", "E2", "E3"}
    assert focus_group_members_for_project(visible, SimpleNamespace(id=12, project_ref="P12")) == {"E1", "E3"}
    assert [group.id for group in visible_focus_groups(groups, "R1")] == [2]
    assert [group.id for group in visible_focus_groups(groups, "OTHER")] == [2, 4]


@pytest.mark.asyncio
async def test_review_overview_explicit_cycle_rejects_cross_project(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router
    from app.performance.models import PerformanceProject

    cycle = _pm_cycle(1)
    allowed = _pm_project(1, "允许项目", 1)
    forbidden = _pm_project(2, "同周期未授权项目", 1)
    access = _frontend_access(cycles=[cycle], review_projects=[(allowed, cycle)], visible={1: {11}}, tasks={1: {21}})
    async def resolve(_db, _context):
        return access
    monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)
    class Db:
        async def get(self, model, identity):
            return forbidden if model is PerformanceProject and identity == 2 else None
    with pytest.raises(HTTPException) as denied:
        await projects_router.review_overview(2, context(), Db(), None, 1)
    assert (denied.value.status_code, denied.value.detail) == (404, "PROJECT_NOT_FOUND")


@pytest.mark.asyncio
@pytest.mark.parametrize("roles_enabled", [True, False])
async def test_frontend_access_resolves_tasks_management_and_cycle_hrbp(roles_enabled):
    from dataclasses import replace
    from app.performance import navigation_service as navigation
    from app.performance.models import (
        PerformanceAuthorizationSnapshotPerson, PerformanceCycle, PerformanceHrbpPermission,
        PerformanceNodeTask, PerformanceProject, PerformanceProjectMember,
        PerformanceProjectNodeSnapshot, PerformanceRole,
    )

    cycles = [_pm_cycle(i) for i in (1, 2, 3)]
    projects = [_pm_project(i, f"项目{i}", i, administrators=["员工一"] if i == 2 else []) for i in (1, 2, 3)]
    projects[0].settings = {"flow_settings": {"node_settings": {"invite": {"invite": {"allow_voluntary_evaluation": True}}}}}
    people = [(SimpleNamespace(employee_no="E001", display_name="员工一", portal_user_id=1), SimpleNamespace(cycle_ref=cycle.cycle_ref)) for cycle in cycles]
    members = [(SimpleNamespace(employee_no="E001", organization_ref="部门一"), SimpleNamespace(id=i, project_id=i)) for i in (1, 2, 3)]
    nodes = [
        SimpleNamespace(id=11, project_id=1, node_id="summary", node_type="work_summary", config={}),
        SimpleNamespace(id=12, project_id=1, node_id="invite", node_type="reviewer_360_invite", config={}),
        SimpleNamespace(id=13, project_id=1, node_id="feedback", node_type="evaluation", config={"template": {"executor_role_code": "assessment.reviewer_360"}}),
        SimpleNamespace(id=14, project_id=1, node_id="manager", node_type="evaluation", config={"template": {"executor_role_code": "assessment.line_manager"}}),
        SimpleNamespace(id=15, project_id=1, node_id="appeal", node_type="result_reconsideration", config={}),
    ]
    tasks = [SimpleNamespace(id=21, project_id=1, cycle_ref="cycle:1", node_snapshot_id=11, handler_ref="E001", status="pending")]
    roles = [SimpleNamespace(code=code, is_active=roles_enabled, role_type=kind, is_system=True, function_permission_keys=["performance.frontend.progress"]) for code, kind in [
        ("assessment.reviewee", "ASSESSMENT"), ("assessment.reviewer_360", "ASSESSMENT"),
        ("performance.project_admin", "MANAGEMENT"), ("performance.hrbp", "MANAGEMENT"),
    ]]
    permissions = [SimpleNamespace(cycle_ref="cycle:3", hrbp_employee_no="E001", scope=["部门一"], invisible_people=[])]

    class Db:
        async def execute(self, query):
            model = query.column_descriptions[0]["entity"]
            values = {
                PerformanceAuthorizationSnapshotPerson: people,
                PerformanceCycle: cycles, PerformanceProject: projects,
                PerformanceProjectMember: members, PerformanceProjectNodeSnapshot: nodes,
                PerformanceNodeTask: tasks, PerformanceRole: roles,
                PerformanceHrbpPermission: permissions,
            }[model]
            return SimpleNamespace(all=lambda: values, scalars=lambda: SimpleNamespace(all=lambda: values))

    access = await navigation.resolve_frontend_access(Db(), replace(context("performance.cycles.manage"), effective_employee_no="E001"))
    if not roles_enabled:
        assert access.cycles == []
        assert access.review_projects == []
        assert access.manageable_cycle_refs == set()
        return
    assert [cycle.id for cycle in access.cycles] == [3, 2, 1]
    assert access.visible_node_ids_by_project == {1: {11, 13}}
    assert access.task_ids_by_project == {1: {21}}
    assert access.voluntary_node_ids_by_project == {1: {13}}
    assert access.manageable_cycle_refs == {"cycle:2", "cycle:3"}
    assert access.management_scopes == {2: None, 3: {"E001"}}


def test_voluntary_360_requires_enabled_invite_and_reviewer_node():
    from app.performance.navigation_service import _voluntary_360_node_ids
    project = _pm_project(1, "360项目", 1)
    project.settings = {"flow_settings": {"node_settings": {"invite": {"invite": {"allow_voluntary_evaluation": True}}}}}
    nodes = [
        SimpleNamespace(id=10, node_id="invite", node_type="reviewer_360_invite", config={}),
        SimpleNamespace(id=11, node_id="evaluate", node_type="evaluation", config={"template": {"executor_role_code": "assessment.reviewer_360"}}),
        SimpleNamespace(id=12, node_id="manager", node_type="evaluation", config={"template": {"executor_role_code": "assessment.line_manager"}}),
    ]
    assert _voluntary_360_node_ids(project, nodes) == {11}
    project.settings["flow_settings"]["node_settings"]["invite"]["invite"]["allow_voluntary_evaluation"] = False
    assert _voluntary_360_node_ids(project, nodes) == set()


@pytest.mark.asyncio
async def test_workbench_timeline_uses_navigation_management_identity(monkeypatch):
    from app.performance import projects_router
    from app.performance.models import PerformanceProjectNodeSnapshot
    cycle = _pm_cycle(1)
    target = _pm_project(1, "项目", 1)
    access = _frontend_access(cycles=[cycle], manage_projects=[(target, cycle)], workbench_projects=[(target, cycle)], manageable={cycle.cycle_ref})
    async def resolve(_db, _context):
        return access
    monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)
    class Db:
        async def get(self, _model, _identity):
            return None
        async def execute(self, query):
            if query.column_descriptions[0].get("entity") is PerformanceProjectNodeSnapshot:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            raise AssertionError(query)
    assert await projects_router.workbench_timeline(1, context(), Db()) == []


@pytest.mark.asyncio
async def test_project_matrix_uses_submitted_rating_from_final_result_node(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import projects_router

    project = SimpleNamespace(id=7, settings={"template_id": 11}, project_ref="project:matrix", cycle_ref="cycle:matrix")
    members = [
        SimpleNamespace(id=1, snapshot_id=21, employee_no="E001", display_name="员工一", employment_status="在职", position_level="J6"),
        SimpleNamespace(id=2, snapshot_id=21, employee_no="E002", display_name="员工二", employment_status="在职", position_level="J3"),
        SimpleNamespace(id=3, snapshot_id=21, employee_no="E003", display_name="员工三", employment_status="离职", position_level=None),
    ]
    node = SimpleNamespace(
        id=31,
        node_id="manager-review",
        node_order=1,
        node_type="evaluation",
        config={"template": {
            "include_final_result": True,
            "content": [{
                "type": "rating",
                "name": "绩效评级",
                "items": [{"id": "rating-field", "label": "绩效评级"}],
                "options": [
                    {"id": "one", "label": "1星", "color": "#f54a45"},
                    {"id": "five", "label": "5星", "color": "#3370ff"},
                ],
            }],
        }},
    )
    submitted_rating = datetime(2026, 9, 20, tzinfo=UTC)
    tasks = [
        SimpleNamespace(project_id=7, cycle_ref="cycle:matrix", member_snapshot_id=21, task_kind="evaluation", node_snapshot_id=31, target_employee_no="E001", submitted_at=submitted_rating, id=101, answers={"rating-field": "five"}, status="completed"),
        SimpleNamespace(project_id=7, cycle_ref="cycle:matrix", member_snapshot_id=21, task_kind="evaluation", node_snapshot_id=31, target_employee_no="E002", submitted_at=submitted_rating, id=102, answers={}, status="completed"),
        SimpleNamespace(project_id=7, cycle_ref="cycle:matrix", member_snapshot_id=21, task_kind="evaluation", node_snapshot_id=31, target_employee_no="E003", submitted_at=None, id=103, answers={"rating-field": "one"}, status="completed"),
    ]

    class Result:
        def __init__(self, values):
            self.values = values

        def scalars(self):
            return SimpleNamespace(all=lambda: self.values)

    class Db:
        def __init__(self):
            self.calls = 0

        async def execute(self, _statement):
            if _statement.column_descriptions[0]["entity"] is projects_router.PerformanceProjectMemberSnapshot:
                return SimpleNamespace(all=lambda: [])
            self.calls += 1
            return Result([members, [node], tasks][self.calls - 1])

    async def value(result):
        return result

    monkeypatch.setattr(projects_router, "_get_project", lambda *_args: value(project))
    monkeypatch.setattr(projects_router, "_can_manage_project", lambda *_args: True)

    async def no_hrbp_visibility(*_args):
        return set()

    async def trusted_actor(*_args, **_kwargs):
        return SimpleNamespace(actor_ref="ADMIN")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", trusted_actor)
    monkeypatch.setattr(projects_router, "_person_hrbp_invisible_people", no_hrbp_visibility)
    result = await projects_router.project_matrix(7, context("performance.cycles.manage"), Db())

    assert (result.total, result.completed_count, result.pending_count) == (3, 1, 2)
    assert [rating.label for rating in result.ratings] == ["1星", "5星"]
    assert result.completed_rows[0].level == "J6"
    assert result.completed_rows[0].cells["five"].people[0].display_name == "员工一"
    assert [row.level for row in result.completed_rows] == ["J6", "J3", "--"]
    assert result.completed_rows[1].cells["five"].count == 0
    assert result.completed_rows[2].cells["five"].count == 0
    assert [row.level for row in result.pending_rows] == ["J3", "--"]
    assert result.pending_rows[1].cells["pending"].people[0].employment_status == "离职"


def _statistics_node(project_id=1, *, node_id=31, order=1, options=None, final=True):
    return SimpleNamespace(
        id=node_id, project_id=project_id, node_id=f"review-{node_id}", node_order=order,
        node_type="evaluation", config={"template": {
            "include_final_result": final,
            "content": [{
                "type": "rating", "name": "绩效评级",
                "items": [{"id": "rating-field", "label": "绩效评级"}],
                "options": options if options is not None else [
                    {"id": "one", "label": "1星", "color": "#f54a45"},
                    {"id": "five", "label": "5星", "color": "#3370ff"},
                ],
            }],
        }},
    )


def _self_summary_node(project_id=1, *, node_id=32, order=2, options=None):
    return SimpleNamespace(
        id=node_id, project_id=project_id, node_id=f"self-{node_id}", node_order=order,
        node_type="work_summary", config={"template": {
            "include_final_result": False,
            "content": [{
                "type": "rating", "name": "绩效评级",
                "items": [{"id": "rating-field", "label": "绩效评级"}],
                "options": options if options is not None else [
                    {"id": "one", "label": "1星", "color": "#f54a45"},
                    {"id": "five", "label": "5星", "color": "#3370ff"},
                ],
            }],
        }},
    )


def _statistics_member(employee_no, snapshot_id=21, *, display_name=None, position_level="J6", hire_date=None, department=None, department_2=None, department_3=None, department_4=None, department_5=None, company_org=None, bu=None, job_family=None, standard_position=None, direct_supervisor_employee_no=None):
    return SimpleNamespace(
        employee_no=employee_no, snapshot_id=snapshot_id,
        display_name=display_name or f"员工{employee_no}", employment_status="在职",
        position_level=position_level, hire_date=hire_date,
        department=department, department_2=department_2, department_3=department_3,
        department_4=department_4, department_5=department_5,
        company_org=company_org, bu=bu, job_family=job_family, standard_position=standard_position,
        direct_supervisor_employee_no=direct_supervisor_employee_no,
    )


def _statistics_task(employee_no, value="five", *, task_id=101, node_id=31, snapshot_id=21, project_id=1, submitted=True, task_kind="evaluation"):
    from datetime import UTC, datetime
    return SimpleNamespace(
        id=task_id, project_id=project_id, cycle_ref="cycle:1", node_snapshot_id=node_id, member_snapshot_id=snapshot_id,
        task_kind=task_kind,
        target_employee_no=employee_no, answers={"rating-field": value}, status="completed",
        submitted_at=datetime(2026, 9, 20, tzinfo=UTC) if submitted else None,
    )


@pytest.fixture
def statistics_db(monkeypatch):
    from app.performance import projects_router
    from app.performance.models import PerformanceProject, PerformanceProjectMember, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceRole, PerformanceHrbpPermission

    monkeypatch.setattr(settings, "APP_ENV", "prod")
    monkeypatch.setattr(settings, "PERFORMANCE_DEV_ADMIN_DEBUG", False)

    class Db:
        def __init__(self):
            self.cycle = _pm_cycle(1)
            self.history_cycles = []
            self.projects = [_pm_project(1, "项目一", 1, administrators=["管理员"])]
            self.snapshots = {1: 21}
            self.members = [_statistics_member("E001")]
            self.nodes = [_statistics_node()]
            self.tasks = [_statistics_task("E001")]
            self.queries = []
            self.roles = [SimpleNamespace(code=code, is_active=True, role_type="MANAGEMENT", function_permission_keys=["performance.frontend.progress", "performance.frontend.data-view"]) for code in ["performance.project_admin", "performance.hrbp"]]
            self.hrbp_permissions = []

        async def scalar(self, statement):
            self.queries.append(statement)
            params = statement.compile().params
            if "max(performance_project_member_snapshots.id)" in str(statement):
                return self.snapshots.get(params["project_id_1"])
            assert "performance_cycles.id" in str(statement)
            return next((cycle for cycle in [self.cycle, *self.history_cycles] if cycle and cycle.id == params["id_1"]), None)

        async def execute(self, statement):
            self.queries.append(statement)
            params = statement.compile().params
            model = statement.column_descriptions[0]["entity"]
            if model is PerformanceCycle:
                rows = sorted([cycle for cycle in self.history_cycles if cycle.start_at < params["start_at_1"] and cycle.start_at <= params["start_at_2"]], key=lambda cycle: (cycle.start_at, cycle.id), reverse=True)
            elif model is PerformanceRole:
                rows = [item for item in self.roles if item.is_active and item.code in params["code_1"] and item.role_type == params["role_type_1"]]
            elif model is PerformanceHrbpPermission:
                rows = [item for item in self.hrbp_permissions if item.cycle_ref == params["cycle_ref_1"] and item.hrbp_employee_no == params["hrbp_employee_no_1"]]
            elif model is PerformanceProject:
                rows = [item for item in self.projects if item.cycle_ref == params["cycle_ref_1"] and item.status == params["status_1"]]
            elif model is PerformanceProjectMemberSnapshot:
                params = statement.compile().params
                ids = params.get("id_1", [])
                supervisor_nos = params.get("employee_no_1", [])
                if supervisor_nos:
                    # _snapshot_supervisor_names：仅查指定上级的 display_name
                    rows = []
                    for snapshot_id in (ids if isinstance(ids, list) else [ids]):
                        for employee_no in (supervisor_nos if isinstance(supervisor_nos, list) else [supervisor_nos]):
                            display = next((member.display_name for member in self.members if member.employee_no == employee_no), None)
                            if display is None:
                                continue
                            rows.append((snapshot_id, employee_no, display))
                    return SimpleNamespace(all=lambda: rows)
                # _snapshot_team_people：返回全量人员的 display_name + 直属上级
                rows = []
                for snapshot_id in (ids if isinstance(ids, list) else [ids]):
                    for member in self.members:
                        if member.snapshot_id != snapshot_id:
                            continue
                        rows.append((snapshot_id, member.employee_no, member.display_name, getattr(member, "direct_supervisor_employee_no", None)))
                return SimpleNamespace(all=lambda: rows)
            elif model is PerformanceProjectMember:
                snapshot_id = params.get("snapshot_id_1", self.snapshots.get(params.get("project_id_1")))
                rows = [item for item in self.members if item.snapshot_id == snapshot_id]
            elif model is PerformanceProjectNodeSnapshot:
                rows = sorted([item for item in self.nodes if item.project_id == params["project_id_1"] and ("node_type_1" not in params or item.node_type == params["node_type_1"])], key=lambda item: item.node_order)
            elif model is PerformanceNodeTask:
                rows = [item for item in self.tasks if item.project_id == params.get("project_id_1") and item.node_snapshot_id in params.get("node_snapshot_id_1", [])]
                if "member_snapshot_id_1" in params:
                    rows = [item for item in rows if item.member_snapshot_id == params["member_snapshot_id_1"]]
                rows.sort(key=lambda item: item.id)
            else:
                raise AssertionError(str(statement))
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

        async def get(self, model, identity):
            if model is PerformanceOtherPermissionSetting:
                return None  # 全局 HRBP 不可见未配置
            assert model is PerformanceProject
            return next((item for item in self.projects if item.id == identity), None)

    db = Db()

    async def actor(_db, _context, **kwargs):
        return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="MANAGER")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    return db


def _add_report_dimension(db, *, field_id="potential", label="发展潜力", options=None):
    db.nodes[0].config["template"]["content"].append({
        "type": "rating", "name": label, "items": [{"id": field_id, "label": label}],
        "options": options or [{"id": "low", "label": "低"}, {"id": "mid", "label": "中"}, {"id": "high", "label": "高"}],
    })


@pytest.fixture
def report_drilldown(statistics_db, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    db = statistics_db
    schema = {"columns": [{"key": "name", "label": "姓名"}], "allowed_column_keys": ["name"],
              "default_column_keys": ["name"], "locked_column_keys": ["name"], "sort_keys": ["name"]}
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=schema))
    monkeypatch.setattr(routes, "hydrate_project_member_rows", AsyncMock())
    calls = []

    async def rows(project, scope, keyword, sort_by, sort_order, account, session, **kwargs):
        calls.append((project.id, scope, kwargs))
        members = [member for member in db.members if member.snapshot_id == db.snapshots[project.id]
                   and (scope is None or member.employee_no in scope)
                   and (kwargs.get("employee_nos") is None or member.employee_no in kwargs["employee_nos"])
                   and (not keyword or keyword.casefold() in (member.display_name + member.employee_no).casefold())]
        return [routes.ProjectMemberResponse(id=index + 1, root_review_id=index + 100, project_id=project.id,
                    employee_no=member.employee_no, display_name=member.display_name, can_view_detail=True,
                    column_values={"name": member.display_name}) for index, member in enumerate(members)], []

    monkeypatch.setattr(routes, "_project_member_rows", rows)
    monkeypatch.setattr(routes, "_task_authorization_members", AsyncMock(side_effect=AssertionError("no task fallback")))

    async def statistics(**kwargs):
        return await routes.project_management_statistics_members(
            cycle_id=1, dimension=kwargs.pop("dimension", "level"), context=kwargs.pop("context", context("performance.cycles.manage")),
            db=db, result_kind=kwargs.pop("result_kind", None), project_id=kwargs.pop("project_id", None),
            page=kwargs.pop("page", 1), page_size=kwargs.pop("page_size", 50), **kwargs)

    async def comparison(**kwargs):
        return await routes.project_management_comparison_members(
            cycle_id=1, kind=kwargs.pop("kind", "dimension"), x_rating_key=kwargs.pop("x_rating_key", "five"),
            y_rating_key=kwargs.pop("y_rating_key", "high"), context=kwargs.pop("context", context("performance.cycles.manage")),
            db=db, result_kind=kwargs.pop("result_kind", None), project_id=kwargs.pop("project_id", None),
            history_cycle_id=kwargs.pop("history_cycle_id", None), page=kwargs.pop("page", 1), page_size=kwargs.pop("page_size", 50), **kwargs)

    return SimpleNamespace(db=db, routes=routes, statistics=statistics, comparison=comparison, calls=calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("row_key,rating_key,expected", [(None, None, {"E001", "E002"}),
    (None, "five", {"E001"}), ("level:J6", None, {"E001"}), ("level:J7", "one", {"E002"}), ("level:J7", "five", set())])
async def test_report_drilldown_statistics_matches_aggregate(report_drilldown, row_key, rating_key, expected):
    data = report_drilldown
    data.db.members += [_statistics_member("E002", position_level="J7"), _statistics_member("DRAFT")]
    data.db.tasks += [_statistics_task("E002", "one", task_id=102), _statistics_task("DRAFT", submitted=False, task_id=103)]
    result = await data.statistics(row_key=row_key, rating_key=rating_key)
    assert {item.employee_no for item in result.items} == expected
    assert result.total == len(expected)
    assert result.allowed_column_keys == ["name"]
    assert all(item.project_id == 1 and item.root_review_id and item.can_view_detail for item in result.items)


@pytest.mark.asyncio
async def test_report_drilldown_summary_follows_existing_leaf_distribution(report_drilldown):
    data = report_drilldown
    data.db.members[0].company_org = "Company"
    data.db.members.append(_statistics_member("E002", company_org="Company", department="Department"))
    data.db.tasks.append(_statistics_task("E002", task_id=102))
    aggregate = await data.routes.project_management_statistics(1, "department", context("performance.cycles.manage"), data.db)
    assert (await data.statistics(dimension="department")).total == sum(aggregate.distribution.values()) == 1
    assert (await data.statistics(dimension="department", row_key="department:Company")).total == 2


@pytest.mark.asyncio
async def test_report_drilldown_statistics_nondefault_and_opaque_hierarchy(report_drilldown):
    data = report_drilldown
    _add_report_dimension(data.db)
    data.db.tasks[0].answers["potential"] = "high"
    data.db.members[0].company_org = "A/B"
    data.db.members[0].department = "C:D"
    result = await data.statistics(dimension="department", indicator_key="rating:potential", row_key="department:A/B/C:D", rating_key="high")
    assert result.total == 1
    assert (await data.statistics(dimension="department", row_key="department:A/B")).total == 1
    assert (await data.statistics(dimension="tenure", row_key="tenure:3年以上")).total == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs,error", [({"row_key": "J6"}, "INVALID_STATISTICS_ROW_KEY"),
    ({"rating_key": "missing"}, "INVALID_RATING_KEY"), ({"indicator_key": "missing"}, "INVALID_INDICATOR_KEY"),
    ({"sort_by": "secret"}, "INVALID_MEMBER_SORT_KEY")])
async def test_report_drilldown_statistics_invalid_filters(report_drilldown, kwargs, error):
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as raised:
        await report_drilldown.statistics(**kwargs)
    assert (raised.value.status_code, raised.value.detail) == (422, error)


@pytest.mark.asyncio
async def test_report_drilldown_statistics_search_sort_pagination(report_drilldown):
    data = report_drilldown
    for index in range(2, 6):
        data.db.members.append(_statistics_member(f"E00{index}"))
        data.db.tasks.append(_statistics_task(f"E00{index}", task_id=100 + index))
    result = await data.statistics(sort_by="name", sort_order="desc", page=2, page_size=2)
    assert result.total == 5 and [item.employee_no for item in result.items] == ["E003", "E002"]
    assert (await data.statistics(page=4, page_size=2)).items == []
    result = await data.statistics(keyword="E003")
    assert result.total == 1 and result.items[0].employee_no == "E003"


@pytest.mark.asyncio
async def test_report_drilldown_comparison_dimension_and_invalid_axes(report_drilldown):
    from fastapi import HTTPException
    data = report_drilldown
    _add_report_dimension(data.db)
    data.db.tasks[0].answers["potential"] = "high"
    aggregate = await data.routes.project_management_comparison(1, "dimension", context("performance.cycles.manage"), data.db)
    result = await data.comparison()
    assert result.total == aggregate.counts[2][1] == 1
    for kwargs, error in [({"x_key": "missing"}, "INVALID_COMPARISON_KEY"),
                           ({"x_key": "rating:potential", "y_key": "rating:potential"}, "INVALID_COMPARISON_KEY"),
                           ({"x_rating_key": "missing"}, "INVALID_RATING_KEY"),
                           ({"y_rating_key": "missing"}, "INVALID_RATING_KEY")]:
        with pytest.raises(HTTPException) as raised:
            await data.comparison(**kwargs)
        assert (raised.value.status_code, raised.value.detail) == (422, error)


@pytest.mark.asyncio
async def test_report_drilldown_comparison_history_independent_permissions_and_current_location(report_drilldown, monkeypatch):
    from fastapi import HTTPException
    data = report_drilldown
    db = data.db
    db.cycle.start_at = datetime(2026, 9, 1, tzinfo=UTC)
    previous = _pm_cycle(2)
    previous.start_at = datetime(2026, 3, 1, tzinfo=UTC)
    db.history_cycles.append(previous)
    db.projects.append(_pm_project(2, "历史项目", 2, administrators=["管理员"]))
    db.snapshots[2] = 22
    db.nodes.append(_statistics_node(2, node_id=32))
    for employee in ["E001", "CURRENT_HIDDEN", "HISTORY_HIDDEN"]:
        if employee != "E001":
            db.members.append(_statistics_member(employee))
            db.tasks.append(_statistics_task(employee, task_id=200 + len(db.tasks)))
        db.members.append(_statistics_member(employee, 22))
        task = _statistics_task(employee, "one", project_id=2, node_id=32, snapshot_id=22, task_id=300 + len(db.tasks))
        task.cycle_ref = "cycle:2"
        db.tasks.append(task)
    seen = []

    async def scope(account, project, session, feature):
        seen.append((project.id, feature))
        return {"E001", "HISTORY_HIDDEN"} if project.id == 1 else {"E001", "CURRENT_HIDDEN"}

    monkeypatch.setattr(data.routes, "_project_data_scope", scope)
    result = await data.comparison(kind="history", x_rating_key="one", y_rating_key="five", history_cycle_id=2)
    assert result.total == 1 and result.items[0].employee_no == "E001" and result.items[0].project_id == 1
    assert data.calls == [(1, {"E001", "HISTORY_HIDDEN"}, {"employee_nos": {"E001"}, "readonly": False})]
    assert set(seen) == {(1, "performance.frontend.data-view"), (2, "performance.frontend.data-view")}
    with pytest.raises(HTTPException) as raised:
        await data.comparison(kind="history", history_cycle_id=999)
    assert raised.value.detail == "INVALID_HISTORY_CYCLE"


@pytest.mark.asyncio
@pytest.mark.parametrize("result_kind", ["team", "focus"])
async def test_report_drilldown_result_scope_readonly_and_project_selection(report_drilldown, monkeypatch, result_kind):
    from unittest.mock import AsyncMock
    from app.performance import result_view_scope
    data = report_drilldown
    data.db.members.append(_statistics_member("HIDDEN"))
    data.db.tasks.append(_statistics_task("HIDDEN", task_id=102))
    resolver = AsyncMock(return_value=SimpleNamespace(employee_nos={"E001"}, scopes={1: {"E001"}}, projects=data.db.projects))
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", resolver)
    result = await data.statistics(context=context(), result_kind=result_kind, project_id=1)
    assert result.total == 1 and result.items[0].employee_no == "E001"
    assert data.calls == [(1, {"E001"}, {"employee_nos": {"E001"}, "readonly": True})]
    resolver.assert_awaited_once()


@pytest.mark.asyncio
async def test_report_drilldown_denies_data_scope_without_task_fallback(report_drilldown, monkeypatch):
    from fastapi import HTTPException
    from unittest.mock import AsyncMock
    data = report_drilldown
    monkeypatch.setattr(data.routes, "_project_data_scope", AsyncMock(side_effect=HTTPException(403, "PROJECT_DATA_FORBIDDEN")))
    with pytest.raises(HTTPException) as raised:
        await data.statistics()
    assert raised.value.status_code == 404
    data.routes._task_authorization_members.assert_not_awaited()
    assert data.calls == []


@pytest.mark.asyncio
async def test_report_drilldown_self_final_uses_submitted_intersection(report_drilldown):
    data = report_drilldown
    data.db.nodes.append(_self_summary_node(options=[{"id": "self-high", "label": "优秀"}]))
    task = _statistics_task("E001", "self-high", node_id=32, task_id=201)
    data.db.tasks.append(task)
    result = await data.comparison(kind="self-final", x_rating_key="self-high", y_rating_key="five")
    assert result.total == 1
    task.submitted_at = None
    assert (await data.comparison(kind="self-final", x_rating_key="self-high", y_rating_key="five")).total == 0


@pytest.mark.asyncio
async def test_report_drilldown_http_query_validation():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.performance import projects_router as routes
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_performance_access_context] = lambda: context()
    app.dependency_overrides[routes.get_session] = lambda: None
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for path, params in [
            ("statistics", {"cycle_id": 0}), ("statistics", {"dimension": "unknown"}),
            ("statistics", {"page": 0}), ("statistics", {"page_size": 201}),
            ("statistics", {"sort_order": "invalid"}), ("statistics", {"project_id": 0}),
            ("comparison", {"kind": "unknown"}), ("comparison", {"history_cycle_id": 0}),
        ]:
            query = {"cycle_id": 1, **({"kind": "dimension", "x_rating_key": "five", "y_rating_key": "high"} if path == "comparison" else {}), **params}
            response = await client.get(f"/performance/project-management/{path}/members", params=query)
            assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_statistics_selects_all_final_indicators_and_ignores_drafts(statistics_db):
    from app.performance.projects_router import project_management_statistics
    db = statistics_db
    _add_report_dimension(db)
    db.tasks[0].answers["potential"] = "mid"
    db.tasks[0].draft_answers = {"potential": "high"}
    db.members.append(_statistics_member("E002"))
    draft = _statistics_task("E002", task_id=102, submitted=False)
    draft.answers["potential"] = "high"
    db.tasks.append(draft)
    result = await project_management_statistics(1, "level", context("performance.cycles.manage"), db, indicator_key="rating:potential")
    assert [item.key for item in result.indicators] == ["rating:rating-field", "rating:potential"]
    assert (result.indicatorKey, result.indicatorLabel) == ("rating:potential", "发展潜力")
    assert result.distribution == {"low": 0, "mid": 1, "high": 0}
    assert result.totalParticipants == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["statistics", "dimension", "self-final"])
async def test_report_invalid_indicator_rejected(statistics_db, mode):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics, project_management_comparison
    with pytest.raises(HTTPException) as error:
        if mode == "statistics":
            await project_management_statistics(1, "level", context("performance.cycles.manage"), statistics_db, indicator_key="missing")
        else:
            await project_management_comparison(1, mode, context("performance.cycles.manage"), statistics_db, x_key="missing")
    assert error.value.status_code == 422


@pytest.mark.asyncio
async def test_dimension_comparison_rectangular_axes_and_selection_exclusion(statistics_db):
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    _add_report_dimension(db)
    db.tasks[0].answers["potential"] = "low"
    result = await project_management_comparison(1, "dimension", context("performance.cycles.manage"), db)
    assert (result.xKey, result.yKey) == ("rating:rating-field", "rating:potential")
    assert [item.key for item in result.xRatings] == ["one", "five"]
    assert [item.key for item in result.yRatings] == ["low", "mid", "high"]
    assert result.counts == [[0, 1], [0, 0], [0, 0]]
    assert result.total == 1 and result.heatLevels == [[0, 3], [0, 0], [0, 0]]
    assert [item.key for item in result.xOptions] == ["rating:rating-field"]
    assert [item.key for item in result.yOptions] == ["rating:potential"]
    reversed_axes = await project_management_comparison(1, "dimension", context("performance.cycles.manage"), db, x_key="rating:potential", y_key="rating:rating-field")
    assert reversed_axes.counts == [[0, 0, 0], [1, 0, 0]]


@pytest.mark.asyncio
async def test_dimension_comparison_same_axis_rejected_and_schema_empty_retained(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    db.tasks = []
    result = await project_management_comparison(1, "dimension", context("performance.cycles.manage"), db)
    assert result.emptyReason == "INSUFFICIENT_DIMENSIONS" and result.total == 0
    assert result.xKey == "rating:rating-field" and len(result.xRatings) == 2
    with pytest.raises(HTTPException) as error:
        await project_management_comparison(1, "dimension", context("performance.cycles.manage"), db, x_key="rating:rating-field", y_key="rating:rating-field")
    assert error.value.status_code == 422
    _add_report_dimension(db)
    result = await project_management_comparison(1, "dimension", context("performance.cycles.manage"), db)
    assert result.counts == [[0, 0], [0, 0], [0, 0]] and result.emptyReason is None


@pytest.mark.asyncio
async def test_comparison_self_evaluation_role_submission_revocation_and_distinct_ids(statistics_db):
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    node = _self_summary_node(options=[{"id": "s1", "label": "相同"}, {"id": "s2", "label": "相同"}, {"id": "s3", "label": "其他"}])
    node.node_type = "evaluation"
    node.config["template"]["executor_role_code"] = "assessment.reviewee"
    db.nodes.append(node)
    for index, employee in enumerate(["E001", "E002", "E003", "E004", "E005"]):
        if index:
            db.members.append(_statistics_member(employee))
            db.tasks.append(_statistics_task(employee, task_id=200 + index))
        task = _statistics_task(employee, "s2", node_id=32, task_id=300 + index)
        task.handler_ref = employee
        if index == 1:
            task.submitted_at = None
        if index == 2:
            task.revoked_at = datetime(2026, 10, 1, tzinfo=UTC)
        if index == 3:
            task.handler_ref = "MANAGER"
        if index == 4:
            task.status = "in_progress"
        db.tasks.append(task)
    result = await project_management_comparison(1, "self-final", context("performance.cycles.manage"), db)
    assert result.xKey == "self:self-32:rating:rating-field"
    assert [item.key for item in result.xRatings] == ["s1", "s2", "s3"]
    assert result.total == 1 and result.counts == [[0, 0, 0], [0, 1, 0]]
    node.config["template"]["executor_role_code"] = "assessment.line_manager"
    result = await project_management_comparison(1, "self-final", context("performance.cycles.manage"), db)
    assert result.xOptions == [] and result.total == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", ["label", "scale", "overlap"])
async def test_comparison_rejects_cross_project_semantic_scale_and_member_conflicts(statistics_db, conflict):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    db.projects.append(_pm_project(2, "项目二", 1, administrators=["管理员"]))
    db.snapshots[2] = 22
    db.members.append(_statistics_member("E001" if conflict == "overlap" else "E002", 22))
    node = _statistics_node(2, node_id=33)
    if conflict == "label":
        node.config["template"]["content"][0]["items"][0]["label"] = "其他语义"
    if conflict == "scale":
        node.config["template"]["content"][0]["options"].reverse()
    db.nodes.append(node)
    with pytest.raises(HTTPException) as error:
        await project_management_comparison(1, "dimension", context("performance.cycles.manage"), db)
    expected = {"label": "INDICATOR_SEMANTICS_CONFLICT", "scale": "RATING_SCALE_CONFLICT", "overlap": "CYCLE_MEMBER_OVERLAP_UNRESOLVED"}[conflict]
    assert (error.value.status_code, error.value.detail) == (409, expected)


@pytest.mark.asyncio
async def test_comparison_heat_uses_pair_denominator_and_percentage_boundaries(statistics_db):
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    db.nodes.append(_self_summary_node())
    db.members, db.tasks = [], []
    for index in range(15):
        employee = f"E{index:03d}"
        db.members.append(_statistics_member(employee))
        db.tasks.append(_statistics_task(employee, "one" if index < 3 else "five", task_id=100 + index))
        if index < 10:
            db.tasks.append(_statistics_task(employee, "one" if index < 6 else "five", task_id=200 + index, node_id=32))
    result = await project_management_comparison(1, "self-final", context("performance.cycles.manage"), db)
    assert result.total == 10 and result.counts == [[3, 0], [3, 4]]
    assert result.heatLevels == [[1, 0], [1, 2]]


@pytest.mark.asyncio
async def test_comparison_named_role_and_result_scope_are_applied_before_answers(statistics_db, monkeypatch):
    from dataclasses import replace
    from app.performance import projects_router, management_scope, result_view_scope
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    db = statistics_db
    _add_report_dimension(db)
    db.tasks[0].answers["potential"] = "low"
    db.members.append(_statistics_member("HIDDEN"))
    hidden = _statistics_task("HIDDEN", "one", task_id=999)
    hidden.answers["potential"] = "high"
    db.tasks.append(hidden)
    named = AsyncMock(return_value=[(db.projects[0], {"E001"})])
    monkeypatch.setattr(management_scope, "management_projects", named)
    account = replace(context("performance.cycles.manage"), management_role="hrbp", management_cycle_id=1)
    result = await projects_router.project_management_comparison(1, "dimension", account, db)
    assert result.total == 1 and result.counts == [[0, 1], [0, 0], [0, 0]]
    assert named.await_args.args[3] == ("performance.frontend.data-view",)
    resolve = AsyncMock(return_value=SimpleNamespace(projects=db.projects, scopes={1: {"E001"}}, employee_nos={"E001"}))
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", resolve)
    result = await projects_router.project_management_comparison(1, "dimension", context(), db, result_kind="team")
    assert result.total == 1
    with pytest.raises(HTTPException) as error:
        await projects_router.project_management_comparison(1, "dimension", account, db, result_kind="team")
    assert error.value.status_code == 422
    named.side_effect = HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    with pytest.raises(HTTPException) as error:
        await projects_router.project_management_comparison(1, "dimension", account, db)
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_history_comparison_scopes_both_cycles_and_pairs_employee_intersection(statistics_db, monkeypatch):
    from app.performance import projects_router
    from fastapi import HTTPException
    db = statistics_db
    db.cycle.start_at = datetime(2026, 9, 1, tzinfo=UTC)
    for cycle_id, start in [(2, "2026-03-01"), (3, "2026-06-01"), (4, "2026-10-01"), (5, "2025-01-01")]:
        cycle = _pm_cycle(cycle_id, f"历史{cycle_id}")
        cycle.start_at = datetime.fromisoformat(start).replace(tzinfo=UTC)
        db.history_cycles.append(cycle)
        db.projects.append(_pm_project(cycle_id, f"项目{cycle_id}", cycle_id, administrators=["管理员"]))
        db.snapshots[cycle_id] = 20 + cycle_id
        db.nodes.append(_statistics_node(cycle_id, node_id=30 + cycle_id))
    db.projects[-1].status = "DRAFT"
    for employee in ["E001", "CURRENT_HIDDEN", "HISTORY_HIDDEN", "HISTORY_ONLY"]:
        db.members.append(_statistics_member(employee, 22))
        task = _statistics_task(employee, "one", project_id=2, node_id=32, snapshot_id=22, task_id=300 + len(db.tasks))
        task.cycle_ref = "cycle:2"
        db.tasks.append(task)
    db.members += [_statistics_member("CURRENT_HIDDEN"), _statistics_member("HISTORY_HIDDEN"), _statistics_member("CURRENT_ONLY")]
    db.tasks += [_statistics_task(employee, "five", task_id=500 + index) for index, employee in enumerate(["CURRENT_HIDDEN", "HISTORY_HIDDEN", "CURRENT_ONLY"])]
    seen = []
    async def scope(account, project, session, feature):
        seen.append((project.cycle_ref, feature))
        if project.cycle_ref == "cycle:3":
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
        return {"E001", "HISTORY_HIDDEN", "CURRENT_ONLY"} if project.cycle_ref == "cycle:1" else {"E001", "CURRENT_HIDDEN", "HISTORY_ONLY"}
    monkeypatch.setattr(projects_router, "_project_data_scope", scope)
    result = await projects_router.project_management_comparison(1, "history", context("performance.cycles.manage"), db)
    assert result.historyCycles == [{"id": 2, "name": "历史2"}]
    assert result.historyCycleId == 2 and result.total == 1
    assert result.counts == [[0, 0], [1, 0]]
    assert ("cycle:1", "performance.frontend.data-view") in seen and ("cycle:2", "performance.frontend.data-view") in seen
    for invalid in [1, 3, 4, 5, 999]:
        with pytest.raises(HTTPException) as error:
            await projects_router.project_management_comparison(1, "history", context("performance.cycles.manage"), db, history_cycle_id=invalid)
        assert (error.value.status_code, error.value.detail) == (422, "INVALID_HISTORY_CYCLE")


@pytest.mark.asyncio
async def test_history_comparison_without_history_keeps_current_schema(statistics_db):
    from app.performance.projects_router import project_management_comparison
    result = await project_management_comparison(1, "history", context("performance.cycles.manage"), statistics_db)
    assert result.emptyReason == "NO_HISTORY" and result.historyCycleId is None
    assert result.yKey == "rating:rating-field" and len(result.yRatings) == 2
    assert result.xOptions == [] and result.counts == [[], []] and result.total == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["self-final", "dimension", "history"])
@pytest.mark.parametrize("empty_state", ["no_snapshot", "no_members", "no_submissions"])
async def test_comparison_empty_population_keeps_frozen_rating_axes(statistics_db, kind, empty_state):
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    if kind == "dimension":
        _add_report_dimension(db)
    elif kind == "self-final":
        db.nodes.append(_self_summary_node(options=[{"id": "self-low", "label": "自评待提升"}, {"id": "self-high", "label": "自评优秀"}, {"id": "self-top", "label": "自评卓越"}]))
    if empty_state == "no_snapshot":
        db.snapshots.clear()
    elif empty_state == "no_members":
        db.members.clear()
    else:
        db.tasks[0].submitted_at = None
    result = await project_management_comparison(1, kind, context("performance.cycles.manage"), db)
    assert result.total == 0
    if kind == "dimension":
        assert [rating.key for rating in result.xRatings] == ["one", "five"]
        assert [rating.key for rating in result.yRatings] == ["low", "mid", "high"]
        assert result.counts == result.heatLevels == [[0, 0], [0, 0], [0, 0]]
    else:
        assert [rating.key for rating in result.yRatings] == ["one", "five"]
        if kind == "self-final":
            assert [rating.key for rating in result.xRatings] == ["self-low", "self-high", "self-top"]
            assert result.counts == result.heatLevels == [[0, 0, 0], [0, 0, 0]]
        else:
            assert result.emptyReason == "NO_HISTORY" and result.xRatings == []
            assert result.counts == result.heatLevels == [[], []]
    if empty_state == "no_snapshot":
        from app.performance.models import PerformanceProjectMember
        assert not any(statement.column_descriptions[0]["entity"] is PerformanceProjectMember for statement in db.queries)


@pytest.mark.asyncio
async def test_comparison_without_self_configuration_keeps_final_axis_without_snapshot(statistics_db):
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    db.snapshots.clear()
    result = await project_management_comparison(1, "self-final", context("performance.cycles.manage"), db)
    assert result.xRatings == result.xOptions == [] and result.xKey is None
    assert [rating.key for rating in result.yRatings] == ["one", "five"]
    assert result.counts == [[], []] and result.total == 0


@pytest.mark.asyncio
async def test_history_comparison_empty_snapshots_keeps_distinct_historical_scale(statistics_db):
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    db.cycle.start_at = datetime(2026, 9, 1, tzinfo=UTC)
    history = _pm_cycle(2, "历史周期")
    history.start_at = datetime(2026, 3, 1, tzinfo=UTC)
    db.history_cycles.append(history)
    db.projects.append(_pm_project(2, "历史项目", 2, administrators=["管理员"]))
    db.nodes.append(_statistics_node(2, node_id=32, options=[{"id": "history-a", "label": "历史A"}, {"id": "history-b", "label": "历史B"}, {"id": "history-c", "label": "历史C"}]))
    db.snapshots.clear()
    result = await project_management_comparison(1, "history", context("performance.cycles.manage"), db)
    assert [rating.key for rating in result.xRatings] == ["history-a", "history-b", "history-c"]
    assert [rating.key for rating in result.yRatings] == ["one", "five"]
    assert result.counts == [[0, 0, 0], [0, 0, 0]] and result.total == 0
    assert result.historyCycleId == 2 and result.emptyReason is None


@pytest.mark.asyncio
async def test_comparison_empty_snapshots_still_reject_conflicting_configured_scales(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_comparison
    db = statistics_db
    db.projects.append(_pm_project(2, "项目二", 1, administrators=["管理员"]))
    db.nodes.append(_statistics_node(2, node_id=33, options=[{"id": "different", "label": "不同档位"}]))
    db.snapshots.clear()
    with pytest.raises(HTTPException) as error:
        await project_management_comparison(1, "dimension", context("performance.cycles.manage"), db)
    assert (error.value.status_code, error.value.detail) == (409, "RATING_SCALE_CONFLICT")


@pytest.mark.asyncio
async def test_new_comparison_http_contract_and_invalid_kind(statistics_db):
    import httpx
    from fastapi import FastAPI
    from app.performance import projects_router
    _add_report_dimension(statistics_db)
    statistics_db.tasks[0].answers["potential"] = "high"
    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_session] = lambda: statistics_db
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/performance/project-management/comparison", params={"cycle_id": 1, "kind": "dimension", "x_key": "rating:potential", "y_key": "rating:rating-field"})
        assert response.status_code == 200
        payload = response.json()
        assert payload["counts"] == [[0, 0, 0], [0, 0, 1]] and payload["total"] == 1
        assert payload["ratings"] == payload["xRatings"]
        assert (await client.get("/api/v1/performance/project-management/comparison", params={"cycle_id": 1, "kind": "unknown"})).status_code == 422


@pytest.mark.asyncio
async def test_level_statistics_uses_real_final_answers_and_flat_zero_rows(statistics_db):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.members += [
        _statistics_member("E002", position_level="J3"),
        _statistics_member("E003", position_level="   "),
        _statistics_member("E004", position_level="专家"),
        _statistics_member("E005", position_level=None),
    ]
    db.tasks += [
        _statistics_task("E002", None, task_id=102),
        _statistics_task("E003", "one", task_id=103, submitted=False),
        _statistics_task("E004", "invalid", task_id=104),
        _statistics_task("E005", "one", task_id=105),
    ]
    result = await project_management_statistics(1, "level", context("performance.projects.manage", refs=("project:x:1",)), db)
    assert result.model_dump() == {
        "source": "api", "dimension": "level", "rowLabel": "岗位职级", "showSummary": True,
        "totalParticipants": 5,
        "indicators": [{"key": "rating:rating-field", "label": "绩效评级"}],
        "indicatorKey": "rating:rating-field", "indicatorLabel": "绩效评级",
        "ratings": [{"key": "one", "label": "1星", "color": "#f54a45"}, {"key": "five", "label": "5星", "color": "#3370ff"}],
        "distribution": {"one": 1, "five": 1},
        "heatLevels": {"one": 3, "five": 3},
        "departments": [
            {"id": "level:J6", "name": "J6", "counts": {"one": 0, "five": 1}, "heatLevels": {"one": 0, "five": 3}, "children": []},
            {"id": "level:J3", "name": "J3", "counts": {"one": 0, "five": 0}, "heatLevels": {"one": 0, "five": 0}, "children": []},
            {"id": "level:专家", "name": "专家", "counts": {"one": 0, "five": 0}, "heatLevels": {"one": 0, "five": 0}, "children": []},
            {"id": "level:--", "name": "--", "counts": {"one": 1, "five": 0}, "heatLevels": {"one": 3, "five": 0}, "children": []},
        ],
    }
    assert sum(result.distribution.values()) == 2 < result.totalParticipants


@pytest.mark.asyncio
async def test_department_statistics_builds_org_path_tree(statistics_db):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.members += [
        _statistics_member("E002", company_org="BU1", department_2="产品部"),
        _statistics_member("E003", company_org="BU1", department_2="产品部"),
        _statistics_member("E004", company_org="BU1", department_2="  "),
        _statistics_member("E005", company_org=None),
    ]
    db.tasks += [
        _statistics_task("E002", "five", task_id=102),
        _statistics_task("E003", None, task_id=103),
        _statistics_task("E004", "one", task_id=104),
        _statistics_task("E005", "one", task_id=105),
    ]
    result = await project_management_statistics(1, "department", context("performance.projects.manage", refs=("project:x:1",)), db)
    assert result.rowLabel == "部门"
    departments = result.departments
    assert [row.name for row in departments] == ["BU1", "--"]
    assert [row.counts for row in departments] == [{"one": 1, "five": 1}, {"one": 1, "five": 1}]
    bu1 = departments[0]
    # E004 空白 department_2 停在该层（BU1 自身计数含其 one），E002 下钻产品部
    assert [child.name for child in bu1.children] == ["产品部"]
    assert bu1.counts == {"one": 1, "five": 1}  # E002 five + E004 one
    assert bu1.children[0].counts == {"one": 0, "five": 1}  # E002 five（E003 无终评不计）
    assert bu1.children[0].children == []
    # E005 无 org -> 顶层 --
    assert departments[1].counts == {"one": 1, "five": 1}


@pytest.mark.asyncio
async def test_team_statistics_builds_supervisor_chain_tree(statistics_db):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    # 上级链：E001 -> M2 -> M1 -> CEO
    for index, (employee, supervisor) in enumerate([("M2", "M1"), ("M1", "CEO"), ("CEO", None)]):
        db.members.append(_statistics_member(employee, display_name=f"上级{index + 1}", direct_supervisor_employee_no=supervisor))
    db.members += [
        _statistics_member("E002", direct_supervisor_employee_no="M2"),
        _statistics_member("E003", direct_supervisor_employee_no="M2"),
        _statistics_member("E004", direct_supervisor_employee_no="SUP2"),
        _statistics_member("E005"),
    ]
    db.tasks += [
        _statistics_task("E002", "five", task_id=102),
        _statistics_task("E003", None, task_id=103),
        _statistics_task("E004", "one", task_id=104),
        _statistics_task("E005", "one", task_id=105),
    ]
    result = await project_management_statistics(1, "team", context("performance.projects.manage", refs=("project:x:1",)), db)
    assert result.rowLabel == "直属上级"
    departments = result.departments
    names = [row.name for row in departments]
    assert names == ["SUP2（未录入）", "上级3", "--"]
    by_name = {row.name: row for row in departments}
    # CEO（上级3）顶层汇总：其下链 M1 -> M2 -> E002 five
    assert by_name["上级3"].counts == {"one": 0, "five": 1}
    assert [child.name for child in by_name["上级3"].children] == ["上级2"]
    assert by_name["上级3"].children[0].counts == {"one": 0, "five": 1}
    assert [child.name for child in by_name["上级3"].children[0].children] == ["上级1"]
    assert by_name["上级3"].children[0].children[0].counts == {"one": 0, "five": 1}
    assert by_name["SUP2（未录入）"].counts == {"one": 1, "five": 0}
    assert by_name["--"].counts == {"one": 1, "five": 1}


@pytest.mark.asyncio
async def test_sequence_statistics_builds_org_path_tree(statistics_db):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.members += [
        _statistics_member("E002", company_org="公司甲", bu="BU1", job_family="技术族", standard_position="后端"),
        _statistics_member("E003", company_org="公司乙", bu="BU1", job_family="技术族", standard_position="后端"),
        _statistics_member("E004", company_org="公司甲", bu="BU2", job_family="设计族", standard_position=None),
        _statistics_member("E005"),
    ]
    db.tasks += [
        _statistics_task("E002", "five", task_id=102),
        _statistics_task("E003", None, task_id=103),
        _statistics_task("E004", "one", task_id=104),
        _statistics_task("E005", "one", task_id=105),
    ]
    result = await project_management_statistics(1, "sequence", context("performance.projects.manage", refs=("project:x:1",)), db)
    assert result.rowLabel == "序列（BU/职位族/职位）"
    departments = result.departments
    assert [row.name for row in departments] == ["BU1", "BU2", "--"]
    bu1 = departments[0]
    assert [child.name for child in bu1.children] == ["技术族"]
    assert bu1.children[0].counts == {"one": 0, "five": 1}  # E002 five（E003 无终评不计）
    assert [child.name for child in bu1.children[0].children] == ["后端"]
    assert bu1.children[0].children[0].counts == {"one": 0, "five": 1}
    bu2 = departments[1]
    assert [child.name for child in bu2.children] == ["设计族"]
    assert bu2.children[0].counts == {"one": 1, "five": 0}  # E004 无 standard_position，职位级不展开
    assert bu2.children[0].children == []
    assert departments[2].counts == {"one": 1, "five": 1}  # E005 无 org -> --


@pytest.mark.asyncio
async def test_self_final_comparison_counts_only_members_with_both_submitted(statistics_db):
    from app.performance.projects_router import project_management_self_final_comparison

    db = statistics_db
    db.nodes += [_self_summary_node()]
    # E001 自评 one + 终评 five；E002 自评 five + 终评 five；E003 自评 one 无终评；E004 无自评 终评 five
    db.members += [
        _statistics_member("E002"),
        _statistics_member("E003"),
        _statistics_member("E004"),
    ]
    db.tasks += [
        _statistics_task("E001", "one", task_id=201, node_id=32),
        _statistics_task("E001", "five", task_id=202),
        _statistics_task("E002", "five", task_id=203, node_id=32),
        _statistics_task("E002", "five", task_id=204),
        _statistics_task("E003", "one", task_id=205, node_id=32),
        _statistics_task("E004", "five", task_id=206),
    ]
    result = await project_management_self_final_comparison(1, context("performance.projects.manage", refs=("project:x:1",)), db)
    assert result.source == "api"
    assert result.total == 2
    keys = [rating.key for rating in result.ratings]
    assert keys == ["one", "five"]
    assert result.counts == [[0, 0], [1, 1]]  # Y=终评，X=自评
    assert result.heatLevels == [[0, 0], [3, 3]]


@pytest.mark.asyncio
async def test_self_final_comparison_heat_levels_thresholds(statistics_db):
    from app.performance.projects_router import project_management_self_final_comparison

    db = statistics_db
    db.nodes += [_self_summary_node()]
    for index in range(30):
        db.members.append(_statistics_member(f"E{index:02d}"))
        db.tasks.append(_statistics_task(f"E{index:02d}", "one", task_id=300 + index, node_id=32))
        db.tasks.append(_statistics_task(f"E{index:02d}", "five", task_id=400 + index))
    result = await project_management_self_final_comparison(1, context("performance.projects.manage", refs=("project:x:1",)), db)
    assert result.total == 30
    assert result.counts[1][0] == 30  # 终评 five × 自评 one
    assert result.heatLevels[1][0] == 3  # 配对人数占比100%


@pytest.mark.asyncio
async def test_self_final_comparison_http_contract(statistics_db):
    import httpx
    from fastapi import FastAPI
    from app.performance import projects_router

    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_session] = lambda: statistics_db
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/performance/project-management/self-final-comparison", params={"cycle_id": 1})
        assert response.status_code == 200
        payload = response.json()
        assert payload["source"] == "api"
        assert "heatLevels" in payload
        assert len(payload["counts"]) == len(payload["yRatings"])
        assert all(len(row) == len(payload["xRatings"]) for row in payload["counts"])


@pytest.mark.asyncio
@pytest.mark.parametrize("account", [context(), context("performance.projects.manage"), context("performance.projects.manage", refs=("project:other",))])
async def test_level_statistics_unselected_project_admin_is_not_visible(statistics_db, account):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics

    statistics_db.projects[0].settings["data_managers"] = ["HRBP"]
    with pytest.raises(HTTPException) as error:
        await project_management_statistics(1, "level", account, statistics_db)
    assert error.value.status_code == 404
    assert not any("performance_project_members" in str(query) for query in statistics_db.queries)


@pytest.mark.asyncio
@pytest.mark.parametrize("preview", [False, True])
async def test_level_statistics_cycle_manager_keeps_overview_visibility(statistics_db, monkeypatch, preview):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics

    statistics_db.projects[0].administrators = ["其他人"]
    monkeypatch.setattr(settings, "APP_ENV", "dev")
    monkeypatch.setattr(settings, "PERFORMANCE_DEV_ADMIN_DEBUG", preview)
    result = await project_management_statistics(1, "level", context("performance.cycles.manage"), statistics_db)
    assert result.totalParticipants == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("cycle_id,visible", [(99, True), (1, False)])
async def test_level_statistics_missing_or_invisible_cycle_is_not_found(statistics_db, cycle_id, visible):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics

    if not visible:
        statistics_db.projects[0].administrators = ["其他人"]
    with pytest.raises(HTTPException) as error:
        await project_management_statistics(cycle_id, "level", context("performance.projects.manage", refs=("project:x:1",)), statistics_db)
    assert (error.value.status_code, error.value.detail) == (404, "CYCLE_NOT_FOUND")


@pytest.mark.asyncio
async def test_level_statistics_only_reads_selected_source_started_projects(statistics_db):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.projects += [
        _pm_project(2, "可见但未授权", 1, administrators=["管理员"]),
        _pm_project(3, "授权但不可见", 1, administrators=["其他人"]),
        _pm_project(4, "草稿", 1, administrators=["管理员"], status="DRAFT"),
        _pm_project(5, "其他周期", 2, administrators=["管理员"]),
    ]
    db.projects[1].settings["data_managers"] = ["HRBP"]
    for project_id in [2, 3, 4, 5]:
        db.snapshots[project_id] = 20 + project_id
        db.members.append(_statistics_member("E001", 20 + project_id))
        db.nodes.append(_statistics_node(project_id, node_id=30 + project_id, options=[{"id": "conflict", "label": "冲突"}]))
    account = context("performance.projects.manage", refs=("project:x:1", "project:x:3", "project:x:4", "project:x:5"))
    result = await project_management_statistics(1, "level", account, db)
    assert result.totalParticipants == 1
    assert result.distribution == {"one": 0, "five": 1}
    snapshot_queries = [query for query in db.queries if "max(performance_project_member_snapshots.id)" in str(query)]
    assert [query.compile().params["project_id_1"] for query in snapshot_queries] == [1]


@pytest.mark.asyncio
async def test_level_statistics_empty_cycle_requires_cycle_management(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics

    statistics_db.projects = []
    result = await project_management_statistics(1, "level", context("performance.cycles.manage"), statistics_db)
    assert result.model_dump() == {
        "source": "api", "dimension": "level", "rowLabel": "岗位职级", "showSummary": True,
        "totalParticipants": 0, "ratings": [], "distribution": {}, "heatLevels": {}, "departments": [],
        "indicators": [], "indicatorKey": None, "indicatorLabel": None,
    }
    with pytest.raises(HTTPException) as error:
        await project_management_statistics(1, "level", context(), statistics_db)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_level_statistics_rejects_cross_project_employee_overlap(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.projects.append(_pm_project(2, "项目二", 1, administrators=["管理员"]))
    db.snapshots[2] = 22
    db.members.append(_statistics_member("E001", 22))
    with pytest.raises(HTTPException) as error:
        await project_management_statistics(1, "level", context("performance.cycles.manage"), db)
    assert (error.value.status_code, error.value.detail) == (409, "CYCLE_MEMBER_OVERLAP_UNRESOLVED")


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", ["id", "label", "color", "code", "order", "empty_label"])
@pytest.mark.parametrize("same_project", [False, True])
async def test_level_statistics_compares_ordered_unmerged_rating_scales(statistics_db, conflict, same_project):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    options = [dict(item) for item in db.nodes[0].config["template"]["content"][0]["options"]]
    if conflict == "order":
        options.reverse()
    elif conflict == "empty_label":
        db.nodes[0].config["template"]["content"][0]["options"][0]["label"] = ""
        options[0]["label"] = options[0]["id"]
    else:
        options[0][conflict] = "different"
    if same_project:
        db.nodes.append(_statistics_node(node_id=32, order=2, options=options))
    else:
        db.projects.append(_pm_project(2, "项目二", 1, administrators=["管理员"]))
        db.snapshots[2] = 22
        db.members.append(_statistics_member("E002", 22))
        db.nodes.append(_statistics_node(2, node_id=32, options=options))
    with pytest.raises(HTTPException) as error:
        await project_management_statistics(1, "level", context("performance.cycles.manage"), db)
    expected = "CALIBRATION_SOURCE_CONFLICT" if same_project else "RATING_SCALE_CONFLICT"
    assert (error.value.status_code, error.value.detail) == (409, expected)


@pytest.mark.asyncio
async def test_rating_code_survives_hydration_and_schema_without_changing_form_label():
    from app.performance.self_summary_service import hydrate_self_summary_template, build_self_summary_schema

    levels = [{"id": "one", "code": "1星", "name": "不合格", "color": "rgb(251, 191, 188)"}]

    class Db:
        async def execute(self, _statement):
            return SimpleNamespace(all=lambda: [(SimpleNamespace(id=101, description="", display_mode="标签样式"), SimpleNamespace(config={"levels": levels}))])

    template = {"content": [{"type": "rating", "items": [{"id": "101", "label": "绩效评级"}]}]}
    hydrated = await hydrate_self_summary_template(template, Db())
    option = build_self_summary_schema(hydrated)[0]["fields"][0]["options"][0]
    assert option == {"id": "one", "code": "1星", "name": "不合格", "label": "不合格", "color": "rgb(251, 191, 188)", "placeholder": "", "required": False}
    assert "options" not in template["content"][0]
    assert levels[0]["name"] == "不合格"


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["one", "不合格", {"label": "不合格"}, {"id": "one"}])
async def test_rating_headers_use_rule_code_color_without_changing_answer_counts(statistics_db, answer):
    from app.performance.projects_router import project_management_statistics, project_matrix

    options = [
        {"id": "one", "code": "1星", "name": "不合格", "color": "rgb(251, 191, 188)"},
        {"id": "five", "code": "5星", "name": "卓越", "color": "rgb(186, 206, 253)"},
    ]
    statistics_db.nodes[0] = _statistics_node(options=options)
    statistics_db.tasks[0].answers = {"rating-field": answer}
    account = context("performance.cycles.manage")
    report = await project_management_statistics(1, "level", account, statistics_db)
    matrix = await project_matrix(1, account, statistics_db)
    expected = [{"key": item["id"], "label": item["code"], "color": item["color"]} for item in options]
    assert [item.model_dump() for item in report.ratings] == expected
    assert [item.model_dump() for item in matrix.ratings] == expected
    assert report.distribution == {"one": 1, "five": 0}
    assert matrix.completed_rows[0].cells["one"].count == 1


@pytest.mark.asyncio
async def test_level_statistics_merges_equal_scales_and_ignores_empty_options(statistics_db):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.projects += [_pm_project(i, f"项目{i}", 1, administrators=["管理员"]) for i in [2, 3]]
    db.snapshots.update({2: 22, 3: 23})
    db.members += [_statistics_member("E002", 22), _statistics_member("E003", 23, position_level="P2")]
    db.nodes += [_statistics_node(2, node_id=32), _statistics_node(3, node_id=33, options=[])]
    db.tasks += [_statistics_task("E002", "one", project_id=2, node_id=32, snapshot_id=22)]
    result = await project_management_statistics(1, "level", context("performance.cycles.manage"), db)
    assert result.totalParticipants == 3
    assert result.distribution == {"one": 1, "five": 1}
    assert [row.counts for row in result.departments] == [{"one": 1, "five": 1}, {"one": 0, "five": 0}]


@pytest.mark.asyncio
async def test_level_statistics_pins_members_and_tasks_to_selected_latest_snapshot(statistics_db):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.members.append(_statistics_member("OLD_ONLY", 20))
    db.tasks.append(_statistics_task("E001", "one", task_id=999, snapshot_id=20))
    result = await project_management_statistics(1, "level", context("performance.cycles.manage"), db)
    assert result.totalParticipants == 1
    assert result.distribution == {"one": 0, "five": 1}
    sql = [str(query.compile(compile_kwargs={"literal_binds": True})) for query in db.queries]
    assert any("max(performance_project_member_snapshots.id)" in query and "performance_project_member_snapshots.project_id = 1" in query for query in sql)
    assert any("performance_project_members.snapshot_id = 21" in query for query in sql)
    task_sql = next(query for query in sql if "FROM performance_node_tasks" in query)
    assert "performance_node_tasks.project_id = 1" in task_sql
    assert "performance_node_tasks.member_snapshot_id = 21" in task_sql
    assert "performance_node_tasks.node_snapshot_id IN (31)" in task_sql


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["snapshot", "members", "nodes", "options"])
async def test_level_statistics_empty_data_keeps_zero_values(statistics_db, missing):
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    if missing == "snapshot":
        db.snapshots = {}
    elif missing == "members":
        db.members = []
    elif missing == "nodes":
        db.nodes = []
    else:
        db.nodes[0].config["template"]["content"][0]["options"] = []
    result = await project_management_statistics(1, "level", context("performance.cycles.manage"), db)
    assert sum(result.distribution.values()) == 0
    assert result.totalParticipants == (0 if missing in {"snapshot", "members"} else 1)
    if missing in {"nodes", "options"}:
        assert result.ratings == []
        assert result.departments[0].counts == {}


@pytest.mark.asyncio
async def test_matrix_and_statistics_reject_conflicting_submitted_final_sources(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import project_management_statistics, project_matrix

    db = statistics_db
    db.nodes.append(_statistics_node(node_id=33, order=3, final=False))
    db.tasks += [
        _statistics_task("E001", "one", task_id=10),
        _statistics_task("E001", "one", node_id=33, task_id=999),
        _statistics_task("NOT_A_MEMBER", "one", task_id=1000),
    ]
    account = context("performance.cycles.manage")
    for call in (
        lambda: project_management_statistics(1, "level", account, db),
        lambda: project_matrix(1, account, db),
    ):
        with pytest.raises(HTTPException) as error:
            await call()
        assert (error.value.status_code, error.value.detail) == (409, "CALIBRATION_SOURCE_CONFLICT")
    db.tasks = [task for task in db.tasks if task.id != 10]
    report = await project_management_statistics(1, "level", account, db)
    matrix = await project_matrix(1, account, db)
    assert report.distribution == {"one": 0, "five": 1}
    assert (matrix.total, matrix.completed_count, matrix.pending_count) == (1, 1, 0)
    assert matrix.completed_rows[0].cells["five"].count == 1
    assert matrix.source == "template_final_result"
    assert matrix.display_modes == ["name", "count"]


@pytest.mark.asyncio
async def test_matrix_rejects_multiple_final_nodes_in_legacy_snapshot(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import project_matrix

    db = statistics_db
    db.nodes.append(_statistics_node(node_id=32, order=2, options=[{"id": "one", "label": "其他标签", "color": "#000000"}]))
    db.tasks.append(_statistics_task("E001", "one", task_id=999, node_id=32, snapshot_id=20))
    with pytest.raises(HTTPException) as error:
        await project_matrix(1, context("performance.cycles.manage"), db)
    assert (error.value.status_code, error.value.detail) == (409, "CALIBRATION_SOURCE_CONFLICT")
    task_query = next(query for query in db.queries if "FROM performance_node_tasks" in str(query))
    assert "member_snapshot_id_1" not in task_query.compile().params


@pytest.mark.asyncio
async def test_matrix_refuses_unscoped_access(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import project_matrix

    statistics_db.projects[0].administrators = ["其他人"]
    with pytest.raises(HTTPException) as error:
        await project_matrix(1, context(), statistics_db)
    assert error.value.status_code == 403
    assert not any("FROM performance_project_members" in str(query) for query in statistics_db.queries)


def test_tenure_bucket_uses_completed_calendar_month_boundaries():
    from datetime import date
    from app.performance.projects_router import _tenure_bucket, _tenure_sort_key

    today = date(2026, 9, 21)
    assert _tenure_bucket(date(2026, 6, 21), today) == "3-6个月（不含6个月）"
    assert _tenure_bucket(date(2026, 3, 21), today) == "6个月-1年（不含1年）"
    assert _tenure_bucket(date(2025, 9, 21), today) == "1-3年内（不含3年）"
    assert _tenure_bucket(date(2023, 9, 20), today) == "3年以上"
    assert _tenure_bucket(date(2026, 8, 1), today) == "入职未满3个月"
    assert _tenure_bucket(None, today) == "入职日期缺失"
    assert sorted(["入职日期缺失", "3年以上", "入职未满3个月"], key=_tenure_sort_key) == ["入职未满3个月", "3年以上", "入职日期缺失"]


@pytest.mark.asyncio
async def test_tenure_statistics_returns_six_flat_rows_and_shared_rating_headers(statistics_db):
    from datetime import date
    from app.performance.projects_router import project_management_statistics

    db = statistics_db
    db.members[0].hire_date = date(2026, 6, 21)
    result = await project_management_statistics(1, "tenure", context("performance.cycles.manage"), db)
    assert result.source == "api"
    assert result.dimension == "tenure"
    assert result.rowLabel == "司龄"
    assert result.showSummary is True
    assert [row.name for row in result.departments] == [
        "入职未满3个月", "3-6个月（不含6个月）", "6个月-1年（不含1年）", "1-3年内（不含3年）", "3年以上", "入职日期缺失",
    ]
    assert all(row.children == [] for row in result.departments)
    assert result.departments[1].counts["five"] == 1


    from app.performance.projects_router import _matrix_level_sort_key

    assert sorted(["--", "专家", "J3", "M10", "A", "P3", "J12"], key=_matrix_level_sort_key) == ["J12", "M10", "J3", "P3", "A", "专家", "--"]


@pytest.mark.asyncio
async def test_level_statistics_http_contract_and_dimension_validation(statistics_db):
    import httpx
    from fastapi import FastAPI
    from app.performance import projects_router

    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_session] = lambda: statistics_db
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        url = "/api/v1/performance/project-management/statistics"
        response = await client.get(url, params={"cycle_id": 1})
        assert response.status_code == 200
        payload = response.json()
        assert payload["source"] == "api"
        assert payload["dimension"] == "level"
        assert payload["distribution"] == {"one": 0, "five": 1}
        assert payload["heatLevels"] == {"one": 0, "five": 3}
        assert set(payload["departments"][0]) == {"id", "name", "counts", "children", "heatLevels"}
        for params in [{}, {"cycle_id": 0}, {"cycle_id": 1, "dimension": "invalid"}]:
            response = await client.get(url, params=params)
            assert response.status_code == 422
        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
        response = await client.get(url, params={"cycle_id": 1})
        assert response.status_code == 200
        statistics_db.projects[0].settings["data_managers"] = []
        response = await client.get(url, params={"cycle_id": 1})
        assert response.status_code == 404
        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
        statistics_db.projects.append(_pm_project(2, "项目二", 1, administrators=["管理员"]))
        statistics_db.snapshots[2] = 22
        statistics_db.members.append(_statistics_member("E001", 22))
        response = await client.get(url, params={"cycle_id": 1})
        assert response.status_code == 409
        assert response.json()["detail"] == "CYCLE_MEMBER_OVERLAP_UNRESOLVED"


def test_review_evaluation_status_waits_for_every_direct_report():
    from datetime import UTC, datetime
    from app.performance.projects_router import _review_tasks_status

    now = datetime(2026, 9, 20, tzinfo=UTC)
    completed = SimpleNamespace(status="completed", submitted_at=now)
    pending = SimpleNamespace(status="pending", submitted_at=None)

    assert _review_tasks_status([completed, pending], "2026-09-01T00:00:00Z", "2026-09-30T00:00:00Z", now) == "pending"
    assert _review_tasks_status([completed, completed], "2026-09-01T00:00:00Z", "2026-09-30T00:00:00Z", now) == "completed"


@pytest.mark.asyncio
async def test_workbench_groups_mixed_direct_report_tasks_until_all_complete(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceProject

    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="MANAGER-1")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    project = SimpleNamespace(id=1, status="STARTED", settings={})
    node = SimpleNamespace(id=10, project_id=1, node_id="manager-review", node_type="evaluation", node_order=1, name="直接上级评估", config={})
    completed = SimpleNamespace(id=20, project_id=1, status="completed", submitted_at=datetime(2026, 9, 20, tzinfo=UTC), available_at=None, due_at=None)
    pending = SimpleNamespace(id=21, project_id=1, status="pending", submitted_at=None, available_at=None, due_at=None)

    class Db:
        def __init__(self):
            self.tasks = [completed, pending]

        async def execute(self, _query):
            return SimpleNamespace(all=lambda: [(node, task) for task in self.tasks])

        async def get(self, model, identity):
            return project if model is PerformanceProject and identity == 1 else None

    db = Db()
    pending_groups = await projects_router.workbench_tasks(1, "pending", context(), db)
    completed_groups = await projects_router.workbench_tasks(1, "completed", context(), db)

    assert [(item["node_id"], item["pending_count"], item["completed_count"]) for item in pending_groups] == [("manager-review", 1, 1)]
    assert completed_groups == []

    pending.status = "completed"
    pending.submitted_at = datetime(2026, 9, 21, tzinfo=UTC)
    completed_groups = await projects_router.workbench_tasks(1, "completed", context(), db)
    assert [(item["node_id"], item["pending_count"], item["completed_count"]) for item in completed_groups] == [("manager-review", 0, 2)]


@pytest.mark.asyncio
async def test_evaluation_member_list_can_return_completed_and_pending_tasks(monkeypatch):
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceProject

    async def actor(_db, _context):
        return SimpleNamespace(actor_ref="MANAGER-1")

    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    project = SimpleNamespace(id=1, cycle_ref="cycle:one", settings={})
    node = SimpleNamespace(id=10, project_id=1, node_id="manager-review", node_type="evaluation", config={"template": {"executor_role_code": "assessment.metric_evaluator"}})
    completed = SimpleNamespace(id=20, project_id=1, status="completed", submitted_at=datetime(2026, 9, 20, tzinfo=UTC), available_at=None, due_at=None, target_employee_no="E001", member_snapshot_id=7)
    pending = SimpleNamespace(id=21, project_id=1, status="pending", submitted_at=None, available_at=None, due_at=None, target_employee_no="E002", member_snapshot_id=7)
    member_a = SimpleNamespace(snapshot_id=7, employee_no="E001", display_name="员工一", job_family="技术", job_category="研发", position_level="P6", hire_date=datetime(2020, 1, 2).date(), company_org="研发中心", organization_ref="研发中心", employee_type="正式员工", employment_status="在职")
    member_b = SimpleNamespace(snapshot_id=7, employee_no="E002", display_name="员工二", job_family="技术", job_category="研发", position_level="P6", hire_date=datetime(2020, 1, 2).date(), company_org="研发中心", organization_ref="研发中心", employee_type="正式员工", employment_status="在职")

    class Db:
        async def execute(self, _query):
            if _query.column_descriptions[0].get("entity") is projects_router.PerformanceProjectMemberSnapshot:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []), all=lambda: [])
            if "performance_node_tasks.cycle_ref =" in str(_query):
                return SimpleNamespace(all=lambda: [])
            return SimpleNamespace(all=lambda: [(completed, node, member_a), (pending, node, member_b)])

        async def get(self, model, identity):
            return project if model is PerformanceProject and identity == 1 else None

    result = await projects_router.workbench_task_people("manager-review", 1, "all", context(), Db())

    assert [(item["employee_no"], item["status"]) for item in result] == [("E001", "completed"), ("E002", "pending")]
    assert [(item["visibility_role"], item["visible_profile_fields"]) for item in result] == [
        ("metric_reviewer", ["department"]),
        ("metric_reviewer", ["department"]),
    ]
    assert [(item["job_sequence"], item["position_level"], item["hire_date"], item["department"]) for item in result] == [
        (None, None, None, "研发中心"),
        (None, None, None, "研发中心"),
    ]

def test_hrbp_scope_matches_snapshot_organization_and_nested_configured_scope():
    from app.performance.projects_router import _organization_in_scope

    assert not _organization_in_scope("集团", ["集团/研发中心"])
    assert _organization_in_scope("集团/研发中心/平台部", ["集团/研发中心"])
    assert not _organization_in_scope("集团/运营中心", ["集团/研发中心"])


@pytest.mark.asyncio
async def test_hrbp_invisible_people_are_loaded_from_cycle_permission():
    from app.performance import projects_router

    class Result:
        def scalars(self):
            return self

        def all(self):
            return [SimpleNamespace(invisible_people=["E002", "E003"])]

    class Db:
        async def execute(self, _statement):
            return Result()

    assert await projects_router._person_hrbp_invisible_people(Db(), "E001", "cycle:1") == {"E002", "E003"}


@pytest.mark.asyncio
async def test_remind_project_tasks_records_only_available_pending_tasks(monkeypatch):
    from app.performance import projects_router

    project = SimpleNamespace(id=3, status="STARTED", cycle_ref="cycle:1", settings={})
    pending = SimpleNamespace(id=11, project_id=3, status="pending", available_at=None, due_at=None, target_employee_no="E001")
    completed = SimpleNamespace(id=12, project_id=3, status="completed", available_at=None, due_at=None, target_employee_no="E002")
    node = SimpleNamespace(node_id="evaluation-1", config={})

    class Result:
        def all(self):
            return [(pending, node), (completed, node)]

    class Db:
        def __init__(self):
            self.events = []
            self.committed = False

        async def get(self, model, _value):
            return project

        async def execute(self, _statement):
            return Result()

        def add(self, value):
            self.events.append(value)

        async def commit(self):
            self.committed = True

    monkeypatch.setattr(projects_router, "_is_admin_preview", lambda _context: True)
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", lambda *_args, **_kwargs: _actor())

    async def run_actor():
        return SimpleNamespace(actor_type="PORTAL_USER", actor_ref="E001")

    def _actor():
        return run_actor()

    db = Db()
    result = await projects_router.remind_project_tasks(
        3,
        projects_router.ReminderTasksPayload(node_id="evaluation-1", task_ids=[11, 11, 12, 99]),
        context(),
        db,
    )

    assert result == {"accepted_task_ids": [11], "skipped_task_ids": [12, 99], "delivery_status": "recorded"}
    assert db.committed
    assert len(db.events) == 1
    assert db.events[0].event_type == "PERFORMANCE_TASK_REMINDER_REQUESTED"


def test_hrbp_scope_only_includes_selected_path_and_descendants():
    from app.performance.projects_router import _organization_in_scope

    assert _organization_in_scope("集团/研发/平台", ["集团/研发"])
    assert _organization_in_scope("集团/研发", ["集团/研发"])
    assert not _organization_in_scope("集团", ["集团/研发"])
    assert not _organization_in_scope("集团/运营/平台", ["集团/研发/平台"])
    assert not _organization_in_scope("平台", ["集团/研发/平台"])


@pytest.mark.asyncio
async def test_department_completion_roots_at_company_org(monkeypatch):
    from app.performance import projects_router as router
    from app.performance.models import PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceResultOpening

    project = SimpleNamespace(id=3, status="STARTED", cycle_ref="cycle:1")
    values = {
        PerformanceProjectMember: [
            SimpleNamespace(employee_no="E1", company_org="集团", department="研发", department_2="平台", department_3=None, department_4=None, department_5=None),
            SimpleNamespace(employee_no="E2", company_org="集团", department="研发", department_2="平台", department_3=None, department_4=None, department_5=None),
            SimpleNamespace(employee_no="E3", company_org="集团", department="销售", department_2=None, department_3=None, department_4=None, department_5=None),
        ],
        PerformanceProjectNodeSnapshot: [
            SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", name="填写工作总结", config={}, node_order=0),
        ],
        PerformanceNodeTask: [
            SimpleNamespace(node_snapshot_id=5, target_employee_no="E1", status="pending"),
            SimpleNamespace(node_snapshot_id=5, target_employee_no="E2", status="completed"),
            SimpleNamespace(node_snapshot_id=5, target_employee_no="E3", status="pending"),
        ],
        PerformanceResultOpening: [],
    }
    class Db:
        async def scalar(self, query): return 10
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))

    async def managed(*args): return [(project, None)]
    monkeypatch.setattr(router, "_managed_completion_projects", managed)

    result = await router.project_management_department_completion(cycle_id=1, context=None, db=Db())
    assert result["columns"][0]["title"] == "填写工作总结"
    assert [row["department"] for row in result["rows"]] == ["集团"]
    assert {row["department"] for row in result["rows"][0]["children"]} == {"研发", "销售"}
    assert result["rows"][0]["children"][0]["children"][0]["department"] == "平台"
    metric = result["rows"][0]["children"][0]["metrics"]["work-summary"]
    assert metric == {"completed_count": 1, "total_count": 2, "completion_rate": 50.0}




@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["team", "focus"])
async def test_result_department_completion_uses_result_scope_and_six_nodes(monkeypatch, kind):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes, result_view_scope
    from app.performance.models import PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceResultOpening

    project = SimpleNamespace(id=3, cycle_ref="C1")
    scope = result_view_scope.ResultViewScope(cycle=SimpleNamespace(id=1), actor_ref="M1", projects=[project], scopes={3: {"DIRECT", "INDIRECT", "UNASSIGNED"}})
    resolver = AsyncMock(return_value=scope)
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", resolver)
    managed = AsyncMock(side_effect=AssertionError("结果视图不能使用管理范围"))
    monkeypatch.setattr(routes, "_managed_completion_projects", managed)
    nodes = [SimpleNamespace(id=index, node_type=node_type, node_id=str(index), name=str(index), config=config)
        for index, (node_type, config) in enumerate([
            ("work_summary", {}), ("evaluation", {"template": {"executor_role_code": "assessment.reviewee"}}),
            ("evaluation", {"template": {"executor_role_code": "assessment.reviewer_360"}}),
            ("evaluation", {"template": {"executor_role_code": "assessment.line_manager"}}),
            ("result_communication", {}), ("result_view", {}), ("calibration", {}), ("result_reconsideration", {}),
        ], 1)]
    values = {
        PerformanceProjectMember: [SimpleNamespace(employee_no=no, company_org="集团" if no != "UNASSIGNED" else None,
            department="研发" if no != "UNASSIGNED" else None, department_2="平台" if no == "INDIRECT" else "隐藏部门" if no == "HIDDEN" else None)
            for no in ("DIRECT", "INDIRECT", "HIDDEN", "UNASSIGNED")],
        PerformanceProjectNodeSnapshot: nodes,
        PerformanceNodeTask: [SimpleNamespace(node_snapshot_id=node.id, target_employee_no=no, status="completed" if no in {"INDIRECT", "HIDDEN"} else "pending")
            for node in nodes for no in ("DIRECT", "INDIRECT", "HIDDEN", "UNASSIGNED")],
        PerformanceResultOpening: ["INDIRECT", "HIDDEN"],
    }
    class Db:
        async def scalar(self, query): return 10
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    db = Db()
    result = await routes.project_management_department_completion(1, context(), db, result_kind=kind)
    assert {column["key"] for column in result["columns"]} == routes._TEAM_COMPLETION_NODE_KEYS
    roots = {row["department"]: row for row in result["rows"]}
    assert set(roots) == {"集团", "未分配部门"}
    assert roots["集团"]["metrics"]["work-summary"] == {"completed_count": 1, "total_count": 2, "completion_rate": 50.0}
    assert roots["集团"]["metrics"]["view-result"]["total_count"] == 2
    assert roots["集团"]["children"][0]["children"][0]["department"] == "平台"
    assert "隐藏部门" not in str(result)
    resolver.assert_awaited_once_with(db, context(), cycle_id=1, kind=kind)
    managed.assert_not_awaited()
    scope.scopes = {3: {"MISSING"}}
    assert (await routes.project_management_department_completion(1, context(), db, result_kind=kind))["rows"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["team", "focus"])
@pytest.mark.parametrize("endpoint", ["department", "members"])
@pytest.mark.parametrize("denial", ["missing_cycle", "empty_scope", "management"])
async def test_result_reads_reject_missing_empty_and_management_scope(monkeypatch, kind, endpoint, denial):
    from dataclasses import replace
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router as routes, result_view_scope

    scope = result_view_scope.ResultViewScope(cycle=None if denial == "missing_cycle" else SimpleNamespace(id=1), actor_ref="M1")
    resolver = AsyncMock(return_value=scope)
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", resolver)
    account = replace(context(), management_role="hrbp") if denial == "management" else context()
    with pytest.raises(HTTPException) as error:
        if endpoint == "department":
            await routes.project_management_department_completion(1, account, object(), result_kind=kind)
        else:
            await routes.result_view_members(kind, 1, None, 1, 50, None, None, account, object())
    expected = {"missing_cycle": (404, "CYCLE_NOT_FOUND"), "empty_scope": (403, "RESULT_VIEW_FORBIDDEN"), "management": (422, "MANAGEMENT_RESULT_SCOPE_CONFLICT")}
    assert (error.value.status_code, error.value.detail) == expected[denial]
    if denial == "management":
        resolver.assert_not_awaited()


@pytest.mark.asyncio
async def test_result_member_schema_and_rows_use_leader_permissions_and_isolated_cache(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import result_view_scope

    data = management_member_data
    data.db.info = {}
    rules = {"leader": ["department"], "hrbp": ["employee_type", "position_level"], "activity_manager": ["employee_type"]}
    monkeypatch.setattr(data.routes, "load_subject_visibility_rules", AsyncMock(return_value=rules))
    monkeypatch.setattr(data.routes, "_previous_published_position_levels", AsyncMock(return_value={}))
    monkeypatch.setattr(data.routes, "hydrate_project_member_rows", AsyncMock())
    for member in data.members:
        member.department, member.employee_type, member.position_level = "研发", "保密类型", "保密职级"
    scope = result_view_scope.ResultViewScope(cycle=SimpleNamespace(id=1), actor_ref="M1", projects=[data.project], scopes={1: {"E1", "E2"}})
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", AsyncMock(return_value=scope))
    data.routes._enable_member_read_reuse(data.db)
    management_schema = await data.routes._management_member_schema(context(), data.db, authorized=[(data.project, {"E1", "E2"})])
    assert "employee_type" in management_schema["allowed_column_keys"] and "department" not in management_schema["allowed_column_keys"]
    page = await data.routes.result_view_members("team", 1, None, 1, 1, "completion", "asc", context(), data.db)
    assert page.total == 2 and len(page.items) == 1
    assert page.columns and page.default_column_keys and page.locked_column_keys == ["name"]
    assert {column["key"] for column in page.columns} == set(page.allowed_column_keys) == set(page.sort_keys)
    assert "department" in page.allowed_column_keys and "employee_type" not in page.allowed_column_keys and "position_level" not in page.allowed_column_keys
    item = page.items[0]
    assert item.department == "研发" and item.employee_type is None and item.position_level is None
    assert item.visible_profile_fields == ["department"]
    assert "employee_type" not in item.column_values and "position_level" not in item.column_values
    assert item.task_id is None and not item.can_authorize and not item.can_remind and item.task_map == []
    for key in ("employee_type", "rating:missing"):
        with pytest.raises(HTTPException) as error:
            await data.routes.result_view_members("team", 1, None, 1, 1, key, "asc", context(), data.db)
        assert (error.value.status_code, error.value.detail) == (422, "INVALID_MEMBER_SORT_KEY")
    empty = await data.routes.result_view_members("team", 1, None, 99, 1, "completion", "asc", context(), data.db)
    assert empty.items == [] and empty.columns == page.columns and empty.sort_keys == page.sort_keys


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["team", "focus"])
@pytest.mark.parametrize("sort_by,sort_order,page", [(None, None, 1), ("name", "asc", 2), ("name", "desc", 1), ("name", "desc", 9), ("completion", "desc", 1), ("rating:p1", "asc", 1)])
async def test_result_member_paging_filters_latest_snapshot_before_enrichment(cycle_adjustment_sqlite, monkeypatch, kind, sort_by, sort_order, page):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes, result_view_scope
    from app.performance.member_columns_service import column_schema

    data = cycle_adjustment_sqlite
    pm, session = data.pm, data.session
    session.connection().connection.driver_connection.create_collation("C", lambda left, right: (left > right) - (left < right))
    session.add(pm.PerformanceProjectMemberSnapshot(id=10, project_id=1, cycle_ref=data.cycle.cycle_ref, snapshot_version=2, source_snapshot_id=100))
    session.add_all([pm.PerformanceProjectMember(id=100 + index, snapshot_id=10 if index < 2 else 2,
        employee_no=no, display_name=name) for index, (no, name) in enumerate([("A", "Zulu"), ("DIRECT", "Beta"), ("INDIRECT", "Alpha")])])
    session.flush()
    scope = result_view_scope.ResultViewScope(cycle=SimpleNamespace(id=1), actor_ref="M1", projects=data.projects, scopes={1: {"A", "DIRECT"}, 2: {"INDIRECT"}})
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", AsyncMock(return_value=scope))
    async def schema(project, *_args, **kwargs):
        assert kwargs["readonly"] is True
        return column_schema([{"key": f"rating:p{project.id}", "label": f"项目{project.id}"}], [])
    monkeypatch.setattr(routes, "_project_member_column_schema", schema)
    monkeypatch.setattr(routes, "hydrate_project_member_rows", AsyncMock())
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(side_effect=AssertionError("不能使用管理权限")))
    enriched = []
    async def rows(project, employee_scope, keyword, _sort_by, _sort_order, _context, _db, *, employee_nos=None, readonly=False):
        assert readonly and employee_scope == scope.scopes[project.id]
        selected = [member for member in session.query(pm.PerformanceProjectMember).all()
            if member.snapshot_id == (10 if project.id == 1 else 2) and member.employee_no in employee_scope
            and (employee_nos is None or member.employee_no in employee_nos) and (not keyword or keyword in member.display_name)]
        enriched.extend(member.employee_no for member in selected)
        return [routes.ProjectMemberResponse(id=member.id, root_review_id=member.id, project_id=project.id, employee_no=member.employee_no,
            display_name=member.display_name, column_values={"completion": "1/1" if member.employee_no == "A" else "0/1",
                "rating:p1": {"label": member.display_name}}) for member in selected], []
    monkeypatch.setattr(routes, "_project_member_rows", rows)
    result = await routes.result_view_members(kind, 1, None, page, 1, sort_by, sort_order, context(), data.db)
    expected = [] if page == 9 else ["A"] if sort_order == "desc" else ["DIRECT"] if page == 2 else ["INDIRECT"]
    assert result.total == 3 and [item.employee_no for item in result.items] == expected
    assert {column.key for column in result.rating_columns} == {"rating:p1", "rating:p2"}
    assert result.columns and result.locked_column_keys == ["name"]
    assert set(enriched) == (set(expected) if sort_by in {None, "name"} else {"A", "DIRECT", "INDIRECT"})
    searched = await routes.result_view_members(kind, 1, "Beta", 1, 1, "name", "asc", context(), data.db)
    assert searched.total == 1 and [item.employee_no for item in searched.items] == ["DIRECT"]
    assert searched.allowed_column_keys == result.allowed_column_keys


@pytest.mark.asyncio
@pytest.mark.parametrize("locked", [False, True])
async def test_evaluator_options_and_counts_use_existing_draft_or_locked_snapshot(monkeypatch, locked):
    from datetime import date
    from app.performance import project_service
    from app.performance.models import PerformanceAuthorizationSnapshotPerson

    rows = [dict(employee_no=f"E{i}", display_name=f"员工{i}", company_org="总部", department="研发",
                 department_2=None, department_3=None, department_4=None, department_5=None,
                 employee_type=kind, hire_date=hire, employment_status="在职", departure_date=None)
            for i, (kind, hire) in enumerate([
                ("正式员工", date(2026, 1, 1)), ("实习生", date(2026, 1, 31)),
                ("正式员工", date(2026, 2, 1)), (None, None),
            ])]
    live_calls = []

    async def roster(_db):
        raise AssertionError("所有周期筛选不得读取实时花名册")

    monkeypatch.setattr(project_service, "_canonical_roster_rows", roster)

    class Db:
        async def scalar(self, _statement):
            return SimpleNamespace(id=7, status="LOCKED" if locked else "DRAFT")

        async def execute(self, statement):
            assert statement.column_descriptions[0]["entity"] is PerformanceAuthorizationSnapshotPerson
            assert statement.compile().params["snapshot_id_1"] == 7
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [SimpleNamespace(**row) for row in rows]))

    service = PerformanceProjectService(Db())
    cycle = SimpleNamespace(cycle_ref="cycle:one", leaver_enabled=False)
    options = await service.evaluator_options(cycle)
    assert options["people"] == [{"value": row["employee_no"], "label": row["display_name"]} for row in rows]
    assert {item["value"] for item in options["employee_types"]} == {"正式员工", "实习生"}
    assert options["hire_date_range"] == {"min": "2026-01-01", "max": "2026-02-01"}
    condition = {"field": "hire_date", "operator": "include", "values": ["2026-01-01", "2026-01-31"]}
    assert await service.evaluator_count(cycle, {"groups": [{"conditions": [condition]}]}) == 2
    assert await service.evaluator_count(cycle, {"groups": [{"conditions": [{**condition, "operator": "exclude"}]}]}) == 1
    for operator, expected in [("before", 1), ("not_before", 2), ("after", 1), ("not_after", 2)]:
        single = {"field": "hire_date", "operator": operator, "values": ["2026-01-31"]}
        assert await service.evaluator_count(cycle, {"groups": [{"conditions": [single]}]}) == expected
    for row in rows:
        row["hire_date"] = None
    assert (await service.evaluator_options(cycle))["hire_date_range"] == {"min": None, "max": None}
    assert live_calls == []




@pytest.mark.asyncio
async def test_evaluator_preview_separates_tasks_report_only_people_and_group_counts(monkeypatch):
    from datetime import date
    from app.performance import projects_router, project_service

    people = [
        SimpleNamespace(employee_no="E1", display_name="员工一", company_org="集团", department="研发", department_2="平台", department_3="后端", department_4=None, department_5=None, direct_supervisor_employee_no="M1", direct_supervisor_source_value="经理", direct_supervisor="经理", hrbp_employee_no=None, employee_type="正式员工", employment_status="在职", job_family="技术", job_category="研发", standard_position="软件工程师", position_level="P6", hire_date=date(2020, 1, 1), departure_date=None),
        SimpleNamespace(employee_no="E2", display_name="员工二", company_org="集团", department="研发", department_2="平台", department_3="前端", department_4=None, department_5=None, direct_supervisor_employee_no="M1", direct_supervisor_source_value="经理", direct_supervisor="经理", hrbp_employee_no=None, employee_type="正式员工", employment_status="离职", job_family="技术", job_category="研发", standard_position="前端工程师", position_level="P5", hire_date=date(2021, 1, 1), departure_date=date(2026, 10, 1)),
        SimpleNamespace(employee_no="E3", display_name="员工三", company_org="集团", department="销售", department_2=None, department_3=None, department_4=None, department_5=None, direct_supervisor_employee_no=None, direct_supervisor_source_value=None, hrbp_employee_no=None, employee_type="正式员工", employment_status="在职", job_family="营销", job_category="销售", standard_position="销售经理", position_level="M3", hire_date=date(2022, 1, 1), departure_date=None),
    ]
    cycle = SimpleNamespace(cycle_ref="cycle:one", leaver_enabled=True, leaver_start_date=date(2026, 9, 1), leaver_end_date=date(2026, 10, 31), leaver_participation_mode="REPORT_ONLY")

    async def get_cycle(*_args):
        return cycle

    async def roster(_db):
        return [vars(person) for person in people]

    monkeypatch.setattr(projects_router, "_get_cycle", get_cycle)
    monkeypatch.setattr(projects_router, "_assert_cycle_project_view", lambda *_args: _resolved(None))
    monkeypatch.setattr(project_service, "_canonical_roster_rows", roster)

    class Db:
        async def scalar(self, _statement):
            return SimpleNamespace(id=7, status="DRAFT")

        async def execute(self, statement):
            from app.performance.models import PerformanceAuthorizationSnapshotPerson
            result = people if statement.column_descriptions[0]["entity"] is PerformanceAuthorizationSnapshotPerson else []
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: result))

    rules = {"groups": [
        {"conditions": [{"field": "department", "operator": "include", "values": ["集团/研发"]}, {"field": "employee_type", "operator": "include", "values": ["正式员工"]}]},
        {"conditions": [{"field": "employee", "operator": "include", "values": ["E3"]}]},
    ]}
    payload = projects_router.EvaluatorPreviewPayload(evaluator_rules=rules)
    summary = await projects_router.evaluator_preview(1, payload, context("performance.cycles.manage"), Db())
    assert summary.model_dump() == {"matched_count": 3, "task_generation_count": 2, "report_count": 3, "report_only_count": 1, "group_counts": [2, 1]}

    page = await projects_router.evaluator_preview_people(1, projects_router.EvaluatorPreviewPayload(evaluator_rules=rules, list_kind="report_only"), 1, 50, None, context("performance.cycles.manage"), Db())
    assert page.total == 1
    assert page.items[0].model_dump() == {
        "employee_no": "E2", "display_name": "员工二", "direct_supervisor": "经理",
        "company_org": "集团", "department": "研发", "department_2": "平台", "department_3": "前端",
        "job_family": "技术", "job_category": "研发", "standard_position": "前端工程师",
        "employment_status": "离职", "live_employment_status": "离职",
        "status": "report_only", "report_only": True,
    }


def test_report_only_leaver_does_not_create_tasks_but_stays_in_member_snapshot():
    from datetime import date
    cycle = SimpleNamespace(leaver_enabled=True, leaver_start_date=date(2026, 10, 1), leaver_end_date=date(2026, 10, 31), leaver_participation_mode="REPORT_ONLY")
    active = SimpleNamespace(employee_no="E1", display_name="员工一", employment_status="在职", departure_date=None, company_org="集团", department="研发", department_2=None, department_3=None, department_4=None, department_5=None, employee_type="正式员工", hire_date=date(2020, 1, 1))
    leaver = SimpleNamespace(employee_no="E2", display_name="员工二", employment_status="离职", departure_date=date(2026, 10, 1), company_org="集团", department="研发", department_2=None, department_3=None, department_4=None, department_5=None, employee_type="正式员工", hire_date=date(2020, 1, 1))
    settings = {"evaluator_rules": {"groups": [{"conditions": [{"field": "department", "operator": "include", "values": ["集团/研发"]}]}]}, "scope_rules": {"groups": []}}
    task_people, report_only = PerformanceProjectService._classify_people([active, leaver], settings, cycle)
    assert [person.employee_no for person in task_people] == ["E1"]
    assert [person.employee_no for person in report_only] == ["E2"]


@pytest.mark.asyncio
async def test_project_hire_date_http_validation_precedes_count_and_denies_permissions(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from app.performance import projects_router

    target = project()
    cycle = SimpleNamespace(cycle_ref="cycle:one")

    async def get_cycle(*_args):
        return cycle

    async def get_project(*_args):
        return target

    async def must_not_count(*_args):
        raise AssertionError("非法日期必须在计数之前返回 422")

    monkeypatch.setattr(projects_router, "_get_cycle", get_cycle)
    monkeypatch.setattr(projects_router, "_get_project", get_project)
    monkeypatch.setattr(PerformanceProjectService, "evaluator_count", must_not_count)
    from unittest.mock import AsyncMock
    db = SimpleNamespace(scalar=get_cycle, rollback=AsyncMock())
    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_session] = lambda: db
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for values in [[], [""], ["2026-02-30"], ["2026-1-01"], ["2026-01-01T00:00:00"], ["2026-01-01", "2026-02-01"]]:
            payload = {"name": "日期筛选", "evaluator_rules": {"groups": [{"conditions": [{"field": "hire_date", "operator": "not_before", "values": values}]}]}}
            for method, url in [(client.post, "/api/v1/performance/cycles/1/projects"), (client.patch, "/api/v1/performance/projects/1")]:
                response = await method(url, json=payload)
                assert response.status_code == 422
                assert response.json()["detail"] == "入职日期条件不合法"
        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
        assert (await client.get("/api/v1/performance/cycles/1/evaluator-options")).status_code == 403
        assert (await client.post("/api/v1/performance/cycles/1/projects", json=payload)).status_code == 403
        assert (await client.patch("/api/v1/performance/projects/1", json=payload)).status_code == 403


@pytest.mark.parametrize("operator,expected", [
    ("before", [True, False, False]), ("not_before", [False, True, True]),
    ("after", [False, False, True]), ("not_after", [True, True, False]),
])
def test_hire_date_comparisons_share_boundaries_and_round_trip(operator, expected):
    from datetime import date
    from app.performance.project_service import _matches_scope_condition, _matches_start_project_condition

    condition = {"field": "hire_date", "operator": operator, "values": ["2026-01-15"]}
    rules = {"groups": [{"conditions": [condition]}]}
    assert PerformanceProjectService._validate_rules(rules) == rules
    _, _, _, saved = PerformanceProjectService._validate_payload({"name": "日期比较", "evaluator_rules": rules})
    target = project()
    target.settings = saved
    assert PerformanceProjectService.serialize(target)["evaluator_rules"] == rules
    for matcher in [_matches_scope_condition, _matches_start_project_condition]:
        assert [matcher({"hire_date": date(2026, 1, day)}, condition) for day in [14, 15, 16]] == expected
        assert matcher({"hire_date": "2026-01-15T00:00:00"}, condition) is expected[1]
        assert not matcher({"hire_date": None}, condition)
        assert not matcher({"hire_date": "invalid"}, condition)
    for values in [[], [""], ["2026-02-30"], ["2026-1-15"], ["2026-01-15T00:00:00"], ["2026-01-01", "2026-02-01"]]:
        with pytest.raises(ProjectValidationError):
            PerformanceProjectService._validate_rules({"groups": [{"conditions": [{**condition, "values": values}]}]})
    with pytest.raises(ProjectValidationError):
        PerformanceProjectService._validate_rules({"groups": [{"conditions": [{**condition, "field": "employee_type"}]}]})


def test_start_project_evaluator_hire_date_condition_uses_inclusive_snapshot_date():
    from datetime import date
    from app.performance.project_service import _matches_start_project_condition

    condition = {"field": "hire_date", "operator": "include", "values": ["2026-01-01", "2026-01-31"]}
    assert _matches_start_project_condition({"hire_date": date(2026, 1, 1)}, condition)
    assert _matches_start_project_condition({"hire_date": date(2026, 1, 31)}, condition)
    assert not _matches_start_project_condition({"hire_date": None}, condition)
    assert not _matches_start_project_condition({"hire_date": date(2026, 2, 1)}, condition)


def test_evaluator_rules_validate_hire_date_ranges_and_match_boundaries():
    from datetime import date
    from app.performance.project_service import _matches_scope_condition

    condition = {"field": "hire_date", "operator": "include", "values": ["2026-01-01", "2026-01-31"]}
    assert _matches_scope_condition({"hire_date": date(2026, 1, 1)}, condition)
    assert _matches_scope_condition({"hire_date": date(2026, 1, 31)}, condition)
    assert not _matches_scope_condition({"hire_date": None}, condition)
    assert not _matches_scope_condition({"hire_date": date(2026, 2, 1)}, condition)
    exclude = {**condition, "operator": "exclude"}
    assert not _matches_scope_condition({"hire_date": date(2026, 1, 15)}, exclude)
    assert _matches_scope_condition({"hire_date": date(2026, 2, 1)}, exclude)


def test_evaluator_rules_reject_invalid_hire_date_values():
    invalid = [
        ["2026-01-01"],
        ["2026-02-01", "2026-01-01"],
        ["2026/01/01", "2026-01-31"],
        ["2026-01-01T00:00:00", "2026-01-31"],
    ]
    for values in invalid:
        with pytest.raises(ProjectValidationError, match="入职日期条件不合法"):
            PerformanceProjectService._validate_rules({"groups": [{"conditions": [{"field": "hire_date", "operator": "include", "values": values}]}]})




@pytest.mark.asyncio
async def test_start_project_filters_locked_snapshot_by_hire_date_before_workflow_validation():
    from datetime import date
    from app.performance.models import PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceCycleProjectManager, PerformanceProjectMember, PerformanceProject
    from app.performance.project_service import PerformanceProjectService

    person = SimpleNamespace(
        employee_no="E001", employee_type="正式员工", hire_date=date(2026, 1, 15),
        employment_status="在职", departure_date=None, company_org="总部", department="研发",
        department_2=None, department_3=None, department_4=None, department_5=None,
    )
    cycle = SimpleNamespace(cycle_ref="cycle:one", leaver_enabled=False)
    snapshot = SimpleNamespace(id=7, status="LOCKED")
    project = SimpleNamespace(
        id=1, project_ref="project:one", cycle_ref="cycle:one", status="DRAFT", settings={
            "evaluator_rules": {"groups": [{"conditions": [{
                "field": "hire_date", "operator": "include", "values": ["2026-01-01", "2026-01-31"]
            }]}]}
        },
    )

    class Result:
        def __init__(self, values):
            self.values = values
        def scalars(self):
            return SimpleNamespace(all=lambda: self.values)

    class Db:
        def __init__(self):
            self.scalar_calls = 0
        async def scalar(self, _query):
            self.scalar_calls += 1
            return [cycle, snapshot, None][self.scalar_calls - 1]
        async def execute(self, query):
            model = query.column_descriptions[0]["entity"]
            if model is PerformanceAuthorizationSnapshotPerson:
                return Result([person])
            if model in {PerformanceCycleProjectManager, PerformanceProjectMember, PerformanceProject}:
                return Result([])
            raise AssertionError(model)

    with pytest.raises(ProjectValidationError, match="项目未配置流程节点"):
        await PerformanceProjectService(Db()).start_project(project, actor_type="PORTAL_USER", actor_id=1)


def _employee_secret_template():
    return {"content": [{
        "content_id": "content", "type": "custom", "name": "Visible section", "description": "secret-root-description",
        "settings": {"hideDescription": True}, "items": [
            {"id": "visible", "label": "secret-name", "hint": "secret-description", "questionType": "tag",
             "settings": {"hideName": True, "hideDescription": True}, "options": [{"id": "a", "label": "Allowed option"}]},
            {"id": "hidden", "label": "secret-question", "questionType": "tag", "settings": {"mode": "hidden", "required": True},
             "options": [{"id": "secret-option", "label": "secret-option"}]},
            {"id": "readonly", "label": "Readonly", "settings": {"mode": "view", "required": True}},
        ],
    }, {"content_id": "hidden-section", "type": "custom", "name": "secret-section", "items": [
        {"id": "whole-hidden", "label": "secret-whole", "settings": {"mode": "hidden"}},
    ]}]}


@pytest.mark.asyncio
@pytest.mark.parametrize("submit", [False, True])
async def test_employee_hidden_and_readonly_forgery_is_not_written_or_echoed(monkeypatch, submit):
    from copy import deepcopy
    from app.performance import projects_router

    template = _employee_secret_template()
    original_template = deepcopy(template)
    original_hidden = {"tags": ["secret-legacy"], "notes": {"secret-legacy": "secret-historical-answer"}}
    task = SimpleNamespace(id=9, project_id=3, available_at=None, due_at=None, submitted_at=None, answer_version=1,
                           answers={"hidden": deepcopy(original_hidden), "readonly": "secret-old-readonly", "visible": {"tags": ["a"], "notes": {"a": "Previous"}}}, status="pending", completed_at=None)
    node = SimpleNamespace(node_id="summary", config={"template": template})
    async def fake_task(*_args):
        return task, node
    async def allow_overdue(*_args):
        return True
    class Db:
        async def get(self, *_args):
            return None
        async def commit(self):
            return None
    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow_overdue)
    payload = projects_router.SelfSummaryAnswersPayload(answers={
        "visible": {"tags": ["a"], "notes": {"a": "Allowed answer"}}, "hidden": "forged", "readonly": "forged", "unknown": "forged",
    }, version=1)
    result = await projects_router._save_self_summary(9, payload, submit, context(), Db())
    if submit:
        assert result["answers"] == {"visible": payload.answers["visible"]}
    else:
        assert task.draft_answers == {"visible": payload.answers["visible"]}
        assert result["answers"] == {"visible": {"tags": ["a"], "notes": {"a": "Previous"}}}
    assert task.answers["hidden"] == original_hidden
    assert task.answers["readonly"] == "secret-old-readonly"
    assert "unknown" not in task.answers
    assert template == original_template


@pytest.mark.asyncio
@pytest.mark.parametrize("submitted,ambiguous", [(True, False), (False, False), (True, True)])
@pytest.mark.parametrize("repeatable", [False, True])
async def test_evaluation_view_reads_only_unique_submitted_same_snapshot_source(submitted, ambiguous, repeatable):
    from copy import deepcopy
    from datetime import datetime, timezone
    from app.performance import projects_router

    content = {"content_id": "shared", "type": "custom", "name": "Work", "settings": {"allowMultiple": repeatable}, "items": [{"id": "text", "label": "Text"}]}
    source_node = SimpleNamespace(id=11, node_type="work_summary", config={"template": {"content": [deepcopy(content)]}})
    current = deepcopy(content)
    current["items"][0]["settings"] = {"mode": "view", "required": True}
    node = SimpleNamespace(node_type="evaluation", config={"template": {"content": [current]}})
    task = SimpleNamespace(id=19, project_id=3, cycle_ref="cycle:one", member_snapshot_id=7, target_employee_no="E001", answers={"text": "secret-forged"})
    expected_value = ["Submitted answer", "Second answer"] if repeatable else "Submitted answer"
    source_task = SimpleNamespace(answers={"text": expected_value}, status="completed" if submitted else "pending",
                                  submitted_at=datetime.now(timezone.utc) if submitted else None)
    before = deepcopy(task.answers)
    class Db:
        def __init__(self):
            self.calls = []
        async def execute(self, query):
            self.calls.append(query)
            values = [source_node] if len(self.calls) == 1 else [source_task] * (2 if ambiguous else 1)
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
    db = Db()
    schema, answers = await projects_router._task_visible_content(task, node, db)
    assert schema[0]["fields"][0]["readonly"] is True
    assert schema[0]["fields"][0]["required"] is False
    assert answers == ({"text": expected_value} if submitted and not ambiguous else {})
    query = str(db.calls[1].compile(compile_kwargs={"literal_binds": True}))
    assert "project_id = 3" in query and "cycle_ref = 'cycle:one'" in query
    assert "member_snapshot_id = 7" in query and "target_employee_no = 'E001'" in query
    assert task.answers == before


def test_employee_projection_omits_hidden_schema_answers_and_preserves_repeatable_shapes():
    from copy import deepcopy
    import json
    from app.performance.self_summary_service import build_self_summary_schema, project_self_summary_answers, sanitize_self_summary_answers
    template = _employee_secret_template()
    template["content"][0]["settings"]["allowMultiple"] = True
    before = deepcopy(template)
    schema = build_self_summary_schema(template)
    raw = {"visible": [{"tags": ["a"], "notes": {"a": "Allowed", "secret-option": "secret-note"}, "secret-extra": "secret-extra"}], "hidden": "secret-answer", "readonly": "secret-forged", "unknown": "secret-unknown"}
    answers = project_self_summary_answers(schema, raw)
    assert "secret" not in json.dumps({"form_schema": schema, "answers": answers})
    assert answers == {"visible": [{"tags": ["a"], "notes": {"a": "Allowed"}}]}
    assert [section["id"] for section in schema] == ["content"]
    assert sanitize_self_summary_answers(schema, {"hidden": "forged", "readonly": "forged"}) == {}
    assert template == before


@pytest.mark.parametrize("endpoint", ["detail", "reference", "overview"])
def test_employee_http_responses_do_not_serialize_hidden_secrets(monkeypatch, endpoint):
    from copy import deepcopy
    from datetime import datetime, timezone
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    from app.performance import projects_router
    from app.performance.models import PerformanceProject

    template = _employee_secret_template()
    original = deepcopy(template)
    submitted = datetime(2026, 10, 1, tzinfo=timezone.utc)
    task = SimpleNamespace(id=9, project_id=3, task_kind="work_summary", member_snapshot_id=7, node_snapshot_id=11,
        target_employee_no="E001", handler_ref="E001", available_at=None, due_at=None, submitted_at=submitted,
        answer_version=1, status="completed", answers={"visible": {"tags": ["a", "secret-option"], "notes": {"a": "Allowed", "secret-option": "secret-note"}, "extra": "secret-extra"}, "hidden": "secret-answer", "readonly": "secret-forged"})
    node = SimpleNamespace(id=11, project_id=3, node_id="summary", node_type="work_summary", node_order=1,
                           name="Summary", config={"template": template})
    target_project = SimpleNamespace(id=3, name="Project", cycle_ref="cycle:one", settings={})
    task.cycle_ref = "cycle:one"
    cycle = SimpleNamespace(name="Cycle", start_at=None, end_at=None)
    current_task = SimpleNamespace(**{**vars(task), "id": 10, "task_kind": "evaluation"})
    current_node = SimpleNamespace(id=12, node_id="review", node_type="evaluation", name="Review", config={"template": {"content": [
        {"content_slot": "reference", "reference_kind": "node", "reference_value": "summary"},
    ]}})
    async def fake_task(*_args):
        return (current_task, current_node) if endpoint == "reference" else (task, node)
    async def actor(*_args, **_kwargs):
        return SimpleNamespace(actor_ref="E001", actor_type="EMPLOYEE")
    async def fields(*_args):
        return {"other": set()}
    async def role(*_args):
        return "other"
    async def allow(*_args):
        return True
    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(projects_router, "resolve_subject_visibility_role", role)
    monkeypatch.setattr(projects_router, "load_subject_visibility_rules", fields)
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow)
    if endpoint == "overview":
        cycle.id = 1
        cycle.cycle_ref = "cycle:one"
        target_project.cycle_ref = "cycle:one"
        access = _frontend_access(cycles=[cycle], review_projects=[(target_project, cycle)], visible={3: {11}}, tasks={3: {9}})
        async def resolve(_db, _context):
            return access
        monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)
    class Db:
        def __init__(self):
            self.calls = 0
        async def get(self, model, _identity):
            return target_project if model is PerformanceProject else None
        async def scalar(self, _query):
            return None
        async def execute(self, _query):
            self.calls += 1
            values = [[node], [task]]
            rows = values[self.calls - 1]
            return SimpleNamespace(all=lambda: rows, scalars=lambda: SimpleNamespace(all=lambda: rows))
    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: Db()
    app.dependency_overrides[get_performance_access_context] = lambda: context()
    path = "/api/v1/performance/review/overview?project_id=3" if endpoint == "overview" else f"/api/v1/performance/tasks/{10 if endpoint == 'reference' else 9}/self-summary"
    response = TestClient(app).get(path)
    assert response.status_code == 200, response.text
    assert "secret" not in response.text
    assert "Allowed" in response.text
    assert template == original
    assert task.answers["hidden"] == "secret-answer"


@pytest.mark.parametrize("endpoint", ["detail", "reference", "overview"])
@pytest.mark.parametrize("source_submitted", [False, True])
def test_readonly_source_is_projected_through_employee_http_routes(monkeypatch, endpoint, source_submitted):
    from datetime import datetime, timezone
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    from app.performance import projects_router
    from app.performance.models import PerformanceNodeTask, PerformanceProject, PerformanceProjectMember, PerformanceProjectNodeSnapshot

    now = datetime.now(timezone.utc)
    content = {"content_id": "shared", "type": "custom", "name": "Work", "questionType": "tag", "settings": {"allowMultiple": True}, "items": [
        {"id": "tag", "label": "Tag", "hint": "readonly-tag-description", "settings": {"mode": "fill"}, "options": [{"id": "a", "label": "Allowed", "placeholder": "选项提示"}]},
    ]}
    from copy import deepcopy
    view_content = deepcopy(content)
    view_content["items"][0]["settings"] = {"mode": "view", "required": True}
    view_node = SimpleNamespace(id=12, project_id=3, node_id="evaluation", node_type="evaluation", node_order=2, name="Evaluation", config={"template": {"executor_types": ["SUBJECT"], "content": [view_content]}})
    source_node = SimpleNamespace(id=11, project_id=3, node_id="summary", node_type="work_summary", config={"template": {"content": [content]}})
    source_task = SimpleNamespace(id=8, status="completed" if source_submitted else "pending", submitted_at=now if source_submitted else None,
        answers={"tag": [{"tags": ["a", "secret-option"], "notes": {"a": "Actual submitted source", "secret-option": "secret-note"}}, {"tags": ["a"], "notes": {"a": "Second source instance"}}]})
    task = SimpleNamespace(id=9, project_id=3, cycle_ref="cycle:one", task_kind="evaluation", member_snapshot_id=7, node_snapshot_id=12,
        target_employee_no="E001", handler_ref="E001", available_at=None, due_at=None, submitted_at=now,
        answer_version=1, status="completed", answers={"tag": {"tags": ["a"], "notes": {"a": "secret-forged-view-answer"}}})
    outer_node = SimpleNamespace(id=13, node_id="outer", node_type="evaluation", name="Outer", config={"template": {"content": [
        {"content_slot": "reference", "reference_kind": "node", "reference_value": "evaluation"},
    ]}})
    outer_task = SimpleNamespace(**{**vars(task), "id": 10, "node_snapshot_id": 13, "answers": {}})
    target = SimpleNamespace(id=3, name="Project", settings={})
    cycle = SimpleNamespace(name="Cycle", start_at=None, end_at=None)
    async def fake_task(*_args):
        return (outer_task, outer_node) if endpoint == "reference" else (task, view_node)
    async def actor(*_args, **_kwargs):
        return SimpleNamespace(actor_ref="E001", actor_type="EMPLOYEE")
    async def role(*_args):
        return "other"
    async def fields(*_args):
        return {"other": set()}
    async def allow(*_args):
        return True
    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(projects_router, "resolve_subject_visibility_role", role)
    monkeypatch.setattr(projects_router, "load_subject_visibility_rules", fields)
    monkeypatch.setattr(projects_router, "_overdue_submission_allowed", allow)
    target.cycle_ref = "cycle:one"
    cycle.id = 1
    cycle.cycle_ref = "cycle:one"
    if endpoint == "overview":
        access = _frontend_access(cycles=[cycle], review_projects=[(target, cycle)], visible={3: {12}}, tasks={3: {9}})
        async def resolve(_db, _context):
            return access
        monkeypatch.setattr(projects_router, "resolve_frontend_access", resolve)
    class Db:
        async def get(self, model, _identity):
            return target if model is PerformanceProject else None
        async def scalar(self, _query):
            return None
        async def execute(self, query):
            model = query.column_descriptions[0].get("entity")
            params = query.compile().params
            if model is PerformanceProjectNodeSnapshot:
                rows = [source_node] if "work_summary" in params.values() else [view_node]
            elif model is PerformanceNodeTask:
                rows = [source_task] if "work_summary" in params.values() else [task]
            else:
                raise AssertionError(model)
            return SimpleNamespace(all=lambda: rows, scalars=lambda: SimpleNamespace(all=lambda: rows))
    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: Db()
    app.dependency_overrides[get_performance_access_context] = lambda: context()
    path = "/api/v1/performance/review/overview?project_id=3" if endpoint == "overview" else "/api/v1/performance/tasks/9/template-task"
    response = TestClient(app).get(path)
    assert response.status_code == 200, response.text
    assert "secret" not in response.text
    assert ('"readonly":true' in response.text)
    assert ("Actual submitted source" in response.text) is source_submitted
    assert ("Second source instance" in response.text) is source_submitted
    assert source_task.answers["tag"][0]["notes"]["secret-option"] == "secret-note"


def test_result_view_flags_override_source_before_sensitive_projection():
    from copy import deepcopy
    from app.performance.self_summary_service import _project_result_view_schema

    source = {"content_id": "shared", "type": "custom", "questionType": "tag", "name": "Source title", "description": "Source description",
        "settings": {"hideName": True, "hideDescription": True}, "items": [
            {"id": "allowed", "label": "Source question", "hint": "Source hint", "settings": {"hideName": True, "hideDescription": True}, "options": [{"id": "a", "label": "Allowed"}]},
            {"id": "denied", "label": "secret-hidden", "settings": {"allowView": True}},
        ]}
    view = {"content_id": "shared", "content_slot": "view", "settings": {"hideName": False, "hideDescription": False}, "items": [
        {"id": "allowed", "settings": {"hideName": False, "hideDescription": False}},
        {"id": "denied", "settings": {"mode": "hidden", "allowView": True}},
    ]}
    before = deepcopy(source)
    schema = _project_result_view_schema({"content": [source]}, [view])
    assert schema[0]["name"] == "Source title"
    assert schema[0]["description"] == "Source description"
    assert [field["id"] for field in schema[0]["fields"]] == ["allowed"]
    assert schema[0]["fields"][0]["label"] == "Source question"
    assert "description" not in schema[0]["fields"][0]
    assert schema[0]["fields"][0]["placeholder"] == "请输入补充说明"
    assert source == before


def test_result_view_projection_uses_final_snapshot_whitelist_and_sanitizes_answers():
    from datetime import datetime, timezone
    from app.performance.self_summary_service import project_result_view_contents

    source = {
        "content_id": "final-content", "type": "custom", "questionType": "tag",
        "name": "内部内容名称", "description": "内部描述", "content_slot": "fill",
        "items": [
            {"id": "visible", "label": "可见标签", "hint": "填写说明", "questionType": "tag",
             "settings": {"mode": "fill", "allowView": True},
             "options": [{"id": "good", "label": "做得好", "placeholder": "亮点"}, {"id": "bad", "label": "待改进", "placeholder": "改进"}]},
            {"id": "hidden", "label": "不应返回", "settings": {"mode": "fill", "allowView": False}},
        ],
    }
    view = {"content": [{
        **source, "content_slot": "view", "name": "结果名称",
        "settings": {"hideName": True, "hideDescription": True},
        "items": [{**source["items"][0], "settings": {"mode": "fill", "allowView": True, "hideName": True, "hideDescription": True}}, source["items"][1]],
    }]}
    task = SimpleNamespace(
        id=11, target_employee_no="E001", status="completed",
        submitted_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        answers={"visible": {"tags": ["good", "unknown"], "notes": {"good": "<b>安全</b>", "unknown": "不应泄漏"}}, "hidden": {"tags": ["bad"]}, "other": "不在源 schema"},
    )

    contents = project_result_view_contents(view, {"content": [source]}, [task], employee_no="E001")

    assert len(contents) == 1
    assert contents[0]["task_id"] == 11
    schema = contents[0]["form_schema"]
    assert schema[0]["name"] == ""
    assert schema[0]["description"] == ""
    assert schema[0]["hide_name"] is True
    assert schema[0]["hide_description"] is True
    fields = schema[0]["fields"]
    assert [field["id"] for field in fields] == ["visible"]
    assert fields[0]["label"] == ""
    assert "description" not in fields[0]
    assert fields[0]["hide_name"] is True
    assert fields[0]["hide_description"] is True
    assert fields[0]["options"][0]["placeholder"] == "亮点"
    assert contents[0]["answers"] == {"visible": {"tags": ["good"], "notes": {"good": "<b>安全</b>"}}}


def test_result_view_projection_supports_rich_text_tag_and_rating_metadata():
    from datetime import UTC, datetime
    from app.performance.self_summary_service import project_result_view_contents

    sources = [
        {
            "content_id": "summary", "type": "work_summary", "content_slot": "fill",
            "name": "工作总结", "description": "总结根描述",
            "items": [{"id": "summary-text", "label": "总结", "hint": "总结提示", "settings": {"allowView": True}}],
        },
        {
            "content_id": "custom-text", "type": "custom", "content_slot": "fill",
            "name": "自定义文本", "description": "文本根描述",
            "items": [{"id": "custom-text-item", "label": "文本题", "questionType": "text", "hint": "文本提示", "settings": {"allowView": True}}],
        },
        {
            "content_id": "tags", "type": "custom", "questionType": "tag", "content_slot": "fill",
            "name": "标签", "description": "标签根描述",
            "items": [{"id": "tag", "label": "标签题", "questionType": "tag", "settings": {"allowView": True},
                       "options": [{"id": "good", "label": "做得好", "placeholder": "亮点"}]}],
        },
        {
            "content_id": "rating", "type": "rating", "content_slot": "fill",
            "name": "评级", "description": "评级根描述",
            "items": [{"id": "rating-item", "label": "评级题", "settings": {"allowView": True}}],
            "options": [{"id": "a", "code": "A", "label": "优秀", "color": "#3370ff"}],
        },
    ]
    view = {"content": [{**source, "content_slot": "view"} for source in sources]}
    task = SimpleNamespace(
        id=12, target_employee_no="E001", status="completed",
        submitted_at=datetime(2026, 10, 1, tzinfo=UTC),
        answers={
            "summary-text": "<p>总结内容</p>",
            "custom-text-item": "<b>自定义内容</b>",
            "tag": {"tags": ["good", "unknown"], "notes": {"good": "<p>标签说明</p>", "unknown": "不应泄漏"}},
            "rating-item": "a",
        },
    )

    contents = project_result_view_contents(view, {"content": sources}, [task], employee_no="E001")

    assert [section["id"] for section in contents[0]["form_schema"]] == ["summary", "custom-text", "tags", "rating"]
    schema_by_id = {section["id"]: section for section in contents[0]["form_schema"]}
    assert schema_by_id["summary"]["description"] == "总结根描述"
    assert schema_by_id["custom-text"]["description"] == "文本根描述"
    assert schema_by_id["tags"]["description"] == "标签根描述"
    assert schema_by_id["rating"]["description"] == "评级根描述"
    assert all("description" not in field for section in contents[0]["form_schema"] for field in section["fields"])
    assert schema_by_id["rating"]["fields"][0]["options"] == [
        {"id": "a", "code": "A", "label": "优秀", "color": "#3370ff", "placeholder": "", "required": False},
    ]
    assert contents[0]["answers"] == {
        "summary-text": "<p>总结内容</p>",
        "custom-text-item": "<b>自定义内容</b>",
        "tag": {"tags": ["good"], "notes": {"good": "<p>标签说明</p>"}},
        "rating-item": "a",
    }


def test_result_view_projection_keeps_view_hidden_and_allow_view_rules_for_all_types():
    from datetime import UTC, datetime
    from app.performance.self_summary_service import project_result_view_contents

    source = {"content_id": "content", "type": "work_summary", "content_slot": "fill", "name": "根", "items": [
        {"id": "visible", "settings": {"allowView": True}},
        {"id": "denied", "settings": {"allowView": False}},
        {"id": "hidden", "settings": {"mode": "hidden", "allowView": True}},
    ]}
    view = {"content": [{**source, "content_slot": "view", "items": [
        {"id": "visible", "settings": {"allowView": True, "hideName": True}},
        {"id": "denied", "settings": {"allowView": False}},
        {"id": "hidden", "settings": {"mode": "hidden", "allowView": True}},
    ]}]}
    task = SimpleNamespace(id=1, status="completed", submitted_at=datetime.now(UTC), target_employee_no="E001", answers={
        "visible": "可见", "denied": "不应返回", "hidden": "不应返回",
    })

    result = project_result_view_contents(view, {"content": [source]}, [task], employee_no="E001")

    assert [field["id"] for field in result[0]["form_schema"][0]["fields"]] == ["visible"]
    assert result[0]["form_schema"][0]["fields"][0]["hide_name"] is True
    assert result[0]["answers"] == {"visible": "可见"}


def _result_view_cross_source_fixture():
    from copy import deepcopy
    from app.performance import projects_router as routes
    role = {"executor_role_code": "assessment.line_manager", "executor_types": ["DIRECT_MANAGER", "LEVEL_1_MANAGER"]}
    rating = {"content_id": "rating", "type": "rating", "items": [{"id": "grade", "label": "终评"}], "options": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]}
    communication = {"content_id": "communication", "type": "custom", "items": [
        {"id": "feedback", "kind": "fill", "label": "沟通记录"},
        {"id": "private", "kind": "fill", "settings": {"mode": "hidden"}},
        {"id": "denied", "kind": "fill", "settings": {"allowView": False}},
        {"id": "communication-grade", "kind": "rating", "options": [{"id": "x", "label": "沟通评级"}]},
    ]}
    final = SimpleNamespace(id=2, project_id=1, node_id="final", node_type="evaluation", node_order=1,
                            config={"template": {**role, "include_final_result": True, "content": [rating]}})
    source = SimpleNamespace(id=4, project_id=1, node_id="communication", node_type="result_communication", node_order=2,
                             config={"template": {**role, "executor_types": list(reversed(role["executor_types"])), "content": [communication]}})
    notice = {"content_id": "notice", "type": "prompt", "content_slot": "view", "prompt": {"content": "查看提示"}}
    view = SimpleNamespace(name="结果", config={"template": {"content": [{**deepcopy(communication), "content_slot": "view"}, notice, {**deepcopy(rating), "content_slot": "view"}]}})
    def task(task_id, node_id, kind, answers):
        return SimpleNamespace(id=task_id, project_id=1, cycle_ref="cycle", member_snapshot_id=8, target_employee_no="E1",
            node_snapshot_id=node_id, task_kind=kind, status="completed", submitted_at="now", revoked_at=None, answers=answers)
    final_task = task(3, 2, "evaluation", {"grade": "a", "feedback": "不得串用终评答案"})
    source_task = task(5, 4, "result_communication", {"feedback": "<p>真实沟通答案</p>", "private": "秘密", "denied": "秘密", "grade": "b", "communication-grade": "x"})
    return routes, final, source, view, final_task, source_task


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["allowed", "wrong_project", "wrong_cycle", "wrong_snapshot", "wrong_employee", "wrong_node", "pending", "unsubmitted", "revoked", "wrong_role", "wrong_level", "system"])
async def test_employee_results_cross_source_uses_exact_frozen_identity_and_submitted_task(monkeypatch, scenario):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from app.performance.result_service import resolve_effective_result
    routes, final, source, view, final_task, source_task = _result_view_cross_source_fixture()
    project = SimpleNamespace(id=1, cycle_ref="cycle")
    for case, key, value in [("wrong_project", "project_id", 99), ("wrong_cycle", "cycle_ref", "other"),
                             ("wrong_snapshot", "member_snapshot_id", 99), ("wrong_employee", "target_employee_no", "E2"),
                             ("wrong_node", "node_snapshot_id", 99), ("pending", "status", "pending"),
                             ("unsubmitted", "submitted_at", None), ("revoked", "revoked_at", "later")]:
        if scenario == case:
            setattr(source_task, key, value)
    if scenario == "wrong_role":
        source.config["template"]["executor_role_code"] = "assessment.dotted_manager"
    elif scenario == "wrong_level":
        source.config["template"]["executor_types"] = ["DIRECT_MANAGER"]
    elif scenario == "system":
        source.config["template"]["system"] = True
    tasks, nodes = [final_task, source_task], [final, source]
    expected_effective = resolve_effective_result(nodes, tasks)
    originals = deepcopy((final.config, source.config, final_task.answers, source_task.answers))
    queries = []
    class Db:
        async def scalar(self, statement):
            return SimpleNamespace(id=6, result_version={"3": 1})
        async def execute(self, statement):
            queries.append(statement)
            entity = statement.column_descriptions[0]["entity"]
            rows = nodes if entity is routes.PerformanceProjectNodeSnapshot else ([final_task] if "JOIN performance_project_member_snapshots" in str(statement) else tasks)
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=project))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1")))
    monkeypatch.setattr(routes, "_opening_state", AsyncMock(return_value=(view, final, None, [SimpleNamespace(employee_no="E1")], tasks, [])))
    result = await routes.read_my_project_results(1, context(), Db())
    assert len(result["contents"]) == 1
    content = result["contents"][0]
    assert content["task_id"] == 3
    assert content["answers"]["grade"] == "a"
    assert "秘密" not in str(result) and "不得串用" not in str(result)
    if scenario == "allowed":
        assert [section["id"] for section in content["form_schema"]] == ["communication", "notice", "rating"]
        assert content["answers"] == {"feedback": "<p>真实沟通答案</p>", "communication-grade": "x", "grade": "a"}
        assert [value["field_id"] for value in result["results"]] == ["communication-grade", "grade"]
        query = next(query for query in queries if "node_snapshot_id IN" in str(query))
        for column in ["project_id", "cycle_ref", "member_snapshot_id", "target_employee_no", "status", "submitted_at", "revoked_at"]:
            assert column in str(query)
    else:
        assert [section["id"] for section in content["form_schema"]] == ["notice", "rating"]
        assert content["answers"] == {"grade": "a"}
        assert [value["field_id"] for value in result["results"]] == ["grade"]
    assert resolve_effective_result(nodes, tasks) == expected_effective
    assert expected_effective["answers"] == {"grade": "a"}
    assert (final.config, source.config, final_task.answers, source_task.answers) == originals


@pytest.mark.parametrize("choice", ["keep", "change"])
def test_cross_source_result_freeze_and_reconsideration_preserve_communication(choice):
    from copy import deepcopy
    from app.performance.self_summary_service import project_result_view_contents
    from app.performance.reconsideration_result_service import freeze_result, effective_result, prepare_decision
    from app.performance.result_service import resolve_effective_result
    routes, final, source, view, final_task, source_task = _result_view_cross_source_fixture()
    contents = project_result_view_contents(view.config["template"], final.config["template"], [final_task], employee_no="E1",
        source_templates=[source.config["template"]], source_tasks_by_content={"communication": [source_task]})
    result = {"project_id": 1, "employee_no": "E1", "contents": contents, "results": [
        {"task_id": 3, "field_id": "communication-grade", "option_id": "x", "label": "沟通评级"},
        {"task_id": 3, "field_id": "grade", "option_id": "a", "label": "A"},
    ], "regions": [{"kind": "result", "contents": deepcopy(contents)}]}
    original = deepcopy(result)
    frozen = freeze_result(result, 8, 6, {"3": 1}, {"final": final.config["template"], "node": {"node_type": "result_reconsideration"}})
    assert frozen["answers"] == {"grade": "a"}
    assert [item["field_id"] for item in result["results"]] == ["communication-grade", "grade"]
    payload = {"keep_result": choice, **({"grade": "b"} if choice == "change" else {})}
    decision = prepare_decision(frozen, {}, None, payload, True, True)
    resolved = effective_result(frozen, decision)
    assert resolved["contents"][0]["answers"] == {"grade": "b" if choice == "change" else "a", "feedback": "<p>真实沟通答案</p>", "communication-grade": "x"}
    assert resolved["regions"][0]["contents"] == resolved["contents"]
    assert resolved["results"] == [
        {"task_id": 3, "field_id": "communication-grade", "option_id": "x", "label": "沟通评级"},
        {"task_id": 3, "field_id": "grade", "option_id": "b" if choice == "change" else "a", "label": "B" if choice == "change" else "A"},
    ]
    assert result == original
    frozen.update(full_result_answers={"grade": "a"}, full_result_source_task_ids=[3])
    decision_task = SimpleNamespace(id=7, node_snapshot_id=9, task_kind="result_reconsideration", status="completed", submitted_at="then", revoked_at=None, answers=decision)
    appeal = SimpleNamespace(node_snapshot_id=9, closed_at="then", withdrawn_at=None, result_snapshot=frozen, effective_result=resolved)
    effective = resolve_effective_result([final, source], [final_task, source_task, decision_task], appeal)
    assert effective["answers"] == {"grade": "b" if choice == "change" else "a"}
    assert effective["source_kind"] == "result_reconsideration"


@pytest.mark.parametrize("collision", ["field", "answers"])
def test_cross_source_result_explicitly_rejects_field_or_source_answer_conflicts(collision):
    from copy import deepcopy
    from fastapi import HTTPException
    from app.performance.self_summary_service import project_result_view_contents
    routes, final, source, view, final_task, source_task = _result_view_cross_source_fixture()
    candidates = [source_task]
    if collision == "field":
        source.config["template"]["content"][0]["items"][0]["id"] = "grade"
    else:
        candidates.append(SimpleNamespace(**{**vars(source_task), "id": 6, "answers": {**source_task.answers, "feedback": "另一份冲突答案"}}))
    original = deepcopy((final.config, source.config, final_task.answers, source_task.answers))
    with pytest.raises(HTTPException) as error:
        project_result_view_contents(view.config["template"], final.config["template"], [final_task], employee_no="E1",
            source_templates=[source.config["template"]], source_tasks_by_content={"communication": candidates})
    assert error.value.status_code == 409 and error.value.detail == "CALIBRATION_SOURCE_CONFLICT"
    assert (final.config, source.config, final_task.answers, source_task.answers) == original


def test_cross_source_result_content_precedence_and_no_task_fallback():
    from copy import deepcopy
    from app.performance.self_summary_service import project_result_view_contents, result_view_content_sources
    routes, final, source, view, final_task, source_task = _result_view_cross_source_fixture()
    first = {**deepcopy(source.config["template"]), "order": 1}
    later = {**deepcopy(source.config["template"]), "order": 2}
    later["content"][0]["name"] = "后续同ID内容"
    sources = result_view_content_sources([later, {**final.config["template"]}, first])
    assert sources["communication"][0] is first
    duplicate = deepcopy(final.config["template"])
    duplicate["content"].append(deepcopy(source.config["template"]["content"][0]))
    assert result_view_content_sources([first, duplicate])["communication"][0] is duplicate
    result = project_result_view_contents(view.config["template"], final.config["template"], [final_task], employee_no="E1", source_templates=[first])
    assert "feedback" not in result[0]["answers"]
    result = project_result_view_contents(view.config["template"], final.config["template"], [final_task], employee_no="E1", source_templates=[first], source_tasks_by_content={})
    assert [section["id"] for section in result[0]["form_schema"]] == ["notice", "rating"]
    library = first["content"]
    binding = {**first, "content": [], "content_bindings": {"fill": ["communication"]}}
    assert result_view_content_sources([final.config["template"], binding], library)["communication"][1] == library[0]


@pytest.mark.asyncio
async def test_project_results_route_keeps_rating_results_and_adds_projected_contents(monkeypatch):
    from datetime import datetime, timezone
    from app.performance import projects_router

    project = SimpleNamespace(id=7, cycle_ref="cycle:7")
    tags = {"content_id": "tags", "type": "custom", "name": "标签", "items": [{"id": "tag", "label": "标签题", "questionType": "tag", "options": [{"id": "a", "label": "协作"}]}]}
    view = SimpleNamespace(name="结果查看", config={"template": {"content_page_name": "查看绩效结果", "content": [{**tags, "content_slot": "view"}]}})
    final = SimpleNamespace(id=31, node_type="evaluation", node_order=1, config={"template": {"include_final_result": True, "content": [
        {**tags, "content_slot": "fill"},
        {"content_id": "rating", "type": "rating", "content_slot": "fill", "name": "评级", "items": [{"id": "rating", "label": "评级"}], "options": [{"id": "A", "label": "优秀"}]},
    ]}})
    task = SimpleNamespace(id=101, project_id=7, task_kind="evaluation", cycle_ref="cycle:7", member_snapshot_id=91, target_employee_no="E001", node_snapshot_id=31, status="completed", submitted_at=datetime(2026, 10, 1, tzinfo=timezone.utc), answers={"rating": "A", "tag": {"tags": ["a"], "notes": {"a": "<script>x</script><p>完成</p>"}}, "work": "不应返回"})
    member = SimpleNamespace(employee_no="E001")

    async def actor(*_args, **_kwargs):
        return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E001")

    async def opening_state(*_args, **_kwargs):
        assert _kwargs["member_snapshot_id"] == 91
        return view, final, None, [member], [task], projects_router.build_self_summary_schema(final.config["template"])

    monkeypatch.setattr(projects_router, "_get_project", lambda *_args: _resolved(project))
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(projects_router, "_opening_state", opening_state)

    class Db:
        async def scalar(self, _statement):
            return SimpleNamespace(id=1, result_version={"101": 1})
        async def execute(self, statement):
            rows = [final] if statement.column_descriptions[0]["entity"] is projects_router.PerformanceProjectNodeSnapshot else [task]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    result = await projects_router.read_my_project_results(7, context(), Db())

    assert result["results"] == []
    assert result["content_page_name"] == "查看绩效结果"
    assert result["regions"] == [{"key": "result", "kind": "result", "title": "查看绩效结果", "contents": result["contents"]}]
    assert result["contents"][0]["task_id"] == 101
    assert result["contents"][0]["answers"] == {"tag": {"tags": ["a"], "notes": {"a": "<p>完成</p>"}}}


@pytest.mark.parametrize("allow_view", [None, True, False])
@pytest.mark.parametrize("hide_name,hide_description", [(False, False), (True, False), (False, True), (True, True)])
def test_result_tag_projection_defaults_visibility_and_keeps_display_flags_independent(allow_view, hide_name, hide_description):
    from copy import deepcopy
    from datetime import UTC, datetime
    from app.performance.self_summary_service import project_result_view_contents

    tag = {"id": "tag", "label": "标签题", "hint": "题目描述", "questionType": "tag", "options": [{"id": "a", "label": "协作", "placeholder": "标签提示"}]}
    source = {"content_id": "tags", "content_slot": "fill", "type": "custom", "questionType": "text", "name": "模块", "description": "模块描述", "items": [tag, {"id": "text", "label": "内部文本", "questionType": "text", "settings": {"mode": "hidden"}}]}
    settings = {"hideName": hide_name, "hideDescription": hide_description}
    if allow_view is not None:
        settings["allowView"] = allow_view
    view = {"content": [{**source, "content_slot": "view", "items": [{**tag, "settings": settings}]}]}
    original = deepcopy((source, view))
    task = SimpleNamespace(id=1, status="completed", submitted_at=datetime.now(UTC), target_employee_no="E001", answers={"tag": {"tags": ["a", "forged"], "notes": {"a": "<script>secret</script><p>反馈</p>", "forged": "秘密"}, "unknown": "秘密"}, "text": "内部答案", "unknown": "秘密"})
    result = project_result_view_contents(view, {"content": [source]}, [task], employee_no="E001")
    if allow_view is False:
        assert result == []
    else:
        section = result[0]["form_schema"][0]
        assert section["name"] == "模块"
        assert section["description"] == "模块描述"
        assert len(section["fields"]) == 1
        field = section["fields"][0]
        assert field["hide_name"] is hide_name
        assert field["hide_description"] is hide_description
        assert field["label"] == ("" if hide_name else "标签题")
        assert "description" not in field
        assert field["options"][0]["placeholder"] == "标签提示"
        assert result[0]["answers"] == {"tag": {"tags": ["a"], "notes": {"a": "<p>反馈</p>"}}}
    assert (source, view) == original


def test_result_tag_projection_rejects_unbound_sources_and_unsubmitted_or_other_person_tasks():
    from datetime import UTC, datetime
    from app.performance.self_summary_service import project_result_view_contents

    source = {"content_id": "tags", "type": "custom", "questionType": "tag", "content_slot": "fill", "name": "标签", "items": [{"id": "tag", "label": "旧标签题", "options": [{"id": "a", "label": "协作"}]}]}
    final = {"content": [source]}
    task = {"id": 1, "status": "completed", "submitted_at": datetime.now(UTC), "target_employee_no": "E001", "answers": {"tag": ["a"]}}
    assert project_result_view_contents({"content_bindings": {"view": ["tags"]}}, final, [task], employee_no="E001")[0]["answers"] == {"tag": {"tags": ["a"]}}
    for view in ({}, {"content_bindings": {"view": ["other"]}}, {"content": [{**source, "content_slot": "reference"}]}):
        assert project_result_view_contents(view, final, [task], employee_no="E001") == []
    invalid_tasks = [{**task, "status": "pending"}, {**task, "submitted_at": None}, {**task, "target_employee_no": "E002"}]
    assert project_result_view_contents({"content_bindings": {"view": ["tags"]}}, final, invalid_tasks, employee_no="E001") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("denied", ["identity", "actor", "opening", "member"])
async def test_result_tag_route_preserves_result_access_denials(monkeypatch, denied):
    from fastapi import HTTPException
    from app.performance import projects_router
    from app.performance.auth_context import PerformanceIdentityMappingNotFound

    async def actor(*_args, **_kwargs):
        if denied == "identity":
            raise PerformanceIdentityMappingNotFound()
        return SimpleNamespace(actor_type="PORTAL_USER" if denied == "actor" else "EMPLOYEE", actor_ref="E001")

    async def opening_state(*_args, **_kwargs):
        return SimpleNamespace(config={}), SimpleNamespace(id=31, config={}), None, [], [], []

    monkeypatch.setattr(projects_router, "_get_project", lambda *_args: _resolved(SimpleNamespace(id=7, cycle_ref="cycle:7")))
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(projects_router, "_opening_state", opening_state)

    class Db:
        async def scalar(self, _statement):
            return None if denied == "opening" else SimpleNamespace(id=1, result_version={})
        async def execute(self, _statement):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    with pytest.raises(HTTPException) as error:
        await projects_router.read_my_project_results(7, context(), Db())
    assert error.value.status_code == 404
    assert error.value.detail == "RESULT_NOT_FOUND"


def test_result_view_orders_local_sections_items_and_independent_prompts():
    from copy import deepcopy
    from app.performance.self_summary_service import project_result_view_contents
    a = {"content_id": "a", "type": "custom", "items": [{"id": "one", "kind": "fill"}, {"id": "notice", "kind": "prompt", "prompt": {"content": "Inline", "onlyWhenFilling": True}}, {"id": "two", "kind": "fill"}]}
    b = {"content_id": "b", "type": "custom", "items": [{"id": "three", "kind": "fill"}]}
    local_a = {**deepcopy(a), "content_slot": "view"}
    local_a["items"].reverse()
    local_a["items"][1]["prompt"]["onlyWhenFilling"] = False
    notice = {"content_id": "page", "type": "prompt", "content_slot": "view", "prompt": {"content": "Page", "allowView": True}}
    view = {"content": [{**b, "content_slot": "view"}, notice, local_a]}
    source = {"content": [a, b]}
    before = deepcopy((source, view))
    task = {"id": 1, "status": "completed", "submitted_at": "now", "answers": {"one": "1", "two": "2", "three": "3"}}
    result = project_result_view_contents(view, source, [task])[0]
    assert [section["id"] for section in result["form_schema"]] == ["b", "page", "a"]
    assert [item["id"] for item in result["form_schema"][2]["elements"]] == ["two", "notice", "one"]
    assert "Inline" in str(result) and "Page" in str(result)
    assert (source, view) == before
    notice["prompt"]["allowView"] = False
    local_a["items"][1]["prompt"]["onlyWhenFilling"] = True
    result = project_result_view_contents(view, source, [task])[0]
    assert "Page" not in str(result) and "Inline" not in str(result)
    local_a["settings"] = {"allowView": False}
    assert [section["id"] for section in project_result_view_contents(view, source, [task])[0]["form_schema"]] == ["b"]


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["allowed", "root_denied", "reviewer_360", "wrong_project", "wrong_cycle", "wrong_snapshot", "wrong_employee", "revoked", "pending", "missing_submitted"])
async def test_employee_result_regions_reference_scope_and_configured_order(monkeypatch, scenario):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    source_template = {"content": [{"content_id": "source", "type": "custom", "name": "Source", "items": [{"id": "visible", "kind": "fill"}, {"id": "hidden", "kind": "fill", "settings": {"allowView": False}}]}]}
    if scenario == "reviewer_360":
        source_template["executor_role_code"] = "assessment.reviewer_360"
    source = SimpleNamespace(id=2, node_id="source", name="来源", node_type="evaluation", config={"template": source_template})
    relation = {"content_id": "ref", "content_slot": "reference", "reference_kind": "node", "reference_value": "source", "reference_settings": {"page_name": "参考页", "content_settings": {}}}
    if scenario == "root_denied":
        relation["reference_settings"]["content_settings"] = {"source": {"root": {"allowView": False}}}
    unknown = {"content_id": "unknown", "content_slot": "reference", "reference_kind": "more", "reference_value": "team_stats"}
    view = SimpleNamespace(name="结果", config={"template": {"content": [relation, unknown], "content_region_order": ["reference:unknown", "reference:ref", "result"]}})
    task = SimpleNamespace(id=3, project_id=1, cycle_ref="cycle", member_snapshot_id=8, target_employee_no="E1", handler_ref="E2", node_snapshot_id=2, status="completed", submitted_at="now", revoked_at=None, answers={"visible": "Allowed", "hidden": "Secret"})
    for case, key, value in [("wrong_project", "project_id", 99), ("wrong_cycle", "cycle_ref", "other"), ("wrong_snapshot", "member_snapshot_id", 99), ("wrong_employee", "target_employee_no", "E2"), ("revoked", "revoked_at", "now"), ("pending", "status", "pending"), ("missing_submitted", "submitted_at", None)]:
        if scenario == case:
            setattr(task, key, value)
    queries = []
    class Db:
        async def scalar(self, statement):
            queries.append(statement)
            return source
        async def execute(self, statement):
            queries.append(statement)
            if statement.column_descriptions[0]["entity"] is routes.PerformanceAuthorizationSnapshotPerson:
                return SimpleNamespace(all=lambda: [("E2", "评估人姓名")])
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [task]))
    visible = AsyncMock(return_value=([], task.answers))
    monkeypatch.setattr(routes, "_task_visible_content", visible)
    monkeypatch.setattr(routes, "_self_summary_template", AsyncMock(return_value=source_template))
    original = deepcopy(source_template)
    regions = await routes._employee_result_regions(SimpleNamespace(id=1, cycle_ref="cycle", settings={}), view, [SimpleNamespace(member_snapshot_id=8)], [], "E1", context(), Db())
    assert [region["key"] for region in regions] == ["reference:unknown", "reference:ref", "result"]
    assert regions[0]["status"] == "unavailable" and regions[0]["contents"] == []
    reference = regions[1]
    assert reference["title"] == "参考页"
    if scenario == "reviewer_360":
        assert reference["reference_kind"] == "reviewer_360"
        assert reference["contents"][0]["reviewer"] == {"employee_no": "E2", "display_name": "评估人姓名"}
    else:
        assert reference["reference_kind"] == "node"
    if scenario in {"allowed", "reviewer_360"}:
        assert reference["contents"][0]["answers"] == {"visible": "Allowed"}
        assert "Secret" not in str(regions)
    else:
        assert reference["contents"] == []
    if scenario not in {"allowed", "root_denied"}:
        visible.assert_not_awaited()
    assert source_template == original
    task_query = next(query for query in reversed(queries) if query.column_descriptions[0]["entity"] is routes.PerformanceNodeTask)
    for name in ("project_id", "cycle_ref", "member_snapshot_id", "target_employee_no", "revoked_at", "submitted_at"):
        assert name in str(task_query)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["allowed", "no_binding", "legacy_mixed_snapshot", "missing_task", "mixed_snapshot", "wrong_project", "wrong_cycle", "wrong_employee", "wrong_final", "missing_member", "published_revoked"])
async def test_employee_results_bind_published_snapshot_and_visible_ratings(monkeypatch, scenario):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    rating = {"content_id": "rating", "type": "rating", "items": [{"id": "grade"}], "options": [{"id": "a", "label": "Label", "description": "Not label"}]}
    final = SimpleNamespace(id=2, node_type="evaluation", node_order=1, config={"template": {"include_final_result": True, "content": [rating]}})
    view = SimpleNamespace(name="结果", config={"template": {"content": [{**rating, "content_slot": "view"}]}})
    task = SimpleNamespace(id=3, project_id=1, cycle_ref="cycle", task_kind="evaluation", member_snapshot_id=8, target_employee_no="E1", node_snapshot_id=2, status="completed", submitted_at="now", answers={"grade": "a"})
    for case, key, value in [("wrong_project", "project_id", 99), ("wrong_cycle", "cycle_ref", "other"), ("wrong_employee", "target_employee_no", "E2"), ("wrong_final", "node_snapshot_id", 99)]:
        if scenario == case:
            setattr(task, key, value)
    tasks = [] if scenario == "missing_task" else [task]
    version = {} if scenario in {"no_binding", "legacy_mixed_snapshot"} else {"3": 1}
    if scenario in {"mixed_snapshot", "legacy_mixed_snapshot"}:
        tasks.append(SimpleNamespace(**{**vars(task), "id": 4, "member_snapshot_id": 9}))
        if scenario == "mixed_snapshot":
            version["4"] = 1
    class Db:
        async def scalar(self, statement):
            return SimpleNamespace(result_version=version)
        async def execute(self, statement):
            rows = [final] if statement.column_descriptions[0]["entity"] is routes.PerformanceProjectNodeSnapshot else tasks
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=SimpleNamespace(id=1, cycle_ref="cycle")))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="E1")))
    if scenario == "published_revoked":
        task.revoked_at = "later"
    state = AsyncMock(return_value=(view, final, None, [] if scenario == "missing_member" else [SimpleNamespace(employee_no="E1")], tasks, []))
    monkeypatch.setattr(routes, "_opening_state", state)
    if scenario not in {"allowed", "no_binding", "published_revoked"}:
        with pytest.raises(HTTPException) as error:
            await routes.read_my_project_results(1, context(), Db())
        assert error.value.status_code == 404
        return
    result = await routes.read_my_project_results(1, context(), Db())
    assert result["results"] == ([] if scenario == "published_revoked" else [{"task_id": 3, "field_id": "grade", "option_id": "a", "label": "Label"}])
    assert state.call_args.kwargs == {"include_history": True, "member_snapshot_id": 8, "employee_no": "E1"}
    view.config["template"]["content"][0]["settings"] = {"allowView": False}
    result = await routes.read_my_project_results(1, context(), Db())
    assert result["results"] == [] and result["contents"] == []


@pytest.mark.asyncio
async def test_employee_result_okr_only_reads_explicit_self_relation(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes, okr_provider
    from app.integrations.feishu import feishu_client
    from contextlib import contextmanager
    reads = []
    @contextmanager
    def authorized(employee_no, actor_context):
        reads.append(employee_no)
        yield
    monkeypatch.setattr(feishu_client, "authorized_okr_read", authorized)
    fetch = AsyncMock(return_value=[{"period_id": "current"}])
    monkeypatch.setattr(okr_provider, "fetch_employee_okrs", fetch)
    relation = {"content_id": "okr", "content_slot": "reference", "reference_kind": "more", "reference_value": "okr"}
    view = SimpleNamespace(name="结果", config={"template": {"content": []}})
    args = (SimpleNamespace(id=1), view, [SimpleNamespace(member_snapshot_id=8)], [], "E1", context(), object())
    assert len(await routes._employee_result_regions(*args)) == 1
    fetch.assert_not_awaited()
    view.config["template"]["content"] = [relation]
    region = (await routes._employee_result_regions(*args))[1]
    assert reads == ["E1"] and region["reference_kind"] == "okr"
    assert region["okr"] == {"period_id": "current"} and region["okrs"] == [region["okr"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_role", [False, True])
async def test_employee_result_regions_360_returns_each_reviewer_with_scoped_snapshot_names(monkeypatch, legacy_role):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    template = {"executor_label": "360°评估人", "content": [{"content_id": "feedback", "type": "custom", "name": "反馈", "items": [
        {"id": "answer", "kind": "fill", "label": "公开题"},
        {"id": "secret", "kind": "fill", "label": "隐私题"},
    ]}]}
    if not legacy_role:
        template["executor_role_code"] = "assessment.reviewer_360"
    source = SimpleNamespace(id=2, project_id=1, node_id="reviewers", name="360反馈", node_type="evaluation", config={"template": template})
    relation = {"content_id": "ref", "content_slot": "reference", "reference_kind": "node", "reference_value": "reviewers",
                "reference_settings": {"content_settings": {"feedback": {"items": {"secret": {"allowView": False}}}}}}
    view = SimpleNamespace(name="结果", config={"template": {"content": [relation]}})
    base = dict(project_id=1, cycle_ref="cycle", member_snapshot_id=8, target_employee_no="E1", node_snapshot_id=2, status="completed", submitted_at="now", revoked_at=None)
    tasks = [SimpleNamespace(**base, id=index, handler_ref=reviewer, answers={"answer": f"<p>{reviewer}</p><script>secret()</script>", "secret": "不得返回", "extra": "不得返回"}) for index, reviewer in [(3, "E2"), (4, "E3")]]
    queries = []
    class Db:
        async def scalar(self, statement):
            return source
        async def execute(self, statement):
            queries.append(statement)
            if statement.column_descriptions[0]["entity"] is routes.PerformanceNodeTask:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: tasks))
            return SimpleNamespace(all=lambda: [("E2", "评估甲"), ("E3", "评估乙")])
    monkeypatch.setattr(routes, "_self_summary_template", AsyncMock(return_value=template))
    visible = AsyncMock(side_effect=AssertionError("360必须逐人读取，不走共享最终结果"))
    monkeypatch.setattr(routes, "_task_visible_content", visible)
    before = deepcopy((template, relation))
    region = (await routes._employee_result_regions(SimpleNamespace(id=1, cycle_ref="cycle", settings={}), view, [SimpleNamespace(member_snapshot_id=8)], [], "E1", context(), Db()))[1]
    assert region["reference_kind"] == "reviewer_360" and region["status"] == "completed"
    assert [item["reviewer"] for item in region["contents"]] == [{"employee_no": "E2", "display_name": "评估甲"}, {"employee_no": "E3", "display_name": "评估乙"}]
    assert [item["answers"] for item in region["contents"]] == [{"answer": "<p>E2</p>"}, {"answer": "<p>E3</p>"}]
    assert all(set(item) == {"task_id", "form_schema", "answers", "reviewer"} for item in region["contents"])
    assert "不得返回" not in str(region) and "secret()" not in str(region)
    assert (template, relation) == before
    visible.assert_not_awaited()
    people_query = str(queries[-1])
    assert all(name in people_query for name in ("source_snapshot_id", "project_id", "cycle_ref", "employee_no"))
    relation["settings"] = {"allowView": False}
    queries.clear()
    regions = await routes._employee_result_regions(SimpleNamespace(id=1, cycle_ref="cycle", settings={}), view, [SimpleNamespace(member_snapshot_id=8)], [], "E1", context(), Db())
    assert [region["key"] for region in regions] == ["result"]
    assert queries == []


def test_reference_projection_local_display_overrides_source_and_preserves_hidden_fields():
    from copy import deepcopy
    from app.performance.self_summary_service import project_reference_content
    source = {"content": [{"content_id": "feedback", "type": "custom", "name": "来源名称", "description": "来源描述",
        "settings": {"allowView": False, "hideDescription": True}, "items": [
            {"id": "answer", "kind": "fill", "label": "原名称", "hint": "原描述", "settings": {"allowView": False, "hideName": True}},
            {"id": "hidden", "kind": "fill", "settings": {"mode": "hidden"}},
            {"id": "notice", "kind": "prompt", "prompt": {"content": "可见说明", "onlyWhenFilling": True}},
        ]}]}
    relation = {"reference_settings": {"content_settings": {"feedback": {
        "root": {"allowView": True, "hideDescription": False},
        "items": {"answer": {"allowView": True, "hideName": False}, "hidden": {"allowView": True}, "notice": {"onlyWhenFilling": False}},
    }}}}
    before = deepcopy((source, relation))
    schema, answers = project_reference_content(source, relation, {"answer": "公开答案", "hidden": "不得返回"})
    assert schema[0]["description"] == "来源描述"
    assert [field["id"] for field in schema[0]["fields"]] == ["answer"]
    assert schema[0]["fields"][0]["label"] == "原名称"
    assert "可见说明" in str(schema)
    assert answers == {"answer": "公开答案"}
    assert (source, relation) == before
    assert project_reference_content(source, {**relation, "settings": {"allowView": False}}, {"answer": "不得返回"}) == ([], {})


def test_reference_projection_applies_relation_visibility_without_mutating_source():
    from copy import deepcopy
    from app.performance.self_summary_service import project_reference_content

    source = {
        "content": [{
            "content_id": "summary", "content_slot": "fill", "type": "custom",
            "questionType": "text", "name": "来源模块", "description": "来源说明",
            "settings": {}, "items": [
                {"id": "readonly", "kind": "fill", "label": "只读题", "hint": "题目描述", "settings": {"mode": "view"}},
                {"id": "hidden", "kind": "fill", "label": "隐藏题", "hint": "隐藏描述", "settings": {}},
            ],
        }]
    }
    reference = {
        "content_slot": "reference", "reference_settings": {"content_settings": {
            "summary": {"root": {"allowView": True, "hideName": True, "hideDescription": True},
                        "items": {"readonly": {"allowView": True, "hideName": True, "hideDescription": True},
                                  "hidden": {"allowView": False}}}
        }}
    }
    original = deepcopy((source, reference))
    source_answers = {"readonly": "保留答案", "hidden": "不得返回", "extra": "不得返回"}
    original_answers = deepcopy(source_answers)
    schema, answers = project_reference_content(source, reference, source_answers)
    assert schema[0]["name"] == ""
    assert schema[0]["description"] == ""
    assert [field["id"] for field in schema[0]["fields"]] == ["readonly"]
    field = schema[0]["fields"][0]
    assert field["readonly"] is True
    assert field["label"] == ""
    assert field["placeholder"] == ""
    assert answers == {"readonly": "保留答案"}
    assert source_answers == original_answers
    assert (source, reference) == original

    denied_reference = {"reference_settings": {"content_settings": {"summary": {"root": {"allowView": False}}}}}
    assert project_reference_content(source, denied_reference, {"readonly": "不得返回"}) == ([], {})


@pytest.mark.asyncio
@pytest.mark.parametrize("content_type,question_type,answer", [
    ("work_summary", None, "<p>答案</p>"),
    ("custom", "text", "<p>答案</p>"),
    ("custom", "tag", {"tags": ["a"], "notes": {"a": "<p>答案</p>"}}),
    ("rating", None, "a"),
])
@pytest.mark.parametrize("denial", [None, "root", "item"])
async def test_reference_tabs_project_relation_settings_and_keep_projected_answers(monkeypatch, content_type, question_type, answer, denial):
    from copy import deepcopy
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot

    content = {
        "content_id": "block", "content_slot": "fill", "type": content_type,
        "questionType": question_type, "name": "模块私有名称", "description": "模块私有描述",
        "items": [
            {"id": "visible", "label": "题目私有名称", "hint": "题目私有描述", "settings": {"mode": "fill"}},
            {"id": "hidden", "label": "隐藏定义", "settings": {"mode": "hidden"}},
        ],
        "options": [{"id": "a", "label": "选项"}],
    }
    relation = {
        "content_slot": "reference", "reference_kind": "node", "reference_value": "source",
        "reference_settings": {"content_settings": {"block": {
            "root": {"allowView": denial != "root", "hideName": True, "hideDescription": True},
            "items": {"visible": {"allowView": denial != "item", "hideName": True, "hideDescription": True},
                      "hidden": {"allowView": True}},
        }}},
    }
    node = SimpleNamespace(node_id="target", node_type="evaluation", config={"template": {"content": [relation]}})
    source_node = SimpleNamespace(id=32, node_id="source", node_type="work_summary", name="来源节点", config={"template": {"content": [content]}})
    task = SimpleNamespace(member_snapshot_id=21, target_employee_no="E001", handler_ref="M001")
    source = SimpleNamespace(id=11, status="completed", submitted_at=datetime.now(UTC), answers={"visible": answer, "hidden": "隐藏答案", "extra": "未知答案"})
    project = SimpleNamespace(id=3, cycle_ref="C1")
    source.project_id, source.cycle_ref, source.member_snapshot_id = 3, "C1", 21
    source.node_snapshot_id, source.target_employee_no, source.task_kind = 32, "E001", "work_summary"
    before = deepcopy((node.config, source_node.config, source.answers))

    class Db:
        async def get(self, *_args):
            return None

        async def execute(self, statement):
            model = statement.column_descriptions[0]["entity"]
            values = [source_node] if model is PerformanceProjectNodeSnapshot else [source]
            assert model in {PerformanceProjectNodeSnapshot, PerformanceNodeTask}
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))

    tabs = await projects_router._reference_tabs(task, node, project, "M001", Db())
    assert len(tabs) == 1
    tab = tabs[0]
    assert tab["task_id"] == 11
    assert tab["status"] == "completed"
    assert tab["can_remind"] is False
    if denial:
        assert tab["form_schema"] == []
        assert tab["answers"] == {}
    else:
        section = tab["form_schema"][0]
        assert section["name"] == section["description"] == ""
        assert [field["id"] for field in section["fields"]] == ["visible"]
        field = section["fields"][0]
        assert field["label"] == field["placeholder"] == ""
        assert "description" not in field
        assert tab["answers"] == {"visible": answer}
        assert "私有" not in str(tab)
    assert (node.config, source_node.config, source.answers) == before


async def test_reference_tab_prefers_relation_page_name_over_source_stage_name():
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot

    content = {
        "content_id": "block", "content_slot": "fill", "type": "custom",
        "name": "模块名称", "description": "", "items": [{"id": "visible", "label": "题", "settings": {"mode": "fill"}}],
    }
    relation = {
        "content_slot": "reference", "reference_kind": "node", "reference_value": "source",
        "reference_settings": {"page_name": "引用视图名称", "content_settings": {}},
    }
    node = SimpleNamespace(node_id="target", node_type="evaluation", config={"template": {"content": [relation]}})
    source_node = SimpleNamespace(id=32, node_id="source", node_type="work_summary", name="来源节点", config={"template": {"content": [content]}})
    task = SimpleNamespace(member_snapshot_id=21, target_employee_no="E001", handler_ref="M001")
    source = SimpleNamespace(id=11, status="completed", submitted_at=datetime.now(UTC), answers={"visible": "答"})
    project = SimpleNamespace(id=3, cycle_ref="C1")
    source.project_id, source.cycle_ref, source.member_snapshot_id = 3, "C1", 21
    source.node_snapshot_id, source.target_employee_no, source.task_kind = 32, "E001", "work_summary"

    class Db:
        async def get(self, *_args):
            return None

        async def execute(self, statement):
            model = statement.column_descriptions[0]["entity"]
            values = [source_node] if model is PerformanceProjectNodeSnapshot else [source]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))

    tabs = await projects_router._reference_tabs(task, node, project, "M001", Db())
    assert tabs[0]["node_name"] == "引用视图名称"
    relation["reference_settings"].pop("page_name")
    tabs = await projects_router._reference_tabs(task, node, project, "M001", Db())
    assert tabs[0]["node_name"] == "来源节点"


def test_task_content_page_name_prefers_snapshot_then_falls_back_without_renaming_node():
    from app.performance.projects_router import _task_content_page_name

    node = SimpleNamespace(name="流程节点名称", config={"template": {"content_page_name": "快照页面名称"}})
    assert _task_content_page_name(node) == "快照页面名称"
    assert node.name == "流程节点名称"
    node.config = {"template": {}}
    assert _task_content_page_name(node) == "流程节点名称"


async def _resolved(value):
    return value


def calibration_phase_time_settings():
    return {
        "node_settings": {"calibration-1": {"calibration": {"phases": [
            {"phase_id": "first", "rules": []}, {"phase_id": "second", "rules": []},
        ]}}},
        "node_times": {"calibration-1": {"phase_times": {
            "first": {"start_at": "2026-10-01T09:00+08:00", "end_at": "2026-10-05T18:00+08:00"},
            "second": {"start_at": "2026-10-06T09:00+08:00", "end_at": "2026-10-10T18:00+08:00"},
        }}},
    }


def test_calibration_phase_times_round_trip_through_payload_and_response():
    from copy import deepcopy
    original = calibration_phase_time_settings()
    payload = deepcopy(original)
    normalized = PerformanceProjectService._validate_flow_settings(payload)
    timing = normalized["node_times"]["calibration-1"]
    assert timing["start_at"] == original["node_times"]["calibration-1"]["phase_times"]["first"]["start_at"]
    assert timing["end_at"] == original["node_times"]["calibration-1"]["phase_times"]["second"]["end_at"]
    assert timing["phase_times"] == original["node_times"]["calibration-1"]["phase_times"]
    assert payload == original
    assert PerformanceProjectService._validate_flow_settings(normalized) == normalized
    _, _, _, saved = PerformanceProjectService._validate_payload({"name": "校准项目", "flow_settings": normalized})
    target = project()
    target.settings = saved
    from app.performance.calibration_service import canonical_flow
    assert PerformanceProjectService.serialize(target)["flow_settings"] == canonical_flow(normalized, target.id)


@pytest.mark.parametrize("change,message", [
    (lambda flow: flow["node_times"]["calibration-1"]["phase_times"]["second"].update(end_at="2026-10-06T08:00+08:00"), "第 2 阶段"),
    (lambda flow: flow["node_times"]["calibration-1"]["phase_times"]["second"].update(start_at="invalid"), "时间格式"),
    (lambda flow: flow["node_times"]["calibration-1"]["phase_times"].update(unknown={}), "不一致"),
    (lambda flow: flow["node_times"]["calibration-1"].update(phase_times=[]), "格式不正确"),
    (lambda flow: flow["node_times"]["calibration-1"]["phase_times"]["first"].update(unexpected="value"), "格式不正确"),
    (lambda flow: flow["node_settings"]["calibration-1"]["calibration"]["phases"][1].update(phase_id="first"), "标识"),
    (lambda flow: flow["node_settings"]["calibration-1"]["calibration"]["phases"][1].update(phase_id=""), "标识"),
])
def test_calibration_phase_times_reject_invalid_values(change, message):
    flow = calibration_phase_time_settings()
    change(flow)
    with pytest.raises(ProjectValidationError, match=message):
        PerformanceProjectService._validate_flow_settings(flow)


def test_calibration_phase_times_allow_partial_drafts_without_inventing_an_envelope():
    flow = calibration_phase_time_settings()
    flow["node_times"]["calibration-1"]["phase_times"].pop("second")
    timing = PerformanceProjectService._validate_flow_settings(flow)["node_times"]["calibration-1"]
    assert timing["phase_times"]["second"] == {"start_at": "", "end_at": ""}
    assert timing["start_at"] == timing["end_at"] == ""


def test_calibration_phase_times_drop_orphan_entries_without_calibration_config():
    # 历史残留：node_times 带 phase_times 但 node_settings 无对应校准配置，直接收敛不报错
    flow = calibration_phase_time_settings()
    flow["node_times"]["orphan-node"] = {"start_at": "", "end_at": "", "phase_times": {"phase-1": {"start_at": "2026-10-01T09:00+08:00", "end_at": "2026-10-05T18:00+08:00"}}}
    normalized = PerformanceProjectService._validate_flow_settings(flow)
    assert "phase_times" not in normalized["node_times"]["orphan-node"]
    assert "phase_times" in flow["node_times"]["orphan-node"]
    # 节点存在于 node_settings 但 calibration 为空（无 phases）时同样收敛
    flow2 = calibration_phase_time_settings()
    flow2["node_settings"]["calibration-1"] = {}
    flow2["node_times"]["calibration-1"] = {"phase_times": {"phase-1": {"start_at": "", "end_at": ""}}}
    normalized2 = PerformanceProjectService._validate_flow_settings(flow2)
    assert "phase_times" not in normalized2["node_times"]["calibration-1"]


def test_calibration_phase_times_preserve_omitted_map_and_prune_deleted_phase_by_id():
    saved = PerformanceProjectService._validate_flow_settings(calibration_phase_time_settings())
    flow = calibration_phase_time_settings()
    flow["node_times"]["calibration-1"] = {"start_at": "", "end_at": ""}
    flow["node_settings"]["calibration-1"]["calibration"]["phases"].pop(0)
    _, _, _, result = PerformanceProjectService._validate_payload({"name": "校准项目", "flow_settings": flow}, {"flow_settings": saved})
    timing = result["flow_settings"]["node_times"]["calibration-1"]
    assert list(timing["phase_times"]) == ["second"]
    assert timing["start_at"] == saved["node_times"]["calibration-1"]["phase_times"]["second"]["start_at"]
    assert list(saved["node_times"]["calibration-1"]["phase_times"]) == ["first", "second"]


def test_calibration_phase_times_reject_legacy_client_dropping_stable_phase_ids():
    saved = PerformanceProjectService._validate_flow_settings(calibration_phase_time_settings())
    flow = calibration_phase_time_settings()
    for phase in flow["node_settings"]["calibration-1"]["calibration"]["phases"]:
        phase.pop("phase_id")
    flow["node_times"]["calibration-1"].pop("phase_times")
    with pytest.raises(ProjectValidationError, match="刷新项目"):
        PerformanceProjectService._validate_payload({"name": "校准项目", "flow_settings": flow}, {"flow_settings": saved})


def test_calibration_phase_times_use_actual_instants_for_aggregate_range():
    flow = calibration_phase_time_settings()
    times = flow["node_times"]["calibration-1"]["phase_times"]
    times["second"] = {"start_at": "2026-10-01T01:30Z", "end_at": "2026-10-05T11:00Z"}
    timing = PerformanceProjectService._validate_flow_settings(flow)["node_times"]["calibration-1"]
    assert timing["start_at"] == times["first"]["start_at"]
    assert timing["end_at"] == times["second"]["end_at"]


@pytest.mark.asyncio
async def test_calibration_phase_times_real_database_api_round_trip():
    import os
    if os.getenv("RUN_PERFORMANCE_DB_TEST") != "1":
        pytest.skip("显式 RUN_PERFORMANCE_DB_TEST=1 才运行本地数据库回滚验收")
    from datetime import UTC, datetime
    from uuid import uuid4
    import httpx
    from fastapi import FastAPI
    from sqlalchemy import select
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool
    from app.performance import projects_router
    from app.performance.models import PerformanceAuditEvent, PerformanceCycle, PerformanceProject

    assert make_url(settings.db_url_async).host in {"localhost", "127.0.0.1"}, "只允许本地开发数据库"
    engine = create_async_engine(settings.db_url_async, poolclass=NullPool)
    reference = f"test:phase-times:{uuid4().hex}"
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
            try:
                cycle = PerformanceCycle(cycle_ref=reference, name="阶段日期回滚验收", period_year=2026, period_type="CUSTOM", start_at=datetime(2026, 10, 1, tzinfo=UTC), end_at=datetime(2026, 11, 1, tzinfo=UTC), lock_rule="IMMEDIATE", created_by_type="PORTAL_USER", created_by_ref="1")
                target = PerformanceProject(project_ref=reference, cycle_ref=reference, name="阶段日期回滚验收", status="DRAFT", administrators=[], settings={})
                session.add(cycle)
                await session.flush()
                session.add(target)
                await session.commit()
                project_id = target.id
                app = FastAPI()
                app.include_router(projects_router.router, prefix="/api/v1")
                app.dependency_overrides[projects_router.get_session] = lambda: session
                app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    url = f"/api/v1/performance/projects/{project_id}"
                    response = await client.patch(url, json={"name": target.name, "flow_settings": calibration_phase_time_settings()})
                    assert response.status_code == 200, response.text
                    saved = response.json()["flow_settings"]
                    session.expunge_all()
                    persisted = await session.scalar(select(PerformanceProject.settings).where(PerformanceProject.id == project_id))
                    assert persisted["flow_settings"] == saved
                    audit = await session.scalar(select(PerformanceAuditEvent).where(PerformanceAuditEvent.subject_ref == reference))
                    assert audit.event_type == "PERFORMANCE_PROJECT_UPDATED"
                    assert audit.after_state["flow_settings"] == saved
                    reopened = await client.get(url)
                    assert reopened.status_code == 200
                    assert reopened.json()["flow_settings"] == saved
                    saved["node_settings"]["calibration-1"]["calibration"]["phases"].pop(0)
                    saved["node_times"]["calibration-1"]["phase_times"].pop("first")
                    response = await client.patch(url, json={"name": "阶段日期回滚验收", "flow_settings": saved})
                    assert response.status_code == 200, response.text
                    remaining = response.json()["flow_settings"]["node_times"]["calibration-1"]
                    assert list(remaining["phase_times"]) == ["second"]
                    assert remaining["start_at"] == remaining["phase_times"]["second"]["start_at"]
                    invalid = calibration_phase_time_settings()
                    invalid["node_times"]["calibration-1"]["phase_times"]["second"]["end_at"] = "2026-10-01T00:00"
                    assert (await client.patch(url, json={"name": "阶段日期回滚验收", "flow_settings": invalid})).status_code == 422
                    assert (await client.get(url)).json()["flow_settings"]["node_times"]["calibration-1"] == remaining
                    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
                    assert (await client.get(url)).status_code == 403
                    assert (await client.patch(url, json={"name": "无权", "flow_settings": saved})).status_code == 403
            finally:
                await session.close()
                await transaction.rollback()
        async with engine.connect() as connection:
            assert await connection.scalar(select(PerformanceProject.id).where(PerformanceProject.project_ref == reference)) is None
            assert await connection.scalar(select(PerformanceCycle.id).where(PerformanceCycle.cycle_ref == reference)) is None
    finally:
        await engine.dispose()


def _snapshot_filter_people():
    from app.performance.snapshot_service import RosterAuthorizationInput, build_snapshot_people
    return [SimpleNamespace(**vars(person)) for person in build_snapshot_people([
        RosterAuthorizationInput(employee_no="E1", display_name="员工一", bu="技术BU", company_org="集团", department="研发", employee_type="正式员工", employment_status="在职", job_family="技术", job_category="研发", position_level="P6", standard_position="软件工程师", hire_date=date(2020, 1, 1)),
        RosterAuthorizationInput(employee_no="E2", display_name="员工二", company_org="集团", department="研发", employee_type="正式员工", employment_status="离职", job_family="技术", job_category="研发", position_level="P6", standard_position="软件工程师", hire_date=date(2021, 1, 1), departure_date=date(2026, 10, 1)),
        RosterAuthorizationInput(employee_no="E3", display_name="员工三", company_org="集团", department="销售", employment_status="离职", job_family="营销", departure_date=date(2026, 10, 31)),
        RosterAuthorizationInput(employee_no="E4", display_name="区间外", employment_status="离职", job_family="区间外", departure_date=date(2026, 9, 30)),
        RosterAuthorizationInput(employee_no="E5", display_name="空离职日期", employment_status="离职", job_family="无日期"),
    ])]


def _snapshot_filter_cycle(mode="REPORT_ONLY"):
    return SimpleNamespace(cycle_ref="cycle:one", leaver_enabled=True, leaver_start_date=date(2026, 10, 1), leaver_end_date=date(2026, 10, 31), leaver_participation_mode=mode)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["DRAFT", "LOCKED"])
async def test_six_field_options_use_cycle_snapshot_and_keep_allowed_leavers(monkeypatch, status):
    from app.performance import project_service
    from app.performance.models import PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson

    people = _snapshot_filter_people()
    people[0].live_employment_status = "离职"

    async def forbidden_roster(*_args):
        raise AssertionError("候选和预览禁止回查实时花名册")
    monkeypatch.setattr(project_service, "_canonical_roster_rows", forbidden_roster)

    class Db:
        async def scalar(self, statement):
            assert statement.column_descriptions[0]["entity"] is PerformanceAuthorizationSnapshot
            assert "status" not in statement.compile().params
            return SimpleNamespace(id=7, status=status)
        async def execute(self, statement):
            assert statement.column_descriptions[0]["entity"] is PerformanceAuthorizationSnapshotPerson
            assert statement.compile().params["snapshot_id_1"] == 7
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: people))

    service = PerformanceProjectService(Db())
    cycle = _snapshot_filter_cycle()
    options = await service.evaluator_options(cycle)
    assert set(options) == {"organization_tree", "people", "employee_types", "hire_date_range", "employment_statuses", "job_families", "job_categories", "position_levels", "standard_positions", "departure_date_range"}
    assert [item["value"] for item in options["people"]] == ["E1", "E2", "E3"]
    for key, values in {"employment_statuses": ["在职", "离职"], "job_families": sorted(["技术", "营销"]), "job_categories": ["研发"], "position_levels": ["P6"], "standard_positions": ["软件工程师"]}.items():
        assert options[key] == [{"value": value, "label": value} for value in values]
    assert options["departure_date_range"] == {"min": "2026-10-01", "max": "2026-10-31"}
    rules = {"groups": [{"conditions": [{"field": "employment_status", "operator": "include", "values": ["在职"]}]}]}
    assert await service.evaluator_count(cycle, rules) == 1
    cycle.leaver_enabled = False
    options = await service.evaluator_options(cycle)
    assert [item["value"] for item in options["people"]] == ["E1"]
    assert options["departure_date_range"] == {"min": None, "max": None}


@pytest.mark.parametrize("field,value", [("employment_status", "离职"), ("job_family", "技术"), ("job_category", "研发"), ("position_level", "P6"), ("standard_position", "软件工程师")])
@pytest.mark.parametrize("operator", ["include", "exclude"])
def test_six_field_text_filters_match_and_round_trip(field, value, operator):
    condition = {"field": field, "operator": operator, "values": [value, " 另一个值 ", value]}
    rules = PerformanceProjectService._validate_rules({"groups": [{"conditions": [condition]}]})
    assert rules["groups"][0]["conditions"][0]["values"] == [value, "另一个值"]
    target = project()
    _, _, _, target.settings = PerformanceProjectService._validate_payload({"name": target.name, "evaluator_rules": rules})
    assert PerformanceProjectService.serialize(target)["evaluator_rules"] == rules
    people = [SimpleNamespace(employee_no="match", **{field: value}), SimpleNamespace(employee_no="other", **{field: "其他"})]
    assert [person.employee_no for person in PerformanceProjectService._select_people(people, target.settings)] == (["match"] if operator == "include" else ["other"])


@pytest.mark.parametrize("operator,expected", [("before", [True, False, False]), ("not_before", [False, True, True]), ("after", [False, False, True]), ("not_after", [True, True, False])])
def test_departure_date_uses_same_comparisons_as_hire_date(operator, expected):
    from app.performance.project_service import _matches_scope_condition, _matches_start_project_condition
    condition = {"field": "departure_date", "operator": operator, "values": ["2026-10-15"]}
    rules = {"groups": [{"conditions": [condition]}]}
    assert PerformanceProjectService._validate_rules(rules) == rules
    for matcher in [_matches_scope_condition, _matches_start_project_condition]:
        assert [matcher({"departure_date": date(2026, 10, day)}, condition) for day in [14, 15, 16]] == expected
        assert not matcher({"departure_date": None}, condition)


@pytest.mark.asyncio
@pytest.mark.parametrize("frozen_bu", [None, "启动BU"])
async def test_project_audience_preserves_bu_from_member_not_updated_cycle(frozen_bu):
    from unittest.mock import AsyncMock
    from app.performance.models import PerformanceAuthorizationSnapshotPerson, PerformanceProjectMember, PerformanceNodeTask

    member = SimpleNamespace(employee_no="E1", display_name="员工", bu=frozen_bu)
    source = SimpleNamespace(employee_no="E1", bu="后续周期BU")
    snapshot = SimpleNamespace(id=7, source_snapshot_id=8, source_filter={"task_generation_employee_nos": ["E1"]})
    async def execute(statement):
        entity = statement.column_descriptions[0]["entity"]
        values = [member] if entity is PerformanceProjectMember else [source] if entity is PerformanceAuthorizationSnapshotPerson else []
        assert entity in {PerformanceProjectMember, PerformanceAuthorizationSnapshotPerson, PerformanceNodeTask}
        return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
    db = SimpleNamespace(scalar=AsyncMock(return_value=snapshot), execute=execute)
    people, task_people, reports = await PerformanceProjectService(db).project_audience(SimpleNamespace(id=1, evaluated_count=1))
    assert len(people) == 1 and people[0].bu == frozen_bu
    assert task_people == people and reports == []
    assert member.bu == frozen_bu and source.bu == "后续周期BU"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,expected_tasks", [("REPORT_ONLY", {"E1"}), ("CREATE_TASK", {"E1", "E2"})])
async def test_preview_and_actual_start_share_six_field_snapshot_filters(monkeypatch, mode, expected_tasks):
    from app.performance import project_service, models
    from app.performance.snapshot_service import PerformanceAuthorizationSnapshotService
    people = _snapshot_filter_people()
    cycle = _snapshot_filter_cycle(mode)
    snapshot = SimpleNamespace(id=7, status="LOCKED")
    target = project()
    target.settings = {
        "template_id": 11,
        "evaluator_rules": {"groups": [
            {"conditions": [{"field": field, "operator": "include", "values": [value]} for field, value in [("employment_status", "离职"), ("job_family", "技术"), ("job_category", "研发"), ("position_level", "P6"), ("standard_position", "软件工程师")]] + [{"field": "departure_date", "operator": "not_before", "values": ["2026-10-01"]}]},
            {"conditions": [{"field": "employment_status", "operator": "include", "values": ["在职"]}]},
        ]},
        "scope_rules": {"groups": [{"conditions": [{"field": "department", "operator": "include", "values": ["集团/研发"]}]}]},
        "configuration_completed": True,
        "flow_settings": {"node_settings": {"view": {"result_view": {"automatic_enabled": True}}}, "node_times": {
            "summary": {"start_at": "2099-01-01T00:00:00Z", "end_at": "2099-01-02T00:00:00Z"},
            "view": {"start_at": "2099-01-03T00:00:00Z", "appeal_deadline": "2099-01-04T00:00:00Z"},
        }},
    }
    workflow = SimpleNamespace(content_library=[], nodes=[
        {"node_id": "summary", "node_type": "work_summary", "name": "总结", "include_final_result": True, "executor_types": ["SUBJECT"]},
        {"node_id": "view", "node_type": "result_view", "name": "结果"},
    ])

    class Db:
        def __init__(self):
            self.added = []
        async def scalar(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            return cycle if entity is models.PerformanceCycle else snapshot if entity is models.PerformanceAuthorizationSnapshot else None
        async def execute(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            if entity is models.PerformanceAuthorizationSnapshot:
                return SimpleNamespace(scalar_one_or_none=lambda: snapshot)
            values = people if entity is models.PerformanceAuthorizationSnapshotPerson else []
            if entity is models.PerformanceRole:
                values = [SimpleNamespace(code="assessment.reviewee", role_type="ASSESSMENT", is_system=True, is_active=True)]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
        async def get(self, entity, key):
            assert entity is models.PerformanceTemplateWorkflow and key == 11
            return workflow
        def add(self, obj):
            self.added.append(obj)
            if hasattr(obj, "id") and obj.id is None:
                obj.id = len(self.added)
        async def flush(self):
            pass
        async def commit(self):
            pass
        async def refresh(self, _obj, **kwargs):
            pass

    async def forbidden_roster(*_args):
        raise AssertionError("启动和预览禁止读取实时花名册")
    monkeypatch.setattr(project_service, "_canonical_roster_rows", forbidden_roster)
    db = Db()
    service = PerformanceProjectService(db)
    matched, tasks, reports = await service.preview_people(cycle, target.settings)
    assert {person.employee_no for person in matched} == {"E1", "E2"}
    assert {person.employee_no for person in tasks} == expected_tasks
    await PerformanceAuthorizationSnapshotService(db).sync_employment_statuses(cycle.cycle_ref, {"E1": "离职", "E2": "在职"})
    after, after_tasks, _ = await service.preview_people(cycle, target.settings)
    assert after == matched and after_tasks == tasks
    snapshot.status = "DRAFT"
    with pytest.raises(ProjectValidationError, match="尚未锁定"):
        await service.start_project(target, actor_type="PORTAL_USER", actor_id=1)
    assert db.added == []
    snapshot.status = "LOCKED"
    await service.start_project(target, actor_type="PORTAL_USER", actor_id=1)
    members = [obj for obj in db.added if isinstance(obj, models.PerformanceProjectMember)]
    generated = [obj for obj in db.added if isinstance(obj, models.PerformanceNodeTask)]
    assert {person.employee_no for person in members} == {person.employee_no for person in matched}
    assert {person.employee_no: person.employment_status for person in members} == {"E1": "在职", "E2": "离职"}
    assert {person.employee_no: person.bu for person in members} == {"E1": "技术BU", "E2": None}
    assert all(person.organization_ref == "集团/研发" for person in members)
    assert {task.target_employee_no for task in generated} == expected_tasks
    assert target.status == "STARTED"


@pytest.mark.asyncio
async def test_six_field_rules_post_patch_get_and_live_status_reopen(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from app.performance import projects_router, models
    from app.performance.snapshot_service import PerformanceAuthorizationSnapshotService
    cycle = _snapshot_filter_cycle()
    people = _snapshot_filter_people()
    snapshot = SimpleNamespace(id=7, status="DRAFT")

    class Db:
        def __init__(self):
            self.project = None
        async def scalar(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            return snapshot if entity is models.PerformanceAuthorizationSnapshot else cycle if entity is models.PerformanceCycle else None
        async def execute(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            if entity is models.PerformanceAuthorizationSnapshot:
                return SimpleNamespace(scalar_one_or_none=lambda: snapshot)
            values = people if entity is models.PerformanceAuthorizationSnapshotPerson else []
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
        async def get(self, _entity, _key):
            return None
        def add(self, obj):
            if isinstance(obj, models.PerformanceProject):
                obj.id = 41
                self.project = obj
        async def flush(self):
            pass
        async def commit(self):
            pass
        async def refresh(self, _obj, **kwargs):
            pass
    db = Db()
    async def get_cycle(*_args):
        return cycle
    async def get_project(*_args):
        return db.project
    monkeypatch.setattr(projects_router, "_get_cycle", get_cycle)
    monkeypatch.setattr(projects_router, "_get_project", get_project)
    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_session] = lambda: db
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    conditions = [{"field": field, "operator": "include", "values": [value]} for field, value in [("employment_status", "离职"), ("job_family", "技术"), ("job_category", "研发"), ("position_level", "P6"), ("standard_position", "软件工程师")]]
    rules = {"groups": [{"conditions": [*conditions, {"field": "departure_date", "operator": "not_after", "values": ["2026-10-31"]}]}]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        created = await client.post("/api/v1/performance/cycles/1/projects", json={"name": "六字段筛选", "evaluator_rules": rules})
        assert created.status_code == 201, created.text
        assert created.json()["evaluator_rules"] == rules and created.json()["evaluated_count"] == 0
        url = "/api/v1/performance/projects/41"
        assert (await client.get(url)).json()["evaluator_rules"] == rules
        await PerformanceAuthorizationSnapshotService(db).sync_employment_statuses(cycle.cycle_ref, {"E2": "在职"})
        preview = await client.post("/api/v1/performance/cycles/1/evaluator-preview/people", json={"evaluator_rules": rules})
        assert preview.status_code == 200 and preview.json()["total"] == 1
        assert preview.json()["items"][0]["employment_status"] == "离职"
        assert preview.json()["items"][0]["live_employment_status"] == "在职"
        changed = {"groups": [{"conditions": [{"field": "employment_status", "operator": "include", "values": ["在职"]}]}]}
        updated = await client.patch(url, json={"name": "六字段筛选", "evaluator_rules": changed})
        assert updated.status_code == 200, updated.text
        assert updated.json()["evaluated_count"] == 1
        assert (await client.get(url)).json()["evaluator_rules"] == changed
        assert db.project.settings["evaluator_rules"] == changed


@pytest.mark.asyncio
async def test_snapshot_filter_http_rejections_permissions_and_missing_snapshot(monkeypatch):
    import httpx
    from fastapi import FastAPI
    from app.performance import projects_router
    cycle = _snapshot_filter_cycle()
    target = project()

    class Db:
        async def scalar(self, statement):
            from app.performance.models import PerformanceCycle
            return cycle if statement.column_descriptions[0]["entity"] is PerformanceCycle else None
        async def execute(self, _statement):
            raise AssertionError("缺失快照或非法条件不能查询人员")
        async def rollback(self):
            pass
    async def get_cycle(*_args):
        return cycle
    async def get_project(*_args):
        return target
    monkeypatch.setattr(projects_router, "_get_cycle", get_cycle)
    monkeypatch.setattr(projects_router, "_get_project", get_project)
    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_session] = lambda: Db()
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    base = "/api/v1/performance/cycles/1"
    valid_rules = {"groups": [{"conditions": [{"field": "standard_position", "operator": "include", "values": ["工程师"]}]}]}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        for url in [base + "/evaluator-preview", base + "/evaluator-preview/people"]:
            response = await client.post(url, json={"evaluator_rules": valid_rules})
            assert response.status_code == 422 and "快照不存在" in response.json()["detail"]
        response = await client.get(base + "/evaluator-options")
        assert response.status_code == 422 and "快照不存在" in response.json()["detail"]
        with pytest.raises(ProjectValidationError, match="快照不存在"):
            await PerformanceProjectService(Db()).start_project(target, actor_type="PORTAL_USER", actor_id=1)
        invalid = [
            {"field": [], "operator": "include", "values": ["在职"]},
            {"field": "employment_status", "operator": [], "values": ["在职"]},
            {"field": "live_employment_status", "operator": "include", "values": ["在职"]},
            *[{"field": field, "operator": "before", "values": ["2026-10-01"]} for field in ["employment_status", "job_family", "job_category", "position_level", "standard_position"]],
            *[{"field": "departure_date", "operator": "not_before", "values": values} for values in [[], ["2026-02-30"], ["2026-1-01"], ["2026-10-01", "2026-10-31"], None]],
            {"field": "departure_date", "operator": "include", "values": ["2026-10-01", "2026-10-31"]},
            *[{"field": "job_family", "operator": "include", "values": values} for values in [None, "技术", [], [None]]],
        ]
        for condition in invalid:
            rules = {"groups": [{"conditions": [condition]}]}
            for url in [base + "/evaluator-preview", base + "/evaluator-preview/people"]:
                assert (await client.post(url, json={"evaluator_rules": rules})).status_code == 422
            for method, url in [(client.post, base + "/projects"), (client.patch, "/api/v1/performance/projects/1")]:
                assert (await method(url, json={"name": "筛选", "evaluator_rules": rules})).status_code == 422
        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
        assert (await client.get(base + "/evaluator-options")).status_code == 403
        for url in [base + "/evaluator-preview", base + "/evaluator-preview/people"]:
            assert (await client.post(url, json={"evaluator_rules": valid_rules})).status_code == 403
        assert (await client.post(base + "/projects", json={"name": "筛选", "evaluator_rules": valid_rules})).status_code == 403
        assert (await client.patch("/api/v1/performance/projects/1", json={"name": "筛选", "evaluator_rules": valid_rules})).status_code == 403

@pytest.mark.parametrize("phase_id", ["__proto__", "constructor", "prototype", "with space", "x" * 97])
def test_calibration_phase_times_reject_unsafe_phase_ids(phase_id):
    flow = calibration_phase_time_settings()
    flow["node_settings"]["calibration-1"]["calibration"]["phases"][0]["phase_id"] = phase_id
    with pytest.raises(ProjectValidationError, match="标识"):
        PerformanceProjectService._validate_flow_settings(flow)


def test_calibration_phase_times_derive_window_instead_of_trusting_stale_node_dates():
    flow = calibration_phase_time_settings()
    flow["node_times"]["calibration-1"].update(start_at="2026-11-30T00:00", end_at="2026-01-01T00:00")
    normalized = PerformanceProjectService._validate_flow_settings(flow)["node_times"]["calibration-1"]
    assert normalized["start_at"] == flow["node_times"]["calibration-1"]["phase_times"]["first"]["start_at"]
    assert normalized["end_at"] == flow["node_times"]["calibration-1"]["phase_times"]["second"]["end_at"]


def _calibration_people():
    return {
        key: SimpleNamespace(
            employee_no=key,
            direct_supervisor_employee_no=manager,
            company_org="集团",
            department="新疆事业部" if key in {"E1", "E2"} else "华东事业部",
            department_2="研发部" if key == "E1" else "销售部",
            department_3=None,
            department_4=None,
            department_5=None,
            hire_date={"E1": date(2026, 2, 1), "E2": date(2025, 12, 1)}.get(key),
        )
        for key, manager in [("C1", None), ("M1", "C1"), ("E1", "M1"), ("E2", "C1"), ("E3", None)]
    }


def _calibration_rules(scope="RULE", values=None):
    return {"node_settings": {"calibration-1": {"calibration": {"phases": [{"phase_id": "first", "rules": [{"subject_groups": [{"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["C1"]}]}], "scope": scope, "scope_groups": [{"conditions": [{"field": "calibrator_relation", "operator": "INCLUDE", "values": values or ["ALL_SUBORDINATES"]}]}], "allow_authorize": False}]}]}}}}


@pytest.mark.parametrize(("relations", "expected"), [(["ALL_SUBORDINATES"], {"E1", "E2"}), (["DIRECT_SUBORDINATES"], {"E2"}), (["INDIRECT_SUBORDINATES"], {"E1"})])
def test_calibration_scope_uses_selected_project_members_and_snapshot_relationships(relations, expected):
    from app.performance.calibration_service import resolve_calibration
    result = resolve_calibration({"node_id": "calibration-1"}, _calibration_rules(values=relations), _calibration_people(), ["E1", "E2", "E3"])
    assert result["role_code"] == "assessment.calibrator"
    assert {item["employee_no"] for item in result["phases"][0]["assignments"]} == expected
    assert result["assigned_count"] == len(expected)
    assert result["unassigned_count"] == 3 - len(expected)


def test_calibration_scope_supports_department_employee_and_hire_date_snapshot_filters():
    from app.performance.calibration_service import resolve_calibration
    config = _calibration_rules()
    config["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]["scope_groups"] = [{"conditions": [
        {"field": "department", "operator": "INCLUDE", "values": ["集团/新疆事业部"]},
        {"field": "employee", "operator": "EXCLUDE", "values": ["E2"]},
        {"field": "hire_date", "operator": "not_before", "values": ["2026-01-01"]},
    ]}]
    result = resolve_calibration({"node_id": "calibration-1"}, config, _calibration_people(), ["E1", "E2", "E3"])
    assert {item["employee_no"] for item in result["phases"][0]["assignments"]} == {"E1"}


def test_calibration_project_all_deduplicates_overlapping_rules_and_phases():
    from copy import deepcopy
    from app.performance.calibration_service import resolve_calibration
    config = _calibration_rules("PROJECT_ALL")
    phases = config["node_settings"]["calibration-1"]["calibration"]["phases"]
    phases[0]["rules"].append(deepcopy(phases[0]["rules"][0]))
    phases.append({**deepcopy(phases[0]), "phase_id": "second"})
    result = resolve_calibration({"node_id": "calibration-1"}, config, _calibration_people(), ["E1", "E3"])
    assert [len(phase["assignments"]) for phase in result["phases"]] == [2, 2]
    assert result["assigned_count"] == 2


def test_calibration_empty_default_is_unassigned_and_cannot_start():
    from app.performance.calibration_service import resolve_calibration
    config = _calibration_rules()
    config["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0].pop("subject_groups")
    result = resolve_calibration({"node_id": "calibration-1"}, config, _calibration_people(), ["E1"])
    assert result["assigned_count"] == 0
    with pytest.raises(ValueError, match="明确指定校准人"):
        resolve_calibration({"node_id": "calibration-1"}, config, _calibration_people(), ["E1"], require_complete=True)


def test_calibration_rejects_unknown_employee_and_cycles_do_not_expand_scope():
    from app.performance.calibration_service import resolve_calibration
    people = _calibration_people()
    people["C1"].direct_supervisor_employee_no = "M1"
    result = resolve_calibration({"node_id": "calibration-1"}, _calibration_rules(), people, ["E3"])
    assert result["assigned_count"] == 0
    del people["C1"]
    with pytest.raises(ValueError, match="周期人员快照"):
        resolve_calibration({"node_id": "calibration-1"}, _calibration_rules(), people, ["E1"])


def test_calibration_task_creation_preserves_each_phase_and_frozen_scope():
    from datetime import UTC, datetime
    from app.performance.calibration_service import resolve_calibration, calibration_task_scope
    from app.performance.models import PerformanceNodeTask
    from copy import deepcopy
    config = _calibration_rules("PROJECT_ALL")
    phases = config["node_settings"]["calibration-1"]["calibration"]["phases"]
    phases.append({**deepcopy(phases[0]), "phase_id": "second"})
    resolved = resolve_calibration({"node_id": "calibration-1"}, config, _calibration_people(), ["E1"])
    added = []
    node = SimpleNamespace(id=12, project_id=1, node_type="calibration", config={"calibration": resolved})
    timing = {"phase_times": {phase: {"start_at": "2026-10-01T00:00:00Z", "end_at": "2026-10-05T00:00:00Z"} for phase in ("first", "second")}}
    PerformanceProjectService(SimpleNamespace(add=added.append))._add_calibration_tasks(project(), SimpleNamespace(id=4), node, resolved, timing)
    assert len(added) == 2
    assert all(isinstance(task, PerformanceNodeTask) and calibration_task_scope(task, node) for task in added)
    assert {task.phase_id for task in added} == {"first", "second"}
    assert added[0].due_at == datetime(2026, 10, 5, tzinfo=UTC)
    added[0].project_id = 2
    assert not calibration_task_scope(added[0], node)
    added[0].project_id = 1
    added[0].phase_id = "forged"
    assert not calibration_task_scope(added[0], node)
    added[0].phase_id = "first"
    added[0].target_employee_no = "E3"
    assert not calibration_task_scope(added[0], node)


@pytest.mark.asyncio
async def test_started_calibration_rules_cannot_be_changed(monkeypatch):
    target = project("STARTED")
    target.settings = {"flow_settings": _calibration_rules()}
    async def allow(*args):
        return None
    service = PerformanceProjectService(object())
    monkeypatch.setattr(service, "_validate_manual_opening_policy", allow)
    from app.performance.calibration_service import CalibrationConflict
    with pytest.raises(CalibrationConflict) as error:
        await service.update_project(target, {"flow_settings": {"node_settings": {}}}, actor_type="PORTAL_USER", actor_id=1)
    assert error.value.code == "CALIBRATION_PHASE_CLOSED"


@pytest.mark.asyncio
async def test_calibration_preview_denies_other_project(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router
    async def get_project(*args):
        return project()
    monkeypatch.setattr(projects_router, "_get_project", get_project)
    with pytest.raises(HTTPException) as error:
        await projects_router.calibration_preview(1, ProjectPayload(name="项目一"), context(refs=("project:other",)), object())
    assert error.value.status_code == 403


def test_calibration_single_rule_matching_counts_or_unions_and_group_and():
    from app.performance.calibration_service import match_calibration_rule, resolve_calibration

    people = _calibration_people()
    rule = {"subject_groups": [
        {"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["C1", "M1", "E3"]},
                        {"field": "employee", "operator": "EXCLUDE", "values": ["M1"]}]},
        {"conditions": [{"field": "employee", "operator": "INCLUDE", "values": ["C1", "M1"]}]},
    ], "scope": "RULE", "scope_groups": [
        {"conditions": [{"field": "calibrator_relation", "operator": "INCLUDE", "values": ["ALL_SUBORDINATES"]}]},
        {"conditions": [{"field": "calibrator_relation", "operator": "INCLUDE", "values": ["DIRECT_SUBORDINATES"]},
                        {"field": "department", "operator": "INCLUDE", "values": ["集团/新疆事业部"]},
                        {"field": "hire_date", "operator": "not_before", "values": ["2026-01-01"]},
                        {"field": "employee", "operator": "EXCLUDE", "values": ["E2"]}]},
    ]}
    result = match_calibration_rule(rule, people, ["E1", "E2", "E3", "E1"])
    assert result["subject_group_counts"] == [1, 2]
    assert result["scope_group_counts"] == [2, 1]
    assert result["selected"] == ["E1", "E2"] and result["total_count"] == 2
    assert {(row["handler_ref"], row["employee_no"]) for row in result["assignments"]} == {("C1", "E1"), ("C1", "E2"), ("M1", "E1")}
    resolved = resolve_calibration({"node_id": "calibration-1"}, _calibration_rule_settings(rule), people, ["E1", "E2", "E3"])
    assert resolved["phases"][0]["rule_sources"][0]["assignments"] == result["assignments"]
    assert resolved["assigned_count"] == result["total_count"]


@pytest.mark.parametrize("case,expected_subject,expected_selected", [
    ("all", [1], ["E1", "E2"]),
    ("no_handler", [], []),
    ("empty_members", [0], []),
])
def test_calibration_single_rule_project_all_and_empty_counts(case, expected_subject, expected_selected):
    from app.performance.calibration_service import match_calibration_rule

    rule = _calibration_rules("PROJECT_ALL")["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    if case == "no_handler":
        rule.pop("subject_groups")
    result = match_calibration_rule(rule, _calibration_people(), [] if case == "empty_members" else ["E1", "E2", "E1"])
    assert result["subject_group_counts"] == expected_subject
    assert result["scope_group_counts"] == []
    assert result["selected"] == expected_selected
    assert result["total_count"] == len(expected_selected)


@pytest.mark.asyncio
async def test_calibration_single_rule_draft_uses_payload_and_excludes_report_only(monkeypatch):
    from copy import deepcopy
    from unittest.mock import AsyncMock

    people = _calibration_people()
    for no, person in people.items():
        person.display_name = f"快照{no}"
        person.employment_status = "在职"
    people["E2"].employment_status = "离职"
    people["E2"].departure_date = date(2026, 2, 1)
    people["E1"].job_family = "技术"
    people["E1"].job_category = "研发"
    people["E1"].standard_position = "工程师"
    cycle = SimpleNamespace(leaver_enabled=True, leaver_start_date=date(2026, 1, 1),
        leaver_end_date=date(2026, 12, 31), leaver_participation_mode="REPORT_ONLY")
    target = project()
    before = deepcopy(target.settings)
    service = PerformanceProjectService(SimpleNamespace(scalar=AsyncMock(return_value=cycle)))
    monkeypatch.setattr(service, "_cycle_snapshot_people", AsyncMock(return_value=(None, list(people.values()))))
    payload = {"name": "当前草稿", "evaluator_rules": {"groups": [{"conditions": [
        {"field": "employee", "operator": "include", "values": ["E1", "E2"]}]}]}}
    rule = _calibration_rules("PROJECT_ALL")["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    result = await service.calibration_rule_preview(target, payload, rule)
    assert result["total_count"] == 1 and result["selected"] == ["E1"]
    assert result["subject_group_counts"] == [1] and result["scope_group_counts"] == []
    assert result["people"] == [{"employee_no": "E1", "display_name": "快照E1", "direct_supervisor_name": "快照M1",
        "dotted_supervisor_name": None, "organization_ref": "集团/新疆事业部/研发部", "leaf_department": "研发部",
        "department": "新疆事业部", "department_2": "研发部", "job_family": "技术", "job_category": "研发",
        "standard_position": "工程师", "job_sequence": "技术", "job_sub_sequence": "研发", "position_name": "工程师"}]
    assert target.settings == before
    invalid = {**rule, "unknown": True}
    with pytest.raises(ProjectValidationError):
        await service.calibration_rule_preview(target, payload, invalid)
    with pytest.raises(ProjectValidationError, match="周期人员快照"):
        await service.calibration_rule_preview(target, payload, {**rule, "subject_groups": [{"conditions": [
            {"field": "employee", "operator": "INCLUDE", "values": ["UNKNOWN"]}]}]})


@pytest.mark.asyncio
@pytest.mark.parametrize("recorded_task_members", [False, True])
async def test_calibration_single_rule_started_uses_actual_members_and_source_snapshot(monkeypatch, recorded_task_members):
    from copy import deepcopy
    from app.performance.models import PerformanceAuthorizationSnapshotPerson, PerformanceNodeTask, PerformanceProjectMember, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot

    target = project("STARTED")
    target.evaluated_count = 1
    before = deepcopy(target.settings)
    snapshot = SimpleNamespace(id=7, source_snapshot_id=10,
        source_filter={"task_generation_employee_nos": ["E1"]} if recorded_task_members else {})
    people = _calibration_people()
    for no, person in people.items():
        person.display_name = f"来源快照{no}"
    members = [SimpleNamespace(employee_no=no, display_name=f"成员快照{no}", direct_supervisor_employee_no="C1",
        company_org="冻结公司", department="冻结部门", department_2="冻结末级", organization_ref="不采用此缓存路径")
        for no in ["E1", "E2"]]
    frozen = {"assigned_count": 0, "phases": []}

    class Db:
        async def scalar(self, statement):
            assert statement.column_descriptions[0]["entity"] is PerformanceProjectMemberSnapshot
            return snapshot

        async def execute(self, statement):
            model = statement.column_descriptions[0]["entity"]
            if model is PerformanceAuthorizationSnapshotPerson:
                assert statement.compile().params["snapshot_id_1"] == 10
            if model is PerformanceNodeTask:
                assert statement.compile().params["member_snapshot_id_1"] == 7
                assert "revoked_at IS NULL" in str(statement)
            rows = {PerformanceAuthorizationSnapshotPerson: list(people.values()), PerformanceProjectMember: members,
                PerformanceNodeTask: ["E1"], PerformanceProjectNodeSnapshot: [SimpleNamespace(node_id="cal", config={"calibration": frozen})]}[model]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    service = PerformanceProjectService(Db())
    def forbidden(*args, **kwargs):
        raise AssertionError("STARTED preview must not reclassify current cycle or payload audience")
    monkeypatch.setattr(service, "_cycle_snapshot_people", forbidden)
    monkeypatch.setattr(service, "_classify_people", forbidden)
    rule = _calibration_rules()["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    payload = {"name": "未保存新规则", "evaluator_rules": {"groups": []}, "flow_settings": {"node_settings": {}}}
    result = await service.calibration_rule_preview(target, payload, rule)
    assert result["selected"] == ["E1"] and result["subject_group_counts"] == [1]
    assert result["people"][0]["display_name"] == "成员快照E1"
    assert result["people"][0]["direct_supervisor_name"] == "来源快照C1"
    assert result["people"][0]["leaf_department"] == "冻结末级"
    assert result["scope_group_counts"] == [1]
    assert await service.calibration_preview(target, payload) == {"cal": frozen}
    assert target.settings == before and frozen == {"assigned_count": 0, "phases": []}


def test_calibration_single_rule_http_permissions_validation_and_not_found(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.performance import projects_router

    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_session] = lambda: object()
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    get_project = AsyncMock(return_value=project())
    monkeypatch.setattr(projects_router, "_get_project", get_project)
    rule = _calibration_rules("PROJECT_ALL")["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    body = {"project": {"name": "项目一"}, "rule": rule}
    result = {"subject_group_counts": [0], "scope_group_counts": [], "total_count": 0, "selected": [], "people": []}
    preview_method = PerformanceProjectService.calibration_rule_preview
    preview = AsyncMock(return_value=result)
    monkeypatch.setattr(PerformanceProjectService, "calibration_rule_preview", preview)
    with TestClient(app) as client:
        path = "/api/v1/performance/projects/1/calibration-rule-preview"
        for invalid in [{}, {**body, "extra": True}, {**body, "project": {"name": "项目", "extra": True}}, {**body, "rule": []}]:
            assert client.post(path, json=invalid).status_code == 422
        preview.assert_not_awaited()
        for permissions, refs, expected in [
            ((), (), 403), (("performance.projects.manage",), ("project:other",), 403),
            ((), ("project:one",), 403), (("performance.projects.manage",), ("project:one",), 200),
            (("performance.cycles.manage",), (), 200),
        ]:
            app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context(*permissions, refs=refs)
            response = client.post(path, json=body)
            assert response.status_code == expected
            if expected == 200:
                assert response.json() == result
        preview.assert_awaited_with(get_project.return_value, {"name": "项目一"}, rule)
        preview.side_effect = ProjectValidationError("校准规则不合法")
        response = client.post(path, json=body)
        assert response.status_code == 422 and response.json() == {"detail": "校准规则不合法"}
        monkeypatch.setattr(PerformanceProjectService, "calibration_rule_preview", preview_method)
        for invalid_rule in [{}, {**rule, "unknown": True}, {**rule, "subject_groups": [{"conditions": [
            {"field": "department", "operator": "INCLUDE", "values": ["研发"]}]}]}]:
            assert client.post(path, json={**body, "rule": invalid_rule}).status_code == 422
        from fastapi import HTTPException
        get_project.side_effect = HTTPException(status_code=404, detail="绩效项目不存在")
        assert client.post(path, json=body).status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("empty_rules", [False, True])
async def test_calibration_details_draft_uses_payload_snapshot_filters_and_rule_sources(monkeypatch, empty_rules):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from app.performance import project_service
    from app.performance.models import PerformanceAuthorizationSnapshotPerson, PerformanceCycle, PerformanceTemplateWorkflow

    people = _calibration_people()
    for no, person in people.items():
        person.display_name = f"快照{no}"
        person.employment_status = "在职"
    people["E2"].employment_status = "离职"
    people["E2"].departure_date = date(2026, 2, 1)
    people["E1"].organization_ref = "集团/新疆事业部/研发部/平台"
    people["E1"].job_family = "技术序列"
    people["E1"].job_category = "研发子序列"
    people["E1"].standard_position = "软件工程师"
    people["E1"].hire_date = date(2022, 3, 4)
    people["E1"].company_org = "集团公司"
    people["E1"].department_2 = "研发部"
    people["E1"].department_3 = "平台组"
    people["E1"].hrbp_employee_no = "C1"
    people["E3"].project_manager_employee_no = "C1"
    cycle = SimpleNamespace(cycle_ref="cycle:one", leaver_enabled=True, leaver_start_date=date(2026, 1, 1),
        leaver_end_date=date(2026, 12, 31), leaver_participation_mode="REPORT_ONLY")
    target = project()
    target.settings["evaluator_rules"] = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["C1"]}]}]}
    flow = _calibration_rules()
    phases = flow["node_settings"]["calibration-1"]["calibration"]["phases"]
    phases[0]["rules"].append(deepcopy(phases[0]["rules"][0]))
    phases.append({**deepcopy(phases[0]), "phase_id": "second"})
    if empty_rules:
        for phase in phases:
            phase["rules"] = []
    payload = {"name": "当前草稿", "template_id": 1, "flow_settings": flow, "evaluator_rules": {"groups": [
        {"conditions": [{"field": "employee", "operator": "include", "values": ["E1", "E2", "E3"]}]},
        {"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]},
    ]}}

    class Db:
        async def scalar(self, statement):
            assert statement.column_descriptions[0]["entity"] is PerformanceCycle
            return cycle

        async def execute(self, statement):
            assert statement.column_descriptions[0]["entity"] is PerformanceAuthorizationSnapshotPerson
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(people.values())))

        async def get(self, model, key):
            assert model is PerformanceTemplateWorkflow and key == 1
            return SimpleNamespace(nodes=[{"node_id": "calibration-1", "node_type": "calibration"}])

    service = PerformanceProjectService(Db())
    snapshot_people = AsyncMock(return_value=(SimpleNamespace(id=10), list(people.values())))
    monkeypatch.setattr(service, "_cycle_snapshot_people", snapshot_people)
    monkeypatch.setattr(project_service, "validate_executor_roles", AsyncMock())
    before = deepcopy(target.settings)
    preview = await service.calibration_preview(target, payload)
    result = (await service.calibration_details(target, payload))["calibration-1"]
    assert target.settings == before
    assert result["role_code"] == "assessment.calibrator"
    assert result["evaluated_employee_nos"] == ["E1", "E3"]
    assert (result["evaluated_count"], result["assigned_count"], result["unassigned_count"]) == (2, 0 if empty_rules else 1, 2 if empty_rules else 1)
    assert result["phases"] == preview["calibration-1"]["phases"]
    assert set(result) - set(preview["calibration-1"]) == {"evaluated_employee_nos", "people"}
    for phase in result["phases"]:
        assert len(phase["assignments"]) == (0 if empty_rules else 1)
        assert len(phase["rule_sources"]) == (0 if empty_rules else 2)
        if not empty_rules:
            assignment = phase["assignments"][0]
            assert assignment["employee_no"] == "E1" and len(assignment["source_rule_ids"]) == 2
            assert {source["rule_id"] for source in phase["rule_sources"]} == set(assignment["source_rule_ids"])
            assert all(source["rule"]["scope"] == "RULE" and len(source["assignments"]) == 1 for source in phase["rule_sources"])
    rows = {row["employee_no"]: row for row in result["people"]}
    assert set(rows) == set(people)
    assert rows["E1"] == {"employee_no": "E1", "display_name": "快照E1", "direct_supervisor_name": "快照M1",
        "hire_date": "2022-03-04", "company_org": "集团公司", "department_2": "研发部", "department_3": "平台组", "hrbp_name": "快照C1",
        "dotted_supervisor_name": None, "department": "新疆事业部", "leaf_department": "平台",
        "job_family": "技术序列", "job_category": "研发子序列", "standard_position": "软件工程师", "employment_status": "在职"}
    assert rows["E3"]["direct_supervisor_name"] is None and rows["E3"]["dotted_supervisor_name"] is None
    assert rows["E3"]["leaf_department"] == "销售部"


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy_sources", [False, True])
@pytest.mark.parametrize("recorded_task_members", [False, True])
async def test_calibration_details_started_reads_frozen_members_and_not_current_draft(monkeypatch, legacy_sources, recorded_task_members):
    from copy import deepcopy
    from app.performance import project_service
    from app.performance.models import PerformanceAuthorizationSnapshotPerson, PerformanceNodeTask, PerformanceProjectMember, PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot

    target = project("STARTED")
    target.evaluated_count = 2
    target.settings["evaluator_rules"] = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["WRONG"]}]}]}
    assignment = {"handler_ref": "C1", "employee_no": "E1", "allow_authorize": False, "source_rule_ids": ["frozen-rule"]}
    phase = {"phase_id": "first", "assignments": [assignment]}
    if not legacy_sources:
        phase["rule_sources"] = [{"rule_id": "frozen-rule", "rule": {"scope": "PROJECT_ALL"}, "assignments": [assignment]}]
    frozen = {"role_code": "assessment.calibrator", "evaluated_count": 3, "assigned_count": 1, "unassigned_count": 2, "phases": [phase]}
    before = deepcopy(frozen)
    nodes = [SimpleNamespace(node_id="calibration-1", config={"calibration": frozen})]
    source_filter = {"task_generation_employee_nos": ["E1", "E3"]} if recorded_task_members else {}
    snapshot = SimpleNamespace(id=7, source_snapshot_id=10, source_filter=source_filter)
    people = [SimpleNamespace(employee_no=no, display_name=f"周期快照{no}", employment_status="离职",
        direct_supervisor_employee_no="C1" if no == "E1" else None, department="研发", organization_ref="集团/研发/平台")
        for no in ["E1", "E2", "E3", "C1", "RULE_PERSON"]]
    members = [SimpleNamespace(employee_no=no, display_name=f"成员快照{no}") for no in ["E1", "E2", "E3"]]
    people[0].hire_date = date(2020, 5, 6)
    people[0].company_org = "冻结公司"
    people[0].department_2 = "冻结二级部门"
    people[0].department_3 = "冻结三级部门"
    people[0].hrbp_employee_no = "C1"

    class Db:
        async def scalar(self, statement):
            assert statement.column_descriptions[0]["entity"] is PerformanceProjectMemberSnapshot
            return snapshot

        async def execute(self, statement):
            model = statement.column_descriptions[0]["entity"]
            if model is PerformanceNodeTask:
                assert "revoked_at IS NULL" in str(statement)
            if model is PerformanceAuthorizationSnapshotPerson:
                assert statement.compile().params["snapshot_id_1"] == 10
            rows = {PerformanceProjectNodeSnapshot: nodes, PerformanceProjectMember: members,
                PerformanceAuthorizationSnapshotPerson: people, PerformanceNodeTask: ["E1", "E3"]}[model]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    service = PerformanceProjectService(Db())
    def forbidden(*args, **kwargs):
        raise AssertionError("started details must not resolve draft or live roster")
    monkeypatch.setattr(service, "_cycle_snapshot_people", forbidden)
    monkeypatch.setattr(service, "_classify_people", forbidden)
    monkeypatch.setattr(project_service, "_canonical_roster_rows", forbidden)
    monkeypatch.setattr(project_service, "resolve_calibration", forbidden)
    result = (await service.calibration_details(target, {"name": "未保存草稿", "evaluator_rules": {"groups": []}, "flow_settings": {"node_settings": {}}}))["calibration-1"]
    assert result["evaluated_employee_nos"] == ["E1", "E3"]
    assert (result["evaluated_count"], result["assigned_count"], result["unassigned_count"]) == (2, 1, 1)
    assert result["phases"][0]["assignments"] == [assignment]
    assert result["phases"][0]["rule_sources"] == (None if legacy_sources else phase["rule_sources"])
    rows = {row["employee_no"]: row for row in result["people"]}
    assert set(rows) == {person.employee_no for person in people}
    assert rows["E1"]["display_name"] == "周期快照E1" and rows["E1"]["direct_supervisor_name"] == "周期快照C1"
    assert rows["E1"]["employment_status"] == "离职" and rows["E1"]["leaf_department"] == "平台"
    assert rows["E1"]["hire_date"] == "2020-05-06" and rows["E1"]["company_org"] == "冻结公司"
    assert rows["E1"]["department_2"] == "冻结二级部门" and rows["E1"]["department_3"] == "冻结三级部门"
    assert rows["E1"]["hrbp_name"] == "周期快照C1"
    assert rows["E3"]["hire_date"] is None and rows["E3"]["hrbp_name"] is None
    assert frozen == before


@pytest.mark.asyncio
@pytest.mark.parametrize("permissions,refs,expected", [
    ((), (), 403),
    (("performance.projects.manage",), ("project:other",), 403),
    ((), ("project:one",), 403),
    (("performance.projects.manage",), ("project:one",), 200),
    (("performance.cycles.manage",), (), 200),
])
async def test_calibration_details_route_uses_project_management_permission(monkeypatch, permissions, refs, expected):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router
    monkeypatch.setattr(projects_router, "_get_project", AsyncMock(return_value=project()))
    details = AsyncMock(return_value={"calibration-1": {"evaluated_employee_nos": []}})
    monkeypatch.setattr(PerformanceProjectService, "calibration_details", details)
    payload = ProjectPayload(name="项目一")
    if expected == 403:
        with pytest.raises(HTTPException) as error:
            await projects_router.calibration_details(1, payload, context(*permissions, refs=refs), object())
        assert error.value.status_code == 403
        details.assert_not_awaited()
    else:
        assert await projects_router.calibration_details(1, payload, context(*permissions, refs=refs), object()) == details.return_value
        details.assert_awaited_once_with(projects_router._get_project.return_value, {"name": "项目一"})


def test_calibration_details_http_contract_validates_payload_and_service_errors(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.performance import projects_router
    app = FastAPI()
    app.include_router(projects_router.router, prefix="/api/v1")
    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
    app.dependency_overrides[projects_router.get_session] = lambda: object()
    monkeypatch.setattr(projects_router, "_get_project", AsyncMock(return_value=project()))
    details = AsyncMock(side_effect=ProjectValidationError("校准规则不合法"))
    monkeypatch.setattr(PerformanceProjectService, "calibration_details", details)
    with TestClient(app) as client:
        path = "/api/v1/performance/projects/1/calibration-details"
        assert client.post(path, json={}).status_code == 422
        assert client.post(path, json={"name": "项目", "unknown": True}).status_code == 422
        details.assert_not_awaited()
        response = client.post(path, json={"name": "项目"})
        assert response.status_code == 422 and response.json() == {"detail": "校准规则不合法"}


def test_calibration_window_never_uses_other_phase_envelope():
    from datetime import UTC, datetime
    from app.performance.projects_router import _task_window, _self_summary_state
    task = SimpleNamespace(task_kind="calibration", phase_id="first", available_at=datetime(2026, 10, 1, tzinfo=UTC), due_at=datetime(2026, 10, 2, tzinfo=UTC))
    target = project("STARTED")
    target.settings = {"flow_settings": {"node_times": {"calibration-1": {"start_at": "2026-01-01T00:00:00Z", "end_at": "2026-12-31T00:00:00Z"}}}}
    node = SimpleNamespace(node_id="calibration-1", config={})
    assert _task_window(task, node, target) == (task.available_at, task.due_at)
    task.submitted_at = None
    assert _self_summary_state(task, task.available_at, task.due_at, False) == (False, False)


def test_cr013_calibration_canonical_read_and_explicit_delete_contract():
    from copy import deepcopy
    from datetime import UTC, datetime, timedelta
    from app.performance.calibration_service import canonical_flow, calibration_digest, validate_calibration_change, CalibrationConflict
    target = project("STARTED")
    now = datetime.now(UTC)
    old = _calibration_rules("PROJECT_ALL")
    old["node_settings"]["calibration-1"]["calibration"]["phases"][0].pop("phase_id")
    old["node_times"] = {"calibration-1": {"phase_times": {"phase-1": {"start_at": (now-timedelta(hours=1)).isoformat(), "end_at": (now+timedelta(hours=1)).isoformat()}}}}
    target.settings = {"flow_settings": old}
    response = PerformanceProjectService.serialize(target)
    canonical = response["flow_settings"]
    assert old["node_settings"]["calibration-1"]["calibration"]["phases"][0].get("phase_id") is None
    assert calibration_digest(old, target.id) == response["calibration_base_digest"] == calibration_digest(canonical, target.id)
    assert validate_calibration_change(target, old, canonical, [], None, now)[2] is False
    rule = canonical["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"][0]
    deleted = deepcopy(canonical)
    deleted["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"] = []
    operation = {"operation": "delete_rule", "node_id": "calibration-1", "phase_id": "phase-1", "rule_id": rule["rule_id"]}
    assert validate_calibration_change(target, canonical, deleted, [operation], response["calibration_base_digest"], now)[2]
    with pytest.raises(CalibrationConflict) as error:
        validate_calibration_change(target, canonical, deleted, [], None, now)
    assert error.value.code == "CALIBRATION_OPERATIONS_MISMATCH"
    with pytest.raises(CalibrationConflict) as error:
        validate_calibration_change(target, canonical, deleted, [operation], "stale", now)
    assert error.value.code == "CALIBRATION_BASE_CONFLICT"


def test_cr013_calibration_old_window_and_cross_node_distribution_guard():
    from copy import deepcopy
    from datetime import UTC, datetime, timedelta
    from app.performance.calibration_service import canonical_flow, validate_calibration_change, editing_policy, CalibrationConflict
    target = project("STARTED")
    now = datetime.now(UTC)
    old = canonical_flow(_calibration_rules("PROJECT_ALL"), target.id)
    old["node_settings"]["other"] = deepcopy(old["node_settings"]["calibration-1"])
    old["node_times"] = {"calibration-1": {"phase_times": {"first": {"start_at": (now-timedelta(hours=2)).isoformat(), "end_at": (now-timedelta(hours=1)).isoformat()}}}, "other": {"phase_times": {"first": {"start_at": (now+timedelta(hours=1)).isoformat(), "end_at": (now+timedelta(hours=2)).isoformat()}}}}
    assert not editing_policy(target, old, now)["calibration_nodes"]["other"]["can_edit_distribution"]
    new = deepcopy(old)
    new["node_times"]["calibration-1"]["phase_times"]["first"]["end_at"] = (now+timedelta(days=1)).isoformat()
    rule = new["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"].pop()
    operation = {"operation": "delete_rule", "node_id": "calibration-1", "phase_id": "first", "rule_id": rule["rule_id"]}
    with pytest.raises(CalibrationConflict) as error:
        validate_calibration_change(target, old, new, [operation], None, now)
    assert error.value.code == "CALIBRATION_PHASE_CLOSED"
    new = deepcopy(old)
    new["node_settings"]["other"]["calibration"]["force_distribution_enabled"] = True
    with pytest.raises(CalibrationConflict) as error:
        validate_calibration_change(target, old, new, [], None, now)
    assert error.value.code == "CALIBRATION_DISTRIBUTION_STARTED"


@pytest.mark.asyncio
async def test_cr013_calibration_delta_overlap_revoke_and_readd_preserves_history():
    from copy import deepcopy
    from datetime import UTC, datetime, timedelta
    from app.performance.calibration_service import canonical_flow, resolve_calibration, apply_calibration_delta, calibration_task_scope
    from app.performance.models import PerformanceNodeTask, PerformanceNodeTaskAuthorization
    now = datetime.now(UTC)
    target = project("STARTED")
    target.evaluated_count = 1
    old = canonical_flow(_calibration_rules("PROJECT_ALL"), target.id)
    phase = old["node_settings"]["calibration-1"]["calibration"]["phases"][0]
    phase["rules"][0]["allow_authorize"] = True
    phase["rules"].append({**deepcopy(phase["rules"][0]), "rule_id": "second-rule", "allow_authorize": False})
    old["node_times"] = {"calibration-1": {"phase_times": {"first": {"start_at": (now-timedelta(hours=1)).isoformat(), "end_at": (now+timedelta(hours=1)).isoformat()}}}}
    people = _calibration_people()
    member = people["E1"]
    node = SimpleNamespace(id=4, project_id=target.id, node_id="calibration-1", node_type="calibration", config={"calibration": resolve_calibration({"node_id": "calibration-1"}, old, people, ["E1"])})
    task = PerformanceNodeTask(id=9, project_id=target.id, cycle_ref=target.cycle_ref, member_snapshot_id=3, node_snapshot_id=4, target_employee_no="E1", handler_ref="C1", task_kind="calibration", phase_id="first", status="completed", answers={"value": "A"}, draft_answers={"value": "B"}, answer_version=7, submitted_at=now, completed_at=now)
    delegation = PerformanceNodeTaskAuthorization(id=8, task_id=9, project_id=target.id, cycle_ref=target.cycle_ref, authorization_type="AUTHORIZE", grantor_employee_no="C1", recipient_employee_no="M1", status="ACTIVE")
    class Db:
        def __init__(self):
            self.added = []
        async def scalar(self, query):
            return SimpleNamespace(id=3, source_snapshot_id=2, source_filter={"task_generation_employee_nos": ["E1"]})
        async def execute(self, query):
            text = str(query)
            if "FROM performance_project_node_snapshots" in text:
                rows = [node]
            elif "FROM performance_project_members" in text:
                rows = [member]
            elif "FROM performance_authorization_snapshot_people" in text:
                rows = list(people.values())
            elif "FROM performance_node_task_authorizations" in text:
                rows = [delegation] if delegation.status == "ACTIVE" else []
            else:
                rows = [task] if task.revoked_at is None else []
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
        def add(self, row):
            self.added.append(row)
        async def flush(self):
            pass
    legacy_frozen = node.config["calibration"]["phases"][0]
    legacy_frozen.pop("rule_sources")
    for item in legacy_frozen["assignments"]:
        item.pop("source_rule_ids")
    db = Db()
    new = deepcopy(old)
    new["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"].pop(0)
    outcome, recipients = await apply_calibration_delta(db, target, old, new, actor_type="PORTAL_USER", actor_id=1)
    assert outcome["added_tasks"] == outcome["revoked_tasks"] == 0 and not recipients
    assert node.config["calibration"]["phases"][0]["rule_sources"][0]["rule_id"] == "second-rule"
    assert task.revoked_at is None and delegation.status == "REVOKED"
    assert calibration_task_scope(task, node)
    removed = deepcopy(new)
    removed["node_settings"]["calibration-1"]["calibration"]["phases"][0]["rules"] = []
    outcome, recipients = await apply_calibration_delta(db, target, new, removed, actor_type="PORTAL_USER", actor_id=1)
    assert outcome["revoked_tasks"] == 1 and recipients == {"C1"}
    assert task.answers == {"value": "A"} and task.draft_answers == {"value": "B"}
    assert task.status == "completed" and task.answer_version == 7 and task.submitted_at == now
    assert not calibration_task_scope(task, node)
    outcome, _ = await apply_calibration_delta(db, target, removed, new, actor_type="PORTAL_USER", actor_id=1)
    fresh = [row for row in db.added if isinstance(row, PerformanceNodeTask)]
    assert outcome["added_tasks"] == 1 and len(fresh) == 1
    assert fresh[0] is not task and fresh[0].status == "pending" and not fresh[0].answers
    assert task.revoked_at is not None and delegation.status == "REVOKED"


@pytest.fixture
def calibration_content_data(monkeypatch):
    from copy import deepcopy
    from datetime import UTC, datetime
    from app.performance import projects_router
    from app.performance.calibration_service import calibration_template
    from app.performance.models import PerformanceAuditEvent, PerformanceAuthorizationSnapshotPerson, PerformanceNodeTask, PerformanceProjectNodeSnapshot

    content = {"content_id": "content", "type": "custom", "items": [
        {"id": "locked", "kind": "fill", "questionType": "text"},
        {"id": "editable", "kind": "fill", "questionType": "text"},
        {"id": "grade", "kind": "rating", "options": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]},
        {"id": "hidden", "kind": "fill", "settings": {"mode": "hidden"}},
    ]}
    final = SimpleNamespace(id=11, project_id=3, node_id="final", node_type="evaluation", config={"template": {"include_final_result": True, "content": [content]}})
    raw = {"node_id": "cal", "calibration_settings": {"content": {"items": {"locked": {"allowModify": False}}}}}
    calibration = SimpleNamespace(id=12, project_id=3, node_id="cal", node_type="calibration", config={
        "template": calibration_template(raw, final.config["template"], []),
        "calibration": {"role_code": "assessment.calibrator", "phases": [
            {"phase_id": phase, "assignments": [{"handler_ref": "C1", "employee_no": "E1"}, {"handler_ref": "C2", "employee_no": "E1"}]}
            for phase in ("first", "second", "third")
        ]},
    })
    now = datetime.now(UTC)
    def make_task(task_id, node_id=11, **values):
        return SimpleNamespace(**{**dict(id=task_id, project_id=3, cycle_ref="cycle:one", member_snapshot_id=7,
            node_snapshot_id=node_id, target_employee_no="E1", handler_ref="M1" if node_id == 11 else "C1",
            task_kind="evaluation" if node_id == 11 else "calibration", phase_id="" if node_id == 11 else "first",
            revoked_at=None, status="completed", submitted_at=now, completed_at=now, available_at=None, due_at=None,
            answers={"locked": "trusted", "editable": "original", "grade": "a", "hidden": "secret", "unknown": "secret"},
            draft_answers=None, answer_version=1), **values})
    task = make_task(20, 12, answers={}, status="pending", submitted_at=None)
    class Db:
        def __init__(self):
            self.tasks = [make_task(10), task]
            self.nodes = [final, calibration]
            self.people = {"M1": "冻结上级", "C1": "校准人", "C2": "另一校准人", "A1": "实际提交人"}
            self.queries = []
            self.added = []
            self.commits = 0
        async def execute(self, query):
            self.queries.append(query)
            params = query.compile().params
            model = query.column_descriptions[0]["entity"]
            if model is PerformanceNodeTask:
                rows = [candidate for candidate in self.tasks if all(getattr(candidate, key[:-2]) == value for key, value in params.items()) and candidate.revoked_at is None]
            elif model is PerformanceProjectNodeSnapshot:
                rows = [candidate for candidate in self.nodes if candidate.project_id == params["project_id_1"]]
            elif model is PerformanceAuditEvent:
                rows = list(reversed([event for event in self.added if event.event_type in {"PERFORMANCE_TASK_SUBMITTED", "CALIBRATION_ADJUSTED"} and event.subject_ref in params["subject_ref_1"]]))
            elif model is PerformanceAuthorizationSnapshotPerson:
                rows = [SimpleNamespace(employee_no=employee_no, display_name=display_name) for employee_no, display_name in self.people.items() if employee_no in params["employee_no_1"]]
            else:
                raise AssertionError(model)
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
        async def get(self, *_args):
            return None
        async def commit(self):
            self.commits += 1
        def add(self, value):
            self.added.append(value)
    async def fake_task(*_args):
        return task, calibration
    async def sync(*_args):
        pass
    monkeypatch.setattr(projects_router, "_self_summary_task", fake_task)
    monkeypatch.setattr(projects_router, "_sync_automatic_openings", sync)
    return SimpleNamespace(routes=projects_router, db=Db(), task=task, node=calibration, final=final, make_task=make_task, deepcopy=deepcopy)


@pytest.mark.asyncio
async def test_calibration_reads_final_answers_without_writing_and_filters_source_scope(calibration_content_data):
    data = calibration_content_data
    for values in ({"project_id": 9}, {"cycle_ref": "other"}, {"member_snapshot_id": 8}, {"target_employee_no": "E2"}, {"revoked_at": data.make_task(1).submitted_at}):
        data.db.tasks.append(data.make_task(30 + len(data.db.tasks), answers={"locked": "wrong"}, **values))
    schema, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert answers == {"locked": "trusted", "editable": "original", "grade": "a"}
    assert schema[0]["fields"][0]["readonly"] is True
    assert data.task.answers == {} and not data.db.added and data.db.commits == 0
    sql = str(data.db.queries[0])
    for name in ("project_id", "cycle_ref", "member_snapshot_id", "target_employee_no", "revoked_at"):
        assert name in sql


@pytest.mark.asyncio
@pytest.mark.parametrize("submit", [False, True])
async def test_calibration_save_preserves_trusted_readonly_and_reopens_without_source(calibration_content_data, submit):
    data = calibration_content_data
    payload = data.routes.SelfSummaryAnswersPayload(answers={"locked": "forged", "editable": "changed", "hidden": "forged", "unknown": "forged"}, version=1)
    result = await data.routes._save_self_summary(data.task.id, payload, submit, context(), data.db, "evaluation")
    assert data.task.answers == {"locked": "trusted", "editable": "changed" if submit else "original", "grade": "a"}
    assert result["answers"] == data.task.answers
    assert data.task.draft_answers == (None if submit else {"editable": "changed", "grade": "a"})
    assert data.task.answer_version == 2
    assert data.db.added[-1].event_type == ("CALIBRATION_ADJUSTED" if submit else "CALIBRATION_DRAFT_SAVED")
    data.db.tasks.clear()
    _, reopened = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert reopened == data.task.answers
    if not submit:
        await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(answers={"editable": "submitted", "locked": "forged"}, version=2), True, context(), data.db, "evaluation")
        assert data.task.answers == {"locked": "trusted", "editable": "submitted", "grade": "a"}
        assert data.task.draft_answers is None


@pytest.mark.asyncio
@pytest.mark.parametrize("case,code", [("different", "CALIBRATION_SOURCE_CONFLICT"), ("missing-value", "CALIBRATION_SOURCE_CONFLICT"), ("ambiguous-final", "CALIBRATION_SOURCE_CONFLICT")])
async def test_calibration_source_blocks_unready_or_conflicting_results(calibration_content_data, case, code):
    from fastapi import HTTPException
    data = calibration_content_data
    if case == "missing":
        data.db.tasks = [data.task]
    elif case in {"pending", "draft"}:
        data.db.tasks[0].status = "pending"
        data.db.tasks[0].submitted_at = None
        data.db.tasks[0].draft_answers = {"editable": "not submitted"}
    elif case == "empty":
        data.db.tasks[0].answers = {}
    elif case in {"different", "missing-value"}:
        answers = {**data.db.tasks[0].answers, "editable": "different"}
        if case == "missing-value":
            answers.pop("editable")
        data.db.tasks.append(data.make_task(13, answers=answers))
    else:
        other = data.deepcopy(data.final)
        other.id = 99
        data.db.nodes.append(other)
    with pytest.raises(HTTPException) as error:
        await data.routes._task_visible_content(data.task, data.node, data.db)
    assert (error.value.status_code, error.value.detail) == (409, code)
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(answers={"editable": "forged replacement"}, version=1), True, context(), data.db, "evaluation")
    assert error.value.detail == code
    assert data.task.answers == {} and data.task.answer_version == 1 and data.db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing", "pending", "draft", "empty"])
async def test_calibration_unsubmitted_or_empty_source_opens_and_accepts_submission(calibration_content_data, case):
    data = calibration_content_data
    if case == "missing":
        data.db.tasks = [data.task]
    else:
        data.db.tasks[0].answers = {}
        if case in {"pending", "draft"}:
            data.db.tasks[0].status = "pending"
            data.db.tasks[0].submitted_at = None
            data.db.tasks[0].draft_answers = {"editable": "private draft"}
    schema, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert schema and answers == {}
    result = await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(
        answers={"editable": "calibrated", "grade": "b"}, version=1), True, context(), data.db, "evaluation")
    assert result["answers"] == {"editable": "calibrated", "grade": "b"}
    assert data.task.status == "completed" and data.db.commits == 1


@pytest.mark.asyncio
async def test_calibration_multiple_final_reviewers_must_agree_on_visible_projection(calibration_content_data):
    data = calibration_content_data
    data.db.tasks.append(data.make_task(13, answers={**data.db.tasks[0].answers, "unknown": "ignored"}))
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert answers == {"locked": "trusted", "editable": "original", "grade": "a"}


@pytest.mark.asyncio
@pytest.mark.parametrize("case,expected", [("nearest", "previous"), ("skip-empty", "previous"), ("pending", "original"), ("conflict", "CALIBRATION_SOURCE_CONFLICT"), ("agree", "previous"), ("revoked", "original")])
async def test_calibration_phase_inherits_nearest_valid_completed_phase(calibration_content_data, case, expected):
    from fastapi import HTTPException
    data = calibration_content_data
    data.task.phase_id = "third"
    first = data.make_task(21, 12, answers={"locked": "trusted", "editable": "previous", "grade": "b"})
    first.phase_id = "second" if case != "skip-empty" else "first"
    data.db.tasks.append(first)
    if case == "pending":
        first.submitted_at = None
        first.status = "pending"
        first.draft_answers = {"editable": "draft"}
    if case in {"conflict", "agree"}:
        data.db.tasks.append(data.make_task(22, 12, phase_id="second", handler_ref="C2", answers={**first.answers, "editable": "different" if case == "conflict" else "previous"}))
    if case == "revoked":
        first.revoked_at = first.submitted_at
    if expected.startswith("CALIBRATION_"):
        with pytest.raises(HTTPException) as error:
            await data.routes._task_visible_content(data.task, data.node, data.db)
        assert error.value.detail == expected
    else:
        _, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
        assert answers["editable"] == expected
        assert answers["grade"] == ("a" if case in {"revoked", "pending"} else "b")


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["type", "options", "repeatable", "hidden"])
async def test_calibration_source_schema_mismatch_fails_closed(calibration_content_data, change):
    from fastapi import HTTPException
    data = calibration_content_data
    content = data.final.config["template"]["content"][0]
    if change == "type":
        content["items"][1]["kind"] = "rating"
    elif change == "options":
        content["items"][2]["options"] = [{"id": "other"}]
    elif change == "repeatable":
        content["settings"] = {"allowMultiple": True}
    else:
        content["items"][0]["settings"] = {"mode": "hidden"}
    with pytest.raises(HTTPException) as error:
        await data.routes._task_visible_content(data.task, data.node, data.db)
    assert error.value.detail == "CALIBRATION_SOURCE_CONFLICT"


@pytest.mark.asyncio
@pytest.mark.parametrize("actor", ["employee", "legacy", "missing-name"])
async def test_manager_detail_uses_actual_submitter_and_its_own_node_times(calibration_content_data, monkeypatch, actor):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance.models import PerformanceAuditEvent
    data = calibration_content_data
    task = data.db.tasks[0]
    task.submitted_at = datetime(2026, 11, 10, 8, 37, tzinfo=UTC)
    task.due_at = datetime(2026, 11, 1, tzinfo=UTC)
    data.final.name = "上级评估"
    data.final.config["template"]["executor_role_code"] = "assessment.line_manager"
    data.db.people["A1"] = "gaby.liu刘琦"
    if actor != "legacy":
        data.db.added.append(PerformanceAuditEvent(event_type="PERFORMANCE_TASK_SUBMITTED", cycle_ref=task.cycle_ref, employee_no=task.target_employee_no, subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id), actor_type="EMPLOYEE", actor_ref="A1", after_state={"project_id": task.project_id}))
    if actor == "missing-name":
        data.db.people.pop("A1")
    target = SimpleNamespace(settings={"flow_settings": {"node_times": {"final": {"start_at": "2026-01-01T00:00:00Z", "end_at": "2026-11-30T15:59:00Z"}}}})
    monkeypatch.setattr(data.db, "get", AsyncMock(return_value=target))
    monkeypatch.setattr(data.db, "scalar", AsyncMock(return_value=None), raising=False)
    monkeypatch.setattr(data.routes, "_overdue_submission_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(data.routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="M1")))
    monkeypatch.setattr(data.routes, "resolve_subject_visibility_role", AsyncMock(return_value="leader"))
    monkeypatch.setattr(data.routes, "load_subject_visibility_rules", AsyncMock(return_value={"leader": []}))
    result = await data.routes._template_task_detail(task, data.final, context(), data.db)
    expected = [] if actor == "missing-name" else [{"display_name": "gaby.liu刘琦" if actor == "employee" else "冻结上级", "submitted_at": task.submitted_at}]
    assert result["answer_submissions"] == expected
    assert result["submitted_at"] == task.submitted_at
    assert result["deadline_at"] == datetime(2026, 11, 30, 15, 59, tzinfo=UTC)
    assert task.due_at == datetime(2026, 11, 1, tzinfo=UTC)
    assert not data.db.commits


@pytest.mark.asyncio
async def test_calibration_http_detail_submit_and_reopen(calibration_content_data, monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    data = calibration_content_data
    data.node.name = "Calibration"
    monkeypatch.setattr(data.db, "scalar", AsyncMock(return_value=None), raising=False)
    monkeypatch.setattr(data.routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="C1", actor_type="EMPLOYEE")))
    monkeypatch.setattr(data.routes, "resolve_subject_visibility_role", AsyncMock(return_value="other"))
    monkeypatch.setattr(data.routes, "load_subject_visibility_rules", AsyncMock(return_value={"other": []}))
    app = FastAPI()
    app.include_router(data.routes.router, prefix="/api/v1")
    app.dependency_overrides[get_session] = lambda: data.db
    app.dependency_overrides[get_performance_access_context] = lambda: PerformanceAccessContext(subject_type="PORTAL_USER", subject_id=1, display_name="校准人", account_type=None, portal_entry_permissions=(), role_grants=(), permission_codes=(), effective_employee_no="C1")
    path = f"/api/v1/performance/tasks/{data.task.id}/template-task"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(path)
        assert response.status_code == 200, response.text
        assert response.json()["answers"] == {"locked": "trusted", "editable": "original", "grade": "a"}
        assert response.json()["phase_id"] == "first"
        assert response.json()["return_view"] == "drawer"
        assert response.json()["submitted_at"] is None
        assert response.json()["answer_submissions"] == [{"display_name": "冻结上级", "submitted_at": data.db.tasks[0].submitted_at.isoformat()}]
        assert data.task.answers == {}
        response = await client.post(path + "/submit", json={"answers": {"locked": "forged", "editable": "submitted", "grade": "b"}, "version": 1})
        assert response.status_code == 200, response.text
        assert response.json()["answers"] == {"locked": "trusted", "editable": "submitted", "grade": "b"}
        data.db.tasks[0].answers = {"editable": "upstream changed"}
        response = await client.get(path)
        assert response.status_code == 200, response.text
        assert response.json()["answers"] == {"locked": "trusted", "editable": "submitted", "grade": "b"}
        assert response.json()["answer_submissions"] == [
            {"display_name": "冻结上级", "submitted_at": data.db.tasks[0].submitted_at.isoformat()},
            {"display_name": "校准人", "submitted_at": data.task.submitted_at.isoformat()},
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["first", "third"])
async def test_calibration_submission_metadata_tracks_each_selected_source_and_snapshot(calibration_content_data, phase):
    from datetime import timedelta
    from app.performance.models import PerformanceAuditEvent, PerformanceAuthorizationSnapshotPerson, PerformanceNodeTask
    data = calibration_content_data
    data.task.phase_id = phase
    first = data.db.tasks[0]
    second = data.make_task(13, handler_ref="C2", submitted_at=first.submitted_at + timedelta(minutes=5))
    if phase == "third":
        first = data.make_task(21, 12, phase_id="second")
        second = data.make_task(22, 12, phase_id="second", handler_ref="C2", submitted_at=first.submitted_at + timedelta(minutes=5))
        data.db.tasks.extend([first, second])
        expected_name = "校准人"
    else:
        data.db.tasks.append(second)
        expected_name = "冻结上级"
    for values in ({"project_id": 9}, {"cycle_ref": "other"}, {"member_snapshot_id": 8}, {"target_employee_no": "E2"}, {"revoked_at": first.submitted_at}):
        data.db.tasks.append(data.make_task(40 + len(data.db.tasks), answers={"locked": "wrong"}, **values))
    sources = []
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db, submission_sources=sources)
    result = await data.routes._calibration_answer_submissions(data.task, sources + sources, data.db)
    expected = [{"display_name": expected_name, "submitted_at": first.submitted_at}, {"display_name": "另一校准人", "submitted_at": second.submitted_at}]
    if phase == "third":
        expected.insert(0, {"display_name": "冻结上级", "submitted_at": data.db.tasks[0].submitted_at})
    assert result == expected
    assert data.task.submitted_at is None and data.task.answers == {} and answers["locked"] == "trusted"
    assert not data.db.commits and not data.db.added
    assert sum(query.column_descriptions[0]["entity"] is PerformanceNodeTask for query in data.db.queries) == 1
    people_query = next(query for query in data.db.queries if query.column_descriptions[0]["entity"] is PerformanceAuthorizationSnapshotPerson)
    assert "source_snapshot_id = performance_authorization_snapshot_people.snapshot_id" in str(people_query)
    assert people_query.compile().params["id_1"] == data.task.member_snapshot_id
    audit_query = next(query for query in data.db.queries if query.column_descriptions[0]["entity"] is PerformanceAuditEvent)
    for name in ("cycle_ref", "employee_no", "subject_type", "subject_ref", "event_type", "event_at DESC", "id DESC"):
        assert name in str(audit_query)


@pytest.mark.asyncio
@pytest.mark.parametrize("actor", ["employee", "switch", "portal", "missing-name", "wrong-project", "wrong-event", "legacy", "legacy-missing-name"])
async def test_calibration_submission_metadata_uses_latest_trusted_actual_actor(calibration_content_data, actor):
    from datetime import timedelta
    from app.performance.models import PerformanceAuditEvent
    data = calibration_content_data
    data.task.answers = {"locked": "trusted", "editable": "calibrated", "grade": "b"}
    data.task.status = "completed"
    data.task.submitted_at = data.make_task(1).submitted_at
    older = PerformanceAuditEvent(event_type="CALIBRATION_ADJUSTED", cycle_ref=data.task.cycle_ref, employee_no="E1", subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(data.task.id), actor_type="EMPLOYEE", actor_ref="C2", after_state={"project_id": 3}, event_at=data.task.submitted_at - timedelta(hours=1))
    event = PerformanceAuditEvent(event_type="CALIBRATION_ADJUSTED", cycle_ref=data.task.cycle_ref, employee_no="E1", subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(data.task.id), actor_type="EMPLOYEE", actor_ref="A1", after_state={"project_id": 3}, event_at=data.task.submitted_at + timedelta(hours=1))
    if actor in {"switch", "portal"}:
        event.actor_type, event.actor_ref = "PORTAL_USER", "42"
        if actor == "switch":
            event.after_state["identity_switch"] = {"business_actor_type": "EMPLOYEE", "business_actor_ref": "A1", "effective_employee_no": "A1"}
    if actor == "wrong-project":
        event.after_state["project_id"] = 99
    if actor == "wrong-event":
        event.event_type = "PERFORMANCE_TASK_SUBMITTED"
    if actor == "missing-name":
        data.db.people["A1"] = ""
    if actor == "legacy-missing-name":
        data.db.people["C1"] = ""
    if actor not in {"legacy", "legacy-missing-name"}:
        data.db.added.extend([older, event])
    sources = []
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db, submission_sources=sources)
    assert not data.db.queries and sources == [data.task] and answers == data.task.answers
    result = await data.routes._calibration_answer_submissions(data.task, sources, data.db)
    expected = [] if actor in {"portal", "missing-name", "wrong-project", "wrong-event", "legacy-missing-name"} else [{"display_name": "校准人" if actor == "legacy" else "实际提交人", "submitted_at": data.task.submitted_at}]
    assert result == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing", "pending", "draft", "conflict", "db-error"])
async def test_calibration_submission_metadata_cannot_break_saved_baseline_or_hide_db_errors(calibration_content_data, case, monkeypatch):
    from fastapi import HTTPException
    from unittest.mock import AsyncMock
    data = calibration_content_data
    data.task.answers = {"locked": "trusted", "editable": "saved"}
    data.task.answer_version = 2
    if case == "missing":
        data.db.tasks = [data.task]
    elif case in {"pending", "draft"}:
        data.db.tasks[0].submitted_at = None
        data.db.tasks[0].status = "pending"
        data.db.tasks[0].draft_answers = {"editable": "draft"}
    elif case == "conflict":
        data.db.tasks.append(data.make_task(13, answers={"locked": "different"}))
    else:
        monkeypatch.setattr(data.db, "execute", AsyncMock(side_effect=RuntimeError("database unavailable")))
    sources = []
    if case == "db-error":
        with pytest.raises(RuntimeError, match="database unavailable"):
            await data.routes._task_visible_content(data.task, data.node, data.db, submission_sources=sources)
        return
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db, submission_sources=sources)
    assert answers == data.task.answers and sources == []
    assert await data.routes._calibration_answer_submissions(data.task, sources, data.db) == []
    data.task.answers, data.task.answer_version = {}, 1
    if case == "conflict":
        with pytest.raises(HTTPException) as error:
            await data.routes._task_visible_content(data.task, data.node, data.db, submission_sources=[])
        assert error.value.status_code == 409
    else:
        _, empty = await data.routes._task_visible_content(data.task, data.node, data.db, submission_sources=[])
        assert empty == {}
    assert not data.db.commits and not data.db.added


@pytest.mark.asyncio
@pytest.mark.parametrize("blocked", ["expired", "not-started", "read-only"])
async def test_calibration_submission_metadata_does_not_relax_detail_permissions_or_window(calibration_content_data, monkeypatch, blocked):
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock
    from app.performance.models import PerformanceNodeTask
    data = calibration_content_data
    data.node.name = "Calibration"
    data.task = PerformanceNodeTask(**vars(data.task))
    if blocked == "expired":
        data.task.due_at = datetime.now(UTC) - timedelta(days=1)
    elif blocked == "not-started":
        data.task.available_at = datetime.now(UTC) + timedelta(days=1)
    monkeypatch.setattr(data.db, "scalar", AsyncMock(return_value=None), raising=False)
    monkeypatch.setattr(data.routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="C1", actor_type="EMPLOYEE")))
    monkeypatch.setattr(data.routes, "resolve_subject_visibility_role", AsyncMock(return_value="other"))
    monkeypatch.setattr(data.routes, "load_subject_visibility_rules", AsyncMock(return_value={"other": []}))
    monkeypatch.setattr(data.routes, "_task_edit_allowed", AsyncMock(return_value=blocked != "read-only"))
    detail = await data.routes._template_task_detail(data.task, data.node, context(), data.db)
    assert detail["answer_submissions"] == [{"display_name": "冻结上级", "submitted_at": data.db.tasks[0].submitted_at}]
    assert detail["editable"] is False and detail["submit_allowed"] is False
    assert detail["submitted_at"] is None and detail["submission_count"] == 0
    assert not data.db.commits and not data.db.added


@pytest.mark.asyncio
async def test_calibration_keeps_optional_missing_fields_and_validates_required_payload(calibration_content_data):
    from fastapi import HTTPException
    data = calibration_content_data
    data.db.tasks[0].answers = {"locked": "trusted"}
    data.node.config["template"]["content"][0]["items"][1]["settings"] = {"required": True}
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert answers == {"locked": "trusted"}
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(answers={}, version=1), True, context(), data.db, "evaluation")
    assert error.value.detail == {"code": "VALIDATION_FAILED", "field_id": "editable"}
    assert data.task.answers == {} and data.task.answer_version == 1
    result = await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(answers={"editable": "completed", "grade": "forged-option"}, version=1), True, context(), data.db, "evaluation")
    assert result["answers"] == {"locked": "trusted", "editable": "completed"}


@pytest.mark.asyncio
async def test_calibration_version_conflict_prevents_source_read_and_write(calibration_content_data):
    from fastapi import HTTPException
    data = calibration_content_data
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(answers={"editable": "bad"}, version=2), True, context(), data.db, "evaluation")
    assert error.value.detail == "VERSION_CONFLICT"
    assert not data.db.queries and not data.db.commits and data.task.answers == {}


@pytest.mark.asyncio
async def test_calibration_source_uses_real_project_lock_and_refreshes_before_read(calibration_content_data, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance.models import PerformanceNodeTask
    from app.performance.authorization_service import PerformanceAuditService
    from fastapi import HTTPException
    data = calibration_content_data
    real = PerformanceNodeTask(**vars(data.task))
    events = []
    async def task_for_actor(*_args):
        return real, data.node
    async def scalar(query):
        assert query._for_update_arg is not None
        table = query.column_descriptions[0]["entity"].__tablename__
        events.append("cycle-lock" if table == "performance_cycles" else "project-lock")
        return None
    async def refresh(row, **kwargs):
        events.append("task-refresh" if row is real else "node-refresh")
        if row is real:
            assert kwargs["with_for_update"] is True
            real.answer_version = 2
    monkeypatch.setattr(data.routes, "_self_summary_task", task_for_actor)
    monkeypatch.setattr(data.routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="C1", actor_type="EMPLOYEE")))
    monkeypatch.setattr(data.routes, "_task_edit_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(data.db, "scalar", scalar, raising=False)
    monkeypatch.setattr(data.db, "refresh", refresh, raising=False)
    with pytest.raises(HTTPException) as error:
        await data.routes._save_self_summary(real.id, data.routes.SelfSummaryAnswersPayload(answers={"editable": "stale"}, version=1), True, context(), data.db, "evaluation")
    assert error.value.detail == "VERSION_CONFLICT"
    assert events == ["cycle-lock", "project-lock", "node-refresh", "task-refresh"]
    assert not data.db.queries and not data.db.commits
    monkeypatch.setattr(PerformanceAuditService, "append_event", lambda self, event: data.db.added.append(event))
    from app.performance import shared_result_service
    member = SimpleNamespace(shared_result_state=None)
    monkeypatch.setattr(shared_result_service, "member_for_task", AsyncMock(return_value=member))
    monkeypatch.setattr(data.routes, "_shared_write_context", AsyncMock(return_value=(member, {"revision": 0, "answers": {"locked": "trusted", "grade": "a"}})))
    monkeypatch.setattr(data.routes, "_shared_answer_submissions", AsyncMock(return_value=[]))
    original_execute = data.db.execute
    async def execute_shared(query):
        if "config" in query.compile().params:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        if any(key.startswith("config") for key in query.compile().params):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        return await original_execute(query)
    monkeypatch.setattr(data.db, "execute", execute_shared)
    result = await data.routes._save_self_summary(real.id, data.routes.SelfSummaryAnswersPayload(answers={"editable": "saved"}, version=2, result_version=0), True, context(), data.db, "evaluation")
    assert result["answers"] == {"locked": "trusted", "editable": "saved", "grade": "a"}
    assert real.answer_version == 3 and data.db.commits == 1


@pytest.mark.asyncio
async def test_calibration_all_optional_empty_result_can_submit(calibration_content_data):
    data = calibration_content_data
    data.db.tasks[0].answers = {"editable": "original"}
    result = await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(answers={"editable": ""}, version=1), True, context(), data.db, "evaluation")
    assert result["answers"] == {"editable": ""}
    assert data.task.status == "completed" and data.db.commits == 1


@pytest.mark.asyncio
async def test_calibration_legacy_partial_result_backfills_only_missing_readonly_on_save(calibration_content_data):
    data = calibration_content_data
    data.task.answers = {"editable": "historical-adjustment"}
    data.task.status = "completed"
    data.task.submitted_at = data.make_task(1).submitted_at
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert answers == {"locked": "trusted", "editable": "historical-adjustment"}
    assert data.task.answers == {"editable": "historical-adjustment"}
    result = await data.routes._save_self_summary(data.task.id, data.routes.SelfSummaryAnswersPayload(answers={"locked": "forged", "editable": "updated"}, version=1), True, context(), data.db, "evaluation")
    assert result["answers"] == {"locked": "trusted", "editable": "updated"}
    assert data.task.answers == result["answers"]


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", ["", "kept", None])
async def test_calibration_legacy_existing_readonly_key_never_reverts_to_source(calibration_content_data, existing):
    data = calibration_content_data
    data.task.answers = {"locked": existing, "editable": "historical-adjustment"}
    data.task.answer_version = 2
    data.db.tasks.clear()
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert "locked" in answers and answers["locked"] == existing
    assert answers["editable"] == "historical-adjustment"
    assert "grade" not in answers and not data.db.queries


@pytest.mark.asyncio
@pytest.mark.parametrize("case,code", [("missing", "CALIBRATION_SOURCE_NOT_READY"), ("conflict", "CALIBRATION_SOURCE_CONFLICT")])
async def test_calibration_legacy_missing_readonly_requires_trustworthy_source(calibration_content_data, case, code):
    from fastapi import HTTPException
    data = calibration_content_data
    data.task.answers = {"editable": "historical-adjustment"}
    data.task.answer_version = 2
    if case == "missing":
        data.db.tasks = [data.task]
    else:
        data.db.tasks.append(data.make_task(30, answers={**data.db.tasks[0].answers, "locked": "different"}))
    if case == "missing":
        _, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
        assert answers == {"editable": "historical-adjustment"}
    else:
        with pytest.raises(HTTPException) as error:
            await data.routes._task_visible_content(data.task, data.node, data.db)
        assert error.value.detail == code
    assert data.task.answers == {"editable": "historical-adjustment"} and not data.db.commits


@pytest.mark.asyncio
async def test_calibration_legacy_optional_readonly_absent_in_source_stays_absent(calibration_content_data):
    data = calibration_content_data
    data.task.answers = {"editable": "historical-adjustment"}
    data.task.answer_version = 2
    data.db.tasks[0].answers.pop("locked")
    _, answers = await data.routes._task_visible_content(data.task, data.node, data.db)
    assert answers == {"editable": "historical-adjustment"}
    assert data.task.answers == answers


def test_calibration_template_inherits_final_content_and_respects_readonly_fields():
    from app.performance.calibration_service import calibration_template
    from app.performance.self_summary_service import build_self_summary_schema, sanitize_self_summary_answers
    final = {"content": [{"content_id": "notice", "type": "prompt", "prompt": {"title": "终评提示", "content": "请补充事实依据", "color": "#3B82F6", "scope": "all"}, "items": []}, {"content_id": "content", "type": "custom", "items": [{"id": "readonly", "kind": "fill", "questionType": "text", "label": "只读"}, {"id": "editable", "kind": "fill", "questionType": "text", "label": "可改"}]}]}
    node = {"node_id": "calibration-1", "calibration_settings": {"content": {"items": {"readonly": {"allowModify": False}}}}}
    resolved = calibration_template(node, final, [])
    assert resolved["content"][0]["type"] == "prompt"
    assert resolved["content"][0]["prompt"]["content"] == "请补充事实依据"
    schema = build_self_summary_schema(resolved)
    assert schema[0]["fields"][0]["readonly"]
    assert sanitize_self_summary_answers(schema, {"readonly": "forged", "editable": "allowed"}) == {"editable": "allowed"}
    assert "settings" not in final["content"][1]["items"][0]


@pytest.mark.postgres_acceptance
@pytest.mark.asyncio
async def test_calibration_postgres_preview_start_scope_and_reopen(monkeypatch):
    import os
    from copy import deepcopy
    from datetime import UTC, datetime, timedelta
    from uuid import uuid4
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from app.performance import models, projects_router
    from app.performance.assessment_roles import ASSESSMENT_ROLES
    from app.performance.calibration_service import calibration_task_scope
    from app.core.config import settings

    if not settings.DB_NAME.startswith("pm_calibration_acceptance_"):
        pytest.skip("isolated calibration acceptance database required")
    engine = create_async_engine(settings.db_url_async)
    async with engine.connect() as conn:
        outer = await conn.begin()
        async with AsyncSession(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint") as db:
            suffix = uuid4().hex[:10]
            now = datetime.now(UTC)
            cycle = models.PerformanceCycle(cycle_ref=f"cal:{suffix}", name="校准验收", period_year=2026, period_type="YEAR", start_at=now-timedelta(days=5), end_at=now+timedelta(days=5), lock_rule="IMMEDIATE", status="LOCKED", created_by_type="PORTAL_USER", created_by_ref="1")
            template = models.PerformanceTemplate(name=f"cal-template:{suffix}", created_by_type="PORTAL_USER", created_by_ref="1")
            snapshot = models.PerformanceAuthorizationSnapshot(cycle_ref=cycle.cycle_ref, status="DRAFT")
            db.add_all([cycle, template, snapshot])
            for code, name, source, _ in ASSESSMENT_ROLES:
                if await db.scalar(select(models.PerformanceRole.id).where(models.PerformanceRole.code == code)) is None:
                    db.add(models.PerformanceRole(code=code, name=name, role_type="ASSESSMENT", is_system=True, is_active=True, member_source=source))
            await db.flush()
            for employee, manager in [("C1", None), ("E1", "C1"), ("E2", None)]:
                db.add(models.PerformanceAuthorizationSnapshotPerson(snapshot_id=snapshot.id, employee_no=employee, display_name=employee, direct_supervisor_employee_no=manager))
            await db.flush()
            snapshot.status = "LOCKED"
            await db.flush()
            nodes = [
                {"node_id": "eval", "node_type": "evaluation", "name": "终评", "order": 1, "executor_label": "实线上级", "executor_types": ["DIRECT_MANAGER"], "include_final_result": True, "content": [{"content_id": "summary", "type": "custom", "items": [{"id": "assessment-text", "kind": "fill", "questionType": "text", "label": "评价"}]}]},
                {"node_id": "calibration-1", "node_type": "calibration", "name": "校准", "order": 2},
                {"node_id": "view", "node_type": "result_view", "name": "结果", "order": 3},
            ]
            db.add(models.PerformanceTemplateWorkflow(template_id=template.id, nodes=nodes))
            flow = _calibration_rules()
            phases = flow["node_settings"]["calibration-1"]["calibration"]["phases"]
            phases.append({**deepcopy(phases[0]), "phase_id": "second"})
            flow["node_settings"]["view"] = {"result_view": {"automatic_enabled": True, "manual_enabled": False, "automatic_rule": "PREVIOUS_AND_START"}}
            flow["node_times"] = {"calibration-1": {"phase_times": {key: {"start_at": (now-timedelta(hours=1)).isoformat(), "end_at": (now+timedelta(hours=1)).isoformat()} for key in ("first", "second")}}}
            target = models.PerformanceProject(project_ref=f"cal-project:{suffix}", cycle_ref=cycle.cycle_ref, name="校准项目", settings={"template_id": template.id, "flow_settings": flow, "evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1", "E2"]}]}]}})
            db.add(target)
            await db.flush()
            service = PerformanceProjectService(db)
            preview = await service.calibration_preview(target, {})
            assert preview["calibration-1"]["assigned_count"] == 1
            assert preview["calibration-1"]["unassigned_count"] == 1
            await service.start_project(target, actor_type="PORTAL_USER", actor_id=1)
            tasks = list((await db.execute(select(models.PerformanceNodeTask).where(models.PerformanceNodeTask.project_id == target.id, models.PerformanceNodeTask.task_kind == "calibration"))).scalars().all())
            assert len(tasks) == 2
            assert {task.phase_id for task in tasks} == {"first", "second"}
            node = await db.get(models.PerformanceProjectNodeSnapshot, tasks[0].node_snapshot_id)
            assert all(calibration_task_scope(task, node) for task in tasks)
            assert all(task.target_employee_no == "E1" and task.handler_ref == "C1" for task in tasks)
            from alembic.migration import MigrationContext
            from alembic.operations import Operations
            from importlib.util import spec_from_file_location, module_from_spec
            from pathlib import Path
            spec = spec_from_file_location("calibration_phase_migration", Path(__file__).parents[1] / "alembic/versions/0274_performance_calibration_task_phase.py")
            migration = module_from_spec(spec)
            spec.loader.exec_module(migration)
            def downgrade_with_existing_phases(connection):
                with Operations.context(MigrationContext.configure(connection.connection())):
                    migration.downgrade()
            with pytest.raises(RuntimeError, match="禁止降级"):
                await db.run_sync(downgrade_with_existing_phases)
            assert await service.calibration_preview(target, {}) == preview
            async def trusted(*args, **kwargs):
                return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="C1")
            monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", trusted)
            own, _ = await projects_router._self_summary_task(tasks[0].id, context(), db, "evaluation")
            assert own.id == tasks[0].id
            from fastapi import HTTPException
            with pytest.raises(HTTPException) as cross_employee:
                await projects_router._self_summary_task(tasks[0].id, context(), db, "evaluation", "E2")
            assert cross_employee.value.status_code == 404
            async def outsider(*args, **kwargs):
                return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="OTHER")
            monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", outsider)
            with pytest.raises(HTTPException) as denied:
                await projects_router._self_summary_task(tasks[0].id, context(), db, "evaluation")
            assert denied.value.status_code == 404
            count = await db.scalar(select(models.PerformanceAuditEvent.id).where(models.PerformanceAuditEvent.event_type == "PERFORMANCE_PROJECT_STARTED", models.PerformanceAuditEvent.subject_ref == target.project_ref))
            assert count is not None
            from fastapi import FastAPI
            from httpx import ASGITransport, AsyncClient
            from app.core.db import get_session
            from app.performance.auth_context import get_performance_access_context
            app = FastAPI()
            app.include_router(projects_router.router, prefix="/api/v1")
            app.dependency_overrides[get_session] = lambda: db
            app.dependency_overrides[get_performance_access_context] = lambda: context("performance.cycles.manage")
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://calibration.test") as client:
                response = await client.post(f"/api/v1/performance/projects/{target.id}/calibration-preview", json={"name": target.name})
                assert response.status_code == 200, response.text
                assert response.json()["calibration-1"]["assigned_count"] == 1
                response = await client.get(f"/api/v1/performance/projects/{target.id}")
                assert response.status_code == 200, response.text
                assert response.json()["flow_settings"]["node_settings"]["calibration-1"]["calibration"]["phases"][1]["phase_id"] == "second"
                response = await client.get(f"/api/v1/performance/tasks/{tasks[0].id}/template-task")
                assert response.status_code == 404
                monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", trusted)
                response = await client.get(f"/api/v1/performance/tasks/{tasks[0].id}/template-task")
                assert response.status_code == 200, response.text
                assert response.json()["task_kind"] == "calibration"
                response = await client.patch(f"/api/v1/performance/tasks/{tasks[0].id}/template-task/draft", json={"answers": {"assessment-text": "校准调整内容"}, "version": tasks[0].answer_version})
                assert response.status_code == 200, response.text
                stored = await db.get(models.PerformanceNodeTask, tasks[0].id)
                assert stored.answers["assessment-text"] == "校准调整内容"
                audit = await db.scalar(select(models.PerformanceAuditEvent.id).where(models.PerformanceAuditEvent.event_type == "CALIBRATION_DRAFT_SAVED", models.PerformanceAuditEvent.subject_ref == str(stored.id)))
                assert audit is not None
                app.dependency_overrides[get_performance_access_context] = lambda: context(refs=("project:other",))
                response = await client.post(f"/api/v1/performance/projects/{target.id}/calibration-preview", json={"name": target.name})
                assert response.status_code == 403
        await outer.rollback()
    await engine.dispose()


@pytest.mark.asyncio
async def test_project_calibration_authorization_never_falls_back_to_cycle_scope():
    from app.performance.authorization_service import ObjectAuthorizationRequest, PerformanceObjectAuthorizationService, PerformanceObjectAuthorizationDenied
    request = ObjectAuthorizationRequest(cycle_ref="cycle:one", employee_no="E1", actor_type="EMPLOYEE", actor_ref="C1", action="CALIBRATE", cycle_status="ACTIVE", node_status="OPEN", record_status="DRAFT", project_id=1, node_id="calibration-1")
    with pytest.raises(PerformanceObjectAuthorizationDenied, match="阶段范围"):
        await PerformanceObjectAuthorizationService(object())._authorize_project_calibration(request)
    from app.performance.feature_authorization import _with_action
    from dataclasses import replace
    request = replace(request, phase_id="first")
    forwarded = _with_action(request, "CALIBRATE")
    assert (forwarded.project_id, forwarded.node_id, forwarded.phase_id) == (1, "calibration-1", "first")


@pytest.mark.asyncio
async def test_project_template_requires_cycle_membership_and_active_status():
    from app.performance.models import PerformanceCycle
    class Db:
        async def scalar(self, statement):
            if statement.column_descriptions[0]["entity"] is PerformanceCycle:
                return SimpleNamespace(template_ids=[11, 12])
            key = next(iter(statement.compile().params.values()))
            return SimpleNamespace(template_kind="performance", status="active" if key == 11 else "inactive")

        async def get(self, _model, key):
            return SimpleNamespace(template_kind="performance", status="active" if key == 11 else "inactive")

    service = PerformanceProjectService(Db())
    await service.validate_template("cycle:one", 11)
    with pytest.raises(ProjectValidationError, match="当前绩效周期"):
        await service.validate_template("cycle:one", 99)
    with pytest.raises(ProjectValidationError, match="已启用"):
        await service.validate_template("cycle:one", 12)


@pytest.mark.asyncio
async def test_project_template_candidates_scope_and_order(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router
    cycle = SimpleNamespace(cycle_ref="cycle:one", template_ids=[12, 11])
    async def get_cycle(*_args):
        return cycle
    monkeypatch.setattr(projects_router, "_get_cycle", get_cycle)

    class Db:
        async def scalar(self, _statement):
            return 1

        async def execute(self, _statement):
            rows = [SimpleNamespace(id=key, name=f"模板{key}", description="描述", status="active") for key in [11, 12]]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    allowed = await projects_router.project_templates(1, context("performance.cycles.manage"), Db())
    assert [row["template_id"] for row in allowed] == [12, 11]
    allowed = await projects_router.project_templates(1, context("performance.projects.manage", refs=("project:one",)), Db())
    assert len(allowed) == 2
    for actor in [context(), context("performance.projects.manage")]:
        with pytest.raises(HTTPException) as error:
            await projects_router.project_templates(1, actor, Db())
        assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_project_template_workflow_returns_distribution_assessment_options(monkeypatch):
    from app.performance import projects_router
    from app.performance.models import PerformanceTemplate, PerformanceTemplateWorkflow
    cycle = SimpleNamespace(cycle_ref="cycle:one", template_ids=[11])
    nodes = [{"node_id": "final", "node_type": "evaluation", "include_final_result": True, "content_bindings": {"fill": ["rating"]}}]
    workflow = SimpleNamespace(nodes=nodes, content_library=[{
        "content_id": "rating", "type": "rating", "name": "评级内容", "description": "最终等级",
        "items": [{"id": "grade", "label": "绩效等级"}], "options": [{"id": "level-a", "code": "A", "label": "优秀"}, {"id": "level-b", "code": "B", "label": "良好"}],
    }])
    async def get_cycle(*_args): return cycle
    async def get_nodes(*_args): return nodes, 0, 0
    monkeypatch.setattr(projects_router, "_get_cycle", get_cycle)
    monkeypatch.setattr("app.performance.template_workflow_service.PerformanceTemplateWorkflowService.get_nodes", get_nodes)
    class Db:
        async def get(self, model, _key):
            if model is PerformanceTemplate: return SimpleNamespace(template_kind="performance")
            if model is PerformanceTemplateWorkflow: return workflow
            return None
    result = await projects_router.project_template_workflow(1, 11, context("performance.cycles.manage"), Db())
    assert result["distribution_assessment_options"] == [{"id": "grade", "label": "绩效等级", "description": "最终等级", "grade_options": [{"value": "A", "label": "A", "legacy_value": "level-a"}, {"value": "B", "label": "B", "legacy_value": "level-b"}]}]


@pytest.mark.asyncio
async def test_started_project_cannot_change_template():
    target = project(status="STARTED")
    target.settings["template_id"] = 11
    with pytest.raises(ProjectValidationError, match="已启动项目不能更换"):
        await PerformanceProjectService(SimpleNamespace()).update_project(target, {"name": target.name, "template_id": 12}, actor_type="PORTAL_USER", actor_id=1)


@pytest.mark.asyncio
async def test_cycle_templates_isolated_postgres_migration_api_round_trip():
    import os
    if os.getenv("RUN_PERFORMANCE_DB_TEST") != "1":
        pytest.skip("需显式启用本地隔离数据库验收")
    from uuid import uuid4
    import importlib.util
    from pathlib import Path
    import httpx
    from fastapi import FastAPI
    from sqlalchemy import text, select
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from app.performance import projects_router, cycles_router
    from app.performance.models import PerformanceAuditEvent, PerformanceProject, PerformanceTemplate

    assert make_url(settings.db_url_async).host in {"localhost", "127.0.0.1"}
    schema = f"pm_template_{uuid4().hex}"
    engine = create_async_engine(settings.db_url_async, poolclass=NullPool)
    migration_path = Path(__file__).resolve().parents[1] / "alembic/versions/0275_performance_cycle_templates.py"
    spec = importlib.util.spec_from_file_location("cycle_templates_migration", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        try:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            tables = (await connection.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE 'performance_%'"))).scalars().all()
            for table in tables:
                await connection.execute(text(f'CREATE TABLE "{schema}"."{table}" (LIKE public."{table}" INCLUDING ALL)'))
            serial_columns = (await connection.execute(text("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema=:schema AND column_default LIKE 'nextval(%'"), {"schema": schema})).all()
            for index, (table, column) in enumerate(serial_columns):
                sequence = f'"{schema}"."fixture_seq_{index}"'
                await connection.execute(text(f'CREATE SEQUENCE {sequence}'))
                await connection.execute(text(f"ALTER TABLE \"{schema}\".\"{table}\" ALTER COLUMN \"{column}\" SET DEFAULT nextval('{sequence}')"))
            await connection.execute(text(f'SET LOCAL search_path TO "{schema}", public'))
            existing = (await connection.execute(text("SELECT column_name FROM information_schema.columns WHERE table_schema=:schema AND table_name='performance_cycles'"), {"schema": schema})).scalars().all()
            if "template_ids" in existing:
                await connection.execute(text("ALTER TABLE performance_cycles DROP COLUMN template_ids"))
            def apply(sync, method):
                with Operations.context(MigrationContext.configure(sync)):
                    getattr(migration, method)()
            await connection.run_sync(lambda sync: apply(sync, "upgrade"))
            await connection.run_sync(lambda sync: apply(sync, "downgrade"))
            await connection.execute(text("INSERT INTO performance_cycles (id,cycle_ref,name,language,period_year,period_type,template_id,start_at,end_at,lock_rule,pre_lock_sync_mode,leaver_enabled,leaver_participation_mode,status,created_by_type,created_by_ref) VALUES (910001,'cycle:templates','模板验收','zh-CN',2026,'CUSTOM',910011,'2026-01-01T00:00:00Z','2026-12-31T00:00:00Z','IMMEDIATE','MANUAL',false,'CREATE_TASK','DRAFT','PORTAL_USER','1')"))
            await connection.run_sync(lambda sync: apply(sync, "upgrade"))
            assert (await connection.execute(text("SELECT template_ids FROM performance_cycles WHERE id=910001"))).scalar_one() == [910011]
            await connection.execute(text("UPDATE performance_cycles SET template_ids='[910011,910012]'::jsonb"))
            with pytest.raises(RuntimeError, match="多模板"):
                await connection.run_sync(lambda sync: apply(sync, "downgrade"))
            await connection.execute(text("UPDATE performance_cycles SET template_ids='[910011]'::jsonb"))
            await connection.run_sync(lambda sync: apply(sync, "downgrade"))
            await connection.run_sync(lambda sync: apply(sync, "upgrade"))
            session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
            try:
                for key in [910011, 910012, 910099]:
                    session.add(PerformanceTemplate(id=key, name=f"模板{key}", description="验收描述", template_kind="performance", status="active", created_by_type="PORTAL_USER", created_by_ref="1"))
                target = PerformanceProject(id=910002, project_ref="project:templates", cycle_ref="cycle:templates", name="新疆项目", status="DRAFT", administrators=[], settings={"template_id": 910011})
                session.add(target)
                await session.commit()
                app = FastAPI()
                app.include_router(cycles_router.router, prefix="/api/v1")
                app.include_router(projects_router.router, prefix="/api/v1")
                app.dependency_overrides[projects_router.get_session] = lambda: session
                app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    response = await client.patch("/api/v1/performance/cycles/910001", json={"template_ids": [910011, 910012, 910011]})
                    assert response.status_code == 200, response.text
                    assert response.json()["template_ids"] == [910011, 910012]
                    assert (await client.get("/api/v1/performance/cycles/910001")).json()["template_ids"] == [910011, 910012]
                    url = "/api/v1/performance/cycles/910001/project-templates"
                    assert [row["template_id"] for row in (await client.get(url)).json()] == [910011, 910012]
                    assert (await client.get(url + "/910011/workflow")).status_code == 200
                    assert (await client.get(url + "/910099/workflow")).status_code == 422
                    project_url = "/api/v1/performance/projects/910002"
                    assert (await client.patch(project_url, json={"name": "新疆项目", "template_id": 910012})).status_code == 200
                    session.expunge_all()
                    assert (await session.scalar(select(PerformanceProject.settings).where(PerformanceProject.id == 910002)))["template_id"] == 910012
                    assert (await client.get(project_url)).json()["template_id"] == 910012
                    assert (await client.patch(project_url, json={"name": "新疆项目", "template_id": 910099})).status_code == 422
                    assert (await client.patch("/api/v1/performance/cycles/910001", json={"template_ids": [910011]})).status_code == 422
                    assert (await client.get(project_url)).json()["template_id"] == 910012
                    audit = (await session.execute(select(PerformanceAuditEvent).where(PerformanceAuditEvent.event_type == "PERFORMANCE_CYCLE_UPDATED"))).scalars().first()
                    assert audit.after_state["template_ids"] == [910011, 910012]
                    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.projects.manage", refs=("project:templates",))
                    assert (await client.get(url)).status_code == 200
                    assert (await client.get(url + "/910012/workflow")).status_code == 200
                    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.projects.manage", refs=("project:elsewhere",))
                    assert (await client.get(url)).status_code == 403
                    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
                    assert (await client.get(url)).status_code == 403
                    assert (await client.get(url + "/910012/workflow")).status_code == 403
                    assert (await client.patch(project_url, json={"name": "拒绝"})).status_code == 403
            finally:
                await session.close()
        finally:
            await transaction.rollback()
        assert (await connection.execute(text("SELECT 1 FROM pg_namespace WHERE nspname=:schema"), {"schema": schema})).first() is None
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("selected,expected", [(["PROJECT_ADMIN"], True), (["PROJECT_ADMIN", "HRBP"], True), (["HRBP"], False), ([], False)])
async def test_project_data_manager_selection_uses_project_administrators(statistics_db, selected, expected):
    from fastapi import HTTPException
    from app.performance.projects_router import _project_data_scope

    target = statistics_db.projects[0]
    target.settings["data_managers"] = selected
    if expected:
        assert await _project_data_scope(context(), target, statistics_db, "performance.frontend.data-view") is None
        target.administrators = []
    with pytest.raises(HTTPException) as error:
        await _project_data_scope(context("performance.projects.manage", refs=(target.project_ref,)), target, statistics_db, "performance.frontend.data-view")
    assert error.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["inactive", "function", "custom"])
async def test_project_data_manager_role_config_is_enforced_per_request(statistics_db, change):
    from fastapi import HTTPException
    from app.performance.projects_router import _project_data_scope

    target = statistics_db.projects[0]
    assert await _project_data_scope(context(), target, statistics_db, "performance.frontend.data-view") is None
    if change == "inactive":
        statistics_db.roles[0].is_active = False
    elif change == "function":
        statistics_db.roles[0].function_permission_keys = ["performance.frontend.progress"]
        assert await _project_data_scope(context(), target, statistics_db, "performance.frontend.progress") is None
    else:
        statistics_db.roles[0].code = "custom.same-name"
    with pytest.raises(HTTPException) as error:
        await _project_data_scope(context(), target, statistics_db, "performance.frontend.data-view")
    assert error.value.status_code == 403


def _configure_data_manager_hrbp(db):
    db.projects[0].administrators = []
    db.projects[0].settings["data_managers"] = ["HRBP"]
    db.hrbp_permissions = [SimpleNamespace(cycle_ref="cycle:1", hrbp_employee_no="MANAGER", scope=["集团/研发"], invisible_people=["HIDDEN"])]
    db.members = [_statistics_member(no) for no in ["VISIBLE", "CHILD", "HIDDEN", "SIBLING", "PARENT"]]
    for member, org in zip(db.members, ["集团/研发", "集团/研发/平台", "集团/研发", "集团/研发二部", "集团"]):
        member.organization_ref = org
    db.tasks = [_statistics_task(member.employee_no, task_id=100+i) for i, member in enumerate(db.members)]


@pytest.mark.asyncio
async def test_project_data_manager_hrbp_uses_cycle_scope_and_hidden_people(statistics_db):
    from fastapi import HTTPException
    from app.performance.projects_router import _project_data_scope

    db = statistics_db
    _configure_data_manager_hrbp(db)
    target = db.projects[0]
    target.settings.pop("data_managers")
    db.members.append(SimpleNamespace(employee_no="OLD", snapshot_id=20, organization_ref="集团/研发"))
    assert await _project_data_scope(context(), target, db, "performance.frontend.data-view") == {"VISIBLE", "CHILD"}
    target.settings["data_managers"] = ["PROJECT_ADMIN"]
    with pytest.raises(HTTPException):
        await _project_data_scope(context(), target, db, "performance.frontend.data-view")
    target.settings["data_managers"] = ["HRBP"]
    db.hrbp_permissions[0].cycle_ref = "cycle:other"
    with pytest.raises(HTTPException):
        await _project_data_scope(context(), target, db, "performance.frontend.data-view")
    db.hrbp_permissions[0].cycle_ref = "cycle:1"
    db.hrbp_permissions[0].invisible_people += ["VISIBLE", "CHILD"]
    with pytest.raises(HTTPException):
        await _project_data_scope(context(), target, db, "performance.frontend.data-view")


@pytest.mark.asyncio
async def test_project_hrbp_global_rules_apply_to_data_scope_without_overriding_admin_union(statistics_db, monkeypatch):
    from app.performance import projects_router, hrbp_scope_service
    from app.performance.snapshot_service import RosterAuthorizationInput, build_snapshot_people

    db = statistics_db
    _configure_data_manager_hrbp(db)
    original_get = db.get
    setting = SimpleNamespace(hrbp_invisible_rules=[{"conditions": [{"field": "employee", "operator": "include", "values": ["CHILD"]}]}], hrbp_invisible_people=[], hrbp_invisible_scope_enabled=False)

    async def get(model, identity):
        if model is PerformanceOtherPermissionSetting:
            return setting
        return await original_get(model, identity)

    async def roster(_db):
        return build_snapshot_people([RosterAuthorizationInput(no, no) for no in ["VISIBLE", "CHILD", "HIDDEN"]])

    monkeypatch.setattr(db, "get", get)
    monkeypatch.setattr(hrbp_scope_service, "load_hrbp_roster_people", roster)
    target = db.projects[0]
    assert await projects_router._project_data_scope(context(), target, db, "performance.frontend.data-view") == {"VISIBLE"}
    setting.hrbp_invisible_rules = []
    assert await projects_router._project_data_scope(context(), target, db, "performance.frontend.data-view") == {"VISIBLE", "CHILD"}
    setting.hrbp_invisible_rules = [{"conditions": [{"field": "employee", "operator": "include", "values": ["VISIBLE", "CHILD"]}]}]
    target.settings["data_managers"] = ["PROJECT_ADMIN", "HRBP"]
    target.administrators = ["管理员"]
    assert await projects_router._project_data_scope(context(), target, db, "performance.frontend.data-view") is None


@pytest.mark.asyncio
async def test_project_data_manager_hrbp_does_not_accept_unmapped_portal_id(statistics_db, monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router

    _configure_data_manager_hrbp(statistics_db)
    async def actor(*args, **kwargs):
        return SimpleNamespace(actor_type="PORTAL_USER", actor_ref="MANAGER")
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    with pytest.raises(HTTPException):
        await projects_router._project_data_scope(context(), statistics_db.projects[0], statistics_db, "performance.frontend.data-view")


@pytest.mark.asyncio
async def test_project_data_manager_dual_identity_combines_eligible_sources(statistics_db):
    from app.performance.projects_router import _project_data_scope

    _configure_data_manager_hrbp(statistics_db)
    target = statistics_db.projects[0]
    target.settings["data_managers"] = ["HRBP", "PROJECT_ADMIN"]
    target.administrators = ["管理员"]
    assert await _project_data_scope(context(), target, statistics_db, "performance.frontend.data-view") is None
    statistics_db.roles[0].is_active = False
    assert await _project_data_scope(context(), target, statistics_db, "performance.frontend.data-view") == {"VISIBLE", "CHILD"}


@pytest.mark.asyncio
async def test_project_data_manager_hrbp_statistics_and_matrix_share_visible_counts(statistics_db):
    from app.performance.projects_router import project_management_statistics, project_matrix

    _configure_data_manager_hrbp(statistics_db)
    report = await project_management_statistics(1, "level", context(), statistics_db)
    matrix = await project_matrix(1, context(), statistics_db)
    assert report.totalParticipants == matrix.total == 2
    assert report.distribution == {"one": 0, "five": 2}
    names = [person.employee_no for row in matrix.completed_rows for cell in row.cells.values() for person in cell.people]
    assert set(names) == {"VISIBLE", "CHILD"}


@pytest.mark.asyncio
async def test_project_data_manager_scope_filters_progress_before_counting(monkeypatch):
    from app.performance import projects_router
    from app.performance.models import PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceResultOpening

    node = SimpleNamespace(id=31, node_id="review", node_type="evaluation", name="自评", config={"template": {"executor_types": ["SUBJECT"]}})
    values = {
        PerformanceProjectMember: [SimpleNamespace(employee_no=no) for no in ["VISIBLE", "HIDDEN"]],
        PerformanceProjectNodeSnapshot: [node],
        PerformanceNodeTask: [SimpleNamespace(node_snapshot_id=31, target_employee_no="VISIBLE", status="pending", submitted_at=None, available_at=None, due_at=None), SimpleNamespace(node_snapshot_id=31, target_employee_no="HIDDEN", status="completed", submitted_at=True)],
        PerformanceResultOpening: [],
    }
    class Db:
        async def scalar(self, query):
            return 21
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    result = await projects_router._project_completion_nodes([_pm_project(1, "项目", 1)], Db(), scopes={1: {"VISIBLE"}})
    review = next(item for item in result if item["key"] == "self-review")
    assert (review["total_count"], review["completed_count"], review["completion_rate"]) == (1, 0, 0)


@pytest.mark.asyncio
async def test_project_data_managers_isolated_postgres_api_scope_and_revocation(monkeypatch):
    import os
    if os.getenv("RUN_PERFORMANCE_DB_TEST") != "1":
        pytest.skip("需显式启用本地隔离数据库验收")
    from datetime import UTC, datetime
    from uuid import uuid4
    import httpx
    from fastapi import FastAPI
    from sqlalchemy import text, select
    from sqlalchemy.engine import make_url
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool
    from app.performance import projects_router
    from app.performance.models import PerformanceRole, PerformanceProject, PerformanceCycle, PerformanceHrbpPermission, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson, PerformanceProjectMemberSnapshot, PerformanceProjectMember

    assert make_url(settings.db_url_async).host in {"localhost", "127.0.0.1"}
    monkeypatch.setattr(settings, "APP_ENV", "prod")
    monkeypatch.setattr(settings, "PERFORMANCE_DEV_ADMIN_DEBUG", False)
    schema = f"pm_data_managers_{uuid4().hex}"
    engine = create_async_engine(settings.db_url_async, poolclass=NullPool)
    try:
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
                tables = (await connection.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE 'performance_%'"))).scalars().all()
                for table in tables:
                    await connection.execute(text(f'CREATE TABLE "{schema}"."{table}" (LIKE public."{table}" INCLUDING ALL)'))
                serial_columns = (await connection.execute(text("SELECT table_name,column_name FROM information_schema.columns WHERE table_schema=:schema AND column_default LIKE 'nextval(%'"), {"schema": schema})).all()
                for index, (table, column) in enumerate(serial_columns):
                    sequence = f'"{schema}"."fixture_seq_{index}"'
                    await connection.execute(text(f'CREATE SEQUENCE {sequence}'))
                    await connection.execute(text(f"ALTER TABLE \"{schema}\".\"{table}\" ALTER COLUMN \"{column}\" SET DEFAULT nextval('{sequence}')"))
                await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                await connection.execute(text("ALTER TABLE performance_cycles ADD COLUMN IF NOT EXISTS template_ids JSONB NOT NULL DEFAULT '[]'"))
                await connection.execute(text("ALTER TABLE performance_node_tasks ADD COLUMN IF NOT EXISTS phase_id VARCHAR(96) NOT NULL DEFAULT ''"))
                session = AsyncSession(bind=connection, join_transaction_mode="create_savepoint", expire_on_commit=False)
                try:
                    session.add(PerformanceCycle(id=901, cycle_ref="cycle:data", name="权限隔离验收", period_year=2026, period_type="CUSTOM", start_at=datetime(2026,1,1,tzinfo=UTC), end_at=datetime(2026,12,31,tzinfo=UTC), lock_rule="IMMEDIATE", created_by_type="PORTAL_USER", created_by_ref="1"))
                    session.add(PerformanceAuthorizationSnapshot(id=902, cycle_ref="cycle:data", status="LOCKED"))
                    session.add(PerformanceAuthorizationSnapshotPerson(id=903, snapshot_id=902, employee_no="HRBP1", portal_user_id=1, display_name="HRBP本人"))
                    for i, code in enumerate(["performance.project_admin", "performance.hrbp"]):
                        session.add(PerformanceRole(id=910+i, code=code, name="项目管理员" if i == 0 else "HRBP", role_type="MANAGEMENT", is_active=True, is_system=True, function_permission_keys=["performance.frontend.progress", "performance.frontend.data-view"]))
                    session.add(PerformanceProject(id=920, project_ref="project:data", cycle_ref="cycle:data", name="权限测试项目", status="STARTED", administrators=["管理员"], settings={"data_managers": ["PROJECT_ADMIN", "HRBP"]}))
                    session.add(PerformanceProjectMemberSnapshot(id=930, project_id=920, cycle_ref="cycle:data", snapshot_version=1, source_snapshot_id=902))
                    session.add(PerformanceProjectMember(id=940, snapshot_id=930, employee_no="OLD", display_name="旧快照", organization_ref="集团/研发"))
                    session.add(PerformanceProjectMemberSnapshot(id=931, project_id=920, cycle_ref="cycle:data", snapshot_version=2, source_snapshot_id=902))
                    for i, (no, org) in enumerate([("VISIBLE", "集团/研发"), ("CHILD", "集团/研发/平台"), ("HIDDEN", "集团/研发"), ("OUTSIDE", "集团/研发二部")]):
                        session.add(PerformanceProjectMember(id=950+i, snapshot_id=931, employee_no=no, display_name=no, organization_ref=org, position_level="J6", hire_date=datetime(2020,1,1).date()))
                    session.add(PerformanceHrbpPermission(id=960, cycle_ref="cycle:data", hrbp_employee_no="HRBP1", scope=["集团/研发"], invisible_people=["HIDDEN"]))
                    await session.commit()
                    app = FastAPI()
                    app.include_router(projects_router.router, prefix="/api/v1")
                    app.dependency_overrides[projects_router.get_session] = lambda: session
                    app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                        members_url = "/api/v1/performance/projects/920/members"
                        matrix_url = "/api/v1/performance/projects/920/matrix"
                        report_url = "/api/v1/performance/project-management/statistics?cycle_id=901"
                        overview_url = "/api/v1/performance/project-management/overview"
                        response = await client.get(members_url)
                        assert response.status_code == 200, response.text
                        assert response.json()["total"] == 4
                        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
                        response = await client.get(members_url)
                        assert "direct_supervisor" in response.json()["items"][0]["visible_profile_fields"]
                        assert response.json()["items"][0]["hire_date"] == "2020-01-01"
                        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
                        assert (await client.get(matrix_url)).json()["total"] == 4
                        assert (await client.get(report_url)).json()["totalParticipants"] == 4
                        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context("performance.cycles.manage")
                        response = await client.patch("/api/v1/performance/projects/920", json={"name": "权限测试项目", "data_managers": ["HRBP"]})
                        assert response.status_code == 200, response.text
                        session.expunge_all()
                        assert (await session.scalar(select(PerformanceProject.settings).where(PerformanceProject.id == 920)))["data_managers"] == ["HRBP"]
                        app.dependency_overrides[projects_router.get_performance_access_context] = lambda: context()
                        response = await client.get(members_url + "?page_size=1")
                        assert response.status_code == 200, response.text
                        assert response.json()["total"] == 2
                        assert len(response.json()["items"]) == 1
                        assert (await client.get(matrix_url)).json()["total"] == 2
                        assert (await client.get(report_url)).json()["totalParticipants"] == 2
                        assert (await client.get(overview_url)).json()["projects"][0]["project_id"] == 920
                        role = await session.get(PerformanceRole, 911)
                        role.function_permission_keys = ["performance.frontend.progress"]
                        await session.commit()
                        assert (await client.get(members_url)).status_code == 403
                        assert (await client.get(matrix_url)).status_code == 403
                        assert (await client.get(report_url)).status_code == 404
                        assert (await client.get(overview_url)).json()["projects"]
                        role.function_permission_keys = ["performance.frontend.data-view"]
                        await session.commit()
                        overview = (await client.get(overview_url)).json()
                        assert overview["projects"][0]["project_id"] == 920
                        assert overview["completion_nodes"] == []
                        assert (await client.get(members_url)).json()["total"] == 2
                        role.is_active = False
                        await session.commit()
                        assert (await client.get(overview_url)).json()["projects"] == []
                        role.is_active = True
                        role.function_permission_keys = ["performance.frontend.progress", "performance.frontend.data-view"]
                        permission = await session.get(PerformanceHrbpPermission, 960)
                        permission.scope = ["其他部门"]
                        await session.commit()
                        assert (await client.get(members_url)).status_code == 403
                        assert (await client.get(overview_url)).json()["projects"] == []
                        permission.scope = ["集团/研发"]
                        await session.commit()
                        assert (await client.get(members_url)).json()["total"] == 2
                        await session.delete(permission)
                        await session.commit()
                        assert (await client.get(members_url)).status_code == 403
                finally:
                    await session.close()
            finally:
                await transaction.rollback()
            assert (await connection.execute(text("SELECT 1 FROM pg_namespace WHERE nspname=:schema"), {"schema": schema})).first() is None
    finally:
        await engine.dispose()


def test_timeline_node_state_is_time_driven():
    from datetime import UTC, datetime

    from app.performance.projects_router import _timeline_node_state

    now = datetime(2026, 10, 29, tzinfo=UTC)
    assert _timeline_node_state("2026-11-01T00:00:00+00:00", "2026-11-10T00:00:00+00:00", now) == "not_started"
    assert _timeline_node_state("2026-10-01T00:00:00+00:00", "2026-11-10T00:00:00+00:00", now) == "in_progress"
    assert _timeline_node_state("2026-10-01T00:00:00+00:00", "2026-10-10T00:00:00+00:00", now) == "ended"
    assert _timeline_node_state(None, None, now) == "unscheduled"


@pytest.mark.asyncio
@pytest.mark.parametrize("completed_first", [False, True])
async def test_communication_progress_excludes_revoked_and_old_snapshot_tasks(completed_first):
    from sqlalchemy import JSON, MetaData, create_engine
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from sqlalchemy.schema import CreateTable
    from app.performance import projects_router
    from app.performance.models import (
        PerformanceAuthorizationSnapshotPerson, PerformanceNodeTask,
        PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot,
    )

    metadata = MetaData()
    for model in (PerformanceProjectMemberSnapshot, PerformanceProjectNodeSnapshot,
                  PerformanceNodeTask, PerformanceAuthorizationSnapshotPerson):
        table = model.__table__.to_metadata(metadata)
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
            if not column.primary_key:
                column.nullable = True
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            for table in metadata.tables.values():
                connection.execute(CreateTable(table, include_foreign_key_constraints=[]))
            snapshots = metadata.tables["performance_project_member_snapshots"]
            connection.execute(snapshots.insert(), [
                {"id": 4, "project_id": 7, "source_snapshot_id": 100},
                {"id": 5, "project_id": 7, "source_snapshot_id": 101},
                {"id": 6, "project_id": 8, "source_snapshot_id": 102},
            ])
            nodes = metadata.tables["performance_project_node_snapshots"]
            connection.execute(nodes.insert(), [{"id": node_id, "project_id": 7,
                "node_type": "evaluation", "config": {"template": {
                    "executor_role_code": "assessment.reviewer_360"}}} for node_id in (11, 12)])
            tasks = metadata.tables["performance_node_tasks"]
            now = datetime(2026, 11, 21, tzinfo=UTC)
            def task(key, handler, *, snapshot=5, node=11, completed=False, revoked=False):
                return {"id": key, "project_id": 7, "cycle_ref": "C1",
                    "member_snapshot_id": snapshot, "node_snapshot_id": node,
                    "target_employee_no": "E1", "handler_ref": handler,
                    "task_kind": "evaluation", "status": "completed" if completed else "pending",
                    "submitted_at": now if completed else None, "revoked_at": now if revoked else None}
            connection.execute(tasks.insert(), [
                task(1, "H1", completed=completed_first),
                task(2, "H1", node=12, completed=not completed_first),
                task(3, "H2"), task(4, "REVOKED", revoked=True),
                task(5, "OLD", snapshot=4, completed=True),
            ])
            with Session(bind=connection) as session:
                class Db:
                    async def execute(self, query):
                        return session.execute(query)
                project = SimpleNamespace(id=7, cycle_ref="C1")
                assert await projects_router._communication_progress(Db(), project, {"E1", "E2"}) == {"E1": "1/2", "E2": "0/0"}
                detail = await projects_router._communication_progress_detail(Db(), project, {"E1", "E2"})
                assert detail["E1"] == {
                    "completion": "1/2", "evaluated": [{"name": "H1", "dimission": False}],
                    "pending": [{"name": "H2", "dimission": False}], "dimission_count": 0,
                    "invite_stage": "in_progress",
                }
                assert detail["E2"]["completion"] == "0/0"
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_communication_progress_counts_invited_and_voluntary_people_once():
    from app.performance import projects_router

    reviewer = SimpleNamespace(config={"template": {"executor_role_code": "assessment.reviewer_360"}})
    manager = SimpleNamespace(config={"template": {"executor_role_code": "assessment.line_manager"}})
    def task(handler, completed=False):
        return SimpleNamespace(target_employee_no="E1", handler_ref=handler, status="completed" if completed else "pending", submitted_at=None)
    class Db:
        async def execute(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_node_tasks.project_id = 7" in sql
            assert "performance_node_tasks.cycle_ref = 'C1'" in sql
            assert "performance_node_tasks.task_kind = 'evaluation'" in sql
            return SimpleNamespace(all=lambda: [(task("invited", True), reviewer), (task("voluntary"), reviewer), (task("invited"), reviewer), (task("manager", True), manager)])
    assert await projects_router._communication_progress(Db(), SimpleNamespace(id=7, cycle_ref="C1"), {"E1", "E2"}) == {"E1": "1/2", "E2": "0/0"}


@pytest.mark.asyncio
async def test_communication_progress_detail_joins_member_snapshot_for_person_names_and_dimission():
    from app.performance import projects_router

    reviewer = SimpleNamespace(config={"template": {"executor_role_code": "assessment.reviewer_360"}})
    def task(handler, completed=False):
        return SimpleNamespace(target_employee_no="E1", handler_ref=handler, status="completed" if completed else "pending", submitted_at=None)
    class Db:
        def __init__(self):
            self.calls = 0
        async def execute(self, query):
            self.calls += 1
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            if self.calls == 1:  # 节点任务查询
                assert "performance_node_tasks.project_id = 7" in sql
                return SimpleNamespace(all=lambda: [(task("H1", True), reviewer), (task("H2"), reviewer)])
            if self.calls == 2:  # 最新成员快照查询（project_id 在 member_snapshots 表上）
                assert "performance_project_member_snapshots" in sql
                assert "performance_project_members" not in sql
                assert sql.index("max(performance_project_member_snapshots.id)") < sql.index("performance_project_member_snapshots.project_id = 7")
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [5]))
            # 评估人 person join
            assert "performance_authorization_snapshot_people" in sql
            assert "performance_project_member_snapshots.id IN (5)" in sql
            return SimpleNamespace(all=lambda: [
                (5, "H1", "邓超", "在职", "在职"),
                (5, "H2", "张玉柱", None, "离职"),
            ])
    result = await projects_router._communication_progress_detail(Db(), SimpleNamespace(id=7, cycle_ref="C1"), {"E1"})
    assert result["E1"] == {
        "completion": "1/2",
        "evaluated": [{"name": "邓超", "dimission": False}],
        "pending": [{"name": "张玉柱", "dimission": True}],
        "dimission_count": 1,
        "invite_stage": "in_progress",
    }


@pytest.mark.asyncio
async def test_previous_published_level_uses_latest_employee_release_without_live_fallback():
    from app.performance import projects_router
    current = SimpleNamespace(start_at="2026-11-01")
    newer, older = SimpleNamespace(id=9), SimpleNamespace(id=8)
    def opening(employee, level):
        return SimpleNamespace(employee_no=employee, published_position_level=level)
    class Db:
        async def scalar(self, query):
            return current
        async def execute(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_cycles.start_at < '2026-11-01'" in sql
            assert "ORDER BY performance_cycles.start_at DESC" in sql
            return SimpleNamespace(all=lambda: [(opening("E1", None), newer), (opening("E1", "P5"), older), (opening("E2", "P6"), newer), (opening("E3", "P6"), newer), (opening("E3", "P7"), newer)])
    assert await projects_router._previous_published_position_levels(Db(), SimpleNamespace(cycle_ref="C1"), {"E1", "E2", "E3"}) == {"E1": None, "E2": "P6", "E3": None}


@pytest.mark.asyncio
async def test_result_opening_freezes_position_and_does_not_overwrite_existing(monkeypatch):
    from app.performance import projects_router
    recorded = []
    monkeypatch.setattr(projects_router.PerformanceAuditService, "append_event", lambda self, event: recorded.append(event))
    class Db:
        async def scalar(self, statement):
            assert statement.compile().params["published_position_level"] == "P6"
            assert "ON CONFLICT (project_id, employee_no) DO NOTHING" in str(statement)
            return 1
    assert await projects_router._open_result(Db(), SimpleNamespace(id=1, cycle_ref="C1"), "E1", actor_type="EMPLOYEE", actor_ref="M1", tasks=[], final=SimpleNamespace(id=2), member=SimpleNamespace(position_level="P6"))
    assert recorded[0].after_state["published_position_level"] == "P6"


@pytest.mark.asyncio
async def test_result_communication_template_task_keeps_identity_and_target_authorization(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router
    task = SimpleNamespace(id=1, handler_ref="M1", task_kind="result_communication", target_employee_no="E1", cycle_ref="C1")
    node = SimpleNamespace(node_type="result_communication")
    class Db:
        async def execute(self, query):
            return SimpleNamespace(first=lambda: (task, node), scalars=lambda: SimpleNamespace(all=lambda: []))
    async def actor(db, context, **kwargs):
        return SimpleNamespace(actor_ref="M1")
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    assert await projects_router._self_summary_task(1, context(), Db(), "evaluation") == (task, node)
    assert projects_router._task_entry_mode(task) == "template_task"
    task.handler_ref = "OTHER"
    with pytest.raises(HTTPException) as denied:
        await projects_router._self_summary_task(1, context(), Db(), "evaluation")
    assert denied.value.status_code == 404


@pytest.mark.asyncio
async def test_calibration_people_rejects_non_frozen_assignment_and_filters_phase(monkeypatch):
    from app.performance import projects_router
    async def actor(db, context):
        return SimpleNamespace(actor_ref="CAL")
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    node = SimpleNamespace(project_id=1, node_type="calibration", config={"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "CAL", "employee_no": "E1"}]}]}})
    def task(employee):
        return SimpleNamespace(id=1, project_id=1, task_kind="calibration", phase_id="p1", handler_ref="CAL", target_employee_no=employee)
    class Db:
        async def execute(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_node_tasks.phase_id = 'p1'" in sql
            return SimpleNamespace(all=lambda: [(task("E2"), node, None)])
        async def get(self, model, key):
            return None
    assert await projects_router.workbench_task_people("cal", 1, "all", context(), Db(), phase_id="p1") == []



def test_published_position_migration_round_trip_and_history_guard():
    import importlib.util
    from pathlib import Path
    from sqlalchemy import create_engine, text
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parents[1] / "alembic/versions/0288_performance_published_position_level.py"
    spec = importlib.util.spec_from_file_location("published_position_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE performance_result_openings (id INTEGER PRIMARY KEY, employee_no TEXT)"))
        connection.execute(text("INSERT INTO performance_result_openings VALUES (1, 'E1')"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert connection.scalar(text("SELECT published_position_level FROM performance_result_openings WHERE id=1")) is None
            migration.downgrade()
            migration.upgrade()
            connection.execute(text("UPDATE performance_result_openings SET published_position_level='P6' WHERE id=1"))
            with pytest.raises(RuntimeError, match="历史结果证据"):
                migration.downgrade()
            assert connection.scalar(text("SELECT published_position_level FROM performance_result_openings WHERE id=1")) == "P6"
    engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,role", [
    ("evaluation", "assessment.reviewer_360"),
    ("evaluation", "assessment.line_manager"),
    ("work_summary", "assessment.reviewee"),
    ("result_communication", "assessment.line_manager"),
    ("calibration", "assessment.calibrator"),
    ("result_reconsideration", "assessment.line_manager"),
])
@pytest.mark.parametrize("scenario", ["visible", "hidden", "missing_name", "missing_member", "no_supervisor"])
async def test_task_detail_uses_source_snapshot_supervisor_name(monkeypatch, kind, role, scenario):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from app.performance import reconsideration_service
    from app.performance.models import PerformanceProject, PerformanceProjectMember

    member = PerformanceProjectMember(
        id=1, snapshot_id=7, employee_no="E1", display_name="员工",
        direct_supervisor_employee_no=None if scenario == "no_supervisor" else "M1",
    ) if scenario != "missing_member" else None
    task = SimpleNamespace(
        id=9, project_id=3, cycle_ref="C1", member_snapshot_id=7, target_employee_no="E1",
        task_kind=kind, handler_ref="REVIEWER", submitted_at=None, status="pending",
        answer_version=1, answers={}, available_at=None, due_at=None, phase_id="",
    )
    node = SimpleNamespace(node_id="node", node_type=kind, name="评估", config={"template": {"executor_role_code": role}})
    project = SimpleNamespace(id=3, cycle_ref="C1", settings={})
    visible = scenario != "hidden"
    monkeypatch.setattr(routes, "_self_summary_task", AsyncMock(return_value=(task, node)))
    monkeypatch.setattr(routes, "_overdue_submission_allowed", AsyncMock(return_value=False))
    monkeypatch.setattr(routes, "_task_visible_content", AsyncMock(return_value=([], {})))
    monkeypatch.setattr(routes, "_effective_member_result", AsyncMock(return_value={"answers": {}, "source_task": None, "source_tasks": [], "source_kind": None, "calibrated": False}))
    monkeypatch.setattr(routes, "_reference_tabs", AsyncMock(return_value=[]))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="REVIEWER")))
    monkeypatch.setattr(routes, "resolve_subject_visibility_role", AsyncMock(return_value="other"))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"other": ["direct_supervisor"] if visible else []}))
    monkeypatch.setattr(routes, "_project_member_detail", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_reconsideration_detail", AsyncMock(return_value=(None, None)))
    monkeypatch.setattr(reconsideration_service, "reconsideration_tasks", AsyncMock(return_value=[]))
    monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", AsyncMock(return_value=SimpleNamespace(reason="复议")))

    class Db:
        async def get(self, model, key):
            assert model is PerformanceProject and key == 3
            return project

        async def scalar(self, query):
            assert query.column_descriptions[0]["entity"] is PerformanceProjectMember
            assert query.column_descriptions[0]["name"] == "PerformanceProjectMember"
            return member

        async def execute(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_authorization_snapshot_people.snapshot_id = performance_project_member_snapshots.source_snapshot_id" in sql
            assert "performance_project_member_snapshots.id IN (7)" in sql
            assert "performance_authorization_snapshot_people.employee_no IN ('M1')" in sql
            return SimpleNamespace(all=lambda: [] if scenario == "missing_name" else [(7, "M1", "冻结上级姓名")])

    for _ in range(2):
        detail = await (routes.get_self_summary(9, context(), Db()) if kind == "work_summary" else routes.get_template_task(9, context(), Db()))
        expected = "冻结上级姓名" if scenario == "visible" else None
        assert detail["person"]["direct_supervisor_name"] == expected
        assert detail["person"]["profile_fields"] == ([{"key": "direct_supervisor", "label": "直属上级", "value": expected}] if expected else [])
        assert "M1" not in str(detail["person"])


@pytest.mark.asyncio
async def test_supervisor_names_query_keeps_source_snapshot_versions_isolated():
    from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine
    from app.performance.projects_router import _snapshot_supervisor_names

    metadata = MetaData()
    snapshots = Table("performance_project_member_snapshots", metadata,
        Column("id", Integer, primary_key=True), Column("source_snapshot_id", Integer))
    people = Table("performance_authorization_snapshot_people", metadata,
        Column("snapshot_id", Integer), Column("employee_no", String), Column("display_name", String))
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        metadata.create_all(connection)
        connection.execute(snapshots.insert(), [{"id": 7, "source_snapshot_id": 10}, {"id": 8, "source_snapshot_id": 20}])
        connection.execute(people.insert(), [
            {"snapshot_id": 10, "employee_no": "M1", "display_name": "历史上级姓名"},
            {"snapshot_id": 20, "employee_no": "M1", "display_name": "另一周期姓名"},
        ])

        class Db:
            async def execute(self, query):
                return connection.execute(query)

        members = [SimpleNamespace(snapshot_id=number, direct_supervisor_employee_no="M1") for number in (7, 8)]
        assert await _snapshot_supervisor_names(Db(), members) == {
            (7, "M1"): "历史上级姓名", (8, "M1"): "另一周期姓名",
        }
    engine.dispose()


@pytest.mark.asyncio
async def test_supervisor_names_use_cycle_snapshot_even_when_manager_is_outside_project():
    from app.performance.projects_router import _snapshot_supervisor_names
    member = SimpleNamespace(snapshot_id=7, direct_supervisor_employee_no="M1")
    class Db:
        async def execute(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_authorization_snapshot_people.snapshot_id = performance_project_member_snapshots.source_snapshot_id" in sql
            assert "performance_project_member_snapshots.id IN (7)" in sql
            assert "performance_authorization_snapshot_people.employee_no IN ('M1')" in sql
            return SimpleNamespace(all=lambda: [(7, "M1", "冻结上级姓名")])
    assert await _snapshot_supervisor_names(Db(), [member]) == {(7, "M1"): "冻结上级姓名"}
    assert await _snapshot_supervisor_names(object(), [SimpleNamespace(snapshot_id=7, direct_supervisor_employee_no=None)]) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["project", "review", "communication"])
@pytest.mark.parametrize("visible", [True, False])
async def test_member_lists_keep_supervisor_name_visibility_and_zero_360_rate(monkeypatch, entry, visible):
    from app.performance import projects_router
    from app.performance.models import PerformanceProject, PerformanceProjectMember
    target = SimpleNamespace(id=1, cycle_ref="C1", administrators=[], settings={})
    member = PerformanceProjectMember(id=1, snapshot_id=7, employee_no="E1", display_name="员工", direct_supervisor_employee_no="M1", employee_type="正式员工")
    node = SimpleNamespace(id=2, project_id=1, node_type="result_communication" if entry == "communication" else "evaluation", node_id="manager", config={"template": {"executor_role_code": "assessment.line_manager"}})
    task = SimpleNamespace(id=3, project_id=1, member_snapshot_id=7, target_employee_no="E1", status="pending", available_at=None, due_at=None)
    async def get_project(*args): return target
    async def scope(*args): return None
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="VIEWER")
    async def rules(*args): return {role: ["direct_supervisor", "employee_type"] if visible else [] for role in ("leader", "activity_manager")}
    monkeypatch.setattr(projects_router, "_get_project", get_project)
    monkeypatch.setattr(projects_router, "_project_data_scope", scope)
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(projects_router, "load_subject_visibility_rules", rules)
    class Db:
        async def get(self, model, key): return target if model is PerformanceProject else None
        async def scalar(self, query): return 1 if "SELECT count(*)" in str(query) else None
        async def execute(self, query):
            sql = str(query)
            if "live_employment_status" in sql or (query.column_descriptions[0].get("entity") is projects_router.PerformanceProjectMemberSnapshot and len(query.column_descriptions) == 4):
                return SimpleNamespace(all=lambda: [])
            if "performance_authorization_snapshot_people" in sql:
                return SimpleNamespace(all=lambda: [(7, "M1", "冻结上级姓名")])
            if "performance_node_tasks.cycle_ref =" in sql:
                return SimpleNamespace(all=lambda: [])
            if query.column_descriptions[0].get("entity") is projects_router.PerformanceProjectMemberSnapshot:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            if "performance_project_node_snapshots" in sql and "performance_node_tasks" not in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [node]))
            if "performance_node_tasks" in sql and "JOIN" not in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            if entry != "project":
                return SimpleNamespace(all=lambda: [(task, node, member)])
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [member]))
    if entry == "project":
        result = await projects_router.list_project_members(1, keyword=None, page=1, page_size=50, sort_by=None, sort_order=None, context=context(), db=Db())
        row = result.items[0].model_dump()
    else:
        row = (await projects_router.workbench_task_people("manager", 1, "all", context(), Db(), None))[0]
    assert row["direct_supervisor"] == ("冻结上级姓名" if visible else None)
    assert row["completion"] == "0/0"
    assert row["employee_type"] == ("正式员工" if visible else None)
    assert ("employee_type" in row["visible_profile_fields"]) is visible


@pytest.mark.asyncio
@pytest.mark.parametrize("matrix_bu", [None, "研发BU", ""])
async def test_matrix_drilldown_members_intersects_data_scope(monkeypatch, matrix_bu):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes

    project = SimpleNamespace(id=7)
    actor, db = context(), object()
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=project))
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(return_value={"E1", "E2"}))
    drilldown = AsyncMock(return_value={"E2"})
    loader = AsyncMock(return_value=([
        routes.ProjectMemberResponse(id=2, root_review_id=2, project_id=7, employee_no="E2", display_name="员工二")
    ], [], 1))
    monkeypatch.setattr(routes, "_matrix_drilldown_scope", drilldown)
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_project_member_rows", loader)

    class Db:
        async def execute(self, _statement):
            return SimpleNamespace(all=lambda: [])

    db = Db()
    result = await routes.list_project_members(7, None, 1, 50, "name", "asc", actor, db, "J6", "three", matrix_bu)

    assert [item.employee_no for item in result.items] == ["E2"]
    drilldown.assert_awaited_once_with(project, {"E1", "E2"}, "J6", "three", db, bu=matrix_bu)
    loader.assert_awaited_once_with(project, {"E2"}, None, "name", "asc", actor, db, page=1, page_size=50)


@pytest.mark.asyncio
@pytest.mark.parametrize("bu,expected", [(None, {"E1", "E2", "E3"}), ("研发BU", {"E1"}), ("", {"E3"}), ("不存在", set())])
async def test_matrix_bu_snapshot_projection_and_drilldown(monkeypatch, bu, expected):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    members = [SimpleNamespace(id=index, employee_no=f"E{index}", display_name="员工", employment_status="在职", position_level="J3", bu=value) for index, value in enumerate([" 研发BU ", "运营BU", None], 1)]
    class Db:
        async def execute(self, statement):
            assert "employee_no IN" in str(statement)
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: members))
    values = {member.employee_no: (None, None, None, {"key": "three"}) for member in members}
    monkeypatch.setattr(routes, "_project_final_ratings", AsyncMock(return_value=([], values, None)))
    result = await routes._matrix_drilldown_scope(SimpleNamespace(id=7), {"E1", "E2", "E3"}, "J3", "three", Db(), bu=bu)
    assert result == expected
    assert routes.MatrixPersonResponse(**routes._matrix_person(members[0], 7)).bu == "研发BU"
    assert routes.MatrixPersonResponse(**routes._matrix_person(members[2], 7)).bu is None


@pytest.mark.asyncio
async def test_matrix_drilldown_members_requires_both_filters(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router as routes

    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=SimpleNamespace(id=7)))
    with pytest.raises(HTTPException) as error:
        await routes.list_project_members(7, None, 1, 50, None, None, context(), object(), "J6", None)
    assert (error.value.status_code, error.value.detail) == (422, "MATRIX_DRILLDOWN_FILTERS_REQUIRED")


@pytest.mark.asyncio
async def test_member_export_returns_all_rows_and_intersects_view_export_scopes(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    project = SimpleNamespace(id=1)
    rows = [routes.ProjectMemberResponse(id=i, root_review_id=i, project_id=1, employee_no=f"E{i}", display_name=f"员工{i}") for i in range(151)]
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=project))
    scopes = AsyncMock(side_effect=[{"E1", "E2"}, {"E2", "E3"}])
    monkeypatch.setattr(routes, "_project_data_scope", scopes)
    loader = AsyncMock(return_value=(rows, []))
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_project_member_rows", loader)
    class Db:
        async def execute(self, _statement):
            return SimpleNamespace(all=lambda: [])
    actor, db = context(), Db()
    result = await routes.export_project_members(1, "员工", "name", "desc", actor, db)
    assert len(result.items) == result.total == 151
    loader.assert_awaited_once_with(project, {"E2"}, "员工", "name", "desc", actor, db)
    assert [call.args[3] for call in scopes.await_args_list] == ["performance.frontend.data-view", "performance.frontend.export-members"]


@pytest.mark.asyncio
async def test_member_export_denies_missing_export_permission_before_reading_rows(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=SimpleNamespace(id=1)))
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(side_effect=[None, HTTPException(403, "PROJECT_DATA_FORBIDDEN")]))
    loader = AsyncMock()
    monkeypatch.setattr(routes, "_project_member_rows", loader)
    with pytest.raises(HTTPException) as error:
        await routes.export_project_members(1, None, None, None, context(), object())
    assert error.value.status_code == 403
    assert error.value.detail == "PERFORMANCE_MEMBER_EXPORT_FORBIDDEN"
    loader.assert_not_awaited()


@pytest.mark.asyncio
async def test_member_task_map_skips_non_delegatable_stage_without_key_error(monkeypatch):
    from app.performance import projects_router
    from app.performance.models import PerformanceProject, PerformanceProjectMember
    from app.performance.assessment_roles import ROLE_REVIEWEE, ROLE_LINE_MANAGER
    target = SimpleNamespace(id=1, cycle_ref="C1", administrators=[], settings={})
    member = PerformanceProjectMember(id=1, snapshot_id=7, employee_no="E1", display_name="员工", direct_supervisor_employee_no="M1", employee_type="正式员工")
    # self-review 节点（不可授权环节）+ manager-review 节点（可授权环节）
    self_node = SimpleNamespace(id=11, project_id=1, node_type="evaluation", node_id="self", config={"template": {"executor_role_code": ROLE_REVIEWEE}})
    manager_node = SimpleNamespace(id=12, project_id=1, node_type="evaluation", node_id="manager", config={"template": {"executor_role_code": ROLE_LINE_MANAGER, "include_final_result": True, "content": []}})
    self_task = SimpleNamespace(id=101, project_id=1, cycle_ref="C1", task_kind="evaluation", status="pending", submitted_at=None, node_snapshot_id=11, member_snapshot_id=7, target_employee_no="E1", handler_ref="E1")
    manager_task = SimpleNamespace(id=102, project_id=1, cycle_ref="C1", task_kind="evaluation", status="pending", submitted_at=None, node_snapshot_id=12, member_snapshot_id=7, target_employee_no="E1", handler_ref="M1", available_at=None, due_at=None)
    self_task.available_at = self_task.due_at = None
    async def get_project(*args): return target
    async def scope(*args): return None
    async def actor(*args, **kwargs): return SimpleNamespace(actor_ref="VIEWER")
    async def rules(*args): return {role: [] for role in ("leader", "activity_manager")}
    monkeypatch.setattr(projects_router, "_get_project", get_project)
    monkeypatch.setattr(projects_router, "_project_data_scope", scope)
    monkeypatch.setattr(projects_router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(projects_router, "load_subject_visibility_rules", rules)
    class Db:
        async def get(self, model, key): return target if model is PerformanceProject else None
        async def scalar(self, query): return 1 if "SELECT count(*)" in str(query) else None
        async def execute(self, query):
            sql = str(query)
            if "live_employment_status" in sql or (query.column_descriptions[0].get("entity") is projects_router.PerformanceProjectMemberSnapshot and len(query.column_descriptions) == 4):
                return SimpleNamespace(all=lambda: [])
            if "performance_authorization_snapshot_people" in sql:
                return SimpleNamespace(all=lambda: [(7, "M1", "冻结上级姓名")])
            if "performance_node_tasks.cycle_ref =" in sql:
                return SimpleNamespace(all=lambda: [])
            if "performance_project_node_snapshots" in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [self_node, manager_node]))
            if "performance_node_tasks" in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [self_task, manager_task]))
            if "performance_node_task_authorizations" in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [member]))
    result = await projects_router.list_project_members(1, keyword=None, page=1, page_size=50, sort_by=None, sort_order=None, context=context(), db=Db())
    row = result.items[0].model_dump()
    # self-review 任务（node 11 不在 stages）不触发 KeyError，task_map 仅含 manager-review 环节
    assert [option["stage_key"] for option in row["task_map"]] == ["manager-review"]
    assert row["task_map"][0]["task_id"] == 102
    assert row["task_map"][0]["role_key"] == "DIRECT_SUPERVISOR"


@pytest.mark.asyncio
async def test_reviewer_tasks_excludes_revoked(monkeypatch):
    """放弃评估后任务带 revoked_at，_reviewer_tasks 列表不得再返回。"""
    from app.performance import review_360_feedback_router as feedback

    active = SimpleNamespace(id=1, project_id=1, node_snapshot_id=10, handler_ref="REVIEWER", task_kind="evaluation", revoked_at=None)
    revoked = SimpleNamespace(id=2, project_id=1, node_snapshot_id=10, handler_ref="REVIEWER", task_kind="evaluation", revoked_at="2026-11-08T00:00:00+00:00")

    class FakeDb:
        async def execute(self, query):
            captured.append(str(query))
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [active, revoked]))

    captured = []
    result = await feedback._reviewer_tasks(FakeDb(), 1, 10, "REVIEWER")
    assert "revoked_at IS NULL" in captured[0], captured[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("status,submitted,expected", [("rejected", False, "rejected"), ("pending", False, "pending"), ("completed", False, "completed"), ("pending", True, "completed")])
async def test_360_feedback_list_preserves_rejected_and_completed_states(monkeypatch, status, submitted, expected):
    from datetime import UTC, datetime
    from app.performance import review_360_feedback_router as feedback
    from unittest.mock import AsyncMock
    monkeypatch.setattr(feedback, "reviewer_360_invitation_tip", AsyncMock(return_value=None))
    target = SimpleNamespace(id=1, settings={})
    node = SimpleNamespace(id=10, node_id="feedback", node_type="evaluation", config={"template": {"executor_role_code": "assessment.reviewer_360"}}, node_order=1)
    task = SimpleNamespace(id=3, member_snapshot_id=7, target_employee_no="E1", status=status, source_type="VOLUNTARY", submitted_at=datetime(2026, 1, 1, tzinfo=UTC) if submitted else None, due_at=datetime(2020, 1, 1, tzinfo=UTC))
    async def project(*args): return target
    async def snapshot(*args): return SimpleNamespace(id=2)
    async def actor(*args): return "REVIEWER"
    async def evaluation_node(*args, **kwargs): return node
    async def project_nodes(*args): return [node]
    async def tasks(*args): return [task]
    async def member_snapshot(*args): return 7
    async def people(*args): return []
    async def labels(*args): return {}
    for name, function in [("_get_project", project), ("_locked_snapshot", snapshot), ("_resolve_cycle_member_employee", actor), ("_evaluation_node", evaluation_node), ("_project_nodes", project_nodes), ("_reviewer_tasks", tasks), ("_latest_member_snapshot_id", member_snapshot), ("_snapshot_people", people), ("_feedback_source_labels", labels)]:
        monkeypatch.setattr(feedback, name, function)
    class Db:
        async def execute(self, _statement):
            return SimpleNamespace(all=lambda: [])

    result = await feedback.list_feedback(1, keyword=None, context=context(), db=Db())
    assert result.items[0].status == expected
    assert result.items[0].due_at == "2020-01-01T00:00:00+00:00"
    assert task.status == status


@pytest.mark.parametrize("source", ["feedback-first", "feedback-second", "invite"])
def test_voluntary_360_settings_inherit_first_reviewer_node_and_ignore_unrelated(source):
    from app.performance.navigation_service import _voluntary_360_node_ids
    from app.performance.review_360_invites_router import _invite_settings
    nodes = [
        SimpleNamespace(id=12, node_id="feedback-second", node_type="evaluation", node_order=3, config={"template": {"executor_role_code": "assessment.reviewer_360"}}),
        SimpleNamespace(id=10, node_id="invite", node_type="reviewer_360_invite", node_order=1, config={}),
        SimpleNamespace(id=11, node_id="feedback-first", node_type="evaluation", node_order=2, config={"template": {"executor_role_code": "assessment.reviewer_360"}}),
        SimpleNamespace(id=13, node_id="manager", node_type="evaluation", node_order=0, config={"template": {"executor_role_code": "assessment.line_manager"}}),
    ]
    target = project("STARTED")
    stored = target.settings["flow_settings"]["node_settings"]
    stored["manager"] = {"invite": {"allow_voluntary_evaluation": True}}
    assert _invite_settings(target, nodes=nodes) == {}
    assert _voluntary_360_node_ids(target, nodes) == set()
    stored[source] = {"invite": {"allow_voluntary_evaluation": True, "source": source}}
    assert _invite_settings(target, "feedback-second", nodes=nodes)["source"] == source
    assert _voluntary_360_node_ids(target, nodes) == {11, 12}
    stored["feedback-first"] = {"invite": {"allow_voluntary_evaluation": False}}
    assert _invite_settings(target, "feedback-second", nodes=nodes) == {"allow_voluntary_evaluation": False}
    assert _voluntary_360_node_ids(target, nodes) == set()
    assert _invite_settings(target, "feedback-first") == stored["manager"]["invite"]


@pytest.fixture
def voluntary_360_context(monkeypatch):
    from datetime import UTC, datetime, timedelta
    from app.performance import review_360_feedback_router as feedback
    from app.performance.models import PerformanceAuditEvent, PerformanceNodeTask
    now = datetime.now(UTC)
    target = project("STARTED")
    nodes = [
        SimpleNamespace(id=11, project_id=1, node_id="feedback-first", node_type="evaluation", node_order=1, config={"template": {"executor_role_code": "assessment.reviewer_360"}}),
        SimpleNamespace(id=12, project_id=1, node_id="feedback-second", node_type="evaluation", node_order=2, config={"template": {"executor_role_code": "assessment.reviewer_360"}}),
        SimpleNamespace(id=13, project_id=1, node_id="manager", node_type="evaluation", node_order=3, config={"template": {"executor_role_code": "assessment.line_manager"}}),
    ]
    target.settings["flow_settings"] = {
        "node_settings": {"feedback-first": {"invite": {"allow_voluntary_evaluation": True}}},
        "node_times": {node.node_id: {"start_at": (now - timedelta(days=1)).isoformat(), "end_at": (now + timedelta(days=1)).isoformat()} for node in nodes},
    }
    people = [SimpleNamespace(employee_no=number, display_name=number, live_employment_status=None, employment_status="在职", organization_ref="总部/研发", job_family=None, job_category=None, position_level=None, direct_supervisor_employee_no=None) for number in ["REVIEWER", "E1", "E2"]]
    class Db:
        def __init__(self):
            self.tasks = [SimpleNamespace(id=index, node_snapshot_id=node.id, member_snapshot_id=7, target_employee_no="E1", status="pending", submitted_at=None, due_at=now, handler_ref="REVIEWER") for index, node in enumerate(nodes[:2], 101)]
            self.events = []
            self.commits = 0
            self.rollbacks = 0
            self.existing = None
            self.overdue = False
            self.fail_flush = False
        async def get(self, model, key):
            return SimpleNamespace(overdue_voluntary_360_submission_enabled=self.overdue)
        async def scalar(self, query):
            params = query.compile().params
            self.last_existing_params = params
            return self.existing
        async def execute(self, query):
            class ExecuteResult:
                def all(self):
                    return []
                def scalars(self):
                    return SimpleNamespace(all=lambda: [])
            return ExecuteResult()
        def add(self, row):
            if isinstance(row, PerformanceNodeTask):
                self.pending = row
            elif isinstance(row, PerformanceAuditEvent):
                assert self.pending.id is not None
                self.events.append(row)
        async def flush(self):
            if self.fail_flush:
                from sqlalchemy.exc import IntegrityError
                raise IntegrityError("insert", {}, Exception("duplicate"))
            self.pending.id = 999
            self.tasks.append(self.pending)
        async def rollback(self):
            self.rollbacks += 1
            self.existing = 999
        async def commit(self):
            self.commits += 1
    db = Db()
    async def get_project(*args): return target
    async def snapshot(*args): return SimpleNamespace(id=2)
    async def actor(*args): return "REVIEWER"
    async def project_nodes(*args): return nodes
    async def tasks(_db, project_id, node_id, handler_ref): return [task for task in db.tasks if task.node_snapshot_id == node_id]
    async def member_snapshot(*args): return 7
    async def snapshot_people(*args): return people
    async def labels(*args): return {"E1": "自己邀请", "E2": "自愿评估"}
    async def evaluated(*args): return ["E1", "E2"]
    for name, function in [("_get_project", get_project), ("_locked_snapshot", snapshot), ("_resolve_cycle_member_employee", actor), ("_project_nodes", project_nodes), ("_reviewer_tasks", tasks), ("_latest_member_snapshot_id", member_snapshot), ("_snapshot_people", snapshot_people), ("_feedback_source_labels", labels), ("_evaluated_employee_nos", evaluated)]:
        monkeypatch.setattr(feedback, name, function)
    return SimpleNamespace(feedback=feedback, project=target, nodes=nodes, people=people, db=db, now=now)


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled,window,overdue,error", [
    (False, "open", False, (403, "VOLUNTARY_NOT_ALLOWED")),
    (True, "early", False, (409, "VOLUNTARY_WINDOW_NOT_OPEN")),
    (True, "early", True, (409, "VOLUNTARY_WINDOW_NOT_OPEN")),
    (True, "closed", False, (409, "VOLUNTARY_WINDOW_CLOSED")),
    (True, "closed", True, (409, "VOLUNTARY_WINDOW_CLOSED")),
    (True, "open", False, None),
])
async def test_voluntary_360_list_candidates_and_start_share_permission(voluntary_360_context, enabled, window, overdue, error):
    from datetime import timedelta
    from fastapi import HTTPException
    data = voluntary_360_context
    data.project.settings["flow_settings"]["node_settings"]["feedback-first"]["invite"]["allow_voluntary_evaluation"] = enabled
    timing = data.project.settings["flow_settings"]["node_times"]["feedback-second"]
    if window == "early":
        timing["start_at"] = (data.now + timedelta(days=1)).isoformat()
        timing["end_at"] = (data.now + timedelta(days=2)).isoformat()
    elif window == "closed":
        timing["start_at"] = (data.now - timedelta(days=2)).isoformat()
        timing["end_at"] = (data.now - timedelta(days=1)).isoformat()
    data.db.overdue = overdue
    listed = await data.feedback.list_feedback(1, node_id="feedback-second", keyword=None, context=context(), db=data.db)
    assert listed.allow_voluntary_evaluation is (error is None)
    assert listed.voluntary_evaluation_enabled is enabled
    if enabled and window == "closed":
        assert listed.voluntary_evaluation_disabled_reason == "360°评估已截止，无法发起自愿评估"
    assert [item.task_id for item in listed.items] == [102]
    assert listed.items[0].source_label == "自己邀请"
    calls = [
        lambda: data.feedback.list_voluntary_candidates(1, node_id="feedback-second", keyword=None, context=context(), db=data.db),
        lambda: data.feedback.start_voluntary_evaluation(1, data.feedback.VoluntaryPayload(target_employee_no="E2", node_id="feedback-second"), context=context(), db=data.db),
    ]
    for call in calls:
        if error:
            with pytest.raises(HTTPException) as denied:
                await call()
            assert (denied.value.status_code, denied.value.detail) == error
        else:
            result = await call()
    if error:
        assert data.db.commits == 0 and len(data.db.tasks) == 2
    else:
        assert result.task_id == 999
        assert data.db.pending.node_snapshot_id == 12
        assert data.db.last_existing_params["node_snapshot_id_1"] == 12
        event = data.db.events[0]
        assert event.after_state["task_id"] == 999
        assert (event.cycle_ref, event.employee_no, event.actor_ref) == ("cycle:one", "E2", "REVIEWER")
        assert {key: event.after_state[key] for key in ["project_id", "node_id", "source_type"]} == {"project_id": 1, "node_id": "feedback-second", "source_type": "VOLUNTARY"}
    reread = await data.feedback.list_feedback(1, node_id="feedback-second", keyword=None, context=context(), db=data.db)
    assert reread.items[0].task_id == 102
    if not error:
        assert reread.items[-1].source_label == "自愿评估"


@pytest.mark.asyncio
@pytest.mark.parametrize("node_id,error", [("unknown", (404, "REVIEWER_360_NODE_NOT_FOUND")), ("manager", (409, "REVIEWER_360_NODE_REQUIRED"))])
async def test_voluntary_360_explicit_node_rejects_missing_or_wrong_role(voluntary_360_context, node_id, error):
    from fastapi import HTTPException
    data = voluntary_360_context
    for call in [
        lambda: data.feedback.list_feedback(1, node_id=node_id, keyword=None, context=context(), db=data.db),
        lambda: data.feedback.list_voluntary_candidates(1, node_id=node_id, keyword=None, context=context(), db=data.db),
        lambda: data.feedback.start_voluntary_evaluation(1, data.feedback.VoluntaryPayload(target_employee_no="E2", node_id=node_id), context=context(), db=data.db),
    ]:
        with pytest.raises(HTTPException) as denied:
            await call()
        assert (denied.value.status_code, denied.value.detail) == error
    assert data.db.commits == 0


@pytest.mark.asyncio
async def test_voluntary_360_body_node_priority_legacy_first_node_and_idempotency(voluntary_360_context):
    from fastapi import HTTPException
    data = voluntary_360_context
    first = await data.feedback.list_feedback(1, keyword=None, context=context(), db=data.db)
    assert first.node_id == "feedback-first" and [item.task_id for item in first.items] == [101]
    data.db.existing = 102
    result = await data.feedback.start_voluntary_evaluation(1, data.feedback.VoluntaryPayload(target_employee_no="E1", node_id="feedback-second"), context=context(), db=data.db)
    assert result.task_id == 102 and data.db.commits == 0 and data.db.events == []
    assert data.db.last_existing_params["node_snapshot_id_1"] == 12
    with pytest.raises(HTTPException) as denied:
        await data.feedback.start_voluntary_evaluation(1, data.feedback.VoluntaryPayload(target_employee_no="E1", node_id="feedback-second"), node_id="feedback-first", context=context(), db=data.db)
    assert (denied.value.status_code, denied.value.detail) == (409, "REVIEWER_360_NODE_MISMATCH")
    result = await data.feedback.start_voluntary_evaluation(1, data.feedback.VoluntaryPayload(target_employee_no="E1"), context=context(), db=data.db)
    assert result.task_id == 102 and data.db.last_existing_params["node_snapshot_id_1"] == 11


@pytest.mark.asyncio
async def test_voluntary_360_concurrent_duplicate_returns_existing_task_without_migration(voluntary_360_context):
    data = voluntary_360_context
    data.db.fail_flush = True
    result = await data.feedback.start_voluntary_evaluation(1, data.feedback.VoluntaryPayload(target_employee_no="E2", node_id="feedback-second"), context=context(), db=data.db)
    assert result.task_id == 999
    assert data.db.rollbacks == 1 and data.db.commits == 0 and data.db.events == []


def test_rich_text_list_metadata_survives_sanitizing_without_allowing_css_or_events():
    from app.performance.self_summary_service import sanitize_rich_text, sanitize_self_summary_answers

    html = '<div class="ace-line list-div injected" data-node="true" dir="auto" onclick="bad()"><ol class="list-number1 r-list r-list-number injected" start="2" data-start="2" data-origin-start="1" style="color:red"><li start="2" data-start="2" onmouseover="bad()"><span data-string="true" data-leaf="true"><strong><em><u>第二项</u></em></strong></span><span data-enter="true">​</span></li></ol></div><div class="ace-line list-indent1"><span>保留缩进</span></div><ul class="list-bullet1 r-list r-list-bullet"><li>无序项</li></ul>'
    clean = sanitize_rich_text(html)
    assert 'class="ace-line list-div"' in clean
    assert 'class="ace-line list-indent1"' in clean
    assert 'class="list-number1 r-list r-list-number"' in clean
    assert 'start="2" data-start="2" data-origin-start="1"' in clean
    assert '<strong><em><u>第二项</u></em></strong>' in clean
    assert 'data-leaf="true"' in clean and 'data-enter="true"' in clean
    assert 'class="list-bullet1 r-list r-list-bullet"' in clean
    assert all(value not in clean for value in ["injected", "onclick", "onmouseover", "style="])
    assert sanitize_rich_text(clean) == clean
    schema = [{"fields": [{"id": "work", "type": "rich_text"}, {"id": "tag", "type": "tag_with_followup", "options": [{"id": "a"}]}]}]
    answers = sanitize_self_summary_answers(schema, {"work": html, "tag": {"tags": ["a"], "notes": {"a": html}}})
    assert answers["work"] == clean
    assert answers["tag"]["notes"]["a"] == clean


@pytest.mark.parametrize("number", ["0", "-1", "1.5", "1 onclick=bad()", "9999999", "0002", "１２", "9" * 5000])
def test_rich_text_rejects_noncanonical_list_numbers(number):
    from app.performance.self_summary_service import sanitize_rich_text

    clean = sanitize_rich_text(f'<ol start="{number}" data-start="{number}"><li data-start="{number}">内容</li></ol>')
    assert clean == "<ol><li>内容</li></ol>"


@pytest.mark.asyncio
async def test_submitted_answers_survive_draft_discard_validation_and_resubmission(monkeypatch):
    from datetime import UTC, datetime
    from fastapi import HTTPException
    from app.performance import projects_router as router
    task = SimpleNamespace(id=901, project_id=3, task_kind="work_summary", available_at=None, due_at=None, submitted_at=datetime.now(UTC), answer_version=1, answers={"work": "<p>提交A</p>"}, draft_answers=None, status="completed", completed_at=None)
    node = SimpleNamespace(node_id="summary", node_type="work_summary", config={"template": {"content": [{"content_id": "summary", "type": "work_summary", "items": [{"id": "work", "label": "总结", "settings": {"required": True}}]}]}})
    async def get_task(*_args): return task, node
    class Db:
        async def get(self, *_args): return None
        async def commit(self): pass
    monkeypatch.setattr(router, "_self_summary_task", get_task)
    db = Db()
    submitted_at = task.submitted_at
    payload = router.SelfSummaryAnswersPayload(answers={"work": "<p>草稿B</p>"}, version=1)
    await router._save_self_summary(901, payload, False, context(), db)
    assert task.answers == {"work": "<p>提交A</p>"}
    assert task.draft_answers == payload.answers
    assert task.status == "completed" and task.submitted_at == submitted_at
    _, visible = await router._task_visible_content(task, node, db)
    assert visible == task.answers
    with pytest.raises(HTTPException) as stale:
        await router._discard_task_draft(901, router.TaskDraftVersionPayload(version=1), context(), db, "work_summary", None)
    assert stale.value.detail == "VERSION_CONFLICT" and task.draft_answers == payload.answers
    await router._discard_task_draft(901, router.TaskDraftVersionPayload(version=2), context(), db, "work_summary", None)
    assert task.draft_answers is None and task.answers == visible
    await router._save_self_summary(901, router.SelfSummaryAnswersPayload(answers={"work": "<p>草稿C</p>"}, version=3), False, context(), db)
    with pytest.raises(HTTPException) as invalid:
        await router._save_self_summary(901, router.SelfSummaryAnswersPayload(answers={"work": ""}, version=4), True, context(), db)
    assert invalid.value.status_code == 400 and task.answers == visible
    assert task.draft_answers == {"work": "<p>草稿C</p>"}
    await router._save_self_summary(901, router.SelfSummaryAnswersPayload(answers={"work": "<p>提交C</p>"}, version=4), True, context(), db)
    assert task.answers == {"work": "<p>提交C</p>"} and task.draft_answers is None
    with pytest.raises(HTTPException) as late:
        await router._save_self_summary(901, router.SelfSummaryAnswersPayload(answers={"work": "过期草稿"}, version=4), False, context(), db)
    assert late.value.detail == "VERSION_CONFLICT"
    assert task.answers == {"work": "<p>提交C</p>"} and task.draft_answers is None


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["work_summary", "evaluation"])
async def test_discard_draft_enforces_handler_identity_and_target_scope(monkeypatch, kind):
    from fastapi import HTTPException
    from app.performance import projects_router as router
    task = SimpleNamespace(id=1, cycle_ref="c", handler_ref="owner", task_kind=kind, target_employee_no="E1")
    class Db:
        async def execute(self, _statement): return SimpleNamespace(first=lambda: (task, SimpleNamespace()), scalars=lambda: SimpleNamespace(all=lambda: []))
    async def trusted(*_args, **_kwargs): return SimpleNamespace(actor_ref="intruder")
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", trusted)
    with pytest.raises(HTTPException) as denied:
        await router._discard_task_draft(1, router.TaskDraftVersionPayload(version=1), context(), Db(), kind, "E1")
    assert denied.value.status_code == 404


def test_task_draft_migration_does_not_backfill_submitted_history_and_blocks_lossy_downgrade(monkeypatch):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0289_performance_task_drafts.py"
    spec = importlib.util.spec_from_file_location("task_drafts_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    operations = []
    binding = SimpleNamespace(scalar=lambda _stmt: None)
    monkeypatch.setattr(migration, "op", SimpleNamespace(add_column=lambda *args: operations.append(("add", args)), execute=lambda sql: operations.append(("sql", sql)), drop_column=lambda *args: operations.append(("drop", args)), get_bind=lambda: binding))
    migration.upgrade()
    assert migration.down_revision == "0288_pm_published_level"
    assert "submitted_at IS NULL" in operations[-1][1]
    assert "SET draft_answers = answers" in operations[-1][1]
    binding.scalar = lambda _stmt: 1
    with pytest.raises(RuntimeError, match="禁止删除"):
        migration.downgrade()
    assert not any(item[0] == "drop" for item in operations)
    binding.scalar = lambda _stmt: None
    migration.downgrade()
    assert "answers = draft_answers" in operations[-2][1]
    assert operations[-1] == ("drop", ("performance_node_tasks", "draft_answers"))


def test_cleared_task_draft_binds_to_sql_null_not_json_null():
    from sqlalchemy.dialects.postgresql import dialect
    from app.performance.models import PerformanceNodeTask
    column = PerformanceNodeTask.__table__.c.draft_answers
    assert column.nullable and column.type.none_as_null is True
    assert column.type.bind_processor(dialect())(None) is None


@pytest.mark.asyncio
async def test_cycle_reminder_enforces_member_scope_and_current_snapshot(monkeypatch):
    from app.performance import projects_router as router
    from app.performance.models import PerformanceAuditEvent
    project = SimpleNamespace(id=3, status="STARTED", cycle_ref="cycle:1", name="项目", settings={})
    node = SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", config={})
    tasks = [SimpleNamespace(id=i, project_id=3, cycle_ref="cycle:1", member_snapshot_id=snapshot, target_employee_no=employee, handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None) for i, snapshot, employee in [(1, 10, "VISIBLE"), (2, 10, "HIDDEN"), (3, 9, "VISIBLE")]]
    async def managed(*args): return [(project, {"VISIBLE"})]
    async def eligible(*args, **kwargs): return [{"task_id": i, "selectable": True} for i in [1, 2, 3]]
    async def actor(*args): return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")
    sent = []
    async def send(task, *args): sent.append(task.id); return True, None
    monkeypatch.setattr(router, "_managed_completion_projects", managed)
    monkeypatch.setattr(router, "_completion_reminder_rows", eligible)
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(router, "_send_performance_task_reminder", send)
    class Db:
        def __init__(self): self.events = []
        async def scalar(self, query): return 10
        async def execute(self, query): return SimpleNamespace(all=lambda: [(task, node, project) for task in tasks], scalars=lambda: SimpleNamespace(all=lambda: []))
        def add(self, event): self.events.append(event)
        async def commit(self): pass
    db = Db()
    result = await router.project_management_remind(router.CycleReminderTasksPayload(cycle_id=1, node_key="work-summary", task_ids=[1, 2, 3, 99]), context(), db)
    assert result["accepted_task_ids"] == [1]
    assert result["skipped_task_ids"] == [2, 3, 99]
    assert sent == [1]
    assert db.events[0].actor_ref == "ADMIN"
    assert db.events[0].after_state["delivery_status"] == "sent"


@pytest.mark.asyncio
async def test_cycle_reminder_does_not_report_delivery_failure_as_success(monkeypatch):
    from app.performance import projects_router as router
    project = SimpleNamespace(id=3, cycle_ref="cycle:1", settings={})
    node = SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", config={})
    task = SimpleNamespace(id=1, project_id=3, cycle_ref="cycle:1", member_snapshot_id=10, target_employee_no="VISIBLE", handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None)
    async def managed(*args): return [(project, None)]
    async def eligible(*args, **kwargs): return [{"task_id": 1, "selectable": True}]
    async def actor(*args): return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")
    async def send(*args): return False, "failed"
    monkeypatch.setattr(router, "_managed_completion_projects", managed)
    monkeypatch.setattr(router, "_completion_reminder_rows", eligible)
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)
    monkeypatch.setattr(router, "_send_performance_task_reminder", send)
    class Db:
        async def scalar(self, query): return 10
        async def execute(self, query): return SimpleNamespace(all=lambda: [(task, node, project)], scalars=lambda: SimpleNamespace(all=lambda: []))
        async def commit(self): pass
    result = await router.project_management_remind(router.CycleReminderTasksPayload(cycle_id=1, node_key="work-summary", task_ids=[1]), context(), Db())
    assert result["accepted_task_ids"] == []
    assert result["failed_task_ids"] == [1]
    assert result["delivery_status"] == "failed"


@pytest.mark.asyncio
async def test_cycle_reminder_skips_tasks_reminded_within_six_hours_when_flagged(monkeypatch):
    from app.performance import projects_router as router
    project = SimpleNamespace(id=3, cycle_ref="cycle:1", settings={})
    node = SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", config={})
    task = SimpleNamespace(id=1, project_id=3, cycle_ref="cycle:1", member_snapshot_id=10, target_employee_no="VISIBLE", handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None)
    async def managed(*args): return [(project, None)]
    async def eligible(*args, **kwargs): return [{"task_id": 1, "selectable": True}]
    async def actor(*args): return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")
    monkeypatch.setattr(router, "_managed_completion_projects", managed)
    monkeypatch.setattr(router, "_completion_reminder_rows", eligible)
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)
    sent = {"calls": 0}
    async def send(*args): sent["calls"] += 1; return True, None
    monkeypatch.setattr(router, "_send_performance_task_reminder", send)
    class Db:
        async def scalar(self, query): return 10
        async def execute(self, query):
            first_column = query.column_descriptions[0]["name"] if getattr(query, "column_descriptions", None) else None
            if first_column == "biz_id":
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: ["1"]))
            return SimpleNamespace(all=lambda: [(task, node, project)], scalars=lambda: SimpleNamespace(all=lambda: []))
        async def commit(self): pass
    result = await router.project_management_remind(router.CycleReminderTasksPayload(cycle_id=1, node_key="work-summary", task_ids=[1], skip_recently_reminded=True), context(), Db())
    assert result["accepted_task_ids"] == []
    assert result["skipped_task_ids"] == [1]
    assert sent["calls"] == 0
    assert result["delivery_status"] == "failed"


@pytest.mark.asyncio
async def test_cycle_reminder_sends_when_not_recently_reminded(monkeypatch):
    from app.performance import projects_router as router
    project = SimpleNamespace(id=3, cycle_ref="cycle:1", settings={})
    node = SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", config={})
    task = SimpleNamespace(id=1, project_id=3, cycle_ref="cycle:1", member_snapshot_id=10, target_employee_no="VISIBLE", handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None)
    async def managed(*args): return [(project, None)]
    async def eligible(*args, **kwargs): return [{"task_id": 1, "selectable": True}]
    async def actor(*args): return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ADMIN")
    monkeypatch.setattr(router, "_managed_completion_projects", managed)
    monkeypatch.setattr(router, "_completion_reminder_rows", eligible)
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)
    sent = {"calls": 0}
    async def send(*args): sent["calls"] += 1; return True, None
    monkeypatch.setattr(router, "_send_performance_task_reminder", send)
    class Db:
        async def scalar(self, query): return 10
        async def execute(self, query):
            first_column = query.column_descriptions[0]["name"] if getattr(query, "column_descriptions", None) else None
            if first_column == "biz_id":
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
            return SimpleNamespace(all=lambda: [(task, node, project)], scalars=lambda: SimpleNamespace(all=lambda: []))
        def add(self, record): pass
        async def commit(self): pass
    result = await router.project_management_remind(router.CycleReminderTasksPayload(cycle_id=1, node_key="work-summary", task_ids=[1], skip_recently_reminded=True), context(), Db())
    assert result["accepted_task_ids"] == [1]
    assert sent["calls"] == 1


@pytest.mark.asyncio
async def test_global_blocked_mode_records_success_without_transport(monkeypatch):
    """全局 blocked：保险丝开、投递模式 blocked 时，记录 success 但不调用飞书。"""
    from unittest.mock import AsyncMock, Mock
    from app.integrations.feishu import notification_service as service
    from app.integrations.feishu.schemas import NotificationConfig, MessageConfig, ResolveResult, ResolvedReceiver
    from app.identity_switch.service import current_switch
    monkeypatch.setattr(settings, "FEISHU_NOTIFICATION_DELIVERY_ENABLED", True)
    monkeypatch.setattr(service, "_global_delivery_mode", AsyncMock(return_value="blocked"))
    monkeypatch.setattr(service, "resolve_receivers", AsyncMock(return_value=ResolveResult(ok=True, receivers=[ResolvedReceiver(receiver_type="user", receiver_id="ou_original", display_name="原接收人", source="fixed_users")])))
    transport = Mock(side_effect=AssertionError("blocked 模式禁止创建飞书 transport"))
    monkeypatch.setattr(service, "get_feishu_client", transport)
    logs = []
    class Db:
        def add(self, log): logs.append(log); log.id = 1
        async def flush(self): pass
    token = current_switch.set(None)
    try:
        result = await service.send_notification(NotificationConfig(message=MessageConfig(title_template="任务", content_template="待办")), {}, Db(), biz_type="performance_task_reminder", biz_id="1")
    finally:
        current_switch.reset(token)
    assert result.status == "success" and result.success_count == 1
    assert result.errors == []
    assert logs[0].status == "success"
    assert logs[0].result_snapshot[0]["status"] == "success"
    assert not any("preview_only" in str(s) for s in logs[0].result_snapshot)
    transport.assert_not_called()


@pytest.mark.asyncio
async def test_global_test_receiver_mode_rewrites_receivers_and_sends(monkeypatch):
    """全局 test_receiver：接收人整体替换为测试接收人并真实发送（原名单重合也照发）。"""
    from unittest.mock import AsyncMock
    from app.integrations.feishu import notification_service as service
    from app.integrations.feishu.schemas import NotificationConfig, MessageConfig, ResolveResult, ResolvedReceiver
    from app.identity_switch.service import current_switch
    monkeypatch.setattr(settings, "FEISHU_NOTIFICATION_DELIVERY_ENABLED", True)
    monkeypatch.setattr(service, "_global_delivery_mode", AsyncMock(return_value="test_receiver"))
    test_receiver = ResolvedReceiver(receiver_type="user", receiver_id="ou_test", display_name="测试接收人", source="global_test_receiver")
    monkeypatch.setattr(service, "_global_test_receiver", AsyncMock(return_value=test_receiver))
    monkeypatch.setattr(service, "resolve_receivers", AsyncMock(return_value=ResolveResult(ok=True, receivers=[ResolvedReceiver(receiver_type="user", receiver_id="ou_original", display_name="原接收人", source="fixed_users")])))
    sent_to = []
    class Client:
        async def send_interactive_card_to_user(self, open_id, _card): sent_to.append(open_id); return {"data": {"message_id": "m1"}}
        async def send_markdown_to_user(self, open_id, title, content): sent_to.append(open_id); return {"data": {"message_id": "m1"}}
    monkeypatch.setattr(service, "get_feishu_client", lambda: Client())
    logs = []
    class Db:
        def add(self, log): logs.append(log); log.id = 1
        async def flush(self): pass
    token = current_switch.set(None)
    try:
        result = await service.send_notification(NotificationConfig(message=MessageConfig(title_template="任务", content_template="待办")), {}, Db(), biz_type="performance_task_reminder", biz_id="1")
    finally:
        current_switch.reset(token)
    assert result.status == "success" and result.success_count == 1
    assert sent_to == ["ou_test"]
    assert logs[0].receiver_snapshot == [test_receiver.model_dump()]


@pytest.mark.asyncio
async def test_global_normal_mode_sends_to_original_receivers(monkeypatch):
    """全局 normal：真实发送原接收人。"""
    from unittest.mock import AsyncMock
    from app.integrations.feishu import notification_service as service
    from app.integrations.feishu.schemas import NotificationConfig, MessageConfig, ResolveResult, ResolvedReceiver
    from app.identity_switch.service import current_switch
    monkeypatch.setattr(settings, "FEISHU_NOTIFICATION_DELIVERY_ENABLED", True)
    monkeypatch.setattr(service, "_global_delivery_mode", AsyncMock(return_value="normal"))
    monkeypatch.setattr(service, "resolve_receivers", AsyncMock(return_value=ResolveResult(ok=True, receivers=[ResolvedReceiver(receiver_type="user", receiver_id="ou_original", display_name="原接收人", source="fixed_users")])))
    sent_to = []
    class Client:
        async def send_interactive_card_to_user(self, open_id, _card): sent_to.append(open_id); return {"data": {"message_id": "m1"}}
        async def send_markdown_to_user(self, open_id, title, content): sent_to.append(open_id); return {"data": {"message_id": "m1"}}
    monkeypatch.setattr(service, "get_feishu_client", lambda: Client())
    logs = []
    class Db:
        def add(self, log): logs.append(log); log.id = 1
        async def flush(self): pass
    token = current_switch.set(None)
    try:
        result = await service.send_notification(NotificationConfig(message=MessageConfig(title_template="任务", content_template="待办")), {}, Db(), biz_type="performance_task_reminder", biz_id="1")
    finally:
        current_switch.reset(token)
    assert result.status == "success" and result.success_count == 1
    assert sent_to == ["ou_original"]


@pytest.mark.asyncio
async def test_fuse_off_still_preview_only_even_when_blocked(monkeypatch):
    """部署保险丝关闭时保持 preview_only 兜底，不受 delivery_mode=blocked 影响。"""
    from unittest.mock import AsyncMock, Mock
    from app.integrations.feishu import notification_service as service
    from app.integrations.feishu.schemas import NotificationConfig, MessageConfig, ResolveResult, ResolvedReceiver
    from app.identity_switch.service import current_switch
    monkeypatch.setattr(settings, "FEISHU_NOTIFICATION_DELIVERY_ENABLED", False)
    monkeypatch.setattr(service, "_global_delivery_mode", AsyncMock(return_value="blocked"))
    monkeypatch.setattr(service, "resolve_receivers", AsyncMock(return_value=ResolveResult(ok=True, receivers=[ResolvedReceiver(receiver_type="user", receiver_id="ou_original", display_name="原接收人", source="fixed_users")])))
    transport = Mock(side_effect=AssertionError("preview_only 模式禁止创建飞书 transport"))
    monkeypatch.setattr(service, "get_feishu_client", transport)
    logs = []
    class Db:
        def add(self, log): logs.append(log); log.id = 1
        async def flush(self): pass
    token = current_switch.set(None)
    try:
        result = await service.send_notification(NotificationConfig(message=MessageConfig(title_template="任务", content_template="待办")), {}, Db(), biz_type="performance_task_reminder", biz_id="1")
    finally:
        current_switch.reset(token)
    assert result.status == "skipped"
    assert "NOTIFICATION_PREVIEW_ONLY" in result.errors
    assert logs[0].result_snapshot[0]["status"] == "preview_only"
    transport.assert_not_called()


def test_calibration_completion_counts_handlers_not_individual_reviewees():
    from app.performance.projects_router import _completion_task_counts
    node = SimpleNamespace(project_id=3, node_type="calibration", config={"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": handler, "employee_no": employee} for handler, employee in [("M1", "E1"), ("M1", "E2"), ("M2", "E3")]]}]}})
    tasks = [SimpleNamespace(project_id=3, task_kind="calibration", phase_id="p1", handler_ref=handler, target_employee_no=employee, status=state, submitted_at=None, calibration_completed_at="2026-11-11" if state == "completed" else None) for handler, employee, state in [("M1", "E1", "completed"), ("M1", "E2", "pending"), ("M2", "E3", "completed")]]
    assert _completion_task_counts(node, tasks) == (1, 2)


@pytest.mark.asyncio
@pytest.mark.parametrize("switched", [False, True])
async def test_notification_preview_logs_without_creating_transport(monkeypatch, switched):
    from unittest.mock import AsyncMock, Mock
    from app.integrations.feishu import notification_service as service
    from app.integrations.feishu.schemas import NotificationConfig, MessageConfig, ResolveResult, ResolvedReceiver
    from app.identity_switch.service import current_switch
    monkeypatch.setattr(settings, "FEISHU_NOTIFICATION_DELIVERY_ENABLED", False)
    monkeypatch.setattr(service, "resolve_receivers", AsyncMock(return_value=ResolveResult(ok=True, receivers=[ResolvedReceiver(receiver_type="user", receiver_id="ou_test", display_name="测试接收人", source="fixed_users")])))
    transport = Mock(side_effect=AssertionError("must not create Feishu transport"))
    monkeypatch.setattr(service, "get_feishu_client", transport)
    logs = []
    class Db:
        def add(self, log): logs.append(log); log.id = 1
        async def flush(self): pass
    token = current_switch.set(SimpleNamespace() if switched else None)
    try:
        result = await service.send_notification(NotificationConfig(message=MessageConfig(title_template="任务", content_template="待办")), {}, Db(), biz_type="performance_task_reminder", biz_id="1")
    finally:
        current_switch.reset(token)
    assert result.status == "skipped" and result.success_count == 0
    assert "NOTIFICATION_PREVIEW_ONLY" in result.errors
    assert logs[0].result_snapshot[0]["status"] == "preview_only"
    assert logs[0].receiver_snapshot[0]["receiver_id"] == "ou_test"
    transport.assert_not_called()


@pytest.mark.asyncio
async def test_cycle_reminder_preview_mode_never_counts_as_accepted(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    result = SimpleNamespace(status="skipped", success_count=0, errors=["NOTIFICATION_PREVIEW_ONLY"])
    monkeypatch.setattr(router, "send_notification", AsyncMock(return_value=result))
    task = SimpleNamespace(id=1, handler_ref="M1", member_snapshot_id=10, target_employee_no="E1")
    async def scalar(_statement): return SimpleNamespace(id=8, is_active=True, feishu_user_id="ou_test")
    ok, error = await router._send_performance_task_reminder(task, SimpleNamespace(id=3, name="项目"), SimpleNamespace(name="自评"), context(), SimpleNamespace(scalar=scalar))
    assert ok is False
    assert error == "NOTIFICATION_PREVIEW_ONLY"


@pytest.mark.asyncio
@pytest.mark.parametrize("delivery,successes,expected", [("success", 1, True), ("failed", 0, False), ("skipped", 0, False), ("partial_success", 1, False)])
async def test_cycle_reminder_calls_shared_notification_service_with_bound_handler(monkeypatch, delivery, successes, expected):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    task = SimpleNamespace(id=1, handler_ref="M1", member_snapshot_id=10, target_employee_no="E1")
    project = SimpleNamespace(id=3, name="真实项目")
    node = SimpleNamespace(name="上级评估")
    user = SimpleNamespace(id=8, is_active=True, feishu_user_id="ou_fixture")
    class Db:
        async def scalar(self, statement): return user
    sending = AsyncMock(return_value=SimpleNamespace(status=delivery, success_count=successes))
    monkeypatch.setattr(router, "send_notification", sending)
    ok, error = await router._send_performance_task_reminder(task, project, node, context(), Db())
    assert ok is expected
    config, values, db = sending.call_args.args
    assert config.receivers[0].type == "fixed_users"
    assert config.receivers[0].user_ids == [8]
    assert values["task_id"] == 1
    assert values["project_name"] == "真实项目"
    assert sending.call_args.kwargs["biz_type"] == "performance_task_reminder"
    if not expected:
        assert error == delivery


@pytest.mark.asyncio
async def test_cycle_reminder_missing_handler_mapping_does_not_guess_username(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.integrations.feishu import notification_service as service
    # normal 模式下 handler 无身份映射 → 拒绝，不猜测用户名
    monkeypatch.setattr(service, "_global_delivery_mode", AsyncMock(return_value="normal"))
    calls = []
    class Db:
        async def scalar(self, statement): calls.append(statement); return None
    sending = AsyncMock()
    monkeypatch.setattr(router, "send_notification", sending)
    result = await router._send_performance_task_reminder(SimpleNamespace(id=1, handler_ref="M1", member_snapshot_id=10), SimpleNamespace(id=3), SimpleNamespace(name="上级评估"), context(), Db())
    assert result == (False, "TASK_HANDLER_IDENTITY_NOT_FOUND")
    assert len(calls) == 1
    sending.assert_not_awaited()


@pytest.mark.asyncio
async def test_cycle_reminder_preview_without_mapping_records_intended_employee(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from app.integrations.feishu import notification_service as service
    # blocked 模式下 handler 无身份映射 → 记录 preview 日志，不发送
    monkeypatch.setattr(service, "_global_delivery_mode", AsyncMock(return_value="blocked"))
    sending = AsyncMock(side_effect=AssertionError("must not send without mapping"))
    monkeypatch.setattr(router, "send_notification", sending)
    logs = []
    class Db:
        async def scalar(self, statement): return None
        def add(self, log): logs.append(log)
        async def flush(self): pass
    result = await router._send_performance_task_reminder(SimpleNamespace(id=1, handler_ref="M1", member_snapshot_id=10), SimpleNamespace(id=3, name="测试项目"), SimpleNamespace(name="上级评估"), context(), Db())
    assert result == (False, "NOTIFICATION_PREVIEW_ONLY")
    assert logs[0].receiver_snapshot == [{"employee_no": "M1", "identity_status": "unmapped"}]
    assert logs[0].status == "skipped" and logs[0].success_count == 0
    sending.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("delivery_enabled,mapped,handler_status,expected", [(False, False, "在职", True), (True, False, "在职", False), (True, True, "在职", True), (False, False, "离职", False)])
async def test_cycle_reminder_people_use_snapshot_progress_and_profile_visibility(monkeypatch, delivery_enabled, mapped, handler_status, expected):
    from app.performance import projects_router as router
    from app.integrations.feishu import notification_service as service
    from app.performance.models import PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceAuthorizationSnapshotPerson, PerformanceIdentityLink, PerformanceNodeTaskAuthorization
    from unittest.mock import AsyncMock
    # delivery_enabled=True → normal 模式启用飞书绑定过滤；False → blocked 不过滤
    monkeypatch.setattr(service, "_global_delivery_mode", AsyncMock(return_value="normal" if delivery_enabled else "blocked"))
    project = SimpleNamespace(id=3, name="测试项目", cycle_ref="cycle:1", settings={})
    member = PerformanceProjectMember(snapshot_id=10, employee_no="E1", display_name="员工", organization_ref="集团/研发", department="研发", direct_supervisor_employee_no="M1", hrbp_employee_no="H1", job_family="产品", job_category="技术", position_level="P6")
    node = SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", config={})
    task = SimpleNamespace(id=1, project_id=3, cycle_ref="cycle:1", member_snapshot_id=10, node_snapshot_id=5, target_employee_no="E1", handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None)
    async def managed(*args): return [(project, {"E1"})]
    async def actor(*args): return SimpleNamespace(actor_ref="ADMIN")
    async def rules(*args): return {"activity_manager": ["department"]}
    async def role(*args): return "activity_manager"
    async def scope(*args): return {"E1"}
    async def progress(*args): return {"E1": "2/3"}
    async def previous(*args): return {"E1": "P5"}
    async def ratings(*args, **kwargs): return [], {}, []
    for name, value in [("_managed_completion_projects", managed), ("resolve_trusted_performance_actor", actor), ("load_subject_visibility_rules", rules), ("resolve_subject_visibility_role", role), ("_communication_progress", progress), ("_previous_published_position_levels", previous), ("_project_final_ratings", ratings), ("_project_data_scope", scope)]:
        monkeypatch.setattr(router, name, value)
    values = {
        PerformanceProjectMember: [member],
        PerformanceProjectNodeSnapshot: [node],
        PerformanceNodeTask: [task],
        PerformanceAuthorizationSnapshotPerson: [SimpleNamespace(employee_no="M1", display_name="快照经理", employment_status=handler_status), SimpleNamespace(employee_no="H1", display_name="快照HRBP")],
        PerformanceIdentityLink: ["M1"] if mapped else [], PerformanceNodeTaskAuthorization: [],
    }
    class Db:
        async def scalar(self, query): return 10
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=20)
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    rows = await router._completion_reminder_rows(1, "work-summary", context(), Db())
    assert rows[0]["reminder_target"] == "快照经理"
    assert rows[0]["completion"] == "2/3"
    assert rows[0]["selectable"] is expected
    assert rows[0]["direct_supervisor"] is None
    assert rows[0]["previous_position_level"] is None
    assert rows[0]["job_category"] is None
    assert rows[0]["organization_path"] == "集团/研发"


@pytest.mark.asyncio
async def test_cycle_reminder_hides_delegation_for_self_and_360_and_calibration_nodes(monkeypatch):
    from app.performance import projects_router as router
    from app.performance.models import PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceAuthorizationSnapshotPerson, PerformanceIdentityLink, PerformanceNodeTaskAuthorization
    project = SimpleNamespace(id=3, name="测试项目", cycle_ref="cycle:1", settings={})
    node = SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", config={})
    member = PerformanceProjectMember(snapshot_id=10, employee_no="E1", display_name="员工", organization_ref="集团/研发", department="研发", direct_supervisor_employee_no="M1", hrbp_employee_no="H1", job_family="产品", job_category="技术", position_level="P6")
    task = SimpleNamespace(id=1, project_id=3, cycle_ref="cycle:1", member_snapshot_id=10, node_snapshot_id=5, target_employee_no="E1", handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None)
    async def managed(*args): return [(project, None)]
    async def actor(*args): return SimpleNamespace(actor_ref="ADMIN")
    async def rules(*args): return {"activity_manager": ["department"]}
    async def role(*args): return "activity_manager"
    async def progress(*args, **kwargs): return {}
    async def previous(*args): return {}
    async def ratings(*args, **kwargs): return [], {}, []
    async def scope(*args): return None
    async def authorize(*args): return True
    for name, value in [("_managed_completion_projects", managed), ("resolve_trusted_performance_actor", actor), ("load_subject_visibility_rules", rules), ("resolve_subject_visibility_role", role), ("_communication_progress", progress), ("_previous_published_position_levels", previous), ("_project_final_ratings", ratings), ("_project_data_scope", scope), ("_authorize_task_delegation", authorize)]:
        monkeypatch.setattr(router, name, value)
    values = {
        PerformanceProjectMember: [member],
        PerformanceProjectNodeSnapshot: [node],
        PerformanceNodeTask: [task],
        PerformanceAuthorizationSnapshotPerson: [SimpleNamespace(employee_no="M1", display_name="快照经理", employment_status="在职")],
        PerformanceIdentityLink: ["M1"], PerformanceNodeTaskAuthorization: [],
    }
    class Db:
        async def scalar(self, query): return 10
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=20)
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    node_types = {"work-summary": "work_summary", "self-review": "evaluation", "review-360": "evaluation", "calibration": "calibration", "manager-review": "evaluation", "communicate": "result_communication"}
    role_codes = {"self-review": "assessment.reviewee", "review-360": "assessment.reviewer_360", "manager-review": "assessment.line_manager", "communicate": "assessment.line_manager"}
    task_extra = {"task_kind": "calibration", "phase_id": "p1"}
    calibration = {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "M1", "employee_no": "E1", "allow_authorize": True}]}]}
    for node_key, node_type in node_types.items():
        node.config = {"template": {"executor_role_code": role_codes.get(node_key, "")}}
        if node_key == "calibration":
            node.config["calibration"] = calibration
            task.__dict__.update(task_extra)
        node.node_type = node_type
        values[PerformanceProjectNodeSnapshot] = [node]
        rows = await router._completion_reminder_rows(1, node_key, context(), Db())
        assert rows, node_key
        expected = node_key in {"work-summary", "self-review", "review-360", "calibration"}
        assert rows[0]["can_authorize"] is not expected, node_key
        if node_key in {"manager-review", "communicate"}:
            assert rows[0]["task_map"] == [{
                "task_id": 1,
                "stage_key": node_key,
                "stage_id": "summary",
                "stage_label": "上级评估" if node_key == "manager-review" else "绩效沟通并开通结果",
                "role_key": "DIRECT_SUPERVISOR",
                "role_label": "直属上级",
                "handler_ref": "M1",
                "handler_name": "快照经理",
                "can_authorize": True,
            }]
        else:
            assert not rows[0]["task_map"] or rows[0]["task_map"][0]["can_authorize"] is False


@pytest.mark.asyncio
async def test_cycle_reminder_department_filter_matches_path_prefix_and_unassigned(monkeypatch):
    from app.performance import projects_router as router
    from app.performance.models import PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceAuthorizationSnapshotPerson, PerformanceIdentityLink, PerformanceNodeTaskAuthorization
    project = SimpleNamespace(id=3, name="测试项目", cycle_ref="cycle:1", settings={})
    node = SimpleNamespace(id=5, project_id=3, node_id="summary", node_type="work_summary", config={})
    members = [
        PerformanceProjectMember(snapshot_id=10, employee_no="E1", display_name="甲", company_org="集团", department="研发部", direct_supervisor_employee_no="M1", job_family="产品", job_category="技术", position_level="P6", hrbp_employee_no="H1"),
        PerformanceProjectMember(snapshot_id=10, employee_no="E2", display_name="乙", company_org="集团", department="销售部", direct_supervisor_employee_no="M1", job_family="产品", job_category="技术", position_level="P6", hrbp_employee_no="H1"),
        PerformanceProjectMember(snapshot_id=10, employee_no="E3", display_name="丙", direct_supervisor_employee_no="M1", job_family="产品", job_category="技术", position_level="P6", hrbp_employee_no="H1"),
    ]
    tasks = [SimpleNamespace(id=i, project_id=3, cycle_ref="cycle:1", member_snapshot_id=10, node_snapshot_id=5, target_employee_no=employee, handler_ref="M1", status="pending", submitted_at=None, available_at=None, due_at=None) for i, employee in [(1, "E1"), (2, "E2"), (3, "E3")]]
    async def managed(*args): return [(project, None)]
    async def actor(*args): return SimpleNamespace(actor_ref="ADMIN")
    async def rules(*args): return {"activity_manager": ["department"]}
    async def role(*args): return "activity_manager"
    async def progress(*args, **kwargs): return {}
    async def previous(*args): return {}
    async def ratings(*args, **kwargs): return [], {}, []
    async def scope(*args): return None
    for name, value in [("_managed_completion_projects", managed), ("resolve_trusted_performance_actor", actor), ("load_subject_visibility_rules", rules), ("resolve_subject_visibility_role", role), ("_communication_progress", progress), ("_previous_published_position_levels", previous), ("_project_final_ratings", ratings), ("_project_data_scope", scope)]:
        monkeypatch.setattr(router, name, value)
    values = {
        PerformanceProjectMember: members,
        PerformanceProjectNodeSnapshot: [node],
        PerformanceNodeTask: tasks,
        PerformanceAuthorizationSnapshotPerson: [SimpleNamespace(employee_no="M1", display_name="快照经理", employment_status="在职")],
        PerformanceIdentityLink: ["M1"], PerformanceNodeTaskAuthorization: [],
    }
    class Db:
        async def scalar(self, query): return 10
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=20)
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values[query.column_descriptions[0]["entity"]]))
    rows = await router._completion_reminder_rows(1, "work-summary", context(), Db())
    assert {row["employee_no"] for row in rows} == {"E1", "E2", "E3"}
    scoped = await router._completion_reminder_rows(1, "work-summary", context(), Db(), department="集团/研发部")
    assert [row["employee_no"] for row in scoped] == ["E1"]
    assert scoped[0]["department_path"] == "集团/研发部"
    unassigned = await router._completion_reminder_rows(1, "work-summary", context(), Db(), department="未分配部门")
    assert [row["employee_no"] for row in unassigned] == ["E3"]
    assert unassigned[0]["department_path"] == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("function_key", ["performance.frontend.authorize-evaluation-tasks", "performance.frontend.authorize-calibration-tasks"])
async def test_task_authorization_view_without_operation_permission(statistics_db, function_key):
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    db = statistics_db
    target = db.projects[0]
    original_get = db.get

    async def get(model, key):
        return db.cycle if model is routes.PerformanceCycle else await original_get(model, key)
    db.get = get
    assert await routes._task_authorization_projects(1, context(), db, function_key) == [(target, None)]
    with pytest.raises(HTTPException) as denied:
        await routes._task_management_scope(context(), target, db, function_key)
    assert denied.value.detail == "PROJECT_DATA_FORBIDDEN"
    target.administrators = []
    with pytest.raises(HTTPException) as denied:
        await routes._task_authorization_projects(1, context(), db, function_key)
    assert denied.value.detail == "TASK_AUTHORIZATION_FORBIDDEN"


@pytest.mark.asyncio
async def test_task_authorization_view_unions_scopes_without_expanding_operations(monkeypatch):
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    async def scope(_context, _project, _db, key):
        return {"performance.frontend.progress": {"A"}, "performance.frontend.data-view": {"B"}, routes.TASK_EVALUATION_AUTHORIZATION_KEY: {"C"}}[key]
    monkeypatch.setattr(routes, "_task_management_scope", scope)
    assert await routes._task_authorization_view_scope(None, None, None, routes.TASK_EVALUATION_AUTHORIZATION_KEY) == {"A", "B", "C"}
    assert await routes._task_management_scope_or_empty(None, None, None, routes.TASK_EVALUATION_AUTHORIZATION_KEY) == {"C"}
    async def ambiguous(*args):
        raise HTTPException(403, "PROJECT_ADMIN_IDENTITY_AMBIGUOUS")
    monkeypatch.setattr(routes, "_task_management_scope", ambiguous)
    with pytest.raises(HTTPException, match="PROJECT_ADMIN_IDENTITY_AMBIGUOUS"):
        await routes._task_authorization_view_scope(None, None, None, routes.TASK_EVALUATION_AUTHORIZATION_KEY)


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [False, True])
async def test_calibration_authorization_view_separates_operation_capabilities(monkeypatch, allowed):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    project_row = SimpleNamespace(id=3, cycle_ref="C1", project_ref="P3", settings={})
    node = SimpleNamespace(id=4, node_id="cal", project_id=3, config={"calibration": {"phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "H", "employee_no": "E", "allow_authorize": True}]}]}})
    task = SimpleNamespace(id=7, phase_id="p1", handler_ref="H", target_employee_no="E", status="pending")
    record = SimpleNamespace(id=8, task_id=7, grantor_employee_no="H", recipient_employee_no="R", created_at=None, status="ACTIVE", authorization_type="AUTHORIZE", authorization_settings={}, read_only=False)
    monkeypatch.setattr(routes, "_task_authorization_projects", AsyncMock(return_value=[(project_row, {"E"})]))
    monkeypatch.setattr(routes, "_task_management_scope_or_empty", AsyncMock(return_value=None if allowed else set()))
    monkeypatch.setattr(routes, "_get_cycle", AsyncMock(return_value=SimpleNamespace(name="周期")))
    monkeypatch.setattr(routes, "calibration_task_scope", lambda *args: True)
    monkeypatch.setattr(routes, "calibration_phase_window", lambda *args: {})
    monkeypatch.setattr(routes, "distribution_summary", lambda *args, **kwargs: {})
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="VIEWER")))
    class Db:
        async def scalar(self, statement): return 1
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=2)
        async def execute(self, statement):
            model = statement.column_descriptions[0]["entity"]
            rows = {routes.PerformanceAuditEvent: [], routes.PerformanceAuthorizationSnapshotPerson: [], routes.PerformanceProjectNodeSnapshot: [node], routes.PerformanceNodeTask: [task], routes.PerformanceNodeTaskAuthorization: [record]}[model]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    result = await routes.project_management_calibration_authorization(1, context(), Db())
    row, child = result["items"]
    assert row["task_ids"] == [7] and row["allow_authorize"] is True
    assert row["can_authorize"] is allowed and row["can_revoke"] is False
    assert row["source"] == "BACKEND" and row["source_authorization_ids"] == {}
    assert row["authorized_by"] is None and row["authorized_at"] is None and row["authorizations"] == []
    assert child["source"] == "DELEGATION" and child["source_authorization_ids"] == {"7": 8}
    assert child["can_revoke"] is allowed and child["can_authorize"] is False
    assert child["unauthorized_count"] == 1 and child["unauthorized_task_ids"] == [7]
    assert row["unauthorized_count"] == 0 and row["unauthorized_task_ids"] == []
    assert len(child["authorizations"]) == 1


def test_calibration_f04_source_rules_preserve_boolean_scope_and_distribution():
    from app.performance import projects_router as routes
    from app.performance.calibration_service import distribution_summary
    distribution = lambda grade, mode: {"assessment_item_id": "grade", "conditions": [{"control_mode": mode, "grade_codes": [grade, "A"], "operator": "LTE", "value": 25, "unit": "PERCENT"}]}
    other, own = distribution("OTHER", "HARD"), distribution("S", "SOFT")
    condition = lambda field, values: {"field": field, "operator": "INCLUDE", "values": values}
    rules = [
        {"rule_id": "other", "scope": "PROJECT_ALL", "distribution_rules": [other]},
        {"rule_id": "own", "scope": "RULE", "scope_groups": [
            {"conditions": [condition("calibrator_relation", ["DIRECT_SUBORDINATES"]), condition("department", ["研发"])]},
            {"conditions": [condition("calibrator_relation", ["INDIRECT_SUBORDINATES"])]},
        ], "distribution_rules": [own]},
    ]
    phase = {"phase_id": "p1", "assignments": [{"handler_ref": "H", "employee_no": "E", "source_rule_ids": ["own"]}, {"handler_ref": "OTHER", "employee_no": "E", "source_rule_ids": ["other"]}], "rule_sources": [{"rule_id": rule["rule_id"], "rule": rule} for rule in rules]}
    selected = routes._calibration_source_rules(phase, [SimpleNamespace(handler_ref="H", target_employee_no="E")])
    assert selected == [rules[1]]
    assert routes._calibration_scope_label(selected) == "（直属下级 且 部门包含研发） 或 （间接下级）"
    assert routes._calibration_scope_label([{"scope": "PROJECT_ALL"}]) == "项目全员"
    flow = {"node_settings": {"cal": {"calibration": {"force_distribution_enabled": True, "distribution": {"rules": [other]}, "phases": [{"phase_id": "p1", "rules": rules}]}}}}
    node = SimpleNamespace(node_id="cal")
    summary = distribution_summary(flow, node, "p1", {"grade": "综合评估"}, source_rule_ids=["own"])
    assert summary["rules"] == [own]
    assert summary["groups"] == [{"title": "建议分布", "lines": ["综合评估：S + A 的人员  ≤  25%"]}]
    assert all("OTHER" not in line for line in summary["lines"])
    flow["node_settings"]["cal"]["calibration"]["distribution"]["rules"] = []
    assert distribution_summary(flow, node, "p1", source_rule_ids=[])["rules"] == []
    own["conditions"].append({"control_mode": "HARD", "grade_codes": ["B"], "operator": "EQ", "value": 2, "unit": "PEOPLE"})
    assert distribution_summary(flow, node, "p1", {"grade": "综合评估"}, ["own"])["groups"][1] == {"title": "强制分布", "lines": ["综合评估：B 的人员  =  2人"]}


def test_calibration_f04_rule_origins_require_started_addition_evidence():
    from datetime import UTC, datetime, timedelta
    from app.performance.projects_router import _calibration_rule_origins
    def state(status, ids):
        return {"status": status, "flow_settings": {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": "p1", "rules": [{"rule_id": key} for key in ids]}]}}}}}
    now = datetime(2026, 11, 19, tzinfo=UTC)
    def event(identity, kind, before, after):
        return SimpleNamespace(id=identity, event_type=kind, before_state=before, after_state=after, event_at=now + timedelta(minutes=identity), actor_type="PORTAL_USER", actor_ref="17")
    draft = event(1, "PERFORMANCE_PROJECT_UPDATED", state("DRAFT", []), state("DRAFT", ["a"]))
    started = event(2, "PERFORMANCE_PROJECT_STARTED", state("DRAFT", ["a"]), state("STARTED", ["a"]))
    updated = event(3, "PERFORMANCE_PROJECT_UPDATED", state("STARTED", ["a"]), state("STARTED", ["a", "b"]))
    unrelated = event(4, "PERFORMANCE_PROJECT_UPDATED", state("STARTED", ["a", "b"]), state("STARTED", ["a", "b"]))
    origins = _calibration_rule_origins([unrelated, updated, started, draft], "cal", "p1", ["a", "b", "missing"])
    assert origins == {"a": started, "b": updated}
    assert _calibration_rule_origins([draft, unrelated], "cal", "p1", ["a", "b"]) == {}
    assert _calibration_rule_origins([started, updated], "other", "p1", ["a"]) == {}
    incomplete = event(5, "PERFORMANCE_PROJECT_UPDATED", {"status": "STARTED"}, state("STARTED", ["a", "b"]))
    assert _calibration_rule_origins([incomplete], "cal", "p1", ["a", "b"]) == {}


def test_calibration_f04_effective_groups_reject_cycles_and_preserve_distinct_settings():
    from app.performance.projects_router import _calibration_delegation_groups
    def record(identity, task_id=7, parent=None, **settings):
        return SimpleNamespace(id=identity, task_id=task_id, recipient_employee_no="R", grantor_employee_no="H", authorization_type="AUTHORIZE", status="ACTIVE", read_only=False, authorization_settings={"parent_authorization_id": parent, **settings})
    records = [record(1), record(2, 8), record(3, allow_reauthorize=True), record(4, parent=5), record(5, parent=4), record(6, parent=99), record(7, 9, parent=1)]
    effective, groups = _calibration_delegation_groups(records)
    assert [item.id for item in effective] == [1, 2, 3]
    assert [[item.id for item in group] for group in groups] == [[1, 2], [3]]


def test_calibration_f04_groups_follow_real_parents_and_stable_depth_first_order():
    from app.performance.projects_router import _calibration_delegation_groups
    def record(identity, task_id, recipient, parent=None, **settings):
        return SimpleNamespace(id=identity, task_id=task_id, recipient_employee_no=recipient, grantor_employee_no="MANAGER", authorization_type="AUTHORIZE", status="ACTIVE", read_only=False, created_at=None, authorization_settings={"parent_authorization_id": parent, **settings})
    records = [
        record(1, 7, "P", notify_original=True), record(2, 8, "P", notify_original=False),
        record(3, 9, "P", scope_mode="PARTIAL"), record(4, 7, "C", 1),
        record(5, 8, "C", 2), record(6, 9, "C", 3),
        record(7, 7, "S", 1), record(8, 7, "G", 4),
    ]
    for values in (records, list(reversed(records)), records[4:] + records[:4]):
        _active, groups = _calibration_delegation_groups(values)
        assert [[item.id for item in group] for group in groups] == [[1, 2], [4, 5], [8], [7], [3], [6]]


@pytest.mark.asyncio
@pytest.mark.parametrize("visible", [False, True])
async def test_calibration_f04_projection_aggregates_children_and_masks_profiles(monkeypatch, visible):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    rule = {"rule_id": "r1", "scope": "PROJECT_ALL", "allow_authorize": True}
    phase = {"phase_id": "p1", "rule_sources": [{"rule_id": "r1", "rule": rule}], "assignments": [{"handler_ref": "H", "employee_no": key, "allow_authorize": True, "source_rule_ids": ["r1"]} for key in ("E1", "E2", "E3")]}
    project_row = SimpleNamespace(id=3, cycle_ref="C1", project_ref="P3", settings={})
    node = SimpleNamespace(id=4, node_id="cal", project_id=3, node_type="calibration", config={"calibration": {"role_code": "assessment.calibrator", "phases": [phase]}})
    tasks = [SimpleNamespace(id=index, project_id=3, task_kind="calibration", phase_id="p1", handler_ref="H", target_employee_no=key, status="pending") for index, key in enumerate(("E1", "E2", "E3"), 7)]
    now = datetime(2026, 11, 19, tzinfo=UTC)
    def record(identity, task_id, recipient, grantor="H", parent=None, allow=True, status="ACTIVE"):
        return SimpleNamespace(id=identity, task_id=task_id, grantor_employee_no=grantor, recipient_employee_no=recipient, created_at=now, status=status, authorization_type="AUTHORIZE", read_only=False, authorization_settings={"allow_reauthorize": allow, "scope_mode": "ALL", "idempotency_key": f"key{identity}", "parent_authorization_id": parent, "notification_status": str(identity)})
    records = [record(11, 7, "R"), record(12, 8, "R"), record(13, 7, "CHILD", "R", 11, False), record(14, 9, "ORPHAN", "REMOVED", 99)]
    people = [SimpleNamespace(employee_no=key, display_name=f"姓名{key}", department="一级", department_2="末级", department_3=None, department_4=None, department_5=None, company_org="公司", organization_ref="公司/一级/末级", direct_supervisor_employee_no="H", job_family="专业", job_category="研发") for key in ("E1", "E2", "E3", "H", "R", "CHILD")]
    after = {"status": "STARTED", "flow_settings": {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": "p1", "rules": [rule]}]}}}}}
    event = SimpleNamespace(id=1, event_type="PERFORMANCE_PROJECT_STARTED", actor_type="PORTAL_USER", actor_ref="17", before_state={}, after_state=after, event_at=now)
    monkeypatch.setattr(routes, "_task_authorization_projects", AsyncMock(return_value=[(project_row, {"E1", "E2", "E3"})]))
    monkeypatch.setattr(routes, "_task_management_scope_or_empty", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "_get_cycle", AsyncMock(return_value=SimpleNamespace(name="周期")))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="VIEWER")))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"hrbp": ["department", "job_sequence", "direct_supervisor"] if visible else []}))
    monkeypatch.setattr(routes, "calibration_phase_window", lambda *args: {"start_at": "2026-11-01T00:00:00Z", "end_at": "2026-12-01T00:00:00Z"})
    class Db:
        async def scalar(self, statement): return 1
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=2)
        async def execute(self, statement):
            rows = {routes.PerformanceAuditEvent: [event], routes.User: [SimpleNamespace(id=17, display_name="真实Portal用户")], routes.PerformanceAuthorizationSnapshotPerson: people, routes.PerformanceProjectNodeSnapshot: [node], routes.PerformanceNodeTask: tasks, routes.PerformanceNodeTaskAuthorization: records}[statement.column_descriptions[0]["entity"]]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
    result = await routes.project_management_calibration_authorization(1, context(), Db())
    backend, delegated, child = result["items"]
    assert backend["authorized_by"] == "真实Portal用户" and backend["authorized_at"] == now
    assert backend["scope"] == "项目全员" and backend["scope_rules"] == [rule]
    assert backend["can_revoke"] is False and backend["unauthorized_task_ids"] == [9]
    assert delegated["task_ids"] == [7, 8] and delegated["source_authorization_ids"] == {"7": 11, "8": 12}
    assert delegated["authorized_count"] == 2 and len(delegated["authorizations"]) == 2
    assert delegated["unauthorized_count"] == 1 and delegated["unauthorized_task_ids"] == [8]
    assert child["task_ids"] == [7] and child["unauthorized_count"] == 1 and child["unauthorized_task_ids"] == [7]
    assert backend["parent_id"] is None and backend["notify_original"] is None
    assert delegated["parent_id"] is None and delegated["source_rule_id"] is None
    assert child["parent_id"] == delegated["id"]
    assert delegated["notify_original"] is None
    for values, expected in [((True, True), True), ((False, False), False), ((True, False), None), ((None, False), None)]:
        for record_row, value in zip(records[:2], values):
            record_row.authorization_settings = {**record_row.authorization_settings, "source_rule_id": "r1"}
            if value is None:
                record_row.authorization_settings.pop("notify_original", None)
            else:
                record_row.authorization_settings["notify_original"] = value
        root, projected, descendant = (await routes.project_management_calibration_authorization(1, context(), Db()))["items"]
        assert projected["parent_id"] == root["id"]
        assert descendant["parent_id"] == projected["id"]
        assert projected["notify_original"] is expected and len(projected["authorizations"]) == 2
    assert backend["end_at"] == result["end_at"] == "2026-12-01T00:00:00+00:00"
    person = delegated["task_people"][0]
    assert person["department"] == ("一级" if visible else None)
    assert person["leaf_department"] == ("末级" if visible else None)
    assert person["organization_ref"] == person["department_path"] == ("公司/一级/末级" if visible else None)
    assert person["direct_supervisor_name"] == ("姓名H" if visible else None)
    assert (person["job_sequence"] is not None) is visible
    if not visible:
        assert person["direct_supervisor_employee_no"] is None
    assert backend["distribution_rule"] is None and delegated["distribution_rule"] is None
    distribution = {"assessment_item_id": "grade", "conditions": [{"control_mode": "SOFT", "grade_codes": ["A"], "operator": "EQ", "value": 30, "unit": "PERCENT"}]}
    project_row.settings = {"flow_settings": {"node_settings": {"cal": {"calibration": {"force_distribution_enabled": True, "distribution": {"rules": [distribution]}}}}}}
    enabled = (await routes.project_management_calibration_authorization(1, context(), Db()))["items"]
    assert enabled[0]["distribution_rule"] == "后台配置规则"
    assert enabled[1]["distribution_rule"] == "沿用父任务规则" and enabled[1]["distribution_info"]["groups"]
    for record_row in records[:2]:
        record_row.authorization_settings["distribution_mode"] = "NONE"
    projection = (await routes.project_management_calibration_authorization(1, context(), Db()))["items"]
    no_distribution = projection[1]
    assert projection[0]["distribution_info"]["rules"] == [distribution]
    for index, record_row in enumerate(records[:2]):
        record_row.authorization_settings = {**record_row.authorization_settings, "calibration_completed_at": f"2026-11-20T10:00:0{index}+00:00", "calibration_completed_by": "R"}
    completed_projection = (await routes.project_management_calibration_authorization(1, context(), Db()))["items"]
    assert len(completed_projection) == 3
    assert [row["status"] for row in completed_projection] == ["待校准", "已校准", "待校准"]
    assert completed_projection[0]["distribution_info"]["rules"] == [distribution]
    assert no_distribution["distribution_rule"] == "无需满足分布规则"
    assert no_distribution["distribution_info"]["rules"] == no_distribution["distribution_info"]["groups"] == no_distribution["distribution_info"]["lines"] == []
    for kind, values_key, values, label, field in [
        ("DEPARTMENT", "department_paths", ["公司/一级"], "指定部门：公司/一级", "department"),
        ("PEOPLE", "selected_employee_nos", ["E1", "E2"], "指定人员：姓名E1、姓名E2", "employee"),
        ("DIRECT_SUBORDINATES", "selected_employee_nos", [], "被授权人的全部实线下级", None),
    ]:
        for record_row in records[:2]:
            record_row.authorization_settings = {"scope_mode": "PARTIAL", "scope_kind": kind, values_key: values, "allow_reauthorize": True}
        partial = (await routes.project_management_calibration_authorization(1, context(), Db()))["items"][1]
        assert partial["scope"] == label and partial["task_ids"] == [7, 8]
        if field is None:
            assert partial["scope_rules"] == []
        else:
            assert partial["scope_rules"][0]["scope"] == "RULE"
            assert partial["scope_rules"][0]["scope_groups"] == [{"conditions": [{"field": field, "operator": "INCLUDE", "values": values}]}]
    records.extend([record(15, 9, "SECOND"), record(16, 9, "CHILD", "R", 15, False), record(17, 8, "SIBLING", "R", 12, False), record(18, 7, "GRANDCHILD", "MANAGER", 13, False)])
    records.reverse()
    tree = (await routes.project_management_calibration_authorization(1, context(), Db()))["items"]
    assert [min(item["id"] for item in row["authorizations"]) for row in tree[1:]] == [11, 13, 18, 17, 15, 16]
    assert tree[2]["parent_id"] == tree[1]["id"]
    assert tree[3]["parent_id"] == tree[2]["id"]
    assert tree[4]["parent_id"] == tree[1]["id"]
    assert tree[6]["parent_id"] == tree[5]["id"]
    assert tree[2]["calibrator"] == tree[6]["calibrator"]
    assert [item["id"] for item in tree[2]["authorizations"]] == [13]
    assert [item["id"] for item in tree[6]["authorizations"]] == [16]


@pytest.mark.asyncio
async def test_member_task_options_disable_management_buttons_even_for_original_handler(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    node = SimpleNamespace(node_id="manager", node_type="evaluation", config={"template": {"executor_role_code": "assessment.line_manager", "executor_types": ["DIRECT_MANAGER"]}})
    member = SimpleNamespace(employee_no="E", direct_supervisor_employee_no="H", hrbp_employee_no=None)
    task = SimpleNamespace(id=7, node_snapshot_id=4, handler_ref="H", target_employee_no="E")
    authorize = AsyncMock(return_value=True)
    monkeypatch.setattr(routes, "_authorize_task_delegation", authorize)
    options = await routes._member_task_options(member, [task], {4: {"node": node, "key": "manager", "label": "上级评估"}}, {}, set(), project("STARTED"), context(), "H", object(), management_only=True)
    assert len(options) == 1 and options[0].can_authorize is False
    authorize.assert_not_awaited()


@pytest.mark.asyncio
async def test_authorization_records_reject_user_without_management_permission(monkeypatch):
    from app.performance import projects_router as router
    from fastapi import HTTPException

    async def denied(*args):
        raise HTTPException(status_code=404, detail="CYCLE_NOT_FOUND")

    monkeypatch.setattr(router, "_task_authorization_projects", denied)
    with pytest.raises(HTTPException) as failure:
        await router.project_management_authorization_records(1, context(), None)
    assert failure.value.status_code == 404


@pytest.mark.asyncio
async def test_authorization_records_apply_project_employee_scope_and_revoke_events(monkeypatch):
    from app.performance import projects_router as router
    from datetime import UTC, datetime
    project = SimpleNamespace(id=3, cycle_ref="cycle:1")
    async def managed(*args): return [(project, {"E1"})]
    monkeypatch.setattr(router, "_task_authorization_projects", managed)
    async def scope(*args): return {"E1"}
    monkeypatch.setattr(router, "_task_management_scope", scope)
    events = [
        SimpleNamespace(id=3, subject_ref="7", employee_no="E1", event_type="PERFORMANCE_TASK_AUTHORIZATION_REVOKED", after_state={"project_id": 3, "authorization_id": 1}),
        SimpleNamespace(id=2, subject_ref="7", employee_no="HIDDEN", event_type="PERFORMANCE_TASK_AUTHORIZED", after_state={"project_id": 3}),
        SimpleNamespace(id=1, subject_ref="7", employee_no="E1", actor_ref="A1", event_type="PERFORMANCE_TASK_AUTHORIZED", after_state={"project_id": 3, "recipient_ref": "M1", "stage_names": ["上级评估"]}, event_at=datetime(2026, 11, 1, tzinfo=UTC)),
    ]
    class Db:
        async def scalar(self, query): return SimpleNamespace(node_type="evaluation")
        async def get(self, model, key): return None
        async def execute(self, query):
            if "performance_audit_events" in str(query):
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: events))
            return SimpleNamespace(all=lambda: [(7, "员工一")])
    result = await router.project_management_authorization_records(1, context("performance.projects.manage"), Db())
    assert len(result["authorization_records"]) == 1
    assert result["authorization_records"][0]["reviewees"] == ["员工一"]
    assert result["authorization_records"][0]["status"] == "已撤销"
    assert result["authorization_records"][0]["can_revoke"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("event_type,label,collection", [
    ("PERFORMANCE_TASK_AUTHORIZED", "已授权", "authorization_records"),
    ("PERFORMANCE_TASK_TRANSFERRED", "已转交", "transfer_records"),
])
async def test_authorization_records_batch_filters_after_visibility_and_keeps_history(monkeypatch, event_type, label, collection):
    from app.performance import projects_router as router
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock

    batch_id = "ba429bba-177b-5db9-a2c3-e3bf955e34df"
    visible = {"E1", "E2"}
    management = {"E1", "E2"}
    project = SimpleNamespace(id=3, cycle_ref="C1")
    monkeypatch.setattr(router, "_task_authorization_projects", AsyncMock(return_value=[(project, visible)]))
    monkeypatch.setattr(router, "_task_authorization_view_scope", AsyncMock(return_value=visible))
    monkeypatch.setattr(router, "_task_management_scope", AsyncMock(return_value=management))
    events, records = [], {}
    for index, employee, stage in [(1, "E1", "上级评估"), (2, "E2", "上级评估"), (3, "E2", "复评"), (4, "E1", "上级评估")]:
        submitted = datetime(2026, 12, 1, tzinfo=UTC) + timedelta(seconds=index)
        events.append(SimpleNamespace(id=index, subject_ref=str(index), employee_no=employee, actor_ref="M1", event_type=event_type, event_at=submitted,
                                      after_state={"project_id": 3, "authorization_id": index, "stage_names": [stage], "recipient_employee_no": "R1", "recipient_name": "接收人"}))
        records[index] = SimpleNamespace(id=index, task_id=index, status="ACTIVE", authorization_settings={"batch_id": batch_id} if index != 4 else {})

    class Db:
        async def execute(self, statement):
            if "performance_audit_events" in str(statement):
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: events[::-1]))
            if "performance_node_task_authorizations" in str(statement):
                return SimpleNamespace(all=lambda: [(batch_id, record.id) for record in records.values() if record.status == "ACTIVE" and record.id != 4])
            return SimpleNamespace(all=lambda: [(1, "员工一"), (2, "员工二"), (3, "员工二"), (4, "员工一")])

        async def scalar(self, statement):
            if statement.column_descriptions[0]["entity"] is router.PerformanceNodeTask:
                task_id, = statement.compile().params.values()
                return events[task_id - 1].employee_no
            return SimpleNamespace(node_type="evaluation")

        async def get(self, _model, key): return records[key]

    async def rows(**filters):
        return (await router.project_management_authorization_records(1, context("performance.projects.manage"), Db(), **filters))[collection]

    legacy, grouped = await rows()
    assert legacy["id"] == "4" and "batch_id" not in legacy
    assert grouped == {"id": batch_id, "batch_id": batch_id, "status": label, "initiator": "M1", "authorized_person": "接收人",
                       "stages": ["上级评估", "复评"], "reviewees": ["员工一", "员工二"], "submitted_at": events[0].event_at, "can_revoke": True}
    assert await rows(reviewee_user_ids=["E2"]) == [grouped]
    management.remove("E2")
    assert (await rows())[-1]["can_revoke"] is False
    visible.remove("E2")
    restricted = (await rows())[-1]
    assert restricted["reviewees"] == ["员工一"] and restricted["stages"] == ["上级评估"] and restricted["can_revoke"] is False
    assert await rows(reviewee_user_ids=["E2"]) == []
    for index in (1, 2, 3):
        records[index].status = "REVOKED"
    visible.add("E2")
    revoked, = await rows(authorization_status="revoked")
    assert revoked == {**grouped, "status": "已撤销", "can_revoke": False}


@pytest.mark.asyncio
async def test_authorization_records_filter_by_people_and_status(monkeypatch):
    from app.performance import projects_router as router
    from datetime import UTC, datetime
    project = SimpleNamespace(id=3, cycle_ref="cycle:1")
    async def managed(*args): return [(project, {"E1"})]
    monkeypatch.setattr(router, "_task_authorization_projects", managed)
    async def scope(*args): return {"E1"}
    monkeypatch.setattr(router, "_task_management_scope", scope)
    events = [
        SimpleNamespace(id=1, subject_ref="7", employee_no="E1", actor_ref="A1", event_type="PERFORMANCE_TASK_AUTHORIZED", after_state={"project_id": 3, "recipient_ref": "M1", "recipient_employee_no": "M1", "stage_names": ["上级评估"]}, event_at=datetime(2026, 11, 1, tzinfo=UTC)),
    ]
    class Db:
        async def scalar(self, query): return SimpleNamespace(node_type="evaluation")
        async def get(self, model, key): return None
        async def execute(self, query):
            if "performance_audit_events" in str(query):
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: events))
            return SimpleNamespace(all=lambda: [(7, "员工一")])
    matched = await router.project_management_authorization_records(
        1, context("performance.projects.manage"), Db(),
        from_ids=["A1"], to_ids=["M1"], reviewee_user_ids=["E1"], authorization_status="authorized",
    )
    assert len(matched["authorization_records"]) == 1
    assert "initiator_employee_no" not in matched["authorization_records"][0]
    assert "authorized_person_employee_no" not in matched["authorization_records"][0]
    assert "reviewee_employee_nos" not in matched["authorization_records"][0]
    assert (await router.project_management_authorization_records(1, context("performance.projects.manage"), Db(), from_ids=["A2"]))["authorization_records"] == []
    assert (await router.project_management_authorization_records(1, context("performance.projects.manage"), Db(), to_ids=["M2"]))["authorization_records"] == []
    assert (await router.project_management_authorization_records(1, context("performance.projects.manage"), Db(), reviewee_user_ids=["E2"]))["authorization_records"] == []
    assert (await router.project_management_authorization_records(1, context("performance.projects.manage"), Db(), authorization_status="revoked"))["authorization_records"] == []


def test_task_authorization_migration_and_effective_handler_sql_round_trip():
    import importlib.util
    from pathlib import Path
    from sqlalchemy import create_engine, text, select
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from app.performance.models import PerformanceNodeTask
    from app.performance.task_authorization_service import task_handler_condition
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0290_performance_task_authorizations.py"
    spec = importlib.util.spec_from_file_location("task_authorization_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE performance_projects (id BIGINT PRIMARY KEY)"))
        connection.execute(text("CREATE TABLE performance_node_tasks (id BIGINT PRIMARY KEY, project_id BIGINT, cycle_ref TEXT, handler_ref TEXT, revoked_at TIMESTAMP)"))
        connection.execute(text("INSERT INTO performance_node_tasks VALUES (1, 3, 'C1', 'ORIGINAL', NULL)"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert migration.down_revision == "0289_pm_task_drafts"
            def visible(actor):
                return connection.execute(select(PerformanceNodeTask.id).where(task_handler_condition(actor))).scalars().all()
            assert visible("ORIGINAL") == [1]
            assert visible("DELEGATE") == []
            connection.execute(text("INSERT INTO performance_node_task_authorizations (id, task_id, project_id, cycle_ref, authorization_type, grantor_employee_no, recipient_employee_no, reason, status) VALUES (1, 1, 3, 'C1', 'AUTHORIZE', 'ORIGINAL', 'DELEGATE', '测试授权', 'ACTIVE')"))
            assert visible("ORIGINAL") == [1]
            assert visible("DELEGATE") == [1]
            connection.execute(text("UPDATE performance_node_task_authorizations SET status='REPLACED' WHERE id=1"))
            connection.execute(text("INSERT INTO performance_node_task_authorizations (id, task_id, project_id, cycle_ref, authorization_type, grantor_employee_no, recipient_employee_no, reason, status) VALUES (2, 1, 3, 'C1', 'TRANSFER', 'ORIGINAL', 'RECIPIENT', '测试转交', 'ACTIVE')"))
            assert visible("ORIGINAL") == []
            assert visible("DELEGATE") == []
            assert visible("RECIPIENT") == [1]
            connection.execute(text("UPDATE performance_node_task_authorizations SET status='REVOKED' WHERE id=2"))
            assert visible("ORIGINAL") == [1]
            assert visible("RECIPIENT") == []
            assert connection.scalar(text("SELECT handler_ref FROM performance_node_tasks WHERE id=1")) == "ORIGINAL"
            with pytest.raises(RuntimeError, match="禁止删除"):
                migration.downgrade()
            connection.execute(text("DELETE FROM performance_node_task_authorizations"))
            migration.downgrade()
            migration.upgrade()
    engine.dispose()


@pytest.mark.asyncio
async def test_task_authorization_persists_without_rewriting_handler_or_answers(monkeypatch):
    from app.performance import projects_router as router
    from app.performance.models import PerformanceNodeTaskAuthorization
    task = SimpleNamespace(id=7, project_id=3, member_snapshot_id=10, cycle_ref="C1", handler_ref="ORIGINAL", target_employee_no="E1", task_kind="evaluation", status="pending", submitted_at=None, available_at=None, due_at=None, answers={"field": "submitted-history"}, draft_answers={"field": "draft-history"}, answer_version=4)
    node = SimpleNamespace(id=5, project_id=3, node_type="evaluation", node_id="leader", name="上级评估", config={})
    project = SimpleNamespace(id=3, cycle_ref="C1", status="STARTED", settings={})
    recipient = SimpleNamespace(employee_no="RECIPIENT", display_name="被授权人", employment_status="在职")
    async def actor(*args, **kwargs): return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ORIGINAL")
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)
    from unittest.mock import AsyncMock
    monkeypatch.setattr(router, "_task_management_scope", AsyncMock(return_value=None))
    records = []
    class Db:
        async def execute(self, statement):
            if statement.column_descriptions[0]["entity"] is PerformanceNodeTaskAuthorization:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: records))
            return SimpleNamespace(first=lambda: (task, node, project))
        async def refresh(self, *args, **kwargs): pass
        async def get(self, model, key): return SimpleNamespace(source_snapshot_id=20)
        async def scalar(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            if entity is not None and entity.__name__ == "PerformanceProject":
                return project
            return recipient if entity is not None and entity.__name__ == "PerformanceAuthorizationSnapshotPerson" else 10
        def add(self, item):
            if isinstance(item, PerformanceNodeTaskAuthorization): records.append(item)
        async def flush(self):
            for index, record in enumerate(records, 1): record.id = index
        async def commit(self): pass
    await router.create_task_delegation(3, 7, router.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", reason="授权代办"), context(), Db())
    assert records[0].authorization_type == "AUTHORIZE"
    assert task.handler_ref == "ORIGINAL"
    assert task.answers == {"field": "submitted-history"}
    assert task.draft_answers == {"field": "draft-history"}
    assert task.answer_version == 4
    assert await router._task_handlers(Db(), task) == {"ORIGINAL", "RECIPIENT"}


@pytest.mark.asyncio
async def test_task_delegation_grantor_and_reauthorize_boundaries(monkeypatch):
    from app.performance import projects_router as router
    from fastapi import HTTPException
    task = SimpleNamespace(id=1, handler_ref="ORIGINAL", target_employee_no="E1")
    node = SimpleNamespace(node_type="evaluation")
    project = SimpleNamespace(settings={})
    active = [SimpleNamespace(recipient_employee_no="DELEGATE", authorization_type="AUTHORIZE", authorization_settings={"allow_reauthorize": False})]
    async def delegations(*args): return active
    async def scope(*args): raise HTTPException(status_code=403, detail="PROJECT_DATA_FORBIDDEN")
    monkeypatch.setattr(router, "_task_delegations", delegations)
    monkeypatch.setattr(router, "_project_data_scope", scope)
    assert await router._authorize_task_delegation(task, node, project, context(), "ORIGINAL", None)
    assert not await router._authorize_task_delegation(task, node, project, context(), "DELEGATE", None)


@pytest.mark.asyncio
async def test_task_delegation_parent_revoke_replaces_descendants(monkeypatch):
    from app.performance import projects_router as router
    task = SimpleNamespace(id=7, project_id=3, task_kind="evaluation", cycle_ref="C1", target_employee_no="E1", answer_version=9, answers={"grade": "A"}, draft_answers={"grade": "B"})
    parent = SimpleNamespace(id=11, status="ACTIVE", grantor_employee_no="ORIGINAL", recipient_employee_no="RECIPIENT", authorization_settings={}, revoked_by_employee_no=None, revoked_at=None)
    child = SimpleNamespace(id=12, status="ACTIVE", grantor_employee_no="RECIPIENT", recipient_employee_no="CHILD", authorization_settings={"parent_authorization_id": 11})
    grandchild = SimpleNamespace(id=13, status="ACTIVE", authorization_settings={"parent_authorization_id": 12})
    sibling = SimpleNamespace(id=14, status="ACTIVE", authorization_settings={})
    sibling_child = SimpleNamespace(id=15, status="ACTIVE", authorization_settings={"parent_authorization_id": 14})
    project = SimpleNamespace(id=3, cycle_ref="C1")
    async def actor(*args, **kwargs): return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ORIGINAL")
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)
    class Db:
        async def execute(self, statement):
            return SimpleNamespace(first=lambda: (task, SimpleNamespace(), project, parent), scalars=lambda: SimpleNamespace(all=lambda: [grandchild, sibling_child, parent, sibling, child]))
        async def refresh(self, *args, **kwargs): pass
        async def scalar(self, statement): return project
        def add(self, item): pass
        async def commit(self): pass
    await router.revoke_task_delegation(3, 7, 11, context(), Db())
    assert parent.status == "REVOKED"
    assert child.status == grandchild.status == "REPLACED"
    assert sibling.status == sibling_child.status == "ACTIVE"
    assert task.answers == {"grade": "A"} and task.draft_answers == {"grade": "B"}


@pytest.mark.asyncio
async def test_revoke_task_authorization_preserves_submitted_and_draft_answers(monkeypatch):
    from app.performance import projects_router as router
    task = SimpleNamespace(id=7, project_id=3, task_kind="evaluation", cycle_ref="C1", target_employee_no="E1", answer_version=9, answers={"grade": "A"}, draft_answers={"grade": "B"})
    record = SimpleNamespace(id=11, status="ACTIVE", grantor_employee_no="ORIGINAL", recipient_employee_no="RECIPIENT", authorization_settings={})
    project = SimpleNamespace(id=3, cycle_ref="C1")
    async def actor(*args, **kwargs): return SimpleNamespace(actor_type="EMPLOYEE", actor_ref="ORIGINAL")
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", actor)
    class Db:
        async def execute(self, statement): return SimpleNamespace(first=lambda: (task, SimpleNamespace(), project, record), scalars=lambda: SimpleNamespace(all=lambda: []))
        async def refresh(self, *args, **kwargs): pass
        async def scalar(self, statement): return project
        def add(self, item): pass
        async def commit(self): pass
    result = await router.revoke_task_delegation(3, 7, 11, context(), Db())
    assert result == {"id": 11, "status": "REVOKED", "answer_version": 9}
    assert task.answers == {"grade": "A"}
    assert task.draft_answers == {"grade": "B"}
    assert record.revoked_by_employee_no == "ORIGINAL"


@pytest.mark.asyncio
@pytest.mark.parametrize("notify,node_type,mapped,delivery,expected", [
    (True, "calibration", True, "success", "success"),
    (True, "calibration", True, "failed", "failed"),
    (True, "calibration", True, "preview_only", "preview_only"),
    (True, "calibration", True, "skipped", "skipped"),
    (True, "calibration", False, "success", "recipient_unmapped"),
    (False, "calibration", True, "success", None),
    (None, "calibration", True, "success", None),
    (True, "evaluation", True, "success", None),
    (True, "calibration", True, "forbidden", None),
])
async def test_calibration_revoke_notice_follows_original_setting_and_shared_delivery(monkeypatch, notify, node_type, mapped, delivery, expected):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as router
    from fastapi import HTTPException
    task = SimpleNamespace(id=7, project_id=3, task_kind=node_type, phase_id="p1", cycle_ref="C1", target_employee_no="E1", handler_ref="ORIGINAL", answer_version=9, answers={"grade": "A"}, draft_answers={"grade": "B"})
    record = SimpleNamespace(id=11, status="ACTIVE", grantor_employee_no="OPERATOR", recipient_employee_no="RECIPIENT", authorization_settings={"notify_original": notify, "notification_status": "success", "source_rule_id": "rule-a"})
    child = SimpleNamespace(id=12, status="ACTIVE", authorization_settings={"parent_authorization_id": 11, "notify_original": True})
    project = SimpleNamespace(id=3, cycle_ref="C1", name="测试项目")
    node = SimpleNamespace(project_id=3, node_type=node_type, name="校准", config={"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "ORIGINAL", "employee_no": "E1"}]}]}})
    monkeypatch.setattr(router, "_task_management_scope", AsyncMock(return_value=set()))
    monkeypatch.setattr(router, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_type="EMPLOYEE", actor_ref="OUTSIDE" if delivery == "forbidden" else "OPERATOR")))
    sending = AsyncMock(return_value=SimpleNamespace(status="skipped" if delivery == "preview_only" else delivery, errors=["NOTIFICATION_PREVIEW_ONLY"] if delivery == "preview_only" else []))
    monkeypatch.setattr(router, "send_notification", sending)
    class Db:
        def __init__(self): self.commits = 0; self.identity_queries = []
        async def execute(self, statement): return SimpleNamespace(first=lambda: (task, node, project, record), scalars=lambda: SimpleNamespace(all=lambda: [record, child]))
        async def refresh(self, *args, **kwargs): pass
        async def scalar(self, statement):
            if statement.column_descriptions[0]["entity"] is router.User:
                self.identity_queries.append(str(statement.compile(compile_kwargs={"literal_binds": True})))
                return SimpleNamespace(id=42, feishu_user_id="open-original") if mapped else None
            return project
        def add(self, item): pass
        async def commit(self): self.commits += 1
    db = Db()
    if delivery == "forbidden":
        with pytest.raises(HTTPException) as error:
            await router.revoke_task_delegation(3, 7, 11, context(), db)
        assert error.value.detail == "TASK_AUTHORIZATION_REVOKE_FORBIDDEN"
        assert record.status == child.status == "ACTIVE" and db.commits == 0
        sending.assert_not_awaited()
        return
    result = await router.revoke_task_delegation(3, 7, 11, context(), db)
    assert result == {"id": 11, "status": "REVOKED", "answer_version": 9}
    assert child.status == "REPLACED" and "revoke_notification_status" not in child.authorization_settings
    assert record.authorization_settings.get("revoke_notification_status") == expected
    assert record.authorization_settings["notification_status"] == "success" and record.authorization_settings["source_rule_id"] == "rule-a"
    assert task.answers == {"grade": "A"} and task.draft_answers == {"grade": "B"} and db.commits == 1
    if notify is True and node_type == "calibration":
        assert len(db.identity_queries) == 1 and "'ORIGINAL'" in db.identity_queries[0]
    else:
        assert not db.identity_queries
    if expected not in {None, "recipient_unmapped"}:
        sending.assert_awaited_once()
        config = sending.await_args.args[0]
        assert config.receivers[0].user_ids == [42]
        assert config.message.title_template == "绩效校准任务授权撤销通知"
        assert "子任务已回收" in config.message.content_template
        assert sending.await_args.kwargs == {"biz_type": "performance_task_authorization_revoke", "biz_id": "11"}
    else:
        sending.assert_not_awaited()
    with pytest.raises(HTTPException) as error:
        await router.revoke_task_delegation(3, 7, 11, context(), db)
    assert error.value.detail == "TASK_AUTHORIZATION_NOT_ACTIVE"
    assert sending.await_count == (1 if expected not in {None, "recipient_unmapped"} else 0)


@pytest.mark.asyncio
async def test_authorization_postgres_migration_and_reopen():
    import os
    if os.getenv("RUN_PERFORMANCE_DB_TEST") != "1":
        pytest.skip("需显式启用本地隔离数据库验收")
    import importlib.util
    from pathlib import Path
    from uuid import uuid4
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    assert settings.DB_HOST in {"127.0.0.1", "localhost"} and settings.APP_ENV != "prod"
    schema = "pm_auth_" + uuid4().hex
    engine = create_async_engine(settings.db_url_async)
    path = Path(__file__).resolve().parents[1] / "alembic/versions/0290_performance_task_authorizations.py"
    spec = importlib.util.spec_from_file_location("authorization_pg_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            await connection.execute(text("CREATE TABLE performance_projects (id BIGINT PRIMARY KEY)"))
            await connection.execute(text("CREATE TABLE performance_node_tasks (id BIGINT PRIMARY KEY)"))
            def upgrade(sync):
                with Operations.context(MigrationContext.configure(sync)):
                    migration.upgrade()
            await connection.run_sync(upgrade)
            await connection.execute(text("INSERT INTO performance_projects VALUES (1)"))
            await connection.execute(text("INSERT INTO performance_node_tasks VALUES (1)"))
            await connection.execute(text("INSERT INTO performance_node_task_authorizations (task_id,project_id,cycle_ref,authorization_type,grantor_employee_no,recipient_employee_no,reason,authorization_settings) VALUES (1,1,'C1','AUTHORIZE','A','B','test',CAST(:settings AS JSONB))"), {"settings": '{"allow_reauthorize":true}'})
        async with engine.begin() as connection:
            await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            assert (await connection.execute(text("SELECT recipient_employee_no, authorization_settings->>'allow_reauthorize' FROM performance_node_task_authorizations"))).one() == ("B", "true")
            await connection.execute(text("UPDATE performance_node_task_authorizations SET status='REVOKED'"))
        async with engine.begin() as connection:
            await connection.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            assert await connection.scalar(text("SELECT status FROM performance_node_task_authorizations")) == "REVOKED"
            def downgrade(sync):
                with Operations.context(MigrationContext.configure(sync)):
                    migration.downgrade()
            with pytest.raises(RuntimeError, match="禁止删除"):
                await connection.run_sync(downgrade)
            await connection.execute(text("DELETE FROM performance_node_task_authorizations"))
            await connection.run_sync(downgrade)
            await connection.run_sync(upgrade)
    finally:
        async with engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


def _reporting_filter_people():
    from app.performance.snapshot_service import RosterAuthorizationInput, build_snapshot_people

    return [SimpleNamespace(**vars(person)) for person in build_snapshot_people([
        RosterAuthorizationInput(employee_no=employee_no, display_name=employee_no, direct_supervisor_source_value=manager,
                                 company_org="集团", department=department, employment_status="在职")
        for employee_no, manager, department in [
            ("E1", "M1", "研发"), ("E2", "E1", "研发"), ("E3", "M2", "销售"),
            ("M1", "M2", "管理"), ("M2", "M3", "管理"), ("M3", "M4", "管理"),
            ("M4", None, "管理"), ("EMPTY", None, "研发"),
        ]
    ])]


@pytest.mark.parametrize("field,operator,expected", [
    ("directLeader", "include", {"M1", "E3"}),
    ("directLeader", "exclude", {"E1", "E2", "M2", "M3", "M4", "EMPTY"}),
    ("superior", "include", {"E1", "E2", "E3", "M1"}),
    ("superior", "exclude", {"M2", "M3", "M4", "EMPTY"}),
])
def test_reporting_filter_direct_indirect_and_exclusion(field, operator, expected):
    condition = {"field": field, "operator": operator, "values": [" M2 ", "M2", "UNKNOWN"]}
    rules = PerformanceProjectService._validate_rules({"groups": [{"conditions": [condition]}]})
    assert rules["groups"][0]["conditions"][0]["values"] == ["M2", "UNKNOWN"]
    target = project()
    _, _, _, target.settings = PerformanceProjectService._validate_payload({"name": target.name, "evaluator_rules": rules})
    assert PerformanceProjectService.serialize(target)["evaluator_rules"] == rules
    selected = PerformanceProjectService._select_people(_reporting_filter_people(), target.settings)
    assert {person.employee_no for person in selected} == expected


@pytest.mark.parametrize("field", ["directLeader", "superior"])
@pytest.mark.parametrize("operator", ["before", "not_before", "after", "not_after"])
def test_reporting_filter_rejects_date_operators(field, operator):
    with pytest.raises(ProjectValidationError, match="筛选条件不合法"):
        PerformanceProjectService._validate_rules({"groups": [{"conditions": [{
            "field": field, "operator": operator, "values": ["M1"],
        }]}]})


@pytest.mark.parametrize("field", ["directLeader", "superior"])
@pytest.mark.parametrize("values", [[], [" "], [1], "M1", None])
def test_reporting_filter_rejects_empty_or_non_string_values(field, values):
    with pytest.raises(ProjectValidationError):
        PerformanceProjectService._validate_rules({"groups": [{"conditions": [{
            "field": field, "operator": "include", "values": values,
        }]}]})


def test_reporting_filter_preserves_and_or_scope_and_group_preview():
    rules = {"groups": [
        {"conditions": [{"field": "superior", "operator": "include", "values": ["M4"]},
                        {"field": "directLeader", "operator": "include", "values": ["M1"]}]},
        {"conditions": [{"field": "superior", "operator": "include", "values": ["M4"]},
                        {"field": "department", "operator": "include", "values": ["销售"]}]},
    ]}
    scope = {"groups": [{"conditions": [{"field": "department", "operator": "include", "values": ["集团/研发", "集团/销售"]}]}]}
    settings = {"evaluator_rules": PerformanceProjectService._validate_rules(rules), "scope_rules": scope}
    people = _reporting_filter_people()
    assert {person.employee_no for person in PerformanceProjectService._select_people(people, settings)} == {"E1", "E3"}
    assert [person.employee_no for person in PerformanceProjectService._matching_people(people, settings, group_index=0)] == ["E1"]
    assert [person.employee_no for person in PerformanceProjectService._matching_people(people, settings, group_index=1)] == ["E3"]


def test_reporting_filter_cycle_self_missing_parent_and_dict_protection():
    people = [
        {"employee_no": "E", "direct_supervisor_employee_no": "M1"},
        {"employee_no": "M1", "direct_supervisor_employee_no": "M2"},
        {"employee_no": "M2", "direct_supervisor_employee_no": "E"},
        {"employee_no": "SELF", "direct_supervisor_employee_no": "SELF"},
        {"employee_no": "BROKEN", "direct_supervisor_employee_no": "MISSING"},
    ]
    by_employee = {person["employee_no"]: person for person in people}
    assert PerformanceProjectService._person_values(people[0], by_employee)["superior"] == {"M1", "M2"}
    assert PerformanceProjectService._person_values(people[1], by_employee)["superior"] == {"M2", "E"}
    assert PerformanceProjectService._person_values(people[3], by_employee)["superior"] == set()
    assert PerformanceProjectService._person_values(people[3], by_employee)["directLeader"] == "SELF"
    assert PerformanceProjectService._person_values(people[4], by_employee)["superior"] == {"MISSING"}
    rules = {"groups": [{"conditions": [{"field": "superior", "operator": "include", "values": ["SELF"]}]}]}
    assert PerformanceProjectService._select_people(people, {"evaluator_rules": rules}) == []
    rules["groups"][0]["conditions"][0]["operator"] = "exclude"
    assert PerformanceProjectService._select_people(people, {"evaluator_rules": rules}) == people


@pytest.mark.asyncio
@pytest.mark.parametrize("field,selected_manager,expected", [
    ("directLeader", "M1", {"E1"}),
    ("superior", "M4", {"E1", "E2", "E3"}),
])
async def test_reporting_filter_preview_start_share_unchanged_cycle_snapshot(monkeypatch, field, selected_manager, expected):
    from copy import deepcopy
    from app.performance import project_service, models

    people = _reporting_filter_people()
    next(person for person in people if person.employee_no == "M1").employment_status = "离职"
    cycle = SimpleNamespace(cycle_ref="cycle:one", leaver_enabled=False)
    snapshot = SimpleNamespace(id=7, status="LOCKED")
    target = project()
    target.settings = {
        "template_id": 11,
        "evaluator_rules": PerformanceProjectService._validate_rules({"groups": [{"conditions": [
            {"field": field, "operator": "include", "values": [selected_manager]},
            {"field": "department", "operator": "include", "values": ["研发", "销售"]},
        ]}]}),
        "flow_settings": {"node_settings": {"view": {"result_view": {"automatic_enabled": True}}}, "node_times": {
            "summary": {"start_at": "2099-01-01T00:00:00Z", "end_at": "2099-01-02T00:00:00Z"},
            "view": {"start_at": "2099-01-03T00:00:00Z", "appeal_deadline": "2099-01-04T00:00:00Z"},
        }},
        "configuration_completed": True,
    }
    workflow = SimpleNamespace(content_library=[], nodes=[
        {"node_id": "summary", "node_type": "work_summary", "name": "总结", "include_final_result": True, "executor_types": ["SUBJECT"]},
        {"node_id": "view", "node_type": "result_view", "name": "结果"},
    ])
    live_people = deepcopy(people)

    async def forbidden_roster(*_args):
        raise AssertionError("汇报链筛选禁止读取实时花名册")
    monkeypatch.setattr(project_service, "_canonical_roster_rows", forbidden_roster)

    class Db:
        def __init__(self):
            self.added = []
        async def scalar(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            return cycle if entity is models.PerformanceCycle else snapshot if entity is models.PerformanceAuthorizationSnapshot else None
        async def execute(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            assert entity in {models.PerformanceAuthorizationSnapshotPerson, models.PerformanceProjectMember,
                              models.PerformanceCycleProjectManager, models.PerformanceRole, models.PerformanceProject}
            values = people if entity is models.PerformanceAuthorizationSnapshotPerson else []
            if entity is models.PerformanceRole:
                values = [SimpleNamespace(code="assessment.reviewee", role_type="ASSESSMENT", is_system=True, is_active=True)]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: values))
        async def get(self, entity, key):
            assert entity is models.PerformanceTemplateWorkflow and key == 11
            return workflow
        def add(self, obj):
            self.added.append(obj)
            if hasattr(obj, "id") and obj.id is None:
                obj.id = len(self.added)
        async def flush(self):
            pass
        async def commit(self):
            pass
        async def refresh(self, _obj, **kwargs):
            pass

    db = Db()
    service = PerformanceProjectService(db)
    before = deepcopy([vars(person) for person in people])
    matched, tasks, reports = await service.preview_people(cycle, target.settings)
    assert {person.employee_no for person in matched} == expected
    assert tasks == matched and reports == []
    assert await service.evaluator_count(cycle, target.settings["evaluator_rules"]) == len(expected)
    for person in live_people:
        person.direct_supervisor_employee_no = "NEW_MANAGER"
        person.display_name = "实时已改名"
    assert {person.employee_no for person in (await service.preview_people(cycle, target.settings))[0]} == expected
    await service.start_project(target, actor_type="PORTAL_USER", actor_id=1)
    members = [obj for obj in db.added if isinstance(obj, models.PerformanceProjectMember)]
    generated = [obj for obj in db.added if isinstance(obj, models.PerformanceNodeTask)]
    assert {person.employee_no for person in members} == expected
    assert {task.target_employee_no for task in generated} == expected
    assert {person.employee_no: person.direct_supervisor_employee_no for person in members} == {
        person.employee_no: person.direct_supervisor_employee_no for person in people if person.employee_no in expected
    }
    assert [vars(person) for person in people] == before
    assert target.status == "STARTED"


@pytest.fixture
def management_member_data(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from app.performance import models
    target = SimpleNamespace(id=1, cycle_ref="C1", settings={})
    members = [models.PerformanceProjectMember(id=index, snapshot_id=7, employee_no=f"E{index}", display_name=f"员工{index}") for index in (1, 2)]
    def node(index, kind, role="assessment.line_manager", final=False):
        template = {"executor_role_code": role, "include_final_result": final, "content": [{"content_id": "content", "type": "work_summary", "name": "评价", "items": [{"id": "text", "label": "说明", "kind": "fill"}]}]}
        return SimpleNamespace(id=index, project_id=1, node_id=f"node-{index}", name=f"环节{index}", node_type=kind, node_order=index, config={"template": template})
    nodes = [node(10, "work_summary", "assessment.reviewee"), node(20, "evaluation", final=True), node(30, "result_communication")]
    def task(index, node_id=20, employee_no="E1", submitted=True):
        return SimpleNamespace(id=index, project_id=1, cycle_ref="C1", node_snapshot_id=node_id, member_snapshot_id=7, target_employee_no=employee_no, handler_ref=f"M{index}", task_kind=next(row.node_type for row in nodes if row.id == node_id), status="completed" if submitted else "pending", submitted_at=datetime(2026, 1, index, tzinfo=UTC) if submitted else None, available_at=None, due_at=None, answer_version=1, revoked_at=None, answers={"text": f"已提交{index}" if submitted else "未提交秘密", "unknown": "未知字段"}, draft_answers={"text": "草稿秘密"})
    tasks = [task(1, 10), task(2), task(3), task(4, submitted=False), task(5, 30), task(6, 30)]
    tasks[2].answers = dict(tasks[1].answers)
    class Db:
        def __init__(self):
            self.queries = []
            self.events = []
            self.people = []
            self.opening = None
            self.opening_person = None
        async def scalar(self, query):
            self.queries.append(query)
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            if "SELECT count(*)" in sql:
                return len(members)
            if query.column_descriptions[0]["entity"] is None and "max(performance_project_member_snapshots.id)" in sql:
                return 7
            if "performance_result_openings" in sql: return self.opening
            if query.column_descriptions[0]["entity"] is models.PerformanceAuthorizationSnapshotPerson:
                return self.opening_person
            if "performance_cycles" in sql:
                return SimpleNamespace(name="测试周期", start_at=datetime(2026, 1, 1, tzinfo=UTC), end_at=datetime(2026, 12, 31, tzinfo=UTC))
            if query.column_descriptions[0]["entity"] is models.PerformanceNodeTask:
                return next((task.id for task in tasks if task.task_kind == "calibration" and getattr(task, "calibration_completed_at", None) is not None and task.revoked_at is None), None)
            assert "performance_project_members.employee_no = 'E1'" in sql
            if "performance_project_members.snapshot_id = 7" not in sql:
                assert "performance_project_member_snapshots.project_id = 1" in sql
            if "performance_project_members.id = 999" in sql: return None
            return members[0]
        async def get(self, model, key):
            return target if model is models.PerformanceProject else None
        async def execute(self, query):
            self.queries.append(query)
            entity = query.column_descriptions[0]["entity"]
            if entity is models.PerformanceProjectMemberSnapshot:
                return SimpleNamespace(all=lambda: [])
            if entity is models.PerformanceAuthorizationSnapshotPerson:
                people = [SimpleNamespace(employee_no=task.handler_ref, display_name=f"冻结处理人{task.id}") for task in tasks] + self.people
                return SimpleNamespace(all=lambda: [(person.employee_no, person.display_name) for person in people], scalars=lambda: SimpleNamespace(all=lambda: people))
            if entity is models.PerformanceAuditEvent:
                refs = set(query.compile().params["subject_ref_1"])
                rows = sorted([event for event in self.events if event.subject_ref in refs], key=lambda event: (event.event_at, event.id), reverse=True)
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))
            if entity is models.PerformanceNodeTaskAuthorization:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []), all=lambda: [], first=lambda: None)
            values = nodes if entity is models.PerformanceProjectNodeSnapshot else tasks if entity is models.PerformanceNodeTask else members
            rows = list(values)
            if entity is models.PerformanceProjectMember and query._limit_clause is not None:
                start = query._offset_clause.value if query._offset_clause is not None else 0
                rows = rows[start:start + query._limit_clause.value]
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows), all=lambda: rows, first=lambda: rows[0] if rows else None)
    monkeypatch.setattr(routes, "_get_project", AsyncMock(return_value=target))
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="ADMIN")))
    monkeypatch.setattr(routes, "load_subject_visibility_rules", AsyncMock(return_value={"activity_manager": [], "hrbp": []}))
    monkeypatch.setattr(routes, "_snapshot_supervisor_names", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_communication_progress", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_communication_progress_detail", AsyncMock(return_value={}))
    monkeypatch.setattr(routes, "_delegatable_stages", AsyncMock(return_value={}))
    return SimpleNamespace(routes=routes, project=target, members=members, nodes=nodes, tasks=tasks, db=Db(), task=task, node=node)


@pytest.mark.asyncio
async def test_team_detail_shared_response_never_exposes_member_actions(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import result_view_scope
    data = management_member_data
    monkeypatch.setattr(data.routes, "load_subject_visibility_rules", AsyncMock(return_value={"activity_manager": [], "hrbp": [], "leader": []}))
    shared = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert "member_actions" not in shared
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", AsyncMock(return_value=SimpleNamespace(
        scopes={1: {"E1"}}, projects=[data.project],
    )))
    team = await data.routes.result_view_member_detail("team", 1, "E1", cycle_id=1, root_review_id=1, context=context(), db=data.db)
    assert "member_actions" not in team


@pytest.mark.asyncio
async def test_management_reconsideration_tab_keeps_frozen_final_and_separate_edit_permission(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import reconsideration_service
    data = management_member_data
    data.nodes.append(data.node(40, "result_reconsideration"))
    task = data.task(7, 40)
    task.answers = {"text": "复议最新正式结果"}
    data.tasks.append(task)
    appeal = SimpleNamespace(result_snapshot={"full_result_answers": {"text": "复议前校准结果", "unknown": "内部秘密"}})
    monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", AsyncMock(return_value=appeal))
    recon = {"reason": "原因", "status": "submitted_editable", "edit_task_id": 7, "can_edit": True,
        "handlers": [], "submitted_at": task.submitted_at.isoformat(), "submitted_by": "实际处理人",
        "deadline_at": None, "form_schema": [], "answers": {"text": "复议最新正式结果"}, "history": [], "adjustments": []}
    monkeypatch.setattr(data.routes, "_reconsideration_detail", AsyncMock(return_value=(recon, appeal)))
    result = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, reference_node_id="node-40")
    final = next(tab for tab in result["management_tabs"] if tab["node_id"] == "node-20")
    reconsideration = next(tab for tab in result["management_tabs"] if tab["node_id"] == "node-40")
    assert set(final["answers"].values()) == {"复议前校准结果"}
    assert "内部秘密" not in str(final)
    assert reconsideration["answers"]["text"] == "复议最新正式结果"
    assert reconsideration["editable"] and reconsideration["submit_allowed"]
    assert not result["editable"] and not result["submit_allowed"]
    assert result["default_active_tab"] == "management-node-40"


@pytest.mark.asyncio
async def test_final_result_history_keeps_final_and_calibration_independent_from_reconsideration(management_member_data):
    from datetime import UTC, datetime
    from copy import deepcopy
    from app.performance.models import PerformanceAuditEvent
    data = management_member_data
    data.nodes.append(data.node(25, "calibration"))
    data.nodes.append(data.node(40, "result_reconsideration"))
    final, calibration, reconsideration = data.task(2), data.task(7, 25), data.task(8, 40)
    data.tasks[:] = [final, calibration, reconsideration]
    data.db.people.append(SimpleNamespace(employee_no="ACTUAL", display_name="真实业务提交人"))
    def event(index, task, kind, before, after, **extra):
        return PerformanceAuditEvent(id=index, event_at=datetime(2026, 11, index, tzinfo=UTC),
            cycle_ref="C1", employee_no="E1", subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id),
            event_type=kind, actor_type="EMPLOYEE", actor_ref="ACTUAL", before_state=before,
            after_state={"project_id": 1, "node_id": f"node-{task.node_snapshot_id}", **after, **extra})
    schema = [{"id": "content", "name": "评价", "fields": [{"id": "text", "label": "说明", "type": "rich_text"}]}]
    data.db.events = [
        event(1, final, "PERFORMANCE_TASK_SUBMITTED", {"revision": 0, "answers": {}}, {"shared_result_state": {"answers": {"text": "首次"}}}),
        event(2, calibration, "CALIBRATION_ADJUSTED", {"revision": 1, "answers": {"text": "首次", "secret": "旧秘密"}}, {"shared_result_state": {"answers": {"text": "校准", "secret": "新秘密"}}}),
        event(3, final, "PERFORMANCE_TASK_SUBMITTED", {"revision": 2, "answers": {"text": "校准"}}, {"shared_result_state": {"answers": {"text": "复议后终评"}}}),
        event(4, reconsideration, "PERFORMANCE_RECONSIDERATION_CLOSED", {"answers": {"text": "复议前"}}, {"answers": {"text": "复议秘密"}}),
        event(5, final, "PERFORMANCE_TASK_DRAFT_SAVED", {"answers": {"text": "旧"}}, {"answers": {"text": "草稿秘密"}}),
        event(6, calibration, "CALIBRATION_ADJUSTED", {"answers": {"text": "相同"}}, {"answers": {"text": "相同", "secret": "隐藏变化"}}),
        event(7, final, "PERFORMANCE_TASK_SUBMITTED", {"version": 1}, {"version": 2}),
        event(8, final, "PERFORMANCE_TASK_SUBMITTED", {"answers": {"text": "旧"}}, {"answers": {"text": "外项目秘密"}}, project_id=2),
    ]
    data.db.events[2].actor_type = "PORTAL_USER"
    data.db.events[2].actor_ref = "42"
    data.db.events[2].after_state["identity_switch"] = {"business_actor_type": "EMPLOYEE", "business_actor_ref": "ACTUAL"}
    before = deepcopy([(item.before_state, item.after_state) for item in data.db.events])
    history = await data.routes._final_result_history(data.project, data.members[0], data.nodes, data.tasks, schema, data.db)
    assert [item["id"] for item in history] == [3, 2]
    assert [item["node_name"] for item in history] == ["环节20", "环节25"]
    assert all(item["display_name"] == "真实业务提交人" for item in history)
    assert history[0]["adjustments"][0]["after"] == "复议后终评"
    assert history[1]["adjustments"][0]["before"] == "首次"
    assert "secret" not in str(history) and "秘密" not in str(history)
    assert before == [(item.before_state, item.after_state) for item in data.db.events]
    assert history == await data.routes._final_result_history(data.project, data.members[0], data.nodes, data.tasks, schema, data.db)
    sql = str(data.db.queries[0].compile(compile_kwargs={"literal_binds": True}))
    assert "performance_audit_events.cycle_ref = 'C1'" in sql and "performance_audit_events.employee_no = 'E1'" in sql
    assert await data.routes._final_result_history(data.project, data.members[0], data.nodes, data.tasks, [], data.db) == []


@pytest.mark.asyncio
async def test_final_history_detail_is_lazy_and_respects_reference_visibility(management_member_data):
    from datetime import UTC, datetime
    from app.performance.models import PerformanceAuditEvent
    data = management_member_data
    data.tasks[:] = [data.task(2)]
    data.db.events = [PerformanceAuditEvent(id=1, event_at=datetime(2026, 11, 16, tzinfo=UTC),
        cycle_ref="C1", employee_no="E1", subject_type="PERFORMANCE_NODE_TASK", subject_ref="2",
        event_type="PERFORMANCE_TASK_SUBMITTED", actor_type="EMPLOYEE", actor_ref="M2",
        before_state={"revision": 1, "answers": {"text": "原文"}},
        after_state={"project_id": 1, "node_id": "node-20", "shared_result_state": {"answers": {"text": "新文"}}})]
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer", tab="management-node-10")
    final = next(tab for tab in detail["management_tabs"] if tab["node_id"] == "node-20")
    assert final["result_history"] == [] and not final["content_loaded"]
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer", tab="management-node-20")
    final = next(tab for tab in detail["management_tabs"] if tab["node_id"] == "node-20")
    assert final["result_history"][0]["adjustments"][0]["after"] == "新文"
    assert final["result_history"][0]["display_name"] == "冻结处理人2"
    data.nodes[1].config["template"]["content"][0]["items"][0]["settings"] = {"mode": "hidden"}
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer", tab="management-node-20")
    assert all(not tab["result_history"] for tab in detail["management_tabs"])
    assert "原文" not in str(detail) and "新文" not in str(detail)


@pytest.mark.asyncio
async def test_management_drawer_hydrates_only_active_template(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    data = management_member_data
    hydrate = AsyncMock(wraps=data.routes._reference_template)
    monkeypatch.setattr(data.routes, "_reference_template", hydrate)
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer", tab="management-node-10")
    assert [call.args[1].id for call in hydrate.await_args_list] == [10]
    assert [item["node_id"] for item in detail["management_tabs"] if item["content_loaded"]] == ["node-10"]
    assert all(not item["form_schema"] and not item["answers"] for item in detail["management_tabs"] if not item["content_loaded"])


@pytest.mark.asyncio
async def test_management_drawer_reconsideration_body_is_lazy(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import reconsideration_service
    data = management_member_data
    data.nodes.append(data.node(40, "result_reconsideration"))
    related = data.task(7, 40)
    data.tasks.append(related)
    appeal = SimpleNamespace(result_snapshot={"full_result_answers": {"text": "冻结结果"}})
    monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", AsyncMock(return_value=appeal))
    recon = {"reason": "复议原因", "status": "submitted_editable", "edit_task_id": 7, "can_edit": True,
        "handlers": [], "submitted_at": related.submitted_at.isoformat(), "submitted_by": "处理人",
        "deadline_at": None, "form_schema": [], "answers": {"text": "复议正文"}, "history": [], "adjustments": []}
    loader = AsyncMock(return_value=(recon, appeal))
    monkeypatch.setattr(data.routes, "_reconsideration_detail", loader)
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer", tab="management-node-10")
    tab = next(item for item in detail["management_tabs"] if item["node_id"] == "node-40")
    assert not tab["content_loaded"] and tab["answers"] == {} and "reconsideration" not in tab
    loader.assert_not_awaited()
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer", tab="management-node-40")
    tab = next(item for item in detail["management_tabs"] if item["node_id"] == "node-40")
    assert tab["content_loaded"] and tab["reconsideration"]["answers"] == {"text": "复议正文"}
    loader.assert_awaited_once()


@pytest.mark.asyncio
async def test_management_detail_actions_reuse_member_tasks_nodes_and_actor(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import models
    data = management_member_data
    data.project.status = "STARTED"
    from app.performance import member_reminders
    monkeypatch.setattr(member_reminders, "can_remind_member", AsyncMock(return_value=False))
    monkeypatch.setattr(data.routes, "_task_management_scope_or_empty", AsyncMock(return_value=None))
    stages = {20: {"node": data.nodes[1], "key": "manager-review", "label": "上级评估"}}
    monkeypatch.setattr(data.routes, "_delegatable_stages", AsyncMock(return_value=stages))
    options = AsyncMock(return_value=[])
    monkeypatch.setattr(data.routes, "_member_task_options", options)
    await data.routes.project_member_detail(1, "E1", context(), data.db, root_review_id=1, view="drawer")
    args = options.await_args.args
    assert args[0] is data.members[0] and args[1] == data.tasks and args[3] == {}
    assert data.routes.resolve_trusted_performance_actor.await_count == 1
    entities = [query.column_descriptions[0]["entity"] for query in data.db.queries]
    assert entities.count(models.PerformanceProjectMember) == 1
    assert entities.count(models.PerformanceNodeTask) == 1
    assert entities.count(models.PerformanceProjectNodeSnapshot) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,name", [("EMPLOYEE", "真实开通人"), ("SYSTEM", "系统"), ("PORTAL_USER", "平台开通人"), ("MISSING", None)])
async def test_member_opening_metadata_uses_actual_actor(management_member_data, monkeypatch, kind, name):
    from datetime import UTC, datetime
    from app.users.models import User
    data = management_member_data
    when = datetime(2026, 11, 11, 11, 19, tzinfo=UTC)
    data.db.opening = SimpleNamespace(opened_at=when, opened_by_type=kind, opened_by_ref="42" if kind == "PORTAL_USER" else "ACTUAL")
    data.db.opening_person = SimpleNamespace(display_name="真实开通人")
    original = data.db.get
    async def get(model, key):
        return SimpleNamespace(display_name="平台开通人") if model is User else await original(model, key)
    monkeypatch.setattr(data.db, "get", get)
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert detail["opened_at"] == when and detail["opened_by"] == name
    if kind == "EMPLOYEE":
        data.db.opening_person = None
        assert (await data.routes._result_opening_detail(data.project, data.members[0], data.db))["opened_by"] is None
    data.db.opening = None
    assert await data.routes._result_opening_detail(data.project, data.members[0], data.db) == {"opened_at": None, "opened_by": None}


@pytest.mark.asyncio
async def test_management_detail_defaults_latest_communication_merges_tasks_and_hides_drafts(management_member_data):
    data = management_member_data
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert detail["root_review_id"] == 1
    assert detail["default_active_tab"] == "management-node-30"
    assert detail["task_id"] == 6
    assert [tab["node_id"] for tab in detail["management_tabs"]] == ["node-30", "node-20", "node-10"]
    final = detail["management_tabs"][1]
    assert len(final["form_schema"]) == 2
    assert len(final["answers"]) == 2
    assert set(final["answers"].values()) == {"已提交2"}
    assert "冻结处理人2" in final["form_schema"][0]["name"]
    assert final["status"] == "pending"
    assert detail["person"]["visibility_role"] == "activity_manager"
    assert not detail["editable"] and not detail["submit_allowed"]
    assert detail["draft_answers"] == {} and not detail["has_draft"]
    assert "草稿秘密" not in str(detail) and "未提交秘密" not in str(detail) and "未知字段" not in str(detail)
    task_sql = [str(query.compile(compile_kwargs={"literal_binds": True})) for query in data.db.queries if "performance_node_tasks" in str(query)]
    assert all("performance_node_tasks.member_snapshot_id = 7" in sql for sql in task_sql)
    assert "performance_project_members.id = 1" in str(data.db.queries[0].compile(compile_kwargs={"literal_binds": True}))


@pytest.mark.asyncio
@pytest.mark.parametrize("actor", ["employee", "switch", "portal", "missing-name", "legacy"])
async def test_management_main_tab_uses_actual_audit_submitter_not_handler(management_member_data, actor):
    from datetime import timedelta
    from app.performance.models import PerformanceAuditEvent, PerformanceAuthorizationSnapshotPerson
    data = management_member_data
    data.tasks[:] = [task for task in data.tasks if task.id == 2]
    task = data.tasks[0]
    data.db.people.append(PerformanceAuthorizationSnapshotPerson(employee_no="ACTUAL", display_name="真实提交人" if actor != "missing-name" else ""))
    if actor != "legacy":
        event = PerformanceAuditEvent(id=2, event_at=task.submitted_at, cycle_ref=task.cycle_ref,
            employee_no=task.target_employee_no, subject_type="PERFORMANCE_NODE_TASK", subject_ref=str(task.id),
            event_type="PERFORMANCE_TASK_SUBMITTED", actor_type="EMPLOYEE", actor_ref="ACTUAL",
            after_state={"project_id": data.project.id})
        if actor in {"switch", "portal"}:
            event.actor_type, event.actor_ref = "PORTAL_USER", "42"
            if actor == "switch":
                event.after_state["identity_switch"] = {"business_actor_type": "EMPLOYEE", "business_actor_ref": "ACTUAL"}
        data.db.events.extend([PerformanceAuditEvent(id=1, event_at=task.submitted_at - timedelta(hours=1),
            cycle_ref=task.cycle_ref, employee_no=task.target_employee_no, subject_type="PERFORMANCE_NODE_TASK",
            subject_ref=str(task.id), event_type="PERFORMANCE_TASK_SUBMITTED", actor_type="EMPLOYEE",
            actor_ref=task.handler_ref, after_state={"project_id": data.project.id}), event])
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    tab = next(tab for tab in detail["management_tabs"] if tab["node_id"] == "node-20")
    expected_name = None if actor in {"portal", "missing-name"} else "冻结处理人2" if actor == "legacy" else "真实提交人"
    assert detail["default_active_tab"] == tab["key"]
    assert tab["answer_submissions"] == ([] if expected_name is None else [{"display_name": expected_name, "submitted_at": task.submitted_at}])
    assert tab["submitted_by"] == expected_name
    assert detail["answer_submissions"] == tab["answer_submissions"]
    assert task.handler_ref == "M2" and task.answers["text"] == "已提交2"


@pytest.mark.asyncio
@pytest.mark.parametrize("submitted", [False, True])
async def test_explicit_calibration_completion_locks_final_without_rewriting_task(management_member_data, monkeypatch, submitted):
    from copy import deepcopy
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    data = management_member_data
    data.project.status = "STARTED"
    data.tasks[:] = [data.task(2, submitted=submitted)]
    final_task = data.tasks[0]
    final_task.handler_ref = "ADMIN"
    final_task.completed_at = final_task.submitted_at
    data.nodes.append(data.node(25, "calibration"))
    data.nodes[-1].config["calibration"] = {"phases": [{"phase_id": "first"}]}
    calibration = data.task(7, 25)
    calibration.phase_id = "first"
    calibration.answers = {"text": "首次校准结果"}
    final_task.available_at = datetime(2020, 1, 1, tzinfo=UTC)
    final_task.due_at = datetime(2099, 1, 1, tzinfo=UTC)
    original = deepcopy(vars(final_task))
    monkeypatch.setattr(data.routes, "_self_summary_task", AsyncMock(return_value=(final_task, data.nodes[1])))
    monkeypatch.setattr(data.routes, "_overdue_submission_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(data.routes, "resolve_subject_visibility_role", AsyncMock(return_value="activity_manager"))
    app = FastAPI()
    app.include_router(data.routes.router, prefix="/api/v1")
    app.dependency_overrides[data.routes.get_session] = lambda: data.db
    app.dependency_overrides[data.routes.get_performance_access_context] = lambda: context()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        path = f"/api/v1/performance/tasks/{final_task.id}/template-task"
        before = await client.get(path)
        assert before.status_code == 200, before.text
        assert before.json()["final_result_locked"] is False
        data.tasks.append(calibration)
        uncompleted = await client.get(path)
        assert uncompleted.status_code == 200
        assert uncompleted.json()["final_result_locked"] is False
        calibration.calibration_completed_at = datetime.now(UTC)
        for _ in range(2):
            response = await client.get(path)
            assert response.status_code == 200, response.text
            detail = response.json()
            assert detail["final_result_locked"] is True
            assert detail["editable"] is False and detail["submit_allowed"] is False
            assert detail["answers"] == {"text": "首次校准结果"}
            assert detail["has_draft"] is False and detail["draft_answers"] == {}
            management = await client.get("/api/v1/performance/projects/1/members/E1/detail?root_review_id=1")
            assert management.status_code == 200, management.text
            body = management.json()
            assert body["final_result_locked"] is True
            assert body["editable"] is False and body["submit_allowed"] is False
            assert body["answers"] == detail["answers"]
            final_tab = next(tab for tab in body["management_tabs"] if tab["node_id"] == "node-20")
            assert final_tab["final_result_locked"] is True and final_tab["answers"] == detail["answers"]
            stage = next(view for view in body["stage_views"] if view["node_id"] == "node-20")
            assert stage["can_fill"] is False and stage["final_result_locked"] is True
        for suffix, method in [("/draft", client.patch), ("/submit", client.post)]:
            refused = await method(path + suffix, json={"answers": {"text": "试图覆盖"}, "version": 1})
            assert refused.status_code == 409 and refused.json()["detail"] == "FINAL_RESULT_CALIBRATED"
    assert vars(final_task) == original


@pytest.mark.asyncio
async def test_statistics_and_matrix_consume_calibration_then_closed_reconsideration(statistics_db, monkeypatch):
    from copy import deepcopy
    from datetime import UTC, datetime
    from app.performance import projects_router as routes
    from app.performance.self_summary_service import build_self_summary_schema
    db = statistics_db
    project = db.projects[0]
    final = db.nodes[0]
    calibration = deepcopy(final)
    calibration.id, calibration.node_id, calibration.node_type, calibration.node_order = 41, "calibration", "calibration", 2
    calibration.config["template"]["include_final_result"] = False
    calibration.config["calibration"] = {"phases": [{"phase_id": "first"}]}
    task = _statistics_task("E001", "one", task_id=201, node_id=41, task_kind="calibration")
    task.phase_id = "first"
    db.nodes.append(calibration)
    db.tasks.append(task)
    _ratings, values, _scales = await routes._project_final_ratings(project, {"E001"}, db, member_snapshot_id=21)
    assert values["E001"][3]["key"] == "one"
    report = await routes.project_management_statistics(1, "level", context("performance.projects.manage", refs=(project.project_ref,)), db)
    assert report.departments[0].counts["one"] == 1 and report.departments[0].counts["five"] == 0
    schema = build_self_summary_schema(final.config["template"])
    appeal = SimpleNamespace(member_snapshot_id=21, employee_no="E001", node_snapshot_id=51,
        closed_at=datetime.now(UTC), withdrawn_at=None, effective_result=None,
        result_snapshot={"form_schema": schema, "full_result_answers": {"rating-field": "one"},
                         "full_result_source_task_ids": [101, 201]})
    decision = _statistics_task("E001", "five", task_id=301, node_id=51, task_kind="result_reconsideration")
    decision.answers["keep_result"] = "change"
    db.tasks.append(decision)
    execute = db.execute
    async def with_appeal(query):
        if query.column_descriptions[0]["entity"] is routes.PerformanceResultReconsideration:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [appeal]))
        return await execute(query)
    monkeypatch.setattr(db, "execute", with_appeal)
    db.nodes.append(SimpleNamespace(id=51, project_id=project.id, node_id="appeal", node_order=3,
        node_type="result_reconsideration", config={"template": {}}))
    _ratings, values, _scales = await routes._project_final_ratings(project, {"E001"}, db, member_snapshot_id=21)
    assert values["E001"][3]["key"] == "five"
    assert db.tasks[0].answers == {"rating-field": "five"}
    assert task.answers == {"rating-field": "one"}


@pytest.mark.asyncio
async def test_management_final_conflicting_submissions_are_rejected_instead_of_last_wins(management_member_data):
    from fastapi import HTTPException
    data = management_member_data
    data.tasks[2].answers["text"] = "不一致正式终评"
    with pytest.raises(HTTPException) as error:
        await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert (error.value.status_code, error.value.detail) == (409, "CALIBRATION_SOURCE_CONFLICT")


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["forbidden", "outside_scope", "foreign_root"])
async def test_management_detail_denies_before_content_read(management_member_data, monkeypatch, scenario):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    data = management_member_data
    if scenario == "forbidden":
        monkeypatch.setattr(data.routes, "_project_data_scope", AsyncMock(side_effect=HTTPException(403, "PROJECT_DATA_FORBIDDEN")))
    if scenario == "outside_scope":
        monkeypatch.setattr(data.routes, "_project_data_scope", AsyncMock(return_value={"E2"}))
    with pytest.raises(HTTPException) as error:
        await data.routes._project_member_detail(data.project, "E1", context(), data.db, 999 if scenario == "foreign_root" else 1)
    assert error.value.status_code == (403 if scenario == "forbidden" else 404)
    assert len(data.db.queries) == (1 if scenario == "foreign_root" else 0)


@pytest.mark.asyncio
async def test_management_detail_falls_back_to_final_and_respects_reference_projection(management_member_data):
    data = management_member_data
    data.tasks[:] = [task for task in data.tasks if task.node_snapshot_id != 30]
    data.nodes[1].config["template"]["content"].append({"content_slot": "reference", "reference_kind": "node", "reference_value": "node-10", "reference_settings": {"page_name": "总结参考", "content_settings": {"content": {"root": {"allowView": False}}}}})
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert detail["default_active_tab"] == "management-node-20"
    summary = next(tab for tab in detail["management_tabs"] if tab["node_id"] == "node-10")
    assert summary["node_name"] == "总结参考"
    assert summary["form_schema"] == [] and summary["answers"] == {}


@pytest.mark.asyncio
async def test_management_detail_okr_loaded_only_when_configured_without_handler_task(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import okr_provider
    data = management_member_data
    periods = [okr_provider.OkrView(period_id="current", period_label="本期"), okr_provider.OkrView(period_id="previous", period_label="上期")]
    fetch = AsyncMock(return_value=periods)
    monkeypatch.setattr(okr_provider, "fetch_employee_okrs", fetch)
    await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    fetch.assert_not_awaited()
    data.nodes[-1].config["template"]["content"].append({"content_slot": "reference", "reference_kind": "more", "reference_value": "okr"})
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    fetch.assert_awaited_once_with(data.db, "E1")
    okr = detail["management_tabs"][-1]
    assert okr["kind"] == "okr" and okr["task_id"] is None and okr["okr"].period_label == "本期"
    assert okr["okrs"] == periods
    fetch.reset_mock()
    original = data.routes._task_visible_content
    visible = AsyncMock(side_effect=original)
    monkeypatch.setattr(data.routes, "_task_visible_content", visible)
    lazy = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer")
    assert [tab["key"] for tab in lazy["management_tabs"] if tab["content_loaded"]] == ["management-node-30"]
    assert visible.await_count == 2
    fetch.assert_not_awaited()
    visible.reset_mock()
    lazy_okr = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, view="drawer", tab="management-okr")
    fetch.assert_awaited_once_with(data.db, "E1")
    visible.assert_not_awaited()
    assert lazy_okr["management_tabs"][-1]["content_loaded"]
    assert lazy_okr["management_tabs"][-1]["okrs"] == periods
    assert all(not tab["content_loaded"] for tab in lazy_okr["management_tabs"][:-1])


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,voluntary,expected", [(2, False, "anonymous"), (3, False, "hidden"), (3, True, "anonymous")])
async def test_anonymous_reference_whitelists_contents_without_identity_side_channels(management_member_data, monkeypatch, limit, voluntary, expected):
    from unittest.mock import AsyncMock
    from app.performance import reviewer_360_policy_service as policy
    data = management_member_data
    node = data.nodes[1]
    node.config["template"]["executor_role_code"] = "assessment.reviewer_360"
    data.project.settings["anonymous_360_snapshot"] = {"version": 1, "config": {
        "enable": True, "anonymous_object": "all", "anonymous_low_limit": limit,
        "reviewer_tag_visibility_mode": "notVisible"}}
    tasks = [task for task in data.tasks if task.node_snapshot_id == node.id]
    submitted = [task for task in tasks if task.submitted_at is not None]
    submitted[0].source_type = "VOLUNTARY" if voluntary else "SELF"
    real_policy = policy.reviewer_360_visibility
    async def project_policy(project, snapshot_id, employee_no, source, supplied, viewer, db):
        return real_policy(project, employee_no, source, supplied, viewer, submitted, {})
    monkeypatch.setattr(policy, "project_reviewer_360_visibility", project_policy)
    relation = {"content_slot": "reference", "reference_kind": "node", "reference_value": node.node_id}
    payload = await data.routes._reviewer_360_reference(data.project, 7, "E1", node, tasks, relation, data.db, viewer_ref="ADMIN")
    assert payload["visibility"] == expected
    assert "expected_count" not in payload and "evaluate_ratio" not in payload
    assert len(payload["reviewers"]) == (1 if voluntary else 2 if limit == 2 else 0)
    for entry in payload["reviewers"]:
        assert set(entry) == {"display_key", "reviewer", "form_schema", "answers"}
        assert entry["reviewer"] == {"display_name": "匿名评估人"}
        assert set(entry["answers"]) == {"text"}
    assert "冻结处理人" not in str(payload) and "M2" not in str(payload)
    assert "草稿秘密" not in str(payload) and "未知字段" not in str(payload)
    monkeypatch.setattr(policy, "project_reviewer_360_visibility", AsyncMock(side_effect=AssertionError("denied template must not load policy")))
    denied = await data.routes._reviewer_360_reference(data.project, 7, "E1", node, tasks, {"settings": {"allowView": False}}, data.db)
    assert denied["reviewers"] == []


@pytest.mark.asyncio
async def test_management_detail_360_without_configured_reference_stays_hidden(management_member_data):
    data = management_member_data
    data.nodes[1].config["template"]["executor_role_code"] = "assessment.reviewer_360"
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert all(tab["node_id"] != "node-20" for tab in detail["management_tabs"])
    assert "M2" not in str(detail) and "冻结处理人2" not in str(detail)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["allowed", "denied", "wrong_project", "wrong_cycle", "wrong_snapshot", "wrong_employee", "wrong_node", "revoked", "pending", "missing_submitted"])
async def test_manager_360_references_project_each_submitted_reviewer(management_member_data, monkeypatch, scenario):
    from copy import deepcopy
    data = management_member_data
    feedback_node = data.nodes[1]
    feedback_node.config["template"]["executor_role_code"] = "assessment.reviewer_360"
    feedback_node.config["template"]["include_final_result"] = False
    feedback_node.config["template"]["content"][0]["items"].append({"id": "hidden", "kind": "fill", "label": "隐藏题目"})
    relation = {"content_slot": "reference", "reference_kind": "node", "reference_value": "node-20",
        "reference_settings": {"content_settings": {"content": {"root": {"allowView": scenario != "denied"},
            "items": {"hidden": {"allowView": False}}}}}}
    data.nodes[-1].config["template"]["content"].append(relation)
    for task in data.tasks:
        if task.node_snapshot_id == 20:
            task.answers["hidden"] = "不允许泄露"
    candidate = data.tasks[2]
    candidate.answers["text"] = "第二人独立答案"
    changes = {"wrong_project": ("project_id", 99), "wrong_cycle": ("cycle_ref", "OTHER"),
        "wrong_snapshot": ("member_snapshot_id", 99), "wrong_employee": ("target_employee_no", "OTHER"),
        "wrong_node": ("node_snapshot_id", 99), "revoked": ("revoked_at", "revoked"),
        "pending": ("status", "pending"), "missing_submitted": ("submitted_at", None)}
    if scenario in changes:
        setattr(candidate, *changes[scenario])
    original = deepcopy([(node.config) for node in data.nodes])
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    tabs = [tab for tab in detail["management_tabs"] if tab["node_id"] == "node-20"]
    if scenario == "denied":
        assert tabs == []
    else:
        tab = tabs[0]
        assert tab["kind"] == "reviewer_360" and tab["form_schema"] == [] and tab["answers"] == {}
        assert len(tab["reviewers"]) == (2 if scenario == "allowed" else 1)
        assert tab["reviewers"][0]["reviewer"] == {"employee_no": "M2", "display_name": "冻结处理人2"}
        assert tab["reviewers"][0]["answers"] == {"text": "已提交2"}
        if scenario == "allowed":
            assert tab["reviewers"][1]["answers"] == {"text": "第二人独立答案"}
        assert tab["task_id"] is None
        assert "不允许泄露" not in str(tab) and "未提交秘密" not in str(tab) and "草稿秘密" not in str(tab)
    assert original == [node.config for node in data.nodes]


@pytest.mark.asyncio
async def test_manager_360_reference_uses_current_stage_not_later_communication(management_member_data):
    data = management_member_data
    feedback_node = data.node(15, "evaluation", "assessment.reviewer_360")
    data.nodes.insert(1, feedback_node)
    feedback_task = data.task(7, 15)
    data.tasks.append(feedback_task)
    relation = {"content_slot": "reference", "reference_kind": "node", "reference_value": "node-15"}
    data.nodes[2].config["template"]["content"].append(relation)
    data.nodes[-1].config["template"]["content"].append({**relation, "settings": {"allowView": False}})
    current = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, reference_node_id="node-20")
    feedback = next(tab for tab in current["management_tabs"] if tab["node_id"] == "node-15")
    assert feedback["reviewers"][0]["answers"] == {"text": "已提交7"}
    later = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    assert not any(tab["node_id"] == "node-15" for tab in later["management_tabs"])


def test_360_reference_metadata_relationships_and_source_labels():
    from app.performance import projects_router as routes
    def person(no, manager=None):
        return SimpleNamespace(employee_no=no, direct_supervisor_employee_no=manager)
    people = {row.employee_no: row for row in [person("E", "M"), person("M", "G"), person("G"), person("PEER", "M"), person("OTHER", "G"), person("REPORT", "E")]}
    assert {no: routes._reviewer_360_relationship("E", no, people) for no in ["M", "G", "PEER", "OTHER", "REPORT"]} == {
        "M": "直属上级", "G": "隔级上级", "PEER": "相同上级同事", "OTHER": "不同上级同事", "REPORT": "直属下级"}
    task = SimpleNamespace(source_type=None)
    for source, inviter, expected in [("DEFAULT", None, "系统默认邀请"), ("SELF", "E", "自己邀请"), ("MANUAL", "M", "上级邀请"), ("MANUAL", "G", "上级邀请"), ("MANUAL", "OTHER", "HRBP或其他人邀请"), ("VOLUNTARY", "E", "自愿评估")]:
        event = SimpleNamespace(after_state={"source_type": source, "assigned_by_type": "EMPLOYEE", "assigned_by_ref": inviter})
        assert routes._reviewer_360_source(task, event, "E", people) == expected
    assert routes._reviewer_360_source(task, None, "E", people) is None
    task.source_type = "VOLUNTARY"
    assert routes._reviewer_360_source(task, None, "E", people) == "自愿评估"
    people["G"].direct_supervisor_employee_no = "M"
    assert routes._reviewer_360_relationship("E", "OTHER", people) == "不同上级同事"


@pytest.mark.asyncio
async def test_360_reference_metadata_uses_frozen_people_and_scoped_invite_audit(management_member_data, monkeypatch):
    from datetime import UTC, datetime
    from app.performance.models import PerformanceAuditEvent
    data = management_member_data
    people = [SimpleNamespace(employee_no="E1", display_name="员工", direct_supervisor_employee_no="M2"),
        SimpleNamespace(employee_no="M2", display_name="冻结上级姓名", direct_supervisor_employee_no="G", department_2="研发", department_5="末级测试组")]
    def event(index, project_id=1, node_id="node-20", source="DEFAULT"):
        return PerformanceAuditEvent(id=index, event_at=datetime(2026, 1, index, tzinfo=UTC), subject_ref="M2", event_type="REVIEWER_360_INVITED", after_state={"project_id": project_id, "node_id": node_id, "source_type": source})
    events = [event(1), event(2, project_id=99, source="SELF"), event(3, node_id="other", source="VOLUNTARY")]
    original_execute = data.db.execute
    async def execute(query):
        entity = query.column_descriptions[0]["entity"]
        if entity is data.routes.PerformanceAuthorizationSnapshotPerson:
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            assert "performance_project_member_snapshots.id = 7" in sql
            assert "performance_project_member_snapshots.project_id = 1" in sql
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: people))
        if entity is PerformanceAuditEvent:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: events))
        return await original_execute(query)
    monkeypatch.setattr(data.db, "execute", execute)
    feedback = await data.routes._reviewer_360_reference(data.project, 7, "E1", data.nodes[1], [data.tasks[1]], {"content_slot": "reference"}, data.db)
    reviewer = feedback["reviewers"][0]["reviewer"]
    assert reviewer == {"employee_no": "M2", "display_name": "冻结上级姓名", "relationship": "直属上级", "department": "末级测试组", "source_label": "系统默认邀请"}
    count = len(data.db.queries)
    hidden = await data.routes._reviewer_360_reference(data.project, 7, "E1", data.nodes[1], [data.tasks[1]], {"settings": {"allowView": False}}, data.db)
    assert hidden["reviewers"] == [] and "evaluate_ratio" not in hidden and len(data.db.queries) == count
    unloaded = await data.routes._reviewer_360_reference(data.project, 7, "E1", data.nodes[1], [data.tasks[1]], {"content_slot": "reference"}, data.db, content_loaded=False)
    assert unloaded["reviewers"] == [] and "evaluate_ratio" not in unloaded


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["partial", "pending", "completed", "empty"])
async def test_360_reference_ratio_uses_scoped_tasks_and_frozen_people(management_member_data, monkeypatch, state):
    from copy import copy
    data = management_member_data
    first, second = copy(data.tasks[1]), copy(data.tasks[2])
    first.handler_ref, second.handler_ref = "M2", "M3"
    first.status, first.submitted_at = ("pending", None) if state == "pending" else ("completed", "submitted")
    second.status, second.submitted_at = ("completed", "submitted") if state == "completed" else ("pending", None)
    duplicate = copy(first)
    duplicate.status, duplicate.submitted_at = "pending", None
    tasks = [] if state == "empty" else [first, second, duplicate]
    for field, value in [("project_id", 99), ("cycle_ref", "other"), ("member_snapshot_id", 99), ("target_employee_no", "other"), ("node_snapshot_id", 99), ("revoked_at", "revoked")]:
        invalid = copy(first)
        setattr(invalid, field, value)
        invalid.handler_ref = "SECRET"
        tasks.append(invalid)
    original_execute = data.db.execute
    people_reads = []
    async def execute(query):
        if query.column_descriptions[0]["entity"] is data.routes.PerformanceAuthorizationSnapshotPerson:
            people_reads.append(str(query.compile(compile_kwargs={"literal_binds": True})))
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [
                SimpleNamespace(employee_no="M2", display_name="冻结甲", employment_status="在职"),
                SimpleNamespace(employee_no="M3", display_name="冻结乙", live_employment_status="离职"),
            ]))
        return await original_execute(query)
    monkeypatch.setattr(data.db, "execute", execute)
    payload = await data.routes._reviewer_360_reference(data.project, 7, "E1", data.nodes[1], tasks, {"content_slot": "reference"}, data.db)
    ratio = payload["evaluate_ratio"]
    assert ratio["completion"] == {"partial": "1/2", "pending": "0/2", "completed": "2/2", "empty": "0/0"}[state]
    assert ratio["invite_stage"] == {"partial": "in_progress", "pending": "in_progress", "completed": "ended", "empty": "not_started"}[state]
    assert ratio["dimission_count"] == (0 if state == "empty" else 1)
    assert "SECRET" not in str(payload)
    assert all(person["name"] in {"冻结甲", "冻结乙"} for person in ratio["evaluated"] + ratio["pending"])
    if state == "partial":
        assert ratio["pending"] == [{"name": "冻结乙", "dimission": True}]
    if state in {"pending", "empty"}:
        assert payload["reviewers"] == []
    assert len(people_reads) == (0 if state == "empty" else 1)
    assert all("performance_project_member_snapshots.id = 7" in sql for sql in people_reads)


@pytest.mark.asyncio
async def test_filling_360_reference_uses_same_projection(management_member_data):
    data = management_member_data
    data.nodes[1].config["template"]["executor_role_code"] = "assessment.reviewer_360"
    relation = {"content_slot": "reference", "reference_kind": "node", "reference_value": "node-20"}
    template = {"content": [relation]}
    tabs = await data.routes._node_reference_tabs(data.tasks[-1], data.nodes[-1], data.project, "M6", data.db, template, ["node-20"])
    tab = tabs[0]
    assert tab["kind"] == "reviewer_360" and tab["expected_count"] == 3
    assert [entry["task_id"] for entry in tab["reviewers"]] == [2, 3]
    assert tab["form_schema"] == [] and tab["answers"] == {}
    assert "未提交秘密" not in str(tab) and "草稿秘密" not in str(tab)


@pytest.mark.asyncio
@pytest.mark.parametrize("source_task_id", [None, 1])
async def test_management_detail_360_stage_view_exposes_fill_or_remind_for_anonymous_node(management_member_data, monkeypatch, source_task_id):
    from unittest.mock import AsyncMock
    data = management_member_data
    data.nodes[1].config["template"]["executor_role_code"] = "assessment.reviewer_360"
    data.nodes[-1].config["template"]["content"].append({"content_slot": "reference", "reference_kind": "node", "reference_value": "node-20"})
    for index in (2, 3, 4):
        data.tasks[index - 1].submitted_at = None
        data.tasks[index - 1].status = "pending"
    # actor 是 360 任务的处理人：应显示「填写评估」
    for index in (2, 3, 4):
        data.tasks[index - 1].handler_ref = "ADMIN"
    data.routes.resolve_trusted_performance_actor = AsyncMock(return_value=SimpleNamespace(actor_ref="ADMIN", actor_type="PORTAL_USER"))
    from app.performance import member_reminders
    reminder = AsyncMock(return_value=False)
    monkeypatch.setattr(member_reminders, "can_remind_member", reminder)
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, source_task_id=source_task_id)
    stage = next(view for view in detail["stage_views"] if view["node_id"] == "node-20")
    assert stage["anonymous"] is True
    assert stage["can_fill"] is True and stage["reminder_target"] is None
    assert stage["can_remind"] is False
    assert stage["task_id"] == 4
    # actor 非处理人：应显示「催办」
    for index in (2, 3, 4):
        data.tasks[index - 1].handler_ref = "M4"
    reminder.return_value = True
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1, source_task_id=source_task_id)
    stage = next(view for view in detail["stage_views"] if view["node_id"] == "node-20")
    assert stage["can_fill"] is False
    assert stage["can_remind"] is True
    assert stage["reminder_target"] == "360°评估人"
    tab = next(tab for tab in detail["management_tabs"] if tab["node_id"] == "node-20")
    assert tab["can_remind"] is True and tab["task_id"] is None
    assert any(call.kwargs.get("target_kind") == "reviewer_360" and call.kwargs.get("source_task_id") == source_task_id for call in reminder.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("column_count", [1, 2])
async def test_management_list_dynamic_final_ratings_empty_page_and_sort_validation(management_member_data, monkeypatch, column_count):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    data = management_member_data
    schema = [{"id": "result", "fields": [{"id": f"grade-{i}", "label": f"指标{i}", "type": "rating", "options": [{"id": "a", "label": "优秀", "color": "#123456", "foreground": "#ffffff"}]} for i in range(column_count)]}]
    schema_loader = AsyncMock(return_value=schema)
    monkeypatch.setattr(data.routes, "_matrix_node_schema", schema_loader)
    data.nodes[1].config["template"]["content"] = [{"content_id": "result", "type": "rating", "items": [{"id": f"grade-{i}", "kind": "rating", "options": schema[0]["fields"][i]["options"]} for i in range(column_count)]}]
    for task in data.tasks:
        if task.node_snapshot_id == 20:
            task.answers = {f"grade-{i}": "a" for i in range(column_count)}
    data.tasks[-1].answers = {f"grade-{i}": "invalid" for i in range(column_count)}
    page = await data.routes.list_project_members(1, None, 1, 1, "rating:grade-0", "asc", context(), data.db)
    assert page.total == 2 and len(page.items) == 1
    assert len(page.rating_columns) == column_count
    assert schema_loader.await_count == 2
    assert len([query for query in data.db.queries if query.column_descriptions[0]["entity"] is data.routes.PerformanceProjectNodeSnapshot]) == 2
    first = page.items[0]
    assert first.root_review_id == first.id and first.project_id == 1 and first.can_view_detail
    assert first.ratings["rating:grade-0"].model_dump() == {"label": "优秀", "color": "#123456", "foreground": "#ffffff"}
    assert first.rating == ("优秀" if column_count == 1 else None)
    page = await data.routes.list_project_members(1, None, 99, 1, None, None, context(), data.db)
    assert page.items == [] and len(page.rating_columns) == column_count
    for task in data.tasks:
        if task.node_snapshot_id == 20:
            task.submitted_at = None
    items, _ = await data.routes._project_member_rows(data.project, None, None, None, None, context(), data.db)
    assert all(value is None for item in items for value in item.ratings.values())
    with pytest.raises(HTTPException) as error:
        await data.routes._project_member_rows(data.project, None, None, "rating:__dict__", "asc", context(), data.db)
    assert error.value.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("project_count", [2, 10])
async def test_completion_batch_query_count_does_not_scale_with_projects(monkeypatch, project_count):
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceProjectMemberSnapshot, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceResultOpening
    projects = [_pm_project(index, f"项目{index}", 1) for index in range(1, project_count + 1)]
    nodes = [SimpleNamespace(id=index, project_id=index, node_id="summary", name="工作总结", node_type="work_summary", config={}) for index in range(1, project_count + 1)]
    async def template(_db, _project, node):
        return {"node_type": node.node_type, "name": node.name}
    monkeypatch.setattr(routes, "_completion_node_template", template)
    class Db:
        def __init__(self):
            self.queries = []
        async def execute(self, query):
            self.queries.append(query)
            entity = query.column_descriptions[0]["entity"]
            values = ([(index, index * 10) for index in range(1, project_count + 1)] if entity is PerformanceProjectMemberSnapshot else
                nodes if entity is PerformanceProjectNodeSnapshot else [])
            assert entity in {PerformanceProjectMemberSnapshot, PerformanceProjectMember, PerformanceProjectNodeSnapshot, PerformanceNodeTask, PerformanceResultOpening}
            return SimpleNamespace(all=lambda: values, scalars=lambda: SimpleNamespace(all=lambda: values))
    db = Db()
    result = await routes._project_completion_nodes(projects, db)
    assert len(db.queries) == 5
    assert next(item for item in result if item["key"] == "work-summary")["configured"]


@pytest.mark.asyncio
async def test_cycle_member_endpoints_union_projects_and_keep_view_export_intersection(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from fastapi import HTTPException
    project_a = SimpleNamespace(id=11, name="A")
    project_b = SimpleNamespace(id=12, name="B")
    project_c = SimpleNamespace(id=13, name="C")
    cycle = SimpleNamespace(id=77)
    access = SimpleNamespace(cycles=[cycle], manage_projects=[(project_a, cycle), (project_b, cycle), (project_c, cycle)])
    row_a = routes.ProjectMemberResponse(id=101, root_review_id=101, project_id=11, employee_no="E1", display_name="张三", rating_columns=[{"key": "rating:a", "label": "项目评级"}], ratings={"rating:a": {"label": "优秀"}})
    row_b = routes.ProjectMemberResponse(id=102, root_review_id=102, project_id=12, employee_no="E2", display_name="李四", rating_columns=[{"key": "rating:b", "label": "阶段评级"}], ratings={"rating:b": {"label": "良好"}})
    monkeypatch.setattr(routes, "resolve_frontend_access", AsyncMock(return_value=access))
    calls = []
    async def scope(_context, project, _db, function):
        calls.append((project.id, function))
        if project.id == 13:
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
        if function == "performance.frontend.data-view":
            return {"E1", "E2"}
        return {"E2"} if project.id == 11 else None
    monkeypatch.setattr(routes, "_project_data_scope", scope)
    enriched = []
    async def rows(project, scope_value, keyword, sort_by, sort_order, _context, _db, *, employee_nos=None):
        assert sort_by is None and sort_order is None
        candidates = [row_a] if project.id == 11 else [row_b]
        selected = [row for row in candidates if (scope_value is None or row.employee_no in scope_value)
            and (employee_nos is None or row.employee_no in employee_nos)]
        enriched.extend(row.employee_no for row in selected)
        return (selected, [{"key": "rating:a", "label": "项目评级"}] if project.id == 11 else [{"key": "rating:b", "label": "阶段评级"}])
    monkeypatch.setattr(routes, "_project_member_rows", rows)
    from app.performance.member_columns_service import column_schema
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=column_schema([{"key": "rating:a", "label": "项目评级"}, {"key": "rating:b", "label": "阶段评级"}], [])))
    class Db:
        async def scalar(self, statement):
            sql = str(statement)
            assert "count(*)" in sql and "GROUP BY" in sql
            return 2
        async def execute(self, statement):
            if statement.column_descriptions[0]["entity"] is routes.PerformanceProjectMemberSnapshot:
                return SimpleNamespace(all=lambda: [])
            assert statement._limit_clause.value == 1 and statement._offset_clause.value == 0
            return SimpleNamespace(all=lambda: [(row_a, 11)])
    result = await routes.cycle_project_members(77, None, 1, 1, "name", "asc", context(), Db())
    assert enriched == ["E1"]
    assert result.total == 2 and [item.employee_no for item in result.items] == ["E1"]
    assert {column.key for column in result.rating_columns} == {"rating:a", "rating:b"}
    assert all(item.can_view_detail is False or item.project_id in {11, 12} for item in result.items)
    assert calls == [(11, "performance.frontend.data-view"), (12, "performance.frontend.data-view"), (13, "performance.frontend.data-view")]
    calls.clear()
    exported = await routes.export_cycle_project_members(77, None, "name", "asc", context(), Db())
    assert exported.total == 1 and exported.items[0].employee_no == "E2"
    assert calls == [(11, "performance.frontend.data-view"), (11, "performance.frontend.export-members"), (12, "performance.frontend.data-view"), (12, "performance.frontend.export-members"), (13, "performance.frontend.data-view")]


@pytest.mark.asyncio
async def test_cycle_member_endpoints_reject_unknown_full_cycle_sort_key(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    project = SimpleNamespace(id=11, name="A")
    cycle = SimpleNamespace(id=77)
    monkeypatch.setattr(routes, "resolve_frontend_access", AsyncMock(return_value=SimpleNamespace(cycles=[cycle], manage_projects=[(project, cycle)])))
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(return_value=None))
    monkeypatch.setattr(routes, "_project_member_rows", AsyncMock(return_value=([], [])))
    from app.performance.member_columns_service import column_schema
    monkeypatch.setattr(routes, "_management_member_schema", AsyncMock(return_value=column_schema([], [])))
    with pytest.raises(HTTPException) as error:
        await routes.cycle_project_members(77, None, 1, 50, "rating:missing", "asc", context(), object())
    assert error.value.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("timing,expected", [({"start_at": "2099-01-01T00:00:00Z"}, "not_started"), ({"end_at": "2020-01-01T00:00:00Z"}, "overdue")])
async def test_management_detail_task_status_uses_submission_and_window(management_member_data, timing, expected):
    data = management_member_data
    data.tasks[:] = [task for task in data.tasks if task.node_snapshot_id != 20]
    task = data.task(7, submitted=False)
    task.status = "completed"
    data.tasks.append(task)
    data.nodes[1].config["time"] = timing
    detail = await data.routes._project_member_detail(data.project, "E1", context(), data.db, 1)
    tab = next(tab for tab in detail["management_tabs"] if tab["node_id"] == "node-20")
    assert tab["status"] == expected
    assert tab["answers"] == {} and tab["form_schema"] == []


@pytest.mark.asyncio
async def test_management_member_api_root_and_dynamic_export_contract(management_member_data, monkeypatch):
    import httpx
    from fastapi import FastAPI
    from unittest.mock import AsyncMock
    data = management_member_data
    data.project.status = "DRAFT"
    app = FastAPI()
    app.include_router(data.routes.router, prefix="/api/v1")
    app.dependency_overrides[data.routes.get_session] = lambda: data.db
    app.dependency_overrides[data.routes.get_performance_access_context] = lambda: context()
    monkeypatch.setattr(data.routes, "_matrix_node_schema", AsyncMock(return_value=[{"id": "result", "fields": [{"id": "grade", "label": "最终评级", "type": "rating", "options": [{"id": "a", "label": "优秀"}]}]}]))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        detail_url = "/api/v1/performance/projects/1/members/E1/detail"
        response = await client.get(detail_url + "?root_review_id=1")
        assert response.status_code == 200, response.text
        assert response.json()["root_review_id"] == 1
        assert response.json()["default_active_tab"] == "management-node-30"
        assert (await client.get(detail_url + "?root_review_id=999")).status_code == 404
        assert (await client.get(detail_url + "?root_review_id=0")).status_code == 422
        response = await client.get("/api/v1/performance/projects/1/members/export?sort_by=rating:grade&sort_order=asc")
        assert response.status_code == 200, response.text
        body = response.json()
        assert isinstance(body["items"], list) and body["total"] == 2
        assert body["rating_columns"] == [{"key": "rating:grade", "label": "最终评级"}]
        assert all(item["rating_columns"] == body["rating_columns"] for item in body["items"])
        assert (await client.get("/api/v1/performance/projects/1/members?sort_by=rating:unknown")).status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("voluntary,submitted,expected", [
    (True, False, "ok"),
    (True, True, ("TASK_ALREADY_SUBMITTED", 409)),
    (False, False, ("TASK_NOT_VOLUNTARY", 409)),
])
async def test_360_giveup_route_branches(monkeypatch, voluntary, submitted, expected):
    """放弃评估路由：自愿+未提交成功撤销；已提交/非自愿拒绝。"""
    from datetime import UTC, datetime
    from fastapi import HTTPException
    from app.performance import review_360_feedback_router as feedback

    now = datetime.now(UTC)
    proj = project("STARTED")
    proj.id = 1
    proj.cycle_ref = "C1"
    node = SimpleNamespace(id=10, node_id="feedback", node_type="evaluation", config={"template": {"executor_role_code": "assessment.reviewer_360"}}, node_order=1)

    class FakeTask:
        def __init__(self):
            self.id = 101
            self.project_id = 1
            self.node_snapshot_id = 10
            self.task_kind = "evaluation"
            self.target_employee_no = "E1"
            self.handler_ref = "REVIEWER"
            self.submitted_at = now if submitted else None
            self.status = "completed" if submitted else "pending"
            self.revoked_at = None
            self.member_snapshot_id = 7
            self.source_type = "VOLUNTARY" if voluntary else "INVITE"

    task = FakeTask()
    db = SimpleNamespace(commit_count=0)
    # scalar：task 查询
    scalars = [task]
    async def fake_scalar(query):
        return scalars.pop(0) if scalars else None
    async def fake_commit():
        db.commit_count += 1
    added_events = []
    db.add = lambda record: added_events.append(record)

    async def fake_get_project(*a): return proj
    async def fake_locked_snapshot(*a): return SimpleNamespace(id=2)
    async def fake_actor(*a): return "REVIEWER"
    async def fake_nodes(*a): return [node]
    async def fake_eval_node(*a, **k): return node
    async def fake_latest(*a): return 7
    monkeypatch.setattr(feedback, "_get_project", fake_get_project)
    monkeypatch.setattr(feedback, "_locked_snapshot", fake_locked_snapshot)
    monkeypatch.setattr(feedback, "_resolve_cycle_member_employee", fake_actor)
    monkeypatch.setattr(feedback, "_project_nodes", fake_nodes)
    monkeypatch.setattr(feedback, "_evaluation_node", fake_eval_node)
    monkeypatch.setattr(feedback, "_latest_member_snapshot_id", fake_latest)
    db.scalar = fake_scalar
    db.commit = fake_commit

    if expected == "ok":
        result = await feedback.giveup_voluntary_evaluation(1, feedback.GiveUpPayload(task_id=101, node_id="feedback"), context=context(), db=db)
        assert result.task_id == 101
        assert task.revoked_at is not None
        assert db.commit_count == 1
    else:
        detail, status = expected
        with pytest.raises(HTTPException) as raised:
            await feedback.giveup_voluntary_evaluation(1, feedback.GiveUpPayload(task_id=101, node_id="feedback"), context=context(), db=db)
        assert (raised.value.status_code, raised.value.detail) == (status, detail)
        assert task.revoked_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize("backfill", [False, True])
async def test_calibration_deadline_extension_survives_backfill_validation_and_reopens_task(monkeypatch, backfill):
    from copy import deepcopy
    from datetime import UTC, datetime, timedelta
    from unittest.mock import AsyncMock
    from app.performance import projects_router
    from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot, PerformanceTemplateWorkflow

    now = datetime(2026, 11, 10, 12, tzinfo=UTC)
    old_window = {"start_at": (now - timedelta(days=2)).isoformat(), "end_at": (now - timedelta(days=1)).isoformat()}
    new_window = {**old_window, "end_at": (now + timedelta(days=1)).isoformat()}
    flow = {"node_settings": {"calibration-1": {"calibration": {"phases": [{"phase_id": "first", "rules": []}]}}}, "node_times": {"calibration-1": {"phase_times": {"first": old_window}}}}
    target = project("STARTED")
    target.settings = {"template_id": 77, "flow_settings": deepcopy(flow)}
    node = SimpleNamespace(id=10, node_id="calibration-1", node_type="calibration", config={"time": {"phase_times": {"first": old_window}}})
    task = SimpleNamespace(node_snapshot_id=10, task_kind="calibration", phase_id="first", available_at=_parse_time(old_window["start_at"]), due_at=_parse_time(old_window["end_at"]), submitted_at=now - timedelta(days=1, hours=1), answers={"result": "保留已提交结果"}, answer_version=3)
    workflow_nodes = [{"node_id": "calibration-1", "node_type": "calibration"}]
    if backfill:
        workflow_nodes.append({"node_id": "view", "node_type": "result_view", "name": "查看结果"})
    class Rows(list):
        def all(self):
            return list(self)
    class Db:
        def add(self, row):
            pass
        async def get(self, model, identity):
            return SimpleNamespace(nodes=workflow_nodes) if model is PerformanceTemplateWorkflow else None
        async def execute(self, query):
            model = query.column_descriptions[0]["entity"]
            return SimpleNamespace(scalars=lambda: Rows([node] if model is PerformanceProjectNodeSnapshot else [task] if model is PerformanceNodeTask else []))
        async def scalar(self, query):
            return SimpleNamespace(id=7, source_snapshot_id=8)
        async def flush(self):
            pass
        async def commit(self):
            pass
        async def refresh(self, row):
            pass
    service = PerformanceProjectService(Db())
    monkeypatch.setattr(service, "_validate_distribution_template_options", AsyncMock())
    monkeypatch.setattr(service, "_validate_manual_opening_policy", AsyncMock())
    from app.performance import project_service
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    monkeypatch.setattr(project_service, "datetime", Clock)
    monkeypatch.setattr(projects_router, "datetime", SimpleNamespace(now=lambda tz: now))
    assert projects_router._self_summary_state(task, *projects_router._task_window(task, node, target), False) == (False, False)
    updated = deepcopy(flow)
    updated["node_times"]["calibration-1"]["phase_times"]["first"] = new_window
    if backfill:
        updated["node_times"]["view"] = {"start_at": now.isoformat(), "end_at": (now + timedelta(days=2)).isoformat()}
    payload = {"flow_settings": deepcopy(updated)}
    await service.update_project(target, payload, actor_type="PORTAL_USER", actor_id=1)
    saved = target.settings["flow_settings"]["node_times"]["calibration-1"]
    assert saved["phase_times"]["first"] == new_window
    assert payload["flow_settings"] == updated
    assert task.due_at == _parse_time(new_window["end_at"])
    assert projects_router._task_window(task, node, target) == (_parse_time(new_window["start_at"]), _parse_time(new_window["end_at"]))
    assert projects_router._self_summary_state(task, *projects_router._task_window(task, node, target), False) == (True, True)
    assert task.answers == {"result": "保留已提交结果"} and task.answer_version == 3
    assert node.config["time"]["phase_times"]["first"] == old_window


@pytest.mark.asyncio
async def test_sync_node_task_times_updates_all_tasks_including_calibration_and_completed():
    from datetime import UTC, datetime
    from app.performance.project_service import PerformanceProjectService
    from app.performance.models import PerformanceNodeTask, PerformanceProjectNodeSnapshot

    now = datetime.now(UTC)
    eval_node = PerformanceProjectNodeSnapshot(id=1, project_id=1, node_id="review-360", node_type="evaluation", node_order=1, name="360评估", config={})
    calib_node = PerformanceProjectNodeSnapshot(id=2, project_id=1, node_id="calibration-1", node_type="calibration", node_order=2, name="校准", config={})
    review_node = PerformanceProjectNodeSnapshot(id=3, project_id=1, node_id="result-reconsideration", node_type="result_reconsideration", node_order=3, name="复议", config={})
    pending = PerformanceNodeTask(id=10, project_id=1, cycle_ref="cycle:1", member_snapshot_id=3, node_snapshot_id=1, target_employee_no="E1", handler_ref="H1", task_kind="evaluation", status="pending", available_at=now, due_at=now)
    completed = PerformanceNodeTask(id=11, project_id=1, cycle_ref="cycle:1", member_snapshot_id=3, node_snapshot_id=1, target_employee_no="E2", handler_ref="H2", task_kind="evaluation", status="completed", available_at=now, due_at=now, submitted_at=now)
    calib_task = PerformanceNodeTask(id=12, project_id=1, cycle_ref="cycle:1", member_snapshot_id=3, node_snapshot_id=2, target_employee_no="E3", handler_ref="C1", task_kind="calibration", phase_id="first", status="pending", available_at=now, due_at=now)
    review_task = PerformanceNodeTask(id=13, project_id=1, cycle_ref="cycle:1", member_snapshot_id=3, node_snapshot_id=3, target_employee_no="E4", handler_ref="H4", task_kind="result_reconsideration", phase_id="", status="pending", available_at=now, due_at=now)

    class Db:
        async def execute(self, query):
            text = str(query)
            if "FROM performance_project_node_snapshots" in text:
                rows = [eval_node, calib_node, review_node]
            elif "FROM performance_node_tasks" in text:
                params = query.compile().params
                rows = [task for task in (pending, completed, calib_task, review_task) if task.node_snapshot_id == params.get("node_snapshot_id_1")]
            else:
                rows = []
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: rows))

    node_times = {
        "review-360": {"start_at": "2026-09-20T00:00:00Z", "end_at": "2026-09-30T00:00:00Z"},
        "calibration-1": {"phase_times": {"first": {"start_at": "2026-09-21T00:00:00Z", "end_at": "2026-09-28T00:00:00Z"}}},
        "result-reconsideration": {"end_at": "2026-10-05T00:00:00Z", "appeal_deadline": "2026-10-04T00:00:00Z"},
    }
    await PerformanceProjectService(Db())._sync_node_task_times(SimpleNamespace(id=1), node_times)
    from datetime import datetime as _dt
    assert pending.available_at == _dt.fromisoformat("2026-09-20T00:00:00Z")
    assert pending.due_at == _dt.fromisoformat("2026-09-30T00:00:00Z")
    assert completed.available_at == _dt.fromisoformat("2026-09-20T00:00:00Z")
    assert completed.due_at == _dt.fromisoformat("2026-09-30T00:00:00Z")
    assert calib_task.available_at == _dt.fromisoformat("2026-09-21T00:00:00Z")
    assert calib_task.due_at == _dt.fromisoformat("2026-09-28T00:00:00Z")
    assert review_task.available_at == now
    assert review_task.due_at == _dt.fromisoformat("2026-10-05T00:00:00Z")


@pytest.mark.asyncio
async def test_management_member_reminder_preview_returns_bot_card_fields(management_member_data, monkeypatch):
    from app.performance import member_reminders
    from unittest.mock import AsyncMock
    data = management_member_data
    target = next(task for task in data.tasks if task.id == 4)
    resolver = AsyncMock(return_value=(None, None, None, None, {}, [(target, data.nodes[1], ["M4"], {"M4"})]))
    monkeypatch.setattr(member_reminders, "_member_tasks", resolver)
    preview = await data.routes.project_member_reminder_preview(1, "E1", "node-20", 4, context(), data.db)
    assert resolver.await_args.args[-3:] == (None, "node-20", 4)
    assert preview["title"] == "绩效任务提醒"
    assert "为@员工1完成环节20" in preview["description"]
    assert preview["stage_label"] == "环节20"
    assert preview["cycle_name"] == "测试周期"
    assert preview["cycle_start_at"] == "2026-01-01T00:00:00+00:00"
    assert preview["cycle_end_at"] == "2026-12-31T00:00:00+00:00"
    assert preview["reminder_name"] == context().display_name
    assert preview["stage_type"] == "环节20"


@pytest.mark.asyncio
async def test_management_member_reminder_preview_denies_self_or_missing_target(management_member_data):
    from fastapi import HTTPException
    data = management_member_data
    # task(4) 是 node-20 的未提交 pending 任务，预览必须能取到；node-10 的 task(1) 已提交 → 无 reminder_target → 404
    with pytest.raises(HTTPException) as error:
        await data.routes.project_member_reminder_preview(1, "E1", "node-10", 1, context(), data.db)
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_management_member_remind_forwards_to_shared_sender(management_member_data, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import models as pm_models, member_reminders
    data = management_member_data
    data.project.status = "STARTED"
    task = data.task(4, submitted=False)
    resolver = AsyncMock(return_value=(SimpleNamespace(actor_ref="ADMIN", actor_type="PORTAL_USER"), None, None, None, {}, [(task, data.nodes[1], ["M4"], {"M4"})]))
    monkeypatch.setattr(member_reminders, "_member_tasks", resolver)
    sending = AsyncMock(return_value=(True, None))
    monkeypatch.setattr(data.routes, "_task_handlers", AsyncMock(return_value=["M4"]))
    monkeypatch.setattr(data.routes, "_send_performance_task_reminder", sending)
    monkeypatch.setattr(data.routes, "_can_manage_project_like_overview", AsyncMock(return_value=True))
    monkeypatch.setattr(data.routes, "resolve_trusted_performance_actor", AsyncMock(return_value=SimpleNamespace(actor_ref="ADMIN", actor_type="PORTAL_USER", actor_id=1)))
    audit = SimpleNamespace(append_event=lambda _input: None)
    monkeypatch.setattr(data.routes, "PerformanceAuditService", lambda _db: audit)
    class Db:
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        async def get(self, model, key):
            return data.project if model is pm_models.PerformanceProject else None
        async def commit(self): pass
    result = await data.routes.project_member_remind(1, "E1", SimpleNamespace(node_id="node-20", task_id=4), context(), Db())
    assert result["delivery_status"] == "success"
    assert result["accepted_task_ids"] == [4]
    sending.assert_awaited_once()
    sent = sending.call_args.args[0]
    assert sent.id == 4 and sent.target_employee_no == "E1"


@pytest.mark.asyncio
async def test_delegation_roles_follow_frozen_config_and_matching_handler(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    member = SimpleNamespace(employee_no="E1", direct_supervisor_employee_no="BOTH", hrbp_employee_no="BOTH")
    roles = [{"type": "REAL_LINE_MANAGER", "levels": ["DIRECT_MANAGER"]}, {"type": "HRBP"},
             {"type": "SPECIFIED_PERSON", "people": [{"employee_no": "BOTH", "display_name": "重叠处理人"}, {"employee_no": "P1", "display_name": "指定处理人"}]},
             {"type": "DEPARTMENT_HEAD", "levels": ["CURRENT_DEPARTMENT"]}]
    node = SimpleNamespace(node_id="appeal", node_type="result_reconsideration", name="复议", config={"template": {"executor_config": {"mode": "MULTI_ROLE", "roles": roles}}})
    stages = {10: {"key": "result-reconsideration", "label": "结果复议处理", "node": node}}
    tasks = [SimpleNamespace(id=index, node_snapshot_id=10, handler_ref=handler, revoked_at=None) for index, handler in enumerate(["BOTH", "P1", "OUTSIDE"], 1)]
    monkeypatch.setattr(routes, "_authorize_task_delegation", AsyncMock(return_value=True))
    options = await routes._member_task_options(member, tasks, stages, {}, None, project("STARTED"), context(), "ADMIN", object())
    assert [(item.task_id, item.role_key) for item in options] == [(1, "DIRECT_SUPERVISOR"), (1, "HRBP"), (1, "SPECIFIED_PERSON"), (2, "SPECIFIED_PERSON")]
    assert all(item.stage_id == "appeal" for item in options)
    roles[:] = [{"type": "SPECIFIED_PERSON", "people": [{"employee_no": "P1", "display_name": "指定处理人"}]}]
    options = await routes._member_task_options(member, tasks, stages, {}, None, project("STARTED"), context(), "ADMIN", object())
    assert [(item.task_id, item.role_key) for item in options] == [(2, "SPECIFIED_PERSON")]
    roles[:] = [{"type": "REAL_LINE_MANAGER", "levels": ["LEVEL_1_MANAGER"]}]
    options = await routes._member_task_options(member, tasks, stages, {}, None, project("STARTED"), context(), "ADMIN", object())
    assert options == []


@pytest.mark.asyncio
async def test_delegation_stage_ids_distinguish_nodes_and_group_same_template_across_projects(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    monkeypatch.setattr(routes, "_authorize_task_delegation", AsyncMock(return_value=True))
    member = SimpleNamespace(direct_supervisor_employee_no="M1", hrbp_employee_no=None)
    all_options = []
    for project_id, node_ids in [(1, ["review-one", "review-two"]), (2, ["review-one"])]:
        target = SimpleNamespace(id=project_id)
        nodes = [SimpleNamespace(id=project_id * 10 + index, node_id=node_id, node_type="evaluation", name="相同中文名", config={"template": {"executor_role_code": "assessment.line_manager", "executor_types": ["DIRECT_MANAGER"]}}) for index, node_id in enumerate(node_ids)]
        stages = await routes._delegatable_stages(object(), target, nodes)
        tasks = [SimpleNamespace(id=node.id, node_snapshot_id=node.id, handler_ref="M1") for node in nodes]
        all_options.extend(await routes._member_task_options(member, tasks, stages, {}, None, target, context(), "ADMIN", object()))
    assert [option.stage_key for option in all_options] == ["manager-review"] * 3
    assert [option.stage_id for option in all_options] == ["review-one", "review-two", "review-one"]
    assert routes.ProjectMemberTaskOption(task_id=1, stage_key="manager-review", stage_label="评估", handler_ref="M1").stage_id is None


@pytest.mark.asyncio
async def test_delegation_completed_and_not_started_tasks_remain_delegatable_but_revoked_does_not(monkeypatch):
    from app.performance import projects_router as routes
    from unittest.mock import AsyncMock
    monkeypatch.setattr(routes, "_task_management_scope", AsyncMock(return_value=None))
    node = SimpleNamespace(node_type="evaluation")
    for values in [{"status": "completed"}, {"submitted_at": "2026-01-01"}, {"available_at": "2099-01-01"}]:
        task = SimpleNamespace(id=1, handler_ref="M1", target_employee_no="E1", **values)
        assert await routes._authorize_task_delegation(task, node, project("STARTED"), context(), "M1", object(), {})
    revoked = SimpleNamespace(id=1, handler_ref="M1", target_employee_no="E1", revoked_at="2026-01-01")
    assert not await routes._authorize_task_delegation(revoked, node, project("STARTED"), context(), "M1", object(), {})
    calibration = SimpleNamespace(project_id=1, node_type="calibration", config={"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "M1", "employee_no": "E1", "allow_authorize": True}]}]}})
    task = SimpleNamespace(id=1, project_id=1, task_kind="calibration", phase_id="p1", handler_ref="M1", target_employee_no="E1", status="completed")
    assert await routes._authorize_task_delegation(task, calibration, project("STARTED"), context(), "M1", object(), {})


@pytest.fixture
def task_delegation_backend(monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from app.performance import models
    task = models.PerformanceNodeTask(id=7, project_id=3, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=5, target_employee_no="E1", handler_ref="ORIGINAL", task_kind="evaluation", status="pending", answer_version=4, answers={"field": "history"}, draft_answers={"field": "draft"})
    task2 = models.PerformanceNodeTask(id=9, project_id=3, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=5, target_employee_no="E1", handler_ref="ORIGINAL", task_kind="evaluation", status="pending", answer_version=4, answers={"field": "history"}, draft_answers={"field": "draft"})
    node = models.PerformanceProjectNodeSnapshot(id=5, project_id=3, node_id="review", node_type="evaluation", name="评估", config={"template": {"executor_role_code": "assessment.line_manager"}})
    target = SimpleNamespace(id=3, cycle_ref="C1", status="STARTED", settings={}, name="测试项目")
    recipient = SimpleNamespace(employee_no="RECIPIENT", display_name="被授权人", employment_status="在职", direct_supervisor_employee_no="ORIGINAL")
    identity = SimpleNamespace(actor_ref="ORIGINAL", actor_type="EMPLOYEE")
    monkeypatch.setattr(routes, "resolve_trusted_performance_actor", AsyncMock(side_effect=lambda *args, **kwargs: identity))
    scope = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "_task_management_scope", scope)
    notices = AsyncMock(return_value=SimpleNamespace(errors=[], status="success"))
    monkeypatch.setattr(routes, "send_notification", notices)
    class Db:
        def __init__(self):
            self.records = []
            self.events = []
            self.commits = 0
        async def execute(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            active = [record for record in self.records if record.status == "ACTIVE"]
            if entity is models.PerformanceNodeTaskAuthorization and len(statement.column_descriptions) == 1:
                task_id = statement.compile().params["task_id_1"]
                active = [record for record in active if record.task_id == task_id]
            return SimpleNamespace(first=lambda: (task, node, target), scalars=lambda: SimpleNamespace(all=lambda: active if entity is models.PerformanceNodeTaskAuthorization else [recipient]), all=lambda: [(task, node, target), (task2, node, target)])
        async def scalar(self, statement):
            entity = statement.column_descriptions[0]["entity"]
            if entity is models.PerformanceProject: return target
            if entity is models.PerformanceAuthorizationSnapshotPerson: return recipient
            if entity is routes.User: return SimpleNamespace(id=1, feishu_user_id="open-id")
            if entity is models.PerformanceNodeTaskAuthorization:
                params = statement.compile().params.values()
                if "batch_id" in params:
                    return next((record.id for record in self.records if record.status == "REVOKED"
                                 and record.authorization_settings.get("batch_id") in params), None)
                sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
                return next((record for record in self.records
                             if f"performance_node_task_authorizations.task_id = {record.task_id}" in sql
                             and f"performance_node_task_authorizations.grantor_employee_no = '{record.grantor_employee_no}'" in sql
                             and f"performance_node_task_authorizations.authorization_type = '{record.authorization_type}'" in sql
                             and (record.authorization_settings or {}).get("idempotency_key")
                             and record.authorization_settings["idempotency_key"] in params), None)
            return 10
        async def get(self, model, key):
            if model is models.PerformanceProject: return target
            if model is models.PerformanceOtherSetting: return None
            return SimpleNamespace(source_snapshot_id=20)
        async def refresh(self, *args, **kwargs): pass
        def add(self, row):
            if isinstance(row, models.PerformanceNodeTaskAuthorization): self.records.append(row)
            else: self.events.append(row)
        async def flush(self):
            for index, record in enumerate(self.records, 1): record.id = index
        async def commit(self): self.commits += 1
    return SimpleNamespace(routes=routes, models=models, task=task, node=node, project=target, recipient=recipient, identity=identity, db=Db(), scope=scope, notices=notices)


@pytest.mark.asyncio
@pytest.mark.parametrize("rule_id", ["allowed", "disabled", "missing"])
async def test_calibration_split_rule_submission_does_not_borrow_other_rule(task_delegation_backend, rule_id):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.task.task_kind = data.node.node_type = "calibration"
    data.task.phase_id = "p1"
    data.node.config = {"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1",
        "assignments": [{"handler_ref": "ORIGINAL", "employee_no": "E1", "allow_authorize": True, "source_rule_ids": ["allowed", "disabled"]}],
        "rule_sources": [{"rule_id": identity, "rule": {"scope": "PROJECT_ALL", "allow_authorize": allow}} for identity, allow in [("allowed", True), ("disabled", False)]],
    } ]}}
    payload = data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", source_rule_id=rule_id)
    if rule_id == "allowed":
        await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
        assert data.db.records[0].authorization_settings["source_rule_id"] == "allowed"
    else:
        with pytest.raises(HTTPException) as error:
            await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
        assert (error.value.status_code, error.value.detail) == (403, "TASK_AUTHORIZATION_FORBIDDEN")
        assert data.db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["valid", "disabled", "wrong_task", "revoked", "transfer", "missing", "outside"])
async def test_calibration_f04_explicit_source_guards_and_inherits_readonly(task_delegation_backend, case):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.task.task_kind = data.node.node_type = "calibration"
    data.task.phase_id = "p1"
    data.node.config = {"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "ORIGINAL", "employee_no": "E1", "allow_authorize": False}]}]}}
    parent = data.models.PerformanceNodeTaskAuthorization(id=1, task_id=9 if case == "wrong_task" else 7, project_id=3, cycle_ref="C1", authorization_type="TRANSFER" if case == "transfer" else "AUTHORIZE", grantor_employee_no="ORIGINAL", recipient_employee_no="FIRST", read_only=True, status="REVOKED" if case == "revoked" else "ACTIVE", authorization_settings={"allow_reauthorize": case != "disabled"})
    if case != "missing":
        data.db.records.append(parent)
    if case == "outside":
        data.scope.return_value = {"OTHER"}
    payload = data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", source_authorization_id=1, idempotency_key="f04-source")
    if case != "valid":
        with pytest.raises(HTTPException) as error:
            await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
        assert (error.value.status_code, error.value.detail) == (403, "TASK_AUTHORIZATION_FORBIDDEN")
        assert data.db.commits == 0 and not data.db.events
        return
    result = await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    child = data.db.records[-1]
    assert result["read_only"] is True and child.authorization_settings["parent_authorization_id"] == 1
    assert "source_authorization_id" not in child.authorization_settings
    retry = await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    assert retry["idempotent"] is True and len(data.db.records) == 2 and data.db.commits == 1
    parent.authorization_settings = {"allow_reauthorize": False}
    with pytest.raises(HTTPException) as disabled_retry:
        await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    assert disabled_retry.value.detail == "TASK_AUTHORIZATION_FORBIDDEN"


@pytest.mark.asyncio
async def test_calibration_f04_rejects_recipient_who_is_reviewee(task_delegation_backend):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.task.task_kind = data.node.node_type = "calibration"
    data.task.phase_id = "p1"
    data.node.config = {"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "ORIGINAL", "employee_no": "E1", "allow_authorize": True}]}]}}
    data.recipient.employee_no = "E1"
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="E1"), context(), data.db)
    assert (error.value.status_code, error.value.detail) == (422, "TASK_AUTHORIZATION_RECIPIENT_INVALID")
    assert data.db.commits == 0 and not data.db.records


@pytest.mark.asyncio
@pytest.mark.parametrize("allow_reauthorize", [False, True])
async def test_calibration_f04_allows_none_without_changing_parent_distribution(task_delegation_backend, allow_reauthorize):
    from copy import deepcopy
    data = task_delegation_backend
    data.task.task_kind = data.node.node_type = "calibration"
    data.task.phase_id = "p1"
    data.node.config = {"calibration": {"role_code": "assessment.calibrator", "phases": [{"phase_id": "p1", "assignments": [{"handler_ref": "ORIGINAL", "employee_no": "E1", "allow_authorize": True}]}]}}
    data.project.settings = {"flow_settings": {"node_settings": {"review": {"calibration": {"force_distribution_enabled": True}}}}}
    original_settings = deepcopy(data.project.settings)
    original_config = deepcopy(data.node.config)
    result = await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", distribution_mode="NONE", allow_reauthorize=allow_reauthorize), context(), data.db)
    assert result["status"] == "ACTIVE" and data.db.commits == 1
    assert data.db.records[0].authorization_settings["distribution_mode"] == "NONE"
    assert data.db.records[0].authorization_settings["allow_reauthorize"] is allow_reauthorize
    assert data.project.settings == original_settings and data.node.config == original_config
    assert data.task.calibration_completed_at is None


def test_calibration_f04_source_id_validation():
    from pydantic import ValidationError
    from app.performance.projects_router import PerformanceTaskAuthorizationPayload
    for identity in (0, -1):
        with pytest.raises(ValidationError):
            PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="R", source_authorization_id=identity)


@pytest.mark.asyncio
@pytest.mark.parametrize("action,handlers,title,verb", [("AUTHORIZE", {"ORIGINAL", "RECIPIENT"}, "绩效任务授权通知", "已授权"), ("TRANSFER", {"RECIPIENT"}, "绩效任务转交通知", "已转交")])
async def test_delegation_empty_reason_effective_handlers_and_operation_notice(task_delegation_backend, action, handlers, title, verb):
    data = task_delegation_backend
    result = await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action=action, recipient_employee_no="RECIPIENT", notify_original=True), context(), data.db)
    assert result["notification_status"] == "success"
    assert await data.routes._task_handlers(data.db, data.task) == handlers
    assert data.db.records[0].reason == ""
    assert data.task.handler_ref == "ORIGINAL" and data.task.answers == {"field": "history"} and data.task.draft_answers == {"field": "draft"} and data.task.answer_version == 4
    assert data.db.commits == 1 and len(data.db.events) == 1
    message = data.notices.await_args.args[0].message
    assert message.title_template == title and verb in message.content_template


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["AUTHORIZE", "TRANSFER"])
async def test_delegation_batch_revoke_is_scoped_and_preserves_task_history(task_delegation_backend, monkeypatch, action):
    from fastapi import HTTPException
    from uuid import UUID
    from sqlalchemy.dialects import postgresql

    fixture = task_delegation_backend
    routes, db, task, project, node = fixture.routes, fixture.db, fixture.task, fixture.project, fixture.node
    task2 = fixture.models.PerformanceNodeTask(id=9, project_id=3, cycle_ref="C1", member_snapshot_id=10, node_snapshot_id=5,
                                              target_employee_no="E2", handler_ref="ORIGINAL", task_kind="evaluation", status="pending", answer_version=6)
    tasks = {task.id: task, task2.id: task2}
    async def delegation_row(_db, _project_id, task_id, **_kwargs): return tasks[task_id], node, project, False
    monkeypatch.setattr(routes, "_delegation_task_row", delegation_row)
    original_execute, original_scalar = db.execute, db.scalar
    async def execute(statement):
        if len(statement.column_descriptions) == 4:
            if statement.column_descriptions[0]["entity"] is fixture.models.PerformanceNodeTaskAuthorization:
                sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
                assert batch_id in sql and "FOR UPDATE OF performance_node_task_authorizations" in sql
                return SimpleNamespace(all=lambda: [(record, tasks[record.task_id], node, project) for record in db.records])
            return SimpleNamespace(first=lambda: (task, node, project, db.records[0]))
        return await original_execute(statement)
    async def scalar(statement):
        if statement.column_descriptions[0]["entity"] is routes.PerformanceCycle:
            return SimpleNamespace(cycle_ref="C1")
        return await original_scalar(statement)
    db.execute, db.scalar = execute, scalar
    payload = routes.PerformanceTaskAuthorizationPayload(action=action, recipient_employee_no="RECIPIENT", batch_key="one-operation", idempotency_key="task-7")
    payload2 = payload.model_copy(update={"idempotency_key": "task-9"})
    manager = context("performance.projects.manage")
    first = await routes.create_task_delegation(3, 7, payload, manager, db)
    second = await routes.create_task_delegation(3, 9, payload2, manager, db)
    batch_id = first["batch_id"]
    assert batch_id == second["batch_id"] == db.records[0].authorization_settings["batch_id"]
    assert all(event.after_state["batch_id"] == batch_id for event in db.events)
    with pytest.raises(HTTPException, match="TASK_AUTHORIZATION_BATCH_REVOKE_REQUIRED"):
        await routes.revoke_task_delegation(3, 7, first["id"], manager, db)
    fixture.scope.return_value = {"E1"}
    with pytest.raises(HTTPException) as denied:
        await routes.revoke_project_authorization_batch(UUID(batch_id), 1, manager, db)
    assert (denied.value.status_code, denied.value.detail) == (403, "TASK_AUTHORIZATION_REVOKE_FORBIDDEN")
    assert db.commits == len(db.events) == 2
    assert [record.status for record in db.records] == ["ACTIVE", "ACTIVE"]
    fixture.scope.return_value = None
    assert await routes.revoke_project_authorization_batch(UUID(batch_id), 1, manager, db) == {"id": batch_id, "status": "REVOKED"}
    assert db.commits == 3 and len(db.events) == 4
    assert {record.status for record in db.records} == {"REVOKED"}
    assert db.records[0].revoked_at == db.records[1].revoked_at
    assert task.answers == {"field": "history"} and task.draft_answers == {"field": "draft"} and task.answer_version == 4
    assert task2.handler_ref == "ORIGINAL" and task2.answer_version == 6
    with pytest.raises(HTTPException, match="TASK_AUTHORIZATION_NOT_ACTIVE"):
        await routes.revoke_project_authorization_batch(UUID(batch_id), 1, manager, db)
    fixture.scope.return_value = set()
    with pytest.raises(HTTPException, match="TASK_AUTHORIZATION_REVOKE_FORBIDDEN"):
        await routes.revoke_project_authorization_batch(UUID(batch_id), 1, manager, db)
    fixture.scope.return_value = None
    retry = await routes.create_task_delegation(3, 7, payload, manager, db)
    assert retry["idempotent"] and retry["batch_id"] == batch_id and retry["status"] == "REVOKED"
    with pytest.raises(HTTPException, match="TASK_AUTHORIZATION_BATCH_REVOKED"):
        await routes.create_task_delegation(3, 7, payload.model_copy(update={"idempotency_key": "new-task-7"}), manager, db)
    assert db.commits == 3 and len(db.events) == 4
    fixture.notices.assert_not_awaited()


@pytest.mark.asyncio
async def test_delegation_candidates_and_write_reject_same_out_of_scope_recipient(task_delegation_backend):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.scope.return_value = {"E1"}
    assert await data.routes.task_delegation_candidates(3, 7, context(), data.db) == []
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", reason=""), context(), data.db)
    assert (error.value.status_code, error.value.detail) == (403, "TASK_AUTHORIZATION_RECIPIENT_OUTSIDE_SCOPE")
    assert not data.db.records and not data.db.events and data.db.commits == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["AUTHORIZE", "TRANSFER"])
async def test_evaluation_delegation_candidates_and_write_reject_reviewee(task_delegation_backend, action):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.recipient.employee_no = data.task.target_employee_no
    assert await data.routes.task_delegation_candidates(3, 7, context(), data.db) == []
    batch = await data.routes.delegation_candidates_batch(
        data.routes.DelegationCandidatesBatchPayload(project_id=3, task_ids=[7, 9]), context(), data.db,
    )
    assert len(batch) == 2 and all(record["candidates"] == [] for record in batch)
    payload = data.routes.PerformanceTaskAuthorizationPayload(action=action, recipient_employee_no=data.recipient.employee_no, notify_original=True)
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    assert (error.value.status_code, error.value.detail) == (422, "TASK_AUTHORIZATION_RECIPIENT_INVALID")
    assert not data.db.records and not data.db.events and data.db.commits == 0
    data.notices.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("employment_status", ["离职", "已离职"])
async def test_delegation_candidates_and_write_reject_inactive_recipient(task_delegation_backend, employment_status):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.recipient.employment_status = employment_status
    assert await data.routes.task_delegation_candidates(3, 7, context(), data.db) == []
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="TRANSFER", recipient_employee_no="RECIPIENT"), context(), data.db)
    assert (error.value.status_code, error.value.detail) == (422, "TASK_AUTHORIZATION_RECIPIENT_INVALID")
    assert not data.db.records


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["AUTHORIZE", "TRANSFER"])
async def test_reconsideration_effective_delegate_reads_and_submits_real_task(task_delegation_backend, monkeypatch, action):
    from fastapi import HTTPException
    from unittest.mock import AsyncMock
    from app.performance import reconsideration_service
    data = task_delegation_backend
    data.task.task_kind = data.node.node_type = "result_reconsideration"
    template = {"content": [{"content_id": "recon", "type": "work_summary", "name": "复议反馈", "items": [{"id": "feedback", "label": "反馈说明", "settings": {"required": True}}]}]}
    data.node.config = {"template": template}
    monkeypatch.setattr(reconsideration_service, "reconsideration_for_task", AsyncMock(return_value=SimpleNamespace(id=1, version=1, result_snapshot={"schema_version": 1, "source_result": {}, "form_schema": [], "answers": {}})))
    monkeypatch.setattr(reconsideration_service, "reconsideration_tasks", AsyncMock(return_value=[data.task]))
    monkeypatch.setattr(data.routes, "_self_summary_template", AsyncMock(return_value=template))
    monkeypatch.setattr(data.routes, "_sync_automatic_openings", AsyncMock())
    await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action=action, recipient_employee_no="RECIPIENT"), context(), data.db)
    data.identity.actor_ref = "RECIPIENT"
    task, node = await data.routes._self_summary_task(7, context(), data.db, "evaluation")
    assert task is data.task and node is data.node
    if action == "TRANSFER":
        data.identity.actor_ref = "ORIGINAL"
        with pytest.raises(HTTPException) as error:
            await data.routes._self_summary_task(7, context(), data.db, "evaluation")
        assert error.value.status_code == 404
        data.identity.actor_ref = "RECIPIENT"
    result = await data.routes._save_self_summary(7, data.routes.SelfSummaryAnswersPayload(answers={"feedback": "<p>已复核</p>", "keep_result": "keep"}, version=4), True, context(), data.db, "evaluation")
    assert result["version"] == 5 and data.task.status == "completed"
    assert "feedback" not in data.task.answers and data.task.answers["keep_result"] == "keep"
    assert data.task.handler_ref == "ORIGINAL"
    assert data.db.events[-1].actor_ref == "RECIPIENT"


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["AUTHORIZE", "TRANSFER"])
async def test_delegation_create_ignores_completed_and_node_time_but_keeps_task_history(task_delegation_backend, action):
    from datetime import UTC, datetime
    data = task_delegation_backend
    data.task.status = "completed"
    data.task.submitted_at = datetime(2026, 1, 2, tzinfo=UTC)
    data.task.completed_at = datetime(2026, 1, 2, tzinfo=UTC)
    data.task.available_at = datetime(2099, 1, 1, tzinfo=UTC)
    before = (data.task.status, data.task.submitted_at, data.task.completed_at, dict(data.task.answers))
    result = await data.routes.create_task_delegation(
        3,
        7,
        data.routes.PerformanceTaskAuthorizationPayload(action=action, recipient_employee_no="RECIPIENT"),
        context(),
        data.db,
    )
    assert result["status"] == "ACTIVE" and not data.db.records[0].read_only
    assert (data.task.status, data.task.submitted_at, data.task.completed_at, data.task.answers) == before


@pytest.mark.asyncio
async def test_delegation_transfer_replaces_previous_authorizations(task_delegation_backend):
    data = task_delegation_backend
    await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT"), context(), data.db)
    assert await data.routes._task_handlers(data.db, data.task) == {"ORIGINAL", "RECIPIENT"}
    data.recipient.employee_no = "TRANSFERRED"
    await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="TRANSFER", recipient_employee_no="TRANSFERRED", reason="  "), context(), data.db)
    assert [record.status for record in data.db.records] == ["REPLACED", "ACTIVE"]
    assert data.db.records[1].reason == ""
    assert await data.routes._task_handlers(data.db, data.task) == {"TRANSFERRED"}
    assert data.task.handler_ref == "ORIGINAL" and data.task.answers == {"field": "history"}


@pytest.mark.asyncio
async def test_delegation_reconsideration_fallback_only_when_configured_roles_unresolved(monkeypatch):
    from app.performance import projects_router as routes
    from unittest.mock import AsyncMock
    member = SimpleNamespace(snapshot_id=1, employee_no="E1", direct_supervisor_employee_no=None, hrbp_employee_no=None)
    target = SimpleNamespace(settings={"flow_settings": {"node_settings": {"appeal": {"result_reconsideration": {"handler_employee_nos": ["F1"]}}}}})
    node = SimpleNamespace(node_type="result_reconsideration", node_id="appeal", name="复议", config={"template": {"executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]}}})
    task = SimpleNamespace(id=1, node_snapshot_id=10, handler_ref="F1", status="pending")
    stages = {10: {"key": "result-reconsideration", "label": "复议", "node": node}}
    monkeypatch.setattr(routes, "_authorize_task_delegation", AsyncMock(return_value=True))
    class Db:
        async def get(self, *args): return SimpleNamespace(source_snapshot_id=20)
        async def execute(self, *args): return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [SimpleNamespace(employee_no="F1")]))
    options = await routes._member_task_options(member, [task], stages, {}, None, target, context(), "ADMIN", Db())
    assert [option.role_key for option in options] == ["SPECIFIED_PERSON"]
    member.hrbp_employee_no = "H1"
    assert await routes._member_task_options(member, [task], stages, {}, None, target, context(), "ADMIN", Db()) == []


@pytest.mark.asyncio
async def test_delegation_task_map_omits_revoked_and_allows_completed(monkeypatch):
    from app.performance import projects_router as routes
    from unittest.mock import AsyncMock
    member = SimpleNamespace(direct_supervisor_employee_no="M1", hrbp_employee_no=None)
    node = SimpleNamespace(node_type="evaluation", node_id="manager", config={"template": {"executor_role_code": "assessment.line_manager"}})
    stages = {10: {"key": "manager-review", "label": "评估", "node": node}}
    tasks = [SimpleNamespace(id=1, node_snapshot_id=10, handler_ref="M1", status="completed"), SimpleNamespace(id=2, node_snapshot_id=10, handler_ref="M1", revoked_at="2026-01-01")]
    authorize = AsyncMock(return_value=True)
    monkeypatch.setattr(routes, "_authorize_task_delegation", authorize)
    options = await routes._member_task_options(member, tasks, stages, {}, None, project("STARTED"), context(), "ADMIN", object())
    assert len(options) == 1 and options[0].task_id == 1 and options[0].can_authorize
    authorize.assert_awaited_once()


@pytest.mark.asyncio
async def test_delegation_recipient_scope_preserves_identity_denial(task_delegation_backend):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.scope.side_effect = HTTPException(403, "PROJECT_ADMIN_IDENTITY_AMBIGUOUS")
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT"), context(), data.db)
    assert error.value.detail == "PROJECT_ADMIN_IDENTITY_AMBIGUOUS"
    assert not data.db.records


@pytest.mark.asyncio
async def test_delegation_candidates_batch_returns_intersection_for_both_tasks(task_delegation_backend):
    data = task_delegation_backend
    data.recipient.employee_no = "CANDIDATE"
    result = await data.routes.delegation_candidates_batch(data.routes.DelegationCandidatesBatchPayload(project_id=3, task_ids=[7, 9]), context(), data.db)
    assert [{"project_id": row["project_id"], "task_id": row["task_id"], "candidates": [person["employee_no"] for person in row["candidates"]]} for row in result] == [
        {"project_id": 3, "task_id": 7, "candidates": ["CANDIDATE"]},
        {"project_id": 3, "task_id": 9, "candidates": ["CANDIDATE"]},
    ]


@pytest.mark.asyncio
async def test_delegation_candidates_batch_empty_ids_returns_no_rows(task_delegation_backend):
    data = task_delegation_backend
    assert await data.routes.delegation_candidates_batch(data.routes.DelegationCandidatesBatchPayload(project_id=3, task_ids=[]), context(), data.db) == []


@pytest.mark.asyncio
async def test_task_delegation_idempotency_key_returns_existing_without_new_record(task_delegation_backend):
    data = task_delegation_backend
    first = await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", reason="", idempotency_key="idem-1"), context(), data.db)
    assert first["idempotent"] is not True and first["status"] == "ACTIVE" and first["id"] == 1
    second = await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", reason="", idempotency_key="idem-1"), context(), data.db)
    assert second["idempotent"] is True and second["id"] == 1
    assert len(data.db.records) == 1 and len(data.db.events) == 1 and data.db.commits == 1
    other = await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="TRANSFER", recipient_employee_no="RECIPIENT", reason="", idempotency_key="idem-2"), context(), data.db)
    assert other["idempotent"] is not True and other["id"] == 2 and len(data.db.records) == 2 and len(data.db.events) == 2 and data.db.commits == 2


@pytest.mark.asyncio
async def test_evaluator_conflicts_sql_shared_preview_scope_archive_and_dedup(cycle_adjustment_sqlite):
    from sqlalchemy import select
    data = cycle_adjustment_sqlite
    pm, session = data.pm, data.session
    for project_id, state, cycle_ref, numbers in [
        (3, "ARCHIVED", data.cycle.cycle_ref, ["REPORT", "B"]),
        (4, "DRAFT", data.cycle.cycle_ref, ["NEW"]),
        (5, "STARTED", "other-cycle", ["OUT"]),
    ]:
        session.add(pm.PerformanceProject(id=project_id, project_ref=f"P{project_id}", cycle_ref=cycle_ref, status=state))
        session.add(pm.PerformanceProjectMemberSnapshot(id=project_id, project_id=project_id, cycle_ref=cycle_ref))
        for no in numbers:
            session.add(pm.PerformanceProjectMember(snapshot_id=project_id, employee_no=no, display_name="其他项目的私有姓名"))
    session.flush()
    data.writes.clear()
    rules = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["A", "B", "REPORT", "OUT", "NEW"]}]}]}
    settings = {"evaluator_rules": rules, "scope_rules": {"groups": []}}
    service = PerformanceProjectService(data.db)
    conflicts, reports = await service.evaluator_conflicts(data.cycle, settings, project_id=1)
    assert [person.employee_no for person in conflicts] == ["B", "REPORT"]
    assert [person.display_name for person in conflicts] == ["B", "REPORT"]
    assert reports == {"REPORT"}
    preview, tasks, report_only = await service.preview_people(data.cycle, settings, project_id=1)
    assert [person.employee_no for person in preview] == ["A", "NEW", "OUT"]
    assert report_only == [] and preview == sorted(tasks, key=lambda person: (person.display_name, person.employee_no))
    restricted = {**settings, "scope_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["REPORT"]}]}]}}
    assert [person.employee_no for person in (await service.evaluator_conflicts(data.cycle, restricted, project_id=1))[0]] == ["REPORT"]
    assert await service.occupied_employee_nos(data.cycle.cycle_ref, ["A"], project_id=1) == set()
    assert {person.employee_no for person in (await service.evaluator_conflicts(data.cycle, settings))[0]} == {"A", "B", "REPORT"}
    assert not data.writes
    assert session.scalar(select(pm.PerformanceNodeTask.answer_version).limit(1)) == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("owner_status", ["DRAFT", "ARCHIVED"])
async def test_evaluator_conflicts_http_contract_full_exclusion_and_permissions(cycle_adjustment_sqlite, monkeypatch, owner_status):
    from copy import deepcopy
    import httpx
    from fastapi import FastAPI
    from app.performance import projects_router as routes
    data = cycle_adjustment_sqlite
    target = data.projects[0]
    target.status = "DRAFT"
    archived = data.projects[1]
    archived.status = owner_status
    if owner_status == "DRAFT":
        archived.settings = {"evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B", "KEEP2", "REPORT"]}]}]}}
    data.session.add(data.pm.PerformanceProjectMember(snapshot_id=2, employee_no="REPORT", display_name="其他项目姓名"))
    data.session.flush()
    data.writes.clear()
    monkeypatch.setattr(routes, "_get_cycle", lambda *args: _resolved(data.cycle))
    monkeypatch.setattr(routes, "_get_project", lambda *args: _resolved(target))
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[routes.get_session] = lambda: data.db
    app.dependency_overrides[routes.get_performance_access_context] = lambda: context("performance.cycles.manage")
    rules = {"groups": [
        {"conditions": [{"field": "employee", "operator": "include", "values": ["B", "NEW", "REPORT"]}, {"field": "employee", "operator": "exclude", "values": ["OLD", "OLD"]}]},
        {"conditions": [{"field": "department", "operator": "include", "values": ["latest"]}]},
    ]}
    original = deepcopy(rules)
    payload = {"project_id": 1, "evaluator_rules": rules, "group_index": 99, "list_kind": "task"}
    base = "/api/v1/performance/cycles/1/evaluator-conflicts"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(base, json=payload)).json() == {"total": 3}
        page = await client.post(base + "/people?page=2&page_size=1", json=payload)
        assert page.status_code == 200 and page.json()["total"] == 3
        assert page.json()["items"][0]["employee_no"] == "KEEP2"
        found = (await client.post(base + "/people?keyword=%20report%20", json=payload)).json()
        assert found["total"] == 1 and found["items"][0]["report_only"]
        assert found["items"][0]["display_name"] == "REPORT"
        assert (await client.post(base + "/people?page=9&page_size=1", json=payload)).json()["items"] == []
        from sqlalchemy import select
        named = data.session.scalar(select(data.pm.PerformanceAuthorizationSnapshotPerson).where(data.pm.PerformanceAuthorizationSnapshotPerson.employee_no == "REPORT"))
        named.display_name = "离职员工"
        by_name = (await client.post(base + "/people", params={"keyword": "离职"}, json=payload)).json()
        assert by_name["total"] == 1 and by_name["items"][0]["employee_no"] == "REPORT"
        named.display_name = "REPORT"
        excluded = await client.post(base + "/exclude", json=payload)
        assert excluded.status_code == 200
        result = excluded.json()
        assert set(result) == {"evaluator_rules", "excluded_count", "people"}
        assert result["excluded_count"] == 3
        assert result["people"] == [{"value": no, "label": no} for no in ["B", "KEEP2", "REPORT"]]
        assert rules == original
        for index, group in enumerate(result["evaluator_rules"]["groups"]):
            condition = next(item for item in group["conditions"] if item["operator"] == "exclude")
            assert condition["values"] == (["OLD"] if index == 0 else []) + ["B", "KEEP2", "REPORT"]
        corrected = {**payload, "evaluator_rules": result["evaluator_rules"]}
        assert (await client.post(base, json=corrected)).json() == {"total": 0}
        assert (await client.post(base + "/exclude", json=corrected)).json()["excluded_count"] == 0
        assert not data.writes and target.settings["evaluator_rules"] != result["evaluator_rules"]
        for suffix in ["", "/people", "/exclude"]:
            assert (await client.post(base + suffix, json={**payload, "evaluator_rules": {"groups": [{"conditions": []}]}})).status_code == 422
            assert (await client.post(base + suffix, json={**payload, "scope_rules": {"groups": [{"conditions": []}]}})).status_code == 422
        for state in ["STARTED", "ARCHIVED"]:
            target.status = state
            for suffix in ["", "/people", "/exclude"]:
                denied = await client.post(base + suffix, json=payload)
                assert denied.status_code == 409 and denied.json()["detail"]["code"] == "PROJECT_AUDIENCE_LOCKED"
        target.status = "DRAFT"
        for account in [context(), context("performance.projects.manage", refs=("unrelated",))]:
            app.dependency_overrides[routes.get_performance_access_context] = lambda: account
            for suffix in ["", "/people", "/exclude"]:
                assert (await client.post(base + suffix, json=payload)).status_code == 403
        account = context("performance.projects.manage", refs=(target.project_ref,))
        app.dependency_overrides[routes.get_performance_access_context] = lambda: account
        assert (await client.post(base, json=payload)).status_code == 200
        for suffix in ["", "/people", "/exclude"]:
            assert (await client.post(base + suffix, json={**payload, "project_id": None})).status_code == 403
        for suffix in ["/evaluator-preview", "/evaluator-preview/people"]:
            assert (await client.post("/api/v1/performance/cycles/1" + suffix, json={**payload, "project_id": None})).status_code == 403
        target.cycle_ref = "other-cycle"
        for suffix in ["", "/people", "/exclude"]:
            assert (await client.post(base + suffix, json=payload)).status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    {"evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B"]}]}]}},
    {"scope_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B"]}]}]}},
    {"configuration_completed": True}, {"configuration_completed": False},
])
@pytest.mark.parametrize("owner_status", ["DRAFT", "ARCHIVED"])
async def test_evaluator_conflicts_draft_save_rejects_under_cycle_lock(cycle_adjustment_sqlite, monkeypatch, payload, owner_status):
    from unittest.mock import AsyncMock
    from copy import deepcopy
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceCycle
    data = cycle_adjustment_sqlite
    target = data.projects[0]
    target.status = "DRAFT"
    data.projects[1].status = owner_status
    if owner_status == "DRAFT":
        data.projects[1].settings = {"evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B"]}]}]}}
    before = deepcopy(target.settings)
    lock_queries = []
    async def scalar(statement):
        if statement.column_descriptions[0]["entity"] is PerformanceCycle:
            if statement._for_update_arg is not None:
                lock_queries.append(statement)
            return data.cycle
        return await data.db.scalar(statement)
    db = SimpleNamespace(scalar=scalar, execute=data.db.execute, refresh=AsyncMock(), add=data.db.add, commit=AsyncMock(), rollback=AsyncMock())
    monkeypatch.setattr(routes, "_get_project", lambda *args: _resolved(target))
    monkeypatch.setattr(PerformanceProjectService, "_validate_manual_opening_policy", AsyncMock())
    monkeypatch.setattr(PerformanceProjectService, "_validate_configuration", AsyncMock())
    with pytest.raises(HTTPException) as rejected:
        await routes.update_project(target.id, routes.ProjectPatchPayload(**payload), context("performance.cycles.manage"), db)
    assert rejected.value.status_code == 422 and "排除重复人员" in rejected.value.detail
    assert lock_queries and target.settings == before
    db.commit.assert_not_awaited()
    db.rollback.assert_awaited_once()
    assert not data.writes
    await PerformanceProjectService(db).update_project(target, {"description": "只改说明"}, actor_type="PORTAL_USER", actor_id=1)
    db.commit.assert_awaited_once()
    assert target.description == "只改说明" and target.settings["evaluator_rules"] == before["evaluator_rules"]
    target.status = "ARCHIVED"
    await PerformanceProjectService(db).update_project(target, {"evaluator_rules": before["evaluator_rules"]}, actor_type="PORTAL_USER", actor_id=1)
    assert db.commit.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("owner_status", ["DRAFT", "ARCHIVED"])
async def test_evaluator_conflicts_start_and_member_add_reject_other_owner(cycle_adjustment_sqlite, owner_status):
    from fastapi import HTTPException
    from sqlalchemy import select
    from app.performance.member_service import add_member
    data = cycle_adjustment_sqlite
    data.projects[1].status = owner_status
    if owner_status == "DRAFT":
        data.projects[1].settings = {"evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B"]}]}]}}
    snapshot = data.session.scalar(select(data.pm.PerformanceAuthorizationSnapshot))
    snapshot.status = "LOCKED"
    data.session.flush()
    data.writes.clear()
    async def scalar(statement):
        if statement.column_descriptions[0]["entity"] is PerformanceCycle:
            return data.cycle
        return await data.db.scalar(statement)
    from unittest.mock import AsyncMock
    db = SimpleNamespace(scalar=scalar, execute=data.db.execute, refresh=AsyncMock())
    target = data.projects[0]
    target.status = "DRAFT"
    with pytest.raises(ProjectValidationError, match="已参加本周期其他项目"):
        await PerformanceProjectService(db).start_project(target, actor_type="PORTAL_USER", actor_id=1)
    target.status = "STARTED"
    _, people = await PerformanceProjectService(db)._cycle_snapshot_people(data.cycle)
    with pytest.raises(HTTPException) as rejected:
        await add_member(db, target, data.cycle, people, "B", actor_type="PORTAL_USER", actor_id=1)
    assert rejected.value.status_code == 409 and "已参加本周期其他项目" in rejected.value.detail
    assert not data.writes and not data.orm_mutations


@pytest.mark.asyncio
async def test_evaluator_conflicts_excluded_rules_save_and_missing_snapshot(cycle_adjustment_sqlite, monkeypatch):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    from fastapi import HTTPException
    data = cycle_adjustment_sqlite
    target = data.projects[0]
    target.status = "DRAFT"
    async def scalar(statement):
        if statement.column_descriptions[0]["entity"] is PerformanceCycle:
            assert statement._for_update_arg is not None
            return data.cycle
        return await data.db.scalar(statement)
    db = SimpleNamespace(scalar=scalar, execute=data.db.execute, refresh=AsyncMock(), add=data.db.add, commit=AsyncMock())
    service = PerformanceProjectService(db)
    conflicts, _ = await service.evaluator_conflicts(data.cycle, target.settings, project_id=target.id)
    corrected = service.adjust_evaluator_rules(target.settings["evaluator_rules"], exclude=[person.employee_no for person in conflicts])
    monkeypatch.setattr(service, "_validate_manual_opening_policy", AsyncMock())
    await service.update_project(target, {"evaluator_rules": corrected}, actor_type="PORTAL_USER", actor_id=1)
    assert target.settings["evaluator_rules"] == corrected
    db.commit.assert_awaited_once()
    monkeypatch.setattr(routes, "_get_cycle", lambda *args: _resolved(data.cycle))
    missing_db = SimpleNamespace(scalar=AsyncMock(return_value=None), execute=AsyncMock())
    payload = routes.EvaluatorPreviewPayload(evaluator_rules=corrected)
    for endpoint in [routes.evaluator_conflicts, routes.evaluator_conflicts_exclude]:
        with pytest.raises(HTTPException) as rejected:
            await endpoint(1, payload, context("performance.cycles.manage"), missing_db)
        assert rejected.value.status_code == 422 and "快照不存在" in rejected.value.detail
    missing_db.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_evaluator_conflicts_reviewee_search_and_single_check_share_occupancy(cycle_adjustment_sqlite, monkeypatch):
    from app.performance import projects_router as routes
    from unittest.mock import AsyncMock
    data = cycle_adjustment_sqlite
    target = data.projects[0]
    data.projects[1].status = "ARCHIVED"
    data.session.query(data.pm.PerformanceAuthorizationSnapshot).one().status = "LOCKED"
    data.session.flush()
    data.writes.clear()
    async def scalar(statement):
        if statement.column_descriptions[0]["entity"] is PerformanceCycle:
            return data.cycle
        return await data.db.scalar(statement)
    db = SimpleNamespace(scalar=scalar, execute=data.db.execute)
    monkeypatch.setattr(routes, "_project_started", AsyncMock(return_value=target))
    monkeypatch.setattr(routes, "_can_manage_project_like_overview", AsyncMock(return_value=True))
    monkeypatch.setattr(routes, "_reviewee_management_scope", AsyncMock(return_value=None))
    account = context("performance.cycles.manage")
    search = await routes.search_project_reviewees(1, "", account, db)
    by_no = {person.value: person for person in search.items}
    assert not by_no["B"].is_permitted and by_no["B"].reason == "已在其他项目中"
    assert by_no["NEW"].is_permitted
    check = await routes.check_project_reviewee_conflict(1, routes.RevieweeAddPayload(employee_no="B"), account, db)
    assert [item.stage_key for item in check.conflicts] == ["other_project"]
    data.projects[1].status = "DRAFT"
    data.projects[1].settings = {"evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B"]}]}]}}
    data.session.flush()
    data.writes.clear()
    check = await routes.check_project_reviewee_conflict(1, routes.RevieweeAddPayload(employee_no="B"), account, db)
    assert [item.stage_key for item in check.conflicts] == ["other_project"]
    assert not data.writes


@pytest.mark.asyncio
@pytest.mark.parametrize("owner_status", ["DRAFT", "STARTED", "ARCHIVED"])
async def test_evaluator_conflicts_all_project_states_use_saved_audience(cycle_adjustment_sqlite, owner_status):
    data = cycle_adjustment_sqlite
    target, owner = data.projects
    target.status = "DRAFT"
    owner.status = owner_status
    rules = {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B", "REPORT", "NEW"]}]}]}
    owner.settings = {"evaluator_rules": rules, "scope_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["B", "REPORT"]}]}]}}
    if owner_status != "DRAFT":
        data.session.add(data.pm.PerformanceProjectMember(snapshot_id=2, employee_no="REPORT", display_name="历史姓名"))
    data.session.flush()
    data.writes.clear()
    service = PerformanceProjectService(data.db)
    settings = {"evaluator_rules": rules}
    conflicts, reports = await service.evaluator_conflicts(data.cycle, settings, project_id=target.id)
    assert [person.employee_no for person in conflicts] == ["B", "REPORT"]
    assert reports == {"REPORT"}
    assert await service.occupied_employee_nos(data.cycle.cycle_ref, ["NEW"], project_id=target.id) == set()
    corrected = service.adjust_evaluator_rules(rules, exclude=[person.employee_no for person in conflicts])
    assert (await service.evaluator_conflicts(data.cycle, {"evaluator_rules": corrected}, project_id=target.id))[0] == []
    owner.cycle_ref = "other-cycle"
    data.session.flush()
    data.writes.clear()
    assert (await service.evaluator_conflicts(data.cycle, settings, project_id=target.id))[0] == []
    assert not data.writes


@pytest.fixture
def cycle_adjustment_sqlite():
    from sqlalchemy import CheckConstraint, Integer, JSON, MetaData, create_engine, event
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from sqlalchemy.schema import CreateTable
    from app.performance import models as pm

    metadata = MetaData()
    models = (pm.PerformanceAuthorizationSnapshot, pm.PerformanceAuthorizationSnapshotPerson,
              pm.PerformanceProject, pm.PerformanceProjectMemberSnapshot, pm.PerformanceProjectMember,
              pm.PerformanceProjectNodeSnapshot, pm.PerformanceNodeTask, pm.PerformanceCycleProjectManager,
              pm.PerformanceResultOpening, pm.PerformanceResultReconsideration, pm.PerformanceAuditEvent)
    for model in models:
        table = model.__table__.to_metadata(metadata)
        for constraint in list(table.constraints):
            if isinstance(constraint, CheckConstraint):
                table.constraints.remove(constraint)
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
            if column.primary_key:
                column.type = Integer()
            else:
                column.nullable = True
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        for table in metadata.tables.values():
            connection.execute(CreateTable(table, include_foreign_key_constraints=[]))
        with Session(bind=connection, autoflush=False) as session:
            writes = []
            orm_mutations = []
            @event.listens_for(connection, "before_cursor_execute")
            def track_sql(_connection, _cursor, statement, parameters, _context, _many):
                if statement.split()[0].upper() in {"INSERT", "UPDATE", "DELETE"}:
                    writes.append((statement, parameters))
            @event.listens_for(session, "before_flush")
            def track_members(_session, _context, _instances):
                for row in session.new | session.dirty | session.deleted:
                    if isinstance(row, (pm.PerformanceProjectMember, pm.PerformanceNodeTask)):
                        orm_mutations.append(getattr(row, "employee_no", None) or row.target_employee_no)
            class Db:
                async def scalar(self, statement):
                    if statement.column_descriptions[0]["entity"] is pm.PerformanceCycle:
                        return cycle
                    return session.scalar(statement)
                async def execute(self, statement): return session.execute(statement)
                async def delete(self, row): session.delete(row)
                def add(self, row): session.add(row)
                async def flush(self): session.flush()
            cycle = SimpleNamespace(cycle_ref="C-adjust", leaver_enabled=True,
                                    leaver_start_date=date(2026, 1, 1), leaver_end_date=date(2026, 12, 31),
                                    leaver_participation_mode="REPORT_ONLY")
            def rules(values):
                return {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": values}]}]}
            session.add(pm.PerformanceAuthorizationSnapshot(id=100, cycle_ref=cycle.cycle_ref, status="DRAFT"))
            for no in ("A", "B", "KEEP1", "KEEP2", "DROP", "NEW", "REPORT", "OUT"):
                session.add(pm.PerformanceAuthorizationSnapshotPerson(
                    snapshot_id=100, employee_no=no, display_name=no, department="latest",
                    employment_status="离职" if no == "REPORT" else "在职",
                    departure_date=date(2026, 6, 1) if no == "REPORT" else None))
            projects = [pm.PerformanceProject(id=i, cycle_ref=cycle.cycle_ref, project_ref=f"P{i}", name=f"P{i}",
                        status="STARTED", evaluated_count=3 if i == 1 else 2, settings={
                            "evaluator_rules": rules(["B", "KEEP1", "NEW", "REPORT", "OUT"] if i == 1 else ["A", "KEEP2"]),
                            "scope_rules": rules(["A", "B", "KEEP1", "KEEP2", "NEW", "REPORT"]),
                        }) for i in (1, 2)]
            session.add_all(projects)
            for project in projects:
                current = ["A", "KEEP1", "DROP"] if project.id == 1 else ["B", "KEEP2"]
                session.add(pm.PerformanceProjectMemberSnapshot(id=project.id, project_id=project.id,
                            cycle_ref=cycle.cycle_ref, snapshot_version=1, source_snapshot_id=100,
                            source_filter={"task_generation_employee_nos": current}))
                session.add(pm.PerformanceProjectNodeSnapshot(id=project.id, project_id=project.id,
                            node_id="self", node_type="evaluation", name="评价", node_order=1,
                            config={"template": {"executor_role_code": "assessment.reviewee"}}))
                for no in current:
                    session.add(pm.PerformanceProjectMember(snapshot_id=project.id, employee_no=no,
                                display_name=no, department="frozen", shared_result_state={"saved": no}))
                    session.add(pm.PerformanceNodeTask(project_id=project.id, cycle_ref=cycle.cycle_ref,
                                member_snapshot_id=project.id, node_snapshot_id=project.id,
                                target_employee_no=no, handler_ref=no, task_kind="evaluation", phase_id="",
                                status="completed", answers={"rating": "A"}, draft_answers={"draft": no},
                                answer_version=7, submitted_at=datetime(2026, 1, 1)))
            session.flush()
            writes.clear()
            orm_mutations.clear()
            yield SimpleNamespace(db=Db(), cycle=cycle, projects=projects, session=session, pm=pm,
                                  writes=writes, orm_mutations=orm_mutations)
    engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("conflict", [False, True])
async def test_adjust_cycle_members_real_plan_transfer_retention_and_conflict(cycle_adjustment_sqlite, conflict):
    from copy import deepcopy
    from fastapi import HTTPException
    from sqlalchemy import select
    from app.performance.member_service import adjust_cycle_members

    data = cycle_adjustment_sqlite
    pm, session = data.pm, data.session
    if conflict:
        data.projects[1].settings = {**data.projects[1].settings, "evaluator_rules": deepcopy(data.projects[0].settings["evaluator_rules"])}
        session.flush()
        data.writes.clear()
    settings = [deepcopy(project.settings) for project in data.projects]
    retained = list(session.scalars(select(pm.PerformanceProjectMember).where(pm.PerformanceProjectMember.employee_no.in_(["KEEP1", "KEEP2"]))))
    retained_tasks = list(session.scalars(select(pm.PerformanceNodeTask).where(pm.PerformanceNodeTask.target_employee_no.in_(["KEEP1", "KEEP2"]))))
    def state(rows):
        return [{column.key: deepcopy(getattr(row, column.key)) for column in row.__table__.columns} for row in rows]
    before = state(retained), state(retained_tasks)
    if conflict:
        with pytest.raises(HTTPException) as rejected:
            await adjust_cycle_members(data.db, data.cycle)
        assert rejected.value.status_code == 409
        assert data.writes == [] and data.orm_mutations == []
        assert session.scalar(select(pm.PerformanceAuditEvent.id)) is None
        assert (state(retained), state(retained_tasks)) == before
        return

    await adjust_cycle_members(data.db, data.cycle)
    await data.db.flush()
    members = {(row.snapshot_id, row.employee_no) for row in session.scalars(select(pm.PerformanceProjectMember))}
    assert members == {(1, "B"), (1, "KEEP1"), (1, "NEW"), (1, "REPORT"), (2, "A"), (2, "KEEP2")}
    assert [project.evaluated_count for project in data.projects] == [3, 2]
    assert [project.settings for project in data.projects] == settings
    snapshots = list(session.scalars(select(pm.PerformanceProjectMemberSnapshot).order_by(pm.PerformanceProjectMemberSnapshot.id)))
    assert [row.source_filter["task_generation_employee_nos"] for row in snapshots] == [["B", "KEEP1", "NEW"], ["A", "KEEP2"]]
    task_members = {(row.project_id, row.target_employee_no) for row in session.scalars(select(pm.PerformanceNodeTask))}
    assert task_members == {(1, "B"), (1, "KEEP1"), (1, "NEW"), (2, "A"), (2, "KEEP2")}
    member_writes = [sql for sql, _params in data.writes if "performance_project_members" in sql]
    assert [sql.split()[0] for sql in member_writes] == ["DELETE", "DELETE", "DELETE", "INSERT", "INSERT", "INSERT", "INSERT"]
    assert not {"KEEP1", "KEEP2"}.intersection(data.orm_mutations)
    session.expire_all()
    assert (state(retained), state(retained_tasks)) == before
    event = session.scalar(select(pm.PerformanceAuditEvent).where(pm.PerformanceAuditEvent.event_type == "PERFORMANCE_CYCLE_MEMBERS_ADJUSTED"))
    assert event.after_state == {"projects": [
        {"project_id": 1, "removed": ["A", "DROP"], "added": ["B", "NEW", "REPORT"]},
        {"project_id": 2, "removed": ["B"], "added": ["A"]},
    ]}
    assert {row.actor_type for row in session.scalars(select(pm.PerformanceAuditEvent))} == {"SYSTEM"}
    data.writes.clear()
    data.orm_mutations.clear()
    await adjust_cycle_members(data.db, data.cycle)
    await data.db.flush()
    assert data.orm_mutations == []
    assert all("performance_project_members" not in sql and "performance_node_tasks" not in sql for sql, _ in data.writes)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["active", "report_only", "last_member", "denied", "archived", "repeated", "revoked_after_lock", "outside_scope_after_lock"])
async def test_remove_project_member_deletes_member_tasks_and_maintains_snapshot(monkeypatch, scenario):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    from app.performance import models as pm_models
    project = SimpleNamespace(id=1, cycle_ref="C1", status="STARTED", evaluated_count=2, project_ref="P1",
                              settings={"evaluator_rules": {"groups": [{"conditions": [{"field": "employee", "operator": "include", "values": ["E1"]}]}]}})
    generation = ["E2"] if scenario == "report_only" else ["E1"] if scenario == "last_member" else ["E1", "E2"]
    project.evaluated_count = len(generation)
    project.settings["evaluator_rules"]["groups"].append({"conditions": [{"field": "department", "operator": "include", "values": ["研发"]}, {"field": "employee", "operator": "exclude", "values": ["E9"]}]})
    snapshot = SimpleNamespace(id=7, source_filter={"task_generation_employee_nos": generation})
    remaining = sorted(set(generation) - {"E1"})
    member = SimpleNamespace(id=5, snapshot_id=7, employee_no="E1")
    task_rows = [SimpleNamespace(id=11), SimpleNamespace(id=12)]
    deleted_tasks = []
    deleted_recons = []
    deleted_openings = []
    deleted_member = []
    calibration_node = SimpleNamespace(id=30, node_type="calibration",
                                       config={"calibration": {"phases": [{"phase_id": "p1", "rule_sources": [{"rule_id": "r1", "assignments": [{"handler_ref": "H1", "employee_no": "E1"}, {"handler_ref": "H1", "employee_no": "E2"}]}], "assignments": [{"handler_ref": "H1", "employee_no": "E1"}, {"handler_ref": "H1", "employee_no": "E2"}]}], "evaluated_count": 2, "assigned_count": 2, "unassigned_count": 0}})
    eval_node = SimpleNamespace(id=31, node_type="evaluation", config={})
    calibration_phase = calibration_node.config["calibration"]["phases"][0]
    calibration_phase["assignments"] = [{"handler_ref": "H1", "employee_no": no} for no in generation]
    calibration_phase["rule_sources"][0]["assignments"] = list(calibration_phase["assignments"])
    calibration_node.node_id = "cal"
    rule = {"rule_id": "r1", "subject_groups": [{"conditions": [{"operator": "INCLUDE", "values": ["H1"]}]}], "scope": "PROJECT_ALL", "allow_authorize": False}
    calibration_phase["rule_sources"][0]["rule"] = rule
    project.settings["flow_settings"] = {"node_settings": {"cal": {"calibration": {"phases": [{"phase_id": "p1", "rules": [rule]}]}}}}

    class Db:
        async def refresh(self, row, **kwargs):
            assert row is project and kwargs["with_for_update"]
            if scenario == "archived": project.status = "ARCHIVED"
        async def scalar(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            if "performance_cycles" in sql:
                return SimpleNamespace(cycle_ref="C1")
            if "performance_project_member_snapshots" in sql and "ORDER BY" in sql:
                return snapshot
            if "performance_project_members" in sql and "employee_no = 'E1'" in sql:
                return None if deleted_member else member
            return None
        async def execute(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            if "performance_node_tasks" in sql:
                if "DELETE" in sql.upper():
                    deleted_tasks.append(sql)
                    return SimpleNamespace()
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [row.id for row in task_rows]))
            if "performance_result_reconsiderations" in sql:
                deleted_recons.append(sql)
                return SimpleNamespace()
            if "performance_result_openings" in sql:
                deleted_openings.append(sql)
                return SimpleNamespace()
            if "performance_project_node_snapshots" in sql:
                return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [calibration_node, eval_node]))
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        async def delete(self, obj):
            deleted_member.append(obj)
        async def commit(self):
            pass

    monkeypatch.setattr(routes, "_project_started", AsyncMock(return_value=project))
    scope = AsyncMock(side_effect=HTTPException(403, "PROJECT_DATA_FORBIDDEN")) if scenario == "denied" else AsyncMock(return_value=None)
    if scenario == "revoked_after_lock": scope.side_effect = [None, HTTPException(403, "PROJECT_DATA_FORBIDDEN")]
    if scenario == "outside_scope_after_lock": scope.side_effect = [None, {"E2"}]
    monkeypatch.setattr(routes, "_project_data_scope", scope)
    audit = SimpleNamespace(append_event=lambda _input: None)
    monkeypatch.setattr(routes, "PerformanceAuditService", lambda _db: audit)
    from app.performance import member_service
    monkeypatch.setattr(member_service, "PerformanceAuditService", lambda _db: audit)
    monkeypatch.setattr(PerformanceProjectService, "project_audience", AsyncMock(return_value=([member], [SimpleNamespace(employee_no=no) for no in generation], [])))
    if scenario in {"denied", "archived", "revoked_after_lock", "outside_scope_after_lock"}:
        with pytest.raises(HTTPException) as rejected:
            await routes.remove_project_member(1, "E1", context(), Db(), root_review_id=5)
        assert rejected.value.status_code == (409 if scenario == "archived" else 403)
        assert all(call.args[-1] == "performance.frontend.manage-evaluatees" for call in scope.await_args_list)
        assert not deleted_member and not deleted_tasks
        return
    result = await routes.remove_project_member(1, "E1", context(), Db(), root_review_id=5)
    assert result == {"code": 0, "data": {}, "msg": "操作成功"}
    assert project.evaluated_count == len(remaining)
    assert snapshot.source_filter["task_generation_employee_nos"] == remaining
    assert deleted_member == [member]
    assert len(deleted_tasks) == 1 and "performance_node_tasks" in deleted_tasks[0]
    assert len(deleted_recons) == len(deleted_openings) == 1
    assert "target_employee_no = 'E1'" in deleted_tasks[0] or "performance_node_tasks.id IN" in deleted_tasks[0]
    assert project.settings["evaluator_rules"]["groups"][0]["conditions"][-1] == {"field": "employee", "operator": "exclude", "values": ["E1"]}
    assert project.settings["evaluator_rules"]["groups"][1]["conditions"][-1]["values"] == ["E9", "E1"]
    frozen = calibration_node.config["calibration"]
    expected_assignments = [{"handler_ref": "H1", "employee_no": no} for no in remaining]
    assert frozen["phases"][0]["assignments"] == expected_assignments
    assert frozen["phases"][0]["rule_sources"][0]["assignments"] == expected_assignments
    assert (frozen["evaluated_count"], frozen["assigned_count"], frozen["unassigned_count"]) == (len(remaining), len(remaining), 0)
    if scenario == "last_member":
        from app.performance.calibration_service import extend_calibration_member
        people = {no: SimpleNamespace(employee_no=no, direct_supervisor_employee_no=None) for no in ["E1", "H1"]}
        restored, delta = extend_calibration_member(calibration_node, project.settings["flow_settings"], people, [], "E1")
        assert restored["evaluated_count"] == 1 and len(delta[0]["assignments"]) == 1
        added_rules = PerformanceProjectService.adjust_evaluator_rules(project.settings["evaluator_rules"], include=["E1"])
        assert [person.employee_no for person in PerformanceProjectService._matching_people([people["E1"]], {"evaluator_rules": added_rules})] == ["E1"]
    if scenario == "repeated":
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as repeated:
            await routes.remove_project_member(1, "E1", context(), Db(), root_review_id=5)
        assert repeated.value.status_code == 404 and project.evaluated_count == len(remaining)
        assert len(deleted_member) == 1


@pytest.mark.asyncio
async def test_remove_project_member_guards_missing_member_and_root_mismatch(monkeypatch):
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from app.performance import projects_router as routes
    from app.performance import models as pm_models
    project = SimpleNamespace(id=1, cycle_ref="C1", status="STARTED", evaluated_count=1, settings={})
    snapshot = SimpleNamespace(id=7, source_filter={"task_generation_employee_nos": ["E1"]})
    member = SimpleNamespace(id=5, snapshot_id=7, employee_no="E1")

    class Db:
        async def refresh(self, row, **kwargs): pass
        async def scalar(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            if "performance_cycles" in sql:
                return SimpleNamespace(cycle_ref="C1")
            if "performance_project_member_snapshots" in sql and "ORDER BY" in sql:
                return snapshot
            return None
        async def execute(self, query):
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))

    monkeypatch.setattr(routes, "_project_started", AsyncMock(return_value=project))
    monkeypatch.setattr(routes, "_project_data_scope", AsyncMock(return_value=None))
    with pytest.raises(HTTPException) as missing:
        await routes.remove_project_member(1, "E1", context(), Db(), root_review_id=None)
    assert missing.value.status_code == 404

    class DbWithMember(Db):
        async def scalar(self, query):
            sql = str(query.compile(compile_kwargs={"literal_binds": True}))
            if "performance_project_members" in sql and "employee_no = 'E1'" in sql:
                return member
            return await super().scalar(query)

    with pytest.raises(HTTPException) as mismatch:
        await routes.remove_project_member(1, "E1", context(), DbWithMember(), root_review_id=99)
    assert mismatch.value.status_code == 409 and mismatch.value.detail == "ROOT_REVIEW_ID_MISMATCH"


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["AUTHORIZE", "TRANSFER"])
@pytest.mark.parametrize("status", ["ACTIVE", "REPLACED", "REVOKED"])
async def test_delegation_idempotency_survives_completion_and_lost_permission(task_delegation_backend, action, status):
    from fastapi import HTTPException
    data = task_delegation_backend
    payload = data.routes.PerformanceTaskAuthorizationPayload(action=action, recipient_employee_no="RECIPIENT", reason=" reason ", idempotency_key="lifecycle", notify_original=True)
    first = await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    data.db.records[0].status = status
    data.task.status = "completed"
    data.scope.side_effect = HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    again = await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    assert again == {**first, "status": status, "idempotent": True}
    assert len(data.db.records) == len(data.db.events) == data.db.commits == data.notices.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"recipient_employee_no": "OTHER"}, {"reason": "changed"}, {"notify_original": False}, {"scope_mode": "PARTIAL"}, {"no_origin_reviewer_authorize": True}])
async def test_delegation_idempotency_rejects_changed_body_before_state_checks(task_delegation_backend, change):
    from fastapi import HTTPException
    data = task_delegation_backend
    body = dict(action="TRANSFER", recipient_employee_no="RECIPIENT", reason="reason", idempotency_key="body", notify_original=True)
    await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(**body), context(), data.db)
    data.task.status = "completed"
    data.scope.side_effect = HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(**{**body, **change}), context(), data.db)
    assert (error.value.status_code, error.value.detail) == (409, "TASK_IDEMPOTENCY_CONFLICT")
    assert len(data.db.records) == len(data.db.events) == data.db.commits == data.notices.await_count == 1


@pytest.mark.asyncio
async def test_delegation_idempotency_does_not_restore_another_grantors_key(task_delegation_backend):
    from fastapi import HTTPException
    data = task_delegation_backend
    payload = data.routes.PerformanceTaskAuthorizationPayload(action="TRANSFER", recipient_employee_no="RECIPIENT", idempotency_key="private")
    await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    data.identity.actor_ref = "STRANGER"
    data.scope.side_effect = HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
    assert (error.value.status_code, error.value.detail) == (403, "TASK_AUTHORIZATION_FORBIDDEN")
    assert len(data.db.records) == 1 and data.db.commits == 1


@pytest.mark.asyncio
async def test_delegation_same_active_transfer_recipient_new_key_is_conflict(task_delegation_backend):
    from fastapi import HTTPException
    data = task_delegation_backend
    body = dict(action="TRANSFER", recipient_employee_no="RECIPIENT", notify_original=True)
    await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(**body, idempotency_key="one"), context(), data.db)
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(**body, idempotency_key="two"), context(), data.db)
    assert (error.value.status_code, error.value.detail) == (409, "TASK_ALREADY_TRANSFERRED")
    assert len(data.db.records) == len(data.db.events) == data.db.commits == data.notices.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["evaluation", "result_reconsideration"])
@pytest.mark.parametrize("choice", [None, False, True])
async def test_delegation_no_original_handler_confirmation_skip_or_write(task_delegation_backend, kind, choice):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.task.handler_ref = ""
    data.task.task_kind = data.node.node_type = kind
    payload = data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", no_origin_reviewer_authorize=choice, notify_original=True)
    if choice is None:
        with pytest.raises(HTTPException) as error:
            await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
        assert (error.value.status_code, error.value.detail) == (422, "NO_ORIGIN_REVIEWER_CONFIRMATION_REQUIRED")
    else:
        result = await data.routes.create_task_delegation(3, 7, payload, context(), data.db)
        assert result["status"] == ("ACTIVE" if choice else "SKIPPED")
        if choice is False:
            assert result == {"id": 0, "task_id": 7, "status": "SKIPPED", "notification_status": "not_requested", "idempotent": False, "skipped": True}
    assert len(data.db.records) == data.db.commits == int(choice is True)
    assert data.notices.await_count == 0
    assert data.task.handler_ref == "" and data.task.answers == {"field": "history"}


@pytest.mark.asyncio
async def test_delegation_no_original_handler_cannot_transfer(task_delegation_backend):
    from fastapi import HTTPException
    data = task_delegation_backend
    data.task.handler_ref = ""
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, 7, data.routes.PerformanceTaskAuthorizationPayload(action="TRANSFER", recipient_employee_no="RECIPIENT", no_origin_reviewer_authorize=True), context(), data.db)
    assert (error.value.status_code, error.value.detail) == (422, "NO_ORIGIN_REVIEWER_TRANSFER_NOT_SUPPORTED")
    assert not data.db.records and not data.db.events and not data.db.commits


@pytest.mark.asyncio
async def test_delegation_candidates_200_boundary_aggregates_shared_reads(task_delegation_backend):
    from pydantic import ValidationError
    from unittest.mock import AsyncMock
    data = task_delegation_backend
    original_execute = data.db.execute
    original_get = data.db.get
    data.db.execute = AsyncMock(side_effect=original_execute)
    data.db.get = AsyncMock(side_effect=original_get)
    payload = data.routes.DelegationCandidatesBatchPayload(project_id=3, task_ids=list(range(1, 201)))
    result = await data.routes.delegation_candidates_batch(payload, context(), data.db)
    assert len(result) == 2
    assert data.db.get.await_count == 2
    assert data.db.execute.await_count == 3
    assert data.routes.resolve_trusted_performance_actor.await_count == 1
    assert data.scope.await_count == 1
    with pytest.raises(ValidationError):
        data.routes.DelegationCandidatesBatchPayload(project_id=3, task_ids=list(range(1, 202)))


@pytest.mark.asyncio
@pytest.mark.parametrize("config_kind", ["legacy", "multi"])
async def test_delegation_manager_roles_follow_frozen_multilevel_chain(monkeypatch, config_kind):
    from unittest.mock import AsyncMock
    from app.performance import projects_router as routes
    member = SimpleNamespace(snapshot_id=1, employee_no="E1", direct_supervisor_employee_no="M0", hrbp_employee_no=None)
    people = {f"M{index}": SimpleNamespace(employee_no=f"M{index}", display_name=f"冻结上级{index}", direct_supervisor_employee_no=f"M{index + 1}" if index < 5 else "M0") for index in range(6)}
    levels = ["DIRECT_MANAGER", "LEVEL_1_MANAGER", "LEVEL_2_MANAGER", "LEVEL_3_MANAGER_PLUS"]
    template = {"executor_role_code": "assessment.line_manager", "executor_types": levels} if config_kind == "legacy" else {"executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "REAL_LINE_MANAGER", "levels": levels}]}}
    node = SimpleNamespace(node_type="evaluation", node_id="manager", name="评估", config={"template": template})
    tasks = [SimpleNamespace(id=index, node_snapshot_id=10, handler_ref=handler) for index, handler in enumerate([*people, "OUTSIDE"], 1)]
    monkeypatch.setattr(routes, "_authorize_task_delegation", AsyncMock(return_value=True))
    stages = {10: {"key": "manager-review", "label": "上级评估", "node": node}}
    options = await routes._member_task_options(member, tasks, stages, {}, None, project("STARTED"), context(), "ADMIN", object(), {1: people})
    assert [item.role_key for item in options] == ["DIRECT_SUPERVISOR", "LEVEL_1_MANAGER", "LEVEL_2_MANAGER", "LEVEL_3_MANAGER_PLUS", "LEVEL_3_MANAGER_PLUS", "LEVEL_3_MANAGER_PLUS"]
    assert [item.handler_name for item in options] == [f"冻结上级{index}" for index in range(6)]
    assert "OUTSIDE" not in {item.handler_ref for item in options}


@pytest.fixture
def virtual_reconsideration_backend(task_delegation_backend):
    from datetime import UTC, datetime
    data = task_delegation_backend
    data.node.node_type = "result_reconsideration"
    data.node.config = {"template": {"executor_config": {"mode": "MULTI_ROLE", "roles": [{"type": "HRBP"}]}}}
    member = SimpleNamespace(snapshot_id=10, employee_no="E1", hrbp_employee_no=None, direct_supervisor_employee_no=None)
    appeal = data.models.PerformanceResultReconsideration(id=12, project_id=3, member_snapshot_id=10, node_snapshot_id=5, employee_no="E1", reason="已申请", submitted_at=datetime.now(UTC))
    generated = []
    original_execute, original_scalar, original_get, original_add, original_flush = data.db.execute, data.db.scalar, data.db.get, data.db.add, data.db.flush
    async def execute(statement):
        entity = statement.column_descriptions[0]["entity"]
        if entity is data.models.PerformanceResultReconsideration:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [appeal] if data.appeal else []))
        if entity is data.models.PerformanceNodeTask:
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: list(generated)), all=lambda: [])
        return await original_execute(statement)
    async def scalar(statement):
        entity = statement.column_descriptions[0]["entity"]
        if entity is data.models.PerformanceResultReconsideration:
            return data.appeal
        if entity is data.models.PerformanceProjectMember:
            return member
        return await original_scalar(statement)
    async def get(model, key):
        if model is data.models.PerformanceProjectMemberSnapshot:
            return SimpleNamespace(id=10, project_id=3, source_snapshot_id=20)
        if model is data.models.PerformanceProjectNodeSnapshot:
            return data.node
        return await original_get(model, key)
    def add(row):
        if isinstance(row, data.models.PerformanceNodeTask): generated.append(row)
        else: original_add(row)
    async def flush():
        for task in generated: task.id = 70
        await original_flush()
    data.db.execute, data.db.scalar, data.db.get, data.db.add, data.db.flush = execute, scalar, get, add, flush
    data.member, data.appeal, data.generated = member, appeal, generated
    return data


@pytest.mark.asyncio
async def test_delegation_virtual_reconsideration_discovery_skip_materialize_retry_and_batch_alias(virtual_reconsideration_backend):
    data = virtual_reconsideration_backend
    stages = {5: {"key": "result-reconsideration", "label": "复议", "node": data.node}}
    options = await data.routes._member_task_options(data.member, [], stages, {}, None, data.project, context(), "ORIGINAL", data.db)
    assert len(options) == 1 and options[0].task_id == -12 and options[0].handler_ref == "" and options[0].can_authorize
    assert await data.routes.task_delegation_candidates(3, -12, context(), data.db)
    payload = data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", idempotency_key="virtual", no_origin_reviewer_authorize=False)
    skipped = await data.routes.create_task_delegation(3, -12, payload, context(), data.db)
    assert skipped["id"] == 0 and skipped["status"] == "SKIPPED" and skipped["task_id"] == -12
    assert not data.generated and not data.db.records and data.db.commits == 0
    payload.no_origin_reviewer_authorize = True
    first = await data.routes.create_task_delegation(3, -12, payload, context(), data.db)
    assert first["task_id"] == 70 and len(data.generated) == len(data.db.records) == data.db.commits == 1
    again = await data.routes.create_task_delegation(3, -12, payload, context(), data.db)
    assert again == {**first, "idempotent": True} and len(data.generated) == len(data.db.records) == 1
    batch = await data.routes.delegation_candidates_batch(data.routes.DelegationCandidatesBatchPayload(project_id=3, task_ids=[-12]), context(), data.db)
    assert len(batch) == 1 and batch[0]["task_id"] == -12 and batch[0]["candidates"]


@pytest.mark.asyncio
async def test_delegation_virtual_reconsideration_rejects_missing_appeal_or_existing_handler(virtual_reconsideration_backend):
    from fastapi import HTTPException
    data = virtual_reconsideration_backend
    payload = data.routes.PerformanceTaskAuthorizationPayload(action="AUTHORIZE", recipient_employee_no="RECIPIENT", no_origin_reviewer_authorize=True)
    appeal = data.appeal
    data.appeal = None
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, -12, payload, context(), data.db)
    assert error.value.status_code == 404
    data.appeal = appeal
    data.generated.append(data.task)
    with pytest.raises(HTTPException) as error:
        await data.routes.create_task_delegation(3, -12, payload, context(), data.db)
    assert error.value.status_code == 404
    assert not data.db.records and not data.db.commits


@pytest.fixture
def report_note_sqlite(monkeypatch):
    from dataclasses import replace
    from unittest.mock import AsyncMock
    from sqlalchemy import CheckConstraint, Integer, JSON, MetaData, create_engine
    from sqlalchemy.dialects.postgresql import JSONB
    from sqlalchemy.orm import Session
    from sqlalchemy.schema import CreateTable
    from app.performance import models as pm, projects_router as routes

    from sqlalchemy.pool import StaticPool
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    metadata = MetaData()
    with engine.begin() as connection:
        for model in (pm.PerformanceCycle, pm.PerformanceProject, pm.PerformanceReportNote):
            table = model.__table__.to_metadata(metadata)
            if model is not pm.PerformanceReportNote:
                for constraint in list(table.constraints):
                    if isinstance(constraint, CheckConstraint):
                        table.constraints.remove(constraint)
                for column in table.columns:
                    if isinstance(column.type, JSONB):
                        column.type = JSON()
                    if column.primary_key:
                        column.type = Integer()
                    else:
                        column.nullable = True
            connection.execute(CreateTable(table, include_foreign_key_constraints=[]))
        for cycle_id in (1, 2):
            connection.execute(metadata.tables["performance_cycles"].insert().values(
                id=cycle_id, cycle_ref=f"C{cycle_id}", name=f"周期{cycle_id}"))
        for project_id, cycle_id in ((11, 1), (12, 1), (21, 2)):
            connection.execute(metadata.tables["performance_projects"].insert().values(
                id=project_id, cycle_ref=f"C{cycle_id}", name=f"项目{project_id}", project_ref=f"P{project_id}", status="STARTED"))
    session = Session(engine)
    statements = []

    class Db:
        async def scalar(self, statement): return session.scalar(statement)
        async def execute(self, statement):
            statements.append(statement)
            return session.execute(statement)
        async def get(self, model, key): return session.get(model, key)
        async def commit(self): session.commit()
        def get_bind(self): return session.get_bind()

    db = Db()
    actor = replace(context(), effective_employee_no="E1", switch_session_id="switch1")
    scope = AsyncMock(return_value=None)
    monkeypatch.setattr(routes, "_project_data_scope", scope)

    async def read(**kwargs):
        return await routes.get_project_management_report_note(**{
            "cycle_id": 1, "section": "overview", "result_kind": None, "project_id": None,
            "context": actor, "db": db, **kwargs})

    async def write(content="备注", version=0, **kwargs):
        return await routes.put_project_management_report_note(routes.ReportNotePayload(content=content, version=version), **{
            "cycle_id": 1, "section": "overview", "result_kind": None, "project_id": None,
            "context": actor, "db": db, **kwargs})

    yield SimpleNamespace(db=db, session=session, routes=routes, pm=pm, actor=actor, read=read, write=write,
                          scope=scope, statements=statements, engine=engine)
    session.close()
    engine.dispose()


@pytest.mark.asyncio
async def test_report_note_real_store_reopen_clear_and_stale_versions(report_note_sqlite):
    from fastapi import HTTPException
    from sqlalchemy import select
    data = report_note_sqlite
    assert (await data.read()).model_dump() == {"content": "", "version": 0}
    assert (await data.write("  第一版  ")).model_dump() == {"content": "第一版", "version": 1}
    data.session.expunge_all()
    assert (await data.read()).content == "第一版"
    for version in (0, 2):
        with pytest.raises(HTTPException) as conflict:
            await data.write("覆盖", version)
        assert (conflict.value.status_code, conflict.value.detail) == (409, "REPORT_NOTE_CONFLICT")
        data.session.rollback()
    assert (await data.write(" \n\t ", 1)).model_dump() == {"content": "", "version": 2}
    data.session.expunge_all()
    assert (await data.read()).model_dump() == {"content": "", "version": 2}
    with pytest.raises(HTTPException) as conflict:
        await data.write("旧版首次创建", 0)
    assert conflict.value.status_code == 409
    data.session.rollback()
    assert (await data.write("再写入", 2)).version == 3
    rows = data.session.scalars(select(data.pm.PerformanceReportNote)).all()
    assert len(rows) == 1 and rows[0].content == "再写入" and rows[0].version == 3
    assert (rows[0].owner_type, rows[0].owner_ref) == ("EMPLOYEE", "E1")
    assert rows[0].created_at is not None and rows[0].updated_at is not None


@pytest.mark.asyncio
async def test_report_note_real_store_identity_and_scope_isolation(report_note_sqlite, monkeypatch):
    from dataclasses import replace
    from unittest.mock import AsyncMock
    from sqlalchemy import select
    from app.performance import management_scope, result_view_scope
    data = report_note_sqlite
    projects = [SimpleNamespace(id=p.id) for p in data.session.scalars(select(data.pm.PerformanceProject).where(data.pm.PerformanceProject.cycle_ref == "C1")).all()]
    monkeypatch.setattr(management_scope, "management_projects", AsyncMock(return_value=[(p, None) for p in projects]))
    monkeypatch.setattr(result_view_scope, "resolve_result_view_scope", AsyncMock(return_value=SimpleNamespace(
        employee_nos={"E1"}, scopes={p.id: None for p in projects}, projects=projects)))
    await data.write("基准")
    variants = [
        {"context": replace(data.actor, effective_employee_no="E2")},
        {"context": replace(data.actor, subject_type="SYSTEM_ACCOUNT", effective_employee_no=None)},
        {"cycle_id": 2}, {"section": "history"}, {"section": "dimension"},
        {"project_id": 11}, {"project_id": 12},
        {"context": replace(data.actor, management_role="hrbp")},
        {"context": replace(data.actor, management_role="project_admin")},
        {"result_kind": "team"}, {"result_kind": "focus"},
    ]
    for index, args in enumerate(variants):
        assert (await data.read(**args)).version == 0
        assert (await data.write(f"隔离{index}", **args)).version == 1
    data.session.expunge_all()
    for index, args in enumerate(variants):
        assert (await data.read(**args)).content == f"隔离{index}"
    assert (await data.read()).content == "基准"
    same_employee = replace(data.actor, subject_id=999, operator_user_id=999, switch_session_id="new-session")
    assert (await data.read(context=same_employee)).content == "基准"
    assert len(data.session.scalars(select(data.pm.PerformanceReportNote)).all()) == len(variants) + 1
    scoped = replace(data.actor, management_role="hrbp", management_project_id=11)
    await data.write("管理项目", context=scoped)
    assert (await data.read(context=replace(scoped, management_project_id=None), project_id=11)).content == "管理项目"
    assert (await data.read(context=scoped, project_id=11)).content == "管理项目"
    assert (await data.read(context=replace(scoped, management_project_id=12))).version == 0


@pytest.mark.asyncio
async def test_report_note_denies_access_before_any_note_read_or_write(report_note_sqlite):
    from dataclasses import replace
    from fastapi import HTTPException
    from sqlalchemy import func, select
    data = report_note_sqlite
    await data.write("私密")
    data.statements.clear()
    data.scope.side_effect = HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    for operation in (data.read, data.write):
        with pytest.raises(HTTPException) as error:
            await operation()
        assert error.value.status_code == 404
    assert not any("performance_report_notes" in str(s) for s in data.statements)
    data.scope.side_effect = None
    for args in (
        {"cycle_id": 999}, {"project_id": 21}, {"project_id": 999},
        {"context": replace(data.actor, management_role="hrbp", management_project_id=11), "project_id": 12},
        {"context": replace(data.actor, management_role="hrbp"), "result_kind": "team"},
    ):
        for operation in (data.read, data.write):
            with pytest.raises(HTTPException):
                await operation(**args)
    assert data.session.scalar(select(func.count()).select_from(data.pm.PerformanceReportNote)) == 1
    assert (await data.read()).content == "私密"


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["hrbp", "project_admin"])
async def test_report_note_management_uses_real_report_scope_and_denies_revoked_access(report_note_sqlite, role):
    from dataclasses import replace
    from fastapi import HTTPException
    data = report_note_sqlite
    actor = replace(data.actor, management_role=role, management_cycle_id=1, management_project_id=11)
    assert (await data.write(context=actor)).version == 1
    assert (await data.read(context=actor)).content == "备注"
    assert all(call.args[-1] == "performance.frontend.data-view" for call in data.scope.await_args_list)
    data.scope.side_effect = HTTPException(403, "PROJECT_DATA_FORBIDDEN")
    for operation in (data.read, data.write):
        with pytest.raises(HTTPException) as denied:
            await operation(context=actor)
        assert (denied.value.status_code, denied.value.detail) == (403, "PROJECT_DATA_FORBIDDEN")
    data.scope.side_effect = None
    with pytest.raises(HTTPException) as mismatch:
        await data.read(context=replace(actor, management_cycle_id=2))
    assert mismatch.value.status_code == 404


@pytest.mark.asyncio
async def test_report_note_postgresql_cas_statements_compile(report_note_sqlite):
    from sqlalchemy.dialects import postgresql
    data = report_note_sqlite
    data.db.get_bind = lambda: SimpleNamespace(dialect=postgresql.dialect())
    await data.write()
    await data.write("新版", 1)
    insert = next(s for s in data.statements if s.is_insert)
    update = next(s for s in data.statements if s.is_update)
    insert_sql = str(insert.compile(dialect=postgresql.dialect()))
    update_sql = str(update.compile(dialect=postgresql.dialect()))
    assert "ON CONFLICT (owner_type, owner_ref, cycle_id, entry_key, project_scope, section) DO NOTHING" in insert_sql
    assert "RETURNING performance_report_notes.version" in insert_sql
    assert "performance_report_notes.version =" in update_sql and "RETURNING" in update_sql
    assert (await data.read()).model_dump() == {"content": "新版", "version": 2}


def test_report_note_http_contract_rejects_forged_owner_and_invalid_inputs(report_note_sqlite):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.core.db import get_session
    from app.performance.auth_context import get_performance_access_context
    data = report_note_sqlite
    app = FastAPI()
    app.include_router(data.routes.router)
    app.dependency_overrides[get_performance_access_context] = lambda: data.actor
    app.dependency_overrides[get_session] = lambda: data.db
    with TestClient(app) as client:
        path = "/performance/project-management/report-note?cycle_id=1&section=overview"
        for body in ({"content": "伪造", "version": 0, "owner_ref": "E2"},
                     {"content": "伪造", "version": 0, "owner_type": "SYSTEM_ACCOUNT"},
                     {"content": "x" * 2001, "version": 0}, {"content": "a", "version": -1}):
            assert client.put(path, json=body).status_code == 422
        for query in ("cycle_id=0&section=overview", "cycle_id=1&section=unknown", "cycle_id=1&section=overview&result_kind=other", "cycle_id=1&section=overview&project_id=0"):
            assert client.get("/performance/project-management/report-note?" + query).status_code == 422
    assert data.session.query(data.pm.PerformanceReportNote).count() == 0
    with TestClient(app) as client:
        assert client.put(path + "&owner_ref=E2&owner_type=SYSTEM_ACCOUNT", json={"content": "真实身份", "version": 0}).json() == {"content": "真实身份", "version": 1}
        assert client.get(path + "&indicator_key=another&history_cycle_ids=2").json() == {"content": "真实身份", "version": 1}
    row = data.session.query(data.pm.PerformanceReportNote).one()
    assert (row.owner_type, row.owner_ref) == ("EMPLOYEE", "E1")


@pytest.mark.parametrize("version", [0, 1])
def test_report_note_concurrent_cas_only_one_writer(tmp_path, monkeypatch, version):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    from threading import Barrier
    from unittest.mock import AsyncMock
    from fastapi import HTTPException
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from sqlalchemy.schema import CreateTable
    from app.performance import projects_router as routes
    from app.performance.models import PerformanceReportNote

    engine = create_engine(f"sqlite:///{tmp_path / 'report-note.db'}", connect_args={"timeout": 10})
    with engine.begin() as connection:
        connection.execute(CreateTable(PerformanceReportNote.__table__, include_foreign_key_constraints=[]))
        if version:
            connection.execute(PerformanceReportNote.__table__.insert().values(
                owner_type="EMPLOYEE", owner_ref="E1", cycle_id=1, entry_key="management:default", project_scope=0,
                section="overview", content="初版", version=1))
    monkeypatch.setattr(routes, "_report_note_scope", AsyncMock(return_value=(SimpleNamespace(id=1, cycle_ref="C1"), 0, [])))
    barrier = Barrier(2)

    def writer(content):
        with Session(engine) as session:
            class Db:
                def get_bind(self): return session.get_bind()
                async def execute(self, statement):
                    barrier.wait(timeout=10)
                    return session.execute(statement)
                async def commit(self): session.commit()
            try:
                result = asyncio.run(routes.put_project_management_report_note(
                    routes.ReportNotePayload(content=content, version=version), cycle_id=1, section="overview",
                    result_kind=None, project_id=None, context=replace(context(), effective_employee_no="E1"), db=Db()))
                return result.version
            except HTTPException as error:
                assert error.detail == "REPORT_NOTE_CONFLICT"
                return error.status_code
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(writer, ["writer-a", "writer-b"]))
        assert sorted(results) == [version + 1, 409]
        with Session(engine) as session:
            rows = session.scalars(select(PerformanceReportNote)).all()
            assert len(rows) == 1 and rows[0].version == version + 1 and rows[0].content in {"writer-a", "writer-b"}
    finally:
        engine.dispose()


def test_report_note_migration_upgrade_downgrade_and_postgresql_ddl():
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, inspect
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateTable
    from app.performance.models import PerformanceReportNote

    path = Path(__file__).parents[1] / "alembic/versions/0325_performance_report_notes.py"
    spec = importlib.util.spec_from_file_location("report_note_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "0324_feishu_user_document_grants"
    engine = create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE performance_cycles (id BIGINT PRIMARY KEY)")
            connection.exec_driver_sql("INSERT INTO performance_cycles VALUES (1)")
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                inspector = inspect(connection)
                assert "performance_report_notes" in inspector.get_table_names()
                assert inspector.get_unique_constraints("performance_report_notes")[0]["column_names"] == ["owner_type", "owner_ref", "cycle_id", "entry_key", "project_scope", "section"]
                connection.exec_driver_sql("INSERT INTO performance_report_notes (owner_type, owner_ref, cycle_id, entry_key, project_scope, section, content, version) VALUES ('EMPLOYEE', 'E1', 1, 'management:default', 0, 'overview', '', 1)")
                migration.downgrade()
                assert "performance_report_notes" not in inspect(connection).get_table_names()
                assert connection.exec_driver_sql("SELECT id FROM performance_cycles").scalar_one() == 1
                migration.upgrade()
                assert connection.exec_driver_sql("SELECT count(*) FROM performance_report_notes").scalar_one() == 0
        ddl = str(CreateTable(PerformanceReportNote.__table__).compile(dialect=postgresql.dialect()))
        assert "GENERATED BY DEFAULT AS IDENTITY" in ddl and "TIMESTAMP WITH TIME ZONE" in ddl
        assert "ON DELETE CASCADE" in ddl and "uq_performance_report_note_scope" in ddl
    finally:
        engine.dispose()
