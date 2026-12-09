"""Performance role configuration API."""
from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import String, and_, cast, func, literal, null, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.performance.auth_context import (
    PerformanceAccessContext,
    PerformanceIdentityMappingConflict,
    require_performance_permission,
    resolve_performance_employee_no,
    resolve_trusted_performance_actor,
)
from app.performance.auth_rules_router import AuthRuleItem, _latest_rule_updated_by, _rule_item
from app.performance.authorization_service import AuditEventInput, PerformanceAuditService
from app.performance.models import (
    SCOPE_TYPE_GLOBAL,
    SUBJECT_TYPE_PORTAL_USER,
    PerformanceAuditEvent,
    PerformanceAuthRule,
    PerformanceIdentityLink,
    PerformanceRole,
    PerformanceRoleAssignment,
)
from app.performance.seed import (
    PERFORMANCE_ADMIN_ROLE_CODE,
    PERFORMANCE_HRBP_ROLE_CODE,
    PERFORMANCE_PROJECT_ADMIN_ROLE_CODE,
    PERFORMANCE_SUPER_ADMIN_ROLE_CODE,
)
from app.users.models import User


ROLE_CONFIGURATION_PERMISSION = "performance.authorization.manage"

router = APIRouter(
    prefix="/performance/permission-settings/roles",
    tags=["performance-role-configuration"],
)


class PerformanceRoleCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=64)
    name_en: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    description_en: str | None = Field(default=None, max_length=2000)
    role_type: Literal["MANAGEMENT", "ASSESSMENT"] = "MANAGEMENT"
    function_permission_keys: list[str] = Field(default_factory=list, max_length=256)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("角色名称不能为空白")
        return value

    @field_validator("name_en")
    @classmethod
    def normalize_name_en(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("description_en")
    @classmethod
    def normalize_description_en(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class PerformanceRoleUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=64)
    name_en: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    description_en: str | None = Field(default=None, max_length=2000)
    function_permission_keys: list[str] | None = Field(default=None, max_length=256)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("角色名称不能为空白")
        return value

    @field_validator("name_en")
    @classmethod
    def normalize_name_en(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("description")
    @classmethod
    def normalize_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("description_en")
    @classmethod
    def normalize_description_en(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class PerformanceRoleStatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_active: bool


class PerformanceRoleListItem(BaseModel):
    id: int
    code: str
    name: str
    name_en: str | None
    description: str | None
    description_en: str | None
    role_type: str
    member_source: str | None
    is_system: bool
    is_active: bool
    updated_at: datetime
    function_permission_keys: list[str]


class PerformanceRoleListOut(BaseModel):
    items: list[PerformanceRoleListItem]
    total: int
    page: int
    page_size: int


class PerformanceRoleOut(PerformanceRoleListItem):
    pass


class PerformanceUserAuthorizationRoleOut(BaseModel):
    id: int
    name: str
    function_permission_keys: list[str]
    is_active: bool = True


class PerformanceDirectAuthorizationItem(BaseModel):
    user_id: int
    display_name: str
    login_name: str
    employee_no: str
    role_ids: list[int]
    roles: list[PerformanceUserAuthorizationRoleOut]
    updated_at: datetime
    updated_by: str | None = None


class PerformanceUserAuthorizationItem(PerformanceDirectAuthorizationItem):
    revision: str


class PerformanceUserAuthorizationPage(BaseModel):
    items: list[PerformanceUserAuthorizationItem]
    total: int
    page: int
    page_size: int


class RoleUserAuthorizationItem(BaseModel):
    kind: Literal["user"] = "user"
    authorization: PerformanceDirectAuthorizationItem


class RoleRuleAuthorizationItem(BaseModel):
    kind: Literal["rule"] = "rule"
    rule: AuthRuleItem


class RoleAuthorizationPage(BaseModel):
    items: list[RoleUserAuthorizationItem | RoleRuleAuthorizationItem]
    total: int
    page: int
    page_size: int


class PerformanceUserAuthorizationRoleOption(PerformanceUserAuthorizationRoleOut):
    assignable: bool


class PerformanceUserAuthorizationOptions(BaseModel):
    users: list[dict]
    roles: list[PerformanceUserAuthorizationRoleOption]
    next_offset: int | None = None


class PerformanceUserAuthorizationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(..., gt=0)
    role_ids: list[int] = Field(..., min_length=1, max_length=64)

    @field_validator("role_ids")
    @classmethod
    def normalize_role_ids(cls, value: list[int]) -> list[int]:
        if any(item <= 0 for item in value):
            raise ValueError("角色ID必须为正整数")
        return list(dict.fromkeys(value))


class PerformanceUserAuthorizationReplacePayload(PerformanceUserAuthorizationPayload):
    expected_revision: str = Field(..., pattern=r"^[0-9a-f]{64}$")


async def _context(
    context: PerformanceAccessContext = Depends(
        require_performance_permission(ROLE_CONFIGURATION_PERMISSION)
    ),
) -> PerformanceAccessContext:
    return context


def _user_authorization_role_filter():
    return and_(
        PerformanceRole.role_type == "MANAGEMENT",
        or_(PerformanceRole.is_system.is_(False), PerformanceRole.code == PERFORMANCE_ADMIN_ROLE_CODE),
        PerformanceRole.code.not_in((
            PERFORMANCE_HRBP_ROLE_CODE, PERFORMANCE_PROJECT_ADMIN_ROLE_CODE, PERFORMANCE_SUPER_ADMIN_ROLE_CODE,
        )),
    )


async def _role_for_authorizations(db: AsyncSession, role_id: int) -> PerformanceRole:
    role = await db.scalar(select(PerformanceRole).where(
        PerformanceRole.id == role_id, _user_authorization_role_filter(),
    ))
    if role is None:
        raise HTTPException(status_code=404, detail="角色不存在")
    return role


def _active_role_user_assignments(role_id: int):
    return and_(
        PerformanceRoleAssignment.role_id == role_id,
        PerformanceRoleAssignment.subject_type == SUBJECT_TYPE_PORTAL_USER,
        PerformanceRoleAssignment.scope_type == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.scope_ref == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.is_active.is_(True),
    )


async def _matches_linked_employee(db: AsyncSession, user_id: int, employee_no: str) -> bool:
    target = PerformanceAccessContext(SUBJECT_TYPE_PORTAL_USER, user_id, "", None, (), (), ())
    try:
        return await resolve_performance_employee_no(db, target) == employee_no
    except PerformanceIdentityMappingConflict:
        return False


async def _trusted_user(db: AsyncSession, user_id: int) -> tuple[User, PerformanceIdentityLink]:
    row = (await db.execute(
        select(User, PerformanceIdentityLink).join(
            PerformanceIdentityLink,
            PerformanceIdentityLink.portal_user_id == User.id,
        ).where(
            User.id == user_id,
            User.is_active.is_(True),
            PerformanceIdentityLink.is_active.is_(True),
        ).with_for_update(of=(User, PerformanceIdentityLink))
    )).first()
    if row is None or not await _matches_linked_employee(db, user_id, row[1].employee_no):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户未绑定有效绩效身份")
    return row


async def _managed_roles(db: AsyncSession, role_ids: list[int]) -> list[PerformanceRole]:
    roles = list((await db.execute(
        select(PerformanceRole).where(
            _user_authorization_role_filter(), PerformanceRole.is_active.is_(True), PerformanceRole.id.in_(role_ids),
        ).order_by(PerformanceRole.id).with_for_update()
    )).scalars().all())
    if len(roles) != len(set(role_ids)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="存在不可授权的角色")
    return roles


def _authorization_revision(role_ids) -> str:
    return sha256(",".join(map(str, sorted(role_ids))).encode()).hexdigest()


async def _authorization_item(db: AsyncSession, user_id: int) -> PerformanceUserAuthorizationItem | None:
    user = await db.get(User, user_id)
    link = await db.scalar(select(PerformanceIdentityLink).where(
        PerformanceIdentityLink.portal_user_id == user_id,
    ))
    if user is None:
        return None
    rows = list((await db.execute(
        select(PerformanceRole, PerformanceRoleAssignment).join(
            PerformanceRoleAssignment,
            PerformanceRoleAssignment.role_id == PerformanceRole.id,
        ).where(
            PerformanceRoleAssignment.subject_type == SUBJECT_TYPE_PORTAL_USER,
            PerformanceRoleAssignment.subject_id == user_id,
            PerformanceRoleAssignment.scope_type == SCOPE_TYPE_GLOBAL,
            PerformanceRoleAssignment.scope_ref == SCOPE_TYPE_GLOBAL,
            PerformanceRoleAssignment.is_active.is_(True),
            _user_authorization_role_filter(),
        ).order_by(PerformanceRole.id)
    )).all())
    if not rows:
        return None
    event = await db.scalar(select(PerformanceAuditEvent).where(
        PerformanceAuditEvent.subject_type == "PERFORMANCE_ROLE_ASSIGNMENT",
        PerformanceAuditEvent.after_state["user_id"].as_integer() == user_id,
    ).order_by(PerformanceAuditEvent.event_at.desc(), PerformanceAuditEvent.id.desc()).limit(1))
    roles = [role for role, _ in rows]
    updated_at = max((assignment.updated_at for _, assignment in rows), default=user.updated_at)
    return PerformanceUserAuthorizationItem(
        user_id=user.id,
        display_name=user.display_name,
        login_name=user.login_name,
        employee_no=link.employee_no if link else "",
        role_ids=[role.id for role in roles],
        revision=_authorization_revision(role.id for role in roles),
        roles=[PerformanceUserAuthorizationRoleOut(id=role.id, name=role.name, function_permission_keys=list(role.function_permission_keys or []), is_active=role.is_active) for role in roles],
        updated_at=event.event_at if event is not None else updated_at,
        updated_by=(event.after_state or {}).get("updated_by") if event is not None else None,
    )


@router.get("/user-authorizations/export")
async def export_user_authorizations(
    keyword: str | None = None,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
):
    statement = select(User.id).join(PerformanceRoleAssignment, PerformanceRoleAssignment.subject_id == User.id).join(
        PerformanceRole, PerformanceRole.id == PerformanceRoleAssignment.role_id,
    ).outerjoin(PerformanceIdentityLink, PerformanceIdentityLink.portal_user_id == User.id).where(
        PerformanceRoleAssignment.subject_type == SUBJECT_TYPE_PORTAL_USER,
        PerformanceRoleAssignment.scope_type == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.scope_ref == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.is_active.is_(True),
        _user_authorization_role_filter(),
    ).distinct()
    if keyword and keyword.strip():
        pattern = f"%{keyword.strip()}%"
        statement = statement.where((User.display_name.ilike(pattern)) | (User.login_name.ilike(pattern)) | (PerformanceIdentityLink.employee_no.ilike(pattern)) | (PerformanceRole.name.ilike(pattern)))
    user_ids = list((await db.execute(statement.order_by(User.id))).scalars().all())
    items = [item for user_id in user_ids if (item := await _authorization_item(db, user_id)) is not None]
    return {"items": items, "total": len(items)}


@router.get("/user-authorizations", response_model=PerformanceUserAuthorizationPage)
async def list_user_authorizations(
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 10,
    _: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceUserAuthorizationPage:
    if page < 1 or page_size < 1 or page_size > 100:
        raise HTTPException(status_code=422, detail="分页参数无效")
    statement = select(User.id).join(PerformanceRoleAssignment, PerformanceRoleAssignment.subject_id == User.id).join(
        PerformanceRole, PerformanceRole.id == PerformanceRoleAssignment.role_id,
    ).outerjoin(PerformanceIdentityLink, PerformanceIdentityLink.portal_user_id == User.id).where(
        PerformanceRoleAssignment.subject_type == SUBJECT_TYPE_PORTAL_USER,
        PerformanceRoleAssignment.scope_type == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.scope_ref == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.is_active.is_(True),
        _user_authorization_role_filter(),
    ).distinct()
    if keyword and keyword.strip():
        pattern = f"%{keyword.strip()}%"
        statement = statement.where((User.display_name.ilike(pattern)) | (User.login_name.ilike(pattern)) | (PerformanceIdentityLink.employee_no.ilike(pattern)) | (PerformanceRole.name.ilike(pattern)))
    user_ids = list((await db.execute(statement.order_by(User.id).offset((page - 1) * page_size).limit(page_size))).scalars().all())
    count = await db.scalar(select(func.count()).select_from(statement.subquery()))
    items = [item for user_id in user_ids if (item := await _authorization_item(db, user_id)) is not None]
    return PerformanceUserAuthorizationPage(items=items, total=count, page=page, page_size=page_size)


@router.get("/user-authorizations/options", response_model=PerformanceUserAuthorizationOptions)
async def user_authorization_options(
    keyword: str | None = Query(default=None, max_length=100),
    offset: int = Query(default=0, ge=0),
    _: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceUserAuthorizationOptions:
    users = []
    next_offset = None
    if keyword and (term := keyword.strip()):
        exact_employee_no = func.lower(PerformanceIdentityLink.employee_no) == term.lower()
        rows = (await db.execute(select(User.id, User.display_name, User.email, PerformanceIdentityLink.employee_no).join(
            PerformanceIdentityLink, PerformanceIdentityLink.portal_user_id == User.id,
        ).where(
            User.is_active.is_(True),
            PerformanceIdentityLink.is_active.is_(True),
            or_(User.display_name.icontains(term, autoescape=True), PerformanceIdentityLink.employee_no.icontains(term, autoescape=True)),
        ).order_by(exact_employee_no.desc(), User.display_name, User.id).offset(offset).limit(51))).all()
        if len(rows) > 50:
            next_offset = offset + 50
        for user_id, display_name, email, employee_no in rows[:50]:
            if employee_no and (not (email or "").strip() or await _matches_linked_employee(db, user_id, employee_no)):
                users.append({"value": str(user_id), "label": f"{display_name}（{employee_no}）", "display_name": display_name, "employee_no": employee_no})
    roles = (await db.execute(select(PerformanceRole).where(
        PerformanceRole.is_active.is_(True),
        or_(
            _user_authorization_role_filter(),
            and_(PerformanceRole.role_type == "ASSESSMENT", PerformanceRole.is_system.is_(False)),
        ),
    ).order_by((PerformanceRole.code == PERFORMANCE_ADMIN_ROLE_CODE).desc(), PerformanceRole.role_type.desc(), PerformanceRole.id))).scalars().all()
    return PerformanceUserAuthorizationOptions(
        users=users,
        next_offset=next_offset,
        roles=[PerformanceUserAuthorizationRoleOption(
            id=role.id, name=role.name, function_permission_keys=list(role.function_permission_keys or []),
            assignable=role.role_type == "MANAGEMENT",
        ) for role in roles],
    )


@router.post("/user-authorizations", response_model=PerformanceUserAuthorizationItem, status_code=status.HTTP_201_CREATED)
async def create_user_authorization(
    payload: PerformanceUserAuthorizationPayload,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceUserAuthorizationItem:
    user, link = await _trusted_user(db, payload.user_id)
    roles = await _managed_roles(db, payload.role_ids)
    existing = list((await db.execute(select(PerformanceRoleAssignment).where(
        PerformanceRoleAssignment.subject_type == SUBJECT_TYPE_PORTAL_USER,
        PerformanceRoleAssignment.subject_id == user.id,
        PerformanceRoleAssignment.role_id.in_(payload.role_ids),
        PerformanceRoleAssignment.scope_type == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.scope_ref == SCOPE_TYPE_GLOBAL,
    ).with_for_update())).scalars().all())
    if any(item.is_active for item in existing):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户已拥有所选角色")
    existing_by_role = {item.role_id: item for item in existing}
    actor = await resolve_trusted_performance_actor(db, context)
    for role in roles:
        assignment = existing_by_role.get(role.id)
        if assignment is None:
            db.add(PerformanceRoleAssignment(
                subject_type=SUBJECT_TYPE_PORTAL_USER,
                subject_id=user.id,
                role_id=role.id,
                scope_type=SCOPE_TYPE_GLOBAL,
                scope_ref=SCOPE_TYPE_GLOBAL,
                is_active=True,
            ))
        else:
            assignment.is_active = True
            assignment.starts_at = None
            assignment.ends_at = None
        PerformanceAuditService(db).append_event(AuditEventInput(
            event_type="PERFORMANCE_ROLE_ASSIGNED",
            actor_type=actor.actor_type,
            actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_ROLE_ASSIGNMENT",
            subject_ref=f"{user.id}:{role.id}",
            after_state={"updated_by": context.display_name, "user_id": user.id, "employee_no": link.employee_no, "role_id": role.id, "role_code": role.code, "scope_type": SCOPE_TYPE_GLOBAL},
        ))
    return await _commit_user_authorization(db, user.id)


async def _commit_user_authorization(db: AsyncSession, user_id: int) -> PerformanceUserAuthorizationItem:
    await db.flush()
    item = await _authorization_item(db, user_id)
    if item is None:
        raise HTTPException(status_code=500, detail="授权保存后读取失败")
    await db.commit()
    return item


@router.put("/user-authorizations/{user_id}", response_model=PerformanceUserAuthorizationItem)
async def replace_user_authorization(
    user_id: int,
    payload: PerformanceUserAuthorizationReplacePayload,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceUserAuthorizationItem:
    if payload.user_id != user_id:
        raise HTTPException(status_code=422, detail="用户参数不一致")
    user, link = await _trusted_user(db, user_id)
    roles = await _managed_roles(db, payload.role_ids)
    assignments = list((await db.execute(select(PerformanceRoleAssignment).where(
        PerformanceRoleAssignment.subject_type == SUBJECT_TYPE_PORTAL_USER,
        PerformanceRoleAssignment.subject_id == user_id,
        PerformanceRoleAssignment.scope_type == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.scope_ref == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.role_id.in_(select(PerformanceRole.id).where(_user_authorization_role_filter())),
    ).with_for_update())).scalars().all())
    current = [assignment.role_id for assignment in assignments if assignment.is_active]
    if not current or payload.expected_revision != _authorization_revision(current):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="授权已变更，请刷新列表后重新编辑")
    desired = set(payload.role_ids)
    actor = await resolve_trusted_performance_actor(db, context)
    by_role = {assignment.role_id: assignment for assignment in assignments}
    for assignment in assignments:
        should_be_active = assignment.role_id in desired
        if assignment.is_active != should_be_active or (should_be_active and (assignment.starts_at is not None or assignment.ends_at is not None)):
            assignment.is_active = should_be_active
            if should_be_active:
                assignment.starts_at = None
                assignment.ends_at = None
            PerformanceAuditService(db).append_event(AuditEventInput(
                event_type="PERFORMANCE_ROLE_ASSIGNED" if should_be_active else "PERFORMANCE_ROLE_REVOKED",
                actor_type=actor.actor_type,
                actor_ref=actor.actor_ref,
                subject_type="PERFORMANCE_ROLE_ASSIGNMENT",
                subject_ref=str(assignment.id),
                before_state={"is_active": not should_be_active},
                after_state={"updated_by": context.display_name, "is_active": should_be_active, "user_id": user_id, "role_id": assignment.role_id},
            ))
    for role in roles:
        if role.id not in by_role:
            db.add(PerformanceRoleAssignment(
                subject_type=SUBJECT_TYPE_PORTAL_USER,
                subject_id=user_id,
                role_id=role.id,
                scope_type=SCOPE_TYPE_GLOBAL,
                scope_ref=SCOPE_TYPE_GLOBAL,
                is_active=True,
            ))
            PerformanceAuditService(db).append_event(AuditEventInput(
                event_type="PERFORMANCE_ROLE_ASSIGNED",
                actor_type=actor.actor_type,
                actor_ref=actor.actor_ref,
                subject_type="PERFORMANCE_ROLE_ASSIGNMENT",
                subject_ref=f"{user_id}:{role.id}",
                after_state={"updated_by": context.display_name, "user_id": user_id, "employee_no": link.employee_no, "role_id": role.id, "role_code": role.code, "scope_type": SCOPE_TYPE_GLOBAL},
            ))
    return await _commit_user_authorization(db, user_id)


def _revoke_direct_assignment(db, assignment, display_name, actor):
    assignment.is_active = False
    PerformanceAuditService(db).append_event(AuditEventInput(
        event_type="PERFORMANCE_ROLE_REVOKED",
        actor_type=actor.actor_type,
        actor_ref=actor.actor_ref,
        subject_type="PERFORMANCE_ROLE_ASSIGNMENT",
        subject_ref=str(assignment.id),
        before_state={"is_active": True},
        after_state={"updated_by": display_name, "is_active": False, "user_id": assignment.subject_id, "role_id": assignment.role_id},
    ))


@router.delete("/user-authorizations/{user_id}", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
async def revoke_user_authorization(
    user_id: int,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> None:
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    assignments = list((await db.execute(select(PerformanceRoleAssignment).join(
        PerformanceRole, PerformanceRole.id == PerformanceRoleAssignment.role_id,
    ).where(
        PerformanceRoleAssignment.subject_type == SUBJECT_TYPE_PORTAL_USER,
        PerformanceRoleAssignment.subject_id == user_id,
        PerformanceRoleAssignment.scope_type == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.scope_ref == SCOPE_TYPE_GLOBAL,
        PerformanceRoleAssignment.is_active.is_(True),
        _user_authorization_role_filter(),
    ).with_for_update(of=PerformanceRoleAssignment))).scalars().all())
    actor = await resolve_trusted_performance_actor(db, context)
    for assignment in assignments:
        _revoke_direct_assignment(db, assignment, context.display_name, actor)
    await db.commit()


def _role_out(role: PerformanceRole) -> PerformanceRoleOut:
    return PerformanceRoleOut(
        id=role.id,
        code=role.code,
        name=role.name,
        name_en=role.name_en,
        description=role.description,
        description_en=role.description_en,
        role_type=role.role_type,
        member_source=role.member_source,
        is_system=role.is_system,
        is_active=role.is_active,
        updated_at=role.updated_at,
        function_permission_keys=list(role.function_permission_keys or []),
    )


@router.get("", response_model=PerformanceRoleListOut)
async def list_performance_roles(
    keyword: str | None = None,
    role_type: str = "MANAGEMENT",
    is_active: bool | None = None,
    page: int = 1,
    page_size: int = 10,
    _: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceRoleListOut:
    if page < 1 or page_size < 1 or page_size > 100:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="分页参数无效")
    if role_type not in {"MANAGEMENT", "ASSESSMENT"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="角色类型无效")

    statement = select(PerformanceRole).where(PerformanceRole.role_type == role_type)
    count_statement = select(func.count()).select_from(PerformanceRole).where(PerformanceRole.role_type == role_type)
    if is_active is not None:
        statement = statement.where(PerformanceRole.is_active.is_(is_active))
        count_statement = count_statement.where(PerformanceRole.is_active.is_(is_active))
    normalized_keyword = keyword.strip() if keyword else ""
    if normalized_keyword:
        pattern = f"%{normalized_keyword}%"
        statement = statement.where(
            PerformanceRole.name.ilike(pattern),
        )
        count_statement = count_statement.where(PerformanceRole.name.ilike(pattern))

    total = (await db.execute(count_statement)).scalar_one()
    roles = (
        await db.execute(
            statement.order_by(PerformanceRole.is_system.desc(), PerformanceRole.id).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return PerformanceRoleListOut(
        items=[_role_out(role) for role in roles],
        total=total,
        page=page,
        page_size=page_size,
    )


async def _latest_role_assignment_updated_by(db: AsyncSession, role_id: int, refs: dict[str, int]):
    if not refs:
        return {}
    event = PerformanceAuditEvent
    ordering = (event.event_at.desc(), event.id.desc())
    ranked = select(
        event.subject_ref, event.after_state, event.event_at, event.id,
        func.row_number().over(partition_by=event.subject_ref, order_by=ordering).label("position"),
    ).where(
        event.subject_type == "PERFORMANCE_ROLE_ASSIGNMENT",
        event.event_type.in_(("PERFORMANCE_ROLE_ASSIGNED", "PERFORMANCE_ROLE_REVOKED")),
        event.subject_ref.in_(refs),
        cast(event.after_state["role_id"].as_string(), String) == str(role_id),
    ).subquery()
    rows = await db.execute(select(ranked.c.subject_ref, ranked.c.after_state).where(
        ranked.c.position == 1,
    ).order_by(ranked.c.event_at.desc(), ranked.c.id.desc()))
    updated_by = {}
    for subject_ref, after_state in rows:
        updated_by.setdefault(refs[subject_ref], (after_state or {}).get("updated_by"))
    return updated_by


@router.get("/{role_id:int}/authorizations", response_model=RoleAuthorizationPage)
async def list_role_authorizations(
    role_id: int,
    page: int = 1,
    page_size: int = 10,
    _: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> RoleAuthorizationPage:
    if page < 1 or page_size < 1 or page_size > 100:
        raise HTTPException(status_code=422, detail="分页参数无效")
    role = await _role_for_authorizations(db, role_id)
    users = select(
        literal("user").label("kind"),
        PerformanceRoleAssignment.id.label("record_id"),
        PerformanceRoleAssignment.subject_id.label("user_id"),
        PerformanceRoleAssignment.updated_at,
    ).join(User, User.id == PerformanceRoleAssignment.subject_id).where(_active_role_user_assignments(role_id))
    records = users
    if not role.is_system and role.code != PERFORMANCE_ADMIN_ROLE_CODE:
        rules = select(literal("rule"), PerformanceAuthRule.id, null(), PerformanceAuthRule.updated_at).where(
            PerformanceAuthRule.role_id == role_id, PerformanceAuthRule.is_active.is_(True),
        )
        records = union_all(users, rules)
    records = records.subquery()
    total = await db.scalar(select(func.count()).select_from(records))
    page_rows = select(records).order_by(
        records.c.updated_at.desc(), records.c.kind, records.c.record_id.desc(),
    ).offset((page - 1) * page_size).limit(page_size).subquery()
    rows = (await db.execute(select(
        page_rows.c.kind, page_rows.c.record_id, page_rows.c.updated_at,
        User, PerformanceIdentityLink.employee_no, PerformanceAuthRule,
    ).select_from(page_rows).outerjoin(User, User.id == page_rows.c.user_id).outerjoin(
        PerformanceIdentityLink, PerformanceIdentityLink.portal_user_id == User.id,
    ).outerjoin(PerformanceAuthRule, and_(
        page_rows.c.kind == "rule", PerformanceAuthRule.id == page_rows.c.record_id,
    )).order_by(page_rows.c.updated_at.desc(), page_rows.c.kind, page_rows.c.record_id.desc()))).all()

    refs = {}
    for kind, record_id, _, user, _, _ in rows:
        if kind == "user":
            refs[str(record_id)] = refs[f"{user.id}:{role_id}"] = user.id
    user_audit = await _latest_role_assignment_updated_by(db, role_id, refs)
    rule_audit = await _latest_rule_updated_by(db, [row.record_id for row in rows if row.kind == "rule"])
    role_item = PerformanceUserAuthorizationRoleOut(
        id=role.id, name=role.name, function_permission_keys=list(role.function_permission_keys or []),
        is_active=role.is_active,
    )
    items = []
    for kind, record_id, updated_at, user, employee_no, rule in rows:
        if kind == "user":
            items.append(RoleUserAuthorizationItem(authorization=PerformanceDirectAuthorizationItem(
                user_id=user.id, display_name=user.display_name, login_name=user.login_name,
                employee_no=employee_no or "", role_ids=[role_id], roles=[role_item],
                updated_at=updated_at, updated_by=user_audit.get(user.id),
            )))
        else:
            items.append(RoleRuleAuthorizationItem(rule=_rule_item(rule, role.name, rule_audit.get(record_id))))
    return RoleAuthorizationPage(items=items, total=total, page=page, page_size=page_size)


@router.delete("/{role_id:int}/authorizations/users/{user_id}", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
async def revoke_role_user_authorization(
    role_id: int,
    user_id: int,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> None:
    await _role_for_authorizations(db, role_id)
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    assignment = await db.scalar(select(PerformanceRoleAssignment).where(
        _active_role_user_assignments(role_id), PerformanceRoleAssignment.subject_id == user_id,
    ).with_for_update(of=PerformanceRoleAssignment))
    if assignment is None:
        return
    actor = await resolve_trusted_performance_actor(db, context)
    _revoke_direct_assignment(db, assignment, context.display_name, actor)
    await db.commit()


@router.get("/{role_id:int}", response_model=PerformanceRoleOut)
async def get_performance_role(
    role_id: int,
    _: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceRoleOut:
    role = await db.get(PerformanceRole, role_id)
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="角色不存在")
    return _role_out(role)


@router.post("", response_model=PerformanceRoleOut, status_code=status.HTTP_201_CREATED)
async def create_performance_role(
    payload: PerformanceRoleCreateIn,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceRoleOut:
    duplicate = (
        await db.execute(select(PerformanceRole).where(PerformanceRole.name == payload.name))
    ).scalar_one_or_none()
    if duplicate is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="角色名称已存在")

    role = PerformanceRole(
        code=f"custom.{uuid4().hex}",
        name=payload.name,
        name_en=payload.name_en,
        description=payload.description,
        description_en=payload.description_en,
        function_permission_keys=list(dict.fromkeys(payload.function_permission_keys)),
        role_type=payload.role_type,
        member_source="在周期中导入" if payload.role_type == "ASSESSMENT" else None,
        is_system=False,
        is_active=True,
    )
    db.add(role)
    await db.flush()
    actor = await resolve_trusted_performance_actor(db, context)
    PerformanceAuditService(db).append_event(
        AuditEventInput(
            event_type="PERFORMANCE_ROLE_CREATED",
            actor_type=actor.actor_type,
            actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_ROLE",
            subject_ref=str(role.id),
            after_state={
                "code": role.code,
                "name": role.name,
                "name_en": role.name_en,
                "description": role.description,
                "description_en": role.description_en,
                "role_type": role.role_type,
                "member_source": role.member_source,
                "function_permission_keys": role.function_permission_keys,
                "is_system": role.is_system,
                "is_active": role.is_active,
            },
        )
    )
    await db.commit()
    await db.refresh(role)
    return _role_out(role)


@router.patch("/{role_id:int}", response_model=PerformanceRoleOut)
async def update_performance_role(
    role_id: int,
    payload: PerformanceRoleUpdateIn,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceRoleOut:
    role = await db.get(PerformanceRole, role_id)
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="角色不存在")
    if role.is_system:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="系统角色不可编辑")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return _role_out(role)
    if "name" in changes:
        duplicate = (
            await db.execute(
                select(PerformanceRole).where(
                    PerformanceRole.name == changes["name"],
                    PerformanceRole.id != role_id,
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="角色名称已存在")
    if "function_permission_keys" in changes:
        changes["function_permission_keys"] = list(dict.fromkeys(changes["function_permission_keys"] or []))
    before_state = {
        "name": role.name,
        "name_en": role.name_en,
        "description": role.description,
        "description_en": role.description_en,
        "function_permission_keys": role.function_permission_keys,
    }
    for key, value in changes.items():
        setattr(role, key, value)
    actor = await resolve_trusted_performance_actor(db, context)
    PerformanceAuditService(db).append_event(
        AuditEventInput(
            event_type="PERFORMANCE_ROLE_UPDATED",
            actor_type=actor.actor_type,
            actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_ROLE",
            subject_ref=str(role.id),
            before_state=before_state,
            after_state={key: getattr(role, key) for key in before_state},
        )
    )
    await db.commit()
    await db.refresh(role)
    return _role_out(role)


@router.patch("/{role_id}/status", response_model=PerformanceRoleOut)
async def update_performance_role_status(
    role_id: int,
    payload: PerformanceRoleStatusIn,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> PerformanceRoleOut:
    role = await db.get(PerformanceRole, role_id)
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="角色不存在")
    if role.is_system and not payload.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="系统角色不可停用")
    if role.is_active == payload.is_active:
        return _role_out(role)

    actor = await resolve_trusted_performance_actor(db, context)
    before_state = {"is_active": role.is_active}
    role.is_active = payload.is_active
    await db.flush()
    PerformanceAuditService(db).append_event(
        AuditEventInput(
            event_type="PERFORMANCE_ROLE_ACTIVATED" if payload.is_active else "PERFORMANCE_ROLE_DEACTIVATED",
            actor_type=actor.actor_type,
            actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_ROLE",
            subject_ref=str(role.id),
            before_state=before_state,
            after_state={"is_active": role.is_active},
        )
    )
    await db.commit()
    await db.refresh(role)
    return _role_out(role)


@router.delete("/{role_id}", response_model=None, status_code=status.HTTP_204_NO_CONTENT)
async def delete_performance_role(
    role_id: int,
    context: PerformanceAccessContext = Depends(_context),
    db: AsyncSession = Depends(get_session),
) -> None:
    role = await db.get(PerformanceRole, role_id)
    if role is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="角色不存在")
    if role.is_system:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="系统角色不可删除")
    if role.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="需要先停用角色，再进行删除")
    assigned = (
        await db.execute(select(PerformanceRoleAssignment.id).where(PerformanceRoleAssignment.role_id == role_id).limit(1))
    ).scalar_one_or_none()
    if assigned is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="该角色仍有授权记录，请先撤销授权")

    actor = await resolve_trusted_performance_actor(db, context)
    before_state = {
        "code": role.code,
        "name": role.name,
        "name_en": role.name_en,
        "description": role.description,
        "description_en": role.description_en,
        "function_permission_keys": role.function_permission_keys,
        "is_system": role.is_system,
        "is_active": role.is_active,
    }
    PerformanceAuditService(db).append_event(
        AuditEventInput(
            event_type="PERFORMANCE_ROLE_DELETED",
            actor_type=actor.actor_type,
            actor_ref=actor.actor_ref,
            subject_type="PERFORMANCE_ROLE",
            subject_ref=str(role.id),
            before_state=before_state,
        )
    )
    await db.delete(role)
    await db.commit()
