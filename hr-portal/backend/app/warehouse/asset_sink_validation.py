"""创梦人力专有落库校验（资产写入层）。

组织单元按已确认的列绑定和发布实体分派。尚未承接的存量列保留原保护：

- authority_source = org_tree : 该分组的字段（组织编码/名称）对组织树做一致性校验，
  失败整批拒绝；成功回填 org_level_1..4_code 投影。
- authority_source = roster   : 该分组的字段（员工编号/姓名）对花名册做一致性校验
  （在职+离职都算），失败整批拒绝。

挂点：WarehouseAssetSink.write 在 clean_rows 构造后、写库前调用
validate_rows_for_asset(db, target_asset, rows)。失败抛 WarehouseValidationError，
由调用方转为整批 FAILED 不落库。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy.orm import aliased

from app.data.models import FieldGroup, OrgNode, StandardField, StandardFieldBinding, TableColumn, DATA_TABLES
from app.master_data.models import EntityDefinition
from app.data.employee_roster_contract import EMPLOYEE_ROSTER_TABLE

ORG_TREE_SOURCE = "org_tree"
ROSTER_SOURCE = "roster"

# 组织层级投影回填的目标列前缀（由树权威投影回填到业务行）
ORG_LEVEL_CODE_PREFIX = "org_level_"
MAX_ORG_LEVEL = 4


class WarehouseValidationError(ValueError):
    """资产写入前校验失败：整批拒绝、不落库。"""


async def _load_group_sources(db: AsyncSession) -> dict[int, str]:
    """field_groups → {group_id: authority_source}（仅权威源非空的分组）。"""
    rows = (await db.execute(
        select(FieldGroup.id, FieldGroup.authority_source).where(
            FieldGroup.authority_source.is_not(None),
        )
    )).all()
    return {row[0]: row[1] for row in rows}


async def _load_asset_field_groups(
    db: AsyncSession, target_asset: str
) -> tuple[dict[str, str], dict[str, str]]:
    from app.warehouse.service.standard_fields import _binding_type_compatible, _physical_source_identity

    legacy = aliased(StandardField)
    columns = (await db.execute(
        select(TableColumn, StandardFieldBinding, StandardField, EntityDefinition, legacy)
        .select_from(TableColumn)
        .outerjoin(StandardFieldBinding, StandardFieldBinding.table_column_id == TableColumn.id)
        .outerjoin(StandardField, StandardField.id == StandardFieldBinding.standard_field_id)
        .outerjoin(EntityDefinition, EntityDefinition.id == StandardField.entity_id)
        .outerjoin(legacy, legacy.field_code == TableColumn.column_code)
        .where(TableColumn.table_name == target_asset).execution_options(populate_existing=True)
    )).all()
    sources, roles = {}, {}
    groups = await _load_group_sources(db) if any(row[4] is not None for row in columns) else {}
    for column, binding, field, entity, same_code in columns:
        code = column.column_code
        old = groups.get(same_code.group_id) if same_code else None
        if field and field.field_code in {'org_unit_code', 'org_unit_name'}:
            identity = column.source_field_id or _physical_source_identity(target_asset, code)
            contract = {'id': field.id, 'type': field.data_type, 'revision': field.revision}
            if (not entity or entity.entity_code != 'org_unit' or field.entity_id != entity.id
                    or not entity.is_active or not entity.published_at or not field.is_active
                    or contract not in (entity.published_fields or []) or field.data_type != 'string'
                    or binding.status != 'confirmed' or not binding.confirmed_by or not binding.confirmed_at
                    or binding.binding_version <= 0 or binding.observed_source_field_id != identity
                    or binding.observed_data_type != column.data_type
                    or not _binding_type_compatible(field.data_type, column.data_type)
                    or field.field_code in roles.values() or (same_code and same_code.id != field.id and old)):
                raise WarehouseValidationError('组织字段绑定未确认、冲突或已失效，请核对来源和实体归属')
            sources[code] = ORG_TREE_SOURCE
            roles[code] = field.field_code
        elif same_code and same_code.field_code in {'org_unit_code', 'org_unit_name'} and (binding or same_code.entity_id):
            raise WarehouseValidationError('组织字段缺少有效确认绑定')
        elif old:
            sources[code] = old
    if roles and 'org_unit_code' not in roles.values():
        raise WarehouseValidationError('组织名称须配套确认组织编码')
    if roles:
        for column, *_ in columns:
            roles.setdefault(column.column_code, 'other')
    return sources, roles


async def _load_org_tree(db: AsyncSession) -> tuple[dict[str, dict[str, Any]], dict[int, str]]:
    """当前 org_tree 全量节点（含停用）。

    返回 (code → {id, name, parent_id, level}, id → code)。
    """
    nodes = (await db.execute(
        select(OrgNode.id, OrgNode.code, OrgNode.name, OrgNode.parent_id, OrgNode.level)
    )).all()
    out: dict[str, dict[str, Any]] = {}
    by_id: dict[int, str] = {}
    for node_id, code, name, parent_id, level in nodes:
        if code in out or node_id in by_id:
            raise WarehouseValidationError('组织编码或节点身份不唯一')
        out[code] = {"id": node_id, "name": name, "parent_id": parent_id, "level": level}
        by_id[node_id] = code
    return out, by_id


async def _load_roster(db: AsyncSession) -> tuple[dict[str, str], set[str]]:
    """花名册（在职+离职都算）：employee_no → full_name。"""
    roster_model = DATA_TABLES.get(EMPLOYEE_ROSTER_TABLE)
    if roster_model is None or "employee_no" not in roster_model.__table__.columns:
        return {}, set()
    name_col = "full_name" if "full_name" in roster_model.__table__.columns else None
    rows = (await db.execute(select(roster_model.employee_no, name_col))).all() if name_col else (await db.execute(select(roster_model.employee_no))).all()
    name_map: dict[str, str] = {}
    emp_set: set[str] = set()
    for row in rows:
        emp_no = str(row[0]) if row[0] is not None else ""
        if not emp_no:
            continue
        emp_set.add(emp_no)
        if name_col:
            name_map[emp_no] = str(row[1]) if row[1] is not None else ""
    return name_map, emp_set


def _resolve_level_path(
    code: str, tree: dict[str, dict[str, Any]], by_id: dict[int, str]
) -> list[str]:
    """由 parent_id 链回溯到 RootOrg，得到根到该节点的 code 链（RootOrg 不计）。

    与 resolve_org_hierarchy 同口径：第一个业务组织=第 1 级。
    成环/缺父时只回退到安全部分，不抛异常（投影回填尽力而为）。
    """
    chain: list[str] = []
    seen: set[int] = set()
    current_id = tree[code].get("id")
    current_code = code
    while current_id is not None and current_id not in seen:
        seen.add(current_id)
        chain.append(current_code)
        node_ref = tree.get(current_code)
        if node_ref is None:
            break
        current_id = node_ref.get("parent_id")
        if current_id is None:
            break
        parent_code = by_id.get(current_id)
        if parent_code is None or parent_code == "RootOrg":
            break
        current_code = parent_code
    chain.reverse()
    return [c for c in chain if c != "RootOrg"]


async def validate_rows_for_asset(
    db: AsyncSession, target_asset: str, rows: list[dict]
) -> list[dict]:
    """对资产写入前的一批行做创梦人力专有校验。

    组织编码、名称优先复核实体身份，其余存量列保留原校验：
    - org_tree：组织编码存在 + 名称一致（强校验）+ 组织投影回填 org_level_1..4_code。
    - roster：员工编号存在 + 姓名一致（强校验）。
    校验失败抛 WarehouseValidationError（整批拒绝，不落库）。

    返回行（可能已回填投影列）。未命中任何带权威源分组的资产 → 原样返回（通用资产不校验）。
    """
    col_to_source, roles = await _load_asset_field_groups(db, target_asset)
    if not col_to_source:
        return rows

    org_cols = [col for col, source in col_to_source.items() if source == ORG_TREE_SOURCE]
    roster_cols = [col for col, source in col_to_source.items() if source == ROSTER_SOURCE]
    if not org_cols and not roster_cols:
        return rows

    tree: dict[str, dict[str, Any]] = {}
    tree_by_id: dict[int, str] = {}
    if org_cols:
        tree, tree_by_id = await _load_org_tree(db)
    roster_names: dict[str, str] = {}
    roster_emps: set[str] = set()
    if roster_cols:
        roster_names, roster_emps = await _load_roster(db)

    projected_rows: list[dict] = []
    for index, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise WarehouseValidationError(f"第 {index} 行必须是对象")

        org_name_cols = [col for col in org_cols if roles.get(col) == 'org_unit_name'
                         or (roles.get(col) != 'org_unit_code' and 'name' in col)]
        org_code_cols = [col for col in org_cols if col not in org_name_cols]
        if roles:
            key = next(col for col in org_code_cols if roles[col] == 'org_unit_code')
            if any(row.get(col) not in (None, '') for col in org_name_cols) and not str(row.get(key) or '').strip():
                raise WarehouseValidationError(f'第 {index} 行组织名称缺少对应编码')
            if row.get(key) is not None and not isinstance(row[key], str):
                raise WarehouseValidationError(f'第 {index} 行组织编码类型错误')
        for col in org_code_cols:
            value = row.get(col)
            if value is None or str(value).strip() == "":
                # 组织编码为空：允许（如该行无组织归属），不阻断
                continue
            code = str(value).strip()
            node = tree.get(code)
            if node is None:
                raise WarehouseValidationError(
                    f"第 {index} 行组织编码不在组织树中（含停用）"
                )
            # 名称强校验：该行若带了组织名称列（该列的 <col>_name 或独立名称列），须与树一致
            for name_col in org_name_cols:
                if row.get(name_col) is None or str(row.get(name_col)).strip() == "":
                    continue
                tree_name = node.get("name")
                if tree_name is not None and str(tree_name).strip() != str(row.get(name_col)).strip():
                    raise WarehouseValidationError(
                        f"第 {index} 行组织名称不一致"
                    )
            # 组织投影回填 org_level_1..4_code
            chain = _resolve_level_path(code, tree, tree_by_id)
            for level in range(1, MAX_ORG_LEVEL + 1):
                level_code = chain[level - 1] if level <= len(chain) else None
                projection = f"{ORG_LEVEL_CODE_PREFIX}{level}_code"
                if not roles or projection in roles:
                    row[projection] = level_code

        # 人员校验（roster 权威，在职+离职都算）
        # 编码列（employee_no 等）做存在性；名称列（full_name/display_name）只做一致性对照。
        roster_code_cols = [col for col in roster_cols if "name" not in col]
        roster_name_cols = [col for col in roster_cols if "name" in col]
        for col in roster_code_cols:
            value = row.get(col)
            if value is None or str(value).strip() == "":
                continue
            emp_no = str(value).strip()
            if emp_no not in roster_emps:
                raise WarehouseValidationError(
                    f"第 {index} 行员工编号不在人员名单中"
                )
            # 姓名强校验：该行若带了姓名列，须与花名册一致
            for name_col in roster_name_cols:
                if row.get(name_col) is None or str(row.get(name_col)).strip() == "":
                    continue
                roster_name = roster_names.get(emp_no)
                if roster_name is not None and roster_name.strip() != str(row.get(name_col)).strip():
                    raise WarehouseValidationError(
                        f"第 {index} 行姓名不一致"
                    )

        projected_rows.append(row)

    return projected_rows
