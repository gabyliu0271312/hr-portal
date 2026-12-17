"""数据范围标签路由（FR-SCOPE-* 新版语义）

每个标签 = 「管理组织范围」+「管理人员范围」两段
- 管理组织范围：dimension(cost_center|org) + selections（节点选择）+ org_scope_unlimited
- 管理人员范围：filters（用工类型/用工主体/人员 三选一字段，eq/neq，多值）

CRUD：
- GET    /scopes
- POST   /scopes
- GET    /scopes/{id}
- PUT    /scopes/{id}
- DELETE /scopes/{id}（被引用 → 409）

约定：name 全局唯一；selections / filters 都是替换式更新
"""
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.core.deps import current_user, require_op, user_has_op
from app.scopes.models import (
    ScopeTag,
    ScopeTagFilter,
    ScopeTagSelection,
    UserScopeTag,
)
from app.trees.service import cc_reference_scope, org_scope
from app.users.models import User


router = APIRouter(prefix="/scopes", tags=["scopes"])


# ===== Schemas =====


class SelectionIn(BaseModel, extra='forbid'):
    node_id: int = Field(strict=True)
    include_descendants: bool = Field(default=False, strict=True)


class SelectionOut(SelectionIn):
    id: int


class FilterIn(BaseModel):
    field_code: Literal["employment_type", "employment_entity", "person"]
    operator: Literal["eq", "neq"]
    values: list[str] = Field(min_length=1)
    order_index: int = 0

    @field_validator("values")
    @classmethod
    def _strip_empty(cls, v: list[str]) -> list[str]:
        out = [s for s in (x.strip() for x in v) if s]
        if not out:
            raise ValueError("values 至少需要 1 个非空值")
        return out


class FilterOut(FilterIn):
    id: int


class PersonReferenceIn(BaseModel):
    model_config = {"extra": "forbid"}
    entity_id: int = Field(gt=0)
    record_id: int = Field(gt=0)


class ScopeIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = None
    dimension: Literal["cost_center", "org"]
    org_scope_enabled: bool = True
    org_scope_unlimited: bool = False
    selections: list[SelectionIn] = Field(default_factory=list)
    person_scope_enabled: bool = False
    filters: list[FilterIn] = Field(default_factory=list)
    person_references: list[PersonReferenceIn] = Field(default_factory=list, max_length=100)


class ScopeOut(BaseModel):
    id: int
    name: str
    description: str | None
    dimension: str
    org_scope_enabled: bool
    org_scope_unlimited: bool
    selections: list[SelectionOut]
    person_scope_enabled: bool
    filters: list[FilterOut]
    person_references: list[PersonReferenceIn] = Field(default_factory=list)
    used_by_users: int
    created_at: datetime
    updated_at: datetime


# ===== 工具 =====


async def _to_out(t: ScopeTag, db: AsyncSession, user=None) -> ScopeOut:
    sels = (
        (
            await db.execute(
                select(ScopeTagSelection)
                .where(ScopeTagSelection.tag_id == t.id, ScopeTagSelection.node_id.is_not(None))
                .order_by(ScopeTagSelection.id)
            )
        )
        .scalars()
        .all()
    )
    fs = (
        (
            await db.execute(
                select(ScopeTagFilter)
                .where(ScopeTagFilter.tag_id == t.id)
                .order_by(ScopeTagFilter.order_index, ScopeTagFilter.id)
            )
        )
        .scalars()
        .all()
    )
    used = (
        await db.execute(
            select(UserScopeTag).where(UserScopeTag.tag_id == t.id)
        )
    ).all()
    from app.master_data.models import ScopePersonReference
    references = []
    if user is not None and await user_has_op(user, db, "system.scopes", "V"):
        references = (await db.scalars(select(ScopePersonReference).where(ScopePersonReference.tag_id == t.id))).all()
        from app.master_data.records import list_records
        for reference in references:
            await list_records(db, user, reference.entity_id, record_id=reference.record_id)
    return ScopeOut(
        person_references=[PersonReferenceIn(entity_id=r.entity_id, record_id=r.record_id) for r in references],
        id=t.id,
        name=t.name,
        description=t.description,
        dimension=t.dimension,
        org_scope_enabled=t.org_scope_enabled,
        org_scope_unlimited=t.org_scope_unlimited,
        selections=[
            SelectionOut(id=s.id, node_id=s.node_id, include_descendants=s.include_descendants)
            for s in sels
        ],
        person_scope_enabled=t.person_scope_enabled,
        filters=[
            FilterOut(
                id=f.id,
                field_code=f.field_code,
                operator=f.operator,
                values=list(f.values or []),
                order_index=f.order_index,
            )
            for f in fs
        ],
        used_by_users=len(used),
        created_at=t.created_at,
        updated_at=t.updated_at,
    )


async def _check_cc_filters(db, user, tags, payload, listing):
    from app.data.models import DATA_TABLES
    from app.permissions.scope_filter import ROSTER_TABLE
    from app.trees.service import person_candidate_access

    filters = {t.id: [] for t in tags if t.dimension == 'cost_center' and t.person_scope_enabled}
    if filters:
        for row in await db.scalars(select(ScopeTagFilter).where(ScopeTagFilter.tag_id.in_(filters))):
            filters[row.tag_id].append(row)
    if payload and payload.dimension == 'cost_center' and payload.person_scope_enabled:
        filters[None] = payload.filters
    if not filters:
        return set()
    try:
        clause, blocked = await person_candidate_access(user, db)
    except HTTPException as exc:
        if listing and exc.status_code == 403:
            return set(filters)
        raise
    columns = DATA_TABLES[ROSTER_TABLE].__table__.c
    allowed = {}
    for key, column in [('person', 'full_name'), ('employment_type', 'employee_type'), ('employment_entity', 'company_name')]:
        values = {v for group in filters.values() for f in group if f.field_code == key for v in f.values}
        if values and column in columns and column not in blocked:
            field = columns[column]
            allowed[key] = set(await db.scalars(select(field).distinct().where(clause, field.in_(values))))
    return {tid for tid, group in filters.items() if not group or any(
        not f.values or not set(f.values) <= allowed.get(f.field_code, set()) for f in group)}


async def _check_tree_scopes(db, user, tags, *, payload=None, listing=False, lock=False):
    denied = set()
    for dimension, resolve in (('org', org_scope), ('cost_center', cc_reference_scope)):
        existing = [t for t in tags if t.dimension == dimension and t.org_scope_enabled]
        proposed = payload and payload.dimension == dimension and payload.org_scope_enabled
        if not existing and not proposed:
            continue
        try:
            scope = await resolve(user, db, lock=lock)
        except HTTPException as exc:
            if not listing or exc.status_code not in (403, 409):
                raise
            denied.update(t.id for t in existing)
            continue
        selected = {t.id: [] for t in existing}
        if selected:
            for s in await db.scalars(select(ScopeTagSelection).where(ScopeTagSelection.tag_id.in_(selected))):
                selected[s.tag_id].append(s)
        denied.update(t.id for t in existing if not scope.permits(selected[t.id], t.org_scope_unlimited))
        if not listing and (denied or (proposed and not scope.permits(payload.selections, payload.org_scope_unlimited))):
            raise HTTPException(403, '节点引用已失效或超出可用范围')
        if existing and payload and not proposed and not scope.unlimited:
            raise HTTPException(403, '不能解除原节点范围限制')
    visible = [tag for tag in tags if tag.id not in denied]
    hidden = await _check_cc_filters(db, user, visible, payload, listing)
    if hidden and not listing:
        raise HTTPException(403, '人员条件失效或超出可用范围')
    return [tag for tag in visible if tag.id not in hidden]


def _validate_payload(payload: ScopeIn) -> None:
    if payload.selections and (not payload.org_scope_enabled or payload.org_scope_unlimited):
        raise HTTPException(422, '节点选择与范围模式不一致')
    if len({s.node_id for s in payload.selections}) != len(payload.selections):
        raise HTTPException(422, '节点引用不能重复')
    if not payload.org_scope_enabled and not payload.person_scope_enabled:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="标签至少需启用「管理组织范围」或「管理人员范围」之一",
        )
    if (
        payload.org_scope_enabled
        and not payload.org_scope_unlimited
        and not payload.selections
    ):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="启用「管理组织范围」时，请勾选节点或选择「不限范围」",
        )
    if payload.person_references and (payload.dimension != "org" or payload.org_scope_enabled or not payload.person_scope_enabled or payload.filters):
        raise HTTPException(422, detail="稳定Person引用仅支持独立人员范围，不与旧文本/组织/中心条件混用")
    if len({(r.entity_id, r.record_id) for r in payload.person_references}) != len(payload.person_references):
        raise HTTPException(422, detail="Person引用不能重复")
    if payload.person_scope_enabled and not payload.filters and not payload.person_references:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="启用「管理人员范围」时，请至少添加 1 条筛选条件",
        )


async def _validate_person_references(db, payload, user):
    from app.master_data.records import list_records
    from app.master_data.models import EntityDefinition, ScopePersonReference
    if not payload.person_references:
        return
    for ref in payload.person_references:
        entity = await db.get(EntityDefinition, ref.entity_id)
        if entity is None or entity.entity_code != "person":
            raise HTTPException(404, detail="人员引用不存在或无权访问")
        await list_records(db, user, ref.entity_id, record_id=ref.record_id)


async def _replace_person_references(db, tag_id, references):
    from app.master_data.models import ScopePersonReference
    await db.execute(delete(ScopePersonReference).where(ScopePersonReference.tag_id == tag_id))
    db.add_all([ScopePersonReference(tag_id=tag_id, entity_id=r.entity_id, record_id=r.record_id) for r in references])


# ===== Endpoints =====


@router.get("", response_model=list[ScopeOut])
async def list_scopes(
    dimension: str | None = None,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> list[ScopeOut]:
    stmt = select(ScopeTag).order_by(ScopeTag.dimension, ScopeTag.name).with_for_update(read=True)
    if dimension:
        stmt = stmt.where(ScopeTag.dimension == dimension)
    rows = (await db.execute(stmt)).scalars().all()
    visible = await _check_tree_scopes(db, user, rows, listing=True)
    return [await _to_out(r, db, user) for r in visible]


@router.post(
    "",
    response_model=ScopeOut,
    dependencies=[Depends(require_op("system.scopes", "C"))],
)
async def create_scope(
    payload: ScopeIn,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ScopeOut:
    _validate_payload(payload)
    await _check_tree_scopes(db, user, [], payload=payload, lock=True)
    await _validate_person_references(db, payload, user)

    exists = (
        await db.execute(select(ScopeTag).where(ScopeTag.name == payload.name))
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="标签名已存在")

    t = ScopeTag(
        name=payload.name,
        description=payload.description,
        dimension=payload.dimension,
        org_scope_enabled=payload.org_scope_enabled,
        org_scope_unlimited=payload.org_scope_unlimited,
        person_scope_enabled=payload.person_scope_enabled,
    )
    db.add(t)
    await db.flush()

    if payload.org_scope_enabled and not payload.org_scope_unlimited:
        for s in payload.selections:
            db.add(
                ScopeTagSelection(
                    tag_id=t.id,
                    node_id=s.node_id,
                    include_descendants=s.include_descendants,
                )
            )

    if payload.person_scope_enabled:
        for f in payload.filters:
            db.add(
                ScopeTagFilter(
                    tag_id=t.id,
                    field_code=f.field_code,
                    operator=f.operator,
                    values=f.values,
                    order_index=f.order_index,
                )
            )

    await _replace_person_references(db, t.id, payload.person_references)
    await db.commit()
    await db.refresh(t)
    return await _to_out(t, db, user)


@router.get("/{tag_id}", response_model=ScopeOut)
async def get_scope(
    tag_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> ScopeOut:
    t = await db.get(ScopeTag, tag_id, with_for_update={'read': True})
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="标签不存在")
    await _check_tree_scopes(db, user, [t])
    return await _to_out(t, db, user)


@router.put(
    "/{tag_id}",
    response_model=ScopeOut,
    dependencies=[Depends(require_op("system.scopes", "U"))],
)
async def update_scope(
    tag_id: int,
    payload: ScopeIn,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> ScopeOut:
    _validate_payload(payload)
    await _validate_person_references(db, payload, user)

    t = await db.get(ScopeTag, tag_id, with_for_update=True)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="标签不存在")
    await _check_tree_scopes(db, user, [t], payload=payload, lock=True)

    if t.name != payload.name:
        exists = (
            await db.execute(
                select(ScopeTag).where(
                    ScopeTag.name == payload.name, ScopeTag.id != tag_id
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="标签名已存在")

    t.name = payload.name
    t.description = payload.description
    t.dimension = payload.dimension
    t.org_scope_enabled = payload.org_scope_enabled
    t.org_scope_unlimited = payload.org_scope_unlimited
    t.person_scope_enabled = payload.person_scope_enabled

    # 替换式更新 selections
    await db.execute(delete(ScopeTagSelection).where(ScopeTagSelection.tag_id == tag_id))
    if payload.org_scope_enabled and not payload.org_scope_unlimited:
        for s in payload.selections:
            db.add(
                ScopeTagSelection(
                    tag_id=tag_id,
                    node_id=s.node_id,
                    include_descendants=s.include_descendants,
                )
            )

    # 替换式更新 filters
    await db.execute(delete(ScopeTagFilter).where(ScopeTagFilter.tag_id == tag_id))
    if payload.person_scope_enabled:
        for f in payload.filters:
            db.add(
                ScopeTagFilter(
                    tag_id=tag_id,
                    field_code=f.field_code,
                    operator=f.operator,
                    values=f.values,
                    order_index=f.order_index,
                )
            )

    await _replace_person_references(db, tag_id, payload.person_references)
    await db.commit()
    await db.refresh(t)
    return await _to_out(t, db, user)


@router.delete(
    "/{tag_id}",
    dependencies=[Depends(require_op("system.scopes", "D"))],
)
async def delete_scope(
    tag_id: int,
    db: AsyncSession = Depends(get_session),
    user: User = Depends(current_user),
) -> dict[str, Any]:
    t = await db.get(ScopeTag, tag_id, with_for_update=True)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="标签不存在")
    await _check_tree_scopes(db, user, [t], lock=True)

    refs = (
        await db.execute(select(UserScopeTag).where(UserScopeTag.tag_id == tag_id))
    ).all()
    if refs:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"该标签正在被 {len(refs)} 个用户使用，无法删除",
        )
    await db.delete(t)
    await db.commit()
    return {"ok": True}


# ===== 用户 ↔ 标签绑定 =====


class UserTagsIn(BaseModel):
    tag_ids: list[int] = Field(default_factory=list)


@router.put(
    "/_user/{user_id}",
    dependencies=[Depends(require_op('system.users', 'V')), Depends(require_op('system.users', 'U'))],
)
async def assign_user_tags(
    user_id: int,
    payload: UserTagsIn,
    db: AsyncSession = Depends(get_session),
    actor: User = Depends(current_user),
) -> dict[str, Any]:
    if await db.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="用户不存在")
    old_ids = select(UserScopeTag.tag_id).where(UserScopeTag.user_id == user_id)
    tags = (await db.scalars(select(ScopeTag).where(
        ScopeTag.id.in_(old_ids) | ScopeTag.id.in_(payload.tag_ids)
    ).order_by(ScopeTag.id).with_for_update(read=True))).all()
    if set(payload.tag_ids) - {t.id for t in tags} or len(set(payload.tag_ids)) != len(payload.tag_ids):
        raise HTTPException(400, '标签不存在或重复')
    await _check_tree_scopes(db, actor, tags, lock=True)

    if payload.tag_ids:
        from app.master_data.models import ScopePersonReference
        from app.master_data.records import list_records
        refs = (await db.scalars(select(ScopePersonReference).where(
            ScopePersonReference.tag_id.in_(payload.tag_ids)))).all()
        for ref in refs:
            await list_records(db, actor, ref.entity_id, record_id=ref.record_id)

    await db.execute(delete(UserScopeTag).where(UserScopeTag.user_id == user_id))
    for tid in payload.tag_ids:
        db.add(UserScopeTag(user_id=user_id, tag_id=tid))
    await db.commit()
    return {"ok": True, "count": len(payload.tag_ids)}


@router.get('/_user/{user_id}', response_model=list[ScopeOut], dependencies=[Depends(require_op('system.users', 'V'))])
async def list_user_tags(
    user_id: int,
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_session),
) -> list[ScopeOut]:
    rows = (
        await db.execute(
            select(ScopeTag)
            .join(UserScopeTag, UserScopeTag.tag_id == ScopeTag.id)
            .where(UserScopeTag.user_id == user_id)
            .order_by(ScopeTag.dimension, ScopeTag.name)
        )
    ).scalars().all()
    await _check_tree_scopes(db, user, rows)
    return [await _to_out(t, db, user) for t in rows]
