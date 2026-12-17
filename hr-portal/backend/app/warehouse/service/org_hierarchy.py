"""Organization hierarchy projection helpers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class HierarchyIssue:
    code: str
    node_code: str | None
    message: str


def _value(row: Any, name: str):
    if isinstance(row, dict):
        return row.get(name)
    return getattr(row, name, None)


def resolve_org_hierarchy(rows: list[Any], *, max_depth: int = 10, validate_storage=False) -> tuple[list[dict[str, Any]], list[HierarchyIssue]]:
    """Resolve current org nodes into level_1..level_N projections.

    RootOrg is a technical root and is not emitted as business level 1.
    The function never silently attaches an orphan or truncates an over-depth node.
    """
    nodes = {}
    for row in rows or []:
        code = str(_value(row, "code") or "").strip()
        if code:
            nodes[code] = row
    codes_by_id = {_value(row, 'id'): code for code, row in nodes.items()}
    if validate_storage and rows:
        if None in codes_by_id or len(codes_by_id) != len(rows) or any(_value(row, 'code') != code for code, row in nodes.items()):
            return [], [HierarchyIssue('org_tree_identity_invalid', None, '组织身份缺失或重复')]
        root = nodes.get('RootOrg')
        if not root or _value(root, 'parent_id') is not None or _value(root, 'level') != 0:
            return [], [HierarchyIssue('org_tree_root_invalid', None, '组织根节点异常')]
    issues: list[HierarchyIssue] = []
    projections: list[dict[str, Any]] = []
    for code, row in nodes.items():
        if code == "RootOrg":
            continue
        chain = []
        seen: set[str] = set()
        current = code
        while current and current != "RootOrg":
            if current in seen:
                issues.append(HierarchyIssue("org_tree_cycle", code, "组织树存在循环"))
                chain = []
                break
            seen.add(current)
            node = nodes.get(current)
            if node is None:
                issues.append(HierarchyIssue("org_tree_parent_missing", code, "组织树父节点不存在"))
                chain = []
                break
            chain.append(node)
            parent_id = _value(node, "parent_id")
            if parent_id is None and not validate_storage:
                current = "RootOrg"
                continue
            parent = codes_by_id.get(parent_id)
            if parent is None:
                issues.append(HierarchyIssue("org_tree_parent_missing", code, "组织树父节点不存在"))
                chain = []
                break
            current = parent
        if not chain:
            continue
        chain.reverse()
        if len(chain) > max_depth:
            issues.append(HierarchyIssue("org_tree_depth_exceeded", code, f"组织层级超过{max_depth}级"))
            continue
        if validate_storage and _value(row, 'level') != len(chain):
            issues.append(HierarchyIssue('org_tree_level_mismatch', code, '组织层级与父链不一致'))
            continue
        projection: dict[str, Any] = {
            "node_id": _value(row, "id"),
            "node_code": code,
            "depth": len(chain),
            "is_active": bool(_value(row, "is_active")),
        }
        for index in range(1, max_depth + 1):
            node = chain[index - 1] if index <= len(chain) else None
            projection[f"org_level_{index}_id"] = _value(node, "id") if node else None
            projection[f"org_level_{index}_code"] = str(_value(node, "code")) if node else None
            projection[f"org_level_{index}_name"] = str(_value(node, "name")) if node else None
        projections.append(projection)
    return projections, issues
