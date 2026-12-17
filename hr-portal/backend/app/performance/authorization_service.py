"""Object-level authorization, publication transfer, and immutable audit services."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.performance.models import (
    AUTHORIZATION_SNAPSHOT_STATUS_LOCKED,
    DYNAMIC_ASSIGNMENT_ACTOR_TYPE_EMPLOYEE,
    DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
    DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
    DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_HRBP,
    DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
    DYNAMIC_IDENTITY_TYPE_PROJECT_ADMIN,
    DYNAMIC_IDENTITY_TYPE_REVIEWER_360,
    DYNAMIC_IDENTITY_TYPE_SELF,
    DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE,
    PUBLICATION_TRANSFER_ACTOR_TYPES,
    SUBJECT_TYPE_PORTAL_USER,
    PerformanceAuditEvent,
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceObjectAuthorizationState,
    PerformanceNodeTask,
    PerformanceProject,
    PerformanceProjectNodeSnapshot,
    PerformancePublicationTransfer,
)
from app.performance.snapshot_service import PerformanceAuthorizationSnapshotService
from app.performance.project_administrators import is_project_administrator
from app.performance.auth_context import PerformanceAccessContext, TrustedPerformanceActor, resolve_trusted_performance_actor
from app.performance.task_authorization_service import task_handler_condition


OBJECT_ACTION_WORK_SUMMARY_READ = "WORK_SUMMARY_READ"
OBJECT_ACTION_RESULT_READ = "RESULT_READ"
OBJECT_ACTION_SELF_SUBMIT = "SELF_SUBMIT"
OBJECT_ACTION_MANAGER_REVIEW = "MANAGER_REVIEW"
OBJECT_ACTION_REVIEW_360 = "REVIEW_360"
OBJECT_ACTION_PROJECT_ADMIN = "PROJECT_ADMIN"
OBJECT_ACTION_CALIBRATE = "CALIBRATE"
OBJECT_ACTION_APPEAL_HANDLE = "APPEAL_HANDLE"
OBJECT_ACTION_PUBLISH = "PUBLISH"
OBJECT_ACTION_TRANSFER_PUBLICATION = "TRANSFER_PUBLICATION"
CYCLE_STATUS_ACTIVE = "ACTIVE"
NODE_STATUS_OPEN = "OPEN"
RECORD_STATUS_PUBLISHED = "PUBLISHED"


class PerformanceObjectAuthorizationDenied(PermissionError):
    """Raised when a caller is outside the required object-level authorization scope."""


@dataclass(frozen=True)
class ObjectAuthorizationRequest:
    cycle_ref: str
    employee_no: str
    actor_type: str
    actor_ref: str
    action: Literal[
        "WORK_SUMMARY_READ",
        "RESULT_READ",
        "SELF_SUBMIT",
        "MANAGER_REVIEW",
        "REVIEW_360",
        "PROJECT_ADMIN",
        "CALIBRATE",
        "APPEAL_HANDLE",
        "PUBLISH",
        "TRANSFER_PUBLICATION",
    ]
    cycle_status: str
    node_status: str
    record_status: str
    project_id: int | None = None
    node_id: str | None = None
    phase_id: str | None = None


@dataclass(frozen=True)
class AuditEventInput:
    event_type: str
    actor_type: str
    actor_ref: str
    cycle_ref: str | None = None
    employee_no: str | None = None
    subject_type: str | None = None
    subject_ref: str | None = None
    before_state: dict | None = None
    after_state: dict | None = None


class PerformanceObjectAuthorizationStateNotFound(ValueError):
    """Raised when an object has no server-persisted authorization state."""


async def build_object_authorization_request(
    db: AsyncSession,
    context: PerformanceAccessContext,
    *,
    cycle_ref: str,
    employee_no: str,
    action: str,
) -> ObjectAuthorizationRequest:
    """Build an authorization request from authenticated context and persisted state."""
    actor = await resolve_trusted_performance_actor(
        db, context, cycle_ref=cycle_ref, require_employee_identity=True
    )
    state = (
        await db.execute(
            select(PerformanceObjectAuthorizationState)
            .join(PerformanceAuthorizationSnapshot)
            .where(
                PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref,
                PerformanceObjectAuthorizationState.employee_no == employee_no,
            )
        )
    ).scalar_one_or_none()
    if state is None:
        raise PerformanceObjectAuthorizationStateNotFound("未找到服务端对象授权状态")
    return ObjectAuthorizationRequest(
        cycle_ref=cycle_ref,
        employee_no=employee_no,
        actor_type=actor.actor_type,
        actor_ref=actor.actor_ref,
        action=action,
        cycle_status=state.cycle_status,
        node_status=state.node_status,
        record_status=state.record_status,
    )


def _assert_process_state(request: ObjectAuthorizationRequest) -> None:
    if request.action in (OBJECT_ACTION_WORK_SUMMARY_READ, OBJECT_ACTION_RESULT_READ):
        return
    if request.cycle_status != CYCLE_STATUS_ACTIVE:
        raise PerformanceObjectAuthorizationDenied("周期当前状态不允许此操作")
    if request.node_status != NODE_STATUS_OPEN:
        raise PerformanceObjectAuthorizationDenied("当前流程节点未开放")
    if (
        request.action == OBJECT_ACTION_PUBLISH
        and request.record_status == RECORD_STATUS_PUBLISHED
    ):
        raise PerformanceObjectAuthorizationDenied("结果已发布，不允许撤回或重复发布")


def evaluate_object_authorization(
    request: ObjectAuthorizationRequest,
    scopes_by_identity: Mapping[str, set[str]],
    *,
    is_active_publication_recipient: bool,
) -> None:
    """Apply explicit-deny-first rules after caller scopes have been resolved."""
    _assert_process_state(request)

    def has_scope(identity_type: str) -> bool:
        if request.actor_type == "EMPLOYEE" and request.employee_no == request.actor_ref and identity_type != DYNAMIC_IDENTITY_TYPE_SELF:
            return False
        return request.employee_no in scopes_by_identity.get(identity_type, set())

    if request.action == OBJECT_ACTION_RESULT_READ:
        if (
            has_scope(DYNAMIC_IDENTITY_TYPE_SELF)
            and request.record_status == RECORD_STATUS_PUBLISHED
        ):
            return
        if any(
            has_scope(identity_type)
            for identity_type in (
                DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
                DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
                DYNAMIC_IDENTITY_TYPE_HRBP,
                DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
                DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
            )
        ):
            return
    elif request.action == OBJECT_ACTION_WORK_SUMMARY_READ:
        if any(
            has_scope(identity_type)
            for identity_type in (
                DYNAMIC_IDENTITY_TYPE_SELF,
                DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
                DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
                DYNAMIC_IDENTITY_TYPE_HRBP,
                DYNAMIC_IDENTITY_TYPE_REVIEWER_360,
                DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
                DYNAMIC_IDENTITY_TYPE_PROJECT_ADMIN,
                DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
            )
        ):
            return
    elif request.action == OBJECT_ACTION_SELF_SUBMIT:
        if has_scope(DYNAMIC_IDENTITY_TYPE_SELF):
            return
    elif request.action == OBJECT_ACTION_MANAGER_REVIEW:
        if has_scope(DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER):
            return
    elif request.action == OBJECT_ACTION_REVIEW_360:
        if has_scope(DYNAMIC_IDENTITY_TYPE_REVIEWER_360):
            return
    elif request.action == OBJECT_ACTION_CALIBRATE:
        if has_scope(DYNAMIC_IDENTITY_TYPE_CALIBRATOR):
            return
    elif request.action == OBJECT_ACTION_APPEAL_HANDLE:
        if has_scope(DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER):
            return
    elif request.action == OBJECT_ACTION_TRANSFER_PUBLICATION:
        if has_scope(DYNAMIC_IDENTITY_TYPE_HRBP):
            return
    elif request.action == OBJECT_ACTION_PUBLISH:
        if is_active_publication_recipient and not (request.actor_type == "EMPLOYEE" and request.actor_ref == request.employee_no):
            return
        if has_scope(DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER):
            return
    else:
        raise ValueError(f"未知对象授权动作：{request.action}")

    raise PerformanceObjectAuthorizationDenied("无权操作该周期员工记录")


class PerformanceAuditService:
    def __init__(self, db: AsyncSession):
        self.db = db

    def append_event(self, event: AuditEventInput) -> PerformanceAuditEvent:
        from app.identity_switch.service import current_switch
        call = current_switch.get()
        metadata = {} if call is None else {"identity_switch": {
            "operator_user_id": call.operator_user_id, "effective_employee_no": call.employee_no,
            "session_id": call.session_id, "request_id": call.request_id,
            "business_actor_type": event.actor_type, "business_actor_ref": event.actor_ref,
            "formal_notifications": True,
        }}
        record = PerformanceAuditEvent(
            event_type=event.event_type,
            cycle_ref=event.cycle_ref,
            employee_no=event.employee_no,
            actor_type="PORTAL_USER" if call else event.actor_type,
            actor_ref=str(call.operator_user_id) if call else event.actor_ref,
            subject_type=event.subject_type,
            subject_ref=event.subject_ref,
            before_state=event.before_state or {},
            after_state={**(event.after_state or {}), **metadata},
        )
        self.db.add(record)
        return record

    async def list_events(
        self,
        *,
        cycle_ref: str | None = None,
        employee_no: str | None = None,
    ) -> list[PerformanceAuditEvent]:
        statement = select(PerformanceAuditEvent)
        if cycle_ref is not None:
            statement = statement.where(PerformanceAuditEvent.cycle_ref == cycle_ref)
        if employee_no is not None:
            statement = statement.where(PerformanceAuditEvent.employee_no == employee_no)
        return (
            await self.db.execute(statement.order_by(PerformanceAuditEvent.event_at, PerformanceAuditEvent.id))
        ).scalars().all()


def is_unscoped_focus_group_cycle_admin(context: PerformanceAccessContext) -> bool:
    return (
        context.subject_type == SUBJECT_TYPE_PORTAL_USER
        and context.management_role is None
        and "performance.cycles.manage" in context.permission_codes
    )


@dataclass(frozen=True)
class ManagedFocusGroupScope:
    employee_nos: set[str]
    activity_names: list[str]


class PerformanceObjectAuthorizationService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.snapshot_service = PerformanceAuthorizationSnapshotService(db)

    async def resolve_managed_focus_group_scopes(self, context, *, cycle, groups):
        from fastapi import HTTPException
        from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
        from app.performance.management_scope import management_projects, named_management_actor
        from app.performance.models import PerformanceProjectMember, PerformanceProjectMemberSnapshot

        from app.performance.self_exclusion import excluded_employee_nos

        role = context.management_role
        role_keys = {"hrbp": "hrbp", "project_admin": "activity_manager"}
        if role is None:
            raise HTTPException(403, "PROJECT_DATA_FORBIDDEN")
        if role not in role_keys:
            raise HTTPException(422, "INVALID_MANAGEMENT_ROLE")
        projects = await management_projects(cycle.id, context, self.db)
        actor = await named_management_actor(context, projects[0][0], self.db)
        snapshot = await self.db.scalar(select(PerformanceAuthorizationSnapshot).where(
            PerformanceAuthorizationSnapshot.cycle_ref == cycle.cycle_ref,
            PerformanceAuthorizationSnapshot.status == AUTHORIZATION_SNAPSHOT_STATUS_LOCKED,
        ))
        if snapshot is None:
            raise PerformanceObjectAuthorizationDenied("周期授权快照尚未锁定")
        people = (await self.db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id,
        ))).scalars().all()
        people_by_no = {person.employee_no: person for person in people}
        if actor.actor_ref not in people_by_no:
            raise PerformanceObjectAuthorizationDenied("当前员工不在周期快照中")

        eligible_groups = [group for group in groups if (
            group.cycle_ref == cycle.cycle_ref and group.scope_setting_mode == 1
            and role_keys[role] in (group.roles_of_managing_scope or [])
        )]
        if not eligible_groups:
            return actor, people_by_no, {}

        cycle_hrbp_scope = role == "hrbp" and context.management_project_id is None
        members_by_project = {}
        if not cycle_hrbp_scope or any(group.tab == "project" for group in eligible_groups):
            allowed_by_project = {project.id: scope for project, scope in projects}
            member = PerformanceProjectMember
            snapshot = PerformanceProjectMemberSnapshot
            latest = select(snapshot.id).where(
                snapshot.project_id == PerformanceProject.id, snapshot.cycle_ref == cycle.cycle_ref,
            ).order_by(snapshot.snapshot_version.desc()).limit(1).correlate(PerformanceProject).scalar_subquery()
            rows = await self.db.execute(
                select(PerformanceProject.id, member.employee_no)
                .select_from(PerformanceProject)
                .join(member, member.snapshot_id == latest)
                .where(PerformanceProject.id.in_(allowed_by_project))
            )
            for project_id, employee_no in rows.all():
                allowed = allowed_by_project[project_id]
                if employee_no in people_by_no and (allowed is None or employee_no in allowed):
                    members_by_project.setdefault(project_id, set()).add(employee_no)

        if cycle_hrbp_scope and any(group.tab == "semester" for group in eligible_groups):
            hrbp_scopes = await load_cycle_hrbp_scopes(self.db, cycle.cycle_ref, actor.actor_ref)
            semester_people = {no for no, person in people_by_no.items() if matching_hrbp_employee_nos(person, hrbp_scopes)}
        else:
            semester_people = set().union(*members_by_project.values())

        excluded = await excluded_employee_nos(self.db, context, cycle.cycle_ref)
        scopes = {}
        for group in eligible_groups:
            bound = {str(value) for value in (group.activity_ids or [])}
            if group.project_ref:
                bound.add(str(group.project_ref))
            associated = [project for project, _ in projects if str(project.id) in bound or project.project_ref in bound]
            employee_nos = set().union(*(members_by_project.get(project.id, set()) for project in associated)) if group.tab == "project" else semester_people
            if employee_nos:
                scopes[group.id] = ManagedFocusGroupScope(employee_nos - excluded, [project.name for project in associated])
        return actor, people_by_no, scopes

    async def resolve_focus_group_member_scope(self, context, *, cycle_ref, group):
        from app.performance.assessment_roles import ROLE_LINE_MANAGER
        from app.performance.auth_context import PerformanceIdentityMappingNotFound
        from app.performance.hrbp_scope_service import load_cycle_hrbp_scopes, matching_hrbp_employee_nos
        from app.performance.models import (
            PerformanceRole, PerformanceProjectMember,
            PerformanceProjectMemberSnapshot, DYNAMIC_ASSIGNMENT_TARGET_TYPE_PROJECT,
        )
        from app.performance.seed import PERFORMANCE_HRBP_ROLE_CODE, PERFORMANCE_PROJECT_ADMIN_ROLE_CODE

        if context.management_role is not None:
            raise PerformanceObjectAuthorizationDenied("必须按所选管理身份校验人员组范围")
        if group.cycle_ref != cycle_ref or group.scope_setting_mode != 1:
            raise PerformanceObjectAuthorizationDenied("该人员组不允许手动维护成员")
        snapshot = await self.db.scalar(select(PerformanceAuthorizationSnapshot).where(
            PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref,
        ))
        if snapshot is None or snapshot.status != AUTHORIZATION_SNAPSHOT_STATUS_LOCKED:
            raise PerformanceObjectAuthorizationDenied("周期授权快照尚未锁定")
        people = list((await self.db.execute(select(PerformanceAuthorizationSnapshotPerson).where(
            PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id,
        ))).scalars().all())
        from app.performance.self_exclusion import excluded_employee_nos

        excluded = await excluded_employee_nos(self.db, context, cycle_ref)
        if is_unscoped_focus_group_cycle_admin(context):
            return TrustedPerformanceActor(
                actor_type=SUBJECT_TYPE_PORTAL_USER,
                actor_ref=str(context.subject_id),
            ), [person for person in people if person.employee_no not in excluded]
        try:
            actor = await resolve_trusted_performance_actor(
                self.db, context, cycle_ref=cycle_ref, require_employee_identity=True,
            )
        except PerformanceIdentityMappingNotFound as exc:
            raise PerformanceObjectAuthorizationDenied(str(exc)) from exc
        if actor.actor_type != "EMPLOYEE":
            raise PerformanceObjectAuthorizationDenied("必须使用可信员工身份")
        if not any(person.employee_no == actor.actor_ref for person in people):
            raise PerformanceObjectAuthorizationDenied("当前员工不在周期快照中")
        roles = list((await self.db.execute(select(PerformanceRole).where(
            PerformanceRole.is_active.is_(True), PerformanceRole.is_system.is_(True),
        ))).scalars().all())
        enabled = {role.code for role in roles if role.is_active and role.is_system and (
            role.role_type == "ASSESSMENT" if role.code == ROLE_LINE_MANAGER else role.role_type == "MANAGEMENT"
        )}
        selected = set(group.roles_of_managing_scope or [])
        project_scope = group.tab == "project"
        scope = set()
        projects = []
        if project_scope or ("activity_manager" in selected and PERFORMANCE_PROJECT_ADMIN_ROLE_CODE in enabled):
            statement = select(PerformanceProject).where(PerformanceProject.cycle_ref == cycle_ref)
            projects = list((await self.db.execute(statement)).scalars().all())
        bound = set(str(value) for value in (group.activity_ids or []))
        if group.project_ref:
            bound.add(str(group.project_ref))
        if group.tab == "project":
            projects = [project for project in projects if str(project.id) in bound or project.project_ref in bound]
        configured = await load_cycle_hrbp_scopes(self.db, cycle_ref, actor.actor_ref) if (
            "hrbp" in selected and PERFORMANCE_HRBP_ROLE_CODE in enabled
        ) else []
        project_members = {}
        for project in projects:
            member_snapshot = await self.db.scalar(select(PerformanceProjectMemberSnapshot).where(
                PerformanceProjectMemberSnapshot.project_id == project.id,
                PerformanceProjectMemberSnapshot.cycle_ref == cycle_ref,
            ).order_by(PerformanceProjectMemberSnapshot.snapshot_version.desc()).limit(1))
            use_project_hrbp = group.tab == "project" and configured
            members = (await self.db.execute(select(PerformanceProjectMember if use_project_hrbp else PerformanceProjectMember.employee_no).where(
                PerformanceProjectMember.snapshot_id == member_snapshot.id,
            ))).scalars().all() if member_snapshot else []
            if use_project_hrbp:
                project_members[project.id] = {member.employee_no for member in members}
                scope.update(member.employee_no for member in members if matching_hrbp_employee_nos(member, configured))
            else:
                project_members[project.id] = set(members)
        if "leader" in selected and ROLE_LINE_MANAGER in enabled:
            resolved = await self.snapshot_service.resolve_scopes(
                cycle_ref, actor_type=actor.actor_type, actor_ref=actor.actor_ref,
                identity_type=DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
            )
            # A manually assigned DIRECT_MANAGER cannot replace the frozen reporting relationship.
            direct = {person.employee_no for person in people if person.direct_supervisor_employee_no == actor.actor_ref}
            leader_scope = {item.target_ref for item in resolved if item.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE} & direct
            if "inner_leader" in selected:
                # 「仅组内成员的实线上级」：实线上级解析结果只保留属于组内成员范围的人。
                # 组内成员 = 项目版所关联评估项目的成员并集；否则 = 当前人员组已维护的成员。
                inner = set().union(*project_members.values()) if group.tab == "project" and project_members else set(group.employee_nos or [])
                leader_scope &= inner
            scope |= leader_scope
        if configured and group.tab != "project":
            scope.update(person.employee_no for person in people if matching_hrbp_employee_nos(person, configured))
        if "activity_manager" in selected and PERFORMANCE_PROJECT_ADMIN_ROLE_CODE in enabled:
            resolved = await self.snapshot_service.resolve_scopes(
                cycle_ref, actor_type=actor.actor_type, actor_ref=actor.actor_ref,
                identity_type=DYNAMIC_IDENTITY_TYPE_PROJECT_ADMIN,
            )
            assigned = {item.target_ref for item in resolved if item.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_PROJECT}
            for project in projects:
                if str(project.id) in assigned or project.project_ref in assigned or (
                    is_project_administrator(project, actor.actor_ref)
                ):
                    scope |= project_members[project.id]
        if project_scope:
            scope &= set().union(*project_members.values()) if project_members else set()
        scope &= {person.employee_no for person in people}
        if not scope:
            raise PerformanceObjectAuthorizationDenied("无权维护该人员组成员")
        return actor, [person for person in people if person.employee_no in scope and person.employee_no not in excluded]

    async def require_locked_snapshot(self, cycle_ref: str) -> None:
        snapshot = (
            await self.db.execute(
                select(PerformanceAuthorizationSnapshot).where(
                    PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref
                )
            )
        ).scalar_one_or_none()
        if snapshot is None:
            raise PerformanceObjectAuthorizationDenied("未找到周期授权快照")
        if snapshot.status != AUTHORIZATION_SNAPSHOT_STATUS_LOCKED:
            raise PerformanceObjectAuthorizationDenied("周期授权快照尚未锁定")

    async def authorize(self, request: ObjectAuthorizationRequest) -> None:
        await self.require_locked_snapshot(request.cycle_ref)
        if request.action == OBJECT_ACTION_CALIBRATE and request.actor_type == "EMPLOYEE" and request.employee_no == request.actor_ref:
            raise PerformanceObjectAuthorizationDenied("无权校准该员工")
        if request.action == OBJECT_ACTION_CALIBRATE and any(value is not None for value in (request.project_id, request.node_id, request.phase_id)):
            await self._authorize_project_calibration(request)
            return

        scopes_by_identity = await self._resolve_employee_scopes(request)
        active_transfer = None
        if request.action == OBJECT_ACTION_PUBLISH:
            active_transfer = (
                await self.db.execute(
                    select(PerformancePublicationTransfer).where(
                        PerformancePublicationTransfer.cycle_ref == request.cycle_ref,
                        PerformancePublicationTransfer.employee_no == request.employee_no,
                        PerformancePublicationTransfer.is_active.is_(True),
                    )
                )
            ).scalar_one_or_none()
        is_active_publication_recipient = bool(
            active_transfer
            and active_transfer.recipient_type == request.actor_type
            and active_transfer.recipient_ref == request.actor_ref
        )
        if active_transfer is not None and not is_active_publication_recipient:
            scopes_by_identity[DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER] = set()

        evaluate_object_authorization(
            request,
            scopes_by_identity,
            is_active_publication_recipient=is_active_publication_recipient,
        )

    async def authorize_context(
        self,
        context: PerformanceAccessContext,
        *,
        cycle_ref: str,
        employee_no: str,
        action: str,
    ) -> ObjectAuthorizationRequest:
        """Only supported object-authorization entry point for business routes."""
        request = await build_object_authorization_request(
            self.db,
            context,
            cycle_ref=cycle_ref,
            employee_no=employee_no,
            action=action,
        )
        await self.authorize(request)
        return request

    async def _authorize_project_calibration(self, request):
        from app.performance.calibration_service import calibration_task_scope

        if request.actor_type != "EMPLOYEE" or not request.project_id or not request.node_id or not request.phase_id:
            raise PerformanceObjectAuthorizationDenied("校准身份缺少项目节点或阶段范围")
        row = (await self.db.execute(select(PerformanceNodeTask, PerformanceProjectNodeSnapshot).join(PerformanceProjectNodeSnapshot, PerformanceProjectNodeSnapshot.id == PerformanceNodeTask.node_snapshot_id).join(PerformanceProject, PerformanceProject.id == PerformanceNodeTask.project_id).where(
            PerformanceProject.id == request.project_id,
            PerformanceProject.status == "STARTED",
            PerformanceProject.cycle_ref == request.cycle_ref,
            PerformanceNodeTask.task_kind == "calibration",
            PerformanceNodeTask.target_employee_no == request.employee_no,
            task_handler_condition(request.actor_ref),
            PerformanceNodeTask.phase_id == request.phase_id,
            PerformanceNodeTask.revoked_at.is_(None),
            PerformanceProjectNodeSnapshot.node_id == request.node_id,
        ))).first()
        if row is None or not calibration_task_scope(*row):
            raise PerformanceObjectAuthorizationDenied("无权操作该项目校准阶段范围")
        _assert_process_state(request)

    async def authorize_dynamic_scope(
        self,
        *,
        cycle_ref: str,
        actor_type: str,
        actor_ref: str,
        identity_type: str,
        target_type: str,
        target_ref: str,
        action: str,
        cycle_status: str,
        node_status: str,
        record_status: str,
    ) -> None:
        snapshot = (
            await self.db.execute(
                select(PerformanceAuthorizationSnapshot).where(
                    PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref
                )
            )
        ).scalar_one_or_none()
        if snapshot is None:
            raise PerformanceObjectAuthorizationDenied("未找到周期授权快照")
        if snapshot.status != AUTHORIZATION_SNAPSHOT_STATUS_LOCKED:
            raise PerformanceObjectAuthorizationDenied("周期授权快照尚未锁定")
        _assert_process_state(
            ObjectAuthorizationRequest(
                cycle_ref=cycle_ref,
                employee_no=target_ref,
                actor_type=actor_type,
                actor_ref=actor_ref,
                action=action,
                cycle_status=cycle_status,
                node_status=node_status,
                record_status=record_status,
            )
        )
        scopes = await self.snapshot_service.resolve_scopes(
            cycle_ref,
            actor_type=actor_type,
            actor_ref=actor_ref,
            identity_type=identity_type,
        )
        if not any(
            scope.target_type == target_type and scope.target_ref == target_ref
            for scope in scopes
        ):
            raise PerformanceObjectAuthorizationDenied("无权操作该动态身份范围")
    async def _resolve_employee_scopes(
        self,
        request: ObjectAuthorizationRequest,
    ) -> dict[str, set[str]]:
        identities = (
            DYNAMIC_IDENTITY_TYPE_SELF,
            DYNAMIC_IDENTITY_TYPE_DIRECT_MANAGER,
            DYNAMIC_IDENTITY_TYPE_INDIRECT_MANAGER,
            DYNAMIC_IDENTITY_TYPE_REVIEWER_360,
            DYNAMIC_IDENTITY_TYPE_CALIBRATOR,
            DYNAMIC_IDENTITY_TYPE_PROJECT_ADMIN,
            DYNAMIC_IDENTITY_TYPE_APPEAL_HANDLER,
        )
        options = {}
        if request.action in (OBJECT_ACTION_RESULT_READ, OBJECT_ACTION_WORK_SUMMARY_READ, OBJECT_ACTION_TRANSFER_PUBLICATION):
            identities += (DYNAMIC_IDENTITY_TYPE_HRBP,)
            if request.project_id is not None:
                from app.performance.models import PerformanceProjectMember, PerformanceProjectMemberSnapshot

                latest = select(PerformanceProjectMemberSnapshot.id).where(
                    PerformanceProjectMemberSnapshot.project_id == request.project_id,
                    PerformanceProjectMemberSnapshot.cycle_ref == request.cycle_ref,
                ).order_by(PerformanceProjectMemberSnapshot.id.desc()).limit(1).scalar_subquery()
                member = await self.db.scalar(select(PerformanceProjectMember).where(
                    PerformanceProjectMember.snapshot_id == latest,
                    PerformanceProjectMember.employee_no == request.employee_no,
                ))
                options["hrbp_members"] = [member] if member is not None else []
        scopes_by_identity = await self.snapshot_service.resolve_scopes_batch(
            request.cycle_ref, actor_type=request.actor_type,
            actor_ref=request.actor_ref, identity_types=identities, **options,
        )
        return {
            identity: {scope.target_ref for scope in scopes if scope.target_type == DYNAMIC_ASSIGNMENT_TARGET_TYPE_EMPLOYEE}
            for identity, scopes in scopes_by_identity.items()
        }


class PerformancePublicationTransferService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.authorization = PerformanceObjectAuthorizationService(db)
        self.audit = PerformanceAuditService(db)

    async def transfer_publication(
        self,
        request: ObjectAuthorizationRequest,
        *,
        recipient_type: str,
        recipient_ref: str,
        reason: str,
    ) -> PerformancePublicationTransfer:
        if request.action != OBJECT_ACTION_TRANSFER_PUBLICATION:
            raise ValueError("发布转交必须使用 TRANSFER_PUBLICATION 授权动作")
        if recipient_type not in PUBLICATION_TRANSFER_ACTOR_TYPES:
            raise ValueError("发布接收人必须是指定个人")
        recipient_ref = recipient_ref.strip()
        reason = reason.strip()
        if not recipient_ref or not reason:
            raise ValueError("发布转交必须填写接收人和原因")

        await self.authorization.authorize(request)
        snapshot = (
            await self.db.execute(
                select(PerformanceAuthorizationSnapshot).where(
                    PerformanceAuthorizationSnapshot.cycle_ref == request.cycle_ref
                )
            )
        ).scalar_one()
        person = (
            await self.db.execute(
                select(PerformanceAuthorizationSnapshotPerson).where(
                    PerformanceAuthorizationSnapshotPerson.snapshot_id == snapshot.id,
                    PerformanceAuthorizationSnapshotPerson.employee_no == request.employee_no,
                )
            )
        ).scalar_one_or_none()
        if person is None or not person.direct_supervisor_employee_no:
            raise PerformanceObjectAuthorizationDenied("员工缺少锁定的直属上级快照")

        active_transfer = (
            await self.db.execute(
                select(PerformancePublicationTransfer)
                .where(
                    PerformancePublicationTransfer.cycle_ref == request.cycle_ref,
                    PerformancePublicationTransfer.employee_no == request.employee_no,
                    PerformancePublicationTransfer.is_active.is_(True),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if active_transfer is not None:
            active_transfer.is_active = False
            before_state = {
                "effective_publisher": {
                    "actor_type": active_transfer.recipient_type,
                    "actor_ref": active_transfer.recipient_ref,
                },
                "previous_transfer_id": active_transfer.id,
            }
        else:
            before_state = {
                "effective_publisher": {
                    "actor_type": DYNAMIC_ASSIGNMENT_ACTOR_TYPE_EMPLOYEE,
                    "actor_ref": person.direct_supervisor_employee_no,
                },
                "previous_transfer_id": None,
            }

        transfer = PerformancePublicationTransfer(
            cycle_ref=request.cycle_ref,
            employee_no=request.employee_no,
            original_direct_supervisor_employee_no=person.direct_supervisor_employee_no,
            transferred_by_type=request.actor_type,
            transferred_by_ref=request.actor_ref,
            recipient_type=recipient_type,
            recipient_ref=recipient_ref,
            reason=reason,
            is_active=True,
            transferred_at=datetime.now(UTC),
        )
        self.db.add(transfer)
        await self.db.flush()
        after_state = {
            "effective_publisher": {
                "actor_type": recipient_type,
                "actor_ref": recipient_ref,
            },
            "original_direct_supervisor_employee_no": person.direct_supervisor_employee_no,
            "reason": reason,
            "transfer_id": transfer.id,
        }
        self.audit.append_event(
            AuditEventInput(
                event_type="RESULT_PUBLICATION_TRANSFERRED",
                cycle_ref=request.cycle_ref,
                employee_no=request.employee_no,
                actor_type=request.actor_type,
                actor_ref=request.actor_ref,
                subject_type=recipient_type,
                subject_ref=recipient_ref,
                before_state=before_state,
                after_state=after_state,
            )
        )
        await self.db.commit()
        await self.db.refresh(transfer)
        return transfer
