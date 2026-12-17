"""Authentication and authorization context for the performance application."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Literal

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from jose import JWTError
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.employee_roster_contract import EmployeeRosterContractError, employee_roster_table, normalize_employee_no
from app.core.db import get_session
from app.core.config import settings
from app.core.deps import bearer_scheme, user_has_op
from app.core.jwt import (
    TOKEN_SUBJECT_TYPE_PERFORMANCE_EMPLOYEE,
    TOKEN_SUBJECT_TYPE_PERFORMANCE_SYSTEM_ACCOUNT,
    TOKEN_SUBJECT_TYPE_PORTAL_USER,
    decode_token_payload,
)
from app.performance.models import (
    PerformanceAuthRule,
    PerformanceAuthorizationSnapshot,
    PerformanceAuthorizationSnapshotPerson,
    PerformanceIdentityLink,
    PerformancePermission,
    PerformanceRole,
    PerformanceRoleAssignment,
    PerformanceRolePermission,
    PerformanceSystemAccount,
    SUBJECT_TYPE_EMPLOYEE,
    SUBJECT_TYPE_PORTAL_USER,
    SUBJECT_TYPE_SYSTEM_ACCOUNT,
)
from app.users.models import User


@dataclass(frozen=True)
class PerformanceRoleGrant:
    code: str
    scope_type: str
    scope_ref: str
    source: str = field(default="assignment", compare=False)


@dataclass(frozen=True)
class PerformanceAccessContext:
    subject_type: Literal["PORTAL_USER", "SYSTEM_ACCOUNT", "EMPLOYEE"]
    subject_id: int
    display_name: str
    account_type: str | None
    portal_entry_permissions: tuple[str, ...]
    role_grants: tuple[PerformanceRoleGrant, ...]
    permission_codes: tuple[str, ...]
    effective_employee_no: str | None = None
    operator_user_id: int | None = None
    switch_session_id: str | None = None
    management_role: str | None = None
    management_cycle_id: int | None = None
    management_project_id: int | None = None
    can_switch_to_portal: bool = False
    feishu_employee_session: bool = False
    employee_grant_subject_id: int | None = None


def management_request_context(request, context):
    query = getattr(request, "query_params", {})
    role = query.get("management_role")
    if role is None:
        return context
    if role not in {"hrbp", "project_admin"}:
        raise HTTPException(status_code=422, detail="INVALID_MANAGEMENT_ROLE")
    path = getattr(request, "path_params", {})
    values = {}
    for key in ("cycle_id", "project_id"):
        raw = path.get(key, query.get(key))
        try:
            value = int(raw) if raw is not None else None
            if value is not None and value < 1:
                raise ValueError
        except (ValueError, TypeError):
            raise HTTPException(status_code=422, detail="INVALID_MANAGEMENT_SCOPE") from None
        if key in path and key in query and str(path[key]) != query[key]:
            raise HTTPException(status_code=404, detail="PROJECT_NOT_FOUND" if key == "project_id" else "CYCLE_NOT_FOUND")
        values[f"management_{key}"] = value
    return replace(context, management_role=role, **values)


@dataclass(frozen=True)
class TrustedPerformanceActor:
    actor_type: Literal["EMPLOYEE", "PORTAL_USER", "SYSTEM_ACCOUNT"]
    actor_ref: str


class PerformanceIdentityMappingNotFound(ValueError):
    """Raised when a Portal user has no authorized employee identity for a cycle."""


class PerformanceIdentityMappingConflict(PerformanceIdentityMappingNotFound):
    """Raised when trusted identity sources disagree or are ambiguous."""


def performance_admin_preview_enabled(context: PerformanceAccessContext) -> bool:
    if getattr(context, "management_role", None):
        return False
    if getattr(context, "effective_employee_no", None):
        return False
    if settings.APP_ENV.lower() != "dev" or not settings.PERFORMANCE_DEV_ADMIN_DEBUG:
        return False
    return (
        context.subject_type == SUBJECT_TYPE_SYSTEM_ACCOUNT
        or "performance.cycles.manage" in context.permission_codes
        or "performance.projects.manage" in context.permission_codes
    )


async def resolve_performance_employee_no(db: AsyncSession, context: PerformanceAccessContext) -> str | None:
    if context.subject_type == SUBJECT_TYPE_SYSTEM_ACCOUNT:
        return None
    if context.effective_employee_no:
        return context.effective_employee_no
    if context.subject_type != SUBJECT_TYPE_PORTAL_USER:
        return None

    linked_employee_no = (await db.execute(select(PerformanceIdentityLink.employee_no).where(
        PerformanceIdentityLink.portal_user_id == context.subject_id,
        PerformanceIdentityLink.is_active.is_(True),
    ))).scalar_one_or_none()
    user = await db.get(User, context.subject_id)
    if user is None or not user.is_active:
        return None
    email = str(user.email or "").strip().lower()
    email_employee_no = None
    if email:
        try:
            roster = employee_roster_table()
        except EmployeeRosterContractError:
            roster = None
        if roster is not None and "corporate_email" in roster.c and "employee_no" in roster.c:
            matches = (await db.execute(select(roster.c.employee_no).where(
                func.lower(func.trim(cast(roster.c.corporate_email, String))) == email,
            ).limit(2))).scalars().all()
            if len(matches) > 1:
                raise PerformanceIdentityMappingConflict("邮箱匹配到多个花名册人员")
            if matches:
                email_employee_no = normalize_employee_no(matches[0])
        if email_employee_no:
            other_user = (await db.execute(select(User.id).where(
                User.is_active.is_(True),
                User.id != context.subject_id,
                func.lower(func.trim(User.email)) == email,
            ).limit(1))).scalar_one_or_none()
            if other_user is not None:
                raise PerformanceIdentityMappingConflict("Portal 用户邮箱存在冲突")
    if linked_employee_no and email_employee_no and linked_employee_no != email_employee_no:
        raise PerformanceIdentityMappingConflict("人工绑定与邮箱匹配的员工不一致")
    employee_no = linked_employee_no or email_employee_no
    if not employee_no:
        snapshot_matches = (await db.execute(select(PerformanceAuthorizationSnapshotPerson.employee_no).where(
            PerformanceAuthorizationSnapshotPerson.portal_user_id == context.subject_id,
        ).distinct())).scalars().all()
        if len(snapshot_matches) > 1:
            raise PerformanceIdentityMappingConflict("历史快照绑定到多个员工")
        employee_no = normalize_employee_no(snapshot_matches[0]) if snapshot_matches else None
    if not employee_no:
        return None
    other_link = (await db.execute(select(PerformanceIdentityLink.portal_user_id).where(
        PerformanceIdentityLink.employee_no == employee_no,
        PerformanceIdentityLink.portal_user_id != context.subject_id,
        PerformanceIdentityLink.is_active.is_(True),
    ))).scalar_one_or_none()
    if other_link is not None:
        raise PerformanceIdentityMappingConflict("员工已绑定其他 Portal 用户")
    return employee_no


def employee_no_in_cycle(context: PerformanceAccessContext, employee_no: str | None, people) -> str | None:
    """Confirm membership without changing frozen people or organization relationships."""
    if context.subject_type == SUBJECT_TYPE_SYSTEM_ACCOUNT:
        return None
    if context.effective_employee_no:
        if context.feishu_employee_session:
            return employee_no if sum(p.employee_no == employee_no for p in people) == 1 else None
        return employee_no
    bound_refs = {person.employee_no for person in people if getattr(person, "portal_user_id", None) == context.subject_id}
    if employee_no is None:
        return next(iter(bound_refs)) if len(bound_refs) == 1 else None
    if bound_refs and bound_refs != {employee_no}:
        return None
    candidates = [person for person in people if person.employee_no == employee_no]
    if len(candidates) != 1 or getattr(candidates[0], "portal_user_id", None) not in (None, context.subject_id):
        return None
    return employee_no


async def resolve_trusted_performance_actor(
    db: AsyncSession,
    context: PerformanceAccessContext,
    *,
    cycle_ref: str | None = None,
    require_employee_identity: bool = False,
) -> TrustedPerformanceActor:
    """Derive a performance actor from the authenticated server-side context only."""
    if context.subject_type == SUBJECT_TYPE_SYSTEM_ACCOUNT:
        return TrustedPerformanceActor(
            actor_type=SUBJECT_TYPE_SYSTEM_ACCOUNT,
            actor_ref=str(context.subject_id),
        )
    try:
        employee_no = await resolve_performance_employee_no(db, context)
    except PerformanceIdentityMappingConflict:
        if require_employee_identity:
            raise
        return TrustedPerformanceActor(actor_type=SUBJECT_TYPE_PORTAL_USER, actor_ref=str(context.subject_id))
    if require_employee_identity and not employee_no:
        raise PerformanceIdentityMappingNotFound("缺少有效员工身份")
    if cycle_ref is not None and (context.feishu_employee_session or not context.effective_employee_no):
        people = (await db.execute(select(PerformanceAuthorizationSnapshotPerson).join(
            PerformanceAuthorizationSnapshot,
            PerformanceAuthorizationSnapshot.id == PerformanceAuthorizationSnapshotPerson.snapshot_id,
        ).where(
            PerformanceAuthorizationSnapshot.cycle_ref == cycle_ref,
            or_(
                PerformanceAuthorizationSnapshotPerson.portal_user_id == context.subject_id,
                PerformanceAuthorizationSnapshotPerson.employee_no == employee_no if employee_no else False,
            ),
        ))).scalars().all()
        employee_no = employee_no_in_cycle(context, employee_no, people)
    if employee_no:
        return TrustedPerformanceActor(actor_type="EMPLOYEE", actor_ref=employee_no)
    if require_employee_identity:
        raise PerformanceIdentityMappingNotFound("当前员工不在该周期的绩效员工快照中")
    if context.subject_type == "EMPLOYEE":
        raise HTTPException(403, "当前员工不在该周期的绩效员工快照中")
    return TrustedPerformanceActor(actor_type=SUBJECT_TYPE_PORTAL_USER, actor_ref=str(context.subject_id))


async def resolve_performance_viewers(db, context, cycle_ref=None):
    operator_id = context.operator_user_id
    if bool(operator_id) != bool(context.switch_session_id) or (operator_id and not context.effective_employee_no):
        raise PerformanceIdentityMappingNotFound("无效切换身份")
    effective = await resolve_trusted_performance_actor(
        db, context, cycle_ref=cycle_ref, require_employee_identity=True,
    )
    if effective.actor_type != SUBJECT_TYPE_EMPLOYEE or not effective.actor_ref:
        raise PerformanceIdentityMappingNotFound("缺少有效员工身份")
    if not operator_id:
        return effective.actor_ref, effective.actor_ref
    operator = PerformanceAccessContext(SUBJECT_TYPE_PORTAL_USER, operator_id, "", None, (), (), ())
    original = await resolve_trusted_performance_actor(
        db, operator, cycle_ref=cycle_ref, require_employee_identity=True,
    )
    if original.actor_type != SUBJECT_TYPE_EMPLOYEE or not original.actor_ref:
        raise PerformanceIdentityMappingNotFound("缺少操作者员工身份")
    return original.actor_ref, effective.actor_ref


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def load_active_authorization(
    db: AsyncSession,
    subject_type: str,
    subject_id: int,
    *,
    subject_employee_no: str | None = None,
) -> tuple[tuple[PerformanceRoleGrant, ...], tuple[str, ...]]:
    """Load active roles and permissions at request time instead of caching them in JWT."""
    if subject_type == SUBJECT_TYPE_EMPLOYEE and not subject_employee_no:
        return (), ()
    now = datetime.now(UTC)
    assignment_filter = (
        PerformanceRoleAssignment.subject_type == subject_type,
        PerformanceRoleAssignment.subject_id == subject_id,
        PerformanceRoleAssignment.is_active.is_(True),
        PerformanceRole.is_active.is_(True),
        PerformanceRole.role_type == "MANAGEMENT",
        or_(
            PerformanceRoleAssignment.starts_at.is_(None),
            PerformanceRoleAssignment.starts_at <= now,
        ),
        or_(
            PerformanceRoleAssignment.ends_at.is_(None),
            PerformanceRoleAssignment.ends_at > now,
        ),
    )
    if subject_type == SUBJECT_TYPE_EMPLOYEE:
        assignment_filter += (PerformanceRoleAssignment.subject_employee_no == subject_employee_no,)
    role_rows = (
        await db.execute(
            select(
                PerformanceRole.id,
                PerformanceRole.code,
                PerformanceRoleAssignment.scope_type,
                PerformanceRoleAssignment.scope_ref,
            )
            .join(
                PerformanceRole,
                PerformanceRole.id == PerformanceRoleAssignment.role_id,
            )
            .where(*assignment_filter)
            .order_by(
                PerformanceRole.code,
                PerformanceRoleAssignment.scope_type,
                PerformanceRoleAssignment.scope_ref,
            )
        )
    ).all()
    resolved_rows = [(row.id, row.code, row.scope_type, row.scope_ref, "assignment") for row in role_rows]
    if subject_type == SUBJECT_TYPE_PORTAL_USER:
        from app.performance.auth_rule_service import matching_roles
        rule_rows = (await db.execute(select(PerformanceAuthRule, PerformanceRole.id, PerformanceRole.code).join(
            PerformanceRole, PerformanceRole.id == PerformanceAuthRule.role_id,
        ).where(PerformanceAuthRule.is_active.is_(True), PerformanceRole.is_active.is_(True),
                PerformanceRole.is_system.is_(False), PerformanceRole.role_type == "MANAGEMENT"))).all()
        if rule_rows:
            identity_context = PerformanceAccessContext(subject_type, subject_id, "", None, (), (), ())
            try:
                employee_no = await resolve_performance_employee_no(db, identity_context)
            except PerformanceIdentityMappingConflict:
                employee_no = None
            try:
                matched = await matching_roles(db, employee_no, rule_rows)
            except HTTPException as exc:
                if exc.status_code != 503:
                    raise
                matched = []
            resolved_rows.extend((role_id, code, "GLOBAL", "GLOBAL", "rule") for role_id, code in matched)
    role_grants = tuple(dict.fromkeys(
        PerformanceRoleGrant(code=code, scope_type=scope_type, scope_ref=scope_ref, source=source)
        for _, code, scope_type, scope_ref, source in resolved_rows
    ))
    role_ids = sorted({role_id for role_id, _, _, _, _ in resolved_rows})
    if not role_ids:
        return role_grants, ()

    permission_rows = (
        await db.execute(
            select(PerformancePermission.code)
            .join(
                PerformanceRolePermission,
                PerformanceRolePermission.permission_id == PerformancePermission.id,
            )
            .where(PerformanceRolePermission.role_id.in_(role_ids))
            .distinct()
            .order_by(PerformancePermission.code)
        )
    ).scalars().all()
    return role_grants, tuple(permission_rows)


async def _portal_context(db, user, employee=None):
    from app.auth.performance_employee import login_allowed

    if employee is None and not await user_has_op(user, db, "performance.app", "V"):
        raise HTTPException(403, "无绩效应用入口权限")
    grants, codes = await load_active_authorization(db, SUBJECT_TYPE_PORTAL_USER, user.id)
    return PerformanceAccessContext(
        SUBJECT_TYPE_PORTAL_USER, user.id, (employee.name or employee.employee_no) if employee else user.display_name, None,
        ("performance.app",), grants, codes, effective_employee_no=employee.employee_no if employee else None,
        can_switch_to_portal=login_allowed(user), feishu_employee_session=employee is not None,
    )


def _performance_claims(creds):
    if creds is None or not creds.credentials:
        raise _unauthorized("未登录")
    try:
        payload = decode_token_payload(creds.credentials)
        subject_id = int(payload["sub"])
    except (JWTError, KeyError, TypeError, ValueError) as exc:
        raise _unauthorized("登录态无效或已过期") from exc

    return payload, subject_id, payload.get("subject_type", TOKEN_SUBJECT_TYPE_PORTAL_USER)


async def _feishu_identity(db, subject_id, payload):
    from app.auth.performance_employee import session_employee, trusted_portal_user
    from app.auth.performance_feishu_oauth import require_app
    require_app()
    binding = payload.get("roster_binding")
    if not isinstance(binding, str) or len(binding) != 64:
        raise _unauthorized("员工身份凭证无效")
    employee = await session_employee(db, subject_id, binding)
    return employee, await trusted_portal_user(db, employee)


async def performance_feishu_context(db, employee, user):
    context = await _portal_context(db, user, employee) if user else PerformanceAccessContext(
        "EMPLOYEE", -employee.id, employee.name or employee.employee_no, None, ("performance.app",), (), (),
        effective_employee_no=employee.employee_no, feishu_employee_session=True,
    )
    grants, codes = await load_active_authorization(
        db, SUBJECT_TYPE_EMPLOYEE, employee.id, subject_employee_no=employee.employee_no,
    )
    return replace(context, employee_grant_subject_id=employee.id,
        role_grants=tuple(dict.fromkeys((*context.role_grants, *grants))),
        permission_codes=tuple(dict.fromkeys((*context.permission_codes, *codes))))


async def _active_portal_user(db, user_id):
    user = await db.get(User, user_id)
    if user is None:
        raise _unauthorized("账号不存在")
    if not user.is_active:
        raise _unauthorized("账号已被禁用")
    return user


async def _switch_operator(db, payload, subject_id, token_subject_type):
    if token_subject_type == TOKEN_SUBJECT_TYPE_PORTAL_USER:
        return await _active_portal_user(db, subject_id)
    if token_subject_type == TOKEN_SUBJECT_TYPE_PERFORMANCE_EMPLOYEE:
        _, user = await _feishu_identity(db, subject_id, payload)
        if user:
            return user
        from app.identity_switch.service import fail
        fail("SWITCH_OPERATOR_UNLINKED", "当前员工未关联唯一有效的 Portal 操作者")
    raise _unauthorized("身份切换仅支持 Portal 操作者")


async def performance_switch_operator(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_session),
):
    user = await _switch_operator(db, *_performance_claims(creds))
    request.state.user = user
    return user


async def get_performance_access_context(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_session),
) -> PerformanceAccessContext:
    payload, subject_id, token_subject_type = _performance_claims(creds)
    secret = getattr(request, "headers", {}).get("X-App-Switch-Session")
    if secret is not None:
        from app.identity_switch.context import switched_context
        operator = await _switch_operator(db, payload, subject_id, token_subject_type)
        context = await switched_context(db, operator, secret, request)
    elif token_subject_type == TOKEN_SUBJECT_TYPE_PERFORMANCE_EMPLOYEE:
        employee, user = await _feishu_identity(db, subject_id, payload)
        context = await performance_feishu_context(db, employee, user)
    elif token_subject_type == TOKEN_SUBJECT_TYPE_PERFORMANCE_SYSTEM_ACCOUNT:
        account = await db.get(PerformanceSystemAccount, subject_id)
        if account is None:
            raise _unauthorized("账号不存在")
        if not account.is_active:
            raise _unauthorized("账号已被禁用")
        role_grants, permission_codes = await load_active_authorization(
            db,
            SUBJECT_TYPE_SYSTEM_ACCOUNT,
            account.id,
        )
        context = PerformanceAccessContext(
            subject_type=SUBJECT_TYPE_SYSTEM_ACCOUNT,
            subject_id=account.id,
            display_name=account.display_name,
            account_type=account.account_type,
            portal_entry_permissions=(),
            role_grants=role_grants,
            permission_codes=permission_codes,
        )
    elif token_subject_type == TOKEN_SUBJECT_TYPE_PORTAL_USER:
        context = await _portal_context(db, await _active_portal_user(db, subject_id))
    else:
        raise _unauthorized("登录态主体无效")

    context = management_request_context(request, context)
    request.state.performance_access_context = context
    request.state.performance_token_payload = payload
    return context


def require_settings_identity(context):
    if context.switch_session_id or context.operator_user_id or context.management_role:
        raise HTTPException(403, "当前身份不能访问绩效后台设置")


async def project_settings_context(
    context: PerformanceAccessContext = Depends(get_performance_access_context),
    db: AsyncSession = Depends(get_session),
):
    require_settings_identity(context)
    return await settings_access_context(context, db)


async def settings_access_context(context, db):
    from app.performance.models import PerformanceProject
    from app.performance.project_administrators import is_project_administrator
    from app.performance.seed import PERFORMANCE_PROJECT_ADMIN_ROLE_CODE

    if (context.switch_session_id or context.operator_user_id or context.management_role
            or context.subject_type == SUBJECT_TYPE_SYSTEM_ACCOUNT or "performance.cycles.manage" in context.permission_codes):
        return context
    permission = "performance.projects.manage"
    role = PERFORMANCE_PROJECT_ADMIN_ROLE_CODE
    project_roles = {grant.code for grant in context.role_grants if grant.scope_type == "PROJECT"}
    roles = (await db.execute(select(PerformanceRole.code, PerformanceRole.is_system, PerformanceRole.function_permission_keys).join(
        PerformanceRolePermission, PerformanceRolePermission.role_id == PerformanceRole.id,
    ).join(PerformancePermission, PerformancePermission.id == PerformanceRolePermission.permission_id).where(
        PerformanceRole.code.in_(project_roles | {role}), PerformanceRole.is_active.is_(True),
        PerformanceRole.role_type == "MANAGEMENT", PerformancePermission.code == permission,
    ))).all()
    allowed = {code for code, system, keys in roles
               if code != role or (system and "performance.backend.cycles-projects" in (keys or []))}
    if project_roles - allowed:
        context = replace(context, role_grants=tuple(grant for grant in context.role_grants
                          if grant.scope_type != "PROJECT" or grant.code in allowed))
    if role not in allowed:
        return context
    try:
        number = await resolve_performance_employee_no(db, context)
    except PerformanceIdentityMappingConflict:
        return context
    if not number:
        return context
    project, snapshot, person = PerformanceProject, PerformanceAuthorizationSnapshot, PerformanceAuthorizationSnapshotPerson
    statement = select(project.project_ref, project.administrator_employee_nos).join(
        snapshot, snapshot.cycle_ref == project.cycle_ref,
    ).join(person, person.snapshot_id == snapshot.id).where(person.employee_no == number)
    if not context.feishu_employee_session:
        from sqlalchemy.orm import aliased
        other = aliased(person)
        statement = statement.where(
            or_(person.portal_user_id.is_(None), person.portal_user_id == context.subject_id),
            ~select(other.id).where(other.snapshot_id == snapshot.id, other.portal_user_id == context.subject_id,
                                    other.employee_no != number).exists(),
        )
    scoped = tuple(PerformanceRoleGrant(role, "PROJECT", row.project_ref, "project")
                   for row in (await db.execute(statement)).all() if is_project_administrator(row, number))
    if not scoped:
        return context
    return replace(context, role_grants=tuple(dict.fromkeys((*context.role_grants, *scoped))),
                   permission_codes=tuple(dict.fromkeys((*context.permission_codes, permission))))


def require_performance_permission(permission_code: str):
    async def dependency(
        context: PerformanceAccessContext = Depends(get_performance_access_context),
    ) -> PerformanceAccessContext:
        require_settings_identity(context)
        if permission_code not in context.permission_codes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"缺少绩效权限：{permission_code}",
            )
        return context

    return dependency
