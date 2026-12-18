from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import text

from app.permissions import scope_filter

# 成本中心固定技术根（对齐组织树 RootOrg）：编码锁定，名称可改，level=0 不计业务层级。
CC_ROOT_CODE = "root costcenter"
CC_ROOT_DEFAULT_NAME = "成本中心"

# 成本中心树健康校验豁免集（固定根不计业务层级）
CC_ROOT_EXEMPT_CODES = frozenset({CC_ROOT_CODE})


class TreeScope:
    def __init__(self, rows, grants):
        self.rows = rows
        self.unlimited = grants is None
        exact = {g.node_id for g in grants or []}
        branches = {g.node_id for g in grants or [] if g.include_descendants}
        self.visible = set()
        self.selectable = set()
        self.expandable = set()
        active = set()
        covered = set()
        descendants = {}
        by_path = {}
        ancestors = {}
        for row in rows:
            if row.is_active and (row.parent_id is None or row.parent_id in active):
                active.add(row.id)
            if self.unlimited or row.parent_id in covered or (row.id in branches and row.id in active):
                covered.add(row.id)
            if row.id in covered or row.id in exact:
                self.visible.add(row.id)
            ancestors[row.id] = (*ancestors.get(row.parent_id, ()), row.id)
            if row.id in active:
                for parent in ancestors[row.id]:
                    descendants.setdefault(parent, set()).add(row.id)
            if row.is_active and row.path:
                for i, char in enumerate(row.path):
                    if char == '/':
                        by_path.setdefault(row.path[:i+1], set()).add(row.id)
        self.descendants = descendants
        self.by_path = by_path
        self.enabled = self.visible & active
        self.selectable = self.enabled.copy()
        # 旧消费按 path 前缀展开；与真实父链不一致时不能授予“含下级”。
        self.expandable = {r.id for r in rows if r.id in covered and r.id in active
                           and by_path.get(r.path) == descendants[r.id]}

    def permits(self, selections, unlimited):
        if unlimited:
            return self.unlimited and bool(self.selectable) and not selections
        return bool(selections) and all(
            s.node_id in (self.expandable if s.include_descendants else self.selectable) for s in selections
        )


async def org_scope(user, db, *, lock=False):
    from sqlalchemy import select
    from app.core.deps import user_has_op
    from app.data.models import OrgNode
    from app.warehouse.service.org_hierarchy import resolve_org_hierarchy

    if not await user_has_op(user, db, 'system.scopes', 'V') or not await user_has_op(user, db, 'people.organization', 'V'):
        raise HTTPException(403, '无可用组织范围')
    grants = None
    if not await scope_filter._is_super_admin(user, db):
        grants = []
        for tag, nodes, _ in await scope_filter._get_user_tags(user.id, db):
            if tag.dimension != 'org' or not tag.org_scope_enabled or tag.person_scope_enabled:
                continue
            if tag.org_scope_unlimited:
                grants = None
                break
            grants.extend(nodes)
        if grants == []:
            raise HTTPException(403, '无可用组织范围')
    stmt = select(OrgNode).order_by(OrgNode.level, OrgNode.code)
    rows = (await db.scalars(stmt.with_for_update(read=True) if lock else stmt)).all()
    _, issues = resolve_org_hierarchy(rows, validate_storage=True)
    if issues or (rows and not rows[0].is_active):
        raise HTTPException(409, '组织树异常，无法核验范围')
    scope = TreeScope(rows, grants)
    if grants and not scope.permits(grants, False):
        raise HTTPException(403, '组织范围已失效')
    return scope


def _unlimited_tree_grant(user_id, dimension):
    from sqlalchemy import select
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag

    return select(ScopeTag.id).join(UserScopeTag, UserScopeTag.tag_id == ScopeTag.id).where(
        UserScopeTag.user_id == user_id, ScopeTag.dimension == dimension, ScopeTag.org_scope_enabled,
        ScopeTag.org_scope_unlimited, ~ScopeTag.person_scope_enabled,
        ~select(ScopeTagSelection.id).where(ScopeTagSelection.tag_id == ScopeTag.id).exists()).exists()


async def _tree_snapshot(user, db, dimension, *, access_only=False):
    from sqlalchemy import JSON, func, select
    from app.core.deps import user_has_op
    from app.data.models import CostCenterNode, OrgNode
    from app.scopes.models import ScopeTag, ScopeTagSelection, UserScopeTag

    model, tree_menu, label = {
        'org': (OrgNode, 'people.organization', '组织'),
        'cost_center': (CostCenterNode, 'people.cost_center', '成本中心'),
    }[dimension]
    for menu in ('system.scopes', tree_menu, 'system.users'):
        if not await user_has_op(user, db, menu, 'V'):
            raise HTTPException(403, f'无{label}对照权限')

    tag_ids = select(ScopeTag.id).where(ScopeTag.dimension == dimension, ScopeTag.org_scope_enabled)
    selections = select(ScopeTagSelection.tag_id, ScopeTagSelection.node_id, ScopeTagSelection.include_descendants,
                        ScopeTagSelection.value_text.is_not(None).label('legacy')).where(ScopeTagSelection.tag_id.in_(tag_ids))
    independent = tag_ids.where(~ScopeTag.person_scope_enabled)
    assignments = select(UserScopeTag.user_id, UserScopeTag.tag_id).where(UserScopeTag.tag_id.in_(independent))
    tags = select(ScopeTag.id, ScopeTag.org_scope_unlimited, ScopeTag.person_scope_enabled).where(ScopeTag.id.in_(tag_ids))
    nodes = select(model.id, model.code, model.name, model.parent_id, model.path, model.level,
                   model.is_active).order_by(model.level, model.code)
    if dimension == 'cost_center':
        nodes = nodes.add_columns(model.source_mode, model.parent_code)

    def snapshot(query):
        return select(func.json_agg(query.subquery().table_valued(), type_=JSON)).scalar_subquery()

    stmt = select(1) if access_only else select(snapshot(nodes), snapshot(tags), snapshot(selections), snapshot(assignments))
    if not await scope_filter._is_super_admin(user, db):
        stmt = stmt.where(_unlimited_tree_grant(user.id, dimension))
    result = (await db.execute(stmt)).one_or_none()
    if result is None:
        raise HTTPException(403, f'无{label}对照权限')
    if access_only:
        return
    from types import SimpleNamespace
    return [[SimpleNamespace(**item) for item in data or []] for data in result]


async def tree_comparison(user, db, dimension):
    rows, tags, selections, assignments = await _tree_snapshot(user, db, dimension)
    if dimension == 'cost_center':
        expected = _cc_comparison_paths(rows)
    else:
        expected = _org_comparison_paths(rows)
    return _compare_ranges(TreeScope(rows, None), expected, tags, selections, assignments, dimension)


def _cc_candidate_rows(current, source):
    from copy import copy
    from types import SimpleNamespace

    existing = {r.code: r for r in current}
    nodes = {r.code: copy(r) for r in current if r.code == CC_ROOT_CODE or r.source_mode == 'local'}
    if CC_ROOT_CODE not in nodes:
        raise ValueError('缺少固定根')
    for item in source:
        code = item['code']
        if code in nodes or len(code) > 64 or len(item['name']) > 255:
            raise ValueError('候选身份冲突')
        old = existing.get(code)
        node_id = old.id if old else f'new:{code}'
        nodes[code] = SimpleNamespace(id=node_id, code=code, name=item['name'], source_mode='external_sync',
            is_active=item.get('is_active', old.is_active if old else True),
            parent_code=item.get('parent_code', old.parent_code if old else None),
            parent_id=old.parent_id if old else nodes[CC_ROOT_CODE].id)
    for item in source:
        if 'parent_code' not in item:
            continue
        parent = nodes.get(item['parent_code'] or CC_ROOT_CODE)
        if not parent:
            raise HTTPException(409, '候选上级编码无法独立解析')
        nodes[item['code']].parent_id = parent.id
    rows = list(nodes.values())
    recompute_cost_center_structure(rows)
    return sorted(rows, key=lambda r: (r.level, r.code))


async def cc_candidate_comparison(user, db):
    from uuid import uuid4
    from app.mapping.errors import MappingException
    from app.warehouse.asset_sink_tree import cc_candidate_plan, read_cc_candidate

    await _tree_snapshot(user, db, 'cost_center', access_only=True)
    batch = uuid4().hex
    try:
        plan = await cc_candidate_plan(db, user)
        source = await read_cc_candidate(db, plan, batch)
        if plan != await cc_candidate_plan(db, user):
            raise ValueError('流程配置已变化')
        rows, tags, picks, bindings = await _tree_snapshot(user, db, 'cost_center')
        expected = _cc_comparison_paths(rows)
        baseline = _compare_ranges(TreeScope(rows, None), expected, tags, picks, bindings, 'cost_center')
        proposed = _cc_candidate_rows(rows, source)
        paths = _cc_comparison_paths(proposed)
        candidate = _compare_ranges(TreeScope(proposed, None), paths, tags, picks, bindings, 'cost_center', baseline)
    except (ValueError, TypeError, KeyError, RuntimeError, MappingException):
        raise HTTPException(409, '候选批次无法核验，请检查来源、映射和完整性') from None
    return dict(batch=batch, version=plan['version'], source_count=len(source), read_at=datetime.now(timezone.utc),
                source_fields=plan['source_fields'], baseline=baseline, candidate=candidate)


def _cc_comparison_paths(rows):
    try:
        structure = cost_center_structure(rows)
    except ValueError:
        raise HTTPException(409, '成本中心树结构异常，停止对照') from None
    if rows and (not fixed_cc_root(rows) or any(
        not r.code.strip() or r.code != r.code.strip() or r.level != structure[r.id][0]
        or r.source_mode not in ('local', 'external_sync') for r in rows
    )):
        raise HTTPException(409, '成本中心树结构异常，停止对照')
    if cc_parent_conflict(rows):
        raise HTTPException(409, {'code': 'cc_parent_conflict', 'message': '成本中心上级编码不存在或与父链不符，停止对照'})
    return {key: path for key, (_, path, _) in structure.items()}


def cc_parent_conflict(rows):
    by_code = {r.code: r.id for r in rows}
    for row in rows:
        parent = (row.parent_code or '').strip()
        if parent and (parent not in by_code or by_code[parent] != row.parent_id):
            return True
    return False


def _org_comparison_paths(rows):
    from app.warehouse.service.org_hierarchy import resolve_org_hierarchy

    projections, issues = resolve_org_hierarchy(rows, validate_storage=True)
    if issues or (rows and not rows[0].is_active):
        raise HTTPException(409, '组织树结构异常，停止对照')
    expected = {}
    if rows:
        root = rows[0]
        expected[root.id] = f'/{root.name}/'
        for p in projections:
            expected[p['node_id']] = expected[root.id] + '/'.join(
                p[f'org_level_{i}_name'] for i in range(1, p['depth'] + 1)) + '/'
    return expected


def _compare_ranges(scope, expected, tags, selections, assignments, dimension, baseline=None):
    from collections import Counter, defaultdict

    center = dimension == 'cost_center'
    if center:
        paths = Counter(r.path for r in scope.rows if r.path)
        derived = Counter(expected.values())
    by_id = {r.id: r for r in scope.rows}
    def codes(ids):
        return sorted(by_id[i].code for i in ids)

    branches = {}
    nodes = []
    for row in scope.rows:
        old = set()
        if row.is_active and row.path:
            old = scope.by_path.get(row.path, set()) if row.path.endswith('/') else {
                r.id for r in scope.rows if r.is_active and r.path and r.path.startswith(row.path)}
        fixed_root = center and row.code == CC_ROOT_CODE
        if fixed_root:
            scope.enabled.discard(row.id)
        new = set() if fixed_root else scope.descendants.get(row.id, set())
        branches[row.id] = old, new
        node = dict(id=str(row.id), code=row.code, parent_id=str(row.parent_id) if row.parent_id is not None else None,
                    path=row.path, expected_path=expected[row.id], level=row.level, active=row.is_active,
                    legacy=[] if fixed_root else codes(old), projected=codes(new))
        if center:
            node.update(name=row.name, source_mode=row.source_mode,
                        ambiguous=paths[row.path] > 1 or derived[expected[row.id]] > 1 or '/' in row.name)
        nodes.append(node)

    selected = defaultdict(list)
    for s in selections:
        selected[s.tag_id].append(s)
    previous = {t['id']: t for t in baseline['tags']} if baseline else {}
    independent = {}
    results = []
    for tag in sorted(tags, key=lambda t: t.id):
        picks = selected[tag.id]
        unlimited = tag.org_scope_unlimited
        mixed = tag.person_scope_enabled
        old, new = set(), set()
        invalid = (bool(picks) == unlimited or len({s.node_id for s in picks}) != len(picks)
                   or any(s.legacy or s.node_id not in scope.enabled for s in picks))
        for s in picks:
            node = by_id.get(s.node_id)
            if not node or unlimited:
                continue
            if s.include_descendants:
                before, after = branches[node.id]
                old.update(before)
                new.update(after)
            else:
                if node.is_active:
                    old.add(node.id)
                if node.id in scope.enabled:
                    new.add(node.id)
        current = previous.get(str(tag.id))
        legacy = current['legacy'] if current else codes(old)
        projected = codes(new)
        rule = sorted(f'{s.node_id}:{int(s.include_descendants)}' for s in picks if s.node_id in by_id)
        results.append(dict(id=str(tag.id), mixed=mixed, unlimited=unlimited, invalid=invalid,
                            selections=current['selections'] if current else rule, legacy=legacy, projected=projected))
        if not mixed:
            independent[tag.id] = None if unlimited else (set(legacy), set(projected))

    by_user = defaultdict(list)
    for binding in assignments:
        if binding.tag_id in independent:
            by_user[binding.user_id].append(independent[binding.tag_id])
    changed = 0
    for grants in by_user.values():
        if None in grants or all(a == b for a, b in grants):
            continue
        before, after = zip(*grants)
        if set().union(*before) != set().union(*after):
            changed += 1
    return dict(nodes=nodes, tags=results, changed_users=changed)


async def cost_center_scope(user, db):
    if await scope_filter._is_super_admin(user, db):
        return None
    selections = []
    for tag, nodes, _ in await scope_filter._get_user_tags(user.id, db):
        if tag.dimension != 'cost_center' or not tag.org_scope_enabled or tag.person_scope_enabled:
            continue
        if tag.org_scope_unlimited:
            return None
        selections.extend(nodes)
    if not selections:
        raise HTTPException(403, '无可用成本中心范围')
    return selections


async def person_candidate_access(user, db):
    from sqlalchemy import false
    from app.permissions.masker import get_hidden_columns, get_sensitive_columns
    from app.permissions.strategy import SCOPE_STRATEGY_PERSON_FIRST

    table = scope_filter.ROSTER_TABLE
    clause = await scope_filter.build_scope_filter(user, table, db, strategy=SCOPE_STRATEGY_PERSON_FIRST)
    if clause is false():
        raise HTTPException(403, '无可用人员范围')
    blocked = await get_hidden_columns(user, table, db, tool_key=None) | await get_sensitive_columns(user, table, db)
    return clause, blocked


async def cc_reference_scope(user, db, *, lock=False):
    from sqlalchemy import select
    from app.core.deps import user_has_op
    from app.data.models import CostCenterNode
    from app.warehouse.service.tree_health import analyze_tree

    if lock:
        await lock_cost_center_tree(db)
    if not await user_has_op(user, db, 'system.scopes', 'V') or not await user_has_op(user, db, 'people.cost_center', 'V'):
        raise HTTPException(403, '无可用成本中心范围')
    grants = await cost_center_scope(user, db)
    stmt = select(CostCenterNode).order_by(CostCenterNode.level, CostCenterNode.code)
    rows = (await db.scalars(stmt.with_for_update(read=True) if lock else stmt)).all()
    root = fixed_cc_root(rows)
    if rows and (root is None or not analyze_tree('cost_center', rows, CC_ROOT_EXEMPT_CODES).eligible):
        raise HTTPException(409, '成本中心树异常，无法核验范围')
    scope = TreeScope(rows, grants)
    if root:
        scope.selectable.discard(root.id)
        scope.expandable.discard(root.id)
    if grants and not scope.permits(grants, False):
        raise HTTPException(403, '成本中心范围已失效')
    return scope


def visible_cost_centers(rows, selections, include_inactive):
    by_id = {row.id: row for row in rows}
    selected = set()
    subtrees = set()
    for entry in selections or []:
        if entry.node_id not in by_id or not by_id[entry.node_id].is_active:
            raise HTTPException(403, '成本中心范围已失效')
        selected.add(entry.node_id)
        if entry.include_descendants:
            subtrees.add(entry.node_id)
    visible = []
    for row in rows:
        current = row
        allowed = selections is None or row.id in selected
        while current is not None:
            if not include_inactive and not current.is_active:
                break
            allowed = allowed or current.id in subtrees
            current = by_id.get(current.parent_id)
        else:
            if allowed:
                visible.append(row)
    return visible


def fixed_cc_root(rows):
    roots = [row for row in rows if row.parent_id is None]
    if len(roots) == 1 and roots[0].code == CC_ROOT_CODE and roots[0].level == 0 and roots[0].is_active:
        return roots[0]
    return None


async def cc_maintainer(user, db, rows):
    from sqlalchemy import select

    if not rows or any(row.source_mode not in ('local', 'external_sync') for row in rows):
        return False
    return await scope_filter._is_super_admin(user, db) or await db.scalar(select(_unlimited_tree_grant(user.id, 'cost_center')))


async def cc_edit_fields(db, rows, *, node=None):
    from app.warehouse.asset_sink_tree import cc_portal_fields

    targets = [node] if node else rows
    external = []
    if any(r.source_mode == 'external_sync' and r.code != CC_ROOT_CODE for r in targets):
        external = await cc_portal_fields(db, writing=node is not None)
    root_fields = ['name'] if local_maintenance(rows, None) else []
    return {r.id: root_fields if r.code == CC_ROOT_CODE else
            ['name', 'parent_id', 'is_active'] if r.source_mode == 'local' else external for r in targets}


async def guard_cc_range_change(db, node, old_chain, new_chain, active):
    from sqlalchemy import select, or_
    from app.scopes.models import ScopeTag, ScopeTagSelection as Selection

    before = {r.id for r in old_chain[1:]} if node.is_active else set()
    after = {r.id for r in new_chain} if active else set()
    conditions = []
    if before != after:
        conditions.append(Selection.include_descendants & Selection.node_id.in_(before ^ after))
    if active != node.is_active:
        conditions.append(Selection.node_id == node.id)
    if not conditions:
        return
    linked = select(Selection.id).join(ScopeTag, ScopeTag.id == Selection.tag_id).where(
        ScopeTag.dimension == 'cost_center', or_(*conditions))
    if await db.scalar(linked.limit(1)) is not None:
        raise HTTPException(409, '本次修改会影响成本中心授权范围')


def local_maintenance(rows, selections):
    return selections is None and bool(rows) and all(row.source_mode == 'local' for row in rows)


async def lock_cost_center_tree(db):
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": "cost_center_tree:write"},
    )


async def ensure_cc_root(db) -> int:
    """幂等确保成本中心固定根存在，返回其 id。

    树为空时创建根；树已有节点但缺固定根时创建，并把现有业务根
    （parent_id 为空）挂到固定根下。固定根编码不可变。
    """
    from app.data.models import CostCenterNode
    from sqlalchemy import select

    rows = (await db.execute(select(CostCenterNode).execution_options(populate_existing=True))).scalars().all()
    root = next((node for node in rows if node.code == CC_ROOT_CODE), None)
    now = datetime.now(timezone.utc)
    if root is None:
        root = CostCenterNode(
            code=CC_ROOT_CODE,
            name=CC_ROOT_DEFAULT_NAME,
            parent_id=None,
            level=0,
            is_leaf=False,
            is_active=True,
            source_mode="local",
            synced_at=now,
        )
        db.add(root)
        await db.flush()
    else:
        # 固定根必须作为树容器：复位 parent/level/is_active
        root.parent_id = None
        root.level = 0
        root.is_leaf = False
        root.is_active = True
        root.synced_at = now
    # 现有业务根（parent_id 为空）挂到固定根下；固定根 path 按当前名称
    business_roots = [node for node in rows if node.parent_id is None and node.code != CC_ROOT_CODE]
    for node in business_roots:
        node.parent_id = root.id
    root.path = f"/{root.name}/" if root.name else ""
    return root.id


def cost_center_structure(rows):
    by_id = {node.id: node for node in rows}
    if len(by_id) != len(rows) or len({node.code for node in rows}) != len(rows):
        raise ValueError("成本中心节点身份或编码重复")
    structure = {}
    for node in rows:
        chain = []
        seen = set()
        current = node
        while current is not None:
            if current.id in seen:
                raise ValueError("成本中心树存在循环引用")
            seen.add(current.id)
            chain.append(current)
            if len(chain) > 50:
                raise ValueError("成本中心树超过现有路径计算支持的50级深度")
            if current.parent_id is None:
                break
            current = by_id.get(current.parent_id)
            if current is None:
                raise ValueError("成本中心父节点不存在")
        # 固定技术根不计业务层级：业务链 = chain 去掉固定根
        business_chain = [item for item in chain if item.code != CC_ROOT_CODE]
        depth = len(business_chain)
        if depth == 0:
            # 固定根自身：path 仅含自身名称（无前缀）
            path = f"/{node.name}/"
        else:
            path = "/" + "/".join(item.name for item in reversed(business_chain)) + "/"
        if len(path) > 1024:
            raise ValueError("成本中心路径不能超过1024个字符")
        structure[node.id] = (depth, path, chain)
    return structure


def business_path_of(parent, name: str, structure) -> str:
    """计算挂在 parent 下的新节点 path（业务 path 不拼固定技术根前缀）。"""
    if parent is None or parent.code == CC_ROOT_CODE:
        return f"/{name}/"
    return structure[parent.id][1] + name + "/"


def chain_depth(chain: list) -> int:
    """业务层级深度：chain 去掉固定技术根后的节点数。"""
    return len([item for item in chain if item.code != CC_ROOT_CODE])


def recompute_cost_center_structure(rows):
    structure = cost_center_structure(rows)
    parents = {node.parent_id for node in rows if node.parent_id is not None}
    for node in rows:
        node.level, node.path, _ = structure[node.id]
        node.is_leaf = node.id not in parents
