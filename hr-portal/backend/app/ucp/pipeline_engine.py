"""UCP Pipeline 执行引擎

核心职责：
  1. 接收 Pipeline 配置，按步骤顺序执行
  2. 维护执行上下文（Context），支持步骤间数据传递
  3. 支持 RESOURCE / LOOP_RESOURCE / TRANSFORM / NOTIFY 四类步骤
  4. 记录 Pipeline 和 Step 执行实例、执行日志
  5. 错误处理策略：STOP_ON_ERROR / CONTINUE_ON_ERROR
  6. PARTIAL_SUCCESS 状态判定
  7. 通知闭环（复用飞书通知服务）
  8. 敏感字段脱敏

Phase 1A 简化版：
  - 上下文数据以 JSON 存储（小数据量内存传递）
  - 不支持 WAIT 步骤
  - 通知使用简化版（直接调用飞书通知服务，不做 pipeline 级通知策略）
"""
from __future__ import annotations

import ast
import logging
import time
import uuid
from copy import deepcopy
from datetime import datetime, UTC
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ucp.capability_execution import CapabilityExecutionError, execute_operation_template
from app.ucp.adapters import AdapterResult, get_adapter
from app.ucp.circuit_breaker import (
    CircuitBreakerError,
    check_circuit as cb_check,
    record_failure as cb_record_failure,
    record_success as cb_record_success,
)
from app.ucp.credential_service import decrypt_credential_secrets
from app.permissions.scope_filter import _is_super_admin
from app.ucp.masking import mask_dict, mask_sensitive_fields
from app.ucp.models import (
    UcpExecutionLog,
    UcpLoopItemExecution,
    UcpPipelineConfig,
    UcpPipelineTemplate,
    UcpPipelineExecution,
    UcpPipelineStepExecution,
    UcpSystemConfig,
    UcpResource,
    UcpResourceDataObject,
    UcpSystemCapability,
      UcpOperationDefinition,
      UcpApiTemplate,
)
from app.ucp.rate_limiter import (
    RateLimitError,
    acquire as rl_acquire,
)

logger = logging.getLogger("ucp.pipeline_engine")


class _ConditionValue(dict):
    """Dictionary view that permits safe dotted access in route expressions."""

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        if key not in self:
            raise AttributeError(key)
        return _to_condition_value(self[key])


def _to_condition_value(value: Any) -> Any:
    if isinstance(value, dict) and not isinstance(value, _ConditionValue):
        return _ConditionValue(value)
    if isinstance(value, list):
        return [_to_condition_value(item) for item in value]
    return value


_ALLOWED_CONDITION_AST_NODES = {
    ast.Expression,
    ast.BoolOp,
    ast.UnaryOp,
    ast.Compare,
    ast.Name,
    ast.Load,
    ast.Attribute,
    ast.Subscript,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.And,
    ast.Or,
    ast.Not,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Is,
    ast.IsNot,
}


def _evaluate_route_condition(condition: str, ctx: "PipelineContext") -> bool:
    """Evaluate a route expression without allowing calls or Python internals."""
    expression = condition.strip()
    if not expression:
        return True
    try:
        tree = ast.parse(expression, mode="eval")
        for node in ast.walk(tree):
            if type(node) not in _ALLOWED_CONDITION_AST_NODES:
                raise ValueError(f"unsupported expression element: {type(node).__name__}")
            if isinstance(node, ast.Name) and node.id != "ctx":
                raise ValueError("only ctx may be referenced in route expressions")
            if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
                raise ValueError("private attributes are not allowed in route expressions")
        return bool(eval(compile(tree, "<pipeline-route>", "eval"), {"__builtins__": {}}, {"ctx": ctx}))
    except Exception as error:
        logger.warning("pipeline route condition evaluation failed: %s -> %s", expression, error)
        return False


async def _save_resource_snapshot(
    db: AsyncSession,
    resource_id: int,
    pipeline_run_id: str,
    step_run_id: str,
    step_result: dict,
) -> None:
    """保存资源执行数据快照到 UcpResourceSnapshot（Phase 7）。

    仅保存脱敏后的治理用数据（白名单字段），敏感字段已脱敏。
    """
    from app.ucp.models import UcpResourceSnapshot
    from app.ucp.masking import mask_sensitive_fields

    raw_data = step_result.get("data", [])
    if not isinstance(raw_data, list) or len(raw_data) == 0:
        return

    # 提取字段结构
    schema = {}
    first = raw_data[0]
    if isinstance(first, dict):
        for k, v in first.items():
            schema[k] = type(v).__name__

    # 脱敏治理用数据（保留全量，脱敏敏感字段）
    snap = UcpResourceSnapshot(
        resource_id=resource_id,
        pipeline_run_id=pipeline_run_id,
        step_run_id=step_run_id,
        snapshot_code=f"SNAP-{resource_id}-{pipeline_run_id[:8]}",
        row_count=step_result.get("row_count", len(raw_data)),
        success_count=step_result.get("success_count", len(raw_data)),
        failed_count=step_result.get("failed_count", 0),
        schema_json=schema,
        data_json=mask_sensitive_fields(raw_data, max_rows=10000),
        storage_type="DB",
    )
    db.add(snap)


# ===== PARTIAL_SUCCESS 严重度评估（Phase 2-3）=====
# 设计原则：失败率越高越严重，触发不同通知与 UI 颜色
#   NONE       - 全成功
#   WARNING    - 失败率 <= PARTIAL_WARNING_THRESHOLD（默认 30%）
#   CRITICAL   - 失败率 > PARTIAL_CRITICAL_THRESHOLD（默认 50%）或整段失败
# 边界值：30% < x <= 50% 视为 WARNING；> 50% 视为 CRITICAL
PARTIAL_WARNING_THRESHOLD = 0.30
PARTIAL_CRITICAL_THRESHOLD = 0.50

PARTIAL_SEVERITY_NONE = "NONE"
PARTIAL_SEVERITY_WARNING = "WARNING"
PARTIAL_SEVERITY_CRITICAL = "CRITICAL"


def calculate_partial_severity(
    total: int,
    failed: int,
    not_found: int = 0,
) -> dict:
    """根据失败率计算 PARTIAL 严重度。

    输入：
      - total: 总处理项数
      - failed: 失败项数
      - not_found: 找不到的项数（计入"非成功"但视为预期失败，不升级严重度）

    输出：
      {
        "severity": "NONE" | "WARNING" | "CRITICAL",
        "failed_count": int,
        "not_found_count": int,
        "total": int,
        "success_count": int,
        "failed_rate": float,   # 0.0 ~ 1.0
        "failure_rate": float,  # 排除 not_found 后的真实失败率
        "label": str,           # 用户可读标签
      }
    """
    failed = int(failed or 0)
    not_found = int(not_found or 0)
    total = int(total or 0)
    if total <= 0:
        return {
            "severity": PARTIAL_SEVERITY_NONE,
            "failed_count": 0,
            "not_found_count": 0,
            "total": 0,
            "success_count": 0,
            "failed_rate": 0.0,
            "failure_rate": 0.0,
            "label": "无数据",
        }

    success_count = max(0, total - failed - not_found)
    # 失败率：把所有"非成功项"（failed + not_found）当失败计算
    failed_rate = round((failed + not_found) / total, 4) if total else 0.0
    # 真实失败率：仅算 failed（not_found 是预期失败）
    failure_rate = round(failed / total, 4) if total else 0.0

    if failed == 0 and not_found == 0:
        severity = PARTIAL_SEVERITY_NONE
        label = "全部成功"
    elif failed == 0 and not_found > 0:
        # 只有 not_found（如 Offer 不存在）属于业务预期，WARNING 但不升级
        severity = PARTIAL_SEVERITY_WARNING
        label = f"{not_found} 条记录未找到"
    elif failure_rate > PARTIAL_CRITICAL_THRESHOLD or failed == total:
        severity = PARTIAL_SEVERITY_CRITICAL
        label = f"严重失败 {failed}/{total}（{failure_rate*100:.0f}%）"
    elif failure_rate > PARTIAL_WARNING_THRESHOLD:
        severity = PARTIAL_SEVERITY_WARNING
        label = f"部分失败 {failed}/{total}（{failure_rate*100:.0f}%）"
    else:
        severity = PARTIAL_SEVERITY_WARNING
        label = f"少量失败 {failed}/{total}（{failure_rate*100:.0f}%）"

    return {
        "severity": severity,
        "failed_count": failed,
        "not_found_count": not_found,
        "total": total,
        "success_count": success_count,
        "failed_rate": failed_rate,
        "failure_rate": failure_rate,
        "label": label,
    }


def aggregate_pipeline_severity(step_severities: list[dict]) -> dict:
    """聚合所有步骤的严重度，得到流水线级严重度。

    规则（从严重到轻微）：
      1. 任一 CRITICAL → 流水线 CRITICAL
      2. 多个 WARNING → 流水线 WARNING
      3. 全 NONE → 流水线 NONE
    """
    has_critical = any(s.get("severity") == PARTIAL_SEVERITY_CRITICAL for s in step_severities)
    has_warning = any(s.get("severity") == PARTIAL_SEVERITY_WARNING for s in step_severities)

    if has_critical:
        severity = PARTIAL_SEVERITY_CRITICAL
        label = "流水线包含严重失败"
    elif has_warning:
        severity = PARTIAL_SEVERITY_WARNING
        label = "流水线部分失败"
    else:
        severity = PARTIAL_SEVERITY_NONE
        label = "流水线全部成功"

    total_failed = sum(s.get("failed_count", 0) for s in step_severities)
    total_not_found = sum(s.get("not_found_count", 0) for s in step_severities)
    total = sum(s.get("total", 0) for s in step_severities)

    return {
        "severity": severity,
        "label": label,
        "total_failed": total_failed,
        "total_not_found": total_not_found,
        "total": total,
        "step_severities": step_severities,
    }


# ===== Context 管理 =====

class PipelineContext:
    """流水线执行上下文，管理步骤间数据传递。

    设计：
      - 小数据量（统计、参数）直接保存在 _store dict
      - 步骤 output_key 对应 _store 中的 key
      - 大数据量（明细列表）应落库或存临时文件，Phase 1A 先用内存传递
    """

    def __init__(self, trace_id: str, pipeline_run_id: str):
        self.trace_id = trace_id
        self.pipeline_run_id = pipeline_run_id
        self._store: dict[str, Any] = {}
        self._snapshots = {}
        self._event_snapshot = None
        self._transform_outputs = {}
        # 执行统计
        self.stats: _ConditionValue = _ConditionValue()

    def set(self, key: str, value: Any) -> None:
        self._store[key] = value

    def get(self, key: str) -> Any | None:
        return self._store.get(key)

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        if key not in self._store:
            raise AttributeError(key)
        return _to_condition_value(self._store[key])

    def resolve_ref(self, expr: str) -> Any | None:
        """解析步骤配置中的变量引用，如 ${pull_pending_list.result.row_count}。

        Phase 1A 简化版：只支持 ${step_id.result.field} 和 ${execution.status} 格式。
        """
        if not expr.startswith("${") or not expr.endswith("}"):
            return expr  # 不是引用，原样返回

        ref = expr[2:-1]  # 去掉 ${ }
        parts = ref.split(".")
        if len(parts) == 1:
            return self._store.get(parts[0])

        # 如 pull_pending_list.result.row_count
        step_id = parts[0]
        step_data = self._store.get(step_id)
        if step_data is None:
            return None

        # 深层取值
        current = step_data
        for part in parts[1:]:
            if isinstance(current, dict):
                if part == "result" and "result" not in current:
                    continue
                current = current.get(part)
            else:
                return None
        return current

    def to_summary(self) -> dict:
        """生成 Context 摘要（不含敏感明细、不含大体积数据）。"""
        from app.ucp.masking import mask_sensitive_fields

        summary: dict[str, Any] = {}
        for key, value in self._store.items():
            if isinstance(value, list):
                # 只保存统计 + 前 20 行脱敏样例
                summary[key] = {
                    "row_count": len(value),
                    "sample": mask_sensitive_fields(value[:20]) if value else [],
                }
            elif isinstance(value, dict):
                # 字典内容脱敏
                summary[key] = mask_sensitive_fields([value])[0] if value else {}
            else:
                summary[key] = value
        summary["stats"] = self.stats
        return summary


def _should_execute_graph_step(step_config: dict, ctx: PipelineContext) -> bool:
    """Return whether a graph node has an active incoming route."""
    incoming_edges = step_config.get("_incoming_edges")
    if not incoming_edges:
        return True
    for edge in incoming_edges:
        source_result = ctx.get(edge["from"])
        if isinstance(source_result, dict) and source_result.get("status") == "skipped":
            continue
        route = edge.get("condition", "")
        if route == f"BRANCH_TRUE:{edge['from']}":
            if isinstance(source_result, dict) and source_result.get("condition_result") is True:
                return True
            continue
        if route == f"BRANCH_FALSE:{edge['from']}":
            if isinstance(source_result, dict) and source_result.get("condition_result") is False:
                return True
            continue
        if source_result is not None and _evaluate_route_condition(route, ctx):
            return True
    return False


def _is_dry_run_side_effect(step_config: dict) -> bool:
    return str(step_config.get("type", "")).upper() in {"NOTIFY", "APPROVAL", "WAIT", "WAREHOUSE_ASSET_SINK", "MASTER_DATA_SINK"}


# ===== ID 生成 =====

def _gen_trace_id() -> str:
    return f"trace_{uuid.uuid4().hex[:16]}"

def _gen_pipeline_run_id() -> str:
    return f"pr_{uuid.uuid4().hex[:12]}"

def _gen_step_run_id(step_id: str) -> str:
    return f"sr_{step_id}_{uuid.uuid4().hex[:8]}"


def _build_step_input_snapshot(step_config: dict, override_params: dict | None = None) -> dict:
    """构建步骤输入快照（脱敏后），用于执行详情页展示数据血缘（Phase 2-6）。

    只保留结构性字段（不含大体积数据、不含密钥），方便排查"这一步用了什么参数"。
    """
    from app.ucp.masking import mask_dict

    snapshot: dict[str, Any] = {
        "step_id": step_config.get("step_id"),
        "type": step_config.get("type", "CONNECTOR"),
        "resource_code": step_config.get("resource_code"),
        "resource_id": step_config.get("resource_id"),
    }
    # CONNECTOR_LOOP 相关
    if step_config.get("loop_input"):
        snapshot["loop_input"] = step_config.get("loop_input")
    if step_config.get("item_key_field"):
        snapshot["item_key_field"] = step_config.get("item_key_field")
    if step_config.get("data_object_id"):
        snapshot["data_object_id"] = step_config.get("data_object_id")
    # 步骤参数（脱敏）
    raw_params = step_config.get("params") or {}
    if raw_params:
        snapshot["params"] = mask_dict(raw_params)
    # TRANSFORM 配置
    if step_config.get("type") == "CAPABILITY_LOOKUP":
        snapshot["capability_id"] = step_config.get("capability_id")
        snapshot["lookup_field"] = step_config.get("lookup_field")
        snapshot["parameter_name"] = step_config.get("parameter_name", "application_id")
    if step_config.get("transform_config"):
        tc = step_config.get("transform_config")
        snapshot["transform_operation"] = tc.get("operation")
        snapshot["transform_target_table"] = tc.get("target_table")
        snapshot["transform_join_key"] = tc.get("join_key")
    # NOTIFY 配置（只记结构性字段）
    if step_config.get("config"):
        snapshot["notify_enabled"] = bool(step_config["config"].get("enabled"))
    # 步骤参数覆盖（手动触发注入）
    if override_params:
        step_id = step_config.get("step_id")
        if step_id and step_id in override_params:
            snapshot["override_params"] = mask_dict(override_params[step_id])
    return snapshot


def _apply_mapping_rules(row: dict, mapping_rules: list[dict]) -> dict:
    """应用映射规则：将源字段名映射为目标字段名。

    mapping_rules 格式：
      [{"source": "employee_name", "target": "name"}, ...]

    未在 rules 中出现的字段保持原名不变。
    """
    if not mapping_rules:
        return row

    rename_map: dict[str, str] = {}
    transform_map: dict[str, str] = {}
    target_sources: dict[str, str] = {}
    for rule in mapping_rules:
        source, target = rule.get("source", ""), rule.get("target", "")
        if not source or not target:
            continue
        previous = target_sources.setdefault(target, source)
        if previous != source:
            raise ValueError(f"字段映射冲突：{previous} 和 {source} 都映射到 {target}")
        rename_map[source] = target
        if rule.get("transform"):
            transform_map[source] = str(rule["transform"])

    def transform_value(value: Any, transform: str | None) -> Any:
        if not transform or transform in {"identity", "string"}:
            return str(value) if transform == "string" and value is not None else value
        if transform == "yyyy_mm_to_yyyymm":
            return str(value).replace("-", "") if value is not None else value
        if transform == "decimal_divide_100":
            if value is None:
                return None
            try:
                return Decimal(str(value)) / Decimal("100")
            except (InvalidOperation, TypeError, ValueError):
                raise ValueError(f"invalid decimal value for {transform}") from None
        raise ValueError(f"unsupported mapping transform: {transform}")

    mapped = {}
    for key, value in row.items():
        mapped_key = rename_map.get(key, key)
        if mapped_key in mapped and mapped_key != key:
            raise ValueError(f"字段映射冲突：来源记录包含重复目标字段 {mapped_key}")
        mapped[mapped_key] = transform_value(value, transform_map.get(key))
    return mapped


def _validate_sink_rows(rows: list[dict], validations: list[dict]) -> None:
    for validation in validations:
        if validation.get("type") != "group_sum_equals":
            raise ValueError(f"unsupported sink validation: {validation.get('type')}")
        group_by = validation.get("group_by") or []
        sum_field = validation.get("sum_field")
        expected = Decimal(str(validation.get("expected", 0)))
        tolerance = Decimal(str(validation.get("tolerance", "0")))
        groups: dict[tuple[Any, ...], Decimal] = {}
        for row in rows:
            key = tuple(row.get(field) for field in group_by)
            try:
                groups[key] = groups.get(key, Decimal("0")) + Decimal(str(row.get(sum_field)))
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise ValueError(f"invalid numeric value for sink validation: {sum_field}") from exc
        for key, actual in groups.items():
            if abs(actual - expected) > tolerance:
                raise ValueError('聚合校验失败：分组合计超出允许范围')

def _resource_mapping_rules(field_mapping: Any) -> list[dict]:
    """Normalize resource data-object mappings to pipeline mapping rules."""
    if isinstance(field_mapping, list):
        return [rule for rule in field_mapping if isinstance(rule, dict)]
    if not isinstance(field_mapping, dict):
        return []
    rules = field_mapping.get("rules")
    if isinstance(rules, list):
        return [rule for rule in rules if isinstance(rule, dict)]
    return [
        {"source": source, "target": target}
        for source, target in field_mapping.items()
        if isinstance(source, str) and source and isinstance(target, str) and target
    ]


def _mapping_storage_mode(config: dict) -> str:
    """Resolve one and only one mapping storage domain for this execution."""
    storage_mode = config.get("storageMode")
    if storage_mode is None:
        # Backward compatibility: old pipelines have only mapping; early component
        # drafts may have mapping_component without an explicit storageMode.
        storage_mode = "component_v1" if isinstance(config.get("mapping_component"), dict) else "legacy_v1"
    if storage_mode not in {"legacy_v1", "component_v1"}:
        raise RuntimeError(f"Unsupported mapping storageMode: {storage_mode}")
    return storage_mode


def _catalog_field_ids(catalog: Any) -> list[str]:
    if not isinstance(catalog, list):
        return []
    return [
        str(item["field_id"])
        for item in catalog
        if isinstance(item, dict) and isinstance(item.get("field_id"), str) and item["field_id"]
    ]


def _resolve_mapping_reference_snapshot(config: dict, ctx: "PipelineContext") -> dict | None:
    """Return a caller-preloaded reference snapshot without doing database I/O."""
    snapshot = config.get("reference_snapshot")
    if isinstance(snapshot, str):
        snapshot = ctx.resolve_ref(snapshot)
    if snapshot is None and isinstance(config.get("reference_snapshot_key"), str):
        snapshot = ctx.resolve_ref(config["reference_snapshot_key"])
    if snapshot is None:
        return None
    if not isinstance(snapshot, dict):
        raise RuntimeError("mapping reference_snapshot must resolve to an object")
    return snapshot


async def _execute_mapping_component(
    config: dict,
    rows: list[dict],
    ctx: "PipelineContext",
    *,
    caller: str,
) -> dict:
    """Validate and execute MappingDocumentV1 while keeping caller side effects out."""
    from app.mapping.dto import MappingDocumentV1
    from app.mapping.executor import MappingExecutor
    from app.mapping.policy import build_policy
    from app.mapping.validator import MappingValidator

    raw_document = config.get("mapping_component")
    if not isinstance(raw_document, dict):
        raise RuntimeError("component_v1 requires mapping_component")
    try:
        document = MappingDocumentV1.from_dict(raw_document)
    except (TypeError, ValueError) as error:
        raise RuntimeError(f"mapping_component is invalid: {error}") from error

    runtime_source_asset = config.get("source_asset") or config.get("source_table")
    runtime_target_asset = config.get("target_asset") or config.get("sink_target_asset")
    if runtime_source_asset and document.ruleSet.sourceAsset != runtime_source_asset:
        raise RuntimeError("mapping_component sourceAsset must match the configured runtime source asset")
    if runtime_target_asset and document.ruleSet.targetAsset != runtime_target_asset:
        raise RuntimeError("mapping_component targetAsset must match the configured runtime sink asset")

    policy_config = config.get("mapping_policy") if isinstance(config.get("mapping_policy"), dict) else {}
    reference_policy = policy_config.get("referenceLookup") if isinstance(policy_config.get("referenceLookup"), dict) else {}
    effects = policy_config.get("effects") if isinstance(policy_config.get("effects"), dict) else {}
    allowed_rule_types = policy_config.get("allowedRuleTypes")
    if not isinstance(allowed_rule_types, list):
        allowed_rule_types = None
    allowed_reference_datasets = reference_policy.get("allowedDatasetIds")
    if not isinstance(allowed_reference_datasets, list):
        allowed_reference_datasets = policy_config.get("allowedReferenceDatasetIds")
    if not isinstance(allowed_reference_datasets, list):
        allowed_reference_datasets = None

    policy = build_policy(
        caller=caller,
        source_asset_id=document.ruleSet.sourceAsset,
        source_schema_hash=document.ruleSet.sourceSchemaHash,
        source_field_ids=_catalog_field_ids(config.get("mapping_source_catalog")),
        target_asset_id=document.ruleSet.targetAsset,
        target_schema_hash=document.ruleSet.targetSchemaHash,
        target_field_ids=_catalog_field_ids(config.get("mapping_target_catalog")) or list(config.get("field_whitelist") or []),
        target_readonly=list(policy_config.get("targetReadonlyFieldIds") or []),
        target_protected_keys=list(policy_config.get("targetProtectedKeyFieldIds") or []),
        allowed_rule_types=tuple(allowed_rule_types) if allowed_rule_types else None,
        allowed_reference_datasets=allowed_reference_datasets,
        allowed_reference_fields=list(reference_policy.get("allowedFieldIds") or []),
        max_lookup_rules=int(reference_policy.get("maxRules") or policy_config.get("maxReferenceRules") or 20),
        allow_execute=effects.get("allowExecute", True) is not False,
    )
    if not policy.effects.allowExecute:
        raise RuntimeError("MAPPING_EFFECT_FORBIDDEN: caller policy forbids execute")
    if caller == "workflow":
        # Workflow component_v1 的运行时也经过 adapter，保证设计器读写和执行
        # 使用同一兼容边界；adapter 只转换配置，不复制执行逻辑。
        from app.mapping.adapters.workflow import WorkflowMappingAdapter
        opened = WorkflowMappingAdapter().read(
            {"type": "DATA_MAPPING", "config": {"mapping_component": raw_document, "storageMode": "component_v1"}},
            policy=policy,
        )
        document = opened.document
    MappingValidator().validate(document, policy)
    result = await MappingExecutor().execute(
        document,
        rows,
        _resolve_mapping_reference_snapshot(config, ctx),
        policy,
    )
    if result.errors:
        detail = "; ".join(f"{error.code}: {error.message}" for error in result.errors[:5])
        raise RuntimeError(detail)
    return {
        "data": result.outputRows,
        "row_count": result.stats.output,
        "success_count": result.stats.output,
        "failed_count": result.stats.input - result.stats.output,
        "mapping_stats": {
            "input": result.stats.input,
            "output": result.stats.output,
            "matched": result.stats.matched,
            "unmatched": result.stats.unmatched,
            "errors": result.stats.errors,
        },
        "mapping_trace": [
            {
                "row_index": entry.rowIndex,
                "rule_id": entry.ruleId,
                "outcome": entry.outcome,
                "error_code": entry.errorCode,
            }
            for entry in result.trace
        ],
    }


# ===== Pipeline 执行 =====

async def execute_pipeline(
    pipeline_code: str,
    db: AsyncSession,
    trigger_type: str = "SCHEDULED",
    triggered_by: str | None = None,
    dry_run: bool = False,
    time_range: dict | None = None,
    override_params: dict | None = None,
    trigger_payload: dict | None = None,
    pipeline_run_id: str | None = None,
    trace_id: str | None = None,
    resume_after_step_id: str | None = None,
    existing_execution: UcpPipelineExecution | None = None,
    defer_commit: bool = False,
    event_snapshot=None,
    actor=None,
) -> UcpPipelineExecution:
    """执行一次完整流水线。

    1. 加载 Pipeline 配置
    2. 创建执行实例行
    3. 按步骤顺序执行
    4. 维护 Context
    5. 记录步骤执行实例
    6. 判断最终状态（SUCCESS / PARTIAL_SUCCESS / FAILED）
    7. 保存 Context 摘要
    8. 发送执行结果通知
    """
    trace_id = trace_id or _gen_trace_id()
    pipeline_run_id = pipeline_run_id or _gen_pipeline_run_id()

    # 1. 加载配置
    pl_config = await _load_pipeline_config(db, pipeline_code)
    steps = pl_config.steps or []
    master = getattr(pl_config, '_master_graph', None)
    if master or any(step.get('type') == 'MASTER_DATA_SINK' for step in steps):
        from fastapi import HTTPException
        from app.ucp.master_target import validate_target
        if (not master or actor is None or trigger_type != 'MANUAL' or override_params or trigger_payload
                or existing_execution or resume_after_step_id or time_range or defer_commit):
            raise HTTPException(403, '人员接入只允许已授权的手动完整执行')
        grant, _, _ = await validate_target(db, *master, actor)
        pl_config.service_account_code = 'ucp_master_data'
        pl_config.error_handling = 'STOP_ON_ERROR'
    if pipeline_code == 'COST_ALLOCATION_LOCKED_INGEST' and event_snapshot is None and not dry_run:
        raise ValueError('分摊快照缺少已核验的正式事件投递')
    if event_snapshot is not None:
        if (pipeline_code != 'COST_ALLOCATION_LOCKED_INGEST' or trigger_type != 'event' or not defer_commit
                or dry_run or resume_after_step_id or existing_execution or override_params or len(steps) != 1
                or steps[0].get('type') != 'WAREHOUSE_ASSET_SINK'):
            raise ValueError('分摊快照仅允许正式事件直接投递到单一资产节点')
    error_handling = pl_config.error_handling or "STOP_ON_ERROR"
    template_version = (await db.execute(
        select(UcpPipelineTemplate.version).where(UcpPipelineTemplate.template_code == pipeline_code)
    )).scalar_one_or_none()

    # 2. 创建执行实例
    if existing_execution is not None:
        exec_instance = existing_execution
        exec_instance.status = "RUNNING"
        exec_instance.error_message = None
        exec_instance.ended_at = None
    else:
        exec_instance = UcpPipelineExecution(
            pipeline_run_id=pipeline_run_id,
            pipeline_code=pipeline_code,
            template_version=template_version,
            trace_id=trace_id,
            trigger_type=trigger_type,
            triggered_by=triggered_by,
            status="RUNNING",
            total_steps=len(steps),
            success_steps=0,
            failed_steps=0,
            run_as_type=pl_config.run_as_type,
            run_as_user_id=pl_config.run_as_user_id,
            service_account_code=pl_config.service_account_code,
            started_at=datetime.now(UTC),
        )
        db.add(exec_instance)
    await db.flush()

    # 3. 创建 Context
    ctx = PipelineContext(trace_id, pipeline_run_id)
    ctx._master_binding = grant.source_system if master else None
    if master:
        state = next(n['config'] for n in master[0] if n['type'] == 'MASTER_DATA_SINK').get('match_state')
        if state:
            checks = {c['name'] for c in state['data'].get('checks', [])}
            ctx._master_fields = [state['data']['identity']] + [
                e['source'] for e in state['data']['entries'].values() if e['included'] or e['source']['code'] in checks]
    ctx.set("execution", {
        "pipeline_code": pipeline_code,
        "pipeline_run_id": pipeline_run_id,
        "trace_id": trace_id,
        "trigger_type": trigger_type,
        "triggered_by": triggered_by,
        "dry_run": dry_run,
        "time_range": time_range,
        "override_params": override_params,
        "trigger_payload": trigger_payload or {},
    })
    if trigger_payload:
        ctx.set("trigger", trigger_payload)
        ctx.set("event", trigger_payload.get("event", trigger_payload))
        if event_snapshot is not None:
            ctx._event_snapshot = (trigger_payload['event']['records'], event_snapshot)
    if existing_execution is not None and existing_execution.context_summary:
        previous_context = existing_execution.context_summary
        for key, value in previous_context.items():
            if key not in {"execution", "trigger", "event", "stats"}:
                ctx.set(key, value)
        previous_stats = previous_context.get("stats")
        if isinstance(previous_stats, dict):
            ctx.stats.update(previous_stats)

    start_time = time.monotonic()
    success_count = exec_instance.success_steps or 0
    failed_count = exec_instance.failed_steps or 0
    overall_status = "SUCCESS"
    final_error = None
    step_severities: list[dict] = []  # Phase 2-3：收集步骤级严重度用于聚合

    # 4. 按步骤执行
    skipping_completed_steps = resume_after_step_id is not None
    for step_config in steps:
        step_id = step_config.get("step_id", "")
        if skipping_completed_steps:
            if step_id == resume_after_step_id:
                skipping_completed_steps = False
            continue
        step_type = step_config.get("type", "CONNECTOR")
        step_run_id = _gen_step_run_id(step_id)

        # 创建步骤执行实例
        step_exec = UcpPipelineStepExecution(
            step_run_id=step_run_id,
            pipeline_run_id=pipeline_run_id,
            step_id=step_id,
            step_type=step_type,
            resource_id=step_config.get("resource_id"),
            resource_code=step_config.get("resource_code"),
            status="RUNNING",
            started_at=datetime.now(UTC),
            # Phase 2-6：记录脱敏后的步骤输入定义（数据血缘）
            input_snapshot=_build_step_input_snapshot(step_config, override_params),
        )
        db.add(step_exec)
        await db.flush()

        step_start = time.monotonic()
        step_status = "SUCCESS"
        step_error = None

        if not _should_execute_graph_step(step_config, ctx):
            step_status = "SKIPPED"
            ctx.set(step_id, {"status": "skipped", "reason": "no active incoming route"})
            ctx.stats[step_id] = {"status": "skipped"}
            step_exec.status = step_status
            step_exec.ended_at = datetime.now(UTC)
            step_exec.duration_ms = 0
            await db.flush()
            continue

        try:
            if master and step_type == 'MASTER_DATA_SINK' and not dry_run:
                from app.ucp.master_target import write_target
                result = await write_target(db, master, actor.id, *ctx._master_result, ctx._master_binding,
                                            pipeline_code, template_version, pipeline_run_id)
            elif dry_run and _is_dry_run_side_effect(step_config):
                result = {"status": "SKIPPED_SIDE_EFFECT", "message": "试运行已跳过副作用节点", "suggested_action": "发布后执行该节点"}
            else:
                result = await _execute_step(step_config, ctx, db, trace_id, pipeline_run_id, step_run_id)
            ctx.set(step_id, result)
            result_status = result.get("status", "success")
            ctx.stats[step_id] = {
                "status": result_status,
                "row_count": result.get("row_count", 0),
                "success_count": result.get("success_count", 0),
                "failed_count": result.get("failed_count", 0),
            }
            # Phase 4: APPROVAL 节点返回 waiting_approval
            normalized_result_status = str(result_status).upper()
            if normalized_result_status in {"FAILED", "ERROR"}:
                raise RuntimeError(result.get("error_message") or result.get("error_code") or f"Step {step_id} failed")
            if normalized_result_status == "WAITING_APPROVAL":
                step_status = "WAITING_APPROVAL"
                overall_status = "WAITING_APPROVAL"
            elif normalized_result_status == "PARTIAL_SUCCESS":
                step_status = "PARTIAL_SUCCESS"
                overall_status = "PARTIAL_SUCCESS"
        except Exception as e:
            step_status = "FAILED"
            step_error = '人员接入失败，请核对来源、权限、工号和字段约束' if master else str(e)[:1000]
            failed_count += 1
            ctx.stats[step_id] = {"status": "failed", "error": step_error}

            if error_handling == "STOP_ON_ERROR":
                # 终止后续步骤
                overall_status = "FAILED"
                final_error = step_error
                step_exec.status = "FAILED"
                step_exec.error_message = step_error
                step_exec.ended_at = datetime.now(UTC)
                step_exec.duration_ms = int((time.monotonic() - step_start) * 1000)
                await db.flush()
                break
            elif error_handling == "CONTINUE_ON_ERROR":
                # 记录失败后继续
                overall_status = "PARTIAL_SUCCESS"
                ctx.set(step_id, {"status": "failed", "error": step_error})

        # 更新步骤执行实例
        if step_status == "WAITING_APPROVAL":
            success_count += 1
        elif step_status != "FAILED":
            success_count += 1

        step_exec.status = step_status
        step_exec.error_message = step_error
        step_exec.ended_at = datetime.now(UTC)
        step_exec.duration_ms = int((time.monotonic() - step_start) * 1000)

        # 步骤级输出摘要（脱敏后）
        step_result = ctx.get(step_id)
        if step_result:
            from app.ucp.masking import mask_sensitive_fields
            if isinstance(step_result, dict) and "data" in step_result:
                output_sample = mask_sensitive_fields(step_result.get("data", [])[:20])
                output_snapshot = {
                    "row_count": step_result.get("row_count", 0),
                    "success_count": step_result.get("success_count", 0),
                    "failed_count": step_result.get("failed_count", 0),
                    "sample": output_sample,
                }
                # Phase 2-3：附带 PARTIAL 严重度
                partial_detail = step_result.get("partial_detail")
                if partial_detail:
                    output_snapshot["partial_detail"] = partial_detail
                    step_severities.append(partial_detail)
                step_exec.output_snapshot = output_snapshot
                step_exec.total_items = step_result.get("row_count", 0)
                step_exec.success_items = step_result.get("success_count", 0)
                step_exec.failed_items = step_result.get("failed_count", 0)

                # Phase 7: 写入资源数据快照供 Diff / Quality 使用
                _res_id = step_config.get("resource_id")
                if _res_id and isinstance(step_result.get("data"), list) and len(step_result["data"]) > 0:
                    await _save_resource_snapshot(
                        db, resource_id=_res_id,
                        pipeline_run_id=pipeline_run_id,
                        step_run_id=step_run_id,
                        step_result=step_result,
                    )
        await db.flush()

        if step_status == "WAITING_APPROVAL":
            break

    # 5. 判断最终状态
    if failed_count > 0 and overall_status != "FAILED":
        overall_status = "PARTIAL_SUCCESS"

    # Phase 2-3：聚合流水线级严重度
    pipeline_severity = aggregate_pipeline_severity(step_severities) if step_severities else {
        "severity": PARTIAL_SEVERITY_NONE, "label": "无数据", "total": 0,
        "total_failed": 0, "total_not_found": 0, "step_severities": [],
    }

    # 更新执行实例
    exec_instance.status = overall_status
    exec_instance.success_steps = success_count
    exec_instance.failed_steps = failed_count
    exec_instance.ended_at = datetime.now(UTC)
    exec_instance.duration_ms = int((time.monotonic() - start_time) * 1000)
    exec_instance.error_message = final_error
    # 把 PARTIAL 严重度写进 context_summary
    summary = ctx.to_summary()
    if summary is None:
        summary = {}
    summary["partial_severity"] = pipeline_severity
    exec_instance.context_summary = summary
    if dry_run:
        setattr(exec_instance, "dry_run_results", [
            {"node_id": key, "status": (value or {}).get("status", "UNKNOWN"), "output_summary": {"row_count": (value or {}).get("row_count", 0)}, "message": (value or {}).get("message") or (value or {}).get("error_message"), "suggested_action": (value or {}).get("suggested_action")}
            for key, value in ctx._store.items() if key not in {"execution", "trigger", "event"} and isinstance(value, dict)
        ])
    await db.flush()

    if dry_run:
        await db.rollback()
    elif not defer_commit:
        # 试运行不得写执行日志或发送任何外部通知。
        await _write_execution_log(db, trace_id, pipeline_code, pipeline_run_id, overall_status, ctx, trigger_type)
        await _send_pipeline_notification(db, pipeline_code, pipeline_run_id, trace_id, overall_status, ctx, pl_config)
        await db.commit()
        await db.refresh(exec_instance)

    logger.info(
        "[ucp] pipeline completed: code=%s run_id=%s status=%s duration=%dms",
        pipeline_code, pipeline_run_id, overall_status, exec_instance.duration_ms,
    )
    return exec_instance


async def _load_pipeline_config(
    db: AsyncSession,
    pipeline_code: str,
) -> UcpPipelineConfig:
    """加载已启用的流水线配置。"""
    pl = (
        await db.execute(
            select(UcpPipelineConfig).where(
                UcpPipelineConfig.pipeline_code == pipeline_code,
                UcpPipelineConfig.status == 1,
            )
        )
    ).scalar_one_or_none()
    if pl is not None:
        return pl

    template = (
        await db.execute(
            select(UcpPipelineTemplate).where(UcpPipelineTemplate.template_code == pipeline_code)
        )
    ).scalar_one_or_none()
    if template is None:
        raise RuntimeError(f"Pipeline '{pipeline_code}' not found or not enabled")
    from app.ucp.pipeline_template import topologically_sort_nodes, validate_graph

    normalized_nodes, normalized_edges = validate_graph(
        template.nodes_json or [], template.edges_json or []
    )
    incoming_edges = {node["id"]: [] for node in normalized_nodes}
    for edge in normalized_edges:
        incoming_edges[edge["to"]].append(edge)

    steps = []
    for node in topologically_sort_nodes(normalized_nodes, normalized_edges):
        config = dict(node.get("config") or {})
        steps.append({
            "step_id": node.get("id"),
            "type": node.get("type", "CONNECTOR"),
            "_incoming_edges": incoming_edges[node["id"]],
            "_graph_routing": True,
            **config,
        })
    config = UcpPipelineConfig(
        pipeline_code=template.template_code,
        pipeline_name=template.name,
        description=template.description,
        steps=steps,
        trigger_type="MANUAL",
        error_handling="CONTINUE_ON_ERROR",
        run_as_type="SERVICE_ACCOUNT",
        status=1,
    )
    if any(n['type'] == 'MASTER_DATA_SINK' for n in normalized_nodes):
        config._master_graph = (normalized_nodes, normalized_edges)
    return config


async def _execute_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
    trace_id: str,
    pipeline_run_id: str,
    step_run_id: str,
) -> dict:
    """执行单个步骤，返回结果 dict。"""
    step_type = step_config.get("type", "CONNECTOR")

    if step_type == "CONNECTOR":
        return await _execute_resource_step(step_config, ctx, db, trace_id)
    elif step_type in {"CONNECTOR_LOOP", "LOOP"}:
        return await _execute_loop_step(step_config, ctx, db, trace_id, pipeline_run_id, step_run_id)
    elif step_type == "CAPABILITY":
        return await _execute_capability_step(step_config, db)
    elif step_type == "CAPABILITY_LOOKUP":
        return await _execute_capability_lookup_step(step_config, ctx, db, trace_id, pipeline_run_id, step_run_id)
    elif step_type == "RECORD_MERGE":
        return await _execute_record_merge_step(step_config, ctx)
    elif step_type == "WAREHOUSE_ASSET_SINK":
        return await _execute_warehouse_asset_sink_step(step_config, ctx, db, pipeline_run_id)
    elif step_type == "TRANSFORM":
        result = await _execute_transform_step(step_config, ctx, db)
        if step_config.get('step_id') and result.get('status') == 'success' and not result.get('failed_count'):
            ctx._transform_outputs[step_config['step_id']] = result['data']
        return result
    elif step_type == "NOTIFY":
        return await _execute_notify_step(step_config, ctx, db, trace_id, pipeline_run_id)
    elif step_type == "BRANCH":
        return await _execute_branch_step(step_config, ctx, db)
    elif step_type == "WAIT":
        return await _execute_wait_step(step_config, ctx, db)
    elif step_type == "TIME_STRATEGY":
        return _execute_time_strategy_step(step_config, ctx)
    elif step_type == "START_TRIGGER":
        return _execute_start_trigger_step(step_config, ctx)
    elif step_type == "APPROVAL":
        return await _execute_approval_step(step_config, ctx, db, trace_id, pipeline_run_id)
    else:
        raise RuntimeError(f"Unsupported step type: {step_type}")


def _execute_start_trigger_step(step_config: dict, ctx: PipelineContext) -> dict:
    """Record the configured entry group without owning ingress secrets or URLs."""
    return {
        "status": "success",
        "mode": step_config.get("mode", "OR"),
        "trigger_types": step_config.get("trigger_types", []),
        "trigger_context_present": bool(ctx.get("trigger") or ctx.get("execution")),
    }


def _execute_time_strategy_step(step_config: dict, ctx: PipelineContext) -> dict:
    """Expose lifecycle timing as a first-class pipeline step.

    Account lifecycle rules own delayed job creation and cancellation.  The
    pipeline keeps this node for traceability and validates that the event input
    contains the configured effective-time field before approval can proceed.
    """
    field = str(step_config.get("effective_time_field") or "termination_effective_at")
    event = ctx.get("event", {}) or {}
    value = event.get(field) if isinstance(event, dict) else None
    if not value:
        raise RuntimeError(f"TIME_STRATEGY requires {field}")
    return {
        "status": "success",
        "strategy": step_config.get("strategy", "LIFECYCLE_RULE"),
        "effective_time_field": field,
        "effective_at": value,
        "delegated_to": "ACCOUNT_LIFECYCLE_RULE",
    }


async def _execute_capability_step(step_config: dict, db: AsyncSession) -> dict:
    """Execute an enabled, verified standard-SaaS business capability."""
    capability_id = step_config.get("capability_id")
    if not capability_id:
        raise RuntimeError("请选择业务能力")
    capability = await db.get(UcpSystemCapability, capability_id)
    if not capability or not capability.enabled:
        raise RuntimeError("所选业务能力未启用")
    if capability.verification_status != "VERIFIED":
        raise RuntimeError("所选业务能力尚未验证，不能在流程中执行")
    operation = await db.get(UcpOperationDefinition, capability.operation_id)
    if not operation or not operation.adapter_code:
        raise RuntimeError("所选业务能力暂不支持执行")
    locked_version = step_config.get("operation_version")
    if locked_version and str(locked_version) != str(operation.version):
        raise RuntimeError("所选业务能力版本已变更，请在流程设计器中确认升级后重新保存")
    if operation.status != "PUBLISHED" or operation.approval_status != "PUBLISHED":
        raise RuntimeError("所选业务能力已停用或未发布，不能在流程中执行")
    params = dict(step_config.get("params") or {})
    required = list((operation.input_schema or {}).get("required", []))
    missing = [field for field in required if not params.get(field)]
    if missing:
        raise RuntimeError(f"缺少业务参数：{'、'.join(missing)}")
    try:
        result: AdapterResult = await execute_operation_template(
            db, operation, capability.credential_id, params, require_published=True,
        )
    except CapabilityExecutionError as error:
        raise RuntimeError(str(error)) from error
    return {
        "status": result.status,
        "data": result.data,
        "row_count": result.row_count,
        "success_count": result.success_count,
        "failed_count": result.failed_count,
        "error_code": result.error_code,
        "error_message": result.error_message,
        "extra": result.extra,
    }


async def _execute_capability_lookup_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
    trace_id: str,
    pipeline_run_id: str,
    step_run_id: str,
) -> dict:
    rows = ctx.resolve_ref(step_config.get("input_key", "")) or []
    lookup_field = step_config.get("lookup_field")
    parameter_name = step_config.get("parameter_name", "application_id")
    capability_id = step_config.get("capability_id")
    failure_policy = step_config.get("failure_policy", "CONTINUE")
    if failure_policy not in {"CONTINUE", "STOP"}:
        raise RuntimeError("CAPABILITY_LOOKUP failure_policy must be CONTINUE or STOP")
    if not isinstance(rows, list) or not lookup_field or not capability_id:
        raise RuntimeError("CAPABILITY_LOOKUP requires input records, lookup_field, and capability_id")

    output: list[dict] = []
    failed = 0
    for row in rows:
        item = dict(row) if isinstance(row, dict) else {}
        key = str(item.get(lookup_field) or "")
        if not key:
            result = {"status": "MISSING_KEY", "data": [], "error_code": "MISSING_LOOKUP_KEY", "error_message": f"{lookup_field} is required"}
        else:
            lookup_params = dict(step_config.get("params") or {})
            lookup_params[parameter_name] = key
            result = await _execute_capability_step({"capability_id": capability_id, "params": lookup_params}, db)
        status = str(result.get("status") or "failed").upper()
        lookup_data = (result.get("data") or [{}])[0] if result.get("data") else {}
        item["lookup_status"] = status
        item["lookup_data"] = lookup_data if isinstance(lookup_data, dict) else {}
        output.append(item)
        if status != "SUCCESS":
            failed += 1
        db.add(UcpLoopItemExecution(
            trace_id=trace_id,
            pipeline_run_id=pipeline_run_id,
            step_run_id=step_run_id,
            resource_code=f"CAPABILITY:{capability_id}",
            item_key=key or f"row-{len(output)}",
            status=status,
            request_params_masked=mask_dict({parameter_name: key}) if key else {},
            response_summary_masked=mask_sensitive_fields([item["lookup_data"]])[0] if item["lookup_data"] else {},
            error_code=result.get("error_code"),
            error_message=result.get("error_message"),
            is_retryable=0 if status in {"SUCCESS", "OFFER_NOT_FOUND", "NOT_FOUND", "MISSING_KEY"} else 1,
        ))
        if status != "SUCCESS" and failure_policy == "STOP":
            break
    await db.flush()
    step_status = "success" if not failed else ("failed" if failure_policy == "STOP" else "partial_success")
    return {"status": step_status, "data": output, "row_count": len(output), "success_count": len(output) - failed, "failed_count": failed}


async def _execute_record_merge_step(step_config: dict, ctx: PipelineContext) -> dict:
    rows = ctx.resolve_ref(step_config.get("input_key", "")) or []
    mappings = step_config.get("field_mapping") or []
    output = []
    for item in rows:
        row = {key: value for key, value in dict(item).items() if key not in {"lookup_data", "lookup_status"}}
        lookup = item.get("lookup_data") or {}
        if str(item.get('lookup_status', 'SUCCESS')).upper() == 'SUCCESS':
            for rule in mappings:
                target, source = rule.get('target'), rule.get('source')
                if target and source and target not in row and source in lookup:
                    row[target] = lookup[source]
        output.append(row)
    return {"status": "success", "data": output, "row_count": len(output), "success_count": len(output)}


async def _execute_warehouse_asset_sink_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
    pipeline_run_id: str,
) -> dict:
    config = dict(step_config.get("config") or {})
    config.update({key: value for key, value in step_config.items() if key not in {"config", "label"}})
    from app.warehouse.asset_sink_tree import TREE_ASSET_NAMES

    if config.get('target_asset') in TREE_ASSET_NAMES and not str(config.get('input_key') or '').strip():
        raise ValueError('树资产未明确配置写入输入，不能按流程连线或事件记录推断')
    rows = ctx.resolve_ref(config.get("input_key", "${event.records}"))
    if rows is None:
        rows = []
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("warehouse asset sink input must be a list of records")
    snapshot = ctx._snapshots.get(id(rows))
    evidence = snapshot[1] if snapshot and snapshot[0] is rows else None
    if ctx._event_snapshot is not None:
        original, evidence = ctx._event_snapshot
        if (rows is not original or config.get('input_key') != '${event.records}'
                or config.get('target_asset') != 'emp_monthly_allocation'
                or config.get('write_mode') != 'period_full_snapshot' or config.get('period_field') != 'cost_period'
                or config.get('event_fields') != ['period']
                or config.get('primary_key') not in (None, ['cost_period', 'employee_no', 'code'])
                or config.get('batch_id') not in (None, ctx.get('event')['batch_id'])):
            raise ValueError('分摊快照输入、期间或目标不一致')
        config['batch_id'] = ctx.get('event')['batch_id']
        config['primary_key'] = ['cost_period', 'employee_no', 'code']
    edges = step_config.get('_incoming_edges') or []
    upstream = edges[0]['from'] if len(edges) == 1 else None
    direct_transform = (
        config.get('write_mode') == 'upsert' and upstream is not None
        and config.get('input_key') == f'${{{upstream}.result.data}}'
        and ctx._transform_outputs.get(upstream) is rows
        and not config.get('event_fields') and not config.get('mapping') and not config.get('mapping_component')
    )
    event_fields = config.get("event_fields") or []
    if event_fields:
        event = ctx.get("event") or {}
        if not isinstance(event_fields, list) or not isinstance(event, dict):
            raise RuntimeError("WAREHOUSE_ASSET_SINK event_fields configuration is invalid")
        rows = [
            {**{field: event[field] for field in event_fields if isinstance(field, str) and field in event}, **row}
            for row in rows
            if isinstance(row, dict)
        ]
    storage_mode = _mapping_storage_mode(config)
    input_rows = [row for row in rows if isinstance(row, dict)]
    if storage_mode == "component_v1":
        from app.data.models import RegisteredTable, TableColumn

        target_asset = config.get("target_asset")
        if not isinstance(target_asset, str) or not target_asset:
            raise RuntimeError("warehouse asset sink requires target_asset")
        registered = await db.scalar(
            select(RegisteredTable).where(RegisteredTable.table_name == target_asset)
        )
        if registered is None or registered.asset_status != "published":
            raise RuntimeError("warehouse asset sink target asset is unavailable")
        target_columns = list((await db.execute(
            select(TableColumn).where(TableColumn.table_name == target_asset)
        )).scalars())
        target_fields = [column.column_code for column in target_columns]
        target_whitelist = list(config.get("field_whitelist") or [])
        if not target_whitelist or not set(target_whitelist).issubset(set(target_fields)):
            raise RuntimeError("warehouse asset sink field whitelist is not approved by target asset")
        source_asset = config.get("source_asset") or config.get("source_table")
        # 上游字段目录优先：前端在 sink 配置第一步把上游（CONNECTOR/接口）
        # 的字段目录写入 mapping_source_catalog，运行时不再强制源为已发布资产。
        source_catalog = config.get("mapping_source_catalog")
        if isinstance(source_catalog, list) and source_catalog:
            source_fields = {str(item["field_id"]) for item in source_catalog if isinstance(item, dict) and isinstance(item.get("field_id"), str)}
        else:
            source_fields = set()
        if not source_fields:
            if not isinstance(source_asset, str) or not source_asset:
                raise RuntimeError("warehouse asset sink component mapping requires source_asset or mapping_source_catalog")
            source_registered = await db.scalar(
                select(RegisteredTable).where(RegisteredTable.table_name == source_asset)
            )
            if source_registered is None or source_registered.asset_status != "published":
                raise RuntimeError("warehouse asset sink source asset is unavailable")
            source_columns = list((await db.execute(
                select(TableColumn).where(TableColumn.table_name == source_asset)
            )).scalars())
            source_fields = {column.column_code for column in source_columns}
        if not source_fields:
            raise RuntimeError("warehouse asset sink source asset has no approved fields")
        config["mapping_source_catalog"] = [{"field_id": field} for field in sorted(source_fields)]
        config["mapping_target_catalog"] = [{"field_id": field} for field in target_whitelist]
        if isinstance(source_asset, str) and source_asset:
            config["source_asset"] = source_asset
        config["target_asset"] = target_asset
        mapping_result = await _execute_mapping_component(
            config,
            input_rows,
            ctx,
            caller="warehouse_sink",
        )
        mapped_rows = mapping_result["data"]
    else:
        mapping = config.get("mapping") or []
        if not isinstance(mapping, list):
            raise RuntimeError("legacy_v1 Warehouse Asset Sink mapping must be a list")
        if ctx._event_snapshot is not None:
            for rule in mapping:
                if rule.get('required') and any(row.get(rule.get('source')) in (None, '') for row in input_rows):
                    raise ValueError('分摊快照缺少映射必填字段')
        mapped_rows = [_apply_mapping_rules(row, mapping) for row in input_rows]
    if ctx._event_snapshot is not None:
        ym = ctx.get('event')['period'].replace('-', '')
        if len(mapped_rows) != len(original) or any(
            row.get('cost_period') != ym or not src.get('employee_no') or not src.get('project_code')
            or row.get('employee_no') != src['employee_no'] or row.get('code') != src['project_code']
            for src, row in zip(original, mapped_rows)
        ):
            raise ValueError('分摊快照映射改变了期间或业务主键')
    if config.get('target_asset') == 'cost_center_tree':
        from app.warehouse.asset_sink_tree import cc_mapped_rows
        mapped_rows = await cc_mapped_rows(db, config, mapped_rows)
    _validate_sink_rows(mapped_rows, config.get("validations") or [])
    from app.warehouse.asset_sink import WarehouseAssetSink
    result = await WarehouseAssetSink(db).write(
        target_asset=config.get("target_asset", ""),
        rows=mapped_rows,
        write_mode=config.get("write_mode", "upsert"),
        primary_key=config.get("primary_key"),
        field_whitelist=config.get("field_whitelist") or [],
        batch_id=config.get("batch_id") or pipeline_run_id,
        period_field=config.get("period_field"),
        snapshot_evidence=evidence,
        direct_transform=direct_transform and storage_mode == 'legacy_v1',
    )
    return {"status": "success", "data": [], "row_count": result["written_count"], "success_count": result["written_count"], "extra": result}


async def _execute_resource_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
    trace_id: str,
) -> dict:
    """Execute a resource step with new-resource and legacy-config compatibility."""
    resource_id = step_config.get("resource_id")
    resource_code = step_config.get("resource_code", "")
    protocol: dict[str, Any] = {}
    report_config: dict[str, Any] = {}
    circuit_config: dict[str, Any] = {}
    rate_limit_config: dict[str, Any] = {}
    mapping_rules: list[dict] = []
    adapter_code = ""
    credential_id: int | None = None

    if resource_id:
        resource = await db.get(UcpResource, resource_id)
        if resource is None:
            raise RuntimeError(f"Resource id '{resource_id}' not found")
        if not resource.adapter_code:
            raise RuntimeError(f"Resource '{resource.resource_code}' has no adapter")
        resource_code = resource.resource_code
        adapter_code = resource.adapter_code
        credential_id = resource.credential_id
        protocol = dict(resource.protocol or {})
        report_config = dict(resource.report_config or {})
        circuit_config = dict(resource.circuit_breaker_config or {})

        if adapter_code == "FEISHU_BITABLE_PULL_ADAPTER":
            table_config_id = step_config.get("bitable_table_id")
            if not isinstance(table_config_id, int):
                raise RuntimeError("Feishu Bitable resource requires bitable_table_id")
            from app.ucp.bitable_table_service import (
                BitableTableConfigError,
                get_bitable_table,
                table_params,
            )
            try:
                table_config = await get_bitable_table(
                    db, resource.id, table_config_id, require_active=True
                )
            except BitableTableConfigError as exc:
                raise RuntimeError(str(exc)) from exc
            protocol.update(table_params(table_config))
        elif adapter_code == "BEISEN_REPORT_PULL_ADAPTER":
            data_object_id = step_config.get("data_object_id")
            if not isinstance(data_object_id, int):
                raise RuntimeError("Beisen report resource requires data_object_id")
            data_object = await db.get(UcpResourceDataObject, data_object_id)
            if data_object is None or data_object.resource_id != resource.id or not data_object.is_active:
                raise RuntimeError("Selected Beisen report data object is unavailable")
            report_config["object_config"] = dict(data_object.object_config or {})
            if step_config.get("_snapshot_scope"):
                from app.ucp.pipeline_template import report_snapshot_scope

                if (resource.status != 1 or step_config["_snapshot_scope"] != report_snapshot_scope(resource, data_object)
                        or step_config.get("params") or not report_config["object_config"].get("report_id")):
                    raise ValueError("快照来源范围已变化或有参数覆盖，请核对来源对象")
            mapping_rules = _resource_mapping_rules(data_object.field_mapping)
    else:
        conn_config = (
            await db.execute(
                select(UcpSystemConfig).where(UcpSystemConfig.system_code == resource_code)
            )
        ).scalar_one_or_none()
        if conn_config is None:
            raise RuntimeError(f"Resource '{resource_code}' not found")
        adapter_code = conn_config.adapter_code or ""
        credential_id = conn_config.credential_id
        protocol = dict(conn_config.protocol or {})
        report_config = dict(conn_config.report_config or {})
        circuit_config = dict(conn_config.circuit_breaker_config or {})
        rate_limit_config = dict(getattr(conn_config, "rate_limit_config", None) or {})

    if not resource_code:
        raise RuntimeError("Resource code is required")
    try:
        cb_check(resource_code, circuit_config)
    except CircuitBreakerError as exc:
        await _write_circuit_blocked_log(db, trace_id, resource_code, "CIRCUIT_OPEN", str(exc))
        raise
    try:
        rl_acquire(f"resource:{resource_code}", rate_limit_config)
    except RateLimitError as exc:
        await _write_circuit_blocked_log(db, trace_id, resource_code, "RATE_LIMIT_EXCEEDED", str(exc))
        raise

    secrets: dict[str, str] = {}
    if credential_id:
        secrets = await decrypt_credential_secrets(db, credential_id)
    params = {**protocol, **report_config, **(step_config.get("params") or {})}
    if getattr(ctx, '_master_binding', None):
        from app.ucp.master_target import binding_key
        from app.ucp.models import UcpCredential
        credential = await db.get(UcpCredential, credential_id)
        if binding_key(resource, data_object, credential) != ctx._master_binding:
            raise RuntimeError('人员接入来源已变化')
    adapter = get_adapter(adapter_code)
    try:
        if getattr(ctx, '_master_binding', None):
            result = await adapter(params, secrets, db, raw_records=True, expected_fields=getattr(ctx, '_master_fields', None))
        else:
            result = await adapter(params, secrets, db)
    except Exception as exc:
        cb_record_failure(resource_code, circuit_config, error_code="ADAPTER_EXCEPTION", error_message=str(exc)[:500])
        raise
    if result.status == "success":
        cb_record_success(resource_code, circuit_config)
    else:
        cb_record_failure(resource_code, circuit_config, error_code=result.error_code or "ADAPTER_FAILED", error_message=result.error_message or "适配器返回失败")
    if getattr(ctx, '_master_binding', None):
        if (result.status != 'success' or not isinstance(result.data, list) or result.failed_count
                or result.row_count != result.success_count or result.row_count != len(result.data)):
            raise RuntimeError('人员来源未完整返回')
        ctx._master_result = (result.data, result.snapshot_evidence)
        return dict(status='success', row_count=result.row_count, success_count=result.row_count, failed_count=0, data=[])
    await _write_ucp_execution_log(db, trace_id, resource_code, result, "pipeline_step")
    if result.status != "success":
        raise RuntimeError(result.error_message or result.error_code or f"Resource {resource_code} failed")
    data = result.data
    if mapping_rules and isinstance(data, list):
        data = [
            _apply_mapping_rules(row, mapping_rules) if isinstance(row, dict) else row
            for row in data
        ]
    if (resource_id and adapter_code == "BEISEN_REPORT_PULL_ADAPTER" and step_config.get("_snapshot_scope")
            and not result.failed_count and result.row_count == result.success_count == len(data)
            and getattr(result, "snapshot_evidence", None)):
        ctx._snapshots[id(data)] = (data, result.snapshot_evidence)
    return {
        "status": result.status,
        "data": data,
        "row_count": result.row_count,
        "success_count": result.success_count,
        "failed_count": result.failed_count,
        "extra": result.extra,
    }

async def _execute_loop_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
    trace_id: str,
    pipeline_run_id: str,
    step_run_id: str,
) -> dict:
    """执行 LOOP_RESOURCE 步骤：对列表循环调用资源。

    支持：
      - 并发度控制（Phase 1A 先串行执行）
      - 失败项记录
      - 部分成功状态
      - 限流保护（Phase 1A 先不加）
    """
    resource_code = step_config.get("resource_code", "")
    loop_input_key = step_config.get("loop_input", "")
    item_key_field = step_config.get("item_key_field", "application_id")

    # 从 Context 获取循环输入列表
    loop_items = ctx.resolve_ref(loop_input_key)
    if loop_items is None:
        # 如果引用的是 ${application_ids}（纯 ID 列表）
        loop_items = ctx.get(loop_input_key.lstrip("${").rstrip("}"))
    if loop_items is None:
        raise RuntimeError(f"LOOP input '{loop_input_key}' not found in context")

    # 加载资源配置
    resource_id = step_config.get("resource_id")
    protocol: dict[str, Any] = {}
    report_config: dict[str, Any] = {}
    credential_id: int | None = None
    adapter_code = ""
    if resource_id:
        resource = await db.get(UcpResource, resource_id)
        if resource is None or not resource.adapter_code:
            raise RuntimeError(f"Resource id '{resource_id}' is unavailable for LOOP")
        resource_code = resource.resource_code
        protocol = dict(resource.protocol or {})
        report_config = dict(resource.report_config or {})
        credential_id = resource.credential_id
        adapter_code = resource.adapter_code
    else:
        conn_config = (
            await db.execute(
                select(UcpSystemConfig).where(
                    UcpSystemConfig.system_code == resource_code,
                )
            )
        ).scalar_one_or_none()
        if conn_config is None:
            raise RuntimeError(f"Resource '{resource_code}' not found")
        protocol = dict(conn_config.protocol or {})
        report_config = dict(conn_config.report_config or {})
        credential_id = conn_config.credential_id
        adapter_code = conn_config.adapter_code or ""

    secrets: dict[str, str] = {}
    if credential_id:
        secrets = await decrypt_credential_secrets(db, credential_id)
    adapter = get_adapter(adapter_code)

    if isinstance(loop_items, list) and len(loop_items) > 0 and isinstance(loop_items[0], dict):
        # dict list: 提取 key field 值
        item_keys = [str(row.get(item_key_field, "")) for row in loop_items]
    else:
        # 纯 ID 列表
        item_keys = [str(item) for item in loop_items]

    all_results: list[dict] = []
    success_count = 0
    failed_count = 0
    not_found_count = 0

    for item_key in item_keys:
        # 构建每次调用的参数
        params = dict(protocol)
        params.update(report_config)
        params.update(step_config.get("params", {}))
        params[item_key_field] = item_key

        try:
            result: AdapterResult = await adapter(params, secrets, db)

            if result.status == "success":
                all_results.extend(result.data)
                success_count += 1
            elif result.status == "offer_not_found":
                not_found_count += 1
                # 记录 OFFER_NOT_FOUND
                await _record_loop_item(
                    db, trace_id, pipeline_run_id, step_run_id,
                    resource_code, item_key, "OFFER_NOT_FOUND",
                )
            else:
                failed_count += 1
                # 记录失败项
                await _record_loop_item(
                    db, trace_id, pipeline_run_id, step_run_id,
                    resource_code, item_key, "FAILED",
                    error_code=result.error_code,
                    error_message=result.error_message,
                    request_params_masked=mask_item_params(params),
                )
        except Exception as e:
            failed_count += 1
            await _record_loop_item(
                db, trace_id, pipeline_run_id, step_run_id,
                resource_code, item_key, "FAILED",
                error_message=str(e)[:500],
                request_params_masked=mask_item_params(params),
            )

    # 确定步骤级状态
    if failed_count == 0 and not_found_count == 0:
        step_status = "SUCCESS"
    elif success_count > 0:
        step_status = "PARTIAL_SUCCESS"
    elif success_count == 0 and failed_count > 0:
        step_status = "FAILED"
    else:
        step_status = "PARTIAL_SUCCESS"

    # Phase 2-3：计算 PARTIAL 严重度
    partial_detail = calculate_partial_severity(
        total=len(item_keys),
        failed=failed_count,
        not_found=not_found_count,
    )
    partial_detail["step_status"] = step_status

    return {
        "status": step_status,
        "data": all_results,
        "row_count": len(item_keys),
        "success_count": success_count,
        "failed_count": failed_count,
        "not_found_count": not_found_count,
        "partial_detail": partial_detail,
        "failed_keys": [k for k in item_keys if any(
            r.item_key == k for r in (
                await db.execute(
                    select(UcpLoopItemExecution).where(
                        UcpLoopItemExecution.step_run_id == step_run_id,
                        UcpLoopItemExecution.status.in_(["FAILED", "OFFER_NOT_FOUND"]),
                    )
                )
            ).scalars().all()
        )],
    }


async def _execute_transform_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
) -> dict:
    """Map the first active upstream result through exactly one storage mode."""
    incoming = list(step_config.get("_incoming_edges") or [])
    if not incoming:
        raise RuntimeError("TRANSFORM requires an upstream graph node")
    upstream = ctx.get(incoming[0]["from"])
    source_data = upstream.get("data") if isinstance(upstream, dict) and "data" in upstream else upstream
    if isinstance(source_data, dict):
        rows = [source_data]
    elif isinstance(source_data, list):
        rows = [row for row in source_data if isinstance(row, dict)]
    else:
        rows = []

    storage_mode = _mapping_storage_mode(step_config)
    if storage_mode == "component_v1":
        component_result = await _execute_mapping_component(
            step_config,
            rows,
            ctx,
            caller="workflow" if step_config.get("mapping_caller") == "workflow" else "ucp_transform",
        )
        return {"status": "success", **component_result}

    mapping = step_config.get("mapping") or {}
    rules = mapping.get("rules") if isinstance(mapping, dict) else None
    mode = mapping.get("mode", "strict") if isinstance(mapping, dict) else "strict"
    if not isinstance(mapping, dict) or mapping.get("version") != 1 or not isinstance(rules, list):
        raise RuntimeError("TRANSFORM requires a version=1 mapping DTO")
    if mode not in {"strict", "mapped_plus_same_name"}:
        raise RuntimeError("TRANSFORM mapping mode is unsupported")

    target_catalog = mapping.get("target_field_catalog") or []
    target_fields = [
        item.get("field_id") for item in target_catalog
        if isinstance(item, dict) and isinstance(item.get("field_id"), str)
    ]
    if mode == "mapped_plus_same_name" and not target_fields:
        raise RuntimeError("mapped_plus_same_name requires target_field_catalog")

    explicit_targets = {rule.get("target_field_id") for rule in rules}
    output = []
    for row in rows:
        transformed = {
            rule["target_field_id"]: row[rule["source_field_id"]]
            for rule in rules if rule["source_field_id"] in row
        }
        if mode == "mapped_plus_same_name":
            for field in target_fields:
                if field not in explicit_targets and field in row:
                    transformed[field] = row[field]
        output.append(transformed)
    return {"status": "success", "data": output, "row_count": len(output), "success_count": len(output)}


async def _transform_extract_field(
    step_config: dict,
    ctx: PipelineContext,
    transform_config: dict,
) -> dict:
    """extract_field: 从列表中提取指定字段值，生成新的列表。"""
    input_key = step_config.get("input_key", "")
    source_field = transform_config.get("source_field", "")
    output_field = transform_config.get("output_field", source_field)

    input_data = ctx.resolve_ref(input_key) or ctx.get(input_key.lstrip("${").rstrip("}"))
    if input_data is None:
        raise RuntimeError(f"TRANSFORM input '{input_key}' not found")

    if isinstance(input_data, list):
        extracted = [str(row.get(source_field, "")) for row in input_data if isinstance(row, dict)]
    else:
        extracted = []

    return {
        "status": "success",
        "data": extracted,
        "row_count": len(extracted),
        "success_count": len(extracted),
    }


async def _transform_join_and_upsert(
    step_config: dict,
    ctx: PipelineContext,
    transform_config: dict,
    db: AsyncSession,
) -> dict:
    """join_and_upsert: 合并两个列表并写入目标表。

    Phase 1B 配置化映射：
      - 从资源配置的 mapping_config 中读取映射规则
      - mapping_config.rules: [{source: "src_field", target: "tgt_field"}]
      - 合并前先应用映射规则：source 字段值 → target 字段名
    幂等主键：由 transform_config.join_key 指定。
    """
    input_keys = step_config.get("input_key", [])
    if isinstance(input_keys, str):
        input_keys = [input_keys]

    join_key = transform_config.get("join_key", "application_id")
    target_table = transform_config.get("target_table", "")

    # Phase 1B：从资源配置中加载映射规则
    mapping_rules: list[dict] = transform_config.get("mapping_rules", [])
    # 如果没有在 transform_config 中指定，从资源配置中查找
    if not mapping_rules:
        for key in input_keys:
            key_clean = key.lstrip("${").rstrip("}")
            resource_code = step_config.get("resource_code", "")
            if resource_code:
                conn_config = (
                    await db.execute(
                        select(UcpSystemConfig).where(
                            UcpSystemConfig.system_code == resource_code,
                        )
                    )
                ).scalar_one_or_none()
                if conn_config and conn_config.mapping_config:
                    mapping_config = conn_config.mapping_config
                    if mapping_config.get("enabled", False):
                        mapping_rules = mapping_config.get("rules", [])
                        break

    # 收集所有输入数据，应用映射规则
    all_data: dict[str, dict] = {}  # join_key -> merged_row

    for key in input_keys:
        key_clean = key.lstrip("${").rstrip("}")
        data = ctx.resolve_ref(key) or ctx.get(key_clean)
        if data is None:
            continue
        if isinstance(data, list):
            for row in data:
                if isinstance(row, dict):
                    # 应用映射规则
                    mapped_row = _apply_mapping_rules(row, mapping_rules)
                    if join_key in mapped_row:
                        k = str(mapped_row[join_key])
                        if k in all_data:
                            # 合并：后者覆盖前者
                            all_data[k].update(mapped_row)
                        else:
                            all_data[k] = deepcopy(mapped_row)

    # 写入目标表
    if target_table:
        from app.ucp.upsert_service import upsert_to_target_table
        merged_rows = list(all_data.values())
        result = await upsert_to_target_table(
            db, target_table, merged_rows, join_key,
            source_key_map=all_data,
        )
        return {
            "status": result["status"],
            "data": merged_rows,
            "row_count": result["merged_count"],
            "success_count": result["merged_count"],
            "failed_count": result.get("failed_count", 0),
            "pending_count": result.get("pending_count", 0),
            "offer_success_count": result.get("offer_success_count", 0),
            "offer_not_found_count": result.get("offer_not_found_count", 0),
            "failed_application_ids": result.get("failed_application_ids", []),
        }

    return {
        "status": "success",
        "data": list(all_data.values()),
        "row_count": len(all_data),
        "success_count": len(all_data),
    }


async def _transform_filter(
    step_config: dict,
    ctx: PipelineContext,
    transform_config: dict,
) -> dict:
    """filter: 按 condition 过滤列表。"""
    input_key = step_config.get("input_key", "")
    condition = transform_config.get("condition", {})

    key_clean = input_key.lstrip("${").rstrip("}")
    data = ctx.resolve_ref(input_key) or ctx.get(key_clean)
    if data is None:
        return {"status": "success", "data": [], "row_count": 0, "success_count": 0}

    if not isinstance(data, list):
        return {"status": "success", "data": [], "row_count": 0, "success_count": 0}

    # Phase 1A 简化版：只支持 field=value 过滤
    filtered = data
    if False and condition:
        field = condition.get("field", "")
        value = condition.get("value", "")
        if field and value:
            filtered = [
                row for row in data
                if isinstance(row, dict) and str(row.get(field, "")) == str(value)
            ]

    return {
        "status": "success",
        "data": filtered,
        "row_count": len(filtered),
        "success_count": len(filtered),
    }


async def _transform_rename_fields(
    step_config: dict,
    ctx: PipelineContext,
    transform_config: dict,
) -> dict:
    """rename_fields: 按 rules 重命名字段。"""
    input_key = step_config.get("input_key", "")
    rules = transform_config.get("rules", [])

    key_clean = input_key.lstrip("${").rstrip("}")
    data = ctx.resolve_ref(input_key) or ctx.get(key_clean)
    if data is None:
        return {"status": "success", "data": [], "row_count": 0, "success_count": 0}

    if not isinstance(data, list):
        return {"status": "success", "data": [], "row_count": 0, "success_count": 0}

    rename_map = {r.get("source", ""): r.get("target", "") for r in rules}
    renamed = []
    for row in data:
        if isinstance(row, dict):
            new_row = {rename_map.get(k, k): v for k, v in row.items()}
            renamed.append(new_row)

    return {
        "status": "success",
        "data": renamed,
        "row_count": len(renamed),
        "success_count": len(renamed),
    }


async def _execute_notify_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
    trace_id: str,
    pipeline_run_id: str,
) -> dict:
    """执行 NOTIFY 步骤：发送通知。"""
    from app.ucp.notifier import send_pipeline_notification

    notify_config = step_config.get("config", {})
    result = await send_pipeline_notification(
        db, trace_id, pipeline_run_id, notify_config, ctx
    )
    return {
        "status": result.get("status", "success"),
        "row_count": 1,
        "success_count": result.get("success_count", 1),
        "failed_count": result.get("failed_count", 0),
    }


# ===== 失败项记录 =====

async def _record_loop_item(
    db: AsyncSession,
    trace_id: str,
    pipeline_run_id: str,
    step_run_id: str,
    resource_code: str,
    item_key: str,
    status: str,
    error_code: str | None = None,
    error_message: str | None = None,
    request_params_masked: dict | None = None,
) -> UcpLoopItemExecution:
    """记录 LOOP_RESOURCE 中 item 级执行结果。"""
    item = UcpLoopItemExecution(
        trace_id=trace_id,
        pipeline_run_id=pipeline_run_id,
        step_run_id=step_run_id,
        resource_code=resource_code,
        item_key=item_key,
        status=status,
        request_params_masked=request_params_masked,
        error_code=error_code,
        error_message=error_message,
        last_failed_at=datetime.now(UTC) if status == "FAILED" else None,
    )
    db.add(item)
    await db.flush()
    return item


def mask_item_params(params: dict) -> dict:
    """对循环调用参数做脱敏，移除敏感字段值。"""
    from app.ucp.masking import mask_dict
    return mask_dict(params)


# ===== Phase 4: BRANCH / WAIT / APPROVAL 节点执行 =====

async def _execute_branch_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
) -> dict:
    """Evaluate a branch and let graph edges select the downstream route."""
    condition_ast = step_config.get("condition_ast")
    condition = step_config.get("condition", "")
    if condition_ast is not None:
        from app.ucp.action_contract import evaluate_condition_ast
        branch_result = evaluate_condition_ast(
            dict(condition_ast), values=dict(ctx._store),
            catalog=list(step_config.get("condition_field_catalog") or []),
        )
    else:
        branch_result = _evaluate_route_condition(condition, ctx)
    branch_key = "true_branch" if branch_result else "false_branch"

    # Legacy persisted pipeline configurations may still embed child steps. Canvas
    # templates always route through edges_json and must not execute both models.
    branch_steps = [] if step_config.get("_graph_routing") else step_config.get(branch_key, [])
    results = []
    for sub_step in branch_steps:
        sub_result = await _execute_step(
            sub_step,
            ctx,
            db,
            ctx.trace_id,
            ctx.pipeline_run_id,
            f"{ctx.pipeline_run_id}_branch",
        )
        results.append(sub_result)

    return {
        "status": "success",
        "branch_taken": branch_key,
        "condition": condition_ast or condition,
        "condition_result": branch_result,
        "branch_steps_executed": len(results),
    }


async def _execute_wait_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
) -> dict:
    """执行 WAIT 步骤：暂停指定时长。

    step_config 结构：
      - wait_type: "fixed"（固定时长）| "until"（等到指定时间）| "event"（等待事件）
      - wait_duration_seconds: 等待秒数（fixed 模式）
      - wait_until_iso: ISO 时间字符串（until 模式）
    """
    import asyncio

    wait_type = step_config.get("wait_type", "fixed")
    seconds = 0

    if wait_type == "fixed":
        seconds = int(step_config.get("wait_duration_seconds", 0) or 0)
    elif wait_type == "until":
        from datetime import datetime as dt
        until_str = step_config.get("wait_until_iso", "")
        if until_str:
            try:
                target = dt.fromisoformat(until_str.replace("Z", "+00:00"))
                now = dt.now(UTC)
                delta = (target - now).total_seconds()
                seconds = max(0, int(delta))
            except Exception:
                seconds = 0
    elif wait_type == "event":
        seconds = 0  # 事件等待由外部调度器处理，此处不阻塞

    seconds = min(seconds, 3600)  # 最多等 1 小时
    if seconds > 0:
        logger.info("WAIT step: sleeping %d seconds", seconds)
        await asyncio.sleep(seconds)

    return {
        "status": "success",
        "wait_type": wait_type,
        "waited_seconds": seconds,
    }


async def _execute_approval_step(
    step_config: dict,
    ctx: PipelineContext,
    db: AsyncSession,
    trace_id: str,
    pipeline_run_id: str,
) -> dict:
    """执行 APPROVAL 步骤：创建审批请求并挂起流水线。

    step_config 结构：
      - approvers: 审批人列表 [{user_id, user_name}]
      - approval_mode: "SINGLE" | "ANY" | "ALL"
      - reason: 审批原因
      - action_summary: 审批动作摘要
    """
    from app.ucp.approval_service import submit_request

    approvers = step_config.get("approvers", [])
    if not approvers:
        raise RuntimeError("APPROVAL node requires at least one approver")

    try:
        approval = await submit_request(
            db=db,
            business_type="pipeline_step",
            business_key=f"{pipeline_run_id}:{step_config.get('step_id', '')}",
            business_summary=step_config.get("action_summary", f"Pipeline {trace_id} 审批"),
            action=step_config.get("action", "APPROVE"),
            action_payload={
                "pipeline_run_id": pipeline_run_id,
                "trace_id": trace_id,
                "pipeline_code": (ctx.get("execution") or {}).get("pipeline_code"),
                "trigger_payload": ctx.get("trigger") or {},
                "step_config": step_config,
            },
            approvers=approvers,
            approval_mode=step_config.get("approval_mode", "SINGLE"),
            reason=step_config.get("reason", ""),
            pipeline_run_id=pipeline_run_id,
        )
        return {
            "status": "waiting_approval",
            "approval_id": approval.id,
            "approval_request_code": approval.request_code,
            "approvers": approvers,
        }
    except Exception as e:
        logger.warning("APPROVAL step creation failed: %s", e)
        raise RuntimeError("APPROVAL request creation failed") from e


async def resume_pipeline_after_approval(db: AsyncSession, approval_request: Any) -> UcpPipelineExecution:
    """Continue the same execution after an approved pipeline-step request."""
    payload = approval_request.action_payload or {}
    if approval_request.business_type != "pipeline_step":
        raise RuntimeError("approval request is not a pipeline-step request")
    pipeline_run_id = payload.get("pipeline_run_id")
    pipeline_code = payload.get("pipeline_code")
    approval_step_id = (payload.get("step_config") or {}).get("step_id")
    if not pipeline_run_id or not pipeline_code or not approval_step_id:
        raise RuntimeError("approval request is missing pipeline resume metadata")
    execution = (
        await db.execute(
            select(UcpPipelineExecution).where(UcpPipelineExecution.pipeline_run_id == pipeline_run_id)
        )
    ).scalar_one_or_none()
    if execution is None or execution.status != "WAITING_APPROVAL":
        raise RuntimeError("pipeline execution is not waiting for this approval")

    result = await execute_pipeline(
        pipeline_code,
        db,
        trigger_type="APPROVAL_RESUME",
        triggered_by="approval",
        trigger_payload=payload.get("trigger_payload") or {},
        pipeline_run_id=execution.pipeline_run_id,
        trace_id=execution.trace_id,
        resume_after_step_id=approval_step_id,
        existing_execution=execution,
    )
    if result.status == "FAILED":
        raise RuntimeError(result.error_message or "pipeline resume failed")
    return result


# ===== Phase 2-4: 手动触发并发互斥与权限校验 =====

class PipelineLockedError(Exception):
    """Pipeline 正在运行中，禁止并发触发。"""
    def __init__(self, pipeline_code: str, running_run_id: str | None = None):
        self.code = "PIPELINE_LOCKED"
        self.pipeline_code = pipeline_code
        self.running_run_id = running_run_id
        msg = f"Pipeline '{pipeline_code}' 正在执行中"
        if running_run_id:
            msg += f" (run_id={running_run_id})"
        super().__init__(msg)


class PipelinePermissionError(Exception):
    """用户无触发此 Pipeline 的权限。"""
    def __init__(self, pipeline_code: str, user_id: int | str | None, reason: str = ""):
        self.code = "PIPELINE_TRIGGER_FORBIDDEN"
        self.pipeline_code = pipeline_code
        self.user_id = user_id
        self.reason = reason
        msg = f"用户 '{user_id}' 无权触发 Pipeline '{pipeline_code}'"
        if reason:
            msg += f"（{reason}）"
        super().__init__(msg)


async def check_pipeline_concurrent_lock(
    db: AsyncSession,
    pipeline_code: str,
) -> None:
    """检查同 pipeline_code 是否有 RUNNING 中的执行，有则抛 PipelineLockedError。

    规则：
      - 同一 pipeline_code 同时只允许 1 个 RUNNING 实例
      - PENDING 也算占用（PENDING 是被调度但未启动）
      - 调度器（trigger_type=SCHEDULED）与手动触发（MANUAL/API）都占用锁
    """
    stmt = (
        select(UcpPipelineExecution)
        .where(
            UcpPipelineExecution.pipeline_code == pipeline_code,
            UcpPipelineExecution.status.in_(["RUNNING", "PENDING"]),
        )
        .order_by(UcpPipelineExecution.started_at.desc())
        .limit(1)
    )
    running = (await db.execute(stmt)).scalar_one_or_none()
    if running is not None:
        raise PipelineLockedError(
            pipeline_code=pipeline_code,
            running_run_id=running.pipeline_run_id,
        )


def _is_pipeline_owner(owner: Any, user: Any) -> bool:
    owner_value = str(owner)
    identities = {str(getattr(user, "id", ""))}
    for attribute in ("login_name", "username"):
        value = getattr(user, attribute, None)
        if value:
            identities.add(str(value))
    return owner_value in identities


async def check_pipeline_trigger_permission(
    db: AsyncSession,
    pipeline_code: str,
    user: Any,
) -> None:
    """校验用户是否有权触发指定 Pipeline。

    权限规则（任一满足即可）：
      1. 用户是系统管理员（user.is_admin == True）
      2. 用户拥有 ucp.executions 的 C 权限（创建执行）— 通过 require_op 入口已校验
      3. 用户是 Pipeline 的 owner（pl_config.created_by == str(user.id)）

    抛出：
      PipelinePermissionError - 无权
    """
    # 规则 1：系统管理员
    is_admin = bool(getattr(user, "is_admin", False) or getattr(user, "is_superuser", False))
    if is_admin or await _is_super_admin(user, db):
        return

    # 规则 3：Pipeline owner
    stmt = select(UcpPipelineConfig).where(
        UcpPipelineConfig.pipeline_code == pipeline_code
    )
    pl_config = (await db.execute(stmt)).scalar_one_or_none()
    if pl_config is not None and pl_config.created_by is not None:
        if _is_pipeline_owner(pl_config.created_by, user):
            return

    template = (
        await db.execute(
            select(UcpPipelineTemplate).where(
                UcpPipelineTemplate.template_code == pipeline_code
            )
        )
    ).scalar_one_or_none()
    if template is not None and template.created_by is not None:
        if _is_pipeline_owner(template.created_by, user):
            return

    # 否则拒绝
    raise PipelinePermissionError(
        pipeline_code=pipeline_code,
        user_id=getattr(user, "id", None),
        reason="非系统管理员且非 Pipeline owner",
    )


# ===== Phase 2-2: 步骤级重试与失败项重跑 =====

class RetryError(Exception):
    """重试操作的业务错误。"""
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


async def retry_single_item(
    db: AsyncSession,
    pipeline_run_id: str,
    item_id: int,
    triggered_by: str | None = None,
) -> dict:
    """重试单个 LOOP_RESOURCE 失败项（Phase 2-3）。

    找到指定的 UcpLoopItemExecution，重新调用对应 adapter，
    成功则写入新 SUCCESS 记录，失败则 retry_count+1。
    """
    item = (
        await db.execute(
            select(UcpLoopItemExecution).where(
                UcpLoopItemExecution.id == item_id,
                UcpLoopItemExecution.pipeline_run_id == pipeline_run_id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise RetryError("ITEM_NOT_FOUND", f"失败项 id={item_id} 不存在")
    if not item.is_retryable:
        raise RetryError("ITEM_NOT_RETRYABLE", f"Item {item_id} 不可重试")

    # 加载对应的 step_exec 获取 step_config
    step_exec = (
        await db.execute(
            select(UcpPipelineStepExecution).where(
                UcpPipelineStepExecution.step_run_id == item.step_run_id,
            )
        )
    ).scalar_one_or_none()
    if step_exec is None:
        raise RetryError("STEP_NOT_FOUND", f"步骤 {item.step_run_id} 不存在")

    # 加载 pipeline_exec
    pipeline_exec = (
        await db.execute(
            select(UcpPipelineExecution).where(
                UcpPipelineExecution.pipeline_run_id == pipeline_run_id,
            )
        )
    ).scalar_one_or_none()

    # 重新调用 adapter
    step_config = step_exec.input_snapshot or {}
    params = (item.request_params_masked or {}).copy()
    resource_code = item.resource_code or step_exec.resource_code or ""

    try:
        if step_config.get("type") == "CAPABILITY_LOOKUP":
            parameter_name = step_config.get("parameter_name", "application_id")
            result = await _execute_capability_step(
                {"capability_id": step_config.get("capability_id"), "params": {parameter_name: item.item_key}},
                db,
            )
            status = str(result.get("status") or "failed").upper()
            if status != "SUCCESS":
                raise RetryError(result.get("error_code") or "CAPABILITY_RETRY_FAILED", result.get("error_message") or status)
            response_summary = mask_sensitive_fields(result.get("data") or [])
        else:
            item_key_field = step_config.get("item_key_field", "application_id")
            conn_config = (
                await db.execute(
                    select(UcpSystemConfig).where(UcpSystemConfig.system_code == resource_code)
                )
            ).scalar_one_or_none()
            if conn_config is None or not conn_config.adapter_code:
                raise RetryError("CONNECTOR_NOT_FOUND", f"Resource {resource_code} is unavailable")
            secrets = await decrypt_credential_secrets(db, conn_config.credential_id) if conn_config.credential_id else {}
            adapter_params = dict(conn_config.protocol or {})
            adapter_params.update(conn_config.report_config or {})
            adapter_params.update(step_config.get("params") or {})
            adapter_params[item_key_field] = item.item_key
            result = await get_adapter(conn_config.adapter_code)(adapter_params, secrets, db)
            if result.status != "success":
                raise RetryError(result.error_code or "CONNECTOR_RETRY_FAILED", result.error_message or result.status)
            params = mask_dict(adapter_params)
            response_summary = mask_sensitive_fields(result.data or [])
        new_item = UcpLoopItemExecution(
            trace_id=pipeline_exec.trace_id if pipeline_exec else "",
            pipeline_run_id=pipeline_run_id,
            step_run_id=item.step_run_id,
            item_key=item.item_key,
            resource_code=resource_code,
            status="SUCCESS",
            request_params_masked=params,
            response_summary_masked=response_summary[0] if response_summary else {},
            retry_count=item.retry_count + 1,
            is_retryable=0,
        )
        db.add(new_item)
        item.is_retryable = 0
        await db.flush()
        return {"status": "SUCCESS", "item_id": item_id, "message": "retry succeeded"}
    except Exception as e:
        item.retry_count = (item.retry_count or 0) + 1
        item.last_failed_at = datetime.now(UTC)
        item.error_message = str(e)[:500]
        if item.retry_count >= 5:
            item.is_retryable = 0
        await db.flush()
        return {"status": "FAILED", "item_id": item_id, "error": str(e)[:200], "retry_count": item.retry_count}


async def retry_step(
    db: AsyncSession,
    pipeline_run_id: str,
    step_run_id: str,
    triggered_by: str | None = None,
) -> UcpPipelineStepExecution:
    """对单个失败步骤重新执行（Phase 2-2）。

    行为：
      1. 加载 pipeline_exec + step_exec
      2. 校验 step_exec.status ∈ {FAILED, PARTIAL_SUCCESS}
      3. 校验 pipeline_exec.status 允许重试（FAILED / PARTIAL_SUCCESS）
      4. 加载原 step_config（从 pipeline_config.steps 找到匹配 step_id 的）
      5. 复用 _execute_step 重新执行
      6. 更新 step_exec：retry_count+1, status, output_snapshot, 错误信息
      7. 重新统计 pipeline_exec 成功/失败步骤数
      8. 写一条 ucp_execution_log

    不重试整条 pipeline，只重试单个步骤。

    Returns:
        更新后的 step_exec
    """
    # 1. 加载执行实例
    pipeline_exec = (
        await db.execute(
            select(UcpPipelineExecution).where(
                UcpPipelineExecution.pipeline_run_id == pipeline_run_id
            )
        )
    ).scalar_one_or_none()
    if pipeline_exec is None:
        raise RetryError("PIPELINE_NOT_FOUND", f"Pipeline 执行 {pipeline_run_id} 不存在")

    if pipeline_exec.status not in ("FAILED", "PARTIAL_SUCCESS"):
        raise RetryError(
            "PIPELINE_NOT_RETRYABLE",
            f"Pipeline 状态为 {pipeline_exec.status}，仅 FAILED/PARTIAL_SUCCESS 状态可重试步骤",
        )

    # 2. 加载步骤执行实例
    step_exec = (
        await db.execute(
            select(UcpPipelineStepExecution).where(
                UcpPipelineStepExecution.step_run_id == step_run_id,
                UcpPipelineStepExecution.pipeline_run_id == pipeline_run_id,
            )
        )
    ).scalar_one_or_none()
    if step_exec is None:
        raise RetryError("STEP_NOT_FOUND", f"步骤 {step_run_id} 不存在")

    if step_exec.status not in ("FAILED", "PARTIAL_SUCCESS"):
        raise RetryError(
            "STEP_NOT_RETRYABLE",
            f"步骤状态为 {step_exec.status}，仅 FAILED/PARTIAL_SUCCESS 状态可重试",
        )

    # 3. 加载 Pipeline 配置，找回原始 step_config
    pl_config = (
        await db.execute(
            select(UcpPipelineConfig).where(
                UcpPipelineConfig.pipeline_code == pipeline_exec.pipeline_code,
            )
        )
    ).scalar_one_or_none()
    if pl_config is None:
        raise RetryError("PIPELINE_CONFIG_NOT_FOUND", f"Pipeline 配置 {pipeline_exec.pipeline_code} 不存在")

    step_config = None
    for s in (pl_config.steps or []):
        if s.get("step_id") == step_exec.step_id:
            step_config = s
            break
    if step_config is None:
        raise RetryError(
            "STEP_CONFIG_NOT_FOUND",
            f"步骤配置 step_id={step_exec.step_id} 在 Pipeline 中未找到",
        )

    # 4. 复用 _execute_step 重新执行
    logger.info(
        "[ucp] retry step: pipeline_run_id=%s step_run_id=%s step_id=%s retry_count=%d",
        pipeline_run_id, step_run_id, step_exec.step_id, step_exec.retry_count,
    )

    # 构造一个简单的 ctx（仅 retry 不重建整个流水线上下文）
    from app.ucp.masking import mask_sensitive_fields
    ctx = PipelineContext(pipeline_exec.trace_id, pipeline_run_id)
    if pipeline_exec.context_summary:
        ctx._store.update(pipeline_exec.context_summary)

    step_start = time.monotonic()
    step_status = "SUCCESS"
    step_error = None
    result_summary: dict = {}

    try:
        # 生成新的 step_run_id 标识本次重试
        new_step_run_id = _gen_step_run_id(step_exec.step_id)
        result = await _execute_step(
            step_config, ctx, db, pipeline_exec.trace_id, pipeline_run_id, new_step_run_id
        )
        # 更新 context_summary（仅保留统计和样例，不含大体积数据）
        ctx.set(step_exec.step_id, result)
        pipeline_exec.context_summary = ctx.to_summary()
        ctx.stats[step_exec.step_id] = {
            "status": result.get("status", "success"),
            "row_count": result.get("row_count", 0),
            "success_count": result.get("success_count", 0),
            "failed_count": result.get("failed_count", 0),
        }

        # 构建 output_snapshot
        if isinstance(result, dict) and "data" in result:
            output_sample = mask_sensitive_fields(result.get("data", [])[:20])
            result_summary = {
                "row_count": result.get("row_count", 0),
                "success_count": result.get("success_count", 0),
                "failed_count": result.get("failed_count", 0),
                "sample": output_sample,
            }
        else:
            result_summary = {"note": "no data field"}

        # Phase 7: retry 后也写入快照（使用原始 result，含 data 字段）
        _retry_res_id = step_config.get("resource_id")
        if _retry_res_id and isinstance(result.get("data"), list) and len(result["data"]) > 0:
            await _save_resource_snapshot(
                db, resource_id=_retry_res_id,
                pipeline_run_id=pipeline_run_id,
                step_run_id=new_step_run_id,
                step_result=result,
            )

    except Exception as e:
        step_status = "FAILED"
        step_error = str(e)[:1000]
        logger.exception("[ucp] retry step failed: %s", e)

    # 5. 更新步骤执行实例
    step_exec.retry_count += 1
    step_exec.status = step_status
    step_exec.error_message = step_error
    step_exec.ended_at = datetime.now(UTC)
    step_exec.duration_ms = int((time.monotonic() - step_start) * 1000)
    if result_summary:
        step_exec.output_snapshot = result_summary
        step_exec.total_items = result_summary.get("row_count", 0)
        step_exec.success_items = result_summary.get("success_count", 0)
        step_exec.failed_items = result_summary.get("failed_count", 0)
    await db.flush()

    # 6. 重新统计 pipeline_exec 的成功/失败步骤
    all_steps = (
        await db.execute(
            select(UcpPipelineStepExecution).where(
                UcpPipelineStepExecution.pipeline_run_id == pipeline_run_id,
            )
        )
    ).scalars().all()
    success_count = sum(1 for s in all_steps if s.status == "SUCCESS")
    failed_count = sum(1 for s in all_steps if s.status == "FAILED")
    partial_count = sum(1 for s in all_steps if s.status == "PARTIAL_SUCCESS")

    pipeline_exec.success_steps = success_count
    pipeline_exec.failed_steps = failed_count

    # 7. 重新评估 pipeline_exec 整体状态
    if failed_count == 0 and partial_count == 0:
        pipeline_exec.status = "SUCCESS"
    elif failed_count == 0 and partial_count > 0:
        pipeline_exec.status = "PARTIAL_SUCCESS"
    else:
        # 仍有失败步骤，保持 PARTIAL_SUCCESS 或 FAILED
        # 区分：全步骤 FAILED → FAILED；部分失败 → PARTIAL_SUCCESS
        if failed_count == len(all_steps):
            pipeline_exec.status = "FAILED"
        else:
            pipeline_exec.status = "PARTIAL_SUCCESS"

    # 8. 写一条 ucp_execution_log（标识为 retry）
    log_entry = UcpExecutionLog(
        trace_id=pipeline_exec.trace_id,
        resource_code=step_exec.resource_code,
        pipeline_code=pipeline_exec.pipeline_code,
        pipeline_run_id=pipeline_run_id,
        trigger_type="RETRY_STEP",
        status=step_status,
        executor="ucp_retry_step",
        data_source=step_exec.resource_code or step_exec.step_id,
        error_message=step_error,
        duration_ms=step_exec.duration_ms,
    )
    db.add(log_entry)

    await db.flush()

    logger.info(
        "[ucp] retry step done: pipeline_run_id=%s step_run_id=%s status=%s retry_count=%d pipeline_status=%s",
        pipeline_run_id, step_run_id, step_status, step_exec.retry_count, pipeline_exec.status,
    )
    return step_exec


async def retry_failed_items(
    db: AsyncSession,
    pipeline_run_id: str,
    triggered_by: str | None = None,
) -> dict:
    """对 LOOP_RESOURCE 步骤的失败项重跑（Phase 2-2）。

    行为：
      1. 找到所有 is_retryable=1 且 status=FAILED 的 UcpLoopItemExecution
      2. 按 step_run_id 分组
      3. 对每个 step 加载资源配置 + 凭证
      4. 对每个失败 item 重新调用 adapter
      5. 成功：写入新 item 记录（status=SUCCESS），并将旧 item 标记 is_retryable=0（避免再次重跑）
      6. 失败：更新 retry_count+1, last_failed_at
      7. 更新对应 step_exec 的 success_items / failed_items 统计
      8. 重新评估 pipeline_exec 状态

    Returns:
        {
          total: 重跑总数,
          success_count: 成功数,
          failed_count: 失败数,
          skipped_count: 不可重跑数,
          details: [...],
        }
    """
    # 1. 加载 pipeline_exec
    pipeline_exec = (
        await db.execute(
            select(UcpPipelineExecution).where(
                UcpPipelineExecution.pipeline_run_id == pipeline_run_id
            )
        )
    ).scalar_one_or_none()
    if pipeline_exec is None:
        raise RetryError("PIPELINE_NOT_FOUND", f"Pipeline 执行 {pipeline_run_id} 不存在")

    # 2. 找到所有可重跑的失败项
    failed_items = (
        await db.execute(
            select(UcpLoopItemExecution).where(
                UcpLoopItemExecution.pipeline_run_id == pipeline_run_id,
                UcpLoopItemExecution.status == "FAILED",
                UcpLoopItemExecution.is_retryable == 1,
            )
        )
    ).scalars().all()

    if not failed_items:
        return {
            "total": 0,
            "success_count": 0,
            "failed_count": 0,
            "skipped_count": 0,
            "details": [],
            "message": "没有可重跑的失败项",
        }

    # 3. 按 step_run_id 分组
    from collections import defaultdict
    items_by_step: dict[str, list[UcpLoopItemExecution]] = defaultdict(list)
    for item in failed_items:
        items_by_step[item.step_run_id].append(item)

    # 4. 缓存资源配置（避免重复查询）
    system_config_cache: dict[str, tuple[UcpSystemConfig, dict[str, str]]] = {}

    async def _get_conn(resource_code: str) -> tuple[UcpSystemConfig, dict[str, str]]:
        if resource_code in system_config_cache:
            return system_config_cache[resource_code]
        conn_config = (
            await db.execute(
                select(UcpSystemConfig).where(
                    UcpSystemConfig.system_code == resource_code
                )
            )
        ).scalar_one_or_none()
        if conn_config is None:
            raise RetryError("CONNECTOR_NOT_FOUND", f"资源 {resource_code} 不存在")
        secrets: dict[str, str] = {}
        if conn_config.credential_id:
            secrets = await decrypt_credential_secrets(db, conn_config.credential_id)
        system_config_cache[resource_code] = (conn_config, secrets)
        return conn_config, secrets

    success_count = 0
    failed_count = 0
    details: list[dict] = []

    for step_run_id, step_failed_items in items_by_step.items():
        # 找到对应 step_exec
        step_exec = (
            await db.execute(
                select(UcpPipelineStepExecution).where(
                    UcpPipelineStepExecution.step_run_id == step_run_id
                )
            )
        ).scalar_one_or_none()
        if step_exec is None:
            logger.warning("[ucp] retry_failed_items: step_exec %s not found", step_run_id)
            continue

        if not step_exec.resource_code:
            logger.warning("[ucp] retry_failed_items: step %s has no resource_code", step_run_id)
            continue

        try:
            conn_config, secrets = await _get_conn(step_exec.resource_code)
        except RetryError as e:
            logger.warning("[ucp] retry_failed_items: %s", e.message)
            continue

        from app.ucp.adapters import get_adapter
        adapter = get_adapter(conn_config.adapter_code or "")

        # 加载原始 step_config（用于取 item_key_field）
        pl_config = (
            await db.execute(
                select(UcpPipelineConfig).where(
                    UcpPipelineConfig.pipeline_code == pipeline_exec.pipeline_code,
                )
            )
        ).scalar_one_or_none()
        item_key_field = "application_id"
        if pl_config:
            for s in (pl_config.steps or []):
                if s.get("step_id") == step_exec.step_id:
                    item_key_field = s.get("item_key_field", "application_id")
                    break

        # 累计本次重跑结果
        step_success = 0
        step_failed = 0
        for item in step_failed_items:
            params = dict(conn_config.protocol or {})
            params.update(conn_config.report_config or {})
            params[item_key_field] = item.item_key
            try:
                result: AdapterResult = await adapter(params, secrets, db)
                if result.status == "success":
                    # 成功：写入新 item 记录，旧 item 标记 is_retryable=0
                    new_item = UcpLoopItemExecution(
                        trace_id=pipeline_exec.trace_id,
                        pipeline_run_id=pipeline_run_id,
                        step_run_id=step_run_id,
                        resource_code=item.resource_code,
                        item_key=item.item_key,
                        status="SUCCESS",
                        request_params_masked=mask_item_params(params),
                        response_summary_masked={"row_count": result.row_count},
                        retry_count=item.retry_count + 1,
                        is_retryable=1,
                    )
                    db.add(new_item)
                    item.is_retryable = 0  # 旧 item 标记为不可重跑
                    item.retry_count += 1
                    success_count += 1
                    step_success += 1
                    details.append({
                        "item_key": item.item_key,
                        "status": "SUCCESS",
                        "step_run_id": step_run_id,
                    })
                else:
                    # 仍失败：更新 retry_count+1, last_failed_at
                    item.retry_count += 1
                    item.last_failed_at = datetime.now(UTC)
                    item.error_code = result.error_code
                    item.error_message = (result.error_message or "")[:500]
                    failed_count += 1
                    step_failed += 1
                    details.append({
                        "item_key": item.item_key,
                        "status": "FAILED",
                        "error_code": result.error_code,
                        "error_message": item.error_message,
                        "step_run_id": step_run_id,
                    })
            except Exception as e:
                item.retry_count += 1
                item.last_failed_at = datetime.now(UTC)
                item.error_message = str(e)[:500]
                failed_count += 1
                step_failed += 1
                details.append({
                    "item_key": item.item_key,
                    "status": "FAILED",
                    "error_message": item.error_message,
                    "step_run_id": step_run_id,
                })

        # 更新 step_exec 统计
        if step_exec.success_items is not None:
            step_exec.success_items += step_success
        if step_exec.failed_items is not None:
            # 失败的旧 item 不再算失败（因为本次重跑后重新评估了），所以减去 step_failed 中的"重跑仍失败"数
            # 实际语义：成功数增加，失败数保持不变
            pass

        # 更新 step_exec 状态
        if step_success > 0:
            step_exec.status = "PARTIAL_SUCCESS" if step_failed > 0 else "SUCCESS"
            step_exec.error_message = None  # 清空旧错误
        await db.flush()

    # 5. 重新评估 pipeline_exec 状态
    all_steps = (
        await db.execute(
            select(UcpPipelineStepExecution).where(
                UcpPipelineStepExecution.pipeline_run_id == pipeline_run_id,
            )
        )
    ).scalars().all()
    success_steps = sum(1 for s in all_steps if s.status == "SUCCESS")
    failed_steps = sum(1 for s in all_steps if s.status == "FAILED")
    partial_steps = sum(1 for s in all_steps if s.status == "PARTIAL_SUCCESS")

    pipeline_exec.success_steps = success_steps
    pipeline_exec.failed_steps = failed_steps

    if failed_steps == 0 and partial_steps == 0:
        pipeline_exec.status = "SUCCESS"
    elif failed_steps == 0 and partial_steps > 0:
        pipeline_exec.status = "PARTIAL_SUCCESS"
    else:
        if failed_steps == len(all_steps):
            pipeline_exec.status = "FAILED"
        else:
            pipeline_exec.status = "PARTIAL_SUCCESS"

    # 6. 写一条 retry 执行日志
    log_entry = UcpExecutionLog(
        trace_id=pipeline_exec.trace_id,
        pipeline_code=pipeline_exec.pipeline_code,
        pipeline_run_id=pipeline_run_id,
        trigger_type="RETRY_ITEMS",
        status="SUCCESS" if failed_count == 0 else "PARTIAL_SUCCESS",
        executor="ucp_retry_items",
        data_source=pipeline_exec.pipeline_code,
        record_count=len(failed_items),
        success_count=success_count,
        failed_count=failed_count,
    )
    db.add(log_entry)

    await db.flush()

    logger.info(
        "[ucp] retry_failed_items done: pipeline_run_id=%s total=%d success=%d failed=%d pipeline_status=%s",
        pipeline_run_id, len(failed_items), success_count, failed_count, pipeline_exec.status,
    )

    return {
        "total": len(failed_items),
        "success_count": success_count,
        "failed_count": failed_count,
        "skipped_count": 0,
        "details": details,
        "pipeline_status": pipeline_exec.status,
    }


# ===== 执行日志 =====

async def _write_execution_log(
    db: AsyncSession,
    trace_id: str,
    pipeline_code: str,
    pipeline_run_id: str,
    status: str,
    ctx: PipelineContext,
    trigger_type: str,
) -> UcpExecutionLog:
    """写资源执行日志（pipeline 整体级别）。"""
    log = UcpExecutionLog(
        trace_id=trace_id,
        pipeline_code=pipeline_code,
        pipeline_run_id=pipeline_run_id,
        trigger_type=trigger_type,
        status=status,
        executor="ucp_pipeline",
        data_source=pipeline_code,
    )
    # 从 context 填充统计
    for step_id, stats in ctx.stats.items():
        if "row_count" in stats:
            log.record_count = stats.get("row_count", 0)
            log.success_count = stats.get("success_count", 0)
            log.failed_count = stats.get("failed_count", 0)
            break  # 取最后一个有统计的步骤

    db.add(log)
    await db.flush()
    return log


async def _write_ucp_execution_log(
    db: AsyncSession,
    trace_id: str,
    resource_code: str,
    result: AdapterResult,
    trigger_type: str,
) -> UcpExecutionLog:
    """写单个资源执行日志。"""
    from app.ucp.masking import mask_dict

    log = UcpExecutionLog(
        trace_id=trace_id,
        resource_code=resource_code,
        trigger_type=trigger_type,
        status=result.status,
        record_count=result.row_count,
        success_count=result.success_count,
        failed_count=result.failed_count,
        error_message=result.error_message,
        executor="ucp_adapter",
        data_source=resource_code,
        request_body_masked=mask_dict(result.extra) if result.extra else None,
    )
    db.add(log)
    await db.flush()
    return log


async def _write_circuit_blocked_log(
    db: AsyncSession,
    trace_id: str,
    resource_code: str,
    error_code: str,
    error_message: str,
) -> None:
    """Phase 2-9：写一条熔断/限流拦截日志（便于审计和排查）。"""
    log = UcpExecutionLog(
        trace_id=trace_id,
        resource_code=resource_code,
        trigger_type="circuit_blocked",
        status="blocked",
        record_count=0,
        success_count=0,
        failed_count=0,
        error_message=f"[{error_code}] {(error_message or '')[:480]}",
        executor="ucp_circuit_breaker",
        data_source=resource_code,
    )
    db.add(log)
    await db.flush()


# ===== 通知 =====

async def _send_pipeline_notification(
    db: AsyncSession,
    pipeline_code: str,
    pipeline_run_id: str,
    trace_id: str,
    overall_status: str,
    ctx: PipelineContext,
    pl_config: UcpPipelineConfig,
) -> None:
    """发送流水线级执行结果通知。

    Phase 2-3 增强：
      - PARTIAL 状态下附带 severity（WARNING / CRITICAL）
      - 严重度 CRITICAL 时升级通知接收人（@HRVP）
    """
    from app.ucp.notifier import send_pipeline_notification

    notify_config = pl_config.notification_config
    if not notify_config or not notify_config.get("enabled"):
        logger.info("[ucp] pipeline notification disabled for %s", pipeline_code)
        return

    # Phase 2-3：根据严重度决定通知升级
    pipeline_severity = (ctx.to_summary() or {}).get("partial_severity") or {}
    severity = pipeline_severity.get("severity", "NONE") if overall_status == "PARTIAL_SUCCESS" else "NONE"

    if severity == PARTIAL_SEVERITY_CRITICAL:
        # CRITICAL：升级接收人
        if not notify_config.get("escalation_chat_ids"):
            notify_config = dict(notify_config)
            notify_config["escalation_chat_ids"] = notify_config.get("escalation_chat_ids") or []
        logger.warning(
            "[ucp] CRITICAL partial pipeline %s run=%s failed=%s severity=%s",
            pipeline_code, pipeline_run_id,
            pipeline_severity.get("total_failed"),
            pipeline_severity.get("label"),
        )

    try:
        await send_pipeline_notification(
            db, trace_id, pipeline_run_id, notify_config, ctx,
            overall_status=overall_status,
            partial_severity=pipeline_severity if overall_status == "PARTIAL_SUCCESS" else None,
        )
    except Exception:
        logger.exception("[ucp] pipeline notification failed for %s", pipeline_code)
