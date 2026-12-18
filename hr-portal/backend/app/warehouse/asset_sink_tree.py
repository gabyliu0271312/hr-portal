"""UCP 资产写入的树资产专用分支（方案乙-1：直写树表，无中间表）。

树资产与普通实体宽表的差异：
- 树表没有 pk_hash 列（写入器不能按通用分支算 hash 直写）；
- 树结构列（parent_id/level/is_leaf/path/source_mode/synced_at）不能由
  UCP 映射提供，必须服务端按"编码唯一、挂根、默认启用"规则计算；
- 增量语义：同 code 更新/复用旧 ID，新 code 插入，不删除已有节点
  （含 local 节点），不执行缺行清理。

识别：目标资产的 table_columns 存在 tree_role 元数据即为树资产。
两棵树（org_tree / cost_center_tree）共用本分支，列角色由
table_columns.tree_role 配置（沿 0303 模式），不硬编码列名。

挂点：WarehouseAssetSink.write 在通用分支之前检测目标资产是否树，
是则走本模块；否则保持通用分支不变。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.ddl import validate_column_name
from app.data.models import CostCenterNode, OrgNode
from app.datasources.sync_service import (
    _ORG_ROOT_CODE,
    _resolve_tree_roles,
    _TREE_ROLE_CODE,
    _TREE_ROLE_NAME,
    _TREE_ROLE_PARENT,
    _TREE_ROLE_ACTIVE,
)

# 组织树默认 active 值（沿 _sync_org_tree 现有口径）
_ORG_ACTIVE_VALUES = ("启用", "生效", "正常")

# 成本中心树固定技术根（沿 app.trees.service.CC_ROOT_CODE）
_CC_ROOT_CODE = "root costcenter"

# 已接入 UCP 树资产直写的树表白名单（方案乙-1）。
# 新树资产接入时在此登记，并补齐 table_columns.tree_role 元数据。
TREE_ASSET_NAMES = frozenset({"org_tree", "cost_center_tree"})

# 树结构重算（写后调用，保持 level/path/is_leaf 一致）——延迟导入避免环
_TREE_RECOMPUTE = {
    "org_tree": None,          # 经 _recompute_tree_paths + 结构现算
    "cost_center_tree": None,  # 经 recompute_cost_center_structure
}


def _is_tree_asset(table_name: str, tree_roles: dict[str, str]) -> bool:
    """是否树资产：存在 tree_role 元数据且至少解析出 code 角色。"""
    return bool(tree_roles.get(_TREE_ROLE_CODE))


async def is_tree_target(table_name: str, db: AsyncSession) -> bool:
    """入口级树资产检测（幂等）：读 table_columns.tree_role，有 tree_code 即树资产。"""
    roles = await _resolve_tree_roles(table_name, db)
    return _is_tree_asset(table_name, roles)


def _active_from(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip()
    if text in _ORG_ACTIVE_VALUES:
        return True
    if text == "停用":
        return False
    raise ValueError("树资产启用状态无效")


def _cc_direct_sink(tpl):
    from app.ucp.pipeline_template import validate_graph, topologically_sort_nodes

    nodes, edges = validate_graph(tpl.nodes_json, tpl.edges_json)
    ordered = topologically_sort_nodes(nodes, edges)
    start, source, sink = ordered
    if ([n['type'] for n in ordered] != ['START_TRIGGER', 'CONNECTOR', 'WAREHOUSE_ASSET_SINK']
            or len(edges) != 2 or any(e['condition'] for e in edges)
            or {(e['from'], e['to']) for e in edges} != {(start['id'], source['id']), (source['id'], sink['id'])}):
        raise ValueError('仅允许直连流程')
    return nodes, source, sink['config']


def _cc_targets(cfg):
    from app.mapping.dto import MappingDocumentV1
    from app.ucp.pipeline_engine import _mapping_storage_mode

    if _mapping_storage_mode(cfg) == 'component_v1':
        rules = MappingDocumentV1.from_dict(cfg['mapping_component']).ruleSet.rules
        return {key for rule in rules if rule.enabled for key in rule.targetFields}
    return {rule['target'] for rule in cfg.get('mapping') or [] if rule.get('source') and rule.get('target')}


async def cc_mapped_rows(db, cfg, rows):
    roles = await _resolve_tree_roles('cost_center_tree', db)
    protected = {roles.get(_TREE_ROLE_PARENT), roles.get(_TREE_ROLE_ACTIVE)} - _cc_targets(cfg)
    if not protected:
        return rows
    return [{key: value for key, value in row.items() if key not in protected} for row in rows]


async def _cc_unique_template(db, *, writing=False):
    from sqlalchemy.dialects.postgresql import JSONB
    from app.ucp.models import UcpPipelineConfig as Config, UcpPipelineTemplate as Template

    target = {'target_asset': 'cost_center_tree'}
    stmt = select(Template).where(Template.nodes_json.cast(JSONB).contains([{'config': target}])).limit(2)
    if writing:
        stmt = stmt.with_for_update(read=True)
    templates = (await db.execute(stmt.execution_options(populate_existing=True))).scalars().all()
    if len(templates) != 1:
        return None
    tpl = templates[0]
    steps = Config.steps.cast(JSONB)
    if await db.scalar(select(Config.id).where(Config.status == 1, (Config.pipeline_code == tpl.template_code)
            | steps.contains([target]) | steps.contains([{'config': target}])).limit(1)) is not None:
        return None
    return tpl


async def cc_portal_fields(db, *, writing=False):
    from app.data.models import TableColumn
    from app.mapping.errors import MappingException
    from app.ucp.models import UcpResource, UcpResourceDataObject, UcpSystem
    from app.ucp.pipeline_engine import _catalog_field_ids, _mapping_storage_mode
    from app.ucp.pipeline_template import _validate_warehouse_sink_assets

    tpl = await _cc_unique_template(db, writing=writing)
    if tpl is None:
        return []
    try:
        nodes, source, cfg = _cc_direct_sink(tpl)
        src = source['config']
        if (cfg.get('target_asset') != 'cost_center_tree' or cfg.get('event_fields') or src.get('params')
                or cfg.get('write_mode', 'upsert') not in ('upsert', 'incremental_upsert', 'current_snapshot')
                or ('input_key' in cfg and cfg['input_key'] not in (f"${{{source['id']}.data}}", f"${{{source['id']}.result.data}}"))):
            return []
        ids = [src[key] for key in ('system_id', 'resource_id', 'data_object_id')]
        if not all(type(value) is int and 0 < value < 2**63 for value in ids):
            return []
        active = select(UcpResource.id).join(UcpSystem, UcpSystem.id == UcpResource.system_id).join(
            UcpResourceDataObject, UcpResourceDataObject.resource_id == UcpResource.id).where(
            UcpSystem.id == ids[0], UcpResource.id == ids[1], UcpResourceDataObject.id == ids[2],
            UcpSystem.is_active == 1, UcpSystem.is_catalog_test_instance == 0,
            UcpResource.status == 1, UcpResourceDataObject.is_active == 1)
        if not await db.scalar(active):
            return []
        await _validate_warehouse_sink_assets(db, nodes)
        columns = (await db.scalars(select(TableColumn).where(TableColumn.table_name == 'cost_center_tree'))).all()
        roles = {c.tree_role: c.column_code for c in columns if c.tree_role}
        if (len(roles) != sum(bool(c.tree_role) for c in columns)
                or [c.column_code for c in columns if c.is_pk_part] != [roles[_TREE_ROLE_CODE]]):
            return []
        targets = _cc_targets(cfg)
        if not {roles[_TREE_ROLE_CODE], roles[_TREE_ROLE_NAME]} <= targets:
            return []
        if _mapping_storage_mode(cfg) == 'component_v1':
            catalog = set(_catalog_field_ids(cfg.get('mapping_source_catalog')))
            rules = cfg['mapping_component']['ruleSet']['rules']
            if not catalog or any(not set(r['sourceFields']) <= catalog for r in rules if r.get('enabled', True)):
                return []
        elif any(not r.get('source') for r in cfg['mapping']):
            return []
        return [field for role, field in ((_TREE_ROLE_PARENT, 'parent_id'), (_TREE_ROLE_ACTIVE, 'is_active'))
                if roles[role] not in targets]
    except (ValueError, TypeError, AttributeError, KeyError, RuntimeError, MappingException):
        return []


async def cc_candidate_plan(db, user):
    from fastapi import HTTPException
    from app.core.config import settings
    from app.core.deps import user_has_op
    from app.datasources.policy import snapshot_scope
    from app.ucp import pipeline_engine as engine
    from app.ucp.models import UcpPipelineConfig, UcpResource, UcpResourceDataObject, UcpSystem
    from app.ucp.pipeline_template import _validate_warehouse_sink_assets, report_snapshot_scope

    for op in ('V', 'U'):
        if not await user_has_op(user, db, 'ucp.pipelines', op):
            raise HTTPException(403, '无流程对照权限')
    code = settings.CC_COMPARISON_PIPELINE
    pin, _, evidence_scope = settings.CC_COMPARISON_PIN.partition(':')
    import re
    if not code or not re.fullmatch(r'[0-9a-f]{64}:[0-9a-f]{64}', settings.CC_COMPARISON_PIN):
        raise HTTPException(409, '尚未核准成本中心候选流程')
    tpl = await _cc_unique_template(db)
    if (not tpl or tpl.template_code != code
            or await db.scalar(select(UcpPipelineConfig.id).where(UcpPipelineConfig.pipeline_code == code)) is not None):
        raise ValueError('流程身份冲突')
    try:
        await engine.check_pipeline_trigger_permission(db, code, user)
    except engine.PipelinePermissionError:
        raise HTTPException(403, '无流程对照权限') from None
    nodes, source, cfg = _cc_direct_sink(tpl)
    src = source['config']
    if (cfg.get('target_asset') != 'cost_center_tree' or cfg.get('write_mode', 'current_snapshot') != 'current_snapshot'
            or ('input_key' in cfg and cfg['input_key'] not in (f"${{{source['id']}.data}}", f"${{{source['id']}.result.data}}"))
            or cfg.get('event_fields') or src.get('params')
            or any(type(src.get(k)) is not int or not 0 < src[k] < 2**63 for k in ('resource_id','data_object_id','system_id'))):
        raise ValueError('候选输入不符')
    resource = await db.get(UcpResource, src['resource_id'], populate_existing=True)
    obj = await db.get(UcpResourceDataObject, src['data_object_id'], populate_existing=True)
    system = await db.get(UcpSystem, src['system_id'], populate_existing=True)
    if (not system or system.is_active != 1 or system.is_catalog_test_instance or not resource or not obj
            or resource.adapter_code != 'BEISEN_REPORT_PULL_ADAPTER' or resource.status != 1
            or obj.is_active != 1 or obj.resource_id != resource.id or resource.system_id != system.id
            or not isinstance(obj.object_config, dict) or not obj.object_config.get('report_id')):
        raise ValueError('来源已变化')
    connection = report_snapshot_scope(resource, obj)
    if '_snapshot_scope' in src and src['_snapshot_scope'] != connection:
        raise ValueError('来源范围已变化')
    from app.data.models import TableColumn
    columns = (await db.scalars(select(TableColumn).where(TableColumn.table_name == 'cost_center_tree'))).all()
    roles = {c.tree_role: c.column_code for c in columns if c.tree_role}
    binding = [code, tpl.version, tpl.nodes_json, tpl.edges_json, obj.field_mapping, roles]
    if '_snapshot_scope' not in src:
        binding.append(connection)
    digest = snapshot_scope(binding)
    if (digest != pin or len(roles) != sum(bool(c.tree_role) for c in columns)
            or [c.column_code for c in columns if c.is_pk_part] != [roles[_TREE_ROLE_CODE]]):
        raise ValueError('核准配置已变化')
    await _validate_warehouse_sink_assets(db, nodes)
    names = {roles[_TREE_ROLE_CODE]: 'code', roles[_TREE_ROLE_NAME]: 'name',
             roles[_TREE_ROLE_PARENT]: 'parent_code', roles[_TREE_ROLE_ACTIVE]: 'is_active'}
    targets = _cc_targets(cfg)
    if (len(names) != 4 or not {roles[_TREE_ROLE_CODE], roles[_TREE_ROLE_NAME]} <= targets
            or not targets <= set(cfg['field_whitelist']) <= names.keys()):
        raise ValueError('候选字段不符')
    if engine._mapping_storage_mode(cfg) == 'component_v1':
        from app.mapping.dto import MappingDocumentV1
        document = MappingDocumentV1.from_dict(cfg['mapping_component'])
        rules = [rule for rule in document.ruleSet.rules if rule.enabled]
        inputs = {key for rule in rules for key in rule.sourceFields}
        fields = engine._catalog_field_ids(cfg.get('mapping_source_catalog'))
        if not fields or not inputs <= set(fields):
            raise ValueError('候选字段目录不完整')
        cfg = {**cfg, 'mapping_source_catalog': [{'field_id': key} for key in sorted(set(fields))],
               'mapping_target_catalog': [{'field_id': key} for key in cfg['field_whitelist']]}
    else:
        inputs = {rule['source'] for rule in cfg['mapping']}
        if len(inputs) != len(cfg['mapping']) or not all(inputs):
            raise ValueError('候选映射不完整')
    return dict(version=tpl.version, digest=digest, scope=evidence_scope, config=cfg, roles=roles,
                inputs=inputs, targets=targets, source_fields=[field for key, field in names.items() if key in targets],
                resource=resource.resource_code, circuit=resource.circuit_breaker_config or {},
                credential=resource.credential_id, adapter=resource.adapter_code, mapping=obj.field_mapping,
                params={**(resource.protocol or {}), **(resource.report_config or {}), 'object_config': obj.object_config})


async def read_cc_candidate(db, plan, batch):
    from app.datasources.policy import require_snapshot_evidence
    from app.ucp import pipeline_engine as engine

    cfg, roles = plan['config'], plan['roles']
    resource, circuit = plan['resource'], plan['circuit']
    try:
        engine.cb_check(resource, circuit)
        engine.rl_acquire(f'resource:{resource}', {})
        secrets = await engine.decrypt_credential_secrets(db, plan['credential']) if plan['credential'] else {}
    except Exception:
        raise RuntimeError('来源不可用') from None
    try:
        result = await engine.get_adapter(plan['adapter'])(plan['params'], secrets, db)
    except Exception:
        engine.cb_record_failure(resource, circuit, error_code='ADAPTER_EXCEPTION')
        raise RuntimeError('无法读取核准来源') from None
    if result.status != 'success':
        engine.cb_record_failure(resource, circuit, error_code='ADAPTER_FAILED')
        raise ValueError('快照读取失败')
    engine.cb_record_success(resource, circuit)
    rows, evidence = result.data, result.snapshot_evidence
    if (result.failed_count or not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows)
            or not result.row_count == result.success_count == len(rows)):
        raise ValueError('快照读取失败')
    require_snapshot_evidence('current_snapshot', rows, evidence)
    if evidence.scope != plan['scope']:
        raise ValueError('快照范围未核准')
    rules = engine._resource_mapping_rules(plan['mapping'])
    if rules:
        rows = [engine._apply_mapping_rules(row, rules) for row in rows]
    if any(not plan['inputs'] <= row.keys() for row in rows):
        raise ValueError('候选来源缺少映射字段')
    if engine._mapping_storage_mode(cfg) == 'component_v1':
        ctx = engine.PipelineContext(batch, batch)
        mapped = (await engine._execute_mapping_component(cfg, rows, ctx, caller='warehouse_sink'))['data']
    else:
        mapped = [engine._apply_mapping_rules(row, cfg['mapping']) for row in rows]
    mapped = [{k: v for k, v in row.items() if k in plan['targets']} for row in mapped]
    engine._validate_sink_rows(mapped, cfg.get('validations') or [])
    parsed = _parse_tree_rows('cost_center_tree', mapped, cfg['field_whitelist'], cfg.get('primary_key'), roles)
    expected = set(plan['source_fields'])
    if len(parsed) != evidence.expected_rows or any(r.keys() != expected for r in parsed):
        raise ValueError('候选字段或行数不完整')
    return parsed


async def _write_tree_upsert(
    db: AsyncSession,
    *,
    table_name: str,
    rows: list[dict],
    field_whitelist: list[str],
    default_active: bool = True,
    primary_key=None,
) -> dict:
    """树资产增量 upsert：按业务编码列复用旧 ID / 更新 / 新建，不删已有节点。

    - 编码列 / 名称列来自 tree_role 配置（table_columns），不硬编码列名。
    - 成本中心非空父编码须命中同批或存量；显式空挂根，未返回时新增挂根、更新保留。
    - 启用态：源行提供启用列时按启用值解析；否则默认启用。
    - 结构列（level/path/is_leaf）由树结构重算函数在写后统一计算。
    - source_mode 统一 external_sync；已有节点不改变其 source_mode。
    """
    tree_roles = await _resolve_tree_roles(table_name, db)
    parsed = _parse_tree_rows(table_name, rows, field_whitelist, primary_key, tree_roles)
    return await _upsert_tree_nodes(db, table_name, parsed, set(field_whitelist), default_active)


def _parse_tree_rows(table_name, rows, field_whitelist, primary_key, tree_roles):
    whitelist = {validate_column_name(field) for field in field_whitelist}
    col_code = tree_roles.get(_TREE_ROLE_CODE)
    col_name = tree_roles.get(_TREE_ROLE_NAME)
    col_parent = tree_roles.get(_TREE_ROLE_PARENT)
    col_active = tree_roles.get(_TREE_ROLE_ACTIVE)
    if not col_code:
        raise ValueError(f"树资产 {table_name} 未配置 tree_code 角色")
    if col_code not in whitelist or primary_key not in (None, col_code, [col_code]):
        raise ValueError("树资产必须使用已批准的编码业务主键")
    root_code = _CC_ROOT_CODE if table_name == "cost_center_tree" else _ORG_ROOT_CODE
    parsed = []
    for row in rows:
        if not isinstance(row, dict) or row.get(col_code) is None or not str(row[col_code]).strip():
            raise ValueError("树资产缺少编码业务主键")
        code = str(row[col_code]).strip()
        if code == root_code:
            continue
        item = {"code": code}
        if col_name in whitelist and col_name in row:
            if row[col_name] is None or not str(row[col_name]).strip():
                raise ValueError("树资产名称不能为空")
            item["name"] = str(row[col_name]).strip()
        if col_parent in whitelist and col_parent in row:
            item["parent_code"] = str(row[col_parent]).strip() if row[col_parent] is not None else None
        if col_active in whitelist and col_active in row:
            item["is_active"] = _active_from(row[col_active])
        parsed.append(item)
    if not parsed:
        raise ValueError("树资产缺少有效业务节点")
    if len({item['code'] for item in parsed}) != len(parsed):
        raise ValueError(f"外部 {table_name} 编码重复")
    return parsed


async def _upsert_tree_nodes(db, table_name, parsed, whitelist, default_active):
    root_code = _CC_ROOT_CODE if table_name == 'cost_center_tree' else _ORG_ROOT_CODE
    if table_name == "cost_center_tree":
        batch_codes = {item['code'] for item in parsed}
        model = CostCenterNode
        from app.trees.service import ensure_cc_root, lock_cost_center_tree
        await lock_cost_center_tree(db)
        if await db.scalar(select(model.id).where(model.code.in_(batch_codes), model.source_mode != 'external_sync').limit(1)) is not None:
            raise ValueError('外部成本中心编码与本地节点冲突，已停止本批次写入')
        parents = set()
        for item in parsed:
            parent = item.get('parent_code')
            if parent == item['code']:
                raise ValueError('成本中心上级编码不能指向自身')
            if parent and parent != root_code and parent not in batch_codes:
                parents.add(parent)
        if parents:
            stmt = select(model.code).where(model.code.in_(parents)).with_for_update(read=True)
            if parents - set((await db.execute(stmt)).scalars().all()):
                raise ValueError('成本中心上级编码不存在，已停止本批次写入')
        await ensure_cc_root(db)
        await db.flush()
    else:
        model = OrgNode

    now = datetime.now(timezone.utc)

    existing = (await db.execute(select(model).execution_options(populate_existing=True))).scalars().all()
    existing_by_code = {node.code: node for node in existing}
    root = existing_by_code.get(root_code)

    # 根不存在（非成本中心树且无 RootOrg）→ 系统固定根
    if root is None:
        root = model(
            code=root_code,
            name="根",
            parent_id=None,
            level=0,
            is_leaf=False,
            is_active=True,
            synced_at=now,
        )
        db.add(root)
        await db.flush()
        existing_by_code[root_code] = root

    code_to_node: dict[str, Any] = {}
    for item in parsed:
        node = existing_by_code.get(item["code"])
        if node is None:
            kwargs = {
                "code": item["code"],
                "name": item.get("name", item["code"]),
                "parent_id": None,
                "level": 1,
                "is_leaf": False,
                "is_active": item.get("is_active", default_active),
                "synced_at": now,
            }
            # 源行提供父编码时记录业务父编码列（挂父在第二遍统一处理）
            if "parent_code" in item and hasattr(model, "parent_code"):
                kwargs["parent_code"] = item["parent_code"]
            # source_mode 仅 cost_center_tree 有（0304）；org_tree 无此列
            if hasattr(model, "source_mode"):
                kwargs["source_mode"] = "external_sync"
            node = model(**kwargs)
            db.add(node)
        else:
            if "name" in item:
                node.name = item["name"]
            if "is_active" in item:
                node.is_active = item["is_active"]
            node.synced_at = now
            # 源行提供父编码时同步业务父编码列；缺省保留原值（不覆盖）
            if "parent_code" in item and hasattr(model, "parent_code"):
                node.parent_code = item["parent_code"]
            # 已有节点不改变 source_mode（local 保留 local）
        code_to_node[item["code"]] = node
    await db.flush()

    # 第二遍连父（此时所有 id 已分配；父查找范围=存量树 + 本次行，
    # 否则父节点不在本次报表行内时父编码静默失效、误挂根）
    parent_pool = {**existing_by_code, **code_to_node}
    for item in parsed:
        node = code_to_node[item["code"]]
        if "parent_code" not in item and item["code"] in existing_by_code:
            continue
        pcode = item.get("parent_code")
        if model is CostCenterNode:
            node.parent_id = parent_pool[pcode].id if pcode else root.id
        elif pcode and pcode in parent_pool and pcode != item["code"]:
            node.parent_id = parent_pool[pcode].id
        else:
            node.parent_id = root.id

    # is_leaf / level / path 统一重算
    if table_name == "cost_center_tree":
        from app.trees.service import recompute_cost_center_structure
        recompute_cost_center_structure(list(parent_pool.values()))
    else:
        from app.datasources.sync_service import _recompute_tree_paths
        # 组织树 level 由父链深度推算（Root 下第一个业务组织=1），path 全量重算
        by_id = {n.id: n for n in parent_pool.values()}
        def _level_of(node) -> int:
            depth = 1
            cur = node.parent_id
            seen = set()
            while cur is not None and cur not in seen and cur in by_id:
                seen.add(cur)
                parent = by_id[cur]
                if parent.code == _ORG_ROOT_CODE:
                    break
                depth += 1
                cur = parent.parent_id
            return depth
        for n in code_to_node.values():
            n.level = _level_of(n)
        root.level = 0
        await _recompute_tree_paths(model, db)

    await db.flush()
    written = len(parsed)
    return {
        "target_asset": table_name,
        "write_mode": "upsert",
        "written_count": written,
        "inserted_count": None,
        "updated_count": None,
        "deleted_count": 0,
        "field_whitelist": sorted(whitelist),
        "tree_asset": True,
    }
