"""Roles 模块 Pydantic schemas"""
from datetime import datetime

from pydantic import BaseModel, Field, StrictBool, model_serializer


class RoleMenuItem(BaseModel):
    """角色配置中"菜单 × 操作权限"矩阵的一行"""
    menu_id: int
    scope_dimension: str = "none"  # cost_center | org | none
    can_view: bool = True
    can_create: bool = False
    can_update: bool = False
    can_delete: bool = False
    can_export: bool = False


class RoleListItem(BaseModel):
    id: int
    name: str
    description: str | None
    is_active: bool
    user_count: int = 0
    menu_count: int = 0
    created_at: datetime


class RoleListResp(BaseModel):
    items: list[RoleListItem]
    total: int


class RoleDetail(BaseModel):
    id: int
    name: str
    description: str | None
    is_active: bool
    user_count: int
    menus: list[RoleMenuItem]
    identity_switch_generation: int | None = None
    ai_capability_ids: list[str] = []
    mcp_access: StrictBool | None = None

    @model_serializer(mode='wrap')
    def serialize(self, handler):
        data = handler(self)
        if self.mcp_access is None:
            data.pop('mcp_access', None)
        return data


class RoleCreateIn(BaseModel):
    mcp_access: StrictBool = False
    name: str = Field(..., min_length=1, max_length=64)
    description: str | None = None
    menus: list[RoleMenuItem] = []
    identity_switch_generation: int | None = None
    ai_capability_ids: list[str] = []


class RoleUpdateIn(BaseModel):
    mcp_access: StrictBool | None = None
    name: str | None = Field(None, min_length=1, max_length=64)
    description: str | None = None
    is_active: bool | None = None
    identity_switch_generation: int | None = None
    ai_capability_ids: list[str] | None = None
    menus: list[RoleMenuItem] | None = None  # 提供时整体替换
